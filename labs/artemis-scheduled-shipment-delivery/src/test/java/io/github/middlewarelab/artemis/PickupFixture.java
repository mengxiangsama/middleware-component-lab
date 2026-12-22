package io.github.middlewarelab.artemis;

import io.github.middlewarelab.artemis.PickupReminder.Key;

import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.HashSet;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

final class PickupFixture {
    private PickupFixture() {}

    static final String QUEUE = "pickup.reminders";
    static final long MEMBER = 71;

    static PickupReminder store(Path data) {
        return new PickupReminder("jdbc:h2:file:" + data.resolve("bookings").toAbsolutePath()
                + ";DB_CLOSE_ON_EXIT=FALSE;LOCK_TIMEOUT=5000");
    }

    static void ready(Connection db, long id, long due, long end) throws SQLException {
        try (var s = db.prepareStatement("INSERT INTO pickup VALUES(?,?,1,'READY',?,?)")) {
            s.setLong(1, id);
            s.setLong(2, MEMBER);
            s.setLong(3, due);
            s.setLong(4, end);
            assertEquals(1, s.executeUpdate());
        }
    }

    static int change(Connection db, Key key, String phase, long due) throws SQLException {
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

    static Set<Key> notices(Connection db) throws SQLException {
        var result = new HashSet<Key>();
        try (var s = db.createStatement(); var rows = s.executeQuery("SELECT booking_id, rev FROM notice")) {
            while (rows.next()) assertTrue(result.add(new Key(rows.getLong(1), rows.getLong(2))));
        }
        return result;
    }
}
