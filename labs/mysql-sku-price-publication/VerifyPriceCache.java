import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

class VerifyPriceCache {
    static final BigDecimal OFFER = new BigDecimal("17.49");
    static final BigDecimal CHEAPER = new BigDecimal("3.50");

    static void check(boolean ok, String what) {
        PriceResponse.check(ok, what);
    }

    static void expect(PriceCache.Page page, long version, String first, String third) {
        check(page.generation() == version, "unexpected catalog generation");
        PriceResponse.expectJson(page.cards(), first, "0.00", third);
    }

    static long scalar(Connection db, String sql) throws Exception {
        try (var q = db.createStatement(); var rows = q.executeQuery(sql)) {
            check(rows.next(), "missing scalar");
            return rows.getLong(1);
        }
    }

    @FunctionalInterface
    interface Attempt {
        void run() throws Exception;
    }

    static void unavailable(Attempt action) throws Exception {
        try {
            action.run();
            throw new AssertionError("missing revision must stop the request");
        } catch (PriceCache.MissingRevision expected) {
            // No fallback to a resident page.
        }
    }

    static void competingWriters(PriceCache prices, Connection observer) throws Exception {
        String waiting = """
            SELECT COUNT(*)
            FROM performance_schema.data_lock_waits w
            JOIN performance_schema.data_locks l ON l.ENGINE=w.ENGINE
                AND l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
            JOIN performance_schema.threads owner ON owner.THREAD_ID=w.BLOCKING_THREAD_ID
            WHERE l.OBJECT_SCHEMA='price_dto' AND l.OBJECT_NAME='price_catalog_revision'
              AND l.INDEX_NAME='PRIMARY' AND l.LOCK_STATUS='WAITING' AND owner.PROCESSLIST_ID=?
            """;
        try (var pool = Executors.newSingleThreadExecutor(); var first = PriceResponse.db()) {
            first.setAutoCommit(false);
            try {
                check(PriceCache.stage(first, 103, 2, new BigDecimal("6.75"), true), "first edit");
                var second = pool.submit(() -> PriceCache.publish(301, 2, OFFER, true));
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
                try (var probe = observer.prepareStatement(waiting)) {
                    probe.setLong(1, scalar(first, "SELECT CONNECTION_ID()"));
                    while (true) {
                        try (var rows = probe.executeQuery()) {
                            if (rows.next() && rows.getLong(1) > 0) break;
                        }
                        check(!second.isDone() && System.nanoTime() < deadline, "no revision row wait");
                        Thread.sleep(15);
                    }
                }
                expect(prices.read(), 5, "3.50", null);
                first.commit();
                check(second.get(6, TimeUnit.SECONDS), "second edit");
            } catch (Exception | AssertionError failure) {
                first.rollback();
                throw failure;
            }
        }
        expect(prices.read(), 7, "6.75", "17.49");
        expect(prices.read(), 7, "6.75", "17.49");
        System.out.println("PASS second SKU writer waits on revision row; v5 during wait, v7 = 6.75 / 0.00 / 17.49");
    }

    public static void main(String[] args) throws Exception {
        String query = Files.readString(Path.of(args[0]));
        var paused = new CountDownLatch(1);
        var resume = new CountDownLatch(1);
        var loads = new AtomicInteger();
        var prices = new PriceCache(db -> {
            if (loads.incrementAndGet() == 1) {
                paused.countDown(); // Old request has read its revision, but has not run MIN yet.
                check(resume.await(12, TimeUnit.SECONDS), "old reader not resumed");
            }
            return PriceResponse.read(db, query);
        });
        Cache<String, PriceCache.Page> unversioned = Caffeine.newBuilder().maximumSize(4).build();
        String maxVersion = "SELECT MAX(price_version) FROM sku";
        try (var observer = PriceResponse.db(); var worker = Executors.newSingleThreadExecutor()) {
            check(observer.getMetaData().getDatabaseProductVersion().startsWith("8.0.46"), "server");
            check(observer.getMetaData().getDriverVersion().contains("8.4.0"), "driver");
            check(scalar(observer, maxVersion) == 1, "initial max");
            var initial = new PriceCache.Page(1, PriceResponse.read(observer, query));
            expect(initial, 1, "19.99", null);
            unversioned.put("public", initial);
            var slow = worker.submit(prices::read);
            try {
                check(paused.await(6, TimeUnit.SECONDS), "reader did not start");
                check(PriceCache.publish(301, 0, OFFER, true), "first publication");
                check(scalar(observer, maxVersion) == 1, "MAX changed unexpectedly");
                unversioned.invalidate("public");
                check(unversioned.getIfPresent("public") == null, "old value not cleared");
                var current = prices.read();
                expect(current, 2, "19.99", "17.49");
                unversioned.put("public", current);
            } finally {
                resume.countDown();
            }
            var late = slow.get(8, TimeUnit.SECONDS);
            expect(late, 1, "19.99", null);
            unversioned.put("public", late);
            expect(unversioned.getIfPresent("public"), 1, "19.99", null);
            expect(prices.read(), 2, "19.99", "17.49");
            check(loads.get() == 2, "late fill forced another aggregate");
            System.out.println("PASS MAX(price_version) stays 1; single key: null -> evict -> 17.49 -> late null");
            System.out.println("PASS late v1 reads null after v2 commit; new request keeps 17.49; aggregates=2");

            check(!PriceCache.publish(301, 0, BigDecimal.ONE, true), "stale edit accepted");
            try (var writer = PriceResponse.db()) {
                writer.setAutoCommit(false);
                try {
                    check(PriceCache.stage(writer, 103, 1, CHEAPER, true), "stage cheaper SKU");
                    PriceResponse.expectJson(PriceResponse.read(writer, query), "3.50", "0.00", "17.49");
                    expect(prices.read(), 2, "19.99", "17.49");
                } finally {
                    writer.rollback();
                }
            }
            PriceResponse.expectJson(PriceResponse.read(observer, query), "19.99", "0.00", "17.49");
            expect(prices.read(), 2, "19.99", "17.49");
            check(loads.get() == 2, "rollback invalidated the page");
            System.out.println("PASS stale edit rejected; staged 3.50 invisible; rollback keeps v2 and 19.99");

            check(PriceCache.publish(301, 1, OFFER, false), "unlist");
            expect(prices.read(), 3, "19.99", null);
            expect(prices.read(), 3, "19.99", null);
            check(loads.get() == 3, "unpriced page not cached");
            System.out.println("PASS unlisting v3: 19.99 / 0.00 / explicit null; repeated read hits v3");

            // Fault injection on the disposable database. Keep the warm cache in place.
            try (var q = observer.createStatement()) {
                check(q.executeUpdate("DELETE FROM price_catalog_revision WHERE scope_id=1") == 1, "fault");
                unavailable(prices::read);
                unavailable(() -> PriceCache.publish(103, 1, CHEAPER, true));
                check(scalar(observer, "SELECT price_version FROM sku WHERE id=103") == 1, "partial edit");
                PriceResponse.expectJson(PriceResponse.read(observer, query), "19.99", "0.00", null);
                // Test operator has verified the source and knows the highest prior version is 3.
                check(q.executeUpdate("INSERT INTO price_catalog_revision VALUES (1,4)") == 1, "repair");
            }
            expect(prices.read(), 4, "19.99", null);
            check(PriceCache.publish(103, 1, CHEAPER, true), "publish corrected price");
            expect(prices.read(), 5, "3.50", null);
            check(loads.get() == 5, "unexpected aggregate count after repair");
            System.out.println("PASS missing revision blocks warm read and rolls back SKU; repaired v4, v5 minimum=3.50");
            competingWriters(prices, observer);
            check(loads.get() == 6, "only v7 needs a new aggregate");
        }
    }
}
