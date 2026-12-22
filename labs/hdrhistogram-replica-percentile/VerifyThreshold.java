import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.HdrHistogram.Histogram;

class VerifyThreshold {
    static final long MINUTE = 30_000_000L;
    static final Set<String> ROSTER = Set.of("west-7", "east-4");

    static void require(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    static ShipmentWindow.Sampler sampler(String id) {
        return new ShipmentWindow.Sampler(MINUTE, id);
    }

    static ShipmentWindow.Batch east(long edgeNanos) {
        var s = sampler("east-4");
        s.recordNanos(edgeNanos);
        for (int i = 0; i < 5; i++) s.recordNanos(500_000_000);
        return s.seal();
    }

    static void status(ShipmentWindow w, ShipmentWindow.Status expected) {
        var result = w.result();
        require(result.status() == expected, result.toString());
        if (expected != ShipmentWindow.Status.MET && expected != ShipmentWindow.Status.MISSED)
            Verify.eq(result.total(), 0);
    }

    interface Action { void run() throws Exception; }
    static void rejects(Action action) throws Exception {
        try {
            action.run();
            throw new AssertionError("expected rejection");
        } catch (IllegalArgumentException expected) {
            // Input rejected. Check the collector or sampler state separately.
        }
    }

    static void cannotSeal(long badDuration) throws Exception {
        var s = sampler("west-7");
        s.recordNanos(10_000_000);
        rejects(() -> s.recordNanos(badDuration));
        try {
            s.seal();
            throw new AssertionError("published a partial minute");
        } catch (IllegalStateException expected) { }
    }

    public static void main(String[] args) throws Exception {
        var control = new Histogram(1, 60_000_000, 3);
        require(control.valuesAreEquivalent(250_000, 250_001), "same bucket");
        Verify.eq(control.lowestEquivalentValue(250_000), 249_984);
        Verify.eq(control.highestEquivalentValue(250_000), 250_111);
        var west = sampler("west-7");
        for (int i = 0; i < 93; i++) west.recordNanos(10_000_000);
        west.recordNanos(250_000_000);
        var fast = west.seal();
        require(fast == west.seal(), "seal must be stable");
        try {
            west.recordNanos(100);
            throw new AssertionError("reopened sealed minute");
        } catch (IllegalStateException expected) { }

        var w = new ShipmentWindow(MINUTE, ROSTER);
        rejects(() -> w.accept(new ShipmentWindow.Sampler(MINUTE - 1, "east-4").seal()));
        rejects(() -> w.accept(sampler("east-3").seal()));
        var start = new CountDownLatch(1);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var a = pool.submit(() -> { start.await(); w.accept(fast); return null; });
            var b = pool.submit(() -> { start.await(); w.accept(fast); return null; });
            start.countDown();
            a.get();
            b.get();
        }
        status(w, ShipmentWindow.Status.MISSING);
        var slow = east(250_001_000);
        w.accept(slow);
        w.accept(slow);
        status(w, ShipmentWindow.Status.MISSED);
        var miss = w.result();
        Verify.eq(miss.total(), 100);
        Verify.eq(miss.within(), 94);
        Verify.eq(miss.bucketEstimate(), 95);
        Verify.eq(miss.p95Us(), 250_111);
        System.out.println("duplicate west -> MISSING, late east -> " + miss);

        // Identical histogram counts, different raw threshold count. This must freeze the result.
        var corrected = east(250_000_000);
        w.accept(corrected);
        w.accept(slow);
        status(w, ShipmentWindow.Status.CONFLICT);
        var rebuilt = new ShipmentWindow(MINUTE, ROSTER);
        rebuilt.accept(corrected);
        rebuilt.accept(fast);
        status(rebuilt, ShipmentWindow.Status.MET);
        var met = rebuilt.result();
        Verify.eq(met.within(), 95);
        Verify.eq(met.total(), 100);
        Verify.eq(met.p95Us(), miss.p95Us());
        Verify.eq(met.bucketEstimate(), miss.bucketEstimate());
        System.out.println("conflicting east -> CONFLICT, trusted replay -> " + met);

        // Even a previously met target must be withdrawn on a changed distribution.
        rebuilt.accept(east(10_000_000));
        status(rebuilt, ShipmentWindow.Status.CONFLICT);

        var empty = new ShipmentWindow(MINUTE, ROSTER);
        empty.accept(sampler("west-7").seal());
        status(empty, ShipmentWindow.Status.MISSING);
        empty.accept(sampler("east-4").seal());
        status(empty, ShipmentWindow.Status.NO_TRAFFIC);
        var edge = sampler("east-4");
        cannotSeal(-1);
        cannotSeal(60_000_000_001L);
        for (int i = 0; i < 18; i++) edge.recordNanos(0);
        edge.recordNanos(250_000_001);
        var small = new ShipmentWindow(MINUTE, ROSTER);
        small.accept(sampler("west-7").seal());
        small.accept(edge.seal());
        status(small, ShipmentWindow.Status.MISSED);
        Verify.eq(small.result().within(), 18);
        Verify.eq(small.result().total(), 19);
        System.out.println("MET withdrawn, NO_TRAFFIC, sealed, invalid minute blocked, wrong generation/minute, +1 ns 18/19 MISSED OK");
    }
}
