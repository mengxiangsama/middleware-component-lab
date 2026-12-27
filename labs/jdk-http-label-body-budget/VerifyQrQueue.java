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
    }
}
