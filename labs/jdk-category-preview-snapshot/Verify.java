import java.util.*;
import java.util.concurrent.atomic.AtomicReference;

public class Verify {
    record Snapshot(long version, Map<String, List<String>> required) {
        List<String> missing(String category, Set<String> supplied) {
            var attributes = required.get(category);
            if (attributes == null) throw new IllegalArgumentException("unknown category");
            return attributes.stream().filter(field -> !supplied.contains(field)).toList();
        }
    }

    static final class Catalog {
        private final AtomicReference<Snapshot> active = new AtomicReference<>();

        synchronized void publish(long version, Map<String, List<String>> draft) {
            var current = active.get();
            if (draft.isEmpty() || (current != null && version <= current.version())) {
                throw new IllegalArgumentException("empty catalog or stale version");
            }
            var frozen = new HashMap<String, List<String>>();
            for (var entry : draft.entrySet()) {
                var fields = List.copyOf(entry.getValue());
                if (entry.getKey().isBlank() || fields.isEmpty()
                        || fields.stream().anyMatch(String::isBlank)
                        || new HashSet<>(fields).size() != fields.size()) {
                    throw new IllegalArgumentException("invalid required fields");
                }
                frozen.put(entry.getKey(), fields);
            }
            active.set(new Snapshot(version, Map.copyOf(frozen)));
        }

        Snapshot snapshot() {
            return Objects.requireNonNull(active.get(), "catalog not loaded");
        }
    }

    static void expect(Object actual, Object expected) {
        if (!Objects.equals(actual, expected)) {
            throw new AssertionError("expected " + expected + ", got " + actual);
        }
    }

    static void reject(Runnable f, Class<? extends RuntimeException> kind) {
        try {
            f.run();
        } catch (RuntimeException e) {
            if (kind.isInstance(e)) return;
            throw e;
        }
        throw new AssertionError("unexpected success");
    }

    public static void main(String[] args) {
        var draftFields = new ArrayList<>(List.of("series", "grade"));
        Map<String, List<String>> draft = new HashMap<>();
        draft.put("graded-card", draftFields);
        var supplied = Set.of("series");
        var outerOnly = new Snapshot(1, Map.copyOf(draft));
        var catalog = new Catalog();
        catalog.publish(1, draft);
        var inFlight = catalog.snapshot();
        expect(outerOnly.missing("graded-card", supplied), List.of("grade"));
        expect(inFlight.missing("graded-card", supplied), List.of("grade"));

        draftFields.set(1, "language");
        expect(outerOnly.missing("graded-card", supplied), List.of("language"));
        expect(inFlight.missing("graded-card", supplied), List.of("grade"));
        expect(catalog.snapshot().version(), 1L);
        reject(() -> inFlight.required().put("sealed-box", List.of("brand")),
               UnsupportedOperationException.class);
        reject(() -> inFlight.required().get("graded-card").clear(),
               UnsupportedOperationException.class);
        System.out.println("unpublished draft changes shallow v1 from grade to language; frozen v1 stays grade");

        draft.put("invalid-category", List.of(" "));
        reject(() -> catalog.publish(2, draft), IllegalArgumentException.class);
        expect(catalog.snapshot(), inFlight);
        draft.remove("invalid-category");
        catalog.publish(2, draft);
        var v2 = catalog.snapshot();
        expect(v2.version(), 2L);
        expect(v2.missing("graded-card", supplied), List.of("language"));
        expect(inFlight.missing("graded-card", supplied), List.of("grade"));
        draftFields.clear();
        draft.clear();
        expect(v2.missing("graded-card", supplied), List.of("language"));
        reject(() -> catalog.publish(1, Map.of("graded-card", List.of("grade"))),
               IllegalArgumentException.class);
        expect(catalog.snapshot(), v2);
        System.out.println("invalid revision rejected; published v2 asks for language, old v1 still asks for grade");
    }
}
