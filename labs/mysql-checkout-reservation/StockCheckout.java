import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;

public final class StockCheckout {
    record Line(long sku, int quantity) {}
    record Order(long id, boolean replay) {}

    static final class Unavailable extends SQLException {
        final long sku;
        Unavailable(long sku) { super("unavailable SKU " + sku); this.sku = sku; }
    }
    static final class Conflict extends SQLException {
        Conflict() { super("idempotency key has different checkout items"); }
    }

    static String sqlReserve;

    static Connection connect(String database) throws SQLException {
        var props = new Properties();
        props.setProperty("user", "root");
        props.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        props.setProperty("sslMode", "VERIFY_CA");
        props.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        props.setProperty("trustCertificateKeyStoreType", "PKCS12");
        props.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        props.setProperty("fallbackToSystemTrustStore", "false");
        props.setProperty("connectTimeout", "2500");
        props.setProperty("socketTimeout", "8000");
        props.setProperty("useServerPrepStmts", "true");
        props.setProperty("allowPublicKeyRetrieval", "false");
        int port = Integer.parseInt(System.getenv("LAB_JDBC_PORT"));
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:" + port + "/" + database, props);
    }

    // Canonicalizing by SKU both merges legitimate repeated lines and orders stock locks.
    static SortedMap<Long,Integer> quantities(List<Line> lines) {
        if (lines.isEmpty()) throw new IllegalArgumentException("no checkout items");
        SortedMap<Long,Integer> out = new TreeMap<>();
        for (Line line : lines) {
            if (line.sku() <= 0 || line.quantity() <= 0) throw new IllegalArgumentException("invalid line");
            out.merge(line.sku(), line.quantity(), Math::addExact);
        }
        return out;
    }

    // In a real project include other immutable request terms in the canonical contract.
    static byte[] fingerprint(SortedMap<Long,Integer> quantities) throws Exception {
        StringBuilder text = new StringBuilder();
        quantities.forEach((sku,q) -> text.append(sku).append(':').append(q).append(';'));
        return MessageDigest.getInstance("SHA-256").digest(text.toString().getBytes(StandardCharsets.UTF_8));
    }

    static Order attempt(Connection tx, long buyer, String key, List<Line> items) throws Exception {
        if (tx.getAutoCommit()) throw new IllegalStateException("begin checkout transaction first");
        var needed = quantities(items);
        byte[] digest = fingerprint(needed);
        long orderId;
        try (var insert = tx.prepareStatement(
                "INSERT INTO purchase_order(buyer_id,request_key,payload_hash) VALUES (?,?,?)",
                Statement.RETURN_GENERATED_KEYS)) {
            insert.setLong(1,buyer); insert.setString(2,key); insert.setBytes(3,digest);
            insert.executeUpdate();
            try (var ids = insert.getGeneratedKeys()) {
                check(ids.next(),"new order ID absent"); orderId = ids.getLong(1);
            }
        } catch (SQLException ex) {
            if (ex.getErrorCode() != 1062) throw ex;
            // Locking read reads current committed winner even under REPEATABLE READ.
            try (var get = tx.prepareStatement(
                    "SELECT order_id,payload_hash FROM purchase_order WHERE buyer_id=? AND request_key=? FOR UPDATE")) {
                get.setLong(1,buyer); get.setString(2,key);
                try (var row = get.executeQuery()) {
                    if (!row.next()) throw ex;
                    if (!MessageDigest.isEqual(row.getBytes(2),digest)) throw new Conflict();
                    return new Order(row.getLong(1),true);
                }
            }
        }

        try (var debit = tx.prepareStatement(sqlReserve);
             var hold = tx.prepareStatement("INSERT INTO reservation VALUES (?,?,?)")) {
            for (var entry : needed.entrySet()) {
                long sku = entry.getKey(); int units = entry.getValue();
                debit.setInt(1,units); debit.setLong(2,sku); debit.setInt(3,units);
                if (debit.executeUpdate() != 1) throw new Unavailable(sku);
                hold.setLong(1,orderId); hold.setLong(2,sku); hold.setInt(3,units);
                hold.executeUpdate();
            }
        }
        return new Order(orderId,false);
    }

    static Order checkout(Connection db, long buyer, String requestKey, List<Line> lines) throws Exception {
        check(db.getAutoCommit(),"connection already in transaction");
        db.setAutoCommit(false);
        boolean resolved=false;
        try {
            Order order = attempt(db,buyer,requestKey,lines);
            db.commit(); resolved=true;
            return order;
        } catch (Exception error) {
            try { db.rollback(); resolved=true; }
            catch (SQLException rollbackError) { error.addSuppressed(rollbackError); }
            throw error;
        } finally {
            // An unresolved connection must be closed by its caller, never reset by implicit commit.
            if (resolved) db.setAutoCommit(true);
        }
    }

    static void check(boolean value, String msg) {
        if (!value) throw new AssertionError(msg);
    }

    static long scalar(Connection c, String sql, long... args) throws SQLException {
        try (var s = c.prepareStatement(sql)) {
            for (int i=0;i<args.length;i++) s.setLong(i+1,args[i]);
            try (var r = s.executeQuery()) {
                check(r.next(),sql); return r.getLong(1);
            }
        }
    }
    static long available(Connection c,long id) throws SQLException {
        return scalar(c,"SELECT available FROM sku_stock WHERE sku_id=?",id);
    }

    static void waiting(Connection obs,long owner,long waiter,Future<?> flow,boolean sameKey) throws Exception {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
        String query = """
                SELECT COUNT(*)
                FROM performance_schema.data_lock_waits w
                JOIN performance_schema.threads a ON a.THREAD_ID=w.REQUESTING_THREAD_ID
                JOIN performance_schema.threads b ON b.THREAD_ID=w.BLOCKING_THREAD_ID
                WHERE a.PROCESSLIST_ID=? AND b.PROCESSLIST_ID=?
                """;
        String uniqueIndexWait = """
                SELECT COUNT(*) FROM performance_schema.data_locks l
                JOIN performance_schema.threads t ON t.THREAD_ID=l.THREAD_ID
                WHERE t.PROCESSLIST_ID=? AND l.OBJECT_NAME='purchase_order'
                  AND l.INDEX_NAME='checkout_key' AND l.LOCK_STATUS='WAITING'
                """;
        while (System.nanoTime()<until) {
            boolean blocked = sameKey ? scalar(obs,uniqueIndexWait,waiter)>0 :
                    scalar(obs,query,waiter,owner)>0;
            if (blocked) return;
            check(!flow.isDone(),"the second transaction returned without waiting");
            Thread.sleep(18);
        }
        throw new AssertionError("no InnoDB row wait seen");
    }

    record Race(Order first, Order second, Long unavailable) {}
    static Race compete(Connection obs,long buyerA,String keyA,long buyerB,String keyB,long sku,
                        long stockBefore,long priorOrders) throws Exception {
        try (var a=connect("checkout_lab"); var pool=Executors.newSingleThreadExecutor()) {
            a.setAutoCommit(false);
            boolean committed=false;
            try {
                Order first=attempt(a,buyerA,keyA,List.of(new Line(sku,1)));
                check(!first.replay(),"first attempt must create order");
                check(available(obs,sku)==stockBefore,"uncommitted inventory visible");
                check(scalar(obs,"SELECT COUNT(*) FROM purchase_order")==priorOrders,"uncommitted order visible");
                var ready=new CompletableFuture<Long>();
                var result=pool.submit(() -> {
                    try (var b=connect("checkout_lab")) {
                        ready.complete(scalar(b,"SELECT CONNECTION_ID()"));
                        return checkout(b,buyerB,keyB,List.of(new Line(sku,1)));
                    } catch (Exception e) {
                        ready.completeExceptionally(e); throw e;
                    }
                });
                try {
                    waiting(obs,scalar(a,"SELECT CONNECTION_ID()"),ready.get(4,TimeUnit.SECONDS),result,
                            buyerA==buyerB && keyA.equals(keyB));
                    a.commit(); committed=true;
                } finally {
                    if (!committed) a.rollback();
                }
                try {
                    return new Race(first,result.get(8,TimeUnit.SECONDS),null);
                } catch (ExecutionException e) {
                    if (e.getCause() instanceof Unavailable failed) return new Race(first,null,failed.sku);
                    throw e;
                }
            } finally {
                if (!committed) a.rollback();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        Path root=Path.of(args[0]);
        sqlReserve=Files.readString(root.resolve("reserve.sql"));
        try (var db=connect(""); var cur=db.createStatement()) {
            cur.execute("CREATE DATABASE checkout_lab");
            cur.execute("USE checkout_lab");
            try (var tls=cur.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
                check(tls.next() && !tls.getString(2).isEmpty(),"no TLS connection");
            }
            try (var version=cur.executeQuery("SELECT VERSION(),@@transaction_isolation")) {
                check(version.next() && version.getString(1).equals("8.0.46") &&
                            version.getString(2).equals("REPEATABLE-READ"),"unexpected MySQL or isolation");
            }
            for(String ddl:Files.readString(root.resolve("schema.sql")).split(";"))
                if(!ddl.isBlank()) cur.execute(ddl);
            cur.execute("INSERT INTO sku_stock VALUES (101,1,1),(201,2,1),(301,4,1),(302,0,1),(303,2,1),(401,9,0)");

            // Both previews can legitimately observe the last piece.
            try (var preview=connect("checkout_lab")) {
                check(available(db,101)==1 && available(preview,101)==1,"preview baseline");
            }
            Race last=compete(db,7,"req-01",8,"req-01",101,1,0);
            check(last.second()==null && last.unavailable()==101 && available(db,101)==0,"last-piece oversell");
            check(scalar(db,"SELECT COUNT(*) FROM purchase_order")==1,"loser left a speculative order");
            check(scalar(db,"SELECT SUM(units) FROM reservation WHERE sku_id=101")==1,"last-piece reservation");
            Race retry=compete(db,7,"req-02",7,"req-02",201,2,1);
            check(retry.second()!=null && retry.second().replay() && retry.first().id()==retry.second().id()
                    && available(db,201)==1,"same request spent twice");
            try {
                checkout(db,7,"req-02",List.of(new Line(201,2)));
                throw new AssertionError("changed payload accepted");
            } catch (Conflict expected) {
                check(available(db,201)==1,"changed replay touched original stock");
            }
            try {
                checkout(db,7,"req-03",List.of(new Line(302,1),new Line(301,2)));
                throw new AssertionError("out-of-stock second SKU not detected");
            } catch (Unavailable e) {
                check(e.sku==302 && available(db,301)==4,"first SKU not rolled back");
                check(scalar(db,"SELECT COUNT(*) FROM purchase_order WHERE request_key='req-03'")==0,"orphan order");
            }
            try {
                checkout(db,7,"req-off",List.of(new Line(401,1)));
                throw new AssertionError("off-shelf SKU still sold");
            } catch (Unavailable e) {
                check(e.sku==401 && available(db,401)==9,"off-shelf stock touched");
            }
            cur.execute("UPDATE sku_stock SET available=1 WHERE sku_id=302");
            Order next=checkout(db,7,"req-03",List.of(new Line(302,1),new Line(301,2)));
            check(!next.replay() && available(db,301)==2 && available(db,302)==0,"restock retry failed");
            Order merged=checkout(db,7,"req-04",List.of(new Line(303,1),new Line(303,1)));
            check(scalar(db,"SELECT units FROM reservation WHERE order_id=?",merged.id())==2L &&
                  available(db,303)==0,"duplicate item rows not normalized");
            try (var obs=connect("checkout_lab")) {
                check(scalar(obs,"SELECT COUNT(*) FROM purchase_order")==4,"order total");
                check(scalar(obs,"SELECT COUNT(*) FROM reservation")==5,"reservation total");
                check(scalar(obs,"SELECT SUM(units) FROM reservation WHERE sku_id=201")==1,"repeat lock result");
            }
        }
        System.out.println("MySQL 8.0.46 / Connector/J 8.4.0 / TLS / REPEATABLE READ");
        System.out.println("PASS: both previews saw 1, real lock -> one winning order and one rejection");
        System.out.println("PASS: concurrent same checkout key -> same order only once; changed request rejected");
        System.out.println("PASS: second SKU failure rolled first back; restock retry succeeds; off-shelf not sold");
        System.out.println("PASS: duplicate 303 lines -> one hold for two units; four committed orders, five holds");
    }
}
