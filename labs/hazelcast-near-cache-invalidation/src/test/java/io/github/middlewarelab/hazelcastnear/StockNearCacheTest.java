package io.github.middlewarelab.hazelcastnear;

import com.hazelcast.client.HazelcastClient;
import com.hazelcast.client.config.ClientConfig;
import com.hazelcast.config.Config;
import com.hazelcast.config.MapConfig;
import com.hazelcast.config.NearCacheConfig;
import com.hazelcast.core.Hazelcast;
import com.hazelcast.map.IMap;
import com.hazelcast.nearcache.NearCacheStats;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.util.UUID;
import java.util.function.BooleanSupplier;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

class StockNearCacheTest {
    private static final String LOOPBACK = "127.0.0.1";
    private static final String MAP = "warehouse-stock";
    private static final String SKU = "east/sku-42";

    @Test
    @Timeout(30)
    void clientHitsItsNearCacheThenRefetchesAfterAnIndependentMemberWrite() throws Exception {
        var clusterName = "stock-near-cache-" + UUID.randomUUID();
        var member = Hazelcast.newHazelcastInstance(memberConfig(clusterName));
        try {
            var address = member.getCluster().getLocalMember().getAddress();
            assertEquals(LOOPBACK, address.getHost());
            assertTrue(address.getPort() > 0);
            assertEquals(1, member.getCluster().getMembers().size());

            var memberStock = member.<String, Integer>getMap(MAP);
            memberStock.put(SKU, 7);
            var client = HazelcastClient.newHazelcastClient(clientConfig(clusterName, address.getPort()));
            try {
                assertNotSame(member, client);
                var clientStock = client.<String, Integer>getMap(MAP);

                assertEquals(7, clientStock.get(SKU));
                await("initial stock to be cached", () -> nearCache(clientStock).getOwnedEntryCount() == 1);
                assertEquals(1, nearCache(clientStock).getMisses());

                assertEquals(7, clientStock.get(SKU));
                assertEquals(1, nearCache(clientStock).getHits());
                long invalidationsBefore = nearCache(clientStock).getInvalidations();

                assertEquals(7, memberStock.put(SKU, 3));
                await("the client Near Cache to invalidate the old stock", () ->
                        nearCache(clientStock).getOwnedEntryCount() == 0
                                && nearCache(clientStock).getInvalidations() > invalidationsBefore);
                long invalidationDelta = nearCache(clientStock).getInvalidations() - invalidationsBefore;

                assertEquals(3, clientStock.get(SKU));
                await("fresh stock to be cached", () -> nearCache(clientStock).getOwnedEntryCount() == 1);
                assertEquals(2, nearCache(clientStock).getMisses());
                assertEquals(3, clientStock.get(SKU));
                assertEquals(2, nearCache(clientStock).getHits());

                System.out.printf("SKU %s: member put 7 → 3, client invalidation delta=%d%n",
                        SKU, invalidationDelta);
                System.out.printf("Client reads 7 on miss and hit, then 3 on miss and hit. Final hits=%d, misses=%d%n",
                        nearCache(clientStock).getHits(), nearCache(clientStock).getMisses());
            } finally {
                client.shutdown();
            }
        } finally {
            member.shutdown();
        }
    }

    private static Config memberConfig(String clusterName) {
        var config = new Config().setClusterName(clusterName);
        config.setProperty("hazelcast.socket.bind.any", "false");
        config.setProperty("hazelcast.phone.home.enabled", "false");
        config.setProperty("hazelcast.map.invalidation.batch.enabled", "false");
        config.getJetConfig().setEnabled(false);
        config.addMapConfig(new MapConfig(MAP).setBackupCount(0));

        var network = config.getNetworkConfig();
        network.setPort(0).setPortAutoIncrement(false);
        network.getInterfaces().setEnabled(true).addInterface(LOOPBACK);
        var join = network.getJoin();
        join.getAutoDetectionConfig().setEnabled(false);
        join.getMulticastConfig().setEnabled(false);
        join.getTcpIpConfig().setEnabled(false);
        return config;
    }

    private static ClientConfig clientConfig(String clusterName, int port) {
        var config = new ClientConfig().setClusterName(clusterName);
        var network = config.getNetworkConfig();
        network.addAddress(LOOPBACK + ":" + port).setConnectionTimeout(3_000);
        network.getAutoDetectionConfig().setEnabled(false);
        config.getConnectionStrategyConfig().getConnectionRetryConfig().setClusterConnectTimeoutMillis(5_000);
        config.addNearCacheConfig(new NearCacheConfig(MAP)
                .setInvalidateOnChange(true)
                .setTimeToLiveSeconds(0)
                .setMaxIdleSeconds(0));
        return config;
    }

    private static NearCacheStats nearCache(IMap<String, Integer> stock) {
        return stock.getLocalMapStats().getNearCacheStats();
    }

    private static void await(String description, BooleanSupplier ready) throws InterruptedException {
        long deadline = System.nanoTime() + SECONDS.toNanos(5);
        do {
            if (ready.getAsBoolean()) {
                return;
            }
            Thread.sleep(10);
        } while (System.nanoTime() < deadline);
        fail("timed out waiting for " + description);
    }
}
