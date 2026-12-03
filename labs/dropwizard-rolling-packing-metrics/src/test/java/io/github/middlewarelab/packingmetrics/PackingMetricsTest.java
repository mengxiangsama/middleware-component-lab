package io.github.middlewarelab.packingmetrics;

import io.dropwizard.metrics5.Clock;
import io.dropwizard.metrics5.Histogram;
import io.dropwizard.metrics5.MetricRegistry;
import org.junit.jupiter.api.Test;

import java.util.Arrays;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

class PackingMetricsTest {
    @Test
    void recentSampleDistributionMovesButTheTotalBatchCountKeepsGrowing() {
        var clock = new ManualClock();
        var registry = new MetricRegistry();
        var metrics = new PackingMetrics(registry, clock);
        var histogram = registry.getHistograms().get(PackingMetrics.PACKAGES_PER_BATCH);
        assertNotNull(histogram);

        metrics.recordPackedBatch(60);
        metrics.recordPackedBatch(90);
        clock.advanceSeconds(3);
        metrics.recordPackedBatch(10);
        metrics.recordPackedBatch(20);
        expectSnapshot(histogram, 3, 4, new long[]{10, 20, 60, 90}, 40.0);

        clock.advanceSeconds(3);
        expectSnapshot(histogram, 6, 4, new long[]{10, 20}, 15.0);

        clock.advanceSeconds(3);
        var empty = histogram.getSnapshot();
        assertEquals(0, empty.size());
        assertEquals(4, histogram.getCount());
        System.out.printf("t=9s before new batch, samples=%d, lifetime batches=%d%n",
                empty.size(), histogram.getCount());

        metrics.recordPackedBatch(30);
        expectSnapshot(histogram, 9, 5, new long[]{30}, 30.0);
    }

    private static void expectSnapshot(Histogram histogram, int seconds, long count,
                                       long[] values, double median) {
        var snapshot = histogram.getSnapshot();
        assertArrayEquals(values, snapshot.getValues());
        assertEquals(median, snapshot.getMedian());
        assertEquals(count, histogram.getCount());
        System.out.printf("t=%ds, samples=%s, median=%.1f, lifetime batches=%d%n",
                seconds, Arrays.toString(snapshot.getValues()), snapshot.getMedian(), histogram.getCount());
    }

    private static class ManualClock extends Clock {
        private long tick = SECONDS.toNanos(100);

        @Override
        public long getTick() {
            return tick;
        }

        void advanceSeconds(long seconds) {
            tick += SECONDS.toNanos(seconds);
        }
    }
}
