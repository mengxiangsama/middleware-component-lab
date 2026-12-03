package io.github.middlewarelab.schedulepreview;

import com.cronutils.model.CronType;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.time.zone.ZoneRulesException;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class WarehouseSchedulePreviewTest {
    private static final String WAREHOUSE_ZONE = "America/New_York";
    private static final Instant REFERENCE = Instant.parse("2026-03-07T13:30:00Z");
    private static final String UNIX_DAILY = "0 9 * * *";
    private static final String QUARTZ_DAILY = "0 0 9 * * ?";

    @Test
    void forecastsNineAmLocalAcrossTheSpringClockChange() {
        var unix = WarehouseSchedulePreview.nextExecutions(CronType.UNIX, UNIX_DAILY, WAREHOUSE_ZONE, REFERENCE, 3);
        var quartz = WarehouseSchedulePreview.nextExecutions(CronType.QUARTZ, QUARTZ_DAILY,
                WAREHOUSE_ZONE, REFERENCE, 3);

        assertEquals(List.of(
                ZonedDateTime.parse("2026-03-07T09:00-05:00[America/New_York]"),
                ZonedDateTime.parse("2026-03-08T09:00-04:00[America/New_York]"),
                ZonedDateTime.parse("2026-03-09T09:00-04:00[America/New_York]")), unix);
        assertEquals(unix, quartz);

        var instants = unix.stream().map(ZonedDateTime::toInstant).toList();
        assertEquals(List.of(Instant.parse("2026-03-07T14:00:00Z"), Instant.parse("2026-03-08T13:00:00Z"),
                Instant.parse("2026-03-09T13:00:00Z")), instants);
        assertEquals(Duration.ofHours(23), Duration.between(instants.get(0), instants.get(1)));

        unix.forEach(time -> System.out.printf("Local %s -> UTC %s%n", time, time.toInstant()));
    }

    @Test
    void rejectsUsingTheQuartzExpressionWithTheUnixDialect() {
        assertThrows(IllegalArgumentException.class, () -> WarehouseSchedulePreview.nextExecutions(
                CronType.UNIX, QUARTZ_DAILY, WAREHOUSE_ZONE, REFERENCE, 3));
    }

    @Test
    void rejectsAnUnknownWarehouseTimeZone() {
        assertThrows(ZoneRulesException.class, () -> WarehouseSchedulePreview.nextExecutions(
                CronType.UNIX, UNIX_DAILY, "Warehouse/Nowhere", REFERENCE, 3));
    }
}
