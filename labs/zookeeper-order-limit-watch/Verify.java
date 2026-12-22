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
    record Limit(int max, long generation, int version) {
        boolean accepts(int requested) { return requested > 0 && requested <= max; }
    }
    static final Limit PAUSED = new Limit(0, 0, -1);

    // A single refresh loop owns updates; watch callbacks only wake that loop.
    static Limit refresh(ZooKeeper zk, Watcher wake) throws Exception {
        for (int attempt=0; attempt<4; attempt++) {
            var stat=new Stat();
            byte[] body;
            try {
                body=zk.getData(NODE,wake,stat);
            } catch (KeeperException.NoNodeException gone) {
                // The node may have appeared between getData and exists.
                if (zk.exists(NODE,wake)==null) return PAUSED;
                continue;
            }
            String value=body==null ? "" : new String(body,StandardCharsets.UTF_8);
            if (!value.matches("[0-9]{1,3}")) return new Limit(0,stat.getCzxid(),stat.getVersion());
            return new Limit(Integer.parseInt(value),stat.getCzxid(),stat.getVersion());
        }
        // Busy create/delete cycle: stay paused and retry by the periodic safety sweep.
        return PAUSED;
    }

    static void event(BlockingQueue<WatchedEvent> q, Event.EventType type) throws Exception {
        var got=q.poll(5,TimeUnit.SECONDS);
        if(got==null) throw new AssertionError("missing "+type);
        equal(got.getPath(),NODE);
        equal(got.getType(),type);
    }

    static void recreate(ZooKeeper operator,ZooKeeper worker) throws Exception {
        operator.create(NODE,bytes("5"),ZooDefs.Ids.OPEN_ACL_UNSAFE,CreateMode.PERSISTENT);
        set(operator,"8",0);
        set(operator,"4",1);
        var calls=new LinkedBlockingQueue<WatchedEvent>();
        Watcher wake=e -> { if(NODE.equals(e.getPath())) calls.add(e); };
        var prior=refresh(worker,wake);
        equal(prior.max(),4);
        equal(prior.version(),2);
        equal(prior.accepts(3),true);

        operator.delete(NODE,2);
        event(calls,Event.EventType.NodeDeleted);
        var missing=refresh(worker,wake);
        equal(missing,PAUSED);
        equal(missing.accepts(1),false);

        operator.create(NODE,bytes("1"),ZooDefs.Ids.OPEN_ACL_UNSAFE,CreateMode.PERSISTENT);
        event(calls,Event.EventType.NodeCreated);
        var fresh=refresh(worker,wake);
        equal(fresh.version(),0);
        equal(fresh.max(),1);
        if(fresh.generation()==prior.generation())
            throw new AssertionError("same-path recreation did not change creation zxid");
        equal(fresh.accepts(3),false);
        equal(fresh.accepts(1),true);
        System.out.println("old 4/v2 accepted 3; absent rejected 1; recreated 1/v0 accepts 1, rejects 3");

        // No refresh between delete and recreate: the old watch only needs to wake us once.
        operator.delete(NODE,0);
        operator.create(NODE,bytes("invalid"),ZooDefs.Ids.OPEN_ACL_UNSAFE,CreateMode.PERSISTENT);
        event(calls,Event.EventType.NodeDeleted);
        var invalid=refresh(worker,wake);
        equal(invalid.max(),0);
        equal(invalid.version(),0);
        equal(invalid.accepts(1),false);
        if(invalid.generation()==fresh.generation())
            throw new AssertionError("second recreation reused creation zxid");

        set(operator,"2",0);
        event(calls,Event.EventType.NodeDataChanged);
        var repaired=refresh(worker,wake);
        equal(repaired.generation(),invalid.generation());
        equal(repaired.version(),1);
        equal(repaired.accepts(2),true);
        equal(repaired.accepts(3),false);
        System.out.println("delete+recreate before refresh: invalid new config paused; repair 2/v1 resumed");
    }

    public static void main(String[] args) throws Exception {
        var path=Path.of(args[0]);
        boolean restart = args.length == 2 && args[1].equals("--after-restart");
        var snapshots = path.resolve("snapshots").toFile();
        var logs = path.resolve("txnlog").toFile();
        if (!restart) {
            Files.createDirectory(snapshots.toPath());
            Files.createDirectory(logs.toPath());
        } else if (!snapshots.isDirectory() || !logs.isDirectory()) {
            throw new IllegalStateException("Expected the previous test server's database");
        }
        System.setProperty("zookeeper.admin.enableServer","false");
        boolean receipt = args.length == 2 && args[1].equals("--write-receipt");
        var server = receipt ? new WriteReceipt.TestServer(snapshots, logs)
                : new ZooKeeperServer(snapshots, logs, 500);
        var factory=ServerCnxnFactory.createFactory(new InetSocketAddress("127.0.0.1",0),16);
        try {
            factory.startup(server);
            if (args.length == 2 && args[1].equals("--reconnect")) {
                Reconnect.run(factory);
                return;
            }
            try(var operator=connect(factory.getLocalPort()); var worker=connect(factory.getLocalPort())) {
                if (restart) {
                    WriteReceipt.afterRestart(operator, worker);
                    return;
                }
                if (server instanceof WriteReceipt.TestServer test) {
                    WriteReceipt.run(test, factory.getLocalPort(), operator, worker);
                    return;
                }
                if (args.length==2 && args[1].equals("--stale-edit")) {
                    try (var other=connect(factory.getLocalPort())) {
                        GuardedEdits.run(operator,other,worker);
                    }
                    return;
                }
                if (args.length==2 && args[1].equals("--recreate")) {
                    recreate(operator,worker);
                    return;
                }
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
