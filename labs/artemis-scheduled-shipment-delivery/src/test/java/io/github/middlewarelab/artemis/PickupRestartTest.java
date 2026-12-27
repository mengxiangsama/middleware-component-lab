package io.github.middlewarelab.artemis;

import jakarta.jms.DeliveryMode;
import jakarta.jms.JMSContext;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;
import org.apache.activemq.artemis.jms.client.ActiveMQConnectionFactory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Properties;
import java.util.Set;
import java.util.concurrent.TimeUnit;

import static io.github.middlewarelab.artemis.PickupFixture.*;
import static io.github.middlewarelab.artemis.PickupReminder.*;
import static io.github.middlewarelab.artemis.PickupReminder.Result.*;
import static java.lang.System.currentTimeMillis;
import static org.junit.jupiter.api.Assertions.*;

class PickupRestartTest {
    private static final String URL = "vm://34";
    private static final int UNACKNOWLEDGED = 73;
    private static final Key FIRST = new Key(501, 1);
    private static final Key SCANNED = new Key(502, 1);
    private static final Key MOVED = new Key(503, 1);
    private static final Key EXPIRED_KEY = new Key(504, 1);
    private static final Key QUEUED = new Key(505, 1);

    // Only run in the child JVM. Do not close the receiver or invoke broker.stop() on the fault path.
    public static final class InterruptedWorker {
        public static void main(String[] args) throws Exception {
            Path data = Path.of(args[0]);
            var service = store(data);
            service.initialize();
            var broker = TestBroker.persistent(data, URL, QUEUE);
            broker.start();
            try {
                prepareAndInterrupt(data, service, broker);
            } finally {
                broker.stop(); // reached only on failure
            }
        }

        private static void prepareAndInterrupt(Path data, PickupReminder service,
                EmbeddedActiveMQ broker) throws Exception {
            var actual = broker.getActiveMQServer().locateQueue(QUEUE);
            assertTrue(actual.isDurable());
            var factory = new ActiveMQConnectionFactory(URL);
            var ids = new Properties();
            long due;
            long lastDelivery = 0;
            try (var sender = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var db = service.open()) {
                var destination = sender.createQueue(QUEUE);
                long now = currentTimeMillis();
                due = now + 4000;
                for (var k : new Key[]{FIRST, SCANNED, MOVED, EXPIRED_KEY, QUEUED}) {
                    long start = k.equals(FIRST) ? now : due;
                    ready(db, k.booking(), start, k.equals(EXPIRED_KEY) ? due + 500 : due + 120_000);
                    var sent = schedule(sender, destination, k, start);
                    assertEquals(DeliveryMode.PERSISTENT, sent.getJMSDeliveryMode());
                    assertNotNull(sent.getJMSMessageID());
                    if (!k.equals(FIRST)) {
                        assertTrue(sent.getJMSDeliveryTime() >= due, "scheduled " + k);
                        lastDelivery = Math.max(lastDelivery, sent.getJMSDeliveryTime());
                    }
                    ids.setProperty(Long.toString(k.booking()), sent.getJMSMessageID());
                }
                sender.commit();
            }
            assertEquals(5, new HashSet<>(ids.values()).size());
            var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
            assertTrue(worker.getTransacted());
            var consumer = worker.createConsumer(worker.createQueue(QUEUE));
            var pending = consumer.receive(3000);
            assertNotNull(pending);
            assertEquals(FIRST, key(pending));
            assertEquals(ids.getProperty("501"), pending.getJMSMessageID());
            assertEquals(WRITTEN, service.deliver(key(pending)));
            // H2 has closed its last connection. Verify the commit independently before interrupting JMS.
            try (var db = service.open()) {
                assertEquals(Set.of(FIRST), notices(db));
            }
            assertEquals(4, actual.getScheduledCount());
            ids.setProperty("due", Long.toString(due));
            ids.setProperty("resume", Long.toString(Math.max(lastDelivery, due + 500)));
            ids.setProperty("node", broker.getActiveMQServer().getNodeID().toString());
            try (var out = Files.newOutputStream(data.resolve("sent.properties"))) {
                ids.store(out, "Test observations only. Recovery must not republish.");
            }
            assertTrue(currentTimeMillis() < due);
            Runtime.getRuntime().halt(UNACKNOWLEDGED);
        }
    }

    private static Properties interruptBeforeAck(Path data, Class<?> entry, int expectedExit) throws Exception {
        Path log = data.resolve("worker.log");
        var child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "-Djava.io.tmpdir=" + data, "-cp",
                System.getProperty("surefire.test.class.path", System.getProperty("java.class.path")),
                entry.getName(), data.toString())
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        try {
            if (!child.waitFor(25, TimeUnit.SECONDS)) {
                fail("child did not reach the interruption point: " + Files.readString(log));
            }
            assertEquals(expectedExit, child.exitValue(), Files.readString(log));
        } finally {
            if (child.isAlive()) {
                child.destroyForcibly();
                assertTrue(child.waitFor(5, TimeUnit.SECONDS));
            }
        }
        var observed = new Properties();
        try (var in = Files.newInputStream(data.resolve("sent.properties"))) {
            observed.load(in);
        }
        return observed;
    }

    @Test
    @Timeout(60)
    void recoverOverdueDeliveriesAndAnUnacknowledgedCommit(@TempDir Path data) throws Exception {
        var ids = interruptBeforeAck(data, InterruptedWorker.class, UNACKNOWLEDGED);
        long due = Long.parseLong(ids.getProperty("due"));
        long resume = Long.parseLong(ids.getProperty("resume"));
        assertTrue(currentTimeMillis() < due, "worker must exit before scheduled delivery");
        var service = store(data);
        var replacement = new Key(503, 2);
        try (var db = service.open()) {
            assertEquals(Set.of(FIRST), notices(db));
            assertEquals(1, change(db, MOVED, "READY", due + 250));
            assertEquals(IDLE, service.sweepOne());
            assertTrue(currentTimeMillis() < due);
            while (currentTimeMillis() < resume) Thread.sleep(10);
            // Spend just one scan while the broker is down. Leave 505 to the journal alone.
            assertEquals(WRITTEN, service.sweepOne());
            assertEquals(Set.of(FIRST, SCANNED), notices(db));
        }
        System.out.println("worker halt=73 unacked=501 scheduled=4; offline scan=502; moved=503/v2 expired=504");

        var broker = TestBroker.persistent(data, URL, QUEUE);
        var outcomes = new HashMap<Key, Result>();
        try {
            broker.start();
            assertEquals(ids.getProperty("node"), broker.getActiveMQServer().getNodeID().toString());
            try (var factory = new ActiveMQConnectionFactory(URL);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                for (int i = 0; i < 5; i++) {
                    var message = consumer.receive(4000);
                    assertNotNull(message, "missing original message after restart");
                    var k = key(message);
                    assertEquals(ids.getProperty(Long.toString(k.booking())), message.getJMSMessageID());
                    assertNull(outcomes.put(k, service.consume(worker, message)));
                }
                assertEquals(Map.of(FIRST, DUPLICATE, SCANNED, DUPLICATE, MOVED, STALE,
                        EXPIRED_KEY, EXPIRED, QUEUED, WRITTEN), outcomes);
                assertNull(consumer.receive(150));
                assertEquals(0, broker.getActiveMQServer().locateQueue(QUEUE).getScheduledCount());
            }
        } finally {
            broker.stop();
        }
        try (var db = service.open()) {
            assertEquals(Set.of(FIRST, SCANNED, QUEUED), notices(db));
            assertFalse(service.visible(MEMBER, 503));
            assertEquals(WRITTEN, service.sweepOne());
            assertEquals(IDLE, service.sweepOne());
            assertEquals(Set.of(FIRST, SCANNED, replacement, QUEUED), notices(db));
        }
        for (long booking = 501; booking <= 505; booking++) {
            assertEquals(booking != 504, service.visible(MEMBER, booking));
            assertFalse(service.visible(MEMBER + 1, booking));
        }
        var reopened = TestBroker.persistent(data, URL, QUEUE);
        try {
            reopened.start();
            assertEquals(ids.getProperty("node"), reopened.getActiveMQServer().getNodeID().toString());
            var queue = reopened.getActiveMQServer().locateQueue(QUEUE);
            assertEquals(0, queue.getMessageCount());
            assertEquals(0, queue.getScheduledCount());
        } finally {
            reopened.stop();
        }
        System.out.println("original IDs=5 duplicate=501,502 stale=503/v1 expired=504 written=505");
        System.out.println("scan=503/v2 visible=4 other member=0 reopened queue=0");
    }

    private static final Key IN_FLIGHT = new Key(506, 1);
    private static final int BEFORE_COMMIT = 74;

    // H2 loads the trigger again on recovery. Only arm it in the disposable child.
    public static final class StopAfterInsert implements org.h2.api.Trigger {
        private static boolean armed;

        @Override
        public void fire(java.sql.Connection db, Object[] before, Object[] after)
                throws java.sql.SQLException {
            if (!armed) return;
            assertFalse(db.getAutoCommit());
            assertEquals(Set.of(IN_FLIGHT), notices(db));
            Runtime.getRuntime().halt(BEFORE_COMMIT);
        }
    }

    public static final class WritingWorker {
        public static void main(String[] args) throws Exception {
            Path data = Path.of(args[0]);
            var service = store(data);
            service.initialize();
            try (var db = service.open(); var sql = db.createStatement()) {
                long due = currentTimeMillis() - 1000;
                ready(db, 506, due, due + 120_000);
                sql.execute("CREATE TRIGGER stop_write AFTER INSERT ON notice FOR EACH ROW CALL '"
                        + StopAfterInsert.class.getName() + "'");
            }
            var broker = TestBroker.persistent(data, URL, QUEUE);
            broker.start();
            try (var factory = new ActiveMQConnectionFactory(URL);
                 var sender = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                var sent = schedule(sender, sender.createQueue(QUEUE), IN_FLIGHT, currentTimeMillis());
                sender.commit();
                var received = consumer.receive(4000);
                assertNotNull(received);
                assertEquals(sent.getJMSMessageID(), received.getJMSMessageID());
                var ids = new Properties();
                ids.setProperty("506", received.getJMSMessageID());
                try (var out = Files.newOutputStream(data.resolve("sent.properties"))) {
                    ids.store(out, "Original delivery");
                }
                StopAfterInsert.armed = true;
                service.consume(worker, received);
                fail("insert did not interrupt the child");
            } finally {
                broker.stop();
            }
        }
    }

    @Test
    @Timeout(60)
    void recoverInsertBeforeDatabaseCommit(@TempDir Path data) throws Exception {
        var ids = interruptBeforeAck(data, WritingWorker.class, BEFORE_COMMIT);
        var service = store(data);
        try (var db = service.open(); var sql = db.createStatement()) {
            assertEquals(Set.of(), notices(db));
            sql.execute("DROP TRIGGER stop_write");
        }
        var broker = TestBroker.persistent(data, URL, QUEUE);
        try {
            broker.start();
            try (var factory = new ActiveMQConnectionFactory(URL);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                var recovered = consumer.receive(4000);
                assertNotNull(recovered);
                assertEquals(ids.getProperty("506"), recovered.getJMSMessageID());
                assertEquals(IN_FLIGHT, key(recovered));
                assertEquals(WRITTEN, service.consume(worker, recovered));
                assertNull(consumer.receive(300));
                assertEquals(IDLE, service.sweepOne());
                try (var db = service.open()) {
                    assertEquals(Set.of(IN_FLIGHT), notices(db));
                    assertTrue(service.visible(MEMBER, 506));
                }
                System.out.println("halt=74 beforeCommit=1 reopened=0 original=WRITTEN visible=506/v1 sweep=IDLE");
            }
        } finally {
            broker.stop();
        }
    }
}
