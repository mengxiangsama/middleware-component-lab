import java.io.File;
import java.io.IOException;
import java.util.List;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import org.apache.zookeeper.CreateMode;
import org.apache.zookeeper.KeeperException;
import org.apache.zookeeper.ZooDefs;
import org.apache.zookeeper.ZooKeeper;
import org.apache.zookeeper.server.DataTree.ProcessTxnResult;
import org.apache.zookeeper.server.Request;
import org.apache.zookeeper.server.ServerCnxn;
import org.apache.zookeeper.server.ZooKeeperServer;

/** Single-node loopback fixture. This test server disconnects the writer after applying the transaction. */
final class WriteReceipt {
    private static final String PATH = Verify.NODE;
    private static final String OTHER = "/store-43-order-limit";
    private static final LimitEditor.Action CHANGE = LimitEditor.Action.CHANGE;
    private static final LimitEditor.Action REPLACE = LimitEditor.Action.REPLACE;

    static final class TestServer extends ZooKeeperServer {
        private final AtomicBoolean interruptNext = new AtomicBoolean();
        private volatile long committed;

        TestServer(File snapshots, File logs) throws IOException {
            super(snapshots, logs, 500);
        }

        @Override
        public ProcessTxnResult processTxn(Request request) {
            var result = super.processTxn(request);
            // FinalRequestProcessor sends the response after this method returns.
            if (request.type == ZooDefs.OpCode.multi && request.cnxn != null && result.err == 0
                    && interruptNext.compareAndSet(true, false)) {
                committed = result.zxid;
                request.cnxn.close(ServerCnxn.DisconnectReason.CONNECTION_CLOSE_FORCED);
            }
            return result;
        }
    }

    private static LimitEditor editor(ZooKeeper zk, String path) {
        return new LimitEditor(zk, path, ZooDefs.Ids.OPEN_ACL_UNSAFE);
    }

    private static void loseReply(TestServer server, int port, ZooKeeper observer, LimitEditor.Write write)
            throws Exception {
        try (var sender = Verify.connect(port)) {
            server.interruptNext.set(true);
            try {
                editor(sender, PATH).submit(write);
                throw new AssertionError("expected a lost multi reply");
            } catch (KeeperException.ConnectionLossException expected) {
                Verify.equal(server.interruptNext.get(), false);
            }
        }
        // Independent evidence before any subsequent edit. Never infer success from the limit alone.
        var receipt = observer.exists(write.receipt(), false);
        Verify.equal(receipt.getCzxid(), server.committed);
        Verify.equal(receipt.getCzxid(), observer.exists(PATH, false).getMzxid());
        Verify.equal(receipt.getCzxid(), observer.exists(PATH + "-revision", false).getMzxid());
        Verify.equal(receipt.getVersion(), 0);
        Verify.equal(receipt.getEphemeralOwner(), 0L);
    }

    private static void stale(LimitEditor editor, LimitEditor.Write write, ZooKeeper observer)
            throws Exception {
        var before = editor.open();
        try {
            editor.submit(write);
            throw new AssertionError("stale base accepted");
        } catch (KeeperException.BadVersionException expected) {
            Verify.equal(observer.exists(write.receipt(), false), null);
            Verify.equal(editor.lookup(write), LimitEditor.Result.UNKNOWN);
            Verify.equal(editor.open(), before);
        }
    }

    private static void race(LimitEditor a, LimitEditor b, String id, int x, int y) throws Exception {
        var base = a.open().base();
        var first = new LimitEditor.Write(id, base, CHANGE, x);
        var second = new LimitEditor.Write(id, base, CHANGE, y);
        var start = new CyclicBarrier(2);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var left = pool.submit(() -> { start.await(5, TimeUnit.SECONDS); return a.submit(first); });
            var right = pool.submit(() -> { start.await(5, TimeUnit.SECONDS); return b.submit(second); });
            var results = List.of(left.get(8, TimeUnit.SECONDS), right.get(8, TimeUnit.SECONDS));
            var other = x == y ? LimitEditor.Result.CONFIRMED : LimitEditor.Result.KEY_CONFLICT;
            Verify.equal(results.contains(LimitEditor.Result.APPLIED) && results.contains(other), true);
            var won = results.get(0) == LimitEditor.Result.APPLIED ? first : second;
            Verify.equal(b.lookup(won), LimitEditor.Result.CONFIRMED);
            var current = a.open();
            Verify.equal(current.base(), new LimitEditor.Base(PATH, base.revision() + 1, base.version() + 1));
            Verify.equal(current.limit(), won.limit());
        }
    }

    static void run(TestServer server, int port, ZooKeeper admin, ZooKeeper observer) throws Exception {
        admin.create(LimitEditor.RECEIPTS, new byte[0], ZooDefs.Ids.OPEN_ACL_UNSAFE, CreateMode.PERSISTENT);
        var operator = editor(admin, PATH);
        operator.provision(4);
        var page = operator.open();
        var first = new LimitEditor.Write("edit-A", page.base(), REPLACE, 1);
        loseReply(server, port, observer, first);
        var replaced = operator.open();
        Verify.equal(replaced.base(), new LimitEditor.Base(PATH, 1, 0));
        Verify.equal(replaced.limit(), 1);
        Verify.equal(page.generation() == replaced.generation(), false);
        System.out.println("replace 4 -> 1: CONNECTIONLOSS; receipt and both nodes share one transaction r1/v0");

        // Another authorized edit arrives before the original operator recovers.
        operator.change(replaced.base(), 8);
        var later = operator.open();
        Verify.equal(later.limit(), 8);
        Verify.equal(later.base(), new LimitEditor.Base(PATH, 2, 1));
        try (var fresh = Verify.connect(port)) {
            var recovery = editor(fresh, PATH);
            Verify.equal(recovery.lookup(first), LimitEditor.Result.CONFIRMED);
            Verify.equal(recovery.submit(first), LimitEditor.Result.CONFIRMED);
            Verify.equal(recovery.open(), later);
            System.out.println("fresh session: edit-A CONFIRMED 1; replay kept current 8/r2/v1");

            var other = editor(fresh, OTHER);
            other.provision(4);
            var different = List.of(
                    new LimitEditor.Write(first.id(), first.base(), REPLACE, 2),
                    new LimitEditor.Write(first.id(), first.base(), CHANGE, 1),
                    new LimitEditor.Write(first.id(), new LimitEditor.Base(PATH, 1, 0), REPLACE, 1),
                    new LimitEditor.Write(first.id(), new LimitEditor.Base(PATH, 0, 1), REPLACE, 1));
            for (var changed : different) {
                Verify.equal(recovery.submit(changed), LimitEditor.Result.KEY_CONFLICT);
            }
            Verify.equal(other.submit(new LimitEditor.Write(first.id(), other.open().base(), REPLACE, 1)),
                    LimitEditor.Result.KEY_CONFLICT);
            Verify.equal(other.open().limit(), 4);
            Verify.equal(recovery.open(), later);

            // The same value written by somebody else proves nothing about this command.
            var unsent = new LimitEditor.Write("never-sent", later.base(), CHANGE, 1);
            Verify.equal(recovery.lookup(unsent), LimitEditor.Result.UNKNOWN);
            Verify.equal(observer.exists(unsent.receipt(), false), null);
            Verify.equal(recovery.open(), later);
            operator.change(later.base(), 1);
            Verify.equal(recovery.open().limit(), unsent.limit());
            Verify.equal(recovery.lookup(unsent), LimitEditor.Result.UNKNOWN);
            stale(recovery, unsent, observer);
            var wrongVersion = new LimitEditor.Base(PATH, 3, 1);
            stale(recovery, new LimitEditor.Write("bad-data", wrongVersion, REPLACE, 3), observer);
            Verify.equal(recovery.open().base(), new LimitEditor.Base(PATH, 3, 2));
            System.out.println("same value, no receipt: UNKNOWN; two stale writes rolled back; 5 key conflicts");

            race(operator, recovery, "same", 2, 2);
            race(operator, recovery, "different", 3, 7);
            Verify.equal(recovery.open().base(), new LimitEditor.Base(PATH, 5, 4));
            System.out.println("same ID races: applied+confirmed, applied+conflict; advanced twice to r5/v4");
        }

        var change = new LimitEditor.Write("pause", operator.open().base(), CHANGE, 0);
        loseReply(server, port, observer, change);
        System.out.println("change to 0: CONNECTIONLOSS; stopping before reconciliation");
    }

    /** A second JVM reopens the same temporary database. Rebuild both original commands from fixtures. */
    static void afterRestart(ZooKeeper admin, ZooKeeper observer) throws Exception {
        var first = new LimitEditor.Write("edit-A", new LimitEditor.Base(PATH, 0, 0), REPLACE, 1);
        var change = new LimitEditor.Write("pause", new LimitEditor.Base(PATH, 5, 4), CHANGE, 0);
        var recovery = editor(admin, PATH);
        Verify.equal(recovery.lookup(change), LimitEditor.Result.CONFIRMED);
        Verify.equal(recovery.lookup(first), LimitEditor.Result.CONFIRMED);
        Verify.equal(recovery.submit(change), LimitEditor.Result.CONFIRMED);
        Verify.equal(recovery.submit(first), LimitEditor.Result.CONFIRMED);
        var paused = LimitEditor.observe(observer, PATH, null);
        Verify.equal(paused.limit(), 0);
        Verify.equal(paused.base(), new LimitEditor.Base(PATH, 6, 5));
        Verify.equal(paused.generation(), observer.exists(first.receipt(), false).getCzxid());
        Verify.equal(observer.getChildren(LimitEditor.RECEIPTS, false).size(), 4);
        System.out.println("new JVM: pause and edit-A CONFIRMED, current 0/r6/v5, four receipts");

        // Fixture only: an in-place rewrite, even with identical bytes, invalidates the evidence.
        admin.setData(change.receipt(), change.body(), 0);
        Verify.equal(recovery.lookup(change), LimitEditor.Result.UNKNOWN);
        Verify.equal(recovery.submit(change), LimitEditor.Result.UNKNOWN);
        Verify.equal(recovery.open(), paused);
        System.out.println("rewritten receipt UNKNOWN; current unchanged");
    }
}
