import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.Arrays;
import java.util.Set;

/** One carrier and one UTC epoch minute on the same PostgreSQL primary. */
record ShipmentInbox(String channel, long minute) {
    enum Receipt { STORED, DUPLICATE, CONFLICT }

    private PreparedStatement query(Connection db, String sql) throws SQLException {
        var q = db.prepareStatement(sql);
        q.setString(1, channel);
        q.setLong(2, minute);
        return q;
    }

    private static void requireTransaction(Connection db) throws SQLException {
        if (db.getAutoCommit() || db.getTransactionIsolation() != Connection.TRANSACTION_READ_COMMITTED)
            throw new IllegalArgumentException("use an explicit READ COMMITTED transaction");
    }

    private static Set<String> members(ResultSet row) throws SQLException {
        return Set.of((String[]) row.getArray("sources").getArray());
    }

    // Only the independent assignment service registers a roster, never a reporting worker.
    void register(Connection db, Set<String> roster) throws SQLException {
        requireTransaction(db);
        if (roster.isEmpty() || roster.stream().anyMatch(String::isBlank))
            throw new IllegalArgumentException("invalid roster");
        try (var q = query(db, """
                INSERT INTO shipment_minute(channel, minute_id, sources) VALUES (?, ?, ?)
                ON CONFLICT (channel, minute_id) DO NOTHING
                """)) {
            q.setArray(3, db.createArrayOf("text", roster.stream().sorted().toArray(String[]::new)));
            if (q.executeUpdate() == 1) return;
        }
        try (var q = query(db, "SELECT sources FROM shipment_minute WHERE channel=? AND minute_id=?");
             var rows = q.executeQuery()) {
            if (!rows.next() || !members(rows).equals(roster))
                throw new IllegalArgumentException("roster changed");
        }
    }

    // Caller must commit all three outcomes before acknowledging. Roll back on exceptions.
    Receipt append(Connection db, ShipmentWindow.Batch batch) throws SQLException {
        requireTransaction(db);
        if (batch.minute() != minute) throw new IllegalArgumentException("wrong minute");
        try (var q = db.prepareStatement("""
                INSERT INTO shipment_report(channel, minute_id, source_id, within_limit, payload)
                SELECT m.channel, m.minute_id, ?, ?, ? FROM shipment_minute m
                WHERE m.channel=? AND m.minute_id=? AND ? = ANY(m.sources)
                ON CONFLICT (channel, minute_id, source_id) DO NOTHING
                """)) {
            q.setString(1, batch.source());
            q.setLong(2, batch.within());
            q.setBytes(3, batch.payload());
            q.setString(4, channel);
            q.setLong(5, minute);
            q.setString(6, batch.source());
            if (q.executeUpdate() == 1) return Receipt.STORED;
        }

        // A concurrent insert may have committed during the wait. Use a new statement snapshot.
        try (var q = query(db, """
                SELECT within_limit, payload, other_within FROM shipment_report
                WHERE channel=? AND minute_id=? AND source_id=? FOR UPDATE
                """)) {
            q.setString(3, batch.source());
            try (var row = q.executeQuery()) {
                if (!row.next()) throw new IllegalArgumentException("unknown minute or source");
                if (row.getObject("other_within") != null) return Receipt.CONFLICT;
                if (row.getLong("within_limit") == batch.within()
                        && Arrays.equals(row.getBytes("payload"), batch.payload())) return Receipt.DUPLICATE;
            }
        }
        try (var q = db.prepareStatement("""
                UPDATE shipment_report SET other_within=?, other_payload=?
                WHERE channel=? AND minute_id=? AND source_id=? AND other_within IS NULL
                """)) {
            q.setLong(1, batch.within());
            q.setBytes(2, batch.payload());
            q.setString(3, channel);
            q.setLong(4, minute);
            q.setString(5, batch.source());
            if (q.executeUpdate() != 1) throw new SQLException("report changed");
        }
        return Receipt.CONFLICT;
    }

    // One statement snapshot, even if a late report or dispute arrives during decoding.
    ShipmentWindow.Result read(Connection db) throws Exception {
        try (var q = query(db, """
                SELECT m.sources, r.source_id, r.within_limit, r.payload, r.other_within, r.other_payload
                FROM shipment_minute m LEFT JOIN shipment_report r USING (channel, minute_id)
                WHERE m.channel=? AND m.minute_id=?
                """); var rows = q.executeQuery()) {
            if (!rows.next()) throw new IllegalArgumentException("unknown minute");
            var window = new ShipmentWindow(minute, members(rows));
            do {
                String id = rows.getString("source_id");
                if (id == null) continue;
                window.accept(ShipmentWindow.Batch.restore(minute, id,
                        rows.getBytes("payload"), rows.getLong("within_limit")));
                if (rows.getObject("other_within") != null)
                    window.accept(ShipmentWindow.Batch.restore(minute, id,
                            rows.getBytes("other_payload"), rows.getLong("other_within")));
            } while (rows.next());
            return window.result();
        }
    }
}
