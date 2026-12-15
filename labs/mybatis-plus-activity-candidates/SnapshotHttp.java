import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.Collections;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import javax.sql.DataSource;

/** Loopback fixture. The upstream result, authenticated scope and business clock are synthetic. */
final class SnapshotHttp implements AutoCloseable {
    static final long T = 1_800_000_000_000L;
    static final Snapshot.Scope OWNER = new Snapshot.Scope(42, "compose:asc:v1", 1);
    static final List<Long> INITIAL = List.of(106L, 102L, 102L, 101L, 103L, 104L, 105L, 999L);
    record Input(Snapshot.Scope scope, long now, List<Long> candidates) {}

    private final HttpServer server;
    private final Snapshot store;
    private volatile Input input = new Input(OWNER, T, INITIAL);

    SnapshotHttp(DataSource ds) throws IOException {
        store = new Snapshot(ds);
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/views", this::handle);
        server.start();
    }

    @Override public void close() { server.stop(0); }

    private static void reply(HttpExchange x, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.US_ASCII);
        x.getResponseHeaders().set("Cache-Control", "no-store");
        x.sendResponseHeaders(status, bytes.length);
        x.getResponseBody().write(bytes);
    }

    private void handle(HttpExchange x) throws IOException {
        try (x) {
            var request = input;
            var path = x.getRequestURI().getRawPath();
            Snapshot.Page page;
            boolean create = x.getRequestMethod().equals("POST") && path.equals("/views");
            try {
                if (x.getRequestURI().getRawQuery() != null) throw new IllegalArgumentException();
                if (create) {
                    page = store.create(request.scope(), request.now(), request.candidates());
                } else if (x.getRequestMethod().equals("GET")
                        && path.matches("/views/[a-f0-9-]{36}/[0-9]{1,10}")) {
                    String[] parts = path.split("/");
                    page = store.read(request.scope(), UUID.fromString(parts[2]),
                            Integer.parseInt(parts[3]), request.now());
                } else {
                    throw new IllegalArgumentException();
                }
            } catch (Snapshot.Unavailable e) {
                reply(x, 404, "unavailable");
                return;
            } catch (IllegalArgumentException e) {
                reply(x, 400, "invalid");
                return;
            } catch (IllegalStateException | SQLException | org.apache.ibatis.exceptions.PersistenceException e) {
                reply(x, 503, "failed");
                return;
            }
            reply(x, create ? 201 : 200, page.version() + " " + page.total() + " " + page.ids());
        }
    }

    private static void eq(Object actual, Object expected) {
        if (!Objects.equals(actual, expected))
            throw new AssertionError("expected " + expected + ", got " + actual);
    }

    private String call(String path, int status) throws IOException {
        var url = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + path).toURL();
        var http = (HttpURLConnection) url.openConnection(Proxy.NO_PROXY);
        try {
            http.setConnectTimeout(2000);
            http.setReadTimeout(5000);
            http.setInstanceFollowRedirects(false);
            http.setRequestProperty("Connection", "close");
            http.setRequestMethod(path.equals("/views") ? "POST" : "GET");
            eq(http.getResponseCode(), status);
            eq(http.getHeaderField("Cache-Control"), "no-store");
            try (var in = status >= 400 ? http.getErrorStream() : http.getInputStream()) {
                return new String(in.readAllBytes(), StandardCharsets.US_ASCII);
            }
        } finally {
            http.disconnect();
        }
    }

    private UUID create(String expected) throws IOException {
        var body = call("/views", 201);
        UUID id = UUID.fromString(body.split(" ")[0]);
        eq(body, id + " " + expected);
        return id;
    }

    private void page(UUID id, int number, String expected) throws IOException {
        eq(call("/views/" + id + "/" + number, 200), id + " " + expected);
    }

    private void unavailable(UUID id) throws IOException {
        eq(call("/views/" + id + "/1", 404), "unavailable");
    }

    private static void counts(DataSource ds, int heads, int items) throws SQLException {
        try (var c = ds.getConnection(); var s = c.createStatement();
             var rs = s.executeQuery("SELECT (SELECT COUNT(*) FROM activity_view),"
                     + " (SELECT COUNT(*) FROM activity_view_item)")) {
            eq(rs.next(), true);
            eq(rs.getInt(1), heads);
            eq(rs.getInt(2), items);
        }
    }

    private static void rollback(DataSource ds) throws SQLException {
        try (var c = ds.getConnection(); var s = c.createStatement()) {
            s.execute("""
                    CREATE TRIGGER fail_last BEFORE INSERT ON activity_view_item FOR EACH ROW
                    BEGIN
                      IF NEW.ordinal_no = 3 AND (SELECT COUNT(*) FROM activity_view_item) = 2 THEN
                        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'third item rejected';
                      END IF;
                    END
                    """);
            try {
                new Snapshot(ds).create(OWNER, T, INITIAL);
                throw new AssertionError("expected final row rejection");
            } catch (SQLException ex) {
                eq(ex.getSQLState(), "45000");
                eq(ex.getMessage().contains("third item rejected"), true);
            }
            counts(ds, 0, 0);
            s.execute("DROP TRIGGER fail_last");
        }
        System.out.println("PASS rollback: third item rejected after two inserts, 0 headers and 0 items");
    }

    private static void parallelRefresh(DataSource ds) throws Exception {
        var scope = new Snapshot.Scope(42, OWNER.filter(), 2);
        try (var a = new SnapshotHttp(ds); var b = new SnapshotHttp(ds);
             var clients = java.util.concurrent.Executors.newFixedThreadPool(2)) {
            // Independent listeners stand in for two tabs on the same account.
            a.input = new Input(scope, T, INITIAL);
            b.input = new Input(scope, T, List.of(102L));
            var together = new java.util.concurrent.CyclicBarrier(2);
            var left = clients.submit(() -> {
                together.await(5, java.util.concurrent.TimeUnit.SECONDS);
                return a.create("3 [101, 102]");
            });
            var right = clients.submit(() -> {
                together.await(5, java.util.concurrent.TimeUnit.SECONDS);
                return b.create("1 [102]");
            });
            UUID v1 = left.get();
            UUID v2 = right.get();
            eq(v1.equals(v2), false);
            counts(ds, 2, 4);
            b.page(v1, 2, "3 [106]");
            a.page(v2, 1, "1 [102]");
            b.page(v1, Integer.MAX_VALUE, "3 []");
            eq(a.store.purge(T + Snapshot.TTL_MS), 2);
            counts(ds, 0, 0);
        }
        System.out.println("PASS parallel: two clients, distinct versions, other listener reads tail [106] and first [102]");
    }

    private void live(DataSource ds, Long... expected) {
        try (var session = Verify.factory(ds).openSession(true)) {
            var actual = Verify.restricted(session.getMapper(Verify.GiftMapper.class),
                    input.now(), input.candidates());
            eq(actual, List.of(expected));
        }
    }

    private void changeAndRead(DataSource ds, UUID original) throws Exception {
        live(ds, 101L, 102L, 106L);
        try (var c = ds.getConnection(); var s = c.createStatement()) {
            eq(c.getAutoCommit(), true);
            eq(s.executeUpdate("UPDATE compose_gift SET enabled=0 WHERE id=102"), 1);
        }
        // Same candidates and instant. Only the enabled flag changed at this point.
        live(ds, 101L, 106L);
        System.out.println("PASS delisting: fixed clock and candidates, [101, 102, 106] becomes [101, 106]");
        input = new Input(OWNER, T + 1, List.of(101L, 104L, 106L));
        live(ds, 101L, 104L, 106L);
        page(original, 2, "3 [102]");
        input = new Input(OWNER, T + 2, List.of(104L));
        live(ds, 104L);
        page(original, 3, "3 [106]");
        System.out.println("PASS live: reselect gives [101, 104, 106] then [104], offsets would show [104] then []");
        var fresh = create("1 [104]");
        eq(fresh.equals(original), false);
        page(fresh, 2, "1 []");
        page(original, 4, "3 []");
        page(original, 2, "3 [102]");
        counts(ds, 2, 4);
        System.out.println("PASS HTTP: original 3 [101] [102] [106], refresh 1 [104], old page 2 replayed");

        try (var c = ds.getConnection(); var ps = c.prepareStatement("""
                SELECT id FROM compose_gift WHERE id=? AND enabled=1 AND start_ms<=?
                AND (end_ms IS NULL OR end_ms>=?)
                """)) {
            ps.setLong(1, 102);
            ps.setLong(2, T + 2);
            ps.setLong(3, T + 2);
            try (var rs = ps.executeQuery()) { eq(rs.next(), false); }
        }
        System.out.println("PASS current: old 102 still listed, current enabled/window check excludes it");

        for (var other : List.of(new Snapshot.Scope(43, OWNER.filter(), 1),
                                 new Snapshot.Scope(42, "compose:desc:v1", 1),
                                 new Snapshot.Scope(42, OWNER.filter(), 2))) {
            input = new Input(other, T + 2, INITIAL);
            unavailable(original);
        }
        input = new Input(OWNER, T + 2, null);
        unavailable(UUID.randomUUID());
        eq(call("/views/" + original + "/0", 400), "invalid");
        page(original, 3, "3 [106]");
        eq(call("/views", 503), "failed");
        input = new Input(OWNER, T + 2, Collections.nCopies(201, 104L));
        eq(call("/views", 400), "invalid");
        counts(ds, 2, 4);
        System.out.println("PASS scope: wrong viewer/filter/size or missing version 404, old page survives upstream failure");

        input = new Input(OWNER, T + 2, List.of());
        var empty = create("0 []");
        input = new Input(OWNER, T + 3, List.of(104L));
        page(empty, 1, "0 []");
        counts(ds, 3, 4);
        System.out.println("PASS empty: saved total 0, later candidates cannot widen it; 201 input IDs rejected");

        long expiry = T + Snapshot.TTL_MS;
        input = new Input(OWNER, expiry - 1, List.of(104L));
        page(original, 2, "3 [102]");
        // Hold a plain read view at expiry-1. A second connection purges at the exact deadline.
        try (var reader = ds.getConnection()) {
            reader.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
            reader.setAutoCommit(false);
            int total = Snapshot.header(reader, OWNER, original, expiry - 1);
            eq(total, 3);
            input = new Input(OWNER, expiry, List.of(104L));
            unavailable(original);
            eq(store.purge(expiry), 1);
            eq(store.purge(expiry), 0);
            counts(ds, 2, 1);
            eq(Snapshot.slice(reader, original, total, 3, 1).ids(), List.of(106L));
            reader.commit();
        }
        unavailable(original);
        page(fresh, 1, "1 [104]");
        System.out.println("PASS expiry: 404 at cutoff, purge 1 then 0, in-flight RR sees [106], refresh survives");

        try (var c = ds.getConnection(); var ps = c.prepareStatement(
                "DELETE FROM activity_view_item WHERE version_id=? AND ordinal_no=1")) {
            ps.setString(1, fresh.toString());
            eq(ps.executeUpdate(), 1);
        }
        eq(call("/views/" + fresh + "/1", 503), "failed");
        eq(store.purge(expiry + 2), 2);
        counts(ds, 0, 0);
        System.out.println("PASS damaged: missing item returns 503, no version switch, final counts 0/0");
    }

    public static void main(String[] args) throws Exception {
        var ds = Verify.dataSource();
        rollback(ds);
        parallelRefresh(ds);
        UUID original;
        try (var first = new SnapshotHttp(ds)) {
            original = first.create("3 [101]");
            counts(ds, 1, 3);
        }
        // A new HTTP listener, MyBatis factory and unpooled connections use the same database.
        try (var next = new SnapshotHttp(ds)) {
            next.changeAndRead(ds, original);
        }
    }
}
