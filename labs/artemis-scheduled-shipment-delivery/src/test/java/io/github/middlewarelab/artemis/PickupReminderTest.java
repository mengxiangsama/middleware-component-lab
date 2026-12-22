package io.github.middlewarelab.artemis;

import jakarta.jms.JMSConsumer;
import jakarta.jms.JMSContext;
import jakarta.jms.Message;
import org.apache.activemq.artemis.jms.client.ActiveMQConnectionFactory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static io.github.middlewarelab.artemis.PickupReminder.*;
import static io.github.middlewarelab.artemis.PickupReminder.Result.*;
import static java.lang.System.currentTimeMillis;
import static org.junit.jupiter.api.Assertions.*;

@Timeout(35)
class PickupReminderTest {
    private static final String QUEUE = "pickup.reminders";
    private static final long MEMBER = 71;
    @TempDir Path data;

    private PickupReminder store() {
        return new PickupReminder("jdbc:h2:file:" + data.resolve("bookings").toAbsolutePath()
                + ";DB_CLOSE_ON_EXIT=FALSE;LOCK_TIMEOUT=5000");
    }

    private static void ready(Connection db, long id, long due, long end) throws SQLException {
        try (var s = db.prepareStatement("INSERT INTO pickup VALUES(?,?,1,'READY',?,?)")) {
            s.setLong(1, id);
            s.setLong(2, MEMBER);
            s.setLong(3, due);
            s.setLong(4, end);
            assertEquals(1, s.executeUpdate());
        }
    }

    private static int change(Connection db, Key key, String phase, long due) throws SQLException {
        try (var s = db.prepareStatement("""
                UPDATE pickup SET rev=rev+1, phase=?, remind_ms=?
                WHERE id=? AND rev=? AND phase='READY'
                """)) {
            s.setString(1, phase);
            s.setLong(2, due);
            s.setLong(3, key.booking());
            s.setLong(4, key.revision());
            return s.executeUpdate();
        }
    }

    private static Set<Key> notices(Connection db) throws SQLException {
        var result = new HashSet<Key>();
        try (var s = db.createStatement(); var rows = s.executeQuery("SELECT booking_id, rev FROM notice")) {
            while (rows.next()) assertTrue(result.add(new Key(rows.getLong(1), rows.getLong(2))));
        }
        return result;
    }

    private static Message next(JMSConsumer consumer) throws Exception {
        var message = consumer.receive(6000);
        assertNotNull(message);
        return message;
    }

    @Test
    void scheduledMessagesRecheckCurrentVersionAndMembership() throws Exception {
        var service = store();
        service.initialize();
        var broker = TestBroker.create(data, "vm://31", QUEUE);
        try {
            broker.start();
            try (var db = service.open(); var factory = new ActiveMQConnectionFactory("vm://31");
                 var sender = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                var queue = sender.createQueue(QUEUE);
                long due = currentTimeMillis() + 1800;
                for (long id : new long[]{101, 102, 103}) {
                    ready(db, id, due, due + 60_000);
                    schedule(sender, queue, new Key(id, 1), due);
                }
                assertEquals(1, change(db, new Key(101, 1), "CANCELLED", due));
                assertEquals(1, change(db, new Key(102, 1), "PICKED_UP", due));
                assertEquals(1, change(db, new Key(103, 1), "READY", due + 5000));
                assertEquals(1, change(db, new Key(103, 2), "READY", due));
                assertEquals(0, change(db, new Key(103, 1), "CANCELLED", due));
                var active = new Key(103, 3);
                schedule(sender, queue, active, due);
                assertTrue(currentTimeMillis() < due);
                assertEquals(IDLE, service.sweepOne());
                var delivered = new HashSet<Key>();
                for (int i = 0; i < 4; i++) {
                    Message message = next(consumer);
                    assertTrue(currentTimeMillis() >= due);
                    assertTrue(delivered.add(key(message)));
                    assertEquals(key(message).equals(active) ? WRITTEN : STALE, service.consume(worker, message));
                }
                assertEquals(Set.of(new Key(101, 1), new Key(102, 1), new Key(103, 1), active), delivered);
                assertEquals(Set.of(active), notices(db));
                assertTrue(service.visible(MEMBER, 103));
                assertFalse(service.visible(MEMBER + 1, 103));
                assertEquals(CLOSED, service.deliver(new Key(101, 2)));
                assertEquals(CLOSED, service.deliver(new Key(102, 2)));

                // Changing back to the identical time still invalidates a previously visible notice.
                assertEquals(1, change(db, active, "READY", due));
                assertFalse(service.visible(MEMBER, 103));
                assertEquals(STALE, service.deliver(active));
                assertEquals(WRITTEN, service.sweepOne());
                assertTrue(service.visible(MEMBER, 103));
                assertEquals(1, change(db, new Key(103, 4), "PICKED_UP", due));
                assertFalse(service.visible(MEMBER, 103));
                assertEquals(Set.of(active, new Key(103, 4)), notices(db));
                System.out.println("scheduled=4 stale=3 visible=103/v3; rebook hides v3; pickup hides v4");
            }
        } finally {
            broker.stop();
        }
    }

    @Test
    void retryBothSidesOfDatabaseCommitAndRaceTheSweeper() throws Exception {
        var service = store();
        service.initialize();
        var broker = TestBroker.create(data, "vm://32", QUEUE);
        try {
            broker.start();
            try (var db = service.open(); var sql = db.createStatement();
                 var factory = new ActiveMQConnectionFactory("vm://32");
                 var sender = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                var queue = sender.createQueue(QUEUE);
                long now = currentTimeMillis();
                ready(db, 201, now - 100, now + 60_000);
                var key = new Key(201, 1);
                sql.execute("ALTER TABLE notice ADD CONSTRAINT stop_write CHECK(booking_id <> 201)");
                schedule(sender, queue, key, now);
                Message first = next(consumer);
                assertEquals(key, key(first));
                assertEquals("23513", assertThrows(SQLException.class, () -> service.consume(worker, first))
                        .getSQLState());
                assertTrue(notices(db).isEmpty());
                sql.execute("ALTER TABLE notice DROP CONSTRAINT stop_write");
                Message second = next(consumer);
                assertEquals(first.getJMSMessageID(), second.getJMSMessageID());
                assertTrue(second.getJMSRedelivered());
                assertEquals(2, second.getIntProperty("JMSXDeliveryCount"));
                assertEquals(WRITTEN, service.deliver(key(second)));
                worker.rollback(); // Force the gap between committed H2 work and committing the JMS receive.
                Message third = next(consumer);
                assertEquals(first.getJMSMessageID(), third.getJMSMessageID());
                assertEquals(3, third.getIntProperty("JMSXDeliveryCount"));
                assertEquals(DUPLICATE, service.consume(worker, third));
                assertEquals(Set.of(key), notices(db));

                var race = new Key(202, 1);
                ready(db, 202, now, now + 60_000);
                schedule(sender, queue, race, now);
                Message arrived = next(consumer);
                assertEquals(race, key(arrived));
                var barrier = new CyclicBarrier(2);
                var pool = Executors.newSingleThreadExecutor();
                try {
                    var scan = pool.submit(() -> {
                        barrier.await(3, TimeUnit.SECONDS);
                        return service.sweepOne();
                    });
                    barrier.await(3, TimeUnit.SECONDS);
                    Result fromMessage = service.consume(worker, arrived);
                    Result fromScan = scan.get(6, TimeUnit.SECONDS);
                    assertTrue((fromMessage == WRITTEN && (fromScan == IDLE || fromScan == DUPLICATE))
                            || (fromScan == WRITTEN && fromMessage == DUPLICATE));
                } finally {
                    pool.shutdownNow();
                    assertTrue(pool.awaitTermination(6, TimeUnit.SECONDS));
                }
                schedule(sender, queue, race, now);
                assertEquals(DUPLICATE, service.consume(worker, next(consumer)));
                assertEquals(Set.of(key, race), notices(db));
                assertTrue(service.visible(MEMBER, 202));
                assertEquals(IDLE, service.sweepOne());
                assertNull(consumer.receive(150));
                System.out.println("H2 failure -> 0; JMS deliveries=1,2,3 -> 1 notice; scan + JMS + resend -> 1");
            }
        } finally {
            broker.stop();
        }
    }

    @Test
    void suppressedEarlyMessageAndNoMessageRecoverFromFile() throws Exception {
        var service = store();
        service.initialize();
        var broker = TestBroker.create(data, "vm://33", QUEUE);
        try {
            broker.start();
            try (var db = service.open(); var factory = new ActiveMQConnectionFactory("vm://33");
                 var sender = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                long now = currentTimeMillis();
                ready(db, 301, now + 1500, now + 60_000);
                ready(db, 302, now - 100, now + 60_000); // no publish after the booking committed
                ready(db, 303, now - 100, now);          // already expired
                schedule(sender, sender.createQueue(QUEUE), new Key(301, 1), now);
                assertEquals(EARLY, service.consume(worker, next(consumer)));
                assertEquals(EXPIRED, service.deliver(new Key(303, 1)));
                assertTrue(notices(db).isEmpty());
                assertNull(consumer.receive(100));
                while (currentTimeMillis() < now + 1500) Thread.sleep(10);
            }
        } finally {
            broker.stop();
        }

        // All connections closed. Reopen the same H2 file without any broker.
        var reopened = store();
        try (var db = reopened.open()) {
            assertEquals(WRITTEN, reopened.sweepOne());
            assertEquals(Set.of(new Key(302, 1)), notices(db));
            assertEquals(WRITTEN, reopened.sweepOne());
            assertEquals(IDLE, reopened.sweepOne());
            assertEquals(Set.of(new Key(301, 1), new Key(302, 1)), notices(db));
            assertTrue(reopened.visible(MEMBER, 301));
            assertTrue(reopened.visible(MEMBER, 302));
            assertFalse(reopened.visible(MEMBER, 303));
            System.out.println("H2 reopen without broker: early=301 missing=302 recovered; expired=303 hidden");
        }
    }

    @Test
    void skipLockedAndCheckExpiryAfterWaiting() throws Exception {
        var service = store();
        service.initialize();
        try (var db = service.open(); var s = db.createStatement()) {
            long now = currentTimeMillis();
            long end = now + 1600;
            ready(db, 401, now - 200, end);
            ready(db, 402, now - 100, now + 60_000);
            ready(db, 403, now - 100, end);
            assertEquals(WRITTEN, service.deliver(new Key(403, 1)));
            assertTrue(service.visible(MEMBER, 403));
            db.setAutoCommit(false);
            try (var locked = s.executeQuery("SELECT id FROM pickup WHERE id=401 FOR UPDATE")) {
                assertTrue(locked.next());
            }
            var pool = Executors.newSingleThreadExecutor();
            try {
                var waiting = pool.submit(() -> service.deliver(new Key(401, 1)));
                boolean blocked = false;
                while (currentTimeMillis() < end && !blocked) {
                    try (var rows = s.executeQuery("SELECT COUNT(*) FROM INFORMATION_SCHEMA.SESSIONS WHERE BLOCKER_ID IS NOT NULL")) {
                        rows.next();
                        blocked = rows.getInt(1) == 1;
                    }
                    if (!blocked) Thread.sleep(10);
                }
                assertTrue(blocked, "the delivery must actually wait on row 401");
                assertEquals(WRITTEN, service.sweepOne());
                assertEquals(IDLE, service.sweepOne());
                assertTrue(currentTimeMillis() < end);
                while (currentTimeMillis() < end) Thread.sleep(10);
                db.commit();
                assertEquals(EXPIRED, waiting.get(4, TimeUnit.SECONDS));
                assertEquals(Set.of(new Key(402, 1), new Key(403, 1)), notices(db));
                assertFalse(service.visible(MEMBER, 403));
                System.out.println("locked 401 skipped then expired; 402 written; 403 history retained but hidden");
            } finally {
                db.rollback();
                pool.shutdownNow();
                assertTrue(pool.awaitTermination(6, TimeUnit.SECONDS));
            }
        }
    }
}
