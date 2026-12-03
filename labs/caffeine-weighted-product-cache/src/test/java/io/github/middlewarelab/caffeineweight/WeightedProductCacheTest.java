package io.github.middlewarelab.caffeineweight;

import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.RemovalCause;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class WeightedProductCacheTest {
    private static final int KIB = 1024;
    private static final long BYTE_BUDGET = 8L * KIB;

    @Test
    void reweighsAnImmutableReplacementAndEvictsWhenThePayloadBudgetIsExceeded() {
        var removals = new ArrayList<Removal>();
        Cache<String, ProductSnapshot> cache = Caffeine.newBuilder()
                .maximumWeight(BYTE_BUDGET)
                .weigher((String sku, ProductSnapshot snapshot) -> snapshot.utf8Bytes())
                .executor(Runnable::run)
                .removalListener((String sku, ProductSnapshot snapshot, RemovalCause cause) ->
                        removals.add(new Removal(sku, snapshot.utf8Bytes(), cause)))
                .build();
        var eviction = cache.policy().eviction().orElseThrow();
        assertTrue(eviction.isWeighted());
        assertEquals(BYTE_BUDGET, eviction.getMaximum());

        var original = new ProductSnapshot("a".repeat(KIB));
        var other = new ProductSnapshot("品".repeat(KIB));
        cache.put("sku-a", original);
        cache.put("sku-b", other);
        long initialWeight = weightAfterMaintenance(cache);
        assertEquals(4L * KIB, initialWeight);
        assertEquals(KIB, eviction.weightOf("sku-a").orElseThrow());
        assertEquals(3 * KIB, eviction.weightOf("sku-b").orElseThrow());
        assertTrue(removals.isEmpty());

        var replacement = new ProductSnapshot("新".repeat(KIB));
        cache.put("sku-a", replacement);
        long replacedWeight = weightAfterMaintenance(cache);
        assertEquals(6L * KIB, replacedWeight);
        assertEquals(3 * KIB, eviction.weightOf("sku-a").orElseThrow());
        assertEquals(KIB, original.utf8Bytes());
        assertEquals(replacement, cache.getIfPresent("sku-a"));
        assertEquals(List.of(new Removal("sku-a", KIB, RemovalCause.REPLACED)), removals);

        var candidate = new ProductSnapshot("c".repeat(4 * KIB));
        cache.put("sku-c", candidate);
        long retainedWeight = weightAfterMaintenance(cache);
        var sizeRemovals = removals.stream().filter(removal -> removal.cause() == RemovalCause.SIZE).toList();
        assertFalse(sizeRemovals.isEmpty(), "exceeding the weight budget must cause a SIZE removal");
        assertTrue(retainedWeight <= BYTE_BUDGET, "maintenance must bring weight within budget");
        assertEquals(cache.asMap().values().stream().mapToLong(ProductSnapshot::utf8Bytes).sum(), retainedWeight);
        assertEquals(replacedWeight + candidate.utf8Bytes(),
                retainedWeight + sizeRemovals.stream().mapToLong(Removal::bytes).sum());

        System.out.printf("UTF-8 weightedSize: initial=%d, after replacement=%d, after maintenance=%d, budget=%d bytes%n",
                initialWeight, replacedWeight, retainedWeight, BYTE_BUDGET);
        System.out.printf("SIZE removals: %s%n", sizeRemovals);
    }

    private static long weightAfterMaintenance(Cache<String, ProductSnapshot> cache) {
        cache.cleanUp();
        return cache.policy().eviction().orElseThrow().weightedSize().orElseThrow();
    }

    private record ProductSnapshot(String payload) {
        int utf8Bytes() {
            return payload.getBytes(UTF_8).length;
        }
    }

    private record Removal(String sku, int bytes, RemovalCause cause) { }
}
