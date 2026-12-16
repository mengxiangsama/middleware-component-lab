import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;

/** Run only in the lab's child JVMs. Each phase uses the same disposable MySQL instance. */
public class AuditRecovery {
    record Version(int box, int revision, String gift) {}
    record StopBeforeAudit(Version version) {}
    record Outcome(Version version, String state) {}
    static final Version V2 = new Version(1, 2, "jade");
    static final Version V3 = new Version(1, 3, "amber");

    public static class CrashProbe {
        @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
        public void afterCommit(StopBeforeAudit event) {
            // Exit before the first audit write. The launcher also checks the committed rows.
            Runtime.getRuntime().halt(event.version().equals(V2) ? 41 : 49);
        }
    }

    final AnnotationConfigApplicationContext app;
    final JdbcTemplate sql;
    final TransactionTemplate tx;

    AuditRecovery(AnnotationConfigApplicationContext app) {
        this.app = app;
        sql = app.getBean(JdbcTemplate.class);
        tx = new TransactionTemplate(app.getBean(PlatformTransactionManager.class));
        tx.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
        require(!sql.queryForObject("SHOW SESSION STATUS LIKE 'Ssl_cipher'", (r, n) -> r.getString(2)).isEmpty());
    }

    static void require(boolean condition) {
        if (!condition) throw new AssertionError("unexpected publication or audit state");
    }

    // The caller owns the transaction. The lab has one active gift per box.
    boolean publish(Version v) {
        require(TransactionSynchronizationManager.isActualTransactionActive()
                && TransactionSynchronizationManager.hasResource(sql.getDataSource()));
        int current = sql.queryForObject("SELECT revision FROM box_config WHERE id=? FOR UPDATE",
                Integer.class, v.box());
        if (current >= v.revision()) {
            var saved = sql.queryForList("SELECT gift FROM audit_work WHERE box_id=? AND revision=?",
                    String.class, v.box(), v.revision());
            if (!saved.equals(List.of(v.gift()))) throw new IllegalArgumentException("revision mismatch");
            return false;
        }
        require(current + 1 == v.revision());
        require(sql.update("UPDATE box_config SET revision=? WHERE id=?", v.revision(), v.box()) == 1);
        require(sql.update("DELETE FROM gift_link WHERE box_id=?", v.box()) == 1);
        sql.update("INSERT INTO gift_link(gift,box_id) VALUES (?,?)", v.gift(), v.box());
        sql.update("INSERT INTO audit_work(box_id,revision,gift) VALUES (?,?,?)",
                v.box(), v.revision(), v.gift());
        return true;
    }

    // One independent transaction per attempt. A skipped row must be revisited on a later pass.
    Outcome processOne(Runnable afterInsert) {
        if (TransactionSynchronizationManager.isActualTransactionActive()
                || TransactionSynchronizationManager.hasResource(sql.getDataSource())) {
            throw new IllegalStateException("sweep needs a clean worker thread");
        }
        return tx.execute(status -> {
            var rows = sql.query("""
                    SELECT box_id,revision,gift FROM audit_work
                    WHERE state='PENDING' ORDER BY box_id,revision
                    LIMIT 1 FOR UPDATE SKIP LOCKED
                    """, (r, n) -> new Version(r.getInt(1), r.getInt(2), r.getString(3)));
            if (rows.isEmpty()) return null;
            Version v = rows.get(0);
            var previous = sql.queryForList("""
                    SELECT gift FROM publication_audit WHERE box_id=? AND revision=? FOR UPDATE
                    """, String.class, v.box(), v.revision());
            String state = "DONE";
            if (previous.isEmpty()) {
                sql.update("INSERT INTO publication_audit(box_id,revision,gift) VALUES (?,?,?)",
                        v.box(), v.revision(), v.gift());
                afterInsert.run();  // test barrier, before marking done
            } else if (!previous.equals(List.of(v.gift()))) {
                state = "REVIEW";   // keep both values for inspection
            }
            require(sql.update("""
                    UPDATE audit_work SET state=?
                    WHERE box_id=? AND revision=? AND state='PENDING'
                    """, state, v.box(), v.revision()) == 1);
            return new Outcome(v, state);
        });
    }

    Outcome processOne() { return processOne(() -> {}); }

    void crash() {
        tx.executeWithoutResult(status -> {
            var cancelled = new Version(2, 2, "cancelled");
            require(publish(cancelled));
            app.publishEvent(new StopBeforeAudit(cancelled));
            status.setRollbackOnly();
        });
        tx.executeWithoutResult(status -> {
            require(publish(V2));
            app.publishEvent(new StopBeforeAudit(V2));
        });
        throw new AssertionError("expected AFTER_COMMIT to halt this JVM");
    }

    static class InjectedFailure extends RuntimeException {}

    void parallel() {
        tx.executeWithoutResult(status -> require(publish(V3)));
        tx.executeWithoutResult(status -> require(!publish(V2)));
        try {
            tx.executeWithoutResult(status -> publish(new Version(1, 2, "changed")));
            throw new AssertionError("revision reuse silently changed the audit payload");
        } catch (IllegalArgumentException expected) {
            require("revision mismatch".equals(expected.getMessage()));
        }

        try {
            tx.executeWithoutResult(status -> processOne());
            throw new AssertionError("sweep unexpectedly joined the calling transaction");
        } catch (IllegalStateException expected) {
            require("sweep needs a clean worker thread".equals(expected.getMessage()));
        }
        System.out.println("PASS replay v2 unchanged, altered v2 rejected, nested sweep refused");

        try (var other = Executors.newSingleThreadExecutor()) {
            processOne(() -> {
                // Hold the v2 locks while an independent Spring transaction processes v3.
                long first = AfterCommitVerify.conn(sql);
                var result = other.submit(() -> {
                    Outcome picked = processOne(() -> require(AfterCommitVerify.conn(sql) != first));
                    require(new Outcome(V3, "DONE").equals(picked));
                    require(processOne() == null); // v2 still locked: empty does not mean finished
                    return picked;
                });
                try {
                    require(V3.equals(result.get(12, TimeUnit.SECONDS).version()));
                } catch (Exception e) {
                    throw new AssertionError("second worker failed", e);
                }
                throw new InjectedFailure();
            });
            throw new AssertionError("expected rollback after insert");
        } catch (InjectedFailure expected) {
            System.out.println("PASS concurrent sweep: v3 committed, v2 insert rolled back, rescan required");
        }
    }

    void review() {
        require(processOne() == null); // prior JVM committed v2, then stopped without a reply
        var same = new Version(2, 2, "opal");
        var different = new Version(3, 2, "ruby");
        tx.executeWithoutResult(status -> {
            require(publish(same));
            require(publish(different));
            // Seed existing rows in the same database to exercise reconciliation.
            sql.update("INSERT INTO publication_audit VALUES (2,2,'opal'),(3,2,'other')");
        });
        require(new Outcome(same, "DONE").equals(processOne()));
        require(new Outcome(different, "REVIEW").equals(processOne()));
        require(processOne() == null);
    }

    public static void main(String[] args) {
        try (var app = new AnnotationConfigApplicationContext(
                AfterCommitVerify.Components.class, CrashProbe.class)) {
            var probe = new AuditRecovery(app);
            switch (args[0]) {
                case "crash" -> probe.crash();
                case "parallel" -> probe.parallel();
                case "retry" -> {
                    require(new Outcome(V2, "DONE").equals(probe.processOne()));
                    Runtime.getRuntime().halt(42); // committed, no reply
                }
                case "review" -> probe.review();
                default -> throw new IllegalArgumentException("unknown phase");
            }
        }
    }
}
