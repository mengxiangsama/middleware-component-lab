package io.github.middlewarelab.caffeinebulk;

import com.github.benmanes.caffeine.cache.Caffeine;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;
import java.util.OptionalInt;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

class PublishedPricePageTest {
    private final JdbcDataSource source = new JdbcDataSource();
    private final List<String> pair = List.of("A", "B");
    private Connection writer;
    private PublishedPricePage page;

    @BeforeEach void open() throws SQLException {
        source.setURL("jdbc:h2:mem:" + UUID.randomUUID() + ";LOCK_TIMEOUT=10000;QUERY_STATISTICS=TRUE");
        writer = source.getConnection();
        seed(writer, 10);
        writer.setAutoCommit(false);
        page = new PublishedPricePage(source::getConnection);
    }

    private static void seed(Connection db, long generation) throws SQLException {
        try (var sql = db.createStatement()) {
            sql.execute("CREATE TABLE price_head (id INT PRIMARY KEY, generation BIGINT NOT NULL CHECK(generation > 0), revision BIGINT NOT NULL CHECK(revision > 0))");
            sql.execute("INSERT INTO price_head VALUES (1, " + generation + ", 1)");
            sql.execute("CREATE TABLE product_price (sku VARCHAR(32) PRIMARY KEY, cents INT CHECK(cents >= 0))");
            sql.execute("INSERT INTO product_price VALUES ('A',4900), ('B',5200), ('C',9900), ('FREE',0)");
        }
    }

    @Test void sameRevisionOnReplacementDatabase() throws SQLException {
        var replacement = new JdbcDataSource();
        replacement.setURL("jdbc:h2:mem:" + UUID.randomUUID());
        try (var keep = replacement.getConnection(); var sql = keep.createStatement()) {
            seed(keep, 11);
            assertEquals(2, sql.executeUpdate("UPDATE product_price SET cents=cents+2000 WHERE sku IN ('A','B')"));
            var expected = Map.of("A", OptionalInt.of(6900), "B", OptionalInt.of(7200));
            for (boolean full : List.of(false, true)) {
                var opens = new AtomicInteger();
                // First two connections warm the old cache. Switch before head read or before refill.
                var reader = new PublishedPricePage(() ->
                        opens.incrementAndGet() <= (full ? 2 : 3)
                                ? source.getConnection() : replacement.getConnection());
                var warm = reader.read(full ? pair : List.of("A"));
                assertEquals(OptionalInt.of(4900), warm.bySku().get("A"));
                var current = reader.read(pair);
                assertEquals(expected, current.bySku());
                assertEquals(10L, warm.generation());
                assertEquals(11L, current.generation());
                assertEquals(1L, current.revision());
                assertEquals(warm.revision(), current.revision());
                assertEquals(full ? 4 : 6, opens.get());
                assertEquals(current, reader.read(pair));
                assertEquals(full ? 5 : 7, opens.get());
                System.out.println("cutover v1 " + (full ? "full" : "partial") + " A=6900 B=7200");
            }
        }
    }

    @AfterEach void close() throws SQLException {
        try (var connection = writer) {
            connection.rollback();
        }
    }

    // The first UPDATE acquires the very same head row the loader locks.
    private void stage() throws SQLException {
        try (var sql = writer.createStatement()) {
            assertEquals(1, sql.executeUpdate("UPDATE price_head SET revision=revision+1 WHERE id=1"));
            assertEquals(2, sql.executeUpdate("UPDATE product_price SET cents=cents+1000 WHERE sku IN ('A','B')"));
            assertEquals(1, sql.executeUpdate("UPDATE product_price SET cents=NULL WHERE sku='C'"));
        }
    }

    private long scalar(String sql) throws SQLException {
        try (var query = writer.createStatement(); var rows = query.executeQuery(sql)) {
            assertTrue(rows.next());
            return rows.getLong(1);
        }
    }

    private long details() throws SQLException {
        return scalar("SELECT SUM(EXECUTION_COUNT) FROM INFORMATION_SCHEMA.QUERY_STATISTICS "
                + "WHERE SQL_STATEMENT LIKE 'SELECT sku, cents FROM product_price WHERE sku IN (%' "
                + "OR SQL_STATEMENT LIKE 'SELECT r.requested, p.sku, p.cents FROM product_price p %'");
    }

    @Test void oneMissQueryCanStillMixTwoCommittedReleases() throws SQLException {
        var plain = Caffeine.newBuilder().maximumSize(100)
                .build(new ProductPriceBatchTest.PriceLoader(source));
        plain.getAll(List.of("A"));
        stage();
        writer.commit();
        var mixed = plain.getAll(pair);
        assertEquals(Map.of("A", 4900, "B", 6200), mixed);
        assertEquals(2, details());
        System.out.println("SKU only: A=4900 B=6200 (never published together)");
    }

    @Test void reloadsOldHitsAndPreservesWithdrawnFreeAndUnknown() throws SQLException {
        var initial = page.read(List.of("A", "A", "C"));
        assertEquals(1L, initial.revision());
        assertEquals(Map.of("A", OptionalInt.of(4900), "C", OptionalInt.of(9900)), initial.bySku());
        assertEquals(1, details());
        stage();
        writer.commit();
        var current = page.read(List.of("A", "B", "C", "FREE", "UNKNOWN"));
        assertEquals(2L, current.revision());
        assertEquals(Map.of("A", OptionalInt.of(5900), "B", OptionalInt.of(6200),
                "C", OptionalInt.empty(), "FREE", OptionalInt.of(0)), current.bySku());
        assertEquals(2, details());
        assertEquals(current, page.read(List.of("A", "B", "C", "FREE")));
        assertEquals(2, details());
        assertEquals(current, page.read(List.of("A", "B", "C", "FREE", "UNKNOWN")));
        assertEquals(3, details()); // no negative cache for a missing row
        System.out.println("v2 A=5900 B=6200 C=withdrawn FREE=0 UNKNOWN=absent; detail counts 1/2/2/3");
    }

    @Test void commitDuringPartialHitRetriesTheWholePage() throws Exception {
        race(true);
    }

    @Test void rollbackDuringPartialHitKeepsTheOldPair() throws Exception {
        race(false);
    }

    private void race(boolean commit) throws Exception {
        assertEquals(1L, page.read(List.of("A")).revision());
        stage();
        var pool = Executors.newSingleThreadExecutor();
        try {
            var read = pool.submit(() -> page.read(pair));
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            while (scalar("SELECT COUNT(*) FROM INFORMATION_SCHEMA.SESSIONS WHERE BLOCKER_ID=SESSION_ID()") == 0) {
                if (read.isDone()) fail("reader finished before publication: " + read.get());
                if (System.nanoTime() >= deadline) fail("no blocked loader observed");
                Thread.sleep(10);
            }
            if (commit) writer.commit();
            else writer.rollback();
            var result = read.get(5, TimeUnit.SECONDS);
            assertEquals(commit ? 2L : 1L, result.revision());
            var expected = Map.of("A", OptionalInt.of(commit ? 5900 : 4900),
                                  "B", OptionalInt.of(commit ? 6200 : 5200));
            assertEquals(expected, result.bySku());
            assertEquals(result, page.read(pair));
            assertEquals(2, details());
            System.out.println("loader blocked, " + (commit ? "commit" : "rollback") + " -> " + result);
        } finally {
            writer.rollback();
            pool.shutdownNow();
            assertTrue(pool.awaitTermination(5, TimeUnit.SECONDS));
        }
    }

    @Test void aSecondPublicationStopsThePageUntilANewRequest() throws SQLException {
        // Publish after each head read, just before the loader opens its own real connection.
        var opens = new AtomicInteger();
        var busy = new PublishedPricePage(() -> {
            int n = opens.incrementAndGet();
            if (n == 2 || n == 4) {
                stage();
                writer.commit();
            }
            return source.getConnection();
        });
        assertThrows(PublishedPricePage.RevisionChanged.class, () -> busy.read(pair));
        assertEquals(4, opens.get());
        assertEquals(0, details());
        var recovered = busy.read(pair);
        assertEquals(3L, recovered.revision());
        assertEquals(Map.of("A", OptionalInt.of(6900), "B", OptionalInt.of(7200)), recovered.bySku());
        assertEquals(1, details());
        System.out.println("two changes: stopped after one retry, next request v3 A=6900 B=7200");
    }

    @Test void failedDetailQueryReturnsNoPartialPageAndCanRecover() throws SQLException {
        page.read(List.of("A"));
        try (var sql = writer.createStatement()) {
            sql.execute("ALTER TABLE product_price RENAME TO offline_price");
            try {
                var error = assertThrows(SQLException.class, () -> page.read(pair));
                assertTrue(error.getMessage().contains("PRODUCT_PRICE"));
            } finally {
                sql.execute("ALTER TABLE offline_price RENAME TO product_price");
            }
        }
        assertEquals(Map.of("A", OptionalInt.of(4900), "B", OptionalInt.of(5200)), page.read(pair).bySku());
        System.out.println("detail failure: no partial page, restored A=4900 B=5200");
    }

    @Test void databaseAliasCannotSilentlyDropARequestedPrice() throws SQLException {
        try (var sql = writer.createStatement()) {
            sql.execute("ALTER TABLE product_price ALTER COLUMN sku VARCHAR_IGNORECASE(32)");
        }
        assertEquals(OptionalInt.of(4900), page.read(List.of("A")).bySku().get("A"));
        var error = assertThrows(SQLException.class, () -> page.read(List.of("A", "b")));
        assertEquals("unexpected price key", error.getMessage());
        assertThrows(SQLException.class, () -> page.read(List.of("B", "b")));
        assertEquals(3, details());
        var corrected = page.read(pair);
        assertEquals(4, details());
        assertEquals(Map.of("A", OptionalInt.of(4900), "B", OptionalInt.of(5200)), corrected.bySku());
        assertEquals(corrected, page.read(pair));
        assertFalse(page.read(List.of("UNKNOWN")).bySku().containsKey("UNKNOWN"));
        System.out.println("alias rejected; corrected A=4900 B=5200; replay stable; unknown absent");
    }

    @Test void missingHeadStopsEvenAllHits() throws SQLException {
        page.read(pair);
        try (var sql = writer.createStatement()) {
            sql.executeUpdate("DELETE FROM price_head");
        }
        writer.commit();
        var error = assertThrows(SQLException.class, () -> page.read(pair));
        assertEquals("catalog head missing", error.getMessage());
        assertEquals(1, details());
        System.out.println("no head: refused cached page");
    }
}
