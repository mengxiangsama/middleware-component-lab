import java.nio.channels.FileChannel;
import java.nio.channels.OverlappingFileLockException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;

class Verify {
    static final String REPORT = "tracking,units\n000021,2\n000042,5\n";

    static void check(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }

    static void child(Path dir) throws Exception {
        try (var channel = FileChannel.open(dir.resolve("run.lock"), StandardOpenOption.WRITE);
             var lock = channel.tryLock()) {
            if (lock == null) {
                System.out.println("BUSY_OTHER_JVM");
                return;
            }
            Files.writeString(dir.resolve("report.csv"), REPORT, StandardOpenOption.CREATE_NEW);
            System.out.println("PUBLISHED_7");
        }
    }

    static String inFreshJvm(Path dir) throws Exception {
        var launcher = Path.of(System.getProperty("java.home"), "bin", "java").toString();
        var source = Path.of("labs/jdk-filelock-shipment-report/Verify.java").toAbsolutePath().toString();
        var process = new ProcessBuilder(launcher, source, "child", dir.toString()).redirectErrorStream(true).start();
        if (!process.waitFor(10, TimeUnit.SECONDS)) {
            process.destroyForcibly().waitFor(2, TimeUnit.SECONDS);
            throw new AssertionError("child JVM timed out");
        }
        var output = new String(process.getInputStream().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8).strip();
        check(process.exitValue() == 0, output);
        return output;
    }

    static void verifyChannelLifetime(Path parent) throws Exception {
        if (!System.getProperty("os.name").equals("Linux")) {
            System.out.println("SKIP Linux-only second-channel behavior");
            return;
        }
        var dir = Files.createDirectory(parent.resolve("channel-lifetime"));
        var lockPath = Files.createFile(dir.resolve("run.lock"));
        var progress = dir.resolve("progress.txt");
        var report = dir.resolve("report.csv");
        try {
            // Control: the owner alone opens the lock file; other IO uses another file.
            try (var owner = FileChannel.open(lockPath, StandardOpenOption.WRITE);
                 var held = owner.tryLock()) {
                check(held != null, "control lock unavailable");
                Files.writeString(progress, "owner still generating report");
                var checkBeforeRelease = inFreshJvm(dir);
                check(checkBeforeRelease.equals("BUSY_OTHER_JVM") && !Files.exists(report),
                        checkBeforeRelease);
            }
            var control = inFreshJvm(dir);
            check(control.equals("PUBLISHED_7") && Files.readString(report).equals(REPORT), control);
            Files.delete(report);
            System.out.println("PASS one channel: child busy until release; then exactly one report");

            // Negative control: keep the original file, lock object and channel.
            try (var owner = FileChannel.open(lockPath, StandardOpenOption.WRITE);
                 var held = owner.tryLock()) {
                check(held != null, "negative control lock unavailable");
                var before = inFreshJvm(dir);
                check(before.equals("BUSY_OTHER_JVM") && !Files.exists(report), before);
                try (var diagnostic = FileChannel.open(lockPath, StandardOpenOption.READ)) {
                    check(diagnostic.size() == 0, "unexpected lock file data");
                }
                check(owner.isOpen(), "owner channel closed unexpectedly");
                boolean javaValid = held.isValid();
                var early = inFreshJvm(dir);
                check(early.equals("PUBLISHED_7") && Files.readString(report).equals(REPORT), early);
                System.out.println("PASS diagnostic channel close: child published early, owner open, isValid="
                        + javaValid);
            }
        } finally {
            Files.deleteIfExists(report);
            Files.deleteIfExists(progress);
            Files.deleteIfExists(lockPath);
            Files.delete(dir);
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 2 && args[0].equals("child")) {
            child(Path.of(args[1]));
            return;
        }
        var dir = Files.createTempDirectory("jdk-filelock-shipment-");
        var lockFile = dir.resolve("run.lock");
        var report = dir.resolve("report.csv");
        var guard = new ReentrantLock();
        try {
            Files.createFile(lockFile);
            try (var executor = Executors.newSingleThreadExecutor()) {
                guard.lock();
                try (var channel = FileChannel.open(lockFile, StandardOpenOption.WRITE);
                     var lock = channel.tryLock()) {
                    check(lock != null, "initial lock missing");
                    var same = executor.submit(() -> {
                        try (var impossible = channel.tryLock()) {
                            return "unexpected " + impossible;
                        } catch (OverlappingFileLockException expected) {
                            return "OVERLAP_SAME_JVM";
                        }
                    }).get(3, TimeUnit.SECONDS);
                    check(same.equals("OVERLAP_SAME_JVM"), same);
                    System.out.println(same);
                    var guarded = executor.submit(() -> {
                        if (!guard.tryLock()) return "BUSY_LOCAL_THREAD";
                        try { return "unexpected JVM gate"; }
                        finally { guard.unlock(); }
                    }).get(3, TimeUnit.SECONDS);
                    check(guarded.equals("BUSY_LOCAL_THREAD"), guarded);
                    System.out.println(guarded);
                    var busy = inFreshJvm(dir);
                    check(busy.equals("BUSY_OTHER_JVM") && !Files.exists(report), busy);
                    System.out.println(busy + " report absent");
                } finally {
                    guard.unlock();
                }
            }
            var ready = inFreshJvm(dir);
            check(ready.equals("PUBLISHED_7") && Files.readString(report).equals(REPORT), ready);
            System.out.println(ready + " report rows and leading zeros match");
            verifyChannelLifetime(dir);
        } finally {
            Files.deleteIfExists(report);
            Files.deleteIfExists(lockFile);
            Files.delete(dir);
        }
    }
}
