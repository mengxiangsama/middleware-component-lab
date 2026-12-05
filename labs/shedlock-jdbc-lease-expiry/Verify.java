import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import net.javacrumbs.shedlock.core.*;
import net.javacrumbs.shedlock.provider.jdbctemplate.JdbcTemplateLockProvider;
import org.h2.jdbcx.JdbcDataSource;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;

class Verify {
    static final String REPORT="warehouse-report";
    static final String BUSINESS_DAY="2026-12-05";
    static int waitSeconds=8;
    static void equal(Object got,Object expected) {
        if(!Objects.equals(got,expected)) throw new AssertionError("expected "+expected+", got "+got);
    }
    static JdbcTemplate connection() {
        var ds=new JdbcDataSource();
        ds.setURL("jdbc:h2:mem:report;DB_CLOSE_DELAY=-1");
        return new JdbcTemplate(ds);
    }
    static LockProvider provider(JdbcTemplate jdbc,String who) {
        return new JdbcTemplateLockProvider(JdbcTemplateLockProvider.Configuration.builder()
            .withJdbcTemplate(jdbc).withLockedByValue(who).usingDbTime().build());
    }
    static Optional<SimpleLock> acquire(LockProvider p,Duration ttl) {
        return p.lock(new LockConfiguration(Instant.now(),REPORT,ttl,Duration.ZERO));
    }
    static void await(CountDownLatch latch) {
        try { equal(latch.await(waitSeconds,TimeUnit.SECONDS),true); }
        catch(InterruptedException e){Thread.currentThread().interrupt();throw new IllegalStateException(e);}
    }
    static boolean publish(JdbcTemplate jdbc,String worker) {
        try {
            return jdbc.update("INSERT INTO report_results VALUES (?,?)",BUSINESS_DAY,worker)==1;
        } catch(DuplicateKeyException expected) {
            return false;
        }
    }
    public static void main(String[] args) throws Exception {
        var observer=connection();
        observer.execute("CREATE TABLE shedlock(name VARCHAR(64) PRIMARY KEY, lock_until TIMESTAMP(3) NOT NULL, locked_at TIMESTAMP(3) NOT NULL, locked_by VARCHAR(255) NOT NULL)");
        observer.execute("CREATE TABLE report_results(business_day VARCHAR PRIMARY KEY, worker VARCHAR NOT NULL)");
        var jdbcA=connection();
        var jdbcB=connection();
        var a=provider(jdbcA,"worker-a");
        var b=provider(jdbcB,"worker-b");
        var entered=new CountDownLatch(1);
        var finishA=new CountDownLatch(1);
        try(var pool=Executors.newSingleThreadExecutor()) {
            var old=pool.submit(()->{
                var lock=acquire(a,Duration.ofSeconds(3)).orElseThrow();
                try {
                    entered.countDown();
                    await(finishA);
                    return publish(jdbcA,"worker-a");
                } finally { lock.unlock(); }
            });
            try {
                await(entered);
                equal(acquire(b,Duration.ofSeconds(6)).isEmpty(),true);
                equal(observer.queryForObject("SELECT locked_by FROM shedlock WHERE name=?",String.class,REPORT),"worker-a");
                var deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(6);
                Optional<SimpleLock> second;
                do {
                    second=acquire(b,Duration.ofSeconds(6));
                    if(second.isEmpty()) Thread.sleep(30);
                } while(second.isEmpty() && System.nanoTime()<deadline);
                var newLease=second.orElseThrow();
                try {
                    equal(old.isDone(),false);
                    equal(observer.queryForObject("SELECT locked_by FROM shedlock WHERE name=?",String.class,REPORT),"worker-b");
                    equal(publish(jdbcB,"worker-b"),true);
                } finally { newLease.unlock(); }
                finishA.countDown();
                equal(old.get(6,TimeUnit.SECONDS),false);
                equal(observer.queryForList("SELECT worker FROM report_results",String.class),List.of("worker-b"));
            } finally { finishA.countDown(); }
        }
        System.out.println("A held lease, B initially skipped; B acquired after timeout while A still waited");
        System.out.println("same business day only one result row; B published, late A hit unique key");
    }
}
