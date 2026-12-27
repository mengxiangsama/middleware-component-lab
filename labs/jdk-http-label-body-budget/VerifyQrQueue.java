import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.util.Arrays;
import java.util.concurrent.*;

final class VerifyQrQueue {
    static void check(boolean ok) {
        if (!ok) throw new AssertionError("unexpected PDF admission");
    }

    static void verifyCode(LabelQueue.Issue issue, byte[] bytes) throws IOException {
        var result = LabelQr.check(bytes, issue.parcel(), issue.tracking(), issue.revision());
        if (result != LabelQr.Status.MATCH) throw new IOException("QR " + result);
    }

    public static void main(String[] args) throws Exception {
        var wrong = VerifyQr.label(1, "LABEL:P7:000031:1");
        var late = VerifyQr.label(1, "LABEL:P7:000031:3");
        var good = VerifyQr.label(1, "LABEL:P7:000031:4");
        var second = VerifyQueue.issue(2, wrong); // trusted file digest, wrong printed revision
        var third = VerifyQueue.issue(3, late);
        var fourth = VerifyQueue.issue(4, good);
        var gate = new VerifyQueue.Gate(1);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/wrong", x -> VerifyQueue.reply(x, 200, wrong, null));
        server.createContext("/late", x -> VerifyQueue.reply(x, 200, late, gate));
        server.createContext("/good", x -> VerifyQueue.reply(x, 200, good, null));
        var base = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        String url = "jdbc:h2:file:" + args[0] + ";LOCK_TIMEOUT=3000";
        var queue = new LabelQueue(url, VerifyQrQueue::verifyCode);
        server.start();
        try (var db = DriverManager.getConnection(url); var http = HttpClient.newHttpClient();
             var worker = Executors.newSingleThreadExecutor()) {
            VerifyQueue.initialize(db, Path.of(args[1]));
            queue.publish(second);
            try {
                queue.fetch(http, base.resolve("/wrong"), second, VerifyQueue.NORMAL);
                throw new AssertionError("wrong printed version admitted");
            } catch (IOException ex) {
                check("QR WRONG_ISSUE".equals(ex.getMessage()));
            }
            check(queue.lookup(second) == LabelQueue.Result.EMPTY);
            queue.publish(third);
            var response = worker.submit(() ->
                queue.fetch(http, base.resolve("/late"), third, VerifyQueue.NORMAL));
            try {
                check(gate.sent().await(3, TimeUnit.SECONDS));
                queue.publish(fourth);
            } finally {
                gate.open();
            }
            check(response.get(6, TimeUnit.SECONDS) == LabelQueue.Result.STALE);
            VerifyQueue.checkRows(db);
            check(queue.fetch(http, base.resolve("/good"), fourth, VerifyQueue.NORMAL) == LabelQueue.Result.QUEUED);
            check(queue.fetch(http, base.resolve("/good"), fourth, VerifyQueue.NORMAL) == LabelQueue.Result.REPLAY);
        } finally {
            server.stop(0);
        }
        try (var db = DriverManager.getConnection(url + ";IFEXISTS=TRUE");
             var st = db.createStatement();
             var rows = st.executeQuery("SELECT parcel,rev,state,payload FROM spool")) {
            check(rows.next() && "P7".equals(rows.getString(1)) && rows.getLong(2) == 4);
            check("READY".equals(rows.getString(3)) && Arrays.equals(good, rows.getBytes(4)));
            check(!rows.next());
        }
        System.out.println("HTTP PDF: wrong-QR=EMPTY late=STALE current=QUEUED retry=REPLAY reopen=1 READY v4");
        legacy(url, queue, fourth, good);
    }

    private static void legacy(String url, LabelQueue queue, LabelQueue.Issue fourth, byte[] good)
            throws Exception {
        var ticket = new LabelQueue.Ticket("desk-A", "request-4");
        var fifth = VerifyQueue.issue(5, good); // same file digest, QR still says revision 4
        var checked = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var paused = new LabelQueue(url, (issue, body) -> {
            verifyCode(issue, body);
            checked.countDown();
            try {
                if (!release.await(10, TimeUnit.SECONDS)) throw new IOException("release timeout");
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException(e);
            }
        });
        try (var worker = Executors.newSingleThreadExecutor()) {
            var handoff = worker.submit(() -> paused.claim(fourth, ticket));
            try {
                check(checked.await(5, TimeUnit.SECONDS));
                queue.publish(fifth);
            } finally {
                release.countDown();
            }
            var stale = handoff.get(5, TimeUnit.SECONDS);
            check(stale.decision() == LabelQueue.Decision.STALE && stale.payload() == null);
        }

        // Reproduce a legacy writer that validated bytes but not the rendered QR.
        var corrected = VerifyQr.label(1, "LABEL:P7:000031:6");
        var sixth = VerifyQueue.issue(6, corrected);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/legacy", x -> VerifyQueue.reply(x, 200, good, null));
        var uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/legacy");
        server.createContext("/corrected", x -> VerifyQueue.reply(x, 200, corrected, null));
        server.start();
        try (var http = HttpClient.newHttpClient()) {
            check(new LabelQueue(url).fetch(http, uri, fifth, VerifyQueue.NORMAL) == LabelQueue.Result.QUEUED);
            try {
                queue.claim(fifth, new LabelQueue.Ticket("desk-A", "request-5"));
                throw new AssertionError("legacy wrong QR delivered");
            } catch (java.sql.SQLException failure) {
                check(failure.getCause() instanceof IOException cause && "QR WRONG_ISSUE".equals(cause.getMessage()));
            }
            check(queue.lookup(fifth) == LabelQueue.Result.REPLAY);
            queue.publish(sixth);
            check(queue.fetch(http, uri.resolve("/corrected"), sixth, VerifyQueue.NORMAL) == LabelQueue.Result.QUEUED);
        } finally {
            server.stop(0);
        }
        var owner = new LabelQueue.Ticket("desk-B", "request-6");
        var first = queue.claim(sixth, owner);
        var replay = queue.claim(sixth, owner);
        check(first.decision() == LabelQueue.Decision.GRANTED && Arrays.equals(first.payload(), corrected));
        check(replay.decision() == LabelQueue.Decision.TAKEN && replay.payload() == null);
        check(owner.equals(replay.owner()));
        System.out.println("claim: replaced-after-check=STALE legacy-wrong-QR=blocked reissued=GRANTED retry=TAKEN bytes=0");
    }
}
