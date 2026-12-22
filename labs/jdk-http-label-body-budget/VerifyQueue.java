import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.*;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;

public class VerifyQueue {
    static final Duration NORMAL = Duration.ofSeconds(5);
    static final byte[] V1 = label("000031", 1);
    static final byte[] V2 = label("000031", 2);
    static final byte[] V3 = label("000031", 3);
    static final LabelQueue.Issue FIRST = issue(1, V1);
    static final LabelQueue.Issue SECOND = issue(2, V2);
    static final LabelQueue.Issue THIRD = issue(3, V3);

    static byte[] label(String tracking, int v) {
        String text = "P7|C1|shop-A|ref-" + v + "|" + tracking + "|dock-" + v;
        if (v == 3) text += " ".repeat(LabelQueue.LIMIT - 1 - text.length());
        return (text + "\n").getBytes(StandardCharsets.UTF_8);
    }

    static LabelQueue.Issue issue(int rev, byte[] data) {
        return new LabelQueue.Issue("P7", rev, "C1", "shop-A", "ref-" + rev, "000031",
            data.length, LabelQueue.sha256(data));
    }

    static void require(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
    }

    record Gate(CountDownLatch sent, CountDownLatch release) {
        Gate(int n) { this(new CountDownLatch(n), new CountDownLatch(1)); }
        void open() { release.countDown(); }
    }

    static void reply(HttpExchange x, int status, byte[] data, Gate gate) {
        try (x) {
            x.sendResponseHeaders(status, 0); // chunked, no Content-Length
            var out = x.getResponseBody();
            out.write(data, 0, 1);
            out.flush();
            if (gate != null) {
                gate.sent().countDown();
                require(gate.release().await(10, TimeUnit.SECONDS), "gate timed out");
            }
            out.write(data, 1, data.length - 1);
        } catch (IOException e) {
            // The client may abandon a stalled or oversized response.
            if (gate == null && data.length <= LabelQueue.LIMIT) throw new RuntimeException(e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    static void initialize(Connection c, Path ddl) throws Exception {
        try (var st = c.createStatement()) {
            for (String sql : Files.readString(ddl).split(";"))
                if (!sql.isBlank()) st.execute(sql);
        }
        try (var st = c.prepareStatement(
                "INSERT INTO current_issue VALUES ('P7',1,'C1','shop-A','ref-1','000031',?,?)")) {
            st.setInt(1, V1.length);
            st.setString(2, FIRST.digest());
            st.executeUpdate();
        }
    }

    static void checkRows(Connection c, String... expected) throws SQLException {
        var actual = new ArrayList<String>();
        try (var st = c.createStatement();
             var rs = st.executeQuery("SELECT parcel,rev,state,payload FROM spool ORDER BY rev")) {
            while (rs.next()) {
                int v = rs.getInt(2);
                require("P7".equals(rs.getString(1)) && Arrays.equals(rs.getBytes(4), label("000031", v)),
                    "wrong parcel or bytes");
                actual.add(v + ":" + rs.getString(3));
            }
        }
        require(actual.equals(List.of(expected)), "spool=" + actual);
    }

    static void rejected(LabelQueue queue, HttpClient http, URI uri, String reason) throws Exception {
        try {
            queue.fetch(http, uri, FIRST, NORMAL);
            throw new AssertionError("accepted " + uri.getPath());
        } catch (IOException e) {
            require(reason.equals(e.getMessage()), "unexpected failure: " + e);
        }
    }

    static void exercise(Connection db, LabelQueue queue) throws Exception {
        var stall = new Gate(1);
        var inFlight = new Gate(1);
        var both = new Gate(2);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        try (var workers = Executors.newVirtualThreadPerTaskExecutor();
             var http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)
                     .proxy(HttpClient.Builder.NO_PROXY).build()) {
            server.setExecutor(workers);
            server.createContext("/short", x -> reply(x, 200, Arrays.copyOf(V1, V1.length - 1), null));
            server.createContext("/wrong", x -> reply(x, 200, label("000032", 1), null));
            server.createContext("/encoded", x -> {
                x.getResponseHeaders().set("Content-Encoding", "gzip");
                reply(x, 200, V1, null);
            });
            server.createContext("/unavailable", x -> reply(x, 503, V1, null));
            server.createContext("/oversize", x -> reply(x, 200, new byte[LabelQueue.LIMIT + 1], null));
            server.createContext("/stall", x -> reply(x, 200, V1, stall));
            server.createContext("/old", x -> reply(x, 200, V1, inFlight));
            server.createContext("/race", x -> reply(x, 200, V2, both));
            server.createContext("/current", x -> reply(x, 200, V3, null));
            server.start();
            URI base = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
            try {
                rejected(queue, http, base.resolve("/short"), "label mismatch");
                rejected(queue, http, base.resolve("/wrong"), "label mismatch");
                rejected(queue, http, base.resolve("/encoded"), "unexpected response");
                rejected(queue, http, base.resolve("/unavailable"), "unexpected response");
                try {
                    queue.fetch(http, base.resolve("/oversize"), FIRST, NORMAL);
                    throw new AssertionError("oversized label");
                } catch (ExecutionException e) {
                    require(e.getCause() instanceof LabelQueue.TooLarge, "unexpected overflow: " + e);
                }
                try {
                    queue.fetch(http, base.resolve("/stall"), FIRST, Duration.ofMillis(900));
                    throw new AssertionError("timeout ignored");
                } catch (TimeoutException expected) {
                    require(stall.sent().getCount() == 0, "first byte never sent");
                } finally { stall.open(); }
                checkRows(db);
                System.out.println("short wrong-ticket encoding 503 chunked-4097 stalled-200 -> rows=0");

                var late = workers.submit(() -> queue.fetch(http, base.resolve("/old"), FIRST, NORMAL));
                try {
                    require(inFlight.sent().await(3, TimeUnit.SECONDS), "old issue never started");
                    queue.publish(SECOND); // Same parcel and tracking string, new issuance.
                } finally { inFlight.open(); }
                require(late.get(6, TimeUnit.SECONDS) == LabelQueue.Result.STALE, "late old label");
                checkRows(db);
                System.out.println("tracking=000031 v1 in flight -> v2 published -> v1 STALE rows=0");

                Callable<LabelQueue.Result> task = () -> queue.fetch(http, base.resolve("/race"), SECOND, NORMAL);
                var a = workers.submit(task);
                var b = workers.submit(task);
                try {
                    require(both.sent().await(3, TimeUnit.SECONDS), "two requests not in flight");
                } finally { both.open(); }
                var outcomes = Set.of(a.get(6, TimeUnit.SECONDS), b.get(6, TimeUnit.SECONDS));
                require(outcomes.equals(Set.of(LabelQueue.Result.QUEUED, LabelQueue.Result.REPLAY)), "race");
                queue.publish(SECOND);
                try {
                    queue.publish(issue(2, V3));
                    throw new AssertionError("conflicting same revision");
                } catch (SQLException e) { require("conflicting issue".equals(e.getMessage()), "wrong error"); }
                checkRows(db, "2:READY");
                System.out.println("v2 concurrent=QUEUED+REPLAY conflict=rejected spool=[2:READY]");

                // Make the second statement fail after the invalidation, then check atomic rollback.
                try (var st = db.createStatement()) {
                    st.execute("ALTER TABLE current_issue ADD CONSTRAINT fixture CHECK(rev < 3)");
                    try {
                        queue.publish(THIRD);
                        throw new AssertionError("failed publication committed");
                    } catch (SQLException e) { require("23513".equals(e.getSQLState()), "wrong failure: " + e); }
                    checkRows(db, "2:READY");
                    require(queue.lookup(SECOND) == LabelQueue.Result.REPLAY, "old issue lost");
                    st.execute("ALTER TABLE current_issue DROP CONSTRAINT fixture");
                }

                queue.publish(THIRD);
                checkRows(db, "2:VOID");
                require(queue.lookup(SECOND) == LabelQueue.Result.STALE, "obsolete receipt reused");
                require(queue.lookup(THIRD) == LabelQueue.Result.EMPTY, "expected new download");
                queue.fetch(http, base.resolve("/current"), THIRD, NORMAL); // Caller loses the return value.
                checkRows(db, "2:VOID", "3:READY");
                System.out.println("rollback=[2:READY] replacement=[2:VOID] downloaded=[2:VOID, 3:READY]");
            } finally {
                stall.open(); inFlight.open(); both.open();
                server.stop(0);
            }
        }
    }

    public static void main(String[] args) throws Exception {
        boolean first = args[0].equals("exercise");
        String url = "jdbc:h2:file:" + args[1] + ";LOCK_TIMEOUT=3000" + (first ? "" : ";IFEXISTS=TRUE");
        var queue = new LabelQueue(url);
        try (var db = DriverManager.getConnection(url)) {
            if (first) {
                initialize(db, Path.of(args[2]));
                exercise(db, queue);
            } else {
                try {
                    queue.publish(SECOND);
                    throw new AssertionError("restored an older issue");
                } catch (SQLException e) { require("conflicting issue".equals(e.getMessage()), "wrong error"); }
                require(V3.length == 4096, "missing exact-limit test");
                require(queue.lookup(THIRD) == LabelQueue.Result.REPLAY, "missing receipt");
                require(queue.lookup(SECOND) == LabelQueue.Result.STALE, "obsolete receipt");
                checkRows(db, "2:VOID", "3:READY");
                System.out.println("new JVM without HTTP -> v2 rejected v3 REPLAY bytes=4096 ready=1");
            }
        }
    }
}
