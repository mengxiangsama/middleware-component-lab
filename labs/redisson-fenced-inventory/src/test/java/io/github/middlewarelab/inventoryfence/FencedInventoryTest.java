package io.github.middlewarelab.inventoryfence;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.redisson.Redisson;
import org.redisson.api.RedissonClient;
import org.redisson.config.Config;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FencedInventoryTest {
    private static final String DATABASE = "jdbc:h2:mem:fenced_inventory";
    private static final String LOCK = "shipment:inventory:101";
    private static final int SKU = 101;
    private static final int OLD_QUANTITY = 2;
    private static final int NEW_QUANTITY = 3;

    @Test
    void storageRejectsTheEarlierOwnerAfterAnotherOwnerCommits() throws Exception {
        String valkey = System.getProperty("lab.valkey");
        assertNotNull(valkey, "Run verify.py to start an isolated Valkey server");
        try (var storage = DriverManager.getConnection(DATABASE)) {
            initializeInventory(storage);
            RedissonClient firstClient = connect(valkey);
            try {
                RedissonClient secondClient = connect(valkey);
                try {
                    checkFencedWrites(storage, firstClient, secondClient);
                }
                finally {
                    secondClient.shutdown(0, 3, TimeUnit.SECONDS);
                }
            }
            finally {
                firstClient.shutdown(0, 3, TimeUnit.SECONDS);
            }
        }
    }

    private static void checkFencedWrites(Connection storage, RedissonClient firstClient,
            RedissonClient secondClient) throws Exception {
        var firstToken = new CompletableFuture<Long>();
        var secondCommitted = new CompletableFuture<Void>();
        var executor = Executors.newSingleThreadExecutor();
        var staleAttempt = executor.submit(() -> {
            var firstLock = firstClient.getFencedLock(LOCK);
            Long token = firstLock.tryLockAndGetToken(5, 2, TimeUnit.SECONDS);
            assertNotNull(token, "A should acquire the initial lock");
            long remainingMillis = firstLock.remainTimeToLive();
            assertTrue(remainingMillis > 0 && remainingMillis <= 2_000, "A must have a bounded 2 s lease");
            System.out.printf("A acquired fence=%d with %d ms of lease remaining%n", token, remainingMillis);
            firstToken.complete(token);
            // Suspending work leaves the explicit lease to expire without an unlock call.
            secondCommitted.get(20, TimeUnit.SECONDS);
            return deductStock(OLD_QUANTITY, token);
        });

        try {
            long staleToken = firstToken.get(8, TimeUnit.SECONDS);
            var secondLock = secondClient.getFencedLock(LOCK);
            Long currentToken = secondLock.tryLockAndGetToken(12, 12, TimeUnit.SECONDS);
            assertNotNull(currentToken, "B should acquire the lock after A's lease expires");
            try {
                assertTrue(currentToken > staleToken, "B must receive a larger fence");
                assertEquals(1, deductStock(NEW_QUANTITY, currentToken), "B must update the inventory row");
                secondCommitted.complete(null);
                assertEquals(0, staleAttempt.get(8, TimeUnit.SECONDS), "The stale write from A must be rejected");
                checkInventory(storage, currentToken);
                System.out.printf("A fence=%d; B fence=%d; B affected 1 row; stale A affected 0; "
                                + "available=7, last_fence=%d%n", staleToken, currentToken, currentToken);
            }
            finally {
                secondLock.unlock();
            }
        }
        finally {
            secondCommitted.cancel(false);
            executor.shutdownNow();
            executor.awaitTermination(4, TimeUnit.SECONDS);
        }
    }

    private static RedissonClient connect(String address) {
        var config = new Config();
        config.setThreads(2).setNettyThreads(2);
        config.useSingleServer().setAddress(address)
                .setConnectionMinimumIdleSize(1).setConnectionPoolSize(4)
                .setSubscriptionConnectionMinimumIdleSize(1).setSubscriptionConnectionPoolSize(2);
        return Redisson.create(config);
    }

    private static void initializeInventory(Connection storage) throws SQLException {
        try (var statement = storage.createStatement()) {
            statement.execute("""
                    CREATE TABLE inventory (
                        sku_id INTEGER PRIMARY KEY,
                        available INTEGER NOT NULL,
                        last_fence BIGINT NOT NULL
                    )
                    """);
            statement.executeUpdate("INSERT INTO inventory (sku_id, available, last_fence) VALUES (101, 10, 0)");
        }
    }

    private static int deductStock(int quantity, long fence) throws SQLException {
        try (var transaction = DriverManager.getConnection(DATABASE)) {
            transaction.setAutoCommit(false);
            try (var update = transaction.prepareStatement("""
                    UPDATE inventory SET available = available - ?, last_fence = ?
                    WHERE sku_id = ? AND last_fence < ? AND available >= ?
                    """)) {
                update.setInt(1, quantity);
                update.setLong(2, fence);
                update.setInt(3, SKU);
                update.setLong(4, fence);
                update.setInt(5, quantity);
                int changed = update.executeUpdate();
                transaction.commit();
                return changed;
            }
        }
    }

    private static void checkInventory(Connection storage, long currentToken) throws SQLException {
        try (var statement = storage.createStatement();
                var rows = statement.executeQuery("SELECT available, last_fence FROM inventory WHERE sku_id = 101")) {
            assertTrue(rows.next());
            assertEquals(7, rows.getInt("available"));
            assertEquals(currentToken, rows.getLong("last_fence"));
        }
    }
}
