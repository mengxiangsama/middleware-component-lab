import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;

import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;
import static java.nio.file.StandardOpenOption.WRITE;

/** One writer per config. The only recovery source is the named, committed file. */
final class PromotionCheckpoint {
    enum Stage { FORCED, MOVED }
    interface Hook { void reached(Stage point) throws IOException; }

    private static final int LIMIT = 65_536;
    private final Path current;
    private final String header;
    private final Hook hook;

    PromotionCheckpoint(Path current, String scope) {
        this(current, scope, point -> {});
    }

    PromotionCheckpoint(Path current, String scope, Hook hook) {
        if (scope.isBlank() || scope.contains("\n")) throw new IllegalArgumentException("bad scope");
        this.current = current.toAbsolutePath();
        this.header = "promotion-v1 " + scope + "\n";
        this.hook = hook;
    }

    static final class InUse extends IOException {}

    // Lock a separate file: replacing the data file changes its identity.
    // One owner per JVM, held from before recovery until the subscriber stops.
    record Writer(FileChannel channel, FileLock lock) implements AutoCloseable {
        @Override public void close() throws IOException {
            channel.close(); // Also releases the lock.
        }
    }

    Writer claim() throws IOException {
        Path guard = current.resolveSibling(current.getFileName() + ".lock");
        FileChannel channel = FileChannel.open(guard, java.nio.file.StandardOpenOption.CREATE, WRITE);
        try {
            FileLock lock = channel.tryLock();
            if (lock == null) throw new InUse();
            return new Writer(channel, lock);
        } catch (IOException | RuntimeException e) {
            channel.close();
            throw e;
        }
    }

    private static byte[] digest(byte[] payload) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(payload);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    String read() throws IOException {
        byte[] bytes;
        try (var in = Files.newInputStream(current)) {
            bytes = in.readNBytes(LIMIT + 1);
        }
        if (bytes.length <= 32 || bytes.length > LIMIT) throw new IOException("bad snapshot length");
        byte[] payload = Arrays.copyOfRange(bytes, 32, bytes.length);
        if (!MessageDigest.isEqual(Arrays.copyOf(bytes, 32), digest(payload))) {
            throw new IOException("bad snapshot digest");
        }
        String record = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(payload)).toString();
        if (!record.startsWith(header)) throw new IOException("wrong config scope");
        return record.substring(header.length()); // Contains the original revision line and both templates.
    }

    void save(String validatedBody) throws IOException {
        String record = header + validatedBody;
        byte[] payload = record.getBytes(StandardCharsets.UTF_8);
        if (payload.length > LIMIT - 32 || !record.equals(new String(payload, StandardCharsets.UTF_8))) {
            throw new IOException("not a bounded UTF-8 snapshot");
        }
        ByteBuffer bytes = ByteBuffer.allocate(32 + payload.length).put(digest(payload)).put(payload).flip();
        Path temp = Files.createTempFile(current.getParent(), "promotion-", ".pending");
        try {
            try (var channel = FileChannel.open(temp, WRITE)) {
                while (bytes.hasRemaining()) channel.write(bytes);
                channel.force(true);
            }
            hook.reached(Stage.FORCED);
            Files.move(temp, current, ATOMIC_MOVE); // No delete-and-copy fallback.
            hook.reached(Stage.MOVED);
        } finally {
            Files.deleteIfExists(temp);
        }
    }
}
