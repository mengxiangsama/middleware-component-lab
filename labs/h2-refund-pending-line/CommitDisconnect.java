import java.io.IOException;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import org.h2.api.ErrorCode;
import org.h2.tools.Server;

/** Two different ledger outcomes for the same exception from a real JDBC commit. */
final class CommitDisconnect {
    enum Drop { REQUEST, REPLY }
    record Ledger(Verify.Line line, Verify.Attempt a, Verify.Attempt b) {}

    static final String HOST = "127.0.0.1";
    static final String PASSWORD = UUID.randomUUID().toString();
    static final Ledger EMPTY = new Ledger(new Verify.Line(3, 1000, 0, 0, null), null, null);
    static final Ledger HELD = new Ledger(new Verify.Line(3, 1000, 0, 0, "A"),
            new Verify.Attempt(1, 333, "PENDING"), null);
    static final Ledger SETTLED = new Ledger(new Verify.Line(3, 1000, 1, 333, null),
            new Verify.Attempt(1, 333, "SUCCESS"), null);
    static final Ledger FINAL = new Ledger(new Verify.Line(3, 1000, 3, 1000, null),
            SETTLED.a(), new Verify.Attempt(2, 667, "SUCCESS"));

    static Connection open(int port) throws SQLException {
        return DriverManager.getConnection("jdbc:h2:tcp://" + HOST + ":" + port
                + "/./ledger;IFEXISTS=TRUE;LOCK_TIMEOUT=4000", "sa", PASSWORD);
    }

    static Ledger read(Connection c, String key) throws SQLException {
        return new Ledger(Verify.line(c, key, true), Verify.attempt(c, key, "A"),
                Verify.attempt(c, key, "B"));
    }

    // Direct, fresh connection. Take the line lock before reading either attempt.
    static Ledger inspect(int port, String key) throws SQLException {
        try (var c = open(port)) {
            c.setAutoCommit(false);
            Ledger value = read(c, key);
            c.rollback();
            return value;
        }
    }

    // One private client, two directions. No protocol parsing or synthetic exceptions.
    static final class Link implements AutoCloseable {
        final ServerSocket listener;
        final int port;
        final Drop drop;
        final String key;
        final Ledger written;
        final CompletableFuture<Integer> intercepted = new CompletableFuture<>();
        final Thread relay;
        volatile boolean armed;
        volatile SQLException commitError;

        Link(int port, String key, Drop drop, Ledger written) throws IOException {
            this.port = port;
            this.key = key;
            this.drop = drop;
            this.written = written;
            listener = new ServerSocket(0, 1, InetAddress.getByName(HOST));
            relay = Thread.startVirtualThread(() -> {
                try (Socket client = listener.accept(); Socket db = new Socket(HOST, port)) {
                    client.setSoTimeout(15000);
                    db.setSoTimeout(15000);
                    Thread reply = Thread.startVirtualThread(() -> pump(db, client, Drop.REPLY));
                    pump(client, db, Drop.REQUEST);
                    reply.join();
                } catch (Exception e) {
                    intercepted.completeExceptionally(e);
                }
            });
        }

        void pump(Socket from, Socket to, Drop direction) {
            try (from; to) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = from.getInputStream().read(buf)) != -1) {
                    if (armed && direction == drop) {
                        if (drop == Drop.REPLY) {
                            // Withhold the response until a separate transaction sees the commit.
                            Verify.equal(inspect(port, key), written);
                        }
                        intercepted.complete(n);
                        return; // Close both ends without forwarding these bytes.
                    }
                    to.getOutputStream().write(buf, 0, n);
                }
            } catch (Exception | AssertionError e) {
                intercepted.completeExceptionally(e);
            }
        }

        Connection watch(Connection real) {
            return (Connection) Proxy.newProxyInstance(Connection.class.getClassLoader(),
                    new Class<?>[]{Connection.class}, (proxy, method, args) -> {
                        boolean committing = method.getName().equals("commit");
                        if (committing) {
                            // Both writes are already visible inside this transaction.
                            Verify.equal(read(real, key), written);
                            Verify.equal(armed, false);
                            armed = true;
                        }
                        try {
                            return method.invoke(real, args);
                        } catch (InvocationTargetException e) {
                            if (committing && e.getCause() instanceof SQLException ex) commitError = ex;
                            throw e.getCause();
                        }
                    });
        }

        public void close() throws Exception {
            listener.close();
            relay.join(5000);
            Verify.equal(relay.isAlive(), false);
        }
    }

    record CutResult(int code, Ledger observed) {}

    static CutResult interrupt(int port, String key, Drop drop, boolean settling) throws Exception {
        Ledger before = settling ? HELD : EMPTY;
        Ledger after = settling ? SETTLED : HELD;
        Verify.equal(inspect(port, key), before);
        int code;
        try (var link = new Link(port, key, drop, after);
             var c = open(link.listener.getLocalPort())) {
            // Prepare the driver's COMMIT command before enabling a cut.
            c.setAutoCommit(false);
            c.commit();
            c.setAutoCommit(true);
            Connection observed = link.watch(c);
            try {
                if (settling) Verify.settle(observed, key, "A", Verify.Result.SUCCESS);
                else Verify.reserve(observed, key, "A", 1);
                throw new AssertionError("commit unexpectedly returned");
            } catch (SQLException failure) {
                Verify.equal(link.intercepted.get(5, TimeUnit.SECONDS) > 0, true);
                Verify.equal(failure == link.commitError, true);
                code = failure.getErrorCode();
                Verify.equal(code, ErrorCode.CONNECTION_BROKEN_1);
            }
        }
        Ledger observed = inspect(port, key);
        Verify.equal(observed, drop == Drop.REQUEST ? before : after);
        return new CutResult(code, observed);
    }

    static void blocked(Connection c, String key) throws SQLException {
        try {
            Verify.reserve(c, key, "B", 2);
            throw new AssertionError("B accepted while A unresolved");
        } catch (IllegalStateException expected) {
            Verify.equal(expected.getMessage(), "another refund is unresolved");
        }
    }

    // Recovery uses the observed ledger, never the test's network direction.
    // EMPTY is only safe to reserve again with independent proof of no dispatch.
    static Verify.Attempt recoverA(Connection c, String key, Ledger observed, boolean neverSent)
            throws SQLException {
        if (HELD.equals(observed)) return observed.a();
        if (!EMPTY.equals(observed) || !neverSent) {
            throw new IllegalStateException("reconcile original request first");
        }
        return Verify.reserve(c, key, "A", 1);
    }

    static void exercise(int port, String key, Drop drop) throws Exception {
        CutResult reserve = interrupt(port, key, drop, false);
        boolean held = HELD.equals(reserve.observed());
        System.out.printf("PASS %s reserve commit error=%d: %s%n", drop, reserve.code(),
                held ? "A PENDING/333, slot A" : "A absent, slot empty");
        // This lab has sent nothing. Reuse the same application ID and quantity.
        try (var c = open(port)) {
            if (!held) {
                try {
                    recoverA(c, key, reserve.observed(), false);
                    throw new AssertionError("absence alone allowed retry");
                } catch (IllegalStateException expected) {
                    Verify.equal(expected.getMessage(), "reconcile original request first");
                }
                Verify.equal(inspect(port, key), EMPTY);
                System.out.println("PASS missing A without proof of no dispatch: retry refused");
            }
            Verify.equal(recoverA(c, key, reserve.observed(), true), HELD.a());
            Verify.equal(Verify.reserve(c, key, "A", 1), HELD.a());
            try {
                Verify.reserve(c, key, "A", 2);
                throw new AssertionError("A accepted with a different quantity");
            } catch (IllegalArgumentException expected) {
                Verify.equal(expected.getMessage(), "same request ID, different units");
            }
            Verify.equal(Verify.settle(c, key, "A", Verify.Result.UNKNOWN), false);
            blocked(c, key);
        }
        Verify.equal(inspect(port, key), HELD);
        CutResult settlement = interrupt(port, key, drop, true);
        boolean committed = SETTLED.equals(settlement.observed());
        try (var c = open(port)) {
            if (!committed) blocked(c, key);
            // SUCCESS is a fixed, synthetic, already verified result. No external refund call.
            boolean changed = Verify.settle(c, key, "A", Verify.Result.SUCCESS);
            Verify.equal(changed, !committed);
            Verify.equal(Verify.settle(c, key, "A", Verify.Result.SUCCESS), false);
            try {
                Verify.settle(c, key, "A", Verify.Result.FAILED);
                throw new AssertionError("terminal conflict accepted");
            } catch (IllegalStateException expected) {
                Verify.equal(expected.getMessage(), "conflicting terminal outcome");
            }
            Verify.equal(inspect(port, key), SETTLED);
            System.out.printf("PASS %s settle commit error=%d: %s, replay=%s/false%n",
                    drop, settlement.code(), committed ? "SUCCESS/333" : "PENDING/333", changed);
            Verify.equal(Verify.reserve(c, key, "B", 2), new Verify.Attempt(2, 667, "PENDING"));
            Verify.equal(Verify.settle(c, key, "B", Verify.Result.SUCCESS), true);
        }
        Verify.equal(inspect(port, key), FINAL);
        System.out.printf("PASS %s changed units + conflicting result refused, "
                + "UNKNOWN blocked B, total=3/1000%n", drop);
    }

    public static void main(String[] args) throws Exception {
        Verify.equal(System.getProperty("h2.bindAddress"), HOST);
        Path dir = Path.of(args[1]).toRealPath();
        String url = "jdbc:h2:file:" + dir.resolve("ledger") + ";DB_CLOSE_ON_EXIT=FALSE";
        try (var anchor = DriverManager.getConnection(url + ";WRITE_DELAY=0", "sa", PASSWORD);
             var stmt = anchor.createStatement()) {
            for (String sql : Files.readString(Path.of(args[0])).split(";"))
                if (!sql.isBlank()) stmt.execute(sql);
            Server server = Server.createTcpServer("-tcpPort", "0", "-tcpDaemon", "-ifExists",
                    "-baseDir", dir.toString()).start();
            try {
                System.out.println("H2 " + anchor.getMetaData().getDatabaseProductVersion());
                exercise(server.getPort(), "failure", Drop.REQUEST);
                exercise(server.getPort(), "late", Drop.REPLY);
            } finally {
                server.stop();
            }
        }
        try (var c = DriverManager.getConnection(url + ";IFEXISTS=TRUE", "sa", PASSWORD);
             var s = c.createStatement()) {
            c.setAutoCommit(false);
            for (String key : new String[]{"failure", "late"}) Verify.equal(read(c, key), FINAL);
            try (var results = s.executeQuery("SELECT line_id, COUNT(*), SUM(units), SUM(cents) "
                    + "FROM refund_attempt GROUP BY line_id ORDER BY line_id")) {
                for (String key : new String[]{"failure", "late"}) {
                    Verify.equal(results.next(), true);
                    Verify.equal(results.getString(1), key);
                    Verify.equal(results.getInt(2), 2);
                    Verify.equal(results.getInt(3), 3);
                    Verify.equal(results.getInt(4), 1000);
                }
                Verify.equal(results.next(), false);
            }
            c.rollback();
            System.out.println("PASS reopened file: both lines A=333 B=667, slots empty");
        }
    }
}
