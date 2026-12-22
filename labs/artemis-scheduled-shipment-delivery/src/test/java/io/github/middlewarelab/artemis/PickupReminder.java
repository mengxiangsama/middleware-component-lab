package io.github.middlewarelab.artemis;

import jakarta.jms.DeliveryMode;
import jakarta.jms.JMSContext;
import jakarta.jms.JMSException;
import jakarta.jms.Message;
import jakarta.jms.Queue;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;

/** One store. The visible inbox is the effect, not an instruction to send an SMS. */
final class PickupReminder {
    record Key(long booking, long revision) {}
    enum Result { WRITTEN, DUPLICATE, STALE, CLOSED, EARLY, EXPIRED, IDLE }

    private final String jdbc;

    PickupReminder(String jdbc) {
        this.jdbc = jdbc;
    }

    Connection open() throws SQLException {
        return DriverManager.getConnection(jdbc);
    }

    // Provision once. Booking IDs are never reused, including after cancellation.
    void initialize() throws SQLException {
        try (var db = open(); var s = db.createStatement()) {
            s.execute("""
                    CREATE TABLE pickup(
                        id BIGINT PRIMARY KEY, member_id BIGINT NOT NULL,
                        rev BIGINT NOT NULL CHECK(rev > 0),
                        phase VARCHAR NOT NULL CHECK(phase IN ('READY', 'PICKED_UP', 'CANCELLED')),
                        remind_ms BIGINT NOT NULL, end_ms BIGINT NOT NULL,
                        CHECK(remind_ms < end_ms))
                    """);
            s.execute("CREATE INDEX due ON pickup(phase, remind_ms, id)");
            s.execute("""
                    CREATE TABLE notice(
                        booking_id BIGINT REFERENCES pickup(id),
                        rev BIGINT NOT NULL, recorded_ms BIGINT NOT NULL,
                        PRIMARY KEY(booking_id, rev))
                    """);
        }
    }

    // Call after booking commit. With a transacted sender the caller must also commit the send.
    static Message schedule(JMSContext sender, Queue queue, Key key, long due) throws JMSException {
        var message = sender.createMessage();
        message.setLongProperty("booking", key.booking());
        message.setLongProperty("revision", key.revision());
        sender.createProducer().setDeliveryMode(DeliveryMode.PERSISTENT)
                .setDeliveryDelay(Math.max(0, due - System.currentTimeMillis()))
                .send(queue, message);
        return message;
    }

    static Key key(Message message) throws JMSException {
        return new Key(message.getLongProperty("booking"), message.getLongProperty("revision"));
    }

    // Use a dedicated transacted context. Receive only one message per JMS transaction.
    Result consume(JMSContext worker, Message message) throws SQLException, JMSException {
        if (!worker.getTransacted()) {
            throw new IllegalArgumentException("transacted JMSContext required");
        }
        try {
            var result = deliver(key(message));
            worker.commit(); // H2 committed first. A lost reply may cause redelivery.
            return result;
        } catch (SQLException | JMSException | RuntimeException ex) {
            worker.rollback();
            throw ex;
        }
    }

    Result deliver(Key key) throws SQLException {
        try (var db = open()) {
            db.setAutoCommit(false);
            try {
                var result = issue(db, key);
                db.commit();
                return result;
            } catch (SQLException | RuntimeException ex) {
                db.rollback();
                throw ex;
            }
        }
    }

    // One bounded unit per call. An empty result can also mean that eligible rows are locked.
    Result sweepOne() throws SQLException {
        try (var db = open()) {
            db.setAutoCommit(false);
            try (var s = db.prepareStatement("""
                    SELECT id, rev FROM pickup p
                    WHERE phase='READY' AND remind_ms<=? AND end_ms>?
                      AND NOT EXISTS (SELECT 1 FROM notice n WHERE n.booking_id=p.id AND n.rev=p.rev)
                    ORDER BY remind_ms, id FETCH FIRST 1 ROW ONLY FOR UPDATE SKIP LOCKED
                    """)) {
                long now = System.currentTimeMillis();
                s.setLong(1, now);
                s.setLong(2, now);
                Key key;
                try (var rows = s.executeQuery()) {
                    key = rows.next() ? new Key(rows.getLong(1), rows.getLong(2)) : null;
                }
                var result = key == null ? Result.IDLE : issue(db, key);
                db.commit();
                return result;
            } catch (SQLException | RuntimeException ex) {
                db.rollback();
                throw ex;
            }
        }
    }

    // All booking writers update this same row and advance rev, including a move back to the old slot.
    private Result issue(Connection db, Key key) throws SQLException {
        try (var s = db.prepareStatement("SELECT rev, phase, remind_ms, end_ms FROM pickup WHERE id=? FOR UPDATE")) {
            s.setLong(1, key.booking());
            try (var row = s.executeQuery()) {
                if (!row.next() || row.getLong(1) != key.revision()) return Result.STALE;
                if (!"READY".equals(row.getString(2))) return Result.CLOSED;
                long now = System.currentTimeMillis(); // read after waiting for the booking writer
                if (now < row.getLong(3)) return Result.EARLY;
                if (now >= row.getLong(4)) return Result.EXPIRED;
                try (var existing = db.prepareStatement("SELECT 1 FROM notice WHERE booking_id=? AND rev=?")) {
                    existing.setLong(1, key.booking());
                    existing.setLong(2, key.revision());
                    try (var hits = existing.executeQuery()) {
                        if (hits.next()) return Result.DUPLICATE;
                    }
                }
                try (var insert = db.prepareStatement("INSERT INTO notice VALUES(?,?,?)")) {
                    insert.setLong(1, key.booking());
                    insert.setLong(2, key.revision());
                    insert.setLong(3, now);
                    insert.executeUpdate();
                }
                return Result.WRITTEN;
            }
        }
    }

    // Never return raw notice history. Bind the member from the authenticated request.
    boolean visible(long member, long booking) throws SQLException {
        try (var db = open(); var s = db.prepareStatement("""
                SELECT 1 FROM pickup p JOIN notice n ON n.booking_id=p.id AND n.rev=p.rev
                WHERE p.member_id=? AND p.id=? AND p.phase='READY' AND p.remind_ms<=? AND p.end_ms>?
                """)) {
            long now = System.currentTimeMillis();
            s.setLong(1, member);
            s.setLong(2, booking);
            s.setLong(3, now);
            s.setLong(4, now);
            try (var rows = s.executeQuery()) {
                return rows.next();
            }
        }
    }
}
