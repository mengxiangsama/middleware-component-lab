package io.github.middlewarelab.artemis;

import jakarta.jms.JMSContext;
import org.apache.activemq.artemis.jms.client.ActiveMQConnectionFactory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static io.github.middlewarelab.artemis.PickupFixture.*;
import static io.github.middlewarelab.artemis.PickupReminder.*;
import static io.github.middlewarelab.artemis.PickupReminder.Result.*;
import static java.lang.System.currentTimeMillis;
import static org.junit.jupiter.api.Assertions.*;

@Timeout(30)
class PickupBacklogTest {
    @TempDir Path data;

    private static Key keyOf(long id) {
        return new Key(id, 1);
    }

    @Test
    void twoWritesBeforeTheNextPass() throws Exception {
        var oldest = store(data.resolve("oldest"));
        var urgent = store(data.resolve("urgent"));
        oldest.initialize();
        urgent.initialize();
        try (var a = oldest.open(); var b = urgent.open()) {
            long now = currentTimeMillis();
            long cutoff = now + 3000;
            for (var db : List.of(a, b)) {
                db.setAutoCommit(false);
                for (long id = 1; id <= 256; id++) ready(db, id, now - 60_000, now + 120_000);
                ready(db, 901, now - 100, cutoff);
                ready(db, 902, now - 200, cutoff);
                ready(db, 903, now + 60_000, now + 70_000);
                ready(db, 904, now - 500, now);
                db.commit();
                db.setAutoCommit(true);
            }
            assertEquals(WRITTEN, oldest.sweepOne());
            assertEquals(WRITTEN, oldest.sweepOne());
            assertEquals(Set.of(keyOf(1), keyOf(2)), notices(a));
            var page = urgent.expiring(4);
            assertEquals(List.of(keyOf(902), keyOf(901), keyOf(1), keyOf(2)), page);
            assertEquals(new Sweep(4, 2, 0, 2), urgent.sweepExpiring(4, 2));
            assertEquals(Set.of(keyOf(901), keyOf(902)), notices(b));
            for (long id : new long[]{901, 902}) {
                assertTrue(urgent.visible(MEMBER, id));
                assertFalse(oldest.visible(MEMBER, id));
                assertFalse(urgent.visible(MEMBER + 1, id));
            }
            assertTrue(currentTimeMillis() < cutoff, "both strategies need an open short window");
            System.out.println("budget=2 backlog=258 oldest=[1,2] expiring=[902,901] visible urgent=2 vs 0");

            while (currentTimeMillis() < cutoff) Thread.sleep(10);
            assertEquals(EXPIRED, oldest.tryCandidate(keyOf(901)));
            assertEquals(EXPIRED, oldest.tryCandidate(keyOf(902)));
            assertEquals(new Sweep(2, 2, 0, 2), oldest.sweepExpiring(2, 2));
            assertEquals(Set.of(keyOf(1), keyOf(2), keyOf(3), keyOf(4)), notices(a));
            assertEquals(new Sweep(2, 2, 0, 2), urgent.sweepExpiring(2, 2));
            assertEquals(Set.of(keyOf(901), keyOf(902), keyOf(1), keyOf(2)), notices(b));
            assertFalse(urgent.visible(MEMBER, 901));
            assertFalse(urgent.visible(MEMBER, 902));
            assertTrue(urgent.visible(MEMBER, 1));
            System.out.println("after cutoff: oldest missed both; urgent history=2 hidden, long windows resumed=[1,2]");
        }
    }

    private static int lockable(Connection other) throws SQLException {
        int count = 0;
        try (var s = other.createStatement();
             var rows = s.executeQuery("SELECT id FROM pickup FOR UPDATE SKIP LOCKED")) {
            while (rows.next()) count++;
        } finally {
            other.rollback();
        }
        return count;
    }

    @Test
    void compareLocksBeforeCommitOnPinnedH2() throws Exception {
        var service = store(data);
        service.initialize();
        try (var db = service.open(); var other = service.open()) {
            long now = currentTimeMillis();
            db.setAutoCommit(false);
            other.setAutoCommit(false);
            for (int id = 1; id <= 256; id++) ready(db, id, now - 1000 + id, now + 60_000 - id);
            db.commit();
            try (var s = db.prepareStatement(OLDEST)) {
                s.setLong(1, now);
                s.setLong(2, now);
                try (var rows = s.executeQuery()) {
                    assertTrue(rows.next());
                    assertEquals(1, rows.getLong(1));
                    assertFalse(rows.next());
                }
            }
            // Measure from another connection before releasing the selecting transaction.
            assertEquals(0, lockable(other));
            db.rollback();
            assertEquals(256, lockable(other));
            assertEquals(List.of(keyOf(256)), service.expiring(1));
            try (var s = db.prepareStatement(POINT_SKIP)) {
                s.setLong(1, 256);
                try (var rows = s.executeQuery()) {
                    assertTrue(rows.next());
                }
            }
            assertEquals(255, lockable(other));
            db.rollback();
            assertEquals(256, lockable(other));
            System.out.println("H2 " + db.getMetaData().getDatabaseProductVersion().split(" ")[0]
                    + " other connection lockable: ordered FOR UPDATE=0/256 point=255/256 rollback=256/256");
        }
    }

    @Test
    void busyPrefixAndMovedOrCancelledCandidates() throws Exception {
        var service = store(data);
        service.initialize();
        try (var db = service.open(); var s = db.createStatement()) {
            long now = currentTimeMillis();
            for (int id = 601; id <= 604; id++) ready(db, id, now - 100, now + 60_000);
            var page = service.expiring(4);
            assertThrows(IllegalArgumentException.class, () -> service.sweepExpiring(0, 1));
            assertThrows(IllegalArgumentException.class, () -> service.sweepExpiring(4, 0));
            db.setAutoCommit(false);
            try (var rows = s.executeQuery("SELECT id FROM pickup WHERE id IN (601,602) FOR UPDATE")) {
                assertTrue(rows.next());
                assertTrue(rows.next());
            }
            assertEquals(new Sweep(2, 2, 2, 0), service.sweepExpiring(2, 1));
            assertEquals(new Sweep(4, 3, 2, 1), service.sweepExpiring(4, 1));
            assertEquals(Set.of(keyOf(603)), notices(db));
            assertEquals(1, change(db, keyOf(601), "READY", now - 100));
            assertEquals(1, change(db, keyOf(602), "CANCELLED", now - 100));
            db.commit();
            assertEquals(STALE, service.tryCandidate(page.get(0)));
            assertEquals(STALE, service.tryCandidate(page.get(1)));
            assertEquals(DUPLICATE, service.tryCandidate(page.get(2)));
            assertEquals(new Sweep(2, 2, 0, 2), service.sweepExpiring(4, 4));
            assertEquals(Set.of(new Key(601, 2), keyOf(603), keyOf(604)), notices(db));
            assertEquals(new Sweep(0, 0, 0, 0), service.sweepExpiring(4, 4));
            System.out.println("busy first two: page=2 wrote 0, page=4 wrote 603; retry 601/v2 and 604, 602 cancelled");
        }
    }

    @Test
    void twoWorkersReadTheSameCandidate() throws Exception {
        var service = store(data);
        service.initialize();
        try (var db = service.open()) {
            long now = currentTimeMillis();
            ready(db, 801, now - 500, now + 60_000);
            var pool = Executors.newFixedThreadPool(2);
            var bothRead = new CyclicBarrier(2);
            try {
                Callable<Result> task = () -> {
                    var page = service.expiring(1);
                    assertEquals(List.of(keyOf(801)), page);
                    bothRead.await(5, TimeUnit.SECONDS);
                    return service.tryCandidate(page.get(0));
                };
                var left = pool.submit(task);
                var right = pool.submit(task);
                var results = List.of(left.get(8, TimeUnit.SECONDS), right.get(8, TimeUnit.SECONDS));
                assertEquals(1, results.stream().filter(r -> r == WRITTEN).count());
                assertTrue(results.contains(SKIPPED) || results.contains(DUPLICATE));
                assertEquals(Set.of(keyOf(801)), notices(db));
                assertEquals(new Sweep(0, 0, 0, 0), service.sweepExpiring(1, 1));
                System.out.println("overlapping pages: both read 801/v1, one insert, retry empty");
            } finally {
                pool.shutdownNow();
                assertTrue(pool.awaitTermination(6, TimeUnit.SECONDS));
            }
        }
    }

    @Test
    void laterFailureAndMessageReplay() throws Exception {
        var service = store(data);
        service.initialize();
        var broker = TestBroker.create(data, "vm://35", QUEUE);
        try {
            broker.start();
            try (var db = service.open(); var s = db.createStatement();
                 var factory = new ActiveMQConnectionFactory("vm://35");
                 var sender = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var worker = factory.createContext(JMSContext.SESSION_TRANSACTED);
                 var consumer = worker.createConsumer(worker.createQueue(QUEUE))) {
                long now = currentTimeMillis();
                for (int id = 701; id <= 703; id++) ready(db, id, now - 100, now + 60_000);
                schedule(sender, sender.createQueue(QUEUE), keyOf(701), now);
                s.execute("ALTER TABLE notice ADD CONSTRAINT fault CHECK (booking_id <> 702)");
                var failure = assertThrows(SQLException.class, () -> service.sweepExpiring(3, 3));
                assertEquals("23513", failure.getSQLState());
                assertEquals(Set.of(keyOf(701)), notices(db));
                var message = consumer.receive(5000);
                assertNotNull(message);
                assertEquals(keyOf(701), key(message));
                assertEquals(DUPLICATE, service.consume(worker, message));
                assertNull(consumer.receive(150));
                s.execute("ALTER TABLE notice DROP CONSTRAINT fault");
                assertEquals(new Sweep(2, 2, 0, 2), service.sweepExpiring(3, 3));
                assertEquals(Set.of(keyOf(701), keyOf(702), keyOf(703)), notices(db));
                assertEquals(new Sweep(0, 0, 0, 0), service.sweepExpiring(3, 3));
                System.out.println("H2 failed on 702: 701 committed, Artemis 701 duplicate, retry added 702 and 703");
            }
        } finally {
            broker.stop();
        }
    }
}
