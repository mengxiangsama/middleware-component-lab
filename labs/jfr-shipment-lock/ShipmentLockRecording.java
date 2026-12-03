import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import jdk.jfr.Recording;
import jdk.jfr.consumer.RecordedEvent;
import jdk.jfr.consumer.RecordingFile;

public final class ShipmentLockRecording {
    private static final String MONITOR_ENTER = "jdk.JavaMonitorEnter";
    private static final Duration THRESHOLD = Duration.ofMillis(20);

    public static void main(String[] args) throws Exception {
        if (args.length != 1) {
            throw new IllegalArgumentException("Pass an output .jfr path in a temporary directory");
        }
        Path output = Path.of(args[0]);
        try (var recording = new Recording()) {
            recording.enable(MONITOR_ENTER).withThreshold(THRESHOLD).withStackTrace();
            recording.start();
            createContention();
            recording.stop();
            recording.dump(output);
        }

        RecordedEvent event = RecordingFile.readAllEvents(output).stream()
                .filter(candidate -> candidate.getEventType().getName().equals(MONITOR_ENTER))
                .filter(candidate -> candidate.getClass("monitorClass").getName().equals(ShipmentDesk.class.getName()))
                .findFirst()
                .orElseThrow(() -> new AssertionError("ShipmentDesk monitor event absent"));
        String blocked = event.getThread().getJavaName();
        String previousOwner = event.getThread("previousOwner").getJavaName();
        String topMethod = event.getStackTrace().getFrames().getFirst().getMethod().getName();
        Duration blockedFor = event.getDuration();
        if (!blocked.equals("shipment-confirm")
                || !previousOwner.equals("shipment-import")
                || !topMethod.equals("confirmShipment")
                || blockedFor.compareTo(THRESHOLD) < 0) {
            throw new AssertionError(event);
        }
        System.out.printf("ShipmentDesk: blocked=%s previousOwner=%s topMethod=%s duration=%d ms%n",
                blocked, previousOwner, topMethod, blockedFor.toMillis());
    }

    private static void createContention() throws InterruptedException {
        var desk = new ShipmentDesk();
        var acquired = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        Thread owner = new Thread(() -> {
            synchronized (desk) {
                acquired.countDown();
                try {
                    release.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException exception) {
                    Thread.currentThread().interrupt();
                }
            }
        }, "shipment-import");
        Thread waiter = new Thread(desk::confirmShipment, "shipment-confirm");
        owner.start();
        try {
            if (!acquired.await(3, TimeUnit.SECONDS)) {
                throw new AssertionError("Import did not acquire the lock");
            }
            waiter.start();
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
            while (waiter.getState() != Thread.State.BLOCKED && System.nanoTime() < deadline) {
                Thread.sleep(1);
            }
            if (waiter.getState() != Thread.State.BLOCKED) {
                throw new AssertionError("Confirmation did not block on the monitor");
            }
            Thread.sleep(125);
        } finally {
            release.countDown();
            owner.join(5000);
            waiter.join(5000);
        }
        if (owner.isAlive() || waiter.isAlive()) {
            throw new AssertionError("Shipment threads did not finish");
        }
    }

    private static final class ShipmentDesk {
        synchronized void confirmShipment() {
            // The synchronized entry is the application call site captured in the recording.
        }
    }
}
