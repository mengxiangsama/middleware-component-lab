import java.io.IOException;
import java.nio.file.*;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.function.LongSupplier;
import org.apache.lucene.index.IndexCommit;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.store.NativeFSLockFactory;

import static java.nio.file.LinkOption.NOFOLLOW_LINKS;

/** One service-owned local root. Every process uses this API, including the reaper. */
final class RetainedCatalog {
    // A trusted publication record, never built from query parameters.
    record Edition(UUID id, SavedPages.View view, long cutoff, List<String> files) {
        Edition { files = files.stream().sorted().toList(); }
        String manifest() {
            return id + "\n" + view.folder() + "\n" + view.commit() + "\n"
                    + cutoff + "\n" + String.join("\n", files) + "\n";
        }
    }

    enum Result { KEEP, RETIRED, PURGED, ABSENT }
    private final Path root;
    private final LongSupplier clock;

    RetainedCatalog(Path privateRoot, LongSupplier epochMillis) {
        root = privateRoot;
        clock = epochMillis;
    }

    Path active(UUID id) { return root.resolve("active-" + id); }
    Path retired(UUID id) { return root.resolve("retired-" + id); }

    private interface Task<T> { T run() throws IOException; }

    private <T> T locked(UUID id, Task<T> task) throws IOException {
        // Bounded set of persistent lock files outside both movable directories.
        String name = "catalog-" + (id.hashCode() & 63) + ".lock";
        try (var dir = FSDirectory.open(root, NativeFSLockFactory.INSTANCE);
             var guard = dir.obtainLock(name)) {
            return task.run();
        }
    }

    // Caller pins the commit through publication, then saves the returned edition.
    Edition publish(IndexCommit pinned, long cutoff) throws IOException {
        UUID id = UUID.randomUUID();
        Path staged = Files.createTempDirectory(root, ".publishing-");
        var view = new SavedPages(staged, clock).publish(pinned);
        var edition = new Edition(id, view, cutoff, List.copyOf(pinned.getFileNames()));
        Files.writeString(staged.resolve("manifest"), edition.manifest(), StandardOpenOption.CREATE_NEW);
        return locked(id, () -> {
            if (clock.getAsLong() >= cutoff) throw new IOException("expired");
            if (!Files.notExists(active(id), NOFOLLOW_LINKS) || !Files.notExists(retired(id), NOFOLLOW_LINKS))
                throw new IOException("edition collision");
            Files.move(staged, active(id), StandardCopyOption.ATOMIC_MOVE);
            return edition;
        });
    }

    private static void verify(Path path, Edition e) throws IOException {
        Path marker = path.resolve("manifest");
        if (!Files.isDirectory(path, NOFOLLOW_LINKS) || !Files.isRegularFile(marker, NOFOLLOW_LINKS)
                || !Files.readString(marker).equals(e.manifest()))
            throw new IOException("edition mismatch");
    }

    private SavedPages open(Edition e) throws IOException {
        Path path = active(e.id());
        if (!Files.notExists(retired(e.id()), NOFOLLOW_LINKS) || Files.notExists(path, NOFOLLOW_LINKS))
            throw new IOException("unavailable");
        verify(path, e);
        if (!Files.isDirectory(path.resolve("view-" + e.view().folder()), NOFOLLOW_LINKS))
            throw new IOException("missing snapshot");
        return new SavedPages(path, clock);
    }

    SavedPages.Page first(Edition e, SavedPages.Scope scope, long sessionEnd) throws IOException {
        return locked(e.id(), () -> open(e).first(e.view(), scope, Math.min(sessionEnd, e.cutoff())));
    }

    SavedPages.Page resume(Edition e, SavedPages.Handle handle, SavedPages.Scope scope) throws IOException {
        return locked(e.id(), () -> open(e).resume(handle, scope));
    }

    // One call detaches the edition. A later call can safely resume an interrupted purge.
    Result collect(Edition e) throws IOException {
        return locked(e.id(), () -> {
            Path live = active(e.id()), old = retired(e.id());
            if (!Files.notExists(live, NOFOLLOW_LINKS)) {
                if (!Files.notExists(old, NOFOLLOW_LINKS)) throw new IOException("two directories");
                verify(live, e);
                if (clock.getAsLong() < e.cutoff()) return Result.KEEP;
                Files.move(live, old, StandardCopyOption.ATOMIC_MOVE);
                return Result.RETIRED;
            }
            if (Files.notExists(old, NOFOLLOW_LINKS)) return Result.ABSENT;
            if (clock.getAsLong() < e.cutoff()) throw new IOException("clock before cutoff");
            purge(old, e);
            return Result.PURGED;
        });
    }

    private static List<Path> children(Path dir) throws IOException {
        if (!Files.isDirectory(dir, NOFOLLOW_LINKS)) throw new IOException("unexpected directory");
        try (var entries = Files.list(dir)) { return entries.toList(); }
    }

    // Inspect all entries first. Never follow links or recurse into an unknown tree.
    private static void purge(Path old, Edition e) throws IOException {
        var entries = children(old);
        if (entries.isEmpty()) {
            Files.delete(old); // Interrupted after deleting the marker.
            return;
        }
        verify(old, e);
        Path marker = old.resolve("manifest"), view = old.resolve("view-" + e.view().folder());
        var allowed = Set.copyOf(e.files());
        var files = new ArrayList<Path>();
        for (Path path : entries) {
            if (path.equals(marker)) continue;
            if (path.equals(view)) {
                for (Path index : children(view)) {
                    if (!Files.isRegularFile(index, NOFOLLOW_LINKS)
                            || !allowed.contains(index.getFileName().toString()))
                        throw new IOException("unexpected index file");
                    files.add(index);
                }
            } else {
                String name = path.getFileName().toString();
                if (!Files.isRegularFile(path, NOFOLLOW_LINKS)
                        || !name.matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}-[0-9]+\\.page"))
                    throw new IOException("unexpected file");
                files.add(path);
            }
        }
        for (Path file : files) Files.delete(file);
        Files.deleteIfExists(view);
        Files.delete(marker);
        Files.delete(old);
    }
}
