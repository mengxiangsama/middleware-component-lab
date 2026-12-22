import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.List;
import java.util.Objects;

import org.apache.zookeeper.CreateMode;
import org.apache.zookeeper.KeeperException;
import org.apache.zookeeper.Op;
import org.apache.zookeeper.Watcher;
import org.apache.zookeeper.ZooKeeper;
import org.apache.zookeeper.data.ACL;
import org.apache.zookeeper.data.Stat;

/** One trusted management service owns both paths. Never delete or reset the revision node. */
public final class LimitEditor {
    private static final byte[] MARKER = "order-limit-v1".getBytes(StandardCharsets.US_ASCII);
    private final ZooKeeper zk;
    private final String path;
    private final String revisionPath;
    private final List<ACL> acl;

    public record Base(String path, int revision, int version) {
        public Base {
            Objects.requireNonNull(path);
            if (revision < 0 || version < 0 || revision == Integer.MAX_VALUE || version == Integer.MAX_VALUE) {
                throw new IllegalArgumentException("Expected two bounded, non-wildcard versions");
            }
        }
    }

    public record View(Base base, int limit, long generation) {}

    public LimitEditor(ZooKeeper zk, String path, List<ACL> acl) {
        this.zk = Objects.requireNonNull(zk);
        this.path = Objects.requireNonNull(path);
        this.revisionPath = path + "-revision";
        this.acl = List.copyOf(acl);
    }

    private static byte[] encode(int limit) {
        if (limit < 0 || limit > 999) throw new IllegalArgumentException("Expected 0..999");
        return Integer.toString(limit).getBytes(StandardCharsets.US_ASCII);
    }

    /** Provision a new store once. Never call this for recovery or on a missing revision. */
    public void provision(int limit) throws KeeperException, InterruptedException {
        zk.multi(List.of(
                Op.create(revisionPath, MARKER, acl, CreateMode.PERSISTENT),
                Op.create(path, encode(limit), acl, CreateMode.PERSISTENT)));
    }

    /** Both data records must come from the same committed write, even if reads straddle a change. */
    public View open() throws KeeperException, InterruptedException {
        return observe(zk, path, null);
    }

    /** Watch both records when a Worker needs a verified snapshot. Never reuse a failed read. */
    public static View observe(ZooKeeper zk, String path, Watcher wake)
            throws KeeperException, InterruptedException {
        Stat rev = new Stat();
        Stat data = new Stat();
        byte[] marker = zk.getData(path + "-revision", wake, rev);
        byte[] body = zk.getData(path, wake, data);
        if (!Arrays.equals(MARKER, marker) || rev.getMzxid() != data.getMzxid()) {
            throw new IllegalStateException("Inconsistent revision and limit, reload and reconcile");
        }
        String value = body == null ? "" : new String(body, StandardCharsets.US_ASCII);
        if (!value.matches("[0-9]{1,3}")) throw new IllegalStateException("Invalid order limit");
        return new View(new Base(path, rev.getVersion(), data.getVersion()),
                Integer.parseInt(value), data.getCzxid());
    }

    // Use the base retained for this edit. Never fetch fresh versions to retry a rejected command.
    private Op advance(Base base) {
        if (!path.equals(base.path())) throw new IllegalArgumentException("Wrong store");
        return Op.setData(revisionPath, MARKER, base.revision());
    }

    public enum Action { CHANGE, REPLACE }

    public enum Result { APPLIED, CONFIRMED, KEY_CONFLICT, UNKNOWN }

    // Provision once, outside the store subtrees. Only the management service creates children.
    public static final String RECEIPTS = "/order-limit-receipts";

    public record Write(String id, Base base, Action action, int limit) {
        public Write {
            if (id == null || !id.matches("[A-Za-z0-9_-]{1,64}")) {
                throw new IllegalArgumentException("Expected an opaque write ID");
            }
            Objects.requireNonNull(base);
            Objects.requireNonNull(action);
            encode(limit);
        }

        String receipt() {
            return RECEIPTS + "/" + id;
        }

        byte[] body() {
            // A valid ZooKeeper path cannot contain a newline. Persist the original intent.
            return String.join("\n", "limit-write-v1", id, base.path(),
                    Integer.toString(base.revision()), Integer.toString(base.version()),
                    action.name(), Integer.toString(limit)).getBytes(StandardCharsets.UTF_8);
        }
    }

    private List<Op> operations(Base base, Action action, int limit) {
        return switch (action) {
            case CHANGE -> List.of(advance(base), Op.setData(path, encode(limit), base.version()));
            case REPLACE -> List.of(advance(base), Op.delete(path, base.version()),
                    Op.create(path, encode(limit), acl, CreateMode.PERSISTENT));
        };
    }

    public void change(Base base, int limit) throws KeeperException, InterruptedException {
        zk.multi(operations(base, Action.CHANGE, limit));
    }

    public void replace(Base base, int limit) throws KeeperException, InterruptedException {
        zk.multi(operations(base, Action.REPLACE, limit));
    }

    private void validateStore(Write write) {
        if (!path.equals(write.base().path()) || path.equals(RECEIPTS) || path.startsWith(RECEIPTS + "/")) {
            throw new IllegalArgumentException("Wrong store or reserved receipt namespace");
        }
    }

    /** Submit only an authorized, durable intent. A transport failure is not a rejection. */
    public Result submit(Write write) throws KeeperException, InterruptedException {
        validateStore(write);
        var batch = new java.util.ArrayList<Op>();
        // First claim the key. A committed retry must find it before checking now-stale versions.
        batch.add(Op.create(write.receipt(), write.body(), acl, CreateMode.PERSISTENT));
        batch.addAll(operations(write.base(), write.action(), write.limit()));
        try {
            zk.multi(batch);
            return Result.APPLIED;
        } catch (KeeperException.NodeExistsException duplicate) {
            return lookup(write);
        }
    }

    /** Read-only reconciliation, including after reconnect. Never substitutes a newer edit base. */
    public Result lookup(Write write) throws KeeperException, InterruptedException {
        validateStore(write);
        Stat stat = new Stat();
        byte[] body;
        try {
            body = zk.getData(write.receipt(), false, stat);
        } catch (KeeperException.NoNodeException absent) {
            return Result.UNKNOWN;
        }
        if (stat.getEphemeralOwner() != 0 || stat.getVersion() != 0
                || stat.getCzxid() != stat.getMzxid() || body == null) {
            return Result.UNKNOWN;
        }
        return Arrays.equals(body, write.body()) ? Result.CONFIRMED : Result.KEY_CONFLICT;
    }
}
