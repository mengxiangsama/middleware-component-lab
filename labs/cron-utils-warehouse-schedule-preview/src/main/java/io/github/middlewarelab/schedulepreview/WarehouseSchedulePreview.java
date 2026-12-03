package io.github.middlewarelab.schedulepreview;

import com.cronutils.model.CronType;
import com.cronutils.model.definition.CronDefinitionBuilder;
import com.cronutils.model.time.ExecutionTime;
import com.cronutils.parser.CronParser;

import java.time.Instant;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.List;

public final class WarehouseSchedulePreview {
    private WarehouseSchedulePreview() {
    }

    public static List<ZonedDateTime> nextExecutions(CronType dialect, String expression, String zoneId,
                                                     Instant afterExclusive, int count) {
        if (count < 0) {
            throw new IllegalArgumentException("Preview count must be nonnegative");
        }
        var definition = CronDefinitionBuilder.instanceDefinitionFor(dialect);
        var cron = new CronParser(definition).parse(expression).validate();
        var execution = ExecutionTime.forCron(cron);
        ZonedDateTime cursor = afterExclusive.atZone(ZoneId.of(zoneId));

        var preview = new ArrayList<ZonedDateTime>();
        for (int index = 0; index < count; index++) {
            var next = execution.nextExecution(cursor);
            if (next.isEmpty()) {
                break;
            }
            cursor = next.get();
            preview.add(cursor);
        }
        return List.copyOf(preview);
    }
}
