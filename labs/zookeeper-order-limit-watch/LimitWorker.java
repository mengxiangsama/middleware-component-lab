import java.io.IOException;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

import org.apache.zookeeper.KeeperException;
import org.apache.zookeeper.WatchedEvent;
import org.apache.zookeeper.Watcher;
import org.apache.zookeeper.Watcher.Event.KeeperState;
import org.apache.zookeeper.ZooKeeper;

/** One store. The caller owns client lifetimes and runs a single refresh loop. */
final class LimitWorker {
    private final String path;
    private final long maxAgeNanos;
    private long verifiedFrom;
    private final Semaphore wake = new Semaphore(0);
    private ZooKeeper client;
    private Watcher listener;
    private KeeperState state = KeeperState.Disconnected;
    private LimitEditor.View current;
    private long session, revision;

    LimitWorker(String path, long maxAgeMillis) {
        if (maxAgeMillis <= 0) throw new IllegalArgumentException("positive age required");
        maxAgeNanos = TimeUnit.MILLISECONDS.toNanos(maxAgeMillis);
        this.path = path;
    }

    synchronized ZooKeeper connect(String address, int timeoutMs) throws IOException {
        long owner = ++session;
        state = KeeperState.Disconnected;
        invalidate();
        listener = event -> onEvent(owner, event);
        client = new ZooKeeper(address, timeoutMs, listener);
        return client;
    }

    private synchronized void onEvent(long owner, WatchedEvent event) {
        if (owner != session || state == KeeperState.Expired
                || state == KeeperState.AuthFailed || state == KeeperState.Closed) return;
        if (event.getType() == Watcher.Event.EventType.None) {
            if (event.getState() == KeeperState.SaslAuthenticated) return;
            state = event.getState();
        }
        // Even SyncConnected is only permission to attempt a new read.
        invalidate();
        if (wake.availablePermits() == 0) wake.release();
    }

    private void invalidate() {
        ++revision;
        current = null;
    }

    synchronized KeeperState state() {
        return state;
    }

    synchronized boolean accepts(int quantity) {
        return state == KeeperState.SyncConnected && current != null
                && System.nanoTime() - verifiedFrom < maxAgeNanos
                && quantity > 0 && quantity <= current.limit();
    }

    boolean awaitChangeOrSweep(long millis) throws InterruptedException {
        return wake.tryAcquire(millis, TimeUnit.MILLISECONDS);
    }

    // Do not hold the monitor while making a ZooKeeper call. A state event must
    // be able to close admission while the read or its publication is pending.
    Prepared read() throws KeeperException, InterruptedException {
        ZooKeeper connection;
        Watcher watcher;
        long ticket, started;
        synchronized (this) {
            if (state != KeeperState.SyncConnected) throw new IllegalStateException("not connected");
            connection = client;
            watcher = listener;
            ticket = ++revision;
            started = System.nanoTime();
        }
        try {
            return new Prepared(ticket, started, LimitEditor.observe(connection, path, watcher));
        } catch (KeeperException | InterruptedException | RuntimeException error) {
            synchronized (this) {
                if (ticket == revision) invalidate();
            }
            throw error;
        }
    }

    final class Prepared {
        private final long ticket, started;
        private final LimitEditor.View value;

        private Prepared(long ticket, long started, LimitEditor.View value) {
            this.started = started;
            this.ticket = ticket;
            this.value = value;
        }

        boolean publish() {
            synchronized (LimitWorker.this) {
                if (ticket != revision || state != KeeperState.SyncConnected) return false;
                ++revision;
                // Include time spent reading and waiting to publish in the age budget.
                if (System.nanoTime() - started >= maxAgeNanos) {
                    current = null;
                    return false;
                }
                verifiedFrom = started;
                current = value;
                return true;
            }
        }
    }
}
