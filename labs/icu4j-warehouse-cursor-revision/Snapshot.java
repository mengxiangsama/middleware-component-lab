import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.function.LongSupplier;

/** One small tenant-wide directory per request. A cursor is server-side state. */
final class Snapshot {
    record Viewer(String tenant, String actor) {}
    record Directory(String tenant, Verify.Listing listing) {}
    record Cursor(UUID snapshot, int after) {}
    record Page(Verify.Scope scope, List<Verify.Warehouse> rows, Cursor next) {}
    static final class Restart extends RuntimeException {
        Restart() { super("CURSOR_RESTART"); }
    }

    private static final int SIZE = 2;
    private final String url;
    private final LongSupplier clock;

    Snapshot(String url, LongSupplier clock) {
        this.url = url;
        this.clock = clock;
    }

    // Initialize once, outside business transactions. Access changes must advance the epoch.
    static void schema(Connection db) throws SQLException {
        try (var st = db.createStatement()) {
            st.execute("""
                CREATE TABLE access_state (
                  tenant VARCHAR NOT NULL, actor VARCHAR NOT NULL,
                  epoch BIGINT NOT NULL, allowed BOOLEAN NOT NULL,
                  PRIMARY KEY(tenant, actor))
                """);
            st.execute("""
                CREATE TABLE listing (
                  sid UUID PRIMARY KEY, tenant VARCHAR NOT NULL, actor VARCHAR NOT NULL,
                  epoch BIGINT NOT NULL, rule_tag VARCHAR NOT NULL, icu_rules VARCHAR NOT NULL,
                  revision BIGINT NOT NULL, expires_ms BIGINT NOT NULL, row_count INT NOT NULL)
                """);
            st.execute("""
                CREATE TABLE listing_row (
                  sid UUID NOT NULL REFERENCES listing(sid) ON DELETE CASCADE,
                  pos INT NOT NULL, warehouse_id VARCHAR NOT NULL, display_name VARCHAR NOT NULL,
                  PRIMARY KEY(sid, pos), UNIQUE(sid, warehouse_id))
                """);
        }
    }

    private interface Work<T> {
        T apply(Connection db) throws SQLException;
    }

    private <T> T tx(Work<T> work) throws SQLException {
        try (var db = DriverManager.getConnection(url)) {
            db.setAutoCommit(false);
            try {
                T result = work.apply(db);
                db.commit();
                return result;
            } catch (SQLException | RuntimeException e) {
                db.rollback();
                throw e;
            }
        }
    }

    private static long authorize(Connection db, Viewer viewer) throws SQLException {
        try (var q = db.prepareStatement("""
                SELECT epoch, allowed FROM access_state WHERE tenant=? AND actor=? FOR UPDATE
                """)) {
            q.setString(1, viewer.tenant());
            q.setString(2, viewer.actor());
            try (var r = q.executeQuery()) {
                if (!r.next() || !r.getBoolean(2)) throw new Restart();
                return r.getLong(1);
            }
        }
    }

    // The server supplies an immutable directory for this tenant, never caller-provided rows.
    Page start(Viewer viewer, Directory directory, long ttlMillis) throws SQLException {
        if (ttlMillis < 1) throw new IllegalArgumentException("invalid TTL");
        if (!viewer.tenant().equals(directory.tenant())) throw new Restart();
        var source = directory.listing();
        var ordered = source.after(null);
        return tx(db -> {
            long epoch = authorize(db, viewer);
            UUID id = UUID.randomUUID();
            long end = Math.addExact(clock.getAsLong(), ttlMillis);
            try (var header = db.prepareStatement("""
                    INSERT INTO listing (sid, tenant, actor, epoch, rule_tag, icu_rules,
                                         revision, expires_ms, row_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """);
                 var insert = db.prepareStatement("""
                    INSERT INTO listing_row(sid, pos, warehouse_id, display_name)
                    VALUES (?, ?, ?, ?)
                    """)) {
                header.setObject(1, id);
                header.setString(2, viewer.tenant());
                header.setString(3, viewer.actor());
                header.setLong(4, epoch);
                header.setString(5, source.scope.rule());
                header.setString(6, source.scope.icuRules());
                header.setLong(7, source.scope.catalogVersion());
                header.setLong(8, end);
                header.setInt(9, ordered.size());
                header.executeUpdate();
                int pos = 0;
                for (var row : ordered) {
                    insert.setObject(1, id);
                    insert.setInt(2, ++pos);
                    insert.setString(3, row.id());
                    insert.setString(4, row.name());
                    insert.executeUpdate();
                }
            }
            if (clock.getAsLong() >= end) throw new Restart();
            return new Page(source.scope, List.copyOf(ordered.subList(0, Math.min(SIZE, ordered.size()))),
                ordered.size() <= SIZE ? null : new Cursor(id, SIZE));
        });
    }

    Page resume(Viewer viewer, Cursor cursor) throws SQLException {
        return tx(db -> {
            long epoch = authorize(db, viewer);
            // Keep the header locked through the detail read so cleanup cannot split a page.
            try (var header = db.prepareStatement("""
                    SELECT rule_tag, icu_rules, revision, expires_ms, row_count
                    FROM listing WHERE sid=? AND tenant=? AND actor=? AND epoch=? FOR UPDATE
                    """)) {
                header.setObject(1, cursor.snapshot());
                header.setString(2, viewer.tenant());
                header.setString(3, viewer.actor());
                header.setLong(4, epoch);
                try (var r = header.executeQuery()) {
                    if (!r.next()) throw new Restart();
                    var scope = new Verify.Scope(r.getString(1), r.getString(2), r.getLong(3));
                    long end = r.getLong(4);
                    int count = r.getInt(5);
                    int pos = cursor.after();
                    if (pos < SIZE || pos % SIZE != 0 || pos >= count || clock.getAsLong() >= end)
                        throw new Restart();
                    var rows = new ArrayList<Verify.Warehouse>();
                    try (var q = db.prepareStatement("""
                            SELECT pos, warehouse_id, display_name FROM listing_row
                            WHERE sid=? AND pos>? ORDER BY pos
                            """)) {
                        q.setObject(1, cursor.snapshot());
                        q.setInt(2, pos);
                        q.setMaxRows(SIZE);
                        try (var detail = q.executeQuery()) {
                            while (detail.next()) {
                                if (detail.getInt(1) != ++pos) throw new Restart();
                                rows.add(new Verify.Warehouse(detail.getString(2), detail.getString(3)));
                            }
                        }
                    }
                    if (rows.size() != Math.min(SIZE, count - cursor.after()) || clock.getAsLong() >= end)
                        throw new Restart();
                    return new Page(scope, List.copyOf(rows),
                        pos == count ? null : new Cursor(cursor.snapshot(), pos));
                }
            }
        });
    }

    int purge() throws SQLException {
        return tx(db -> {
            try (var q = db.prepareStatement("DELETE FROM listing WHERE expires_ms <= ?")) {
                q.setLong(1, clock.getAsLong());
                return q.executeUpdate();
            }
        });
    }
}
