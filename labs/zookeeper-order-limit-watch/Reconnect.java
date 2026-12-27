import java.net.InetSocketAddress;
import org.apache.zookeeper.server.ServerCnxn;
import org.apache.zookeeper.server.ServerCnxnFactory;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;

import org.apache.zookeeper.CreateMode;
import org.apache.zookeeper.KeeperException;
import org.apache.zookeeper.Watcher.Event.KeeperState;
import org.apache.zookeeper.ZooDefs;
import org.apache.zookeeper.ZooKeeper;

final class Reconnect {
    private static final String PATH = "/limit-reconnect";
    private static final int TIMEOUT = 8000;

    private static void await(String step, BooleanSupplier condition) throws InterruptedException {
        long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(16);
        while (!condition.getAsBoolean()) {
            if (System.nanoTime() >= end) throw new AssertionError("timeout: " + step);
            Thread.sleep(10);
        }
    }

    private static void connected(LimitWorker worker) throws InterruptedException {
        await("connected", () -> worker.state() == KeeperState.SyncConnected);
    }

    private static void paused(LimitWorker worker) {
        Verify.equal(worker.accepts(1), false);
        Verify.equal(worker.accepts(3), false);
    }

    // The single server keeps running. Move only its private loopback listener.
    // The worker always uses the original address, the test editor uses the new one.
    private static void outage(ServerCnxnFactory factory, LimitWorker worker, boolean expire)
            throws Exception {
        int original = factory.getLocalPort();
        factory.reconfigure(new InetSocketAddress("127.0.0.1", 0));
        int moved = factory.getLocalPort();
        if (original == moved || moved <= 0) throw new AssertionError("listener did not move");
        try {
            factory.closeAll(ServerCnxn.DisconnectReason.SERVER_SHUTDOWN);
            await("disconnected", () -> worker.state() == KeeperState.Disconnected);
            paused(worker);
            try (var writer = Verify.connect(moved)) {
                var editor = new LimitEditor(writer, PATH, ZooDefs.Ids.OPEN_ACL_UNSAFE);
                if (expire) {
                    editor.change(editor.open().base(), 2);
                    long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(16);
                    while (writer.exists(LIVE, false) != null) {
                        paused(worker);
                        if (System.nanoTime() >= deadline) throw new AssertionError("ephemeral still present");
                        Thread.sleep(50);
                    }
                } else {
                    editor.replace(editor.open().base(), 1);
                    Verify.equal(writer.exists(LIVE, false) != null, true);
                }
                paused(worker);
            }
        } finally {
            factory.reconfigure(new InetSocketAddress("127.0.0.1", original));
            Verify.equal(factory.getLocalPort(), original);
        }
    }

    // A pair of watches may fire separately. A second event can obsolete
    // even a valid read, so never assume the first publication will win.
    private static void refresh(LimitWorker worker) throws Exception {
        for (int i = 0; i < 5; ++i) {
            if (worker.read().publish()) return;
        }
        throw new AssertionError("no stable read");
    }

    private static final String LIVE = "/reconnect-ephemeral";

    static void run(ServerCnxnFactory factory) throws Exception {
        int port = factory.getLocalPort();
        String address = "127.0.0.1:" + port;
        try (var writer = Verify.connect(port)) {
            new LimitEditor(writer, PATH, ZooDefs.Ids.OPEN_ACL_UNSAFE).provision(4);
        }
        var worker = new LimitWorker(PATH, 30_000);
        try (var client = worker.connect(address, TIMEOUT)) {
            connected(worker);
            client.create(LIVE, Verify.bytes("live"), ZooDefs.Ids.OPEN_ACL_UNSAFE, CreateMode.EPHEMERAL);
            refresh(worker);
            Verify.equal(worker.accepts(3), true);
            var held = worker.read();
            refresh(worker);
            Verify.equal(held.publish(), false);
            Verify.equal(worker.accepts(3), true);
            var delayed = worker.read();
            outage(factory, worker, false);
            connected(worker);
            paused(worker);
            Verify.equal(delayed.publish(), false);
            paused(worker);
            try (var writer = Verify.connect(port)) {
                Verify.equal(writer.exists(LIVE, false) != null, true);
                refresh(worker);
                Verify.equal(worker.accepts(1), true);
                Verify.equal(worker.accepts(3), false);
                System.out.println("short outage: 4 -> paused -> connected but paused -> 1; delayed 4 discarded");
                var editor = new LimitEditor(writer, PATH, ZooDefs.Ids.OPEN_ACL_UNSAFE);
                editor.change(editor.open().base(), 3);
                await("watch invalidation", () -> !worker.accepts(1));
                refresh(worker);
                Verify.equal(worker.accepts(3), true);
            }
            var obsolete = worker.read();
            outage(factory, worker, true);
            await("expired", () -> worker.state() == KeeperState.Expired);
            paused(worker);
            System.out.println("long outage: watch rearmed at 3, ephemeral removed, Expired -> paused");
            try (var replacement = worker.connect(address, TIMEOUT);
                 var operator = Verify.connect(port)) {
                var editor = new LimitEditor(operator, PATH, ZooDefs.Ids.OPEN_ACL_UNSAFE);
                connected(worker);
                paused(worker);
                refresh(worker);
                Verify.equal(obsolete.publish(), false);
                Verify.equal(worker.accepts(2), true);
                Verify.equal(worker.accepts(3), false);
                Verify.equal(worker.accepts(0), false);
                System.out.println("new session: verified 2; late old result refused");

                var basis = editor.open().base();
                operator.setData(PATH, Verify.bytes("8"), basis.version());
                await("unpaired write", () -> !worker.accepts(1));
                try {
                    worker.read();
                    throw new AssertionError("unpaired write accepted");
                } catch (IllegalStateException expected) {
                    paused(worker);
                }
                // The fixture operator inspected the isolated bad write and approved 1.
                // A real service must not blindly advance a mismatched pair.
                var version = operator.exists(PATH, false).getVersion();
                editor.change(new LimitEditor.Base(PATH, basis.revision(), version), 1);
                refresh(worker);
                Verify.equal(worker.accepts(1), true);
                Verify.equal(worker.accepts(2), false);
                System.out.println("unpaired 8 blocked, paired repair 1 accepted");
            }
        }
        try (var operator = Verify.connect(port)) {
            sweep(operator, address);
            stalledRefresh(operator, address);
        }
    }

    private static void stalledRefresh(ZooKeeper operator, String address) throws Exception {
        String path = "/limit-age";
        var editor = new LimitEditor(operator, path, ZooDefs.Ids.OPEN_ACL_UNSAFE);
        editor.provision(4);
        var stalled = new LimitWorker(path, 2_000);
        var other = new LimitWorker(path, 2_000);
        try (var a = stalled.connect(address, TIMEOUT); var b = other.connect(address, TIMEOUT)) {
            connected(stalled);
            connected(other);
            Verify.equal(a.getSessionId() != b.getSessionId(), true);
            refresh(stalled);
            refresh(other);
            var held = stalled.read();
            Verify.equal(stalled.accepts(4), true);
            Verify.equal(other.accepts(4), true);
            // No node changes, no disconnect. Only one worker renews its snapshot.
            Thread.sleep(2100);
            refresh(other);
            Verify.equal(stalled.state(), KeeperState.SyncConnected);
            paused(stalled);
            Verify.equal(other.accepts(4), true);
            Verify.equal(held.publish(), false);
            paused(stalled);
            editor.change(editor.open().base(), 1);
            await("other worker invalidated", () -> !other.accepts(1));
            refresh(stalled);
            refresh(other);
            for (var worker : new LimitWorker[]{stalled, other}) {
                Verify.equal(worker.accepts(1), true);
                Verify.equal(worker.accepts(2), false);
            }
            System.out.println("age: connected stalled=paused refreshed=4 late=false both=1");
        }
    }

    private static void sweep(ZooKeeper operator, String address) throws Exception {
        String path = "/new-store";
        var editor = new LimitEditor(operator, path, ZooDefs.Ids.OPEN_ACL_UNSAFE);
        var worker = new LimitWorker(path, 30_000);
        try (var client = worker.connect(address, TIMEOUT)) {
            connected(worker);
            var timerMisses = new AtomicInteger();
            var loop = Executors.newSingleThreadExecutor();
            try {
                var result = loop.submit(() -> {
                    while (!Thread.currentThread().isInterrupted()) {
                        boolean signalled = worker.awaitChangeOrSweep(150);
                        try {
                            if (worker.read().publish()) return !signalled;
                        } catch (KeeperException.NoNodeException absent) {
                            if (!signalled) timerMisses.incrementAndGet();
                        }
                    }
                    return false;
                });
                await("initially missing pair", () -> timerMisses.get() > 0 || result.isDone());
                paused(worker);
                Verify.equal(timerMisses.get() > 0, true);
                editor.provision(2);
                Verify.equal(result.get(5, TimeUnit.SECONDS), true);
                Verify.equal(worker.accepts(2), true);
                Verify.equal(worker.accepts(3), false);
                System.out.println("new store: missing on timed read -> paused; periodic reread -> 2");
            } finally {
                loop.shutdownNow();
                Verify.equal(loop.awaitTermination(5, TimeUnit.SECONDS), true);
            }
        }
    }
}
