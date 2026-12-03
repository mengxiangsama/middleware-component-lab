package io.github.middlewarelab.curatormutex;

import org.apache.curator.framework.CuratorFramework;
import org.apache.curator.framework.CuratorFrameworkFactory;
import org.apache.curator.framework.recipes.locks.InterProcessMutex;
import org.apache.curator.retry.ExponentialBackoffRetry;
import org.apache.curator.test.InstanceSpec;
import org.apache.curator.test.TestingServer;
import org.apache.zookeeper.Version;
import org.apache.zookeeper.data.Stat;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.util.Map;
import java.util.concurrent.Executors;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

@Timeout(25)
class WarehouseMutexTest {
    private static final String RESULT = "/shipment-close/results/2026-12-03/east";
    private static final long SHORT_WAIT_MILLIS = 300;
    private static final long CLOSE_WAIT_MILLIS = 3_000;

    @Test
    void locksEachWarehouseAndWritesOneCloseResultAfterHandoff() throws Exception {
        var spec = new InstanceSpec(null, -1, -1, -1, true, -1, -1, -1,
                Map.of("clientPortAddress", "127.0.0.1"));
        try (var zooKeeper = new TestingServer(spec, true);
             var clientA = connect(zooKeeper.getConnectString());
             var clientB = connect(zooKeeper.getConnectString())) {
            long sessionA = clientA.getZookeeperClient().getZooKeeper().getSessionId();
            long sessionB = clientB.getZookeeperClient().getZooKeeper().getSessionId();
            assertNotEquals(0, sessionA);
            assertNotEquals(0, sessionB);
            assertNotEquals(sessionA, sessionB, "workers must use distinct ZooKeeper sessions");
            clientA.create().creatingParentsIfNeeded().forPath(RESULT, "PENDING".getBytes(UTF_8));

            var aEast = mutex(clientA, "east");
            var bEast = mutex(clientB, "east");
            var bWest = mutex(clientB, "west");
            var workerB = Executors.newSingleThreadExecutor();
            try {
                assertTrue(aEast.acquire(3, SECONDS), "A did not acquire east");
                try {
                    var result = workerB.submit(() -> closeEast(clientB, bEast, SHORT_WAIT_MILLIS))
                            .get(5, SECONDS);
                    assertEquals(CloseResult.TIMED_OUT, result);
                    assertEquals(new TaskState("PENDING", 0), readTask(clientA));

                    workerB.submit(() -> {
                        assertTrue(bWest.acquire(3, SECONDS), "B could not acquire west while east was held");
                        try {
                            assertEquals(1, bWest.getParticipantNodes().size());
                        } finally {
                            bWest.release();
                        }
                        return null;
                    }).get(5, SECONDS);
                    assertTrue(aEast.isOwnedByCurrentThread(), "A must still hold east during B's west acquire");
                } finally {
                    aEast.release();
                }

                assertEquals(CloseResult.CLOSED,
                        workerB.submit(() -> closeEast(clientB, bEast, CLOSE_WAIT_MILLIS)).get(5, SECONDS));
                assertEquals(CloseResult.ALREADY_CLOSED,
                        workerB.submit(() -> closeEast(clientB, bEast, CLOSE_WAIT_MILLIS)).get(5, SECONDS));
                var finalState = readTask(clientA);
                assertEquals(new TaskState("CLOSED:worker-b", 1), finalState);
                assertFalse(aEast.isAcquiredInThisProcess());
                assertFalse(bEast.isAcquiredInThisProcess());
                assertFalse(bWest.isAcquiredInThisProcess());

                System.out.printf("ZooKeeper %s: B timed out for east (%d ms budget), acquired west while A held east%n",
                        Version.getVersion(), SHORT_WAIT_MILLIS);
                System.out.printf("After release: east=%s, version=%d, repeat=ALREADY_CLOSED%n",
                        finalState.value(), finalState.version());
            } finally {
                workerB.shutdownNow();
                assertTrue(workerB.awaitTermination(5, SECONDS), "worker B did not terminate");
            }
        }
    }

    private static CuratorFramework connect(String endpoint) throws InterruptedException {
        var client = CuratorFrameworkFactory.newClient(endpoint, new ExponentialBackoffRetry(100, 3));
        client.start();
        try {
            assertTrue(client.blockUntilConnected(5, SECONDS), "could not connect to the local ZooKeeper");
            return client;
        } catch (Exception | AssertionError failure) {
            client.close();
            throw failure;
        }
    }

    private static InterProcessMutex mutex(CuratorFramework client, String warehouse) {
        return new InterProcessMutex(client, "/shipment-close/locks/" + warehouse);
    }

    private static TaskState readTask(CuratorFramework client) throws Exception {
        var metadata = new Stat();
        byte[] data = client.getData().storingStatIn(metadata).forPath(RESULT);
        return new TaskState(new String(data, UTF_8), metadata.getVersion());
    }

    private static CloseResult closeEast(CuratorFramework client, InterProcessMutex lock, long waitMillis)
            throws Exception {
        if (!lock.acquire(waitMillis, MILLISECONDS)) {
            return CloseResult.TIMED_OUT;
        }
        try {
            var current = readTask(client);
            if (current.value().startsWith("CLOSED:")) {
                return CloseResult.ALREADY_CLOSED;
            }
            assertEquals("PENDING", current.value());
            client.setData().withVersion(current.version()).forPath(RESULT, "CLOSED:worker-b".getBytes(UTF_8));
            return CloseResult.CLOSED;
        } finally {
            lock.release();
        }
    }

    private record TaskState(String value, int version) { }

    private enum CloseResult {
        TIMED_OUT, CLOSED, ALREADY_CLOSED
    }
}
