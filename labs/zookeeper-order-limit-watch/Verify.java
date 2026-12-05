import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.concurrent.*;
import org.apache.zookeeper.*;
import org.apache.zookeeper.Watcher.Event;
import org.apache.zookeeper.data.Stat;
import org.apache.zookeeper.server.*;

class Verify {
    static final String NODE = "/store-42-order-limit";
    record Snapshot(String value, int version) {}
    static byte[] bytes(String s) { return s.getBytes(StandardCharsets.UTF_8); }
    static void equal(Object got, Object want) {
        if (!java.util.Objects.equals(got,want))
            throw new AssertionError("expected "+want+", got "+got);
    }
    static ZooKeeper connect(int port) throws Exception {
        var ready=new CountDownLatch(1);
        var zk=new ZooKeeper("127.0.0.1:"+port,5_000,event -> {
            if(event.getState()==Event.KeeperState.SyncConnected) ready.countDown();
        });
        if(!ready.await(5,TimeUnit.SECONDS)) {
            zk.close();
            throw new AssertionError("session did not connect");
        }
        return zk;
    }
    static Snapshot read(ZooKeeper zk,BlockingQueue<WatchedEvent> listener) throws Exception {
        var stat=new Stat();
        byte[] data=listener==null ? zk.getData(NODE,false,stat)
            : zk.getData(NODE,event -> {
                if(event.getType()==Event.EventType.NodeDataChanged) listener.add(event);
            },stat);
        return new Snapshot(new String(data,StandardCharsets.UTF_8),stat.getVersion());
    }
    static void watchEvent(BlockingQueue<WatchedEvent> q) throws Exception {
        var event=q.poll(5,TimeUnit.SECONDS);
        if(event==null) throw new AssertionError("missing NodeDataChanged");
        equal(event.getPath(),NODE);
    }
    static void set(ZooKeeper z,String s,int version) throws Exception {
        equal(z.setData(NODE,bytes(s),version).getVersion(),version+1);
    }
    public static void main(String[] args) throws Exception {
        var path=Path.of(args[0]);
        var snapshots=Files.createDirectory(path.resolve("snapshots")).toFile();
        var logs=Files.createDirectory(path.resolve("txnlog")).toFile();
        System.setProperty("zookeeper.admin.enableServer","false");
        var server=new ZooKeeperServer(snapshots,logs,500);
        var factory=ServerCnxnFactory.createFactory(new InetSocketAddress("127.0.0.1",0),16);
        try {
            factory.startup(server);
            try(var operator=connect(factory.getLocalPort()); var worker=connect(factory.getLocalPort())) {
                operator.create(NODE,bytes("5"),ZooDefs.Ids.OPEN_ACL_UNSAFE,CreateMode.PERSISTENT);
                var first=new LinkedBlockingQueue<WatchedEvent>();
                equal(read(worker,first),new Snapshot("5",0));
                set(operator,"8",0);
                watchEvent(first);
                // Delay re-arming deterministically, just like a worker delayed in handling its notification.
                set(operator,"12",1);
                set(operator,"0",2);
                var next=new LinkedBlockingQueue<WatchedEvent>();
                equal(read(worker,next),new Snapshot("0",3));
                set(operator,"4",3);
                watchEvent(next);
                equal(read(worker,null),new Snapshot("4",4));
                equal(first.size(),0);
                equal(next.size(),0);
                System.out.println("watch 1 fired once; versions 2 and 3 occurred before re-arm; current limit=0/v3");
                System.out.println("watch 2 fired after re-arm; current limit=4/v4");
            }
        } finally {
            factory.shutdown();
        }
    }
}
