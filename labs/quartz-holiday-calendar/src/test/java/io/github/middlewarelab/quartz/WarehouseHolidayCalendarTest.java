package io.github.middlewarelab.quartz;

import org.junit.jupiter.api.Test;
import org.quartz.Calendar;
import org.quartz.CronTrigger;
import org.quartz.Job;
import org.quartz.JobDetail;
import org.quartz.JobExecutionContext;
import org.quartz.Scheduler;
import org.quartz.TriggerBuilder;
import org.quartz.TriggerUtils;
import org.quartz.impl.StdSchedulerFactory;
import org.quartz.impl.calendar.HolidayCalendar;
import org.quartz.spi.OperableTrigger;

import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.Date;
import java.util.List;
import java.util.Properties;
import java.util.TimeZone;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.quartz.CronScheduleBuilder.cronSchedule;
import static org.quartz.JobBuilder.newJob;
import static org.quartz.TriggerBuilder.newTrigger;

class WarehouseHolidayCalendarTest {
    private static final ZoneId BEIJING = ZoneId.of("Asia/Shanghai");
    private static final String CALENDAR_NAME = "warehouse-closed-days";
    private static final LocalDate FRIDAY = LocalDate.of(2025, 12, 5);
    private static final LocalDate CLOSED_MONDAY = LocalDate.of(2025, 12, 8);
    private static final LocalDate WEDNESDAY = LocalDate.of(2025, 12, 10);

    @Test
    void weekdayTriggerSkipsTheExplicitWarehouseClosureInBeijing() throws Exception {
        Properties settings = new Properties();
        settings.setProperty("org.quartz.scheduler.instanceName", "warehouse-holiday-test");
        settings.setProperty("org.quartz.scheduler.skipUpdateCheck", "true");
        settings.setProperty("org.quartz.threadPool.threadCount", "1");
        settings.setProperty("org.quartz.jobStore.class", "org.quartz.simpl.RAMJobStore");
        Scheduler scheduler = new StdSchedulerFactory(settings).getScheduler();

        try {
            var timeZone = TimeZone.getTimeZone(BEIJING);
            var calendar = new HolidayCalendar(timeZone);
            calendar.addExcludedDate(midnight(CLOSED_MONDAY));
            scheduler.addCalendar(CALENDAR_NAME, calendar, false, false);

            JobDetail job = newJob(ShipmentReviewJob.class).withIdentity("shipment-review").build();
            TriggerBuilder<CronTrigger> triggerBuilder = newTrigger()
                    .withIdentity("shipment-review-at-ten")
                    .forJob(job)
                    .startAt(midnight(FRIDAY))
                    .endAt(midnight(WEDNESDAY))
                    .withSchedule(cronSchedule("0 0 10 ? * MON-FRI").inTimeZone(timeZone));

            CronTrigger weekdaysOnly = triggerBuilder.build();
            CronTrigger withClosures = triggerBuilder.modifiedByCalendar(CALENDAR_NAME).build();
            Date firstFire = scheduler.scheduleJob(job, withClosures);

            CronTrigger registered = assertInstanceOf(CronTrigger.class, scheduler.getTrigger(withClosures.getKey()));
            assertEquals(CALENDAR_NAME, registered.getCalendarName());
            assertEquals(BEIJING, registered.getTimeZone().toZoneId());
            Calendar registeredCalendar = scheduler.getCalendar(registered.getCalendarName());

            List<Instant> weekdayTimes = fireTimes(weekdaysOnly, null);
            List<Instant> businessTimes = fireTimes(registered, registeredCalendar);
            assertEquals(List.of(
                    Instant.parse("2025-12-05T02:00:00Z"),
                    Instant.parse("2025-12-08T02:00:00Z"),
                    Instant.parse("2025-12-09T02:00:00Z")
            ), weekdayTimes);
            assertEquals(List.of(
                    Instant.parse("2025-12-05T02:00:00Z"),
                    Instant.parse("2025-12-09T02:00:00Z")
            ), businessTimes);
            assertEquals(businessTimes.get(0), firstFire.toInstant());
            assertFalse(scheduler.isStarted());

            System.out.println("JVM default timezone: " + ZoneId.systemDefault());
            System.out.println("Weekday cron: " + weekdayTimes.stream().map(time -> time.atZone(BEIJING)).toList());
            System.out.println("With HolidayCalendar: " + businessTimes.stream().map(time -> time.atZone(BEIJING)).toList());
        } finally {
            scheduler.shutdown(true);
        }
    }

    private List<Instant> fireTimes(CronTrigger trigger, Calendar calendar) {
        return TriggerUtils.computeFireTimesBetween(
                        (OperableTrigger) trigger, calendar, midnight(FRIDAY), midnight(WEDNESDAY)
                ).stream()
                .map(Date::toInstant)
                .toList();
    }

    private static Date midnight(LocalDate date) {
        return Date.from(date.atStartOfDay(BEIJING).toInstant());
    }

    public static final class ShipmentReviewJob implements Job {
        @Override
        public void execute(JobExecutionContext context) {
            // The test only enumerates trigger times.
        }
    }
}
