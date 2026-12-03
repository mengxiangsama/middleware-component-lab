package io.github.middlewarelab.packingmetrics;

import io.dropwizard.metrics5.Clock;
import io.dropwizard.metrics5.Histogram;
import io.dropwizard.metrics5.MetricName;
import io.dropwizard.metrics5.MetricRegistry;
import io.dropwizard.metrics5.SlidingTimeWindowArrayReservoir;

import static java.util.concurrent.TimeUnit.SECONDS;

public class PackingMetrics {
    public static final MetricName PACKAGES_PER_BATCH = MetricName.build("packing.packages-per-batch");

    private final Histogram packages;

    public PackingMetrics(MetricRegistry registry, Clock clock) {
        packages = registry.register(PACKAGES_PER_BATCH,
                new Histogram(new SlidingTimeWindowArrayReservoir(5, SECONDS, clock)));
    }

    public void recordPackedBatch(int packageCount) {
        packages.update(packageCount);
    }
}
