import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;
import static java.nio.charset.StandardCharsets.UTF_8;
import static java.nio.file.StandardCopyOption.*;

public class Verify {
    record Archive(byte[] bytes, int withoutDirectory) {}

    static void require(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static Archive bundle(String rows, boolean addUnlisted) throws IOException {
        var buffer = new ByteArrayOutputStream();
        try (var zip = new ZipOutputStream(buffer, UTF_8)) {
            entry(zip, "east.csv", rows);
            entry(zip, "west.csv", "tracking,cents\n0008,400\n");
            if (addUnlisted) entry(zip, "other.csv", "unexpected\n");
            int localEntriesEnd = buffer.size();
            zip.finish();
            return new Archive(buffer.toByteArray(), localEntriesEnd);
        }
    }

    static void entry(ZipOutputStream zip, String name, String text) throws IOException {
        zip.putNextEntry(new ZipEntry(name));
        zip.write(text.getBytes(UTF_8));
        zip.closeEntry();
    }

    static void validate(Path candidate, Map<String, String> manifest) throws IOException {
        try (var zip = new ZipFile(candidate.toFile(), UTF_8)) {
            var seen = new HashSet<String>();
            var entries = zip.entries();
            while (entries.hasMoreElements()) {
                var entry = entries.nextElement();
                var expected = manifest.get(entry.getName());
                if (entry.isDirectory() || expected == null || !seen.add(entry.getName())) {
                    throw new ZipException("unexpected or repeated entry: " + entry.getName());
                }
                var content = expected.getBytes(UTF_8);
                try (var input = zip.getInputStream(entry)) {
                    if (!Arrays.equals(content, input.readNBytes(content.length + 1))) {
                        throw new ZipException("unexpected rows: " + entry.getName());
                    }
                }
            }
            if (!seen.equals(manifest.keySet())) throw new ZipException("entry missing");
        }
    }

    static void publish(Path target, byte[] bytes, Map<String, String> manifest) throws IOException {
        var staging = Files.createTempFile(target.getParent(), "candidate-", ".zip");
        try {
            Files.write(staging, bytes);
            validate(staging, manifest);
            Files.move(staging, target, ATOMIC_MOVE, REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(staging);
        }
    }

    static void reject(Path target, byte[] bad, Map<String, String> manifest, byte[] original) throws IOException {
        try {
            publish(target, bad, manifest);
            throw new AssertionError("invalid archive was promoted");
        } catch (ZipException expected) {
            System.out.println("kept old report: " + expected.getMessage());
        }
        require(Arrays.equals(Files.readAllBytes(target), original), "old report changed");
    }

    public static void main(String[] args) throws Exception {
        String east = "tracking,cents\n0007,900\n";
        var manifest = Map.of("east.csv", east, "west.csv", "tracking,cents\n0008,400\n");
        var valid = bundle(east, false);
        var truncated = Arrays.copyOf(valid.bytes(), valid.withoutDirectory());
        var observed = new TreeMap<String, String>();
        try (var stream = new ZipInputStream(new ByteArrayInputStream(truncated), UTF_8)) {
            for (ZipEntry e; (e = stream.getNextEntry()) != null;) {
                observed.put(e.getName(), new String(stream.readAllBytes(), UTF_8));
            }
        }
        require(observed.equals(manifest), "the truncated stream should look complete");
        System.out.println("stream read both CSVs, even though ZIP has no central directory");
        Path directory = Path.of(args[0]);
        var published = directory.resolve("current.zip");
        byte[] old = bundle("tracking,cents\n0007,1200\n", false).bytes();
        Files.write(published, old);
        try {
            reject(published, truncated, manifest, old);
            reject(published, bundle(east, true).bytes(), manifest, old);
            reject(published, bundle("tracking,cents\n0007,800\n", false).bytes(), manifest, old);
            publish(published, valid.bytes(), manifest);
            require(Arrays.equals(Files.readAllBytes(published), valid.bytes()), "new archive mismatch");
            validate(published, manifest);
            System.out.println("promoted verified archive: east 900 cents / west 400 cents");
        } finally {
            Files.deleteIfExists(published);
        }
    }
}
