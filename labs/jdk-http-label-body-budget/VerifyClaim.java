import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.sql.*;
import java.util.Arrays;
import java.util.concurrent.*;
import org.h2.api.Trigger;

public class VerifyClaim {
    static final LabelQueue.Issue V3 = VerifyQueue.THIRD;
    static final LabelQueue.Issue V4 = VerifyQueue.issue(4, VerifyQueue.label("000031", 4));
    static final LabelQueue.Ticket A = new LabelQueue.Ticket("desk-A", "job-17");
    static final LabelQueue.Ticket B = new LabelQueue.Ticket("desk-B", "job-18");
    static final CountDownLatch wrote = new CountDownLatch(1);
    static final CountDownLatch resume = new CountDownLatch(1);
    static volatile int blocker;
    static boolean haltBeforeCommit;

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    // Test only. Pause a writer after the row change, while it still owns the parcel lock.
    public static final class Pause implements Trigger {
        public void fire(Connection c, Object[] before, Object[] after) throws SQLException {
            if (haltBeforeCommit) {
                check("CLAIMED".equals(after[2]), "unexpected write");
                Runtime.getRuntime().halt(71);
            }
            try (var s = c.createStatement(); var rs = s.executeQuery("SELECT SESSION_ID()")) {
                rs.next();
                blocker = rs.getInt(1);
            }
            wrote.countDown();
            try {
                check(resume.await(8, TimeUnit.SECONDS), "writer not released");
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new SQLException(e);
            }
        }
    }

    static void installPause(Connection db) throws SQLException {
        try (var s = db.createStatement()) {
            s.execute("CREATE TRIGGER pause_spool AFTER UPDATE ON spool FOR EACH ROW CALL 'VerifyClaim$Pause'");
        }
    }

    static void observeWait(Connection observer) throws Exception {
        long start = System.nanoTime();
        try (var s = observer.prepareStatement("""
                SELECT EXECUTING_STATEMENT FROM INFORMATION_SCHEMA.SESSIONS WHERE BLOCKER_ID=?
                """)) {
            s.setInt(1, blocker);
            while (System.nanoTime() - start < TimeUnit.SECONDS.toNanos(4)) {
                try (var rows = s.executeQuery()) {
                    while (rows.next()) {
                        String sql = rows.getString(1);
                        if (sql != null && sql.contains("FROM current_issue") && sql.contains("FOR UPDATE"))
                            return;
                    }
                }
                Thread.sleep(10);
            }
        }
        throw new AssertionError("no wait on the current issue");
    }

    static void granted(LabelQueue.Handoff h) {
        check(h.decision() == LabelQueue.Decision.GRANTED && A.equals(h.owner())
            && Arrays.equals(VerifyQueue.V3, h.payload()), "wrong grant");
    }

    static void noBytes(LabelQueue.Handoff h, LabelQueue.Decision decision) {
        check(h.decision() == decision && h.payload() == null, "unexpected handoff: " + h.decision());
        if (decision == LabelQueue.Decision.TAKEN) check(A.equals(h.owner()), "owner changed");
    }

    static boolean blocked(LabelQueue queue) throws SQLException {
        try {
            queue.publish(V4);
            return false;
        } catch (LabelQueue.ClaimInProgress expected) {
            return true;
        }
    }

    static void held(Connection db, LabelQueue queue) throws SQLException {
        noBytes(queue.claim(V3, A), LabelQueue.Decision.TAKEN);
        noBytes(queue.claim(V3, B), LabelQueue.Decision.TAKEN);
        queue.publish(V3);
        check(blocked(queue), "reissued after claim");
        check(queue.lookup(V3) == LabelQueue.Result.CLAIMED, "claim erased");
        VerifyQueue.checkRows(db, "2:VOID", "3:CLAIMED");
    }

    static void redownload(LabelQueue queue) throws Exception {
        var http = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        http.createContext("/same", x -> VerifyQueue.reply(x, 200, VerifyQueue.V3, null));
        http.start();
        try (var client = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY)
                .version(HttpClient.Version.HTTP_1_1).build()) {
            URI uri = URI.create("http://127.0.0.1:" + http.getAddress().getPort() + "/same");
            check(queue.fetch(client, uri, V3, VerifyQueue.NORMAL) == LabelQueue.Result.CLAIMED,
                "download reset the claim");
        } finally { http.stop(0); }
    }

    static void race(Connection db, LabelQueue queue, String mode) throws Exception {
        installPause(db);
        try (var pool = Executors.newFixedThreadPool(2)) {
            boolean replaceFirst = mode.equals("replace-first");
            var first = pool.submit(() -> {
                if (replaceFirst) { queue.publish(V4); return null; }
                return queue.claim(V3, A);
            });
            Future<?> second;
            try {
                check(wrote.await(4, TimeUnit.SECONDS), "first transaction did not update");
                second = mode.equals("claim-first") ? pool.submit(() -> blocked(queue))
                    : pool.submit(() -> queue.claim(V3, B));
                observeWait(db);
            } finally { resume.countDown(); }
            var h = first.get(5, TimeUnit.SECONDS);
            Object result = second.get(5, TimeUnit.SECONDS);
            if (replaceFirst) {
                noBytes((LabelQueue.Handoff) result, LabelQueue.Decision.STALE);
                noBytes(queue.claim(V4, B), LabelQueue.Decision.EMPTY);
                VerifyQueue.checkRows(db, "2:VOID", "3:VOID");
                System.out.println("replace-first wait=observed v3=STALE v4=EMPTY bytes=0");
            } else {
                granted(h);
                if (mode.equals("claim-first")) check(Boolean.TRUE.equals(result), "replacement escaped");
                else noBytes((LabelQueue.Handoff) result, LabelQueue.Decision.TAKEN);
                redownload(queue);
                held(db, queue);
                System.out.println(mode + " wait=observed grants=1 owner=desk-A replayBytes=0 replacement=blocked");
            }
        }
    }

    static void corrupt(Connection db, LabelQueue queue) throws SQLException {
        var wrongAccount = new LabelQueue.Issue("P7", 3, "C1", "shop-B", V3.reference(),
            V3.tracking(), V3.size(), V3.digest());
        noBytes(queue.claim(wrongAccount, A), LabelQueue.Decision.STALE);
        try (var s = db.prepareStatement("UPDATE spool SET payload=? WHERE rev=3")) {
            s.setBytes(1, VerifyQueue.label("000032", 3));
            check(s.executeUpdate() == 1, "fixture");
        }
        try {
            queue.claim(V3, A);
            throw new AssertionError("same-size corruption accepted");
        } catch (SQLException e) { check("queue conflict".equals(e.getMessage()), "wrong error"); }
        try (var s = db.createStatement(); var row = s.executeQuery(
                "SELECT state,station,request_id FROM spool WHERE rev=3")) {
            check(row.next() && "READY".equals(row.getString(1)) && row.getString(2) == null
                && row.getString(3) == null, "corrupt row claimed");
        }
        System.out.println("wrong-account=STALE equal-size-corruption=rejected owner=none");
    }

    public static void main(String[] args) throws Exception {
        String url = "jdbc:h2:file:" + args[1] + ";IFEXISTS=TRUE;LOCK_TIMEOUT=7000";
        LabelQueue queue = new LabelQueue(url);
        // Keep this connection open even after the worker commits and closes its own connection.
        try (var db = DriverManager.getConnection(url); var setup = db.createStatement()) {
            setup.execute("SET WRITE_DELAY 0");
            switch (args[0]) {
                case "replace-first", "claim-first", "two-desks" -> race(db, queue, args[0]);
                case "corrupt" -> corrupt(db, queue);
                case "before" -> {
                    haltBeforeCommit = true;
                    installPause(db);
                    queue.claim(V3, A);
                    throw new AssertionError("did not halt in transaction");
                }
                case "recover-before" -> {
                    setup.execute("DROP TRIGGER pause_spool");
                    VerifyQueue.checkRows(db, "2:VOID", "3:READY");
                    granted(queue.claim(V3, A));
                    held(db, queue);
                    System.out.println("halt-before-commit -> READY -> first grant=4096");
                }
                case "after" -> {
                    granted(queue.claim(V3, A));
                    Runtime.getRuntime().halt(72); // Before any printer call or external acknowledgement.
                }
                case "recover-after" -> {
                    held(db, queue);
                    System.out.println("halt-after-commit -> CLAIMED owner=desk-A replayBytes=0 review-required");
                }
                default -> throw new IllegalArgumentException(args[0]);
            }
        }
    }
}
