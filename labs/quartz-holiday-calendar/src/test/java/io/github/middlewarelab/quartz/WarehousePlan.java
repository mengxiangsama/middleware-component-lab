package io.github.middlewarelab.quartz;

import org.quartz.CronTrigger;
import org.quartz.TriggerUtils;
import org.quartz.impl.calendar.HolidayCalendar;
import org.quartz.spi.OperableTrigger;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.TimeZone;

import static org.quartz.CronScheduleBuilder.cronSchedule;
import static org.quartz.TriggerBuilder.newTrigger;

/** One warehouse, one bounded calendar release, local 10:00. */
record WarehousePlan(CronTrigger trigger, HolidayCalendar calendar) {
    enum Day { OPEN, CLOSED }
    static final ZoneId ZONE = ZoneId.of("Asia/Shanghai");

    static WarehousePlan build(String name, LocalDate from, LocalDate until, Map<LocalDate, Day> days) {
        if (!from.isBefore(until) || from.plusYears(1).isBefore(until)
                || days.size() != from.datesUntil(until).count()) {
            throw new IllegalArgumentException("invalid calendar window");
        }
        TimeZone zone = TimeZone.getTimeZone(ZONE);
        var calendar = new HolidayCalendar(zone);
        for (LocalDate date = from; date.isBefore(until); date = date.plusDays(1)) {
            Day decision = days.get(date);
            if (decision == null) throw new IllegalArgumentException("unapproved day " + date);
            if (decision == Day.CLOSED) calendar.addExcludedDate(midnight(date));
        }
        var trigger = newTrigger().withIdentity(name).modifiedByCalendar(name)
                .startAt(midnight(from)).endAt(new Date(midnight(until).getTime() - 1))
                .withSchedule(cronSchedule("0 0 10 * * ?").inTimeZone(zone)
                        .withMisfireHandlingInstructionDoNothing()).build();
        return new WarehousePlan(trigger, calendar);
    }

    List<LocalDateTime> utcStarts() {
        return TriggerUtils.computeFireTimesBetween((OperableTrigger) trigger, calendar,
                        trigger.getStartTime(), trigger.getEndTime()).stream()
                .map(time -> LocalDateTime.ofInstant(time.toInstant(), ZoneOffset.UTC)).toList();
    }

    private static Date midnight(LocalDate date) {
        return Date.from(date.atStartOfDay(ZONE).toInstant());
    }
}
