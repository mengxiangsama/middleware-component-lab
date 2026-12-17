import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.Set;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.store.NativeFSLockFactory;

import static java.nio.file.LinkOption.NOFOLLOW_LINKS;
import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;

/** Local cooperating publishers, immutable candidates, stable authority during publish/startup. */
record CatalogRelease(long number, long revision, TitleCatalog.Rules rules, String directory) {
    CatalogRelease {
        if (number < 1 || revision < 1 || !directory.matches("candidate-[a-zA-Z0-9_-]+"))
            throw new IllegalArgumentException("invalid release");
    }

    String encode() {
        return number + " " + revision + " " + rules.name() + " " + directory + "\n";
    }

    static CatalogRelease read(Path file) throws IOException {
        String line = Files.readString(file);
        String[] fields = line.split(" ", -1);
        if (fields.length != 4 || !line.endsWith("\n"))
            throw new IllegalArgumentException("invalid release");
        var result = new CatalogRelease(Long.parseLong(fields[0]), Long.parseLong(fields[1]),
                TitleCatalog.Rules.valueOf(fields[2]), fields[3].stripTrailing());
        if (!line.equals(result.encode())) throw new IllegalArgumentException("invalid release");
        return result;
    }

    static CatalogRelease current(Path root) throws IOException {
        return read(root.resolve("CURRENT"));
    }

    // Startup does not use directory timestamps, outstanding requests or staged files.
    static TitleCatalog.View recover(Path root, TitleCatalog.Snapshot source,
                                     Map<String, Set<String>> probes) throws IOException {
        return current(root).verified(root, source, probes);
    }

    private TitleCatalog.View verified(Path root, TitleCatalog.Snapshot source,
                                       Map<String, Set<String>> probes) throws IOException {
        if (revision != source.revision()) throw new IllegalStateException("obsolete source");
        var path = root.resolve(directory);
        if (!Files.isDirectory(path, NOFOLLOW_LINKS)) throw new IOException("missing index");
        var view = TitleCatalog.View.open(path, new TitleCatalog.Plan(number, source, rules));
        try {
            view.validate(probes);
            return view;
        } catch (Throwable failure) {
            view.close();
            throw failure;
        }
    }

    // The staged file is private to the publisher. Interrupting this step cannot select it.
    Path prepare(Path root, TitleCatalog.Snapshot source, Map<String, Set<String>> probes)
            throws IOException {
        try (var checked = verified(root, source, probes)) {
            var staged = Files.createTempFile(root, "pending-", ".txt");
            return Files.writeString(staged, encode());
        }
    }

    // All writers share the same persistent lock file, including initial deployment.
    void initialize(Path root, TitleCatalog.Snapshot source, Map<String, Set<String>> probes)
            throws IOException {
        activate(root, () -> source, probes, true);
    }

    // Only use this overload for a snapshot already frozen by the caller.
    boolean publish(Path root, TitleCatalog.Snapshot source, Map<String, Set<String>> probes)
            throws IOException {
        return publish(root, () -> source, probes);
    }

    @FunctionalInterface
    interface Source {
        TitleCatalog.Snapshot latest() throws IOException;
    }

    // Reload the authoritative input after acquiring the lock. Its owner must
    // keep it stable through the pointer change; the file lock covers writers only.
    boolean publish(Path root, Source source, Map<String, Set<String>> probes) throws IOException {
        return activate(root, source, probes, false);
    }

    private boolean activate(Path root, Source source, Map<String, Set<String>> probes,
                             boolean initial) throws IOException {
        Path target = root.resolve("CURRENT");
        try (var dir = FSDirectory.open(root, NativeFSLockFactory.INSTANCE);
             var lock = dir.obtainLock("publish.lock")) {
            if (initial) {
                if (number != 1 || !Files.notExists(target, NOFOLLOW_LINKS))
                    throw new IllegalStateException("not a new catalog");
            } else {
                var live = current(root);
                if (equals(live)) {
                    // Recheck both the approved source and the actual index on replay.
                    try (var checked = verified(root, source.latest(), probes)) {
                        lock.ensureValid();
                        return false;
                    }
                }
                if (number != Math.incrementExact(live.number) || revision < live.revision)
                    throw new IllegalStateException("out of order");
            }

            var staged = prepare(root, source.latest(), probes);
            try {
                if (!equals(read(staged))) throw new IllegalStateException("different request");
                lock.ensureValid();
                Files.move(staged, target, ATOMIC_MOVE);
                return true;
            } finally {
                Files.deleteIfExists(staged);
            }
        }
    }
}
