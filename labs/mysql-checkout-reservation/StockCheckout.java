import java.io.IOException;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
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
        return connect(database,Integer.parseInt(System.getenv("LAB_JDBC_PORT")));
    }

    static Connection connect(String database,int port) throws SQLException {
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
        return attempt(tx,buyer,key,items,1800);
    }

    static Order attempt(Connection tx, long buyer, String key, List<Line> items, long expiresAt) throws Exception {
        if (tx.getAutoCommit()) throw new IllegalStateException("begin checkout transaction first");
        var needed = quantities(items);
        byte[] digest = fingerprint(needed);
        long orderId;
        try (var insert = tx.prepareStatement(
                "INSERT INTO purchase_order(buyer_id,request_key,payload_hash,expires_at) VALUES (?,?,?,?)",
                Statement.RETURN_GENERATED_KEYS)) {
            insert.setLong(1,buyer); insert.setString(2,key); insert.setBytes(3,digest); insert.setLong(4,expiresAt);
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
             var hold = tx.prepareStatement("INSERT INTO reservation(order_id,sku_id,units) VALUES (?,?,?)")) {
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
        return checkout(db,buyer,requestKey,lines,1800);
    }

    static Order checkout(Connection db, long buyer, String requestKey, List<Line> lines,
                          long expiresAt) throws Exception {
        check(db.getAutoCommit(),"connection already in transaction");
        db.setAutoCommit(false);
        boolean resolved=false;
        try {
            Order order = attempt(db,buyer,requestKey,lines,expiresAt);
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

    static int update(Connection tx, String sql, long... args) throws SQLException {
        try (var st=tx.prepareStatement(sql)) {
            for (int i=0;i<args.length;i++) st.setLong(i+1,args[i]);
            return st.executeUpdate();
        }
    }

    static boolean closeDue(Connection tx, long id, long cutoff, boolean failAfterFirst) throws SQLException {
        if (tx.getAutoCommit()) throw new IllegalStateException("close needs its own transaction");
        if (update(tx,"UPDATE purchase_order SET status='CLOSED' " +
                "WHERE order_id=? AND status='PENDING' AND expires_at<=?",id,cutoff)!=1) return false;
        List<Line> held=new ArrayList<>();
        try (var st=tx.prepareStatement("SELECT sku_id,units,released FROM reservation "+
                "WHERE order_id=? ORDER BY sku_id FOR UPDATE")) {
            st.setLong(1,id);
            try (var r=st.executeQuery()) {
                while(r.next()) {
                    if (r.getBoolean(3)) throw new SQLException("pending order had released reservation");
                    held.add(new Line(r.getLong(1),r.getInt(2)));
                }
            }
        }
        if (held.isEmpty()) throw new SQLException("pending order lacks reservation");
        for (Line row : held) {
            if (update(tx,"UPDATE sku_stock SET available=available+? WHERE sku_id=?",row.quantity(),row.sku())!=1
                || update(tx,"UPDATE reservation SET released=TRUE WHERE order_id=? AND sku_id=? AND NOT released",
                          id,row.sku())!=1) throw new SQLException("inconsistent stock or reservation");
            if (failAfterFirst) throw new SQLException("test failure after first SKU");
        }
        return true;
    }

    static boolean committedClose(long id,long at,boolean failAfterFirst) throws SQLException {
        try (var tx=connect("checkout_lab")) {
            tx.setAutoCommit(false);
            try {
                boolean result=closeDue(tx,id,at,failAfterFirst);
                tx.commit();
                return result;
            } catch (SQLException error) {
                try { tx.rollback(); }
                catch (SQLException rollbackError) { error.addSuppressed(rollbackError); }
                throw error;
            }
        }
    }

    static void lifecycle(Connection obs) throws Exception {
        long cutoff=1800;
        update(obs,"INSERT INTO sku_stock VALUES (501,10,1),(502,15,1)");
        List<Line> basket=List.of(new Line(502,4), new Line(501,3));
        Order stale=checkout(obs,7,"timeout-a",basket,cutoff);
        Order paid=checkout(obs,8,"timeout-b",List.of(new Line(501,2)),cutoff);
        Order future=checkout(obs,9,"timeout-c",List.of(new Line(502,1)),cutoff+1);
        check(update(obs,"UPDATE purchase_order SET status='PAID' WHERE order_id=? "+
                "AND status='PENDING' AND expires_at>?",paid.id(),cutoff-1)==1,"synthetic pay did not win");
        check(available(obs,501)==5 && available(obs,502)==10,"reserve baseline");
        check(!committedClose(stale.id(),cutoff-1,false) && !committedClose(paid.id(),cutoff,false)
              && !committedClose(future.id(),cutoff,false),"closed non-due or paid order");
        String countDue="SELECT COUNT(*) FROM purchase_order WHERE status='PENDING' AND expires_at<=?";
        check(scalar(obs,countDue,cutoff)==1,"expected one due order");
        try {
            committedClose(stale.id(),cutoff,true);
            throw new AssertionError("missing injected rollback");
        } catch (SQLException injected) {
            check(injected.getMessage().equals("test failure after first SKU"), "unexpected SQL failure");
        }
        check(scalar(obs,countDue,cutoff)==1 && scalar(obs,
                "SELECT COUNT(*) FROM reservation WHERE order_id=? AND released",stale.id())==0
                && available(obs,501)==5 && available(obs,502)==10,"partial release escaped rollback");
        try (var closer=connect("checkout_lab"); var pool=Executors.newSingleThreadExecutor()) {
            closer.setAutoCommit(false);
            try {
                check(closeDue(closer,stale.id(),cutoff,false),"first close missed");
                check(available(obs,501)==5 && available(obs,502)==10,"saw uncommitted release");
                var ready=new CompletableFuture<Long>();
                var duplicate=pool.submit(() -> {
                    try (var other=connect("checkout_lab")) {
                        ready.complete(scalar(other,"SELECT CONNECTION_ID()"));
                        other.setAutoCommit(false);
                        try {
                            boolean hit=closeDue(other,stale.id(),cutoff,false);
                            other.commit();
                            return hit;
                        } catch (SQLException error) {
                            other.rollback();
                            throw error;
                        }
                    } catch (Exception error) {
                        ready.completeExceptionally(error); throw error;
                    }
                });
                waiting(obs,scalar(closer,"SELECT CONNECTION_ID()"),ready.get(4,TimeUnit.SECONDS),duplicate,false);
                closer.commit();
                check(!duplicate.get(8,TimeUnit.SECONDS),"duplicate close consumed release twice");
            } finally {
                closer.rollback();
            }
        }
        Order replay=checkout(obs,7,"timeout-a",basket,cutoff+900);
        check(replay.replay() && replay.id()==stale.id(),"replay after closure created new hold");
        check(scalar(obs,"SELECT COUNT(*) FROM purchase_order WHERE order_id=? AND status='CLOSED' AND expires_at=?",
                     stale.id(),cutoff)==1,"checkout replay reset order or deadline");
        check(scalar(obs,"SELECT COUNT(*) FROM reservation WHERE order_id=? AND released",stale.id())==2
              && scalar(obs,"SELECT COUNT(*) FROM reservation WHERE order_id IN (?,?) AND NOT released",
                        paid.id(),future.id())==2,"other orders sharing SKUs lost their holds");
        check(scalar(obs,countDue,cutoff)==0 && available(obs,501)==8 && available(obs,502)==14,
                "expected only three and four units released");
        check(!committedClose(stale.id(),cutoff+1,false) && committedClose(future.id(),cutoff+1,false)
              && available(obs,501)==8 && available(obs,502)==15,"next cutoff balance");
        System.out.println("MySQL 8.0.46 / Connector/J 8.4.0 / TLS / REPEATABLE READ");
        System.out.println("PASS: real checkout -> 5/10; first-SKU rollback -> 5/10; duplicate close waited in InnoDB");
        System.out.println("PASS: due close -> 8/14; shared paid and future holds intact; checkout replay did not reopen");
        System.out.println("PASS: next cutoff -> 8/15; paid allocation stayed debited");
    }

    // This input belongs AFTER channel-specific authenticity checks and exact amount decoding.
    // The test defines the evidence types itself; they are not an Alipay webhook or API response.
    enum EvidenceKind { NOT_FOUND, PAID }
    enum LateResult { UNKNOWN, UNMATCHED, OTHER_FLOW, QUEUED, DUPLICATE, CONFLICT }
    record PaymentEvidence(EvidenceKind kind, String channel, String merchant, String orderRef,
                           String trade, String currency, long cents) {}

    static LateResult latePayment(Connection tx, PaymentEvidence e) throws SQLException {
        if (tx.getAutoCommit()) throw new IllegalStateException("review needs its own transaction");
        if (e.kind() == EvidenceKind.NOT_FOUND) return LateResult.UNKNOWN;
        if (e.kind() != EvidenceKind.PAID || e.trade() == null || e.trade().isBlank() ||
            e.cents() <= 0) return LateResult.UNMATCHED;

        long orderId;
        try (var find=tx.prepareStatement("""
                SELECT o.order_id, o.status, p.channel, p.merchant, p.currency, p.amount_cents
                FROM payment_attempt_snapshot p JOIN purchase_order o ON p.order_id=o.order_id
                WHERE p.merchant_order_no=? FOR UPDATE
                """)) {
            find.setString(1,e.orderRef());
            try (var row=find.executeQuery()) {
                if (!row.next() || !row.getString(3).equals(e.channel()) ||
                    !row.getString(4).equals(e.merchant()) || !row.getString(5).equals(e.currency()) ||
                    row.getLong(6)!=e.cents()) return LateResult.UNMATCHED;
                if (!row.getString(2).equals("CLOSED")) return LateResult.OTHER_FLOW;
                orderId=row.getLong(1);
            }
        }
        try (var reservations=tx.prepareStatement(
                "SELECT released FROM reservation WHERE order_id=? ORDER BY sku_id FOR UPDATE")) {
            reservations.setLong(1,orderId);
            try (var rows=reservations.executeQuery()) {
                if (!rows.next()) throw new SQLException("closed order has no reservation rows");
                do {
                    if (!rows.getBoolean(1)) throw new SQLException("closed order still has a hold");
                } while (rows.next());
            }
        }

        try (var insert=tx.prepareStatement("""
                INSERT INTO late_payment_review(channel,merchant,trade_no,merchant_order_no,amount_cents,currency)
                VALUES (?,?,?,?,?,?)
                """)) {
            insert.setString(1,e.channel()); insert.setString(2,e.merchant());
            insert.setString(3,e.trade()); insert.setString(4,e.orderRef());
            insert.setLong(5,e.cents()); insert.setString(6,e.currency());
            insert.executeUpdate();
            return LateResult.QUEUED;
        } catch (SQLException duplicate) {
            if (duplicate.getErrorCode()!=1062) throw duplicate;
            try (var read=tx.prepareStatement("""
                    SELECT merchant_order_no,amount_cents,currency FROM late_payment_review
                    WHERE channel=? AND merchant=? AND trade_no=? FOR UPDATE
                    """)) {
                read.setString(1,e.channel()); read.setString(2,e.merchant()); read.setString(3,e.trade());
                try (var row=read.executeQuery()) {
                    if (!row.next()) throw duplicate;
                    return row.getString(1).equals(e.orderRef()) && row.getLong(2)==e.cents()
                         && row.getString(3).equals(e.currency()) ? LateResult.DUPLICATE : LateResult.CONFLICT;
                }
            }
        }
    }

    static LateResult committedLate(PaymentEvidence e) throws SQLException {
        try (var tx=connect("checkout_lab")) {
            tx.setAutoCommit(false);
            try {
                var result=latePayment(tx,e);
                tx.commit();
                return result;
            } catch (SQLException error) {
                try { tx.rollback(); } catch (SQLException rollback) { error.addSuppressed(rollback); }
                throw error;
            }
        }
    }

    static void latePaymentScenario(Connection obs) throws Exception {
        final long cutoff=900, sku=801;
        final String count="SELECT COUNT(*) FROM late_payment_review";
        List<Line> item=List.of(new Line(sku,1));
        update(obs,"INSERT INTO sku_stock VALUES (801,1,1)");
        var before=checkout(obs,7,"late-first",item,cutoff);
        // Fixture freezes expected amount and identities; production should do this transactionally at initiation.
        update(obs,"INSERT INTO payment_attempt_snapshot VALUES ('APP-A',?,'app','fixture','CNY',1990),"+
                   "('APP-A-ALT',?,'app','fixture','CNY',1990)",before.id(),before.id());
        var absent=new PaymentEvidence(EvidenceKind.NOT_FOUND,"app","fixture","APP-A",null,"CNY",0);
        var paid=new PaymentEvidence(EvidenceKind.PAID,"app","fixture","APP-A","TRADE-1","CNY",1990);
        check(available(obs,sku)==0 && committedLate(absent)==LateResult.UNKNOWN &&
              scalar(obs,"SELECT COUNT(*) FROM purchase_order WHERE order_id=? AND status='PENDING'",before.id())==1 &&
              scalar(obs,count)==0 && available(obs,sku)==0,"not-found caused a change");
        check(committedClose(before.id(),cutoff,false) && available(obs,sku)==1,
              "explicit local expiry did not release");
        var next=checkout(obs,8,"late-next",item,cutoff+60);
        check(available(obs,sku)==0,"next buyer didn't take released stock");
        check(committedLate(absent)==LateResult.UNKNOWN && scalar(obs,count)==0,
              "not-found after release produced a review");
        var wrong=new PaymentEvidence(EvidenceKind.PAID,"app","fixture","APP-A","TRADE-1","CNY",1991);
        var wrongMerchant=new PaymentEvidence(EvidenceKind.PAID,"app","other","APP-A","TRADE-1","CNY",1990);
        check(committedLate(wrong)==LateResult.UNMATCHED && committedLate(wrongMerchant)==LateResult.UNMATCHED &&
              scalar(obs,count)==0,"mismatched evidence produced a review");

        try (var tx=connect("checkout_lab")) {
            tx.setAutoCommit(false);
            try {
                check(latePayment(tx,paid)==LateResult.QUEUED,"did not write first review");
                check(scalar(obs,count)==0,"uncommitted review escaped");
            } finally {
                tx.rollback(); // represents a failure after the review write but before commit
            }
        }
        check(scalar(obs,count)==0,"review survived rollback");

        try (var tx=connect("checkout_lab"); var pool=Executors.newSingleThreadExecutor()) {
            tx.setAutoCommit(false);
            try {
                check(latePayment(tx,paid)==LateResult.QUEUED,"retry after rollback did not write");
                var ready=new CompletableFuture<Long>();
                var later=pool.submit(() -> {
                    try (var win=connect("checkout_lab")) {
                        ready.complete(scalar(win,"SELECT CONNECTION_ID()"));
                        win.setAutoCommit(false);
                        var result=latePayment(win,paid);
                        win.commit();
                        return result;
                    } catch (Exception error) { ready.completeExceptionally(error); throw error; }
                });
                waiting(obs,scalar(tx,"SELECT CONNECTION_ID()"),ready.get(4,TimeUnit.SECONDS),later,false);
                tx.commit();
                check(later.get(8,TimeUnit.SECONDS)==LateResult.DUPLICATE,"concurrent replay not deduped");
            } finally {
                tx.rollback();
            }
        }

        var conflictingRef=new PaymentEvidence(EvidenceKind.PAID,"app","fixture","APP-A-ALT","TRADE-1","CNY",1990);
        check(committedLate(conflictingRef)==LateResult.CONFLICT,"same trade under a different payment attempt");
        check(committedLate(paid)==LateResult.DUPLICATE &&
              scalar(obs,count+" WHERE merchant_order_no='APP-A' AND trade_no='TRADE-1' "+
                         "AND amount_cents=1990 AND currency='CNY' AND review_state='PENDING_REVIEW'")==1 &&
              scalar(obs,count)==1,"expected exactly one durable review");
        check(scalar(obs,"SELECT COUNT(*) FROM purchase_order WHERE order_id=? AND status='CLOSED'",before.id())==1 &&
              scalar(obs,"SELECT COUNT(*) FROM reservation WHERE order_id=? AND released",before.id())==1 &&
              scalar(obs,"SELECT COUNT(*) FROM purchase_order WHERE order_id=? AND status='PENDING'",next.id())==1 &&
              scalar(obs,"SELECT COUNT(*) FROM reservation WHERE order_id=? AND NOT released",next.id())==1 &&
              available(obs,sku)==0,"old payment altered orders or stock");
        System.out.println("PASS: NOT_FOUND and mismatched paid evidence produced 0 reviews; local expiry and next hold: stock 1 -> 0 -> 1 -> 0");
        System.out.println("PASS: review rollback remained invisible; real InnoDB wait, replay -> 1 PENDING_REVIEW; same trade with changed reference rejected");
        System.out.println("PASS: old order CLOSED, new hold intact, stock 0; no fulfillment or refund action");
    }

    @FunctionalInterface interface TransactionConnection { Connection open() throws SQLException; }
    @FunctionalInterface interface RetryWait { void afterRollback(int attempt, SQLException error) throws Exception; }

    // Never retry from inside the failed transaction. No generic retry for an
    // exception from commit(): the server may already have accepted the order.
    static Order checkoutWithLockRetry(TransactionConnection connections, long buyer, String key,
                                       List<Line> lines, int maxAttempts, RetryWait wait) throws Exception {
        if (maxAttempts < 1) throw new IllegalArgumentException("positive attempt bound required");
        var fixedLines = List.copyOf(lines);
        for (int run=1; run<=maxAttempts; run++) {
            SQLException retryable = null;
            try (var tx = connections.open()) {
                check(tx.getAutoCommit(), "expected a clean connection");
                tx.setAutoCommit(false);
                Order order = null;
                try {
                    order = attempt(tx,buyer,key,fixedLines);
                } catch (Exception error) {
                    try { tx.rollback(); }
                    catch (SQLException failed) { error.addSuppressed(failed); throw error; }
                    if (!(error instanceof SQLException sql) || run==maxAttempts ||
                            (sql.getErrorCode()!=1205 && sql.getErrorCode()!=1213)) throw error;
                    retryable = sql;
                }
                if (retryable == null) {
                    tx.commit();   // outside retry classification
                    return order;
                }
            }
            wait.afterRollback(run,retryable); // outside the closed transaction
        }
        throw new AssertionError("unreachable retry loop");
    }

    static void verifyLockRetry(Connection obs, boolean deadlock) throws Exception {
        long first = deadlock ? 211 : 111, second = first+1;
        long buyer = deadlock ? 2 : 1;
        String request = deadlock ? "retry-1213" : "retry-1205";
        int expectedError = deadlock ? 1213 : 1205;
        var items = List.of(new Line(second,1),new Line(first,2)); // reversed input is normalized
        update(obs,"INSERT INTO sku_stock VALUES (?,5,1),(?,7,1)",first,second);
        long ordersBefore = scalar(obs,"SELECT COUNT(*) FROM purchase_order");
        long holdsBefore = scalar(obs,"SELECT COUNT(*) FROM reservation");
        var connId = new CompletableFuture<Long>();
        var rolledBack = new CompletableFuture<Integer>();
        var secondConnection = new CompletableFuture<Long>();
        var continueRetry = new CountDownLatch(1);
        try (var blocker=connect("checkout_lab"); var pool=Executors.newSingleThreadExecutor()) {
            blocker.setAutoCommit(false);
            try {
                if (deadlock) {
                    // Keep the legacy worker heavier so this MySQL fixture
                    // selects checkout as the deadlock victim. Not a guarantee
                    // of which transaction wins in production.
                    check(update(blocker,"UPDATE legacy_work SET touched=touched+1")==64,
                            "did not enlarge legacy transaction for the controlled victim choice");
                }
                check(update(blocker,"UPDATE sku_stock SET available=available+1 WHERE sku_id=?",second)==1,
                        "second SKU wasn't locked");
                var f = pool.submit(() -> checkoutWithLockRetry(() -> {
                    var c = connect("checkout_lab");
                    try {
                        update(c,deadlock ? "SET SESSION innodb_lock_wait_timeout=6"
                                          : "SET SESSION innodb_lock_wait_timeout=1");
                        long id = scalar(c,"SELECT CONNECTION_ID()");
                        if (!connId.complete(id)) secondConnection.complete(id);
                        return c;
                    } catch (SQLException ex) {
                        c.close();
                        connId.completeExceptionally(ex);
                        throw ex;
                    }
                },buyer,request,items,2,(run,error) -> {
                    check(run==1,"unexpected additional retry");
                    rolledBack.complete(error.getErrorCode());
                    check(continueRetry.await(8,TimeUnit.SECONDS),"timed out waiting for test to release blocker");
                }));
                long worker=connId.get(4,TimeUnit.SECONDS);
                waiting(obs,scalar(blocker,"SELECT CONNECTION_ID()"),worker,f,false);
                // First SKU is already locked by checkout; the blocked lock is on the second.
                check(scalar(obs,"""
                    SELECT COUNT(*) FROM performance_schema.data_locks AS l
                    JOIN performance_schema.threads AS t ON t.THREAD_ID=l.THREAD_ID
                    WHERE t.PROCESSLIST_ID=? AND l.OBJECT_NAME='sku_stock' AND l.INDEX_NAME='PRIMARY'
                    AND l.LOCK_STATUS='GRANTED' AND l.LOCK_MODE LIKE 'X%' AND l.LOCK_DATA=CAST(? AS CHAR)
                    """, worker,first)>0,"first SKU was not locked before second wait");
                if (deadlock) {
                    // Deliberately invert the normal SKU order in this test fixture only.
                    check(update(blocker,"UPDATE sku_stock SET available=available+1 WHERE sku_id=?",first)==1,
                            "reverse legacy lock not acquired");
                }
                check(rolledBack.get(6,TimeUnit.SECONDS)==expectedError,"unexpected error on controlled contention");
                check(available(obs,first)==5 && available(obs,second)==7,
                        "failed attempt leaked inventory update");
                check(scalar(obs,"SELECT COUNT(*) FROM purchase_order")==ordersBefore &&
                            scalar(obs,"SELECT COUNT(*) FROM reservation")==holdsBefore,
                        "failed attempt left an order or reservation");
                blocker.rollback();
                continueRetry.countDown();

                Order accepted=f.get(8,TimeUnit.SECONDS);
                check(secondConnection.get(1,TimeUnit.SECONDS)!=worker,"retry reused failed physical connection");
                check(!accepted.replay() && available(obs,first)==3 && available(obs,second)==6,
                        "fresh retry committed the wrong inventory");
                check(scalar(obs,"SELECT COUNT(*) FROM purchase_order")==ordersBefore+1 &&
                            scalar(obs,"SELECT COUNT(*) FROM reservation WHERE order_id=?",accepted.id())==2 &&
                            scalar(obs,"SELECT SUM(units) FROM reservation WHERE order_id=?",accepted.id())==3,
                        "retry did not create exactly one order with both holds");
                Order replay=checkoutWithLockRetry(() -> connect("checkout_lab"),buyer,request,items,2,
                        (run,error) -> { throw new AssertionError("same-key replay should not need retry",error); });
                check(replay.replay() && replay.id()==accepted.id() && available(obs,first)==3 &&
                        available(obs,second)==6,"committed replay repeated debit");
                System.out.printf("PASS: %d: first-SKU lock seen, failed order/holds absent, same key new transaction -> 3/6 once%n",
                                  expectedError);
            } finally {
                continueRetry.countDown();
                blocker.rollback();
            }
        }
    }

    static void verifyRetryExhaustion(Connection obs) throws Exception {
        update(obs,"INSERT INTO sku_stock VALUES (311,5,1),(312,7,1)");
        var items=List.of(new Line(311,2),new Line(312,1));
        var starts=new java.util.concurrent.atomic.AtomicInteger();
        var waits=new java.util.concurrent.atomic.AtomicInteger();
        long before=scalar(obs,"SELECT COUNT(*) FROM purchase_order");
        try (var blocker=connect("checkout_lab")) {
            blocker.setAutoCommit(false);
            update(blocker,"UPDATE sku_stock SET available=available+1 WHERE sku_id=312");
            try {
                checkoutWithLockRetry(() -> {
                    starts.incrementAndGet();
                    var c=connect("checkout_lab");
                    try { update(c,"SET SESSION innodb_lock_wait_timeout=1"); return c; }
                    catch (SQLException ex) { c.close(); throw ex; }
                },3,"retry-limit",items,2,(run,error) -> waits.incrementAndGet());
                throw new AssertionError("checkout ignored persistent lock");
            } catch (SQLException ex) {
                check(ex.getErrorCode()==1205 && starts.get()==2 && waits.get()==1,
                        "retry bound or classified error changed");
            } finally { blocker.rollback(); }
        }
        check(available(obs,311)==5 && available(obs,312)==7 &&
                scalar(obs,"SELECT COUNT(*) FROM purchase_order")==before &&
                scalar(obs,"SELECT COUNT(*) FROM reservation WHERE sku_id IN (311,312)")==0,
                "retry exhaustion left checkout changes");
        System.out.println("PASS: persistent 1205: exactly two attempts; no stock or order changes");

        update(obs,"UPDATE sku_stock SET available=0 WHERE sku_id=312");
        starts.set(0);
        try {
            checkoutWithLockRetry(() -> {
                starts.incrementAndGet();
                return connect("checkout_lab");
            },3,"no-stock",items,2,(run,error) -> {
                throw new AssertionError("business rejection was retried",error);
            });
            throw new AssertionError("out-of-stock retry unexpectedly succeeded");
        } catch (Unavailable e) {
            check(e.sku==312 && starts.get()==1 && available(obs,311)==5 && available(obs,312)==0 &&
                    scalar(obs,"SELECT COUNT(*) FROM purchase_order")==before &&
                    scalar(obs,"SELECT COUNT(*) FROM reservation WHERE sku_id IN (311,312)")==0,
                    "business rejection did not roll back or unexpectedly retried");
        }
        System.out.println("PASS: business rejection: one attempt, no order, first SKU restored");
    }

    static void retryScenario(Connection obs) throws Exception {
        check(scalar(obs,"SELECT @@innodb_rollback_on_timeout")==0 &&
                scalar(obs,"SELECT @@innodb_deadlock_detect")==1,"unexpected InnoDB error behavior");
        update(obs,"CREATE TABLE legacy_work (id INT PRIMARY KEY,touched INT NOT NULL) ENGINE=InnoDB");
        for (int i=1; i<=64; i++) update(obs,"INSERT INTO legacy_work VALUES (?,0)",i);
        verifyLockRetry(obs,false);
        verifyLockRetry(obs,true);
        verifyRetryExhaustion(obs);
    }

    // A one-connection loopback relay. It does not terminate or decode TLS.
    // The test arms exactly one direction after a completed statement and just before JDBC commit.
    static final class CommitCut implements AutoCloseable {
        private final ServerSocket listener = new ServerSocket();
        private final Socket upstream = new Socket();
        private final ExecutorService workers = Executors.newFixedThreadPool(2);
        private final boolean cutReply;
        private final CountDownLatch cut = new CountDownLatch(1);
        private volatile Socket client;
        private volatile boolean armed;
        private volatile boolean closed;
        private volatile IOException failure;

        CommitCut(boolean cutReply) throws IOException {
            this.cutReply = cutReply;
            try {
                listener.bind(new InetSocketAddress("127.0.0.1",0));
                workers.submit(() -> {
                    try {
                        client = listener.accept();
                        upstream.connect(new InetSocketAddress("127.0.0.1",
                                Integer.parseInt(System.getenv("LAB_JDBC_PORT"))),2500);
                        workers.submit(() -> relay(upstream,client,true));
                        relay(client,upstream,false);
                    } catch (IOException e) {
                        if (!closed) failure=e;
                        disconnect();
                    }
                });
            } catch (IOException e) {
                close();
                throw e;
            }
        }

        private void relay(Socket from,Socket to,boolean reply) {
            try {
                var input=from.getInputStream();
                var output=to.getOutputStream();
                byte[] buffer=new byte[8192];
                for (int n; (n=input.read(buffer))>=0;) {
                    if (armed && cutReply==reply && n>0) {
                        // Withhold bytes in the selected direction, then break transport on both sides.
                        cut.countDown();
                        disconnect();
                        return;
                    }
                    output.write(buffer,0,n);
                }
            } catch (IOException e) {
                if (!closed) failure=e;
            } finally {
                disconnect();
            }
        }

        private void disconnect() {
            closed=true;
            for (var socket : new Socket[]{client,upstream})
                if (socket!=null) try { socket.close(); } catch (IOException ignored) {}
            try { listener.close(); } catch (IOException ignored) {}
        }

        @Override public void close() throws IOException {
            disconnect();
            workers.shutdownNow();
            try {
                if (!workers.awaitTermination(3,TimeUnit.SECONDS))
                    throw new IOException("loopback relay did not stop");
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("interrupted while closing loopback relay",e);
            }
        }
    }

    // Only the fixture wraps the JDBC commit call; application retry logic is unchanged.
    static Connection withCommitCut(Connection db,CommitCut relay) {
        return (Connection)Proxy.newProxyInstance(Connection.class.getClassLoader(),
                new Class<?>[]{Connection.class},(proxy,method,args) -> {
            if (method.getName().equals("commit")) {
                // Text protocol round trip flushes any preceding prepared-statement close frames.
                try (var s=db.createStatement(); var rs=s.executeQuery("SELECT 1")) {
                    check(rs.next() && rs.getInt(1)==1,"pre-commit barrier");
                }
                relay.armed=true;
            }
            try { return method.invoke(db,args); }
            catch (InvocationTargetException e) { throw e.getCause(); }
        });
    }

    static void verifyCommitGap(Connection obs,boolean cutReply) throws Exception {
        long buyer=cutReply?41:42;
        long a=cutReply?411:421, b=a+1;
        String key="stable-checkout-request";
        List<Line> items=List.of(new Line(a,2),new Line(b,1));
        update(obs,"INSERT INTO sku_stock VALUES (?,5,1),(?,7,1)",a,b);
        var connectionId=new java.util.concurrent.atomic.AtomicLong();
        String state;
        try (var relay=new CommitCut(cutReply)) {
            try {
                checkoutWithLockRetry(() -> {
                    check(connectionId.get()==0,"commit error was retried on the same entry point");
                    var db=connect("checkout_lab",relay.listener.getLocalPort());
                    try {
                        connectionId.set(scalar(db,"SELECT CONNECTION_ID()"));
                        return withCommitCut(db,relay);
                    } catch (SQLException | RuntimeException | Error e) {
                        try { db.close(); } catch (SQLException closeError) { e.addSuppressed(closeError); }
                        throw e;
                    }
                },buyer,key,items,2,(run,error) -> {
                    throw new AssertionError("commit gap classified as a lock error",error);
                });
                throw new AssertionError("client saw success despite network interruption");
            } catch (SQLException e) {
                state=e.getSQLState();
                check(("08007".equals(state) || "08S01".equals(state)) && relay.armed
                        && relay.cut.await(2,TimeUnit.SECONDS) && relay.failure==null,
                        "expected JDBC connection/transaction-result error after the selected cut: "+e);
            }
        }
        check(connectionId.get()>0,"fault path never reached database");
        long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(4);
        String stillOpen="SELECT COUNT(*) FROM performance_schema.threads WHERE PROCESSLIST_ID=?";
        while (scalar(obs,stillOpen,connectionId.get())!=0 && System.nanoTime()<until) Thread.sleep(20);
        check(scalar(obs,stillOpen,connectionId.get())==0,"interrupted server session still open");

        String orderSql="SELECT COALESCE(MAX(order_id),0) FROM purchase_order WHERE buyer_id=? AND request_key='stable-checkout-request'";
        long original=scalar(obs,orderSql,buyer);
        check((original!=0)==cutReply && available(obs,a)==(cutReply?3:5)
                && available(obs,b)==(cutReply?6:7)
                && scalar(obs,"SELECT COUNT(*) FROM reservation WHERE sku_id IN (?,?)",a,b)==(cutReply?2:0),
                "unexpected independently observed original transaction");
        try (var lookup=connect("checkout_lab")) {
            check(scalar(lookup,orderSql,buyer)==original,"fresh connection lookup disagreed");
        }
        var result=checkoutWithLockRetry(() -> connect("checkout_lab"),buyer,key,items,2,
                (run,error) -> { throw new AssertionError("unexpected follow-up lock error",error); });
        check(result.replay()==cutReply && (!cutReply || result.id()==original),
                "did not resolve original request correctly");
        try (var replay=connect("checkout_lab")) {
            var again=checkout(replay,buyer,key,items);
            check(again.replay() && again.id()==result.id(),"repeat did not return same order");
            try {
                checkout(replay,buyer,key,List.of(new Line(a,3),new Line(b,1)));
                throw new AssertionError("changed payload accepted");
            } catch (Conflict expected) { /* same key does not authorize different goods */ }
        }
        check(scalar(obs,"SELECT COUNT(*) FROM purchase_order WHERE buyer_id=?",buyer)==1
                && scalar(obs,"SELECT COUNT(*) FROM reservation WHERE order_id=? AND NOT released",result.id())==2
                && scalar(obs,"SELECT units FROM reservation WHERE order_id=? AND sku_id=?",result.id(),a)==2
                && scalar(obs,"SELECT units FROM reservation WHERE order_id=? AND sku_id=?",result.id(),b)==1
                && available(obs,a)==3 && available(obs,b)==6,"recovery applied checkout more than once");
        System.out.printf("PASS: cut %s; JDBC=%s; initial order %s; original-key %s -> one order, two holds, stock 3/6%n",
                cutReply?"server reply":"client COMMIT",state,cutReply?"committed":"absent",
                cutReply?"replayed":"created");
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
            if (args.length == 2 && args[1].equals("--commit-gap")) {
                verifyCommitGap(db,false);
                verifyCommitGap(db,true);
                return;
            }
            if (args.length == 2 && args[1].equals("--lock-retry")) { retryScenario(db); return; }
            if (args.length == 2 && args[1].equals("--lifecycle")) { lifecycle(db); return; }
            if (args.length == 2 && args[1].equals("--late-payment")) {
                for (String ddl:Files.readString(root.resolve("late-payment.sql")).split(";"))
                    if (!ddl.isBlank()) cur.execute(ddl);
                latePaymentScenario(db);
                return;
            }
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
