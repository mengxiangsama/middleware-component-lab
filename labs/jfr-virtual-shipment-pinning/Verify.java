import java.nio.file.Files;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.locks.ReentrantLock;
import jdk.jfr.Recording;
import jdk.jfr.consumer.RecordingFile;

public class Verify {
    static final Object MONITOR = new Object();
    static final ReentrantLock LOCK = new ReentrantLock();
    static final String EVENT = "jdk.VirtualThreadPinned";

    static void fakeCarrierWait() {
        try {
            Thread.sleep(Duration.ofMillis(75));
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(ex);
        }
    }

    static void monitorHeld() {
        synchronized (MONITOR) {
            fakeCarrierWait();
        }
    }

    static void explicitLockHeld() {
        LOCK.lock();
        try {
            fakeCarrierWait();
        } finally {
            LOCK.unlock();
        }
    }

    static void runVirtual(String name, Runnable job) throws InterruptedException {
        var error = new AtomicReference<Throwable>();
        var thread = Thread.ofVirtual().name(name).unstarted(() -> {
            if (!Thread.currentThread().isVirtual()) throw new AssertionError(name);
            job.run();
        });
        thread.setUncaughtExceptionHandler((ignored, cause) -> error.set(cause));
        thread.start();
        if (!thread.join(Duration.ofSeconds(4))) {
            thread.interrupt();
            throw new AssertionError("worker timeout: " + name);
        }
        if (error.get() != null) throw new AssertionError(error.get());
    }

    public static void main(String[] args) throws Exception {
        if (Runtime.version().feature() != 21) {
            throw new IllegalStateException("Use JDK 21 for this comparison; JDK 24 changed monitor pinning.");
        }
        var file = Files.createTempFile("virtual-shipment-pinning-", ".jfr");
        try (var recording = new Recording()) {
            recording.enable(EVENT).withThreshold(Duration.ofMillis(1)).withStackTrace();
            recording.start();
            runVirtual("lab-monitor", Verify::monitorHeld);
            runVirtual("lab-explicit-lock", Verify::explicitLockHeld);
            runVirtual("lab-unlocked", Verify::fakeCarrierWait);
            recording.stop();
            recording.dump(file);
            var events = RecordingFile.readAllEvents(file).stream()
                    .filter(event -> EVENT.equals(event.getEventType().getName()))
                    .filter(event -> event.getThread() != null && event.getThread().getJavaName().startsWith("lab-"))
                    .toList();
            if (events.isEmpty() || events.stream().anyMatch(event ->
                    !"lab-monitor".equals(event.getThread().getJavaName()))) {
                throw new AssertionError("expected only monitor pinning, got " + events);
            }
            boolean expectedStack = events.stream().anyMatch(event ->
                    event.getStackTrace() != null && event.getStackTrace().getFrames().stream().anyMatch(frame ->
                            "monitorHeld".equals(frame.getMethod().getName())));
            if (!expectedStack) throw new AssertionError("could not attribute monitor pinning");
            System.out.printf("%s: monitor=%d, ReentrantLock=0, unlocked=0%n", EVENT, events.size());
        } finally {
            Files.deleteIfExists(file);
        }
    }
}
