import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

import org.apache.zookeeper.CreateMode;
import org.apache.zookeeper.KeeperException;
import org.apache.zookeeper.WatchedEvent;
import org.apache.zookeeper.Watcher;
import org.apache.zookeeper.ZooDefs;
import org.apache.zookeeper.ZooKeeper;

/** Three independent sessions against the loopback server started by Verify. */
final class GuardedEdits {
    private static final String PATH = Verify.NODE;
    private static final Watcher WAKE = event -> {};
    private static final String REVISION = PATH + "-revision";

    @FunctionalInterface
    interface Write { void execute() throws Exception; }

    private static void rejected(Class<? extends Exception> kind, Write op) throws Exception {
        try {
            op.execute();
        } catch (Exception ex) {
            if (kind.isInstance(ex)) return;
            throw ex;
        }
        throw new AssertionError("Expected " + kind.getSimpleName());
    }

    private static boolean race(CyclicBarrier start, Write op) throws Exception {
        start.await(5, TimeUnit.SECONDS);
        try {
            op.execute();
            return true;
        } catch (KeeperException.BadVersionException conflict) {
            return false;
        }
    }

    private static void unguarded(ZooKeeper a, ZooKeeper b, ZooKeeper worker) throws Exception {
        a.create(PATH, Verify.bytes("4"), ZooDefs.Ids.OPEN_ACL_UNSAFE, CreateMode.PERSISTENT);
        var old = Verify.refresh(a, WAKE);
        b.delete(PATH, old.version());
        b.create(PATH, Verify.bytes("1"), ZooDefs.Ids.OPEN_ACL_UNSAFE, CreateMode.PERSISTENT);
        var fresh = Verify.refresh(worker, WAKE);
        Verify.equal(old.version(), 0);
        Verify.equal(fresh.version(), 0);
        Verify.equal(old.generation() == fresh.generation(), false);
        Verify.equal(fresh.accepts(3), false);
        Verify.set(a, "8", old.version()); // A stale v0 really can overwrite the new v0.
        var wrong = Verify.refresh(worker, WAKE);
        Verify.equal(wrong.max(), 8);
        Verify.equal(wrong.generation(), fresh.generation());
        Verify.equal(wrong.accepts(3), true);
        b.delete(PATH, wrong.version());
        System.out.println("control: 4/v0 -> 1/v0 -> stale 8/v1, accepts(3)=true");
    }

    // Single refresh loop. A missing or inconsistent pair pauses this store for reconciliation.
    private static Verify.Limit approved(ZooKeeper worker, Watcher watcher) throws Exception {
        try {
            var view = LimitEditor.observe(worker, PATH, watcher);
            return new Verify.Limit(view.limit(), view.generation(), view.base().version());
        } catch (KeeperException.NoNodeException | IllegalStateException | IllegalArgumentException invalid) {
            return Verify.PAUSED;
        }
    }

    static void run(ZooKeeper a, ZooKeeper b, ZooKeeper worker) throws Exception {
        unguarded(a, b, worker);
        var first = new LimitEditor(a, PATH, ZooDefs.Ids.OPEN_ACL_UNSAFE);
        var second = new LimitEditor(b, PATH, ZooDefs.Ids.OPEN_ACL_UNSAFE);
        first.provision(4);
        var old = first.open();
        Verify.equal(old.base(), new LimitEditor.Base(PATH, 0, 0));
        Verify.equal(old.limit(), 4);
        var events = new LinkedBlockingQueue<WatchedEvent>();
        var before = approved(worker, e -> {
            if (PATH.equals(e.getPath())) events.add(e);
        });
        Verify.equal(before.accepts(3), true);
        second.replace(second.open().base(), 1);
        Verify.event(events, Watcher.Event.EventType.NodeDeleted);
        var fresh = first.open();
        Verify.equal(fresh.base(), new LimitEditor.Base(PATH, 1, 0));
        Verify.equal(fresh.limit(), 1);
        var current = approved(worker, WAKE);
        Verify.equal(current.generation() == before.generation(), false);
        Verify.equal(current.accepts(1), true);
        Verify.equal(current.accepts(3), false);

        rejected(KeeperException.BadVersionException.class, () -> first.change(old.base(), 8));
        rejected(KeeperException.BadVersionException.class, () -> first.replace(old.base(), 9));
        Verify.equal(second.open(), fresh);
        Verify.equal(approved(worker, WAKE), current);
        System.out.println("guard: r0/v0 -> r1/v0, stale change+replace rejected, accepts(3)=false");

        // A valid revision combined with an incorrect data version must roll back the first op too.
        var wrong = new LimitEditor.Base(PATH, 1, 7);
        rejected(KeeperException.BadVersionException.class, () -> first.change(wrong, 8));
        Verify.equal(first.open(), fresh);
        Verify.equal(Verify.refresh(worker, WAKE), current);
        rejected(KeeperException.BadVersionException.class, () -> second.replace(wrong, 8));
        rejected(IllegalArgumentException.class, () -> new LimitEditor.Base(PATH, -1, 0));
        rejected(IllegalArgumentException.class, () -> new LimitEditor.Base(PATH, 1, -1));
        rejected(IllegalArgumentException.class, () -> first.change(fresh.base(), 1000));
        rejected(IllegalArgumentException.class,
                () -> first.change(new LimitEditor.Base("/other", 1, 0), 2));
        Verify.equal(first.open(), fresh);
        Verify.equal(approved(worker, WAKE), current);
        first.change(fresh.base(), 2); // A newly confirmed edit, not a blind retry of 8.
        var confirmed = second.open();
        Verify.equal(confirmed.base(), new LimitEditor.Base(PATH, 2, 1));
        Verify.equal(confirmed.limit(), 2);
        Verify.equal(approved(worker, WAKE).accepts(2), true);
        System.out.println("rollback: r1/v0 unchanged, confirmed 2/r2/v1");

        var start = new CyclicBarrier(2);
        var base = first.open().base();
        Verify.equal(base, confirmed.base());
        boolean changed;
        boolean replaced;
        try (var pool = Executors.newFixedThreadPool(2)) {
            var one = pool.submit(() -> race(start, () -> first.change(base, 3)));
            var two = pool.submit(() -> race(start, () -> second.replace(confirmed.base(), 0)));
            changed = one.get(10, TimeUnit.SECONDS);
            replaced = two.get(10, TimeUnit.SECONDS);
        }
        Verify.equal(changed != replaced, true);
        var winner = first.open();
        Verify.equal(winner, second.open());
        Verify.equal(winner.base(), new LimitEditor.Base(PATH, 3, changed ? 2 : 0));
        Verify.equal(winner.limit(), changed ? 3 : 0);
        var observed = approved(worker, WAKE);
        Verify.equal(observed.generation() == current.generation(), changed);
        Verify.equal(observed.max(), winner.limit());
        Verify.equal(observed.accepts(3), changed);
        System.out.println("race: committed=1 conflict=1 revision=3 winner=" + (changed ? "change" : "replace"));

        // Simulate a writer outside the protocol: mixed records must not become an editable base.
        var stray = a.setData(PATH, Verify.bytes("8"), winner.base().version());
        Verify.equal(Verify.refresh(worker, WAKE).accepts(3), true);
        rejected(IllegalStateException.class, second::open);
        Verify.equal(approved(worker, WAKE), Verify.PAUSED);
        System.out.println("unpaired 8: plain accepts(3)=true, guarded paused");

        a.setData(PATH, null, stray.getVersion());
        Verify.equal(Verify.refresh(worker, WAKE).accepts(1), false);
        a.delete(REVISION, 3);
        rejected(KeeperException.NoNodeException.class, first::open);
        rejected(KeeperException.NoNodeException.class, () -> first.change(winner.base(), 8));
        Verify.equal(b.exists(REVISION, false), null);
        Verify.equal(approved(worker, WAKE), Verify.PAUSED);
        System.out.println("null paused, missing revision not recreated");
    }
}
