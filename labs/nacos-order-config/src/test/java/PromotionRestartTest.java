import com.alibaba.nacos.api.NacosFactory;
import com.alibaba.nacos.api.config.ConfigService;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.condition.EnabledOnOs;
import org.junit.jupiter.api.condition.OS;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

public class PromotionRestartTest {
    private static final String GROUP = "PROMOTION_RESTART_ID";
    private static final String SCOPE = "lab/public/" + GROUP + "/" + PromotionTemplateTest.DATA;
    private static final String FILE = "accepted.bin";

    private static String body(int version) {
        String pattern = PromotionTemplateTest.NEW;
        return PromotionTemplateTest.bundle(version, "banner-" + version + " " + pattern,
                "detail-" + version + " " + pattern);
    }

    private static final String CONFLICT = PromotionTemplateTest.bundle(4, PromotionTemplateTest.TEXT,
            PromotionTemplateTest.TEXT);
    private static final String INVALID = PromotionTemplateTest.bundle(5, PromotionTemplateTest.NEW, "missing");

    private static void checkView(PromotionTemplateTest.Subscription view, int revision) {
        String text = " Sisa 12,34, minimum 1.234,50, 09:00 sampai 18:00";
        assertEquals(Map.of("banner", "banner-" + revision + text, "detail", "detail-" + revision + text),
                view.render(PromotionTemplateTest.ORDER));
    }

    private static void checkServer(String server) {
        assertTrue(server.matches("127\\.0\\.0\\.1:[0-9]+"), "only use the isolated Nacos lab server");
    }

    // One subscriber JVM, a fresh SDK home and exactly one shared application file.
    public static void main(String[] args) throws Exception {
        String server = args[0], mode = args[1];
        checkServer(server);
        Path home = Path.of(System.getProperty("user.home"));
        var current = new AtomicReference<PromotionTemplateTest.Subscription>();
        var checkpoint = new PromotionCheckpoint(home.getParent().resolve(FILE), SCOPE, point -> {
            if (!point.name().equals(mode)) return;
            checkView(current.get(), 3); // The callback has not exposed the new pair yet.
            Files.createFile(home.resolve("paused"));
            try {
                TimeUnit.SECONDS.sleep(40);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            throw new IOException("parent did not stop this subscriber in time");
        });
        try (var owner = checkpoint.claim()) {
            serve(server, mode, home, checkpoint, current);
        }
    }

    private static void serve(String server, String mode, Path home, PromotionCheckpoint checkpoint,
                              AtomicReference<PromotionTemplateTest.Subscription> current) throws Exception {
        var view = PromotionTemplateTest.Subscription.recover(checkpoint);
        current.set(view);
        int expected = mode.equals("resume") ? 4 : 3;
        checkView(view, expected); // Before connecting to Nacos.
        ConfigService subscriber = NacosFactory.createConfigService(server);
        try {
            String initial = subscriber.getConfigAndSignListener(PromotionTemplateTest.DATA, GROUP, 5000, view);
            assertEquals(body(1), initial);
            assertEquals(PromotionTemplateTest.Result.OLD, view.install(initial));
            checkView(view, expected);
            Files.createFile(home.resolve("ready"));
            if (!mode.equals("resume")) {
                // The actual SDK callback must reach the requested file boundary.
                view.await(body(4), PromotionTemplateTest.Result.APPLIED);
                fail("subscriber escaped the requested stop point");
            }
            view.await(CONFLICT, PromotionTemplateTest.Result.CONFLICT);
            checkView(view, 4);
            Files.createFile(home.resolve("conflict"));
            view.await(INVALID, PromotionTemplateTest.Result.INVALID);
            checkView(view, 4);
            Files.createFile(home.resolve("invalid"));
            view.await(body(6), PromotionTemplateTest.Result.APPLIED);
            checkView(view, 6);
        } finally {
            subscriber.shutDown();
        }
    }

    private static void awaitMarker(Process child, Path file) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
        while (!Files.exists(file)) {
            if (!child.isAlive() || System.nanoTime() >= deadline) {
                fail("subscriber did not reach " + file.getFileName());
            }
            TimeUnit.MILLISECONDS.sleep(25);
        }
    }

    private static void send(ConfigService publisher, String content) throws Exception {
        PromotionTemplateTest.publish(publisher, GROUP, content);
    }

    private static void runSubscriber(Path dir, String server, ConfigService publisher, String mode)
            throws Exception {
        send(publisher, body(1));
        Path home = Files.createDirectory(dir.resolve(mode));
        Process child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "-Djava.awt.headless=true", "-Duser.home=" + home, "-Djava.io.tmpdir=" + home,
                "-cp", System.getProperty("surefire.test.class.path"), PromotionRestartTest.class.getName(),
                server, mode).directory(home.toFile()).redirectErrorStream(true)
                .redirectOutput(home.resolve("worker.log").toFile()).start();
        System.out.println("Subscriber " + mode + " pid=" + child.pid());
        try {
            awaitMarker(child, home.resolve("ready"));
            var contender = new PromotionCheckpoint(dir.resolve(FILE), SCOPE);
            assertThrows(PromotionCheckpoint.InUse.class, () -> {
                try (var unexpected = contender.claim()) {
                    fail("second writer entered while subscriber was live");
                }
            });
            if (mode.equals("resume")) {
                send(publisher, CONFLICT);
                awaitMarker(child, home.resolve("conflict"));
                send(publisher, INVALID);
                awaitMarker(child, home.resolve("invalid"));
                send(publisher, body(6));
                assertTrue(child.waitFor(25, TimeUnit.SECONDS));
                assertEquals(0, child.exitValue());
            } else {
                send(publisher, body(4));
                awaitMarker(child, home.resolve("paused"));
                child.destroyForcibly();
                assertTrue(child.waitFor(10, TimeUnit.SECONDS));
                assertEquals(137, child.exitValue(), "expected SIGKILL on macOS or Linux");
            }
        } finally {
            if (child.isAlive()) {
                child.destroyForcibly();
                assertTrue(child.waitFor(10, TimeUnit.SECONDS));
            }
        }
    }

    @Test
    @Timeout(150)
    @EnabledOnOs({OS.MAC, OS.LINUX})
    void restartsAroundReplacement(@TempDir Path dir) throws Exception {
        String server = System.getProperty("nacos.lab.server", "");
        checkServer(server);
        var checkpoint = new PromotionCheckpoint(dir.resolve(FILE), SCOPE);
        // Explicitly provision a reviewed initial bundle, never an automatic fallback.
        try (var owner = checkpoint.claim()) {
            assertTrue(Files.notExists(dir.resolve(FILE)));
            var approved = new PromotionTemplateTest.Subscription();
            assertEquals(PromotionTemplateTest.Result.APPLIED, approved.install(body(3)));
            checkView(approved, 3);
            checkpoint.save(body(3));
        }

        ConfigService publisher = NacosFactory.createConfigService(server);
        try {
            runSubscriber(dir, server, publisher, "FORCED");
            assertEquals(body(3), checkpoint.read());
            try (var entries = Files.list(dir)) {
                var staged = entries.filter(p -> p.toString().endsWith(".pending")).toList();
                assertEquals(1, staged.size());
                assertEquals(body(4), new PromotionCheckpoint(staged.get(0), SCOPE).read());
            }
            System.out.println("PASS killed before move: v4 staged, committed v3 intact");

            runSubscriber(dir, server, publisher, "MOVED");
            assertEquals(body(4), checkpoint.read());
            System.out.println("PASS ignored staged v4 and Nacos v1; killed after move: disk v4, memory still v3");

            runSubscriber(dir, server, publisher, "resume");
            assertEquals(body(6), checkpoint.read());
            checkView(PromotionTemplateTest.Subscription.recover(checkpoint), 6);
            System.out.println("PASS new JVM restored both v4 notices; old v1, conflicting v4, invalid v5 rejected; v6 saved");
            try (var owner = checkpoint.claim()) {
                assertTrue(owner.lock().isValid());
            }
            System.out.println("PASS overlapping writer refused in all three runs; ownership released on stop");
        } finally {
            publisher.shutDown();
        }
    }

    @Test
    void noSilentReset(@TempDir Path dir) throws Exception {
        Path file = dir.resolve(FILE);
        var checkpoint = new PromotionCheckpoint(file, SCOPE);
        assertThrows(IOException.class, () -> PromotionTemplateTest.Subscription.recover(checkpoint));
        checkpoint.save(body(3));
        var other = new PromotionCheckpoint(file, "other-scope");
        assertThrows(IOException.class, () -> PromotionTemplateTest.Subscription.recover(other));
        byte[] bytes = Files.readAllBytes(file);
        bytes[bytes.length - 1] ^= 1;
        Files.write(file, bytes);
        assertThrows(IOException.class, () -> PromotionTemplateTest.Subscription.recover(checkpoint));
        checkpoint.save(INVALID); // Correct checksum, but a violated business contract.
        assertThrows(IOException.class, () -> PromotionTemplateTest.Subscription.recover(checkpoint));

        for (var fault : PromotionCheckpoint.Stage.values()) {
            checkpoint.save(body(3));
            var failing = new PromotionCheckpoint(file, SCOPE, point -> {
                if (point == fault) throw new IOException("injected storage error");
            });
            var live = PromotionTemplateTest.Subscription.recover(failing);
            assertEquals(PromotionTemplateTest.Result.STORAGE_BLOCKED, live.install(body(4)));
            assertTrue(live.render(PromotionTemplateTest.ORDER).isEmpty());
            assertEquals(PromotionTemplateTest.Result.STORAGE_BLOCKED, live.install(body(6)));
            checkView(PromotionTemplateTest.Subscription.recover(checkpoint),
                    fault == PromotionCheckpoint.Stage.FORCED ? 3 : 4);
        }
        System.out.println("PASS missing, corrupt, wrong scope and invalid snapshots blocked; I/O errors require reopen");

        // A digest detects damage but cannot prove that this is the latest file.
        checkpoint.save(body(3));
        byte[] old = Files.readAllBytes(file);
        checkpoint.save(body(4));
        Files.write(file, old); // Simulated restoration of a complete, valid old backup.
        checkView(PromotionTemplateTest.Subscription.recover(checkpoint), 3);
        System.out.println("PASS restoring an intact v3 backup still permits v3; no external version floor");
    }
}
