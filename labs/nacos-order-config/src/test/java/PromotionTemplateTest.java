import com.alibaba.nacos.api.NacosFactory;
import com.alibaba.nacos.api.config.ConfigService;
import com.alibaba.nacos.api.config.listener.Listener;
import java.io.IOException;
import java.math.BigDecimal;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.Executor;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

class PromotionTemplateTest {
    private static final String GROUP = "PROMOTION_ID";
    static final String DATA = "promotion-id-ID.properties";
    static final String TEXT = "{0} sampai {1}, minimum {2,number,#,##0.00}, sisa {3,number,#,##0.00}";
    static final String NEW = "Sisa {3,number,#,##0.00}, minimum {2,number,#,##0.00}, {0} sampai {1}";
    static final Verify.Notice ORDER = new Verify.Notice("09:00", "18:00",
            new BigDecimal("1234.50"), new BigDecimal("12.34"));

    enum Result { APPLIED, INVALID, OLD, CONFLICT, REPLAY, STORAGE_BLOCKED }
    record Event(String body, Result result) {}
    record Snapshot(long revision, String body, Verify.Templates templates) {}

    static final class Subscription implements Listener {
        private volatile Snapshot active;
        private final PromotionCheckpoint checkpoint;
        private boolean blocked;
        private final BlockingQueue<Event> observed = new LinkedBlockingQueue<>();

        Subscription() { this(null, null); }

        private Subscription(PromotionCheckpoint checkpoint, Snapshot active) {
            this.checkpoint = checkpoint;
            this.active = active;
        }

        // Recovery never treats a missing or corrupt checkpoint as a first deployment.
        static Subscription recover(PromotionCheckpoint checkpoint) throws IOException {
            var validator = new Subscription();
            if (validator.install(checkpoint.read()) != Result.APPLIED) {
                throw new IOException("saved templates failed validation");
            }
            return new Subscription(checkpoint, validator.active);
        }

        // The publisher owns the first line. Compare and replace under the same lock
        // for both the initial read and callbacks. Each candidate is built in isolation.
        synchronized Result install(String body) {
            if (blocked) return Result.STORAGE_BLOCKED;
            if (body == null || body.length() > 16_384) return Result.INVALID;
            int newline = body.indexOf('\n');
            if (newline < 0 || !body.substring(0, newline).matches("revision=[1-9][0-9]{0,18}")) {
                return Result.INVALID;
            }
            try {
                long revision = Long.parseLong(body.substring("revision=".length(), newline));
                if (active != null) {
                    if (revision < active.revision()) return Result.OLD;
                    if (revision == active.revision()) {
                        return body.equals(active.body()) ? Result.REPLAY : Result.CONFLICT;
                    }
                }
                var candidate = new Verify.Templates();
                candidate.apply(body.substring(newline + 1));
                if (checkpoint != null) {
                    try {
                        checkpoint.save(body);
                    } catch (IOException failure) {
                        // The rename may have happened. Do not write from an obsolete in-memory floor.
                        blocked = true;
                        active = null;
                        return Result.STORAGE_BLOCKED;
                    }
                }
                active = new Snapshot(revision, body, candidate);
                return Result.APPLIED;
            } catch (IllegalArgumentException | IOException rejected) {
                return Result.INVALID;
            }
        }

        Map<String, String> render(Verify.Notice notice) {
            Snapshot current = active;
            return current == null ? Map.of() : current.templates().render(notice);
        }

        @Override public Executor getExecutor() { return null; }

        @Override public void receiveConfigInfo(String content) {
            Result result = install(content);
            observed.add(new Event(content, result)); // Test observation only.
        }

        void await(String expected, Result decision) throws InterruptedException {
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
            long left;
            while ((left = until - System.nanoTime()) > 0) {
                Event event = observed.poll(left, TimeUnit.NANOSECONDS);
                if (event == null) break;
                if (expected.equals(event.body())) {
                    assertEquals(decision, event.result());
                    return;
                }
            }
            fail("Did not observe the expected promotion template callback");
        }
    }

    static String bundle(long revision, String banner, String detail) {
        return "revision=" + revision + "\nbanner=" + banner + "\ndetail=" + detail;
    }

    private static void publish(ConfigService publisher, String body) throws Exception {
        publish(publisher, GROUP, body);
    }

    static void publish(ConfigService publisher, String group, String body) throws Exception {
        assertTrue(publisher.publishConfig(DATA, group, body));
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(12);
        do {
            if (body.equals(publisher.getConfig(DATA, group, 3000))) return;
            TimeUnit.MILLISECONDS.sleep(100);
        } while (System.nanoTime() < deadline);
        fail("Nacos read-back did not match the published content");
    }

    @Test
    @Timeout(120)
    void rejectsPartialChangesAndRecoversOnTheSameSubscription() throws Exception {
        String server = System.getProperty("nacos.lab.server", "");
        assertTrue(server.matches("127\\.0\\.0\\.1:[0-9]+"), "use the isolated Nacos lab");
        ConfigService publisher = NacosFactory.createConfigService(server);
        try {
            ConfigService subscriber = NacosFactory.createConfigService(server);
            try {
                exercise(publisher, subscriber);
            } finally {
                subscriber.shutDown();
            }
        } finally {
            publisher.shutDown();
        }
    }

    private static void exercise(ConfigService publisher, ConfigService subscriber) throws Exception {
        String first = bundle(1, "A " + TEXT, "B " + TEXT);
        String broken = bundle(2, "C " + NEW, "D " + TEXT.replace(", sisa {3,number,#,##0.00}", ""));
        String fixed = bundle(3, "E " + NEW, "F " + NEW);
        String conflict = bundle(3, "X " + TEXT, "Y " + TEXT);
        var live = new Subscription();
        publish(publisher, first);
        assertEquals(Result.APPLIED, live.install(subscriber.getConfigAndSignListener(DATA, GROUP, 5000, live)));
        String oldText = "09:00 sampai 18:00, minimum 1.234,50, sisa 12,34";
        var before = Map.of("banner", "A " + oldText, "detail", "B " + oldText);
        assertEquals(before, live.render(ORDER));

        publish(publisher, broken);
        live.await(broken, Result.INVALID);
        assertEquals(before, live.render(ORDER));
        var cold = new Subscription();
        String atStart = subscriber.getConfigAndSignListener(DATA, GROUP, 5000, cold);
        assertEquals(broken, atStart);
        assertEquals(Result.INVALID, cold.install(atStart));
        assertTrue(cold.render(ORDER).isEmpty());
        System.out.println("PASS Nacos v2 readable, detail missing remaining amount: both v1 texts kept; fresh view empty");

        publish(publisher, fixed);
        live.await(fixed, Result.APPLIED);
        cold.await(fixed, Result.APPLIED);
        String repaired = "Sisa 12,34, minimum 1.234,50, 09:00 sampai 18:00";
        var after = Map.of("banner", "E " + repaired, "detail", "F " + repaired);
        assertEquals(after, live.render(ORDER));
        assertEquals(after, cold.render(ORDER));
        var next = new Verify.Notice("10:00", "20:00", new BigDecimal("2000"), BigDecimal.ZERO);
        assertEquals("E Sisa 0,00, minimum 2.000,00, 10:00 sampai 20:00", live.render(next).get("banner"));
        System.out.println("PASS Nacos v3 applied to both listeners: " + live.render(next).get("banner"));

        Snapshot published = live.active;
        var fractional = new Verify.Notice("10:00", "20:00", next.minimum(), new BigDecimal("0.004"));
        assertTrue(live.render(fractional).isEmpty());
        assertTrue(live.render(fractional).isEmpty());
        assertSame(published, live.active);
        assertEquals(after, live.render(ORDER));
        assertEquals(after, cold.render(ORDER));
        System.out.println("PASS Nacos v3: 0.004 hidden twice, both notices restored without republishing");

        String duplicate = bundle(4, "G " + TEXT, "H " + TEXT) + "\ndetail=I " + NEW;
        for (Event step : new Event[]{new Event(first, Result.OLD), new Event(conflict, Result.CONFLICT),
                new Event(duplicate, Result.INVALID), new Event(fixed, Result.REPLAY)}) {
            String content = step.body();
            Result expected = step.result();
            publish(publisher, content);
            live.await(content, expected);
            cold.await(content, expected);
            if (expected == Result.OLD) {
                // No in-memory revision floor on a new reader: stale, well-formed data looks valid.
                var fresh = new Subscription();
                assertEquals(Result.APPLIED, fresh.install(subscriber.getConfig(DATA, GROUP, 5000)));
                assertEquals(before, fresh.render(ORDER));
            }
            assertSame(published, live.active);
            assertEquals(after, live.render(ORDER));
            assertEquals(after, cold.render(ORDER));
        }
        System.out.println("PASS v1 / conflicting v3 / duplicate key v4 / original v3: OLD / CONFLICT / INVALID / REPLAY");
        System.out.println("PASS both live views kept v3; reader without history accepted republished v1");
    }
}
