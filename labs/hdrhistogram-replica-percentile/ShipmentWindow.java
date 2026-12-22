import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import org.HdrHistogram.Histogram;

/** One shipment channel, one UTC epoch minute, one fixed roster of process generations. */
final class ShipmentWindow {
    static final long LIMIT_US = 250_000;
    private static final long MAX_US = 60_000_000;
    private static Histogram distribution() {
        return new Histogram(1, MAX_US, 3);
    }

    // Only this sampler can create a report. Retain the sealed bytes for exact retries.
    static final class Batch {
        private final long minute;
        private final String source;
        private final byte[] compressed;
        private final long within;

        private Batch(long minute, String source, Histogram data, long within) {
            this.minute = minute;
            this.source = source;
            this.compressed = Verify.send(data);
            this.within = within;
        }

        private boolean sameData(Batch other) {
            return within == other.within && Arrays.equals(compressed, other.compressed);
        }
    }

    static final class Sampler {
        private final long minute;
        private final String source;
        private final Histogram data = distribution();
        private long within;
        private Batch sealed;
        private boolean invalid;

        Sampler(long minute, String source) {
            this.minute = minute;
            this.source = source;
        }

        synchronized void recordNanos(long nanos) {
            if (sealed != null) throw new IllegalStateException("sealed minute");
            if (nanos < 0 || nanos > MAX_US * 1000) {
                invalid = true; // Dropping a long attempt could turn a miss into a pass.
                throw new IllegalArgumentException("duration");
            }
            data.recordValue((nanos + 999) / 1000);
            if (nanos <= LIMIT_US * 1000) within++;
        }

        synchronized Batch seal() {
            if (invalid) throw new IllegalStateException("rebuild invalid minute");
            if (sealed == null) sealed = new Batch(minute, source, data, within);
            return sealed;
        }
    }

    enum Status { MISSING, CONFLICT, NO_TRAFFIC, MET, MISSED }
    record Result(Status status, long within, long total, long p95Us, long bucketEstimate) {}

    private final long minute;
    private final Set<String> roster;
    private final Map<String, Batch> received = new HashMap<>();
    private final Histogram merged = distribution();
    private long within;
    private boolean conflict;

    ShipmentWindow(long minute, Set<String> roster) {
        if (roster.isEmpty()) throw new IllegalArgumentException("empty roster");
        this.minute = minute;
        this.roster = Set.copyOf(roster);
    }

    synchronized void accept(Batch batch) throws Exception {
        if (minute != batch.minute || !roster.contains(batch.source))
            throw new IllegalArgumentException("wrong minute or source");
        Batch prior = received.get(batch.source);
        if (prior != null) {
            if (!prior.sameData(batch)) conflict = true;
            return;
        }
        merged.add(Verify.receive(batch.compressed));
        within += batch.within;
        received.put(batch.source, batch);
    }

    synchronized Result result() {
        if (conflict) return new Result(Status.CONFLICT, 0, 0, 0, 0);
        if (received.size() != roster.size()) return new Result(Status.MISSING, 0, 0, 0, 0);
        long total = merged.getTotalCount();
        if (total == 0) return new Result(Status.NO_TRAFFIC, 0, 0, 0, 0);
        // At most floor(total / 20) misses. Never decide from a rounded percentage or P95.
        Status status = total - within <= total / 20 ? Status.MET : Status.MISSED;
        return new Result(status, within, total, merged.getValueAtPercentile(95),
                merged.getCountBetweenValues(0, LIMIT_US)); // diagnostic control only
    }
}
