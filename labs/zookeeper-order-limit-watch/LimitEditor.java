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

    public void change(Base base, int limit) throws KeeperException, InterruptedException {
        zk.multi(List.of(advance(base), Op.setData(path, encode(limit), base.version())));
    }

    public void replace(Base base, int limit) throws KeeperException, InterruptedException {
        zk.multi(List.of(advance(base), Op.delete(path, base.version()),
                Op.create(path, encode(limit), acl, CreateMode.PERSISTENT)));
    }
}
