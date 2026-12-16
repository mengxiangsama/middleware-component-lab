import org.quartz.*;
import org.quartz.impl.StdSchedulerFactory;
import java.nio.file.*;
import java.sql.Connection;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;

public class Check {
    private static final long CUTOFF = 1800; // deterministic business time, independent of Quartz wall clock
    private static final LinkedBlockingQueue<String> results = new LinkedBlockingQueue<>();

    public static class DueJob implements Job {
        @Override
        public void execute(JobExecutionContext context) throws JobExecutionException {
            var key = context.getJobDetail().getKey().getName();
            try {
                int closed = 0;
                long order = Long.parseLong(context.getMergedJobDataMap().getString("order"));
                if (order != 0) {
                    if (StockCheckout.committedClose(order, CUTOFF, false)) closed++;
                } else {
                    List<Long> candidates = new ArrayList<>();
                    // Snapshot for discovery only. Each ID goes through the same close transaction.
                    try (var read = StockCheckout.connect("checkout_lab"); var stmt = read.prepareStatement(
                            "SELECT order_id FROM purchase_order WHERE status='PENDING' AND expires_at<=? "
                            + "ORDER BY expires_at,order_id LIMIT 20")) {
                        stmt.setLong(1, CUTOFF);
                        try (var rows = stmt.executeQuery()) {
                            while (rows.next()) candidates.add(rows.getLong(1));
                        }
                    }
                    for (var id : candidates) if (StockCheckout.committedClose(id, CUTOFF, false)) closed++;
                }
                results.add(key + ":" + closed);
            } catch (Exception e) {
                results.add(key + ":failed:" + e.getClass().getSimpleName());
                throw new JobExecutionException(e);
            }
        }
    }

    static void check(boolean ok, String detail) {
        if (!ok) throw new AssertionError(detail);
    }

    static JobDetail job(String name, long order) {
        return JobBuilder.newJob(DueJob.class).withIdentity(name).usingJobData("order", Long.toString(order)).storeDurably().build();
    }

    static CronTrigger missed(String name, boolean skip, Instant yesterday) {
        var schedule = CronScheduleBuilder.cronSchedule("0 0 0 * * ?").inTimeZone(TimeZone.getTimeZone("UTC"));
        if (skip) schedule.withMisfireHandlingInstructionDoNothing();
        else schedule.withMisfireHandlingInstructionFireAndProceed();
        return TriggerBuilder.newTrigger().withIdentity(name + "-trigger").forJob(name)
                .startAt(Date.from(yesterday)).withSchedule(schedule).build();
    }

    static void expected(String value) throws InterruptedException {
        var next = results.poll(7, TimeUnit.SECONDS);
        check(value.equals(next), "expected " + value + ", got " + next);
    }

    static void state(Connection db, long id, String status, int released) throws Exception {
        check(StockCheckout.scalar(db, "SELECT COUNT(*) FROM purchase_order WHERE order_id=? AND status='"
                + status + "'", id) == 1, "wrong order state " + id);
        check(StockCheckout.scalar(db, "SELECT COUNT(*) FROM reservation WHERE order_id=? AND released=TRUE", id)
                == released, "wrong reservations " + id);
    }

    public static void main(String[] args) throws Exception {
        Path base = Path.of(args[0]);
        StockCheckout.sqlReserve = Files.readString(base.resolve("reserve.sql"));
        try (var db = StockCheckout.connect(""); var sql = db.createStatement()) {
            sql.execute("CREATE DATABASE checkout_lab");
            sql.execute("USE checkout_lab");
            try (var tls = sql.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
                check(tls.next() && !tls.getString(2).isEmpty(), "no TLS");
            }
            try (var v = sql.executeQuery("SELECT VERSION()")) {
                check(v.next() && v.getString(1).equals("8.0.46"), "wrong server version");
            }
            for (String ddl : Files.readString(base.resolve("schema.sql")).split(";"))
                if (!ddl.isBlank()) sql.execute(ddl);
            sql.execute("INSERT INTO sku_stock VALUES (1,10,1),(2,10,1)");
            var due1 = StockCheckout.checkout(db, 1, "fire", List.of(new StockCheckout.Line(1, 3)), CUTOFF).id();
            var due2 = StockCheckout.checkout(db, 2, "skip", List.of(new StockCheckout.Line(2, 4)), CUTOFF).id();
            var paid = StockCheckout.checkout(db, 3, "paid", List.of(new StockCheckout.Line(1, 2)), CUTOFF).id();
            var later = StockCheckout.checkout(db, 4, "later", List.of(new StockCheckout.Line(2, 1)), CUTOFF + 1).id();
            check(StockCheckout.update(db, "UPDATE purchase_order SET status='PAID' WHERE order_id=?", paid) == 1,
                    "fixture paid");
            check(StockCheckout.available(db, 1) == 5 && StockCheckout.available(db, 2) == 5, "held stock");

            Properties props = new Properties();
            props.setProperty("org.quartz.scheduler.instanceName", "local-checkout");
            props.setProperty("org.quartz.threadPool.class", "org.quartz.simpl.SimpleThreadPool");
            props.setProperty("org.quartz.threadPool.threadCount", "2");
            props.setProperty("org.quartz.jobStore.class", "org.quartz.simpl.RAMJobStore");
            props.setProperty("org.quartz.jobStore.misfireThreshold", "500");
            Scheduler scheduler = new StdSchedulerFactory(props).getScheduler();
            try {
                var now = Instant.now();
                var midnight = now.truncatedTo(java.time.temporal.ChronoUnit.DAYS);
                check(now.isBefore(midnight.plusSeconds(86_380)), "rerun outside final 20 seconds of UTC day");
                var yesterday = midnight.minusSeconds(86_400);
                scheduler.addJob(job("catch-up", due1), false);
                scheduler.addJob(job("skip", due2), false);
                scheduler.addJob(job("scan", 0), false);
                var fire = missed("catch-up", false, yesterday);
                var skip = missed("skip", true, yesterday);
                check(scheduler.scheduleJob(fire).toInstant().isBefore(now), "catch-up not overdue");
                check(scheduler.scheduleJob(skip).toInstant().isBefore(now), "skip not overdue");
                state(db, due1, "PENDING", 0);
                state(db, due2, "PENDING", 0);
                scheduler.start();
                expected("catch-up:1");
                var deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                while (!scheduler.getTrigger(skip.getKey()).getNextFireTime().toInstant().isAfter(now)) {
                    check(System.nanoTime() < deadline, "skip misfire did not advance");
                    Thread.sleep(25);
                }
                check(results.isEmpty(), "DO_NOTHING should not execute missed instance");
                state(db, due1, "CLOSED", 1);
                state(db, due2, "PENDING", 0);
                check(StockCheckout.available(db, 1) == 8 && StockCheckout.available(db, 2) == 5,
                        "misfire state or real stock wrong");
                scheduler.triggerJob(JobKey.jobKey("scan"));
                expected("scan:1");
                scheduler.triggerJob(JobKey.jobKey("scan"));
                expected("scan:0");
                scheduler.triggerJob(JobKey.jobKey("catch-up"));
                expected("catch-up:0");
                state(db, due2, "CLOSED", 1);
                state(db, paid, "PAID", 0);
                state(db, later, "PENDING", 0);
                check(StockCheckout.available(db, 1) == 8 && StockCheckout.available(db, 2) == 9,
                        "closure or replay changed stock incorrectly");
                System.out.println("Quartz " + scheduler.getMetaData().getVersion()
                        + " FIRE_AND_PROCEED closes and releases one; DO_NOTHING advances but leaves the other pending");
                System.out.println("MySQL 8.0.46 TLS: independent scan closes one, repeat closes zero; paid/future unchanged; stock 8/9");
            } finally {
                scheduler.shutdown(true);
            }
        }
    }
}
