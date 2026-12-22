package io.github.middlewarelab.quartz;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.quartz.*;
import org.quartz.impl.StdSchedulerFactory;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.*;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.*;
import java.util.concurrent.*;

import static io.github.middlewarelab.quartz.WarehousePlan.Day.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.quartz.JobBuilder.newJob;

public class WarehouseShiftTest {
    private static final LocalDate FRI = LocalDate.of(2025, 12, 5);
    private static final LocalDateTime SAT = FRI.plusDays(1).atTime(2, 0); // UTC
    private static final Map<LocalDate, WarehousePlan.Day> APPROVED = Map.of(
            FRI, OPEN, FRI.plusDays(1), OPEN, FRI.plusDays(2), CLOSED,
            FRI.plusDays(3), CLOSED, FRI.plusDays(4), OPEN);

    private static WarehousePlan plan() {
        return WarehousePlan.build("east-7", FRI, FRI.plusDays(5), APPROVED);
    }

    @Test
    void approvedSaturdayAndNoImplicitOpenDays() {
        var plan = plan();
        assertEquals(List.of(FRI.atTime(2, 0), SAT, FRI.plusDays(4).atTime(2, 0)), plan.utcStarts());
        assertEquals(CronTrigger.MISFIRE_INSTRUCTION_DO_NOTHING, plan.trigger().getMisfireInstruction());
        var incomplete = new HashMap<>(APPROVED);
        incomplete.remove(FRI.plusDays(2));
        assertThrows(IllegalArgumentException.class,
                () -> WarehousePlan.build("incomplete", FRI, FRI.plusDays(5), incomplete));
        incomplete.put(FRI.plusDays(5), OPEN); // right count, wrong dates
        assertThrows(IllegalArgumentException.class,
                () -> WarehousePlan.build("wrong", FRI, FRI.plusDays(5), incomplete));
        var closed = WarehousePlan.build("closed", FRI, FRI.plusDays(1), Map.of(FRI, CLOSED));
        assertEquals(List.of(), closed.utcStarts());
        System.out.println("Approved UTC starts " + plan.utcStarts() + ", incomplete calendar rejected");
    }

    record Shift(LocalDateTime start, long revision) {}

    private static Connection connect() throws IOException, SQLException {
        var cfg = new Properties();
        try (var in = Files.newInputStream(Path.of(System.getenv("QUARTZ_SHIFT_FIXTURE")))) {
            cfg.load(in);
        }
        int port = Integer.parseInt(cfg.getProperty("port"));
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:" + port +
                "/shift_lab?sslMode=REQUIRED&connectTimeout=3000&socketTimeout=8000&connectionTimeZone=UTC",
                "reviewer", cfg.getProperty("password"));
    }

    // Independent, bounded warehouse roster. Do not infer expected shifts from the trigger itself.
    private static List<Shift> missing(WarehousePlan calendar, LocalDateTime checkedAt) throws Exception {
        var all = new ArrayList<LocalDateTime>();
        var due = new ArrayList<Shift>();
        try (var db = connect(); var sql = db.prepareStatement("""
                SELECT p.shift_start, p.input_revision, p.due_at <= ? AND r.shift_start IS NULL
                FROM shift_plan p LEFT JOIN shift_receipt r
                  ON r.warehouse=p.warehouse AND r.shift_start=p.shift_start AND r.input_revision=p.input_revision
                WHERE p.warehouse='EAST' AND p.shift_start>=? AND p.shift_start<?
                ORDER BY p.shift_start
                """)) {
            sql.setObject(1, checkedAt);
            sql.setObject(2, LocalDateTime.ofInstant(calendar.trigger().getStartTime().toInstant(), ZoneOffset.UTC));
            sql.setObject(3, LocalDateTime.ofInstant(calendar.trigger().getEndTime().toInstant().plusMillis(1), ZoneOffset.UTC));
            try (var rows = sql.executeQuery()) {
                while (rows.next()) {
                    var at = rows.getObject(1, LocalDateTime.class);
                    all.add(at);
                    if (rows.getBoolean(3)) due.add(new Shift(at, rows.getLong(2)));
                }
            }
        }
        if (!calendar.utcStarts().equals(all)) throw new IllegalStateException("review plan mismatch");
        return due;
    }

    private static String review(Shift shift, LocalDateTime checkedAt, boolean failBeforeCommit) throws Exception {
        try (var db = connect()) {
            db.setAutoCommit(false);
            try {
                String outcome = reconcile(db, shift, checkedAt);
                if (failBeforeCommit && outcome.equals("POSTED")) {
                    db.rollback();
                    return "ROLLED_BACK";
                }
                db.commit();
                return outcome;
            } catch (Exception failure) {
                db.rollback();
                throw failure;
            }
        }
    }

    private static String reconcile(Connection db, Shift shift, LocalDateTime checkedAt) throws SQLException {
        try (var lock = db.prepareStatement("""
                SELECT input_revision, due_at FROM shift_plan
                WHERE warehouse='EAST' AND shift_start=? FOR UPDATE
                """)) {
            lock.setObject(1, shift.start());
            try (var row = lock.executeQuery()) {
                if (!row.next()) return "NOT_PLANNED";
                if (row.getLong(1) != shift.revision()) return "STALE";
                if (checkedAt.isBefore(row.getObject(2, LocalDateTime.class))) return "NOT_DUE";
            }
        }
        // The fixture freezes the expected parcels and scanner input per shift and revision.
        long unmatched;
        try (var count = db.prepareStatement("""
                SELECT COUNT(*), COUNT(*) - COUNT(s.parcel)
                FROM expected e LEFT JOIN scanned s
                  USING (warehouse, shift_start, input_revision, parcel)
                WHERE e.warehouse='EAST' AND e.shift_start=? AND e.input_revision=?
                """)) {
            count.setObject(1, shift.start());
            count.setLong(2, shift.revision());
            try (var row = count.executeQuery()) {
                row.next();
                if (row.getLong(1) == 0) return "NO_INPUT";
                unmatched = row.getLong(2);
            }
        }
        try (var check = db.prepareStatement("""
                SELECT input_revision, unmatched_count FROM shift_receipt
                WHERE warehouse='EAST' AND shift_start=?
                """)) {
            check.setObject(1, shift.start());
            try (var row = check.executeQuery()) {
                if (row.next()) {
                    return row.getLong(1) == shift.revision() && row.getLong(2) == unmatched
                            ? "REPLAY" : "CONFLICT";
                }
            }
        }
        try (var insert = db.prepareStatement("""
                INSERT INTO shift_receipt(warehouse,shift_start,input_revision,unmatched_count)
                VALUES('EAST',?,?,?)
                """)) {
            insert.setObject(1, shift.start());
            insert.setLong(2, shift.revision());
            insert.setLong(3, unmatched);
            insert.executeUpdate();
        }
        return "POSTED";
    }

    // Test harness only. Futures and barriers live inside one RAMJobStore process.
    record Attempt(Shift shift, LocalDateTime checkedAt, boolean rollback,
                   CyclicBarrier start, CompletableFuture<String> result) {}

    public static class ReviewJob implements Job {
        @Override public void execute(JobExecutionContext context) throws JobExecutionException {
            var attempt = (Attempt) context.getMergedJobDataMap().get("attempt");
            try {
                if (attempt.start() != null) attempt.start().await(8, TimeUnit.SECONDS);
                attempt.result().complete(review(attempt.shift(), attempt.checkedAt(), attempt.rollback()));
            } catch (Exception failure) {
                attempt.result().completeExceptionally(failure);
                throw new JobExecutionException(failure);
            }
        }
    }

    private static CompletableFuture<String> dispatch(Scheduler scheduler, Shift shift,
                                                       LocalDateTime checkedAt, boolean rollback,
                                                       CyclicBarrier start) throws SchedulerException {
        var result = new CompletableFuture<String>();
        var data = new JobDataMap();
        data.put("attempt", new Attempt(shift, checkedAt, rollback, start, result));
        scheduler.triggerJob(new JobKey("review-east"), data);
        return result.orTimeout(15, TimeUnit.SECONDS);
    }

    @Test
    @EnabledIfEnvironmentVariable(named = "QUARTZ_SHIFT_FIXTURE", matches = ".+")
    void recoverMissedSaturdayThroughLiveQuartzJobs() throws Exception {
        var settings = new Properties();
        settings.setProperty("org.quartz.scheduler.instanceName", "shift-review-recovery");
        settings.setProperty("org.quartz.scheduler.skipUpdateCheck", "true");
        settings.setProperty("org.quartz.threadPool.threadCount", "2");
        settings.setProperty("org.quartz.jobStore.class", "org.quartz.simpl.RAMJobStore");
        var scheduler = new StdSchedulerFactory(settings).getScheduler();
        try {
            scheduler.addJob(newJob(ReviewJob.class).withIdentity("review-east").storeDurably().build(), false);
            scheduler.start();
            var checkedAt = FRI.plusDays(4).atTime(3, 0);
            var calendar = plan();
            var incomplete = new HashMap<>(APPROVED);
            incomplete.put(FRI.plusDays(1), CLOSED);
            var lostSaturday = WarehousePlan.build("wrong", FRI, FRI.plusDays(5), incomplete);
            assertThrows(IllegalStateException.class, () -> missing(lostSaturday, checkedAt));
            var due = missing(calendar, checkedAt);
            assertEquals(List.of(new Shift(SAT, 7)), due);
            Shift original = due.get(0);
            var deadline = SAT.plusMinutes(20);
            var early = deadline.minusNanos(1_000);
            assertTrue(missing(calendar, early).isEmpty());
            assertEquals(due, missing(calendar, deadline));
            assertEquals("NOT_DUE", dispatch(scheduler, original, early, false, null).get());
            var friday = new Shift(SAT.minusDays(1), 7);
            var tuesday = new Shift(SAT.plusDays(3), 7);
            assertEquals("CONFLICT", dispatch(scheduler, friday, checkedAt, false, null).get());
            assertEquals("NO_INPUT", dispatch(scheduler, tuesday, checkedAt, false, null).get());
            assertEquals("NOT_PLANNED", dispatch(scheduler, new Shift(SAT.plusDays(2), 7), checkedAt, false, null).get());
            assertEquals("STALE", dispatch(scheduler, new Shift(SAT, 6), checkedAt, false, null).get());
            assertEquals("ROLLED_BACK", dispatch(scheduler, original, checkedAt, true, null).get());
            assertEquals(due, missing(calendar, checkedAt));
            var gate = new CyclicBarrier(2);
            var a = dispatch(scheduler, original, checkedAt, false, gate);
            var b = dispatch(scheduler, original, checkedAt, false, gate);
            assertEquals(List.of("POSTED", "REPLAY"), List.of(a.get(), b.get()).stream().sorted().toList());
            assertEquals("REPLAY", dispatch(scheduler, original, checkedAt, false, null).get());
            assertTrue(missing(calendar, checkedAt).isEmpty());
            System.out.println("Mismatch blocked; 1us early NOT_DUE; cutoff eligible; CONFLICT and NO_INPUT retained");
            System.out.println("Quartz jobs: NOT_PLANNED STALE ROLLED_BACK; concurrent POSTED + REPLAY; retry REPLAY");
        } finally {
            scheduler.shutdown(true);
        }
    }
}
