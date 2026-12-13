import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.sql.Connection;
import java.sql.SQLTransientConnectionException;
import java.util.ArrayList;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

public class PoolVerify {
    enum Mode { JOIN_2, INDEPENDENT_2, INDEPENDENT_3 }

    record Seen(long outer, long inner, int revision, boolean timedOut) {}

    static void require(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static void await(CountDownLatch gate) {
        try {
            require(gate.await(5, TimeUnit.SECONDS), "latch not reached");
        } catch (InterruptedException e) {
            throw new AssertionError(e);
        }
    }

    static void meet(CyclicBarrier gate) {
        try {
            gate.await(5, TimeUnit.SECONDS);
        } catch (InterruptedException | BrokenBarrierException | TimeoutException e) {
            throw new AssertionError(e);
        }
    }

    static HikariDataSource pool(Mode mode, int size) {
        var config = new HikariConfig();
        config.setPoolName(mode.name());
        config.setJdbcUrl("jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/box_tx_lab"
            + "?sslMode=VERIFY_CA&fallbackToSystemTrustStore=false&connectTimeout=3000&socketTimeout=5000");
        config.setUsername("root");
        config.setPassword(System.getenv("LAB_JDBC_PASSWORD"));
        config.addDataSourceProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        config.addDataSourceProperty("trustCertificateKeyStoreType", "PKCS12");
        config.addDataSourceProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        config.setMinimumIdle(size);
        config.setMaximumPoolSize(size);
        config.setConnectionTimeout(1500);
        return new HikariDataSource(config);
    }

    static void prewarm(HikariDataSource ds, int size) throws Exception {
        var held = new ArrayList<Connection>();
        try {
            for (int i = 0; i < size; i++) held.add(ds.getConnection());
        } finally {
            for (var connection : held) connection.close();
        }
    }

    static long connection(JdbcTemplate jdbc) {
        return jdbc.queryForObject("SELECT CONNECTION_ID()", Long.class);
    }

    static int revision(JdbcTemplate jdbc, int box) {
        return jdbc.queryForObject("SELECT revision FROM box_config WHERE id=?", Integer.class, box);
    }

    static void exercise(Mode mode, int first, int size) throws Exception {
        try (var pool = pool(mode, size)) {
            prewarm(pool, size);
            var jdbc = new JdbcTemplate(pool);
            require(!jdbc.queryForObject("SHOW SESSION STATUS LIKE 'Ssl_cipher'",
                (r, n) -> r.getString(2)).isEmpty(), "expected real TLS MySQL session");
            var tm = new DataSourceTransactionManager(pool);
            var outer = new TransactionTemplate(tm);
            var inner = new TransactionTemplate(tm);
            outer.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
            inner.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
            inner.setPropagationBehavior(mode == Mode.JOIN_2 ? TransactionDefinition.PROPAGATION_REQUIRED
                : TransactionDefinition.PROPAGATION_REQUIRES_NEW);

            var pinned = new CountDownLatch(2);
            var go = new CountDownLatch(1);
            var innerFinished = new CyclicBarrier(2);
            var bodies = new AtomicInteger();
            var threads = Executors.newFixedThreadPool(2);
            try {
                var work = new ArrayList<Future<Seen>>();
                for (int i = 0; i < 2; i++) {
                    int box = first + i;
                    work.add(threads.submit(() -> outer.execute(outerStatus -> {
                        long outerId = connection(jdbc);
                        require(jdbc.update("UPDATE box_config SET revision=2 WHERE id=?", box) == 1, "outer edit");
                        pinned.countDown();
                        await(go);
                        Seen result;
                        try {
                            result = inner.execute(innerStatus -> {
                                bodies.incrementAndGet();
                                long innerId = connection(jdbc);
                                int seen = revision(jdbc, box);
                                // Independent audit has no FK/lock dependency on the box row currently being edited.
                                require(jdbc.update("INSERT INTO gift_link VALUES (?,?)",
                                    "audit-" + box, box) == 1, "inner write");
                                return new Seen(outerId, innerId, seen, false);
                            });
                        } catch (CannotCreateTransactionException failure) {
                            require(mode == Mode.INDEPENDENT_2, "unexpected inner acquisition failure: " + failure);
                            require(failure.getCause() instanceof SQLTransientConnectionException
                                && failure.getCause().getMessage().contains("Connection is not available"),
                                "expected Hikari acquisition timeout, not a SQL lock");
                            result = new Seen(outerId, -1, -1, true);
                        }
                        meet(innerFinished); // both outers still pin their original connections
                        require(connection(jdbc) == outerId && revision(jdbc, box) == 2,
                            "outer must still be active with its edit after the inner call");
                        outerStatus.setRollbackOnly();
                        return result;
                    })));
                }
                await(pinned);
                var stats = pool.getHikariPoolMXBean();
                require(stats.getActiveConnections() == 2 && stats.getIdleConnections() == size-2,
                    "unexpected pool state at inner start");
                go.countDown();
                if (mode == Mode.INDEPENDENT_2) {
                    long until = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(1000);
                    while (stats.getThreadsAwaitingConnection() < 2 && System.nanoTime() < until)
                        Thread.sleep(5);
                    require(stats.getThreadsAwaitingConnection() == 2 && stats.getIdleConnections() == 0,
                        "expected two actual Hikari waiters");
                    System.out.println("Hikari snapshot: active=2, idle=0, awaiting=2; inner SQL not started");
                }
                Seen a = work.get(0).get(8, TimeUnit.SECONDS);
                Seen b = work.get(1).get(8, TimeUnit.SECONDS);
                require(a.outer != b.outer, "two outer sessions");
                if (mode == Mode.INDEPENDENT_2) {
                    require(a.timedOut && b.timedOut && bodies.get() == 0, "inner method must not execute");
                } else if (mode == Mode.JOIN_2) {
                    require(bodies.get() == 2 && !a.timedOut && !b.timedOut && a.inner == a.outer
                        && b.inner == b.outer && a.revision == 2 && b.revision == 2, "same transaction path");
                } else {
                    require(bodies.get() == 2 && !a.timedOut && !b.timedOut && a.inner == b.inner
                        && a.inner != a.outer && a.inner != b.outer
                        && a.revision == 1 && b.revision == 1, "both use the spare session, reading v1");
                }
                require(revision(jdbc, first) == 1 && revision(jdbc, first+1) == 1, "both edits must roll back");
                int audits = jdbc.queryForObject("SELECT COUNT(*) FROM gift_link WHERE box_id IN (?,?)",
                    Integer.class, first, first+1);
                require(audits == (mode == Mode.INDEPENDENT_3 ? 2 : 0), "unexpected audit count");
                System.out.printf("%s: size=%d, inner bodies=%d, retained audits=%d; %s / %s%n",
                    mode, size, bodies.get(), audits, a, b);
                require(stats.getActiveConnections() == 0, "all application loans must be returned");
            } finally {
                go.countDown();
                threads.shutdownNow();
                require(threads.awaitTermination(5, TimeUnit.SECONDS), "worker did not exit");
            }
        }
    }

    public static void main(String[] args) throws Exception {
        exercise(Mode.INDEPENDENT_2, 11, 2);
        exercise(Mode.JOIN_2, 21, 2);
        exercise(Mode.INDEPENDENT_3, 31, 3);
    }
}
