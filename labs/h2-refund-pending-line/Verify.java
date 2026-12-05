import java.sql.*;
import java.nio.file.*;
import java.util.concurrent.*;

class Verify {
    enum Result { UNKNOWN, FAILED, SUCCESS }
    record Line(int totalUnits,int paidCents,int refundedUnits,int refundedCents,String pending) {}
    record Attempt(int units,int cents,String status) {}
    static String url;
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
        try(var q=c.prepareStatement("SELECT total_units,paid_cents,refunded_units,refunded_cents,pending_id FROM order_line WHERE id=?"+(lock?" FOR UPDATE":""))) {
            q.setString(1,key);
            try(var r=q.executeQuery()) {
                if(!r.next()) throw new IllegalArgumentException("unknown line");
                return new Line(r.getInt(1),r.getInt(2),r.getInt(3),r.getInt(4),r.getString(5));
            }
        }
    }
    static Attempt attempt(Connection c,String key,String id) throws SQLException {
        try(var q=c.prepareStatement("SELECT units,cents,status FROM refund_attempt WHERE line_id=? AND id=?")) {
            q.setString(1,key);
            q.setString(2,id);
            try(var r=q.executeQuery()) {
                return r.next() ? new Attempt(r.getInt(1),r.getInt(2),r.getString(3)) : null;
            }
        }
    }
    static Attempt reserve(Connection c,String key,String id,int units,Runnable beforeCommit,Runnable begin) throws Exception {
        c.setAutoCommit(false);
        try {
            begin.run();
            var line=line(c,key,true);
            var old=attempt(c,key,id);
            Attempt receipt=old;
            if(old!=null) {
                if(old.units!=units) throw new IllegalArgumentException("same request ID, different units");
            } else {
                if(line.pending!=null) throw new IllegalStateException("another refund is unresolved");
                if(units<1 || units>line.totalUnits-line.refundedUnits) throw new IllegalArgumentException("invalid units");
                int cumulative=(int)((long)line.paidCents*(line.refundedUnits+units)/line.totalUnits);
                int cents=cumulative-line.refundedCents;
                update(c,"INSERT INTO refund_attempt VALUES(?,?,?,?, 'PENDING')",key,id,units,cents);
                update(c,"UPDATE order_line SET pending_id=? WHERE id=?",id,key);
                receipt=new Attempt(units,cents,"PENDING");
                beforeCommit.run();
            }
            c.commit();
            return receipt;
        } catch(Exception e) { c.rollback(); throw e; }
        finally { c.setAutoCommit(true); }
    }
    static Attempt reserve(Connection c,String key,String id,int units) throws Exception {
        return reserve(c,key,id,units,()->{},()->{});
    }
    static boolean settle(Connection c,String key,String id,Result outcome) throws SQLException {
        c.setAutoCommit(false);
        try {
            var line=line(c,key,true);
            var req=attempt(c,key,id);
            if(req==null) throw new IllegalArgumentException("unknown reservation");
            if(outcome==Result.UNKNOWN) { c.commit(); return false; }
            if(!req.status.equals("PENDING")) {
                if(!req.status.equals(outcome.name())) throw new IllegalStateException("conflicting terminal outcome");
                c.commit();
                return false;
            }
            equal(line.pending,id);
            update(c,"UPDATE refund_attempt SET status=? WHERE line_id=? AND id=?",outcome.name(),key,id);
            int units=outcome==Result.SUCCESS?req.units:0;
            int cents=outcome==Result.SUCCESS?req.cents:0;
            update(c,"UPDATE order_line SET refunded_units=refunded_units+?,refunded_cents=refunded_cents+?,pending_id=NULL WHERE id=?",
                units,cents,key);
            c.commit();
            return true;
        } catch(Exception e) { c.rollback(); throw e; }
        finally { c.setAutoCommit(true); }
    }
    static void waitFor(CountDownLatch latch) {
        try { equal(latch.await(8,TimeUnit.SECONDS),true); }
        catch(InterruptedException e) { Thread.currentThread().interrupt(); throw new IllegalStateException(e); }
    }
    public static void main(String[] args) throws Exception {
        url="jdbc:h2:mem:refund_lab;DB_CLOSE_DELAY=-1;LOCK_TIMEOUT=8000";
        try(var init=connect();var stmt=init.createStatement()) {
            for(String sql:Files.readString(Path.of(args[0])).split(";"))
                if(!sql.isBlank()) stmt.execute(sql);
        }
        try(var a=connect();var b=connect();var observer=connect();var pool=Executors.newFixedThreadPool(2)) {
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
    }
}
