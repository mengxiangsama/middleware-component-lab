import org.quartz.*;
import org.quartz.impl.StdSchedulerFactory;
import org.quartz.utils.ConnectionProvider;
import org.quartz.utils.DBConnectionManager;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.Properties;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

public class RestartCheck {
    static final long CUTOFF = 1800;
    static final long ORDER = 1;
    static final JobKey KEY = JobKey.jobKey("close-original-order");
    static final LinkedBlockingQueue<String> results = new LinkedBlockingQueue<>();

    @DisallowConcurrentExecution
    public static class CloseJob implements Job {
        @Override
        public void execute(JobExecutionContext context) throws JobExecutionException {
            try {
                long id = Long.parseLong(context.getJobDetail().getJobDataMap().getString("orderId"));
                String node = context.getScheduler().getSchedulerInstanceId();
                if ("peer".equals(node)) {
                    Check.check(context.isRecovering() && context.getJobDetail().getKey().equals(KEY)
                            && context.getRecoveringTriggerKey().equals(TriggerKey.triggerKey("close-once"))
                            && id == ORDER, "peer must recover the original execution");
                }
                if (!context.isRecovering()) {
                    try (var tx = StockCheckout.connect("checkout_lab")) {
                        tx.setAutoCommit(false);
                        Check.check(StockCheckout.closeDue(tx, id, CUTOFF, false), "initial close");
                        state(tx, true); // the original transaction sees each business write
                        if ("after".equals(System.getenv("LAB_STOP_POINT"))) tx.commit();
                        // The supervisor kills only this worker. Do not return to Quartz.
                        Files.createFile(Path.of(System.getenv("LAB_READY_FILE")));
                        new CountDownLatch(1).await();
                        throw new AssertionError("original execution should not return");
                    }
                }
                boolean changed = StockCheckout.committedClose(id, CUTOFF, false);
                results.add(id + ":" + changed);
            } catch (Exception | AssertionError e) {
                results.add("failed:" + e.getClass().getSimpleName());
                throw new JobExecutionException(e);
            }
        }
    }

    static Scheduler scheduler(String instance) throws Exception {
        boolean clustered = !"single-worker".equals(instance);
        // Lab-only provider; applications should supply their own managed DataSource.
        DBConnectionManager.getInstance().addConnectionProvider("isolatedFixture", new ConnectionProvider() {
            public Connection getConnection() throws SQLException { return StockCheckout.connect("checkout_lab"); }
            public void initialize() {}
            public void shutdown() {}
        });
        Properties config = new Properties();
        config.setProperty("org.quartz.scheduler.instanceName", "checkout-jdbc-restart");
        config.setProperty("org.quartz.scheduler.instanceId", instance);
        config.setProperty("org.quartz.threadPool.class", "org.quartz.simpl.SimpleThreadPool");
        config.setProperty("org.quartz.threadPool.threadCount", "1");
        config.setProperty("org.quartz.jobStore.class", "org.quartz.impl.jdbcjobstore.JobStoreTX");
        config.setProperty("org.quartz.jobStore.driverDelegateClass", "org.quartz.impl.jdbcjobstore.StdJDBCDelegate");
        config.setProperty("org.quartz.jobStore.dataSource", "isolatedFixture");
        config.setProperty("org.quartz.jobStore.tablePrefix", "QRTZ_");
        config.setProperty("org.quartz.jobStore.useProperties", "true");
        config.setProperty("org.quartz.jobStore.isClustered", Boolean.toString(clustered));
        if (clustered) {
            // Short intervals only for these isolated, disposable fixtures.
            config.setProperty("org.quartz.jobStore.clusterCheckinInterval", "1000");
            config.setProperty("org.quartz.scheduler.idleWaitTime", "2000");
        }
        return new StdSchedulerFactory(config).getScheduler();
    }

    static void ddl(Connection c, String statements) throws Exception {
        try (var sql = c.createStatement()) {
            for (String stmt : statements.replaceAll("(?m)^\\s*--[^\\n]*", "").split(";"))
                if (!stmt.isBlank()) sql.execute(stmt);
        }
    }

    static void seed(Path stockPath, String instance, boolean recover) throws Exception {
        try (var root = StockCheckout.connect("")) { ddl(root, "CREATE DATABASE checkout_lab"); }
        try (var db = StockCheckout.connect("checkout_lab");
             InputStream ddl = RestartCheck.class.getResourceAsStream(
                     "/org/quartz/impl/jdbcjobstore/tables_mysql_innodb.sql")) {
            Check.check(ddl != null, "missing Quartz schema");
            try (var sql = db.createStatement();
                 var tls = sql.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
                Check.check(tls.next() && !tls.getString(2).isEmpty(), "no TLS");
            }
            try (var sql = db.createStatement(); var version = sql.executeQuery("SELECT VERSION()")) {
                Check.check(version.next() && version.getString(1).equals("8.0.46"), "wrong MySQL version");
            }
            ddl(db, new String(ddl.readAllBytes(), StandardCharsets.UTF_8));
            ddl(db, Files.readString(stockPath.resolve("schema.sql")));
            ddl(db, "INSERT INTO sku_stock VALUES(1,10,1),(2,10,1)");
            long first = StockCheckout.checkout(db, 1, "original",
                    List.of(new StockCheckout.Line(1, 3), new StockCheckout.Line(2, 4)), CUTOFF).id();
            Check.check(first == ORDER, "fixture order id");
            long paid = StockCheckout.checkout(db, 2, "paid",
                    List.of(new StockCheckout.Line(1, 2)), CUTOFF).id();
            StockCheckout.update(db, "UPDATE purchase_order SET status='PAID' WHERE order_id=?", paid);
            StockCheckout.checkout(db, 3, "future", List.of(new StockCheckout.Line(2, 1)), CUTOFF + 1);
        }
        Scheduler s = scheduler(instance);
        s.scheduleJob(JobBuilder.newJob(CloseJob.class).withIdentity(KEY)
                        .usingJobData("orderId", Long.toString(ORDER)).storeDurably().requestRecovery(recover).build(),
                TriggerBuilder.newTrigger().withIdentity("close-once").startNow().build());
        s.start();
        // Keep the worker alive until the test supervisor sends SIGKILL, even if a job fails.
        String error = results.poll(30, TimeUnit.SECONDS);
        s.shutdown(false);
        throw new AssertionError("worker reached fallback instead of being killed: " + error);
    }

    static void state(Connection db, boolean closed) throws Exception {
        Check.state(db, ORDER, closed ? "CLOSED" : "PENDING", closed ? 2 : 0);
        Check.state(db, 2, "PAID", 0);
        Check.state(db, 3, "PENDING", 0);
        Check.check(StockCheckout.available(db, 1) == (closed ? 8 : 5)
                && StockCheckout.available(db, 2) == (closed ? 9 : 5), "wrong stock");
    }

    public static void main(String[] args) throws Exception {
        Path stockPath = Path.of(args[0]);
        StockCheckout.sqlReserve = Files.readString(stockPath.resolve("reserve.sql"));
        if ("seed".equals(args[1])) {
            seed(stockPath, "single-worker", true);
            return;
        }
        boolean alreadyClosed = "after".equals(args[2]);
        try (var db = StockCheckout.connect("checkout_lab")) {
            state(db, alreadyClosed);
            Check.check(StockCheckout.scalar(db, "SELECT COUNT(*) FROM QRTZ_FIRED_TRIGGERS WHERE "
                    + "SCHED_NAME='checkout-jdbc-restart' AND STATE='EXECUTING' AND REQUESTS_RECOVERY=1")
                    == 1, "original Quartz execution was not left unfinished");
            Scheduler s = scheduler("single-worker");
            try {
                Check.check(s.getMetaData().getVersion().equals("2.5.0"), "wrong Quartz version");
                Check.check(s.checkExists(KEY) && s.getJobDetail(KEY).requestsRecovery(), "stored job missing");
                s.start();
                String expected = ORDER + ":" + !alreadyClosed;
                Check.check(expected.equals(results.poll(10, TimeUnit.SECONDS)), "did not replay original order");
                state(db, true);
            } finally {
                s.shutdown(true);
            }
            Check.check(StockCheckout.scalar(db, "SELECT COUNT(*) FROM QRTZ_FIRED_TRIGGERS") == 0,
                    "recovered job not acknowledged by Quartz");
            System.out.println("SIGKILL " + args[2] + " business commit: replay isRecovering=true, "
                    + "changed=" + !alreadyClosed + ", stock 8/9, paid and future unchanged");
        }
    }
}
