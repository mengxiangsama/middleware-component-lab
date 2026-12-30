import java.sql.*;
import java.nio.file.*;
import java.util.concurrent.*;

class Verify {
    enum Result { UNKNOWN, FAILED, SUCCESS }
    enum Decision { ACCEPTED, REJECTED }

    // Construct only from an authenticated, final return decision, not from an amount.
    record ReturnEvidence(String lineId, String requestId, int units, String reference, Decision decision) {
        ReturnEvidence {
            if(lineId==null || lineId.isBlank() || requestId==null || requestId.isBlank() ||
               units<1 || reference==null || reference.isBlank() || decision==null)
                throw new IllegalArgumentException("incomplete return evidence");
            // Warehouse references have no boundary whitespace. Never silently rewrite an ID.
            int first = reference.codePointAt(0);
            int last = reference.codePointBefore(reference.length());
            if (Character.isWhitespace(first) || Character.isSpaceChar(first)
                    || Character.isWhitespace(last) || Character.isSpaceChar(last))
                throw new IllegalArgumentException("padded return reference");
        }
    }
    record Line(int totalUnits,int paidCents,int refundedUnits,int refundedCents,String pending) {}
    record Attempt(int units,int cents,String status) {}
    static String url;
    static volatile Process activeChild;
    static Connection connect() throws SQLException { return DriverManager.getConnection(url,"sa",""); }
    static void equal(Object got,Object expected) {
        if(!java.util.Objects.equals(got,expected)) throw new AssertionError("expected "+expected+", got "+got);
    }
    static void update(Connection c,String sql,Object... values) throws SQLException {
        try(var q=c.prepareStatement(sql)) {
            for(int i=0;i<values.length;i++) q.setObject(i+1,values[i]);
            equal(q.executeUpdate(),1);
        }
    }
    static Line line(Connection c,String key,boolean lock) throws SQLException {
        return line(c,key,lock,null);
    }
    static Line line(Connection c,String key,boolean lock,String payment) throws SQLException {
        try(var q=c.prepareStatement("SELECT total_units,paid_cents,refunded_units,refunded_cents,pending_id,payment_id FROM order_line WHERE id=?"+(lock?" FOR UPDATE":""))) {
            q.setString(1,key);
            try(var r=q.executeQuery()) {
                if(!r.next()) throw new IllegalArgumentException("unknown line");
                if(payment!=null && !payment.equals(r.getString(6)))
                    throw new IllegalArgumentException("line belongs to different payment");
                return new Line(r.getInt(1),r.getInt(2),r.getInt(3),r.getInt(4),r.getString(5));
            }
        }
    }
    static Attempt attempt(Connection c,String key,String id) throws SQLException {
        try(var q=c.prepareStatement("SELECT units,cents,status,is_batch FROM refund_attempt WHERE line_id=? AND id=?")) {
            q.setString(1,key);
            q.setString(2,id);
            try(var r=q.executeQuery()) {
                if(!r.next()) return null;
                if(r.getBoolean(4)) throw new IllegalStateException("use batch operation");
                return new Attempt(r.getInt(1),r.getInt(2),r.getString(3));
            }
        }
    }
    @FunctionalInterface
    interface Work<T> { T run() throws SQLException; }

    static <T> T inTransaction(Connection c,Work<T> work) throws SQLException {
        if(!c.getAutoCommit()) throw new IllegalStateException("requires an auto-commit connection");
        c.setAutoCommit(false);
        T value;
        try {
            value=work.run();
            c.commit();
        } catch(SQLException | RuntimeException | Error failure) {
            try {
                c.rollback();
            } catch(SQLException | RuntimeException | Error rollbackFailure) {
                // Switching modes could commit unresolved writes. Discard this connection.
                failure.addSuppressed(rollbackFailure);
                throw failure;
            }
            try { c.setAutoCommit(true); }
            catch(SQLException | RuntimeException | Error resetFailure) { failure.addSuppressed(resetFailure); }
            throw failure;
        }
        c.setAutoCommit(true);
        return value;
    }

    record Budget(String paymentId, long limit) {}

    // Lock all affected lines first. Never take another line lock after the payment lock.
    static Budget lockPayment(Connection c, String key) throws SQLException {
        if (c.getTransactionIsolation() != Connection.TRANSACTION_READ_COMMITTED)
            throw new IllegalStateException("payment budget requires READ_COMMITTED");
        try (var q = c.prepareStatement("""
                SELECT id, paid_cents - prior_refunded_cents FROM payment_budget
                WHERE id=(SELECT payment_id FROM order_line WHERE id=?) FOR UPDATE
                """)) {
            q.setString(1, key);
            try (var rows = q.executeQuery()) {
                if (!rows.next()) throw new IllegalStateException("missing payment");
                return new Budget(rows.getString(1), rows.getLong(2));
            }
        }
    }

    static void checkBudget(Connection c, String key, int cents) throws SQLException {
        checkBudget(c, lockPayment(c, key), cents);
    }

    static void checkBudget(Connection c, Budget budget, long cents) throws SQLException {
        // A separate statement after the lock wait sees the winning transaction's commit.
        // Include settled history even though pending_id has already been cleared.
        try (var q = c.prepareStatement("""
                SELECT COALESCE(SUM(a.cents), 0) FROM refund_attempt a
                JOIN order_line l ON l.id=a.line_id
                WHERE l.payment_id=? AND a.status IN ('PENDING','SUCCESS')
                """)) {
            q.setString(1, budget.paymentId());
            try (var rows = q.executeQuery()) {
                rows.next();
                if (cents > budget.limit() - rows.getLong(1))
                    throw new IllegalStateException("insufficient payment budget");
            }
        }
    }

    // Called only for a new request, while holding the order_line write lock.
    static int reserveCents(Connection c, String key, Line line, int units) throws SQLException {
        int cents = refundCents(line, units);
        try (var q = c.prepareStatement("""
                SELECT 1 FROM refund_attempt
                WHERE line_id=? AND status IN ('PENDING','AWAITING_RETURN')
                FETCH FIRST ROW ONLY
                """)) {
            q.setString(1, key);
            try (var rows = q.executeQuery()) {
                if (rows.next()) throw new IllegalStateException("reconcile missing pending pointer");
            }
        }
        return cents;
    }

    static int refundCents(Line line, int units) {
        if(line.pending!=null) throw new IllegalStateException("another refund is unresolved");
        if(units<1 || units>line.totalUnits-line.refundedUnits) throw new IllegalArgumentException("invalid units");
        // A previous accounting discrepancy must not change the next cash or return route.
        long expected = (long) line.paidCents * line.refundedUnits / line.totalUnits;
        if (line.refundedCents != expected)
            throw new IllegalStateException("reconcile cumulative refund");
        int cumulative=(int)((long)line.paidCents*(line.refundedUnits+units)/line.totalUnits);
        return cumulative-line.refundedCents;
    }

    static Attempt reserve(Connection c,String key,String id,int units,Runnable beforeCommit,Runnable begin) throws SQLException {
        return inTransaction(c,()->{
            begin.run();
            if(key==null || key.isBlank()) throw new IllegalArgumentException("missing line ID");
            if(id==null || id.isBlank()) throw new IllegalArgumentException("missing request ID");
            var line=line(c,key,true);
            var old=attempt(c,key,id);
            Attempt receipt=old;
            if(old!=null) {
                if(old.units!=units) throw new IllegalArgumentException("same request ID, different units");
                if(old.cents==0 && !old.status.equals("AWAITING_RETURN") &&
                   !old.status.equals("RETURNED_NO_CASH") && !old.status.equals("RETURN_REJECTED"))
                    throw new IllegalStateException("reconcile legacy zero amount");
            } else {
                int cents=reserveCents(c,key,line,units);
                if (cents > 0) checkBudget(c, key, cents);
                String state=cents==0 ? "AWAITING_RETURN" : "PENDING";
                update(c,"INSERT INTO refund_attempt(line_id,id,units,cents,status) VALUES(?,?,?,?,?)",
                    key,id,units,cents,state);
                update(c,"UPDATE order_line SET pending_id=? WHERE id=?",id,key);
                receipt=new Attempt(units,cents,state);
                beforeCommit.run();
            }
            return receipt;
        });
    }
    static Attempt reserve(Connection c,String key,String id,int units) throws SQLException {
        return reserve(c,key,id,units,()->{},()->{});
    }
    static boolean settle(Connection c,String key,String id,Result outcome) throws SQLException {
        return settle(c,key,id,outcome,()->{});
    }
    static boolean settle(Connection c,String key,String id,Result outcome,Runnable afterStatusWrite) throws SQLException {
        return inTransaction(c,()->{
            var line=line(c,key,true);
            var req=attempt(c,key,id);
            if(req==null) throw new IllegalArgumentException("unknown reservation");
            if(req.cents<=0) throw new IllegalStateException("not a cash refund");
            if(outcome==Result.UNKNOWN) return false;
            if(!req.status.equals("PENDING")) {
                if(!req.status.equals(outcome.name())) throw new IllegalStateException("conflicting terminal outcome");
                return false;
            }
            equal(line.pending,id);
            lockPayment(c, key);
            update(c,"UPDATE refund_attempt SET status=? WHERE line_id=? AND id=?",outcome.name(),key,id);
            afterStatusWrite.run();
            int units=outcome==Result.SUCCESS?req.units:0;
            int cents=outcome==Result.SUCCESS?req.cents:0;
            update(c,"UPDATE order_line SET refunded_units=refunded_units+?,refunded_cents=refunded_cents+?,pending_id=NULL WHERE id=?",
                units,cents,key);
            return true;
        });
    }
    static String reference(Connection c,String key,String id) throws SQLException {
        try(var q=c.prepareStatement("SELECT return_ref FROM refund_attempt WHERE line_id=? AND id=?")) {
            q.setString(1,key);
            q.setString(2,id);
            try(var r=q.executeQuery()) {
                if(!r.next()) throw new IllegalArgumentException("unknown reservation");
                return r.getString(1);
            }
        }
    }

    static boolean decideReturn(Connection c,String key,String id,ReturnEvidence evidence) throws SQLException {
        if(evidence==null || !evidence.lineId.equals(key) || !evidence.requestId.equals(id))
            throw new IllegalArgumentException("return identity mismatch");
        return inTransaction(c,()->{
            var line=line(c,key,true);
            var req=attempt(c,key,id);
            if(req==null || req.units!=evidence.units || req.cents!=0)
                throw new IllegalArgumentException("return quantity or amount mismatch");
            boolean accepted=evidence.decision==Decision.ACCEPTED;
            String status=accepted ? "RETURNED_NO_CASH" : "RETURN_REJECTED";
            // Replay before inspecting the slot: it may already belong to the next refund.
            if(!req.status.equals("AWAITING_RETURN")) {
                if(!req.status.equals(status) || !evidence.reference.equals(reference(c,key,id)))
                    throw new IllegalStateException("conflicting return evidence");
                return false;
            }
            if(!id.equals(line.pending)) throw new IllegalStateException("inconsistent pending slot");
            update(c,"UPDATE refund_attempt SET status=?,return_ref=? WHERE line_id=? AND id=?",
                status,evidence.reference,key,id);
            update(c,"UPDATE order_line SET refunded_units=refunded_units+?,pending_id=NULL WHERE id=? AND pending_id=?",
                accepted?req.units:0,key,id);
            return true;
        });
    }

    static void waitFor(CountDownLatch latch) {
        try { equal(latch.await(8,TimeUnit.SECONDS),true); }
        catch(InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException(e); }
    }

    // Single-line fixtures also use a real, separate payment row.
    static void singleLine(Connection c, String id, int units, int cents) throws SQLException {
        update(c, "INSERT INTO payment_budget(id,paid_cents) VALUES(?,?)", id, cents);
        update(c, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES(?,?,?,?)",
                id, id, units, cents);
    }

    static void verifyCumulativeBasis(Connection writer, Connection reader) throws SQLException {
        String key = "basis";
        singleLine(writer, key, 3, 1000);
        equal(reserve(writer, key, "A", 1), new Attempt(1, 333, "PENDING"));
        equal(settle(writer, key, "A", Result.SUCCESS), true);
        String inject = "UPDATE order_line SET refunded_cents=? WHERE id='basis'";
        for (int wrong : new int[]{332, 334, 666}) {
            update(writer, inject, wrong);
            try {
                var bad = reserve(writer, key, "B", 1);
                throw new AssertionError("accepted inconsistent basis " + wrong + ": " + bad);
            } catch (IllegalStateException expected) {
                equal(expected.getMessage(), "reconcile cumulative refund");
            }
            equal(line(reader, key, false), new Line(3, 1000, 1, wrong, null));
            equal(attempt(reader, key, "B"), null);
            equal(attempt(reader, key, "A"), new Attempt(1, 333, "SUCCESS"));
        }
        // Restore the fixture from A's known successful receipt, never auto-correct in reserve.
        update(writer, inject, 333);
        var next = new Attempt(1, 333, "PENDING");
        equal(reserve(writer, key, "B", 1), next);
        equal(reserve(writer, key, "B", 1), next);
        equal(settle(writer, key, "B", Result.SUCCESS), true);
        equal(reserve(writer, key, "C", 1), new Attempt(1, 334, "PENDING"));
        equal(settle(writer, key, "C", Result.SUCCESS), true);
        equal(line(reader, key, false), new Line(3, 1000, 3, 1000, null));
        System.out.println("PASS basis: 332/334/666 blocked, no B; restored 333, B=333 C=334 total=1000");
    }

    static void baseline(Path schema) throws Exception {
        url="jdbc:h2:mem:refund_lab;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=8000";
        try(var init=connect();var stmt=init.createStatement()) {
            for(String sql:Files.readString(schema).split(";"))
                if(!sql.isBlank()) stmt.execute(sql);
        }
        try(var a=connect();var b=connect();var observer=connect();var pool=Executors.newFixedThreadPool(2)) {
            verifyCumulativeBasis(a, observer);
            var started=new CountDownLatch(1);
            var tryingB=new CountDownLatch(1);
            var release=new CountDownLatch(1);
            var fa=pool.submit(()->{
                reserve(a,"failure","A",1,()->{started.countDown();waitFor(release);},()->{});
                return null;
            });
            try {
                waitFor(started);
                var fb=pool.submit(()->{
                    try {
                        reserve(b,"failure","B",2,()->{},tryingB::countDown);
                        throw new AssertionError("B reserved while A was pending");
                    } catch(IllegalStateException e) {equal(e.getMessage(),"another refund is unresolved");}
                    return null;
                });
                waitFor(tryingB);
                equal(line(observer,"failure",false).pending,null);
                release.countDown();
                fa.get(10,TimeUnit.SECONDS);
                fb.get(10,TimeUnit.SECONDS);
            } finally { release.countDown(); }
            equal(attempt(observer,"failure","A"),new Attempt(1,333,"PENDING"));
            equal(attempt(observer,"failure","B"),null);
            equal(settle(a,"failure","A",Result.UNKNOWN),false);
            equal(line(observer,"failure",false).pending,"A");
            equal(reserve(a,"failure","A",1),new Attempt(1,333,"PENDING"));
            try { reserve(a,"failure","A",2); throw new AssertionError("payload reuse accepted");}
            catch(IllegalArgumentException expected) {}
            equal(settle(a,"failure","A",Result.FAILED),true);
            reserve(b,"failure","B",2);
            equal(attempt(observer,"failure","B"),new Attempt(2,666,"PENDING"));
            equal(settle(b,"failure","B",Result.SUCCESS),true);
            equal(settle(b,"failure","B",Result.SUCCESS),false);
            equal(line(observer,"failure",false),new Line(3,1000,2,666,null));
            reserve(a,"failure","C",1);
            equal(attempt(observer,"failure","C"),new Attempt(1,334,"PENDING"));
            equal(settle(a,"failure","C",Result.SUCCESS),true);
            equal(line(observer,"failure",false),new Line(3,1000,3,1000,null));

            reserve(a,"late","A",1);
            equal(settle(b,"late","A",Result.UNKNOWN),false);
            equal(settle(b,"late","A",Result.SUCCESS),true);
            reserve(b,"late","B",2);
            equal(attempt(observer,"late","B"),new Attempt(2,667,"PENDING"));
            equal(settle(b,"late","B",Result.SUCCESS),true);
            equal(line(observer,"late",false),new Line(3,1000,3,1000,null));
            System.out.println("pending A=333 blocked B; A failed -> B=666 and C=334; duplicate success unchanged");
            System.out.println("late A success -> B=667; both paths finish at 1000 cents");
        }
        verifyRollback();
    }

    static void verifyRollback() throws SQLException {
        try(var c=connect();var observer=connect()) {
            String key="rollback";
            singleLine(c, key, 3, 1000);
            var injected=new AssertionError("write interrupted");
            Runnable abort=()->{throw injected;};
            try {
                reserve(c,key,"A",1,abort,()->{});
                throw new AssertionError("reservation unexpectedly returned");
            } catch(AssertionError e) { if(e!=injected) throw e; }
            equal(c.getAutoCommit(),true);
            equal(line(observer,key,false),new Line(3,1000,0,0,null));
            equal(attempt(observer,key,"A"),null);
            System.out.println("PASS reserve rollback: no A, no pending, confirmed=0/0");

            var pending=new Attempt(1,333,"PENDING");
            equal(reserve(c,key,"A",1),pending);
            try {
                settle(c,key,"A",Result.SUCCESS,abort);
                throw new AssertionError("settlement unexpectedly returned");
            } catch(AssertionError e) { if(e!=injected) throw e; }
            equal(c.getAutoCommit(),true);
            equal(attempt(observer,key,"A"),pending);
            equal(line(observer,key,false),new Line(3,1000,0,0,"A"));
            try { reserve(c,key,"B",2); throw new AssertionError("B bypassed A"); }
            catch(IllegalStateException e) { equal(e.getMessage(),"another refund is unresolved"); }
            equal(attempt(observer,key,"B"),null);

            // Only the fixture connection changes the schema, outside the settlement transaction.
            try(var ddl=observer.createStatement()) {
                ddl.execute("ALTER TABLE order_line ADD CONSTRAINT stop_credit CHECK (id <> 'rollback' OR refunded_units = 0)");
                try {
                    settle(c,key,"A",Result.SUCCESS);
                    throw new AssertionError("line update passed the test constraint");
                } catch(SQLException e) { equal(e.getSQLState(),"23513"); }
                equal(c.getAutoCommit(),true);
                equal(attempt(observer,key,"A"),pending);
                equal(line(observer,key,false),new Line(3,1000,0,0,"A"));
                ddl.execute("ALTER TABLE order_line DROP CONSTRAINT stop_credit");
            }
            System.out.println("PASS SQLSTATE 23513: line rejected, A still PENDING, confirmed=0/0");
            equal(settle(c,key,"A",Result.SUCCESS),true);
            equal(settle(c,key,"A",Result.SUCCESS),false);
            equal(attempt(observer,key,"A"),new Attempt(1,333,"SUCCESS"));
            equal(line(observer,key,false),new Line(3,1000,1,333,null));
            equal(reserve(c,key,"B",2),new Attempt(2,667,"PENDING"));
            equal(settle(c,key,"B",Result.SUCCESS),true);
            equal(attempt(observer,key,"B"),new Attempt(2,667,"SUCCESS"));
            equal(line(observer,key,false),new Line(3,1000,3,1000,null));
            System.out.println("PASS settle rollback: A=333 PENDING blocked B, replay once, B=667, confirmed=3/1000");

            c.setAutoCommit(false);
            singleLine(c, "caller", 1, 200);
            try { reserve(c,"caller","X",1); throw new AssertionError("reserve took over caller transaction"); }
            catch(IllegalStateException e) { equal(e.getMessage(),"requires an auto-commit connection"); }
            try { settle(c,key,"A",Result.SUCCESS); throw new AssertionError("settle took over caller transaction"); }
            catch(IllegalStateException e) { equal(e.getMessage(),"requires an auto-commit connection"); }
            equal(c.getAutoCommit(),false);
            equal(line(c,"caller",false),new Line(1,200,0,0,null));
            equal(callerRows(observer),0);
            c.rollback();
            equal(callerRows(c),0);
            System.out.println("PASS caller transaction: both refused, private write preserved until caller rollback");
        }
    }

    static int callerRows(Connection c) throws SQLException {
        try(var s=c.createStatement();var rows=s.executeQuery("SELECT COUNT(*) FROM order_line WHERE id='caller'")) {
            rows.next();
            return rows.getInt(1);
        }
    }

    static void assertFinal(Connection c) throws SQLException {
        equal(line(c,"failure",false),new Line(3,1000,3,1000,null));
        equal(attempt(c,"failure","A"),new Attempt(1,333,"FAILED"));
        equal(attempt(c,"failure","B"),new Attempt(2,666,"SUCCESS"));
        equal(attempt(c,"failure","C"),new Attempt(1,334,"SUCCESS"));
        try(var q=c.prepareStatement("SELECT COUNT(*), SUM(CASE WHEN status='PENDING' THEN cents ELSE 0 END), SUM(CASE WHEN status='SUCCESS' THEN units ELSE 0 END), SUM(CASE WHEN status='SUCCESS' THEN cents ELSE 0 END) FROM refund_attempt WHERE line_id='failure'");var r=q.executeQuery()) {
            equal(r.next(),true);
            equal(r.getInt(1),3);
            equal(r.getInt(2),0);
            equal(r.getInt(3),3);
            equal(r.getInt(4),1000);
        }
    }

    static void stage(String phase,Path schema,Path file) throws Exception {
        url="jdbc:h2:file:"+file.toAbsolutePath()+";DB_CLOSE_ON_EXIT=FALSE;LOCK_TIMEOUT=8000";
        if(!phase.equals("reserve")) url+=";IFEXISTS=TRUE";
        // Only the first child initializes schema. Recovery children only reopen existing tables.
        if(phase.equals("reserve")) {
            try(var c=connect();var statement=c.createStatement()) {
                for(String sql:Files.readString(schema).split(";"))
                    if(!sql.isBlank()) statement.execute(sql);
            }
        }
        try(var c=connect()) {
            System.out.println("child PID="+ProcessHandle.current().pid()+" phase="+phase+
                " H2="+c.getMetaData().getDatabaseProductVersion());
            switch(phase) {
                case "reserve" -> {
                    equal(reserve(c,"failure","A",1),new Attempt(1,333,"PENDING"));
                    equal(line(c,"failure",false),new Line(3,1000,0,0,"A"));
                    System.out.println("committed A: units=1 cents=333 PENDING; line pending=A confirmed=0/0");
                }
                case "pending" -> {
                    equal(line(c,"failure",false),new Line(3,1000,0,0,"A"));
                    equal(attempt(c,"failure","A"),new Attempt(1,333,"PENDING"));
                    equal(reserve(c,"failure","A",1),new Attempt(1,333,"PENDING"));
                    try { reserve(c,"failure","A",2); throw new AssertionError("changed units accepted"); }
                    catch(IllegalArgumentException expected) { equal(expected.getMessage(),"same request ID, different units"); }
                    try { reserve(c,"failure","B",2); throw new AssertionError("pending slot was lost"); }
                    catch(IllegalStateException expected) { equal(expected.getMessage(),"another refund is unresolved"); }
                    equal(attempt(c,"failure","B"),null);
                    equal(settle(c,"failure","A",Result.UNKNOWN),false);
                    equal(line(c,"failure",false),new Line(3,1000,0,0,"A"));
                    System.out.println("reopened pending=A/333; same ID replay=333; changed units rejected; B absent; UNKNOWN retains slot");
                }
                case "settle" -> {
                    equal(line(c,"failure",false),new Line(3,1000,0,0,"A"));
                    equal(attempt(c,"failure","A"),new Attempt(1,333,"PENDING"));
                    equal(settle(c,"failure","A",Result.FAILED),true);
                    equal(reserve(c,"failure","B",2),new Attempt(2,666,"PENDING"));
                    equal(settle(c,"failure","B",Result.SUCCESS),true);
                    equal(settle(c,"failure","B",Result.SUCCESS),false);
                    equal(reserve(c,"failure","C",1),new Attempt(1,334,"PENDING"));
                    equal(settle(c,"failure","C",Result.SUCCESS),true);
                    equal(settle(c,"failure","C",Result.SUCCESS),false);
                    assertFinal(c);
                    System.out.println("synthetic A FAILED releases slot; B SUCCESS=666; C SUCCESS=334; repeated success unchanged");
                }
                case "audit" -> {
                    assertFinal(c);
                    System.out.println("independent reopened audit: A FAILED/333, B SUCCESS/666, C SUCCESS/334; pending=0 cents; confirmed=3 units/1000 cents");
                }
                default -> throw new IllegalArgumentException("unknown child phase");
            }
        }
        System.out.println("phase="+phase+" JDBC connections closed normally");
    }

    static void stopChild(Process child) {
        if(child==null || !child.isAlive()) return;
        boolean interrupted=false;
        child.destroy();
        for(int pass=0;pass<2 && child.isAlive();pass++) {
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
            while(child.isAlive() && System.nanoTime()<deadline) {
                try { child.waitFor(100,TimeUnit.MILLISECONDS); }
                catch(InterruptedException ignored) { interrupted=true; }
            }
            if(child.isAlive()) child.destroyForcibly();
        }
        if(interrupted) Thread.currentThread().interrupt();
        equal(child.isAlive(),false);
    }

    static void restart(Path schema,Path file) throws Exception {
        var pids=new java.util.HashSet<Long>();
        Runtime.getRuntime().addShutdownHook(new Thread(()->stopChild(activeChild),"refund-child-cleanup"));
        System.out.println("parent PID="+ProcessHandle.current().pid()+" Java="+System.getProperty("java.version")+
            "; sequential child JVMs share one isolated H2 file");
        for(String phase:new String[]{"reserve","pending","settle","audit"}) {
            var java=Path.of(System.getProperty("java.home"),"bin","java").toString();
            var child=new ProcessBuilder(java,"--class-path",System.getProperty("java.class.path"),"Verify",
                "--stage",phase,schema.toString(),file.toString()).inheritIO().start();
            activeChild=child;
            try {
                equal(pids.add(child.pid()),true);
                equal(child.pid()==ProcessHandle.current().pid(),false);
                if(!child.waitFor(30,TimeUnit.SECONDS)) throw new IllegalStateException("child stage timed out: "+phase);
                equal(child.exitValue(),0);
                System.out.println("child phase="+phase+" PID="+child.pid()+" exited=0; no child retained");
            } finally {
                stopChild(child);
                activeChild=null;
            }
        }
        equal(pids.size(),4);
        System.out.println("restart PASS: four distinct child JVMs exited normally; final ledger=3 units/1000 cents");
    }

    public static void main(String[] args) throws Exception {
        if(args.length==4 && args[0].equals("--stage")) {
            stage(args[1],Path.of(args[2]),Path.of(args[3]));
            return;
        }
        if(args.length==3 && args[0].equals("--restart")) {
            baseline(Path.of(args[1]));
            restart(Path.of(args[1]),Path.of(args[2]));
            return;
        }
        if(args.length!=1) throw new IllegalArgumentException("expected schema path or --restart schema file");
        baseline(Path.of(args[0]));
    }
}
