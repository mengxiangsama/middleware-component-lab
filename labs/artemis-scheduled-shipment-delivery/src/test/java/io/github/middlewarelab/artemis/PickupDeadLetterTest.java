package io.github.middlewarelab.artemis;

import jakarta.jms.JMSContext;
import jakarta.jms.JMSConsumer;
import jakarta.jms.Message;
import org.apache.activemq.artemis.jms.client.ActiveMQConnectionFactory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.sql.SQLException;
import java.util.Set;

import static io.github.middlewarelab.artemis.PickupFixture.*;
import static io.github.middlewarelab.artemis.PickupReminder.*;
import static io.github.middlewarelab.artemis.PickupReminder.Result.*;
import static java.lang.System.currentTimeMillis;
import static org.junit.jupiter.api.Assertions.*;

@Timeout(40)
class PickupDeadLetterTest {
    @TempDir Path data;

    private static Message next(JMSConsumer consumer) {
        Message message = consumer.receive(5000);
        assertNotNull(message);
        return message;
    }

    @Test
    void isolateBadEnvelopeButRetryATransientWrite() throws Exception {
        var service = store(data);
        service.initialize();
        String url = "vm://48";
        String dead = QUEUE + ".dead";
        var broker = TestBroker.withDeadLetter(data, url, QUEUE, dead);
        try {
            broker.start();
            try (var db = service.open(); var sql = db.createStatement();
                 var factory = new ActiveMQConnectionFactory(url);
                 var sender = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var inspect = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE));
                 var quarantine = inspect.createConsumer(inspect.createQueue(dead))) {
                long due = currentTimeMillis() - 1000;
                ready(db, 201, due, due + 120_000);
                ready(db, 202, due, due + 120_000);
                var queue = sender.createQueue(QUEUE);
                var malformed = sender.createMessage();
                malformed.setLongProperty("booking", 201);
                malformed.setStringProperty("revision", "not-a-revision");
                malformed.setStringProperty("fixture_token", "bad-201");
                sender.createProducer().send(queue, malformed);
                for (int attempt = 1; attempt <= 2; attempt++) {
                    var message = next(consumer);
                    assertEquals("bad-201", message.getStringProperty("fixture_token"));
                    assertEquals(attempt, message.getIntProperty("JMSXDeliveryCount"));
                    assertThrows(NumberFormatException.class, () -> service.consume(worker, message));
                    assertEquals(Set.of(), notices(db));
                }
                var archived = next(quarantine);
                assertEquals("bad-201", archived.getStringProperty("fixture_token"));
                assertEquals("not-a-revision", archived.getStringProperty("revision"));
                inspect.commit(); // Test-only inspection of this isolated fixture.
                assertNull(consumer.receive(300));

                sql.execute("ALTER TABLE notice ADD CONSTRAINT temporary_failure CHECK (booking_id<>202)");
                var active = new Key(202, 1);
                schedule(sender, queue, active, due);
                var first = next(consumer);
                assertEquals(1, first.getIntProperty("JMSXDeliveryCount"));
                assertThrows(SQLException.class, () -> service.consume(worker, first));
                assertEquals(Set.of(), notices(db));
                sql.execute("ALTER TABLE notice DROP CONSTRAINT temporary_failure");
                var retry = next(consumer);
                assertEquals(2, retry.getIntProperty("JMSXDeliveryCount"));
                assertEquals(WRITTEN, service.consume(worker, retry));
                assertEquals(Set.of(active), notices(db));
                assertNull(quarantine.receive(300));

                // A reviewed/reconstructed old wake must pass the same live booking checks.
                var old = new Key(201, 1);
                assertEquals(1, change(db, old, "READY", due));
                schedule(sender, queue, old, due);
                assertEquals(STALE, service.consume(worker, next(consumer)));
                assertFalse(service.visible(MEMBER, 201));
                assertEquals(WRITTEN, service.sweepOne());
                assertTrue(service.visible(MEMBER, 201));
                assertEquals(Set.of(active, new Key(201, 2)), notices(db));
                assertNull(consumer.receive(300));
                System.out.println("bad 201: 2 deliveries, 1 DLQ, 0 notices; transient 202: delivery 2 wrote once; old 201/v1 stale; sweep wrote 201/v2");
            }
        } finally {
            broker.stop();
        }
    }
}
