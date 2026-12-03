package io.github.middlewarelab.micrometertags;

import io.micrometer.core.instrument.config.MeterFilter;
import io.micrometer.prometheusmetrics.PrometheusConfig;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class WarehouseTagBudgetTest {
    private static final String COMPLETED = "shipment.completed";
    private static final String HEALTH_CHECKS = "shipment.health.checks";
    private static final String WAREHOUSE = "warehouse";

    @Test
    void rejectsAFourthWarehouseWithoutBlockingExistingOrUnrelatedMeters() {
        var registry = new PrometheusMeterRegistry(PrometheusConfig.DEFAULT);
        try {
            registry.config().meterFilter(MeterFilter.maximumAllowableTags(
                    COMPLETED, WAREHOUSE, 3, MeterFilter.deny()));

            registry.counter(COMPLETED, WAREHOUSE, "east").increment();
            registry.counter(COMPLETED, WAREHOUSE, "west").increment(2);
            registry.counter(COMPLETED, WAREHOUSE, "north").increment(3);

            var rejected = registry.counter(COMPLETED, WAREHOUSE, "unexpected");
            rejected.increment(7);
            assertEquals(0.0, rejected.count(), "a denied meter must discard increments");
            assertNull(registry.find(COMPLETED).tag(WAREHOUSE, "unexpected").counter());

            registry.counter(COMPLETED, WAREHOUSE, "east").increment(4);
            registry.counter(HEALTH_CHECKS, WAREHOUSE, "unexpected").increment();

            String exported = registry.scrape();
            assertEquals(List.of(
                    "shipment_completed_total{warehouse=\"east\"} 5.0",
                    "shipment_completed_total{warehouse=\"north\"} 3.0",
                    "shipment_completed_total{warehouse=\"west\"} 2.0"
            ), samples(exported, "shipment_completed_total"));
            assertEquals(List.of("shipment_health_checks_total{warehouse=\"unexpected\"} 1.0"),
                    samples(exported, "shipment_health_checks_total"));

            System.out.print(exported);
        } finally {
            registry.close();
        }
    }

    private static List<String> samples(String scrape, String family) {
        return scrape.lines().filter(line -> line.startsWith(family + "{")).sorted().toList();
    }
}
