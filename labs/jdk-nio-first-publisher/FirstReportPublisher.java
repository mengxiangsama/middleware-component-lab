import java.io.IOException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

class FirstReportPublisher {
    private static final String A = "shipment,freight_cents\nS-101,120\nS-102,080\n";
    private static final String B = "shipment,freight_cents\nS-101,120\nS-102,081\n";

    static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static void waitFor(CountDownLatch latch) throws InterruptedException {
        check(latch.await(3, TimeUnit.SECONDS), "publish barrier timed out");
    }

    static Path stage(Path output, String report) throws IOException {
        var path = Files.createTempFile(output.getParent(), ".shipment-", ".part");
        try {
            Files.writeString(path, report);
            return path;
        } catch (IOException e) {
            Files.deleteIfExists(path);
            throw e;
        }
    }

    static boolean publishIfAbsent(Path prepared, Path output) throws IOException {
        try {
            Files.createLink(output, prepared);
            return true;
        } catch (FileAlreadyExistsException conflict) {
            return false;
        }
    }

    static String digest(Path path) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(Files.readAllBytes(path)));
    }

    static void atomicMoveControl(Path dir) throws Exception {
        var output = dir.resolve("control.csv");
        for (var contents : List.of(A, B)) {
            var prepared = stage(output, contents);
            try {
                Files.move(prepared, output, StandardCopyOption.ATOMIC_MOVE);
                check(Files.readString(output).equals(contents), "unexpected control bytes");
                System.out.println("atomic move succeeded, hash=" + digest(output));
            } catch (FileAlreadyExistsException conflict) {
                check(contents.equals(B) && Files.readString(output).equals(A),
                        "unexpected portable move collision");
                System.out.println("atomic move left existing file on this provider");
            } finally {
                Files.deleteIfExists(prepared);
            }
        }
    }

    record Result(boolean published, String digest) {}

    static Callable<Result> attempt(Path output, String data, CountDownLatch ready, CountDownLatch go) {
        return () -> {
            var prepared = stage(output, data);
            try {
                var hash = digest(prepared);
                ready.countDown();
                waitFor(go);
                return new Result(publishIfAbsent(prepared, output), hash);
            } finally {
                Files.deleteIfExists(prepared);
            }
        };
    }

    static void verifyRace(Path dir) throws Exception {
        var output = dir.resolve("immutable.csv");
        var ready = new CountDownLatch(2);
        var go = new CountDownLatch(1);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var first = pool.submit(attempt(output, A, ready, go));
            var second = pool.submit(attempt(output, B, ready, go));
            try {
                waitFor(ready);
                go.countDown();
                var a = first.get(3, TimeUnit.SECONDS);
                var b = second.get(3, TimeUnit.SECONDS);
                check(a.published() != b.published(), "exactly one producer must publish");
                check(!a.digest().equals(b.digest()), "fixtures must differ");
                var winner = a.published() ? a : b;
                check(digest(output).equals(winner.digest()), "result was overwritten");
                System.out.println("link race: one published, one collision, winner hash verified");
            } finally {
                go.countDown();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("pass a fresh work directory");
        var dir = Path.of(args[0]);
        atomicMoveControl(dir);
        verifyRace(dir);
        try (var entries = Files.list(dir)) {
            check(entries.noneMatch(p -> p.getFileName().toString().endsWith(".part")),
                    "owned staging file left behind");
        }
    }
}
