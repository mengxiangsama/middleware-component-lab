import org.quartz.Scheduler;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.util.concurrent.TimeUnit;

/** Run one live peer beside the original worker. Never start a replacement after the crash. */
public class ClusterCheck {
    static long number(Connection db, String query) throws Exception {
        return StockCheckout.scalar(db, query);
    }

    static void observeBoth(Connection db, Scheduler s, boolean recovery, boolean committed) throws Exception {
        Check.check(s.getMetaData().isJobStoreClustered()
                && s.getMetaData().getVersion().equals("2.5.0")
                && s.getSchedulerInstanceId().equals("peer"), "expected a clustered Quartz peer");
        Check.check(s.getJobDetail(RestartCheck.KEY).requestsRecovery() == recovery, "wrong JobDetail");
        Check.check(number(db, "SELECT COUNT(*) FROM QRTZ_SCHEDULER_STATE WHERE "
                + "SCHED_NAME='checkout-jdbc-restart' AND INSTANCE_NAME IN ('owner','peer') "
                + "AND CHECKIN_INTERVAL=1000") == 2, "two live schedulers required before SIGKILL");
        Check.check(number(db, "SELECT COUNT(*) FROM QRTZ_FIRED_TRIGGERS WHERE "
                + "SCHED_NAME='checkout-jdbc-restart' AND INSTANCE_NAME='owner' "
                + "AND JOB_NAME='close-original-order' AND TRIGGER_NAME='close-once' "
                + "AND STATE='EXECUTING' AND REQUESTS_RECOVERY=" + (recovery ? 1 : 0)) == 1,
                "owner not executing original trigger");
        verifyHolds(db);
        RestartCheck.state(db, committed); // independent connection, before the crash
        Files.createFile(Path.of(System.getenv("LAB_PEER_READY")));
    }

    static void awaitCleanup(Connection db) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30);
        // The result queue is written *inside* execute(), before Quartz acknowledges the job.
        while (number(db, "SELECT (SELECT COUNT(*) FROM QRTZ_SCHEDULER_STATE "
                + "WHERE INSTANCE_NAME='owner') + (SELECT COUNT(*) FROM QRTZ_FIRED_TRIGGERS) "
                + "+ (SELECT COUNT(*) FROM QRTZ_TRIGGERS)") != 0) {
            Check.check(System.nanoTime() < deadline, "cluster did not finish bookkeeping");
            Thread.sleep(80);
        }
        Check.check(number(db, "SELECT COUNT(*) FROM QRTZ_SCHEDULER_STATE "
                + "WHERE INSTANCE_NAME='peer'") == 1, "peer no longer present");
    }

    static void verifyHolds(Connection db) throws Exception {
        Check.check(number(db, "SELECT COUNT(*) FROM reservation") == 4
                && number(db, "SELECT COUNT(*) FROM reservation WHERE "
                + "(order_id=1 AND sku_id=1 AND units=3) OR (order_id=1 AND sku_id=2 AND units=4) "
                + "OR (order_id=2 AND sku_id=1 AND units=2 AND NOT released) "
                + "OR (order_id=3 AND sku_id=2 AND units=1 AND NOT released)") == 4,
                "original reservation rows or unrelated holds changed");
    }

    static void verifyPayment(Connection db) throws Exception {
        Check.state(db, 1, "PAID", 0);
        Check.state(db, 2, "PAID", 0);
        Check.state(db, 3, "PENDING", 0);
        Check.check(StockCheckout.available(db, 1) == 5 && StockCheckout.available(db, 2) == 5,
                "released inventory after payment");
    }

    public static void main(String[] args) throws Exception {
        var stockPath = Path.of(args[0]);
        StockCheckout.sqlReserve = Files.readString(stockPath.resolve("reserve.sql"));
        var point = args[2];
        boolean recover = !"no-request".equals(point);
        boolean committed = "after".equals(point);
        boolean paid = "paid".equals(point);
        if ("seed".equals(args[1])) {
            RestartCheck.seed(stockPath, "owner", recover);
            return;
        }
        try (var db = StockCheckout.connect("checkout_lab")) {
            Scheduler s = RestartCheck.scheduler("peer");
            try {
                s.start();
                observeBoth(db, s, recover, committed);
                if (recover) {
                    String expected = RestartCheck.ORDER + ":" + (!committed && !paid);
                    String actual = RestartCheck.results.poll(30, TimeUnit.SECONDS);
                    Check.check(expected.equals(actual), "unexpected recovery result " + actual);
                }
                awaitCleanup(db);
                verifyHolds(db);
                if (paid) verifyPayment(db);
                else RestartCheck.state(db, recover);
                // No automatic recovery requested: only the independent scan may close this order.
                s.addJob(Check.job("scan", 0), false);
                for (int i = 0; i < 2; i++) {
                    s.triggerJob(org.quartz.JobKey.jobKey("scan"));
                    Check.expected(!recover && i == 0 ? "scan:1" : "scan:0");
                }
                awaitCleanup(db);
                verifyHolds(db);
                if (paid) verifyPayment(db);
                else RestartCheck.state(db, true);
            } finally {
                s.shutdown(true);
            }
            Check.check(RestartCheck.results.isEmpty(), "extra or unexpected recovery");
            Check.check(number(db, "SELECT COUNT(*) FROM QRTZ_FIRED_TRIGGERS") == 0, "job still in progress");
            System.out.println("PASS cluster " + point + ": owner+peer, SIGKILL owner, "
                    + (committed ? "CLOSED 8/9" : "PENDING 5/5")
                    + (paid ? " -> PAID 5/5" : "")
                    + (recover ? ", peer recovered order=1 changed=" + (!committed && !paid)
                               : ", no replay, still PENDING 5/5")
                    + ", scans=" + (recover ? "0,0" : "1,0")
                    + (paid ? ", final PAID 5/5 released=0" : ", final CLOSED 8/9 released=2")
                    + ", controls intact, fired=0");
        }
    }
}
