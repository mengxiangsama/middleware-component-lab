import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import javax.sql.DataSource;
import org.apache.ibatis.session.SqlSessionFactory;
import org.apache.ibatis.session.TransactionIsolationLevel;

/** Freeze ordered ID membership for a small, already scoped search. No open session between pages. */
final class Snapshot {
    static final long TTL_MS = 300_000L;
    static final int MAX_IDS = 200;
    private final SqlSessionFactory sessions;

    Snapshot(DataSource source) {
        sessions = Verify.factory(source);
    }

    // Bound by the service, never inferred from possession of the version ID.
    record Scope(long viewer, String filter, int size) {
        Scope {
            if (viewer <= 0 || filter == null || !filter.matches("[a-z0-9:-]{1,128}")
                    || size < 1 || size > 100) throw new IllegalArgumentException("invalid scope");
        }

        byte[] key() { return filter.getBytes(StandardCharsets.US_ASCII); }
    }

    record Page(UUID version, int total, List<Long> ids) {}
    static final class Unavailable extends RuntimeException {}

    Page create(Scope scope, long now, List<Long> resolved) throws SQLException {
        if (resolved == null) throw new IllegalStateException("candidate lookup unavailable");
        if (resolved.size() > MAX_IDS) throw new IllegalArgumentException("too many candidates");
        var candidates = List.copyOf(resolved);
        UUID version = UUID.randomUUID();
        try (var session = sessions.openSession(TransactionIsolationLevel.REPEATABLE_READ)) {
            try {
                var ids = Verify.restricted(session.getMapper(Verify.GiftMapper.class), now, candidates);
                var db = session.getConnection();
                try (var head = db.prepareStatement("""
                        INSERT INTO activity_view
                        (version_id, viewer, filter_key, page_size, total, created_ms, expires_ms)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """)) {
                    head.setString(1, version.toString());
                    head.setLong(2, scope.viewer());
                    head.setBytes(3, scope.key());
                    head.setInt(4, scope.size());
                    head.setInt(5, ids.size());
                    head.setLong(6, now);
                    head.setLong(7, Math.addExact(now, TTL_MS));
                    head.executeUpdate();
                }
                try (var item = db.prepareStatement("""
                        INSERT INTO activity_view_item (version_id, ordinal_no, activity_id)
                        VALUES (?, ?, ?)
                        """)) {
                    item.setString(1, version.toString());
                    for (int i = 0; i < ids.size(); i++) {
                        item.setInt(2, i + 1);
                        item.setLong(3, ids.get(i));
                        item.addBatch();
                    }
                    if (!ids.isEmpty()) item.executeBatch();
                }
                // Direct JDBC writes do not mark the MyBatis session dirty.
                session.commit(true);
                return new Page(version, ids.size(), ids.subList(0, Math.min(scope.size(), ids.size())));
            } catch (SQLException | RuntimeException ex) {
                session.rollback(true);
                throw ex;
            }
        }
    }

    Page read(Scope scope, UUID version, int number, long now) throws SQLException {
        if (number < 1) throw new IllegalArgumentException("invalid page");
        try (var session = sessions.openSession(TransactionIsolationLevel.REPEATABLE_READ)) {
            var db = session.getConnection();
            int total = header(db, scope, version, now);
            var result = slice(db, version, total, number, scope.size());
            session.commit(true);
            return result;
        }
    }

    // Both plain SELECTs use the same InnoDB read view even if expiry cleanup commits in between.
    static int header(Connection db, Scope scope, UUID version, long now) throws SQLException {
        try (var ps = db.prepareStatement("""
                SELECT total FROM activity_view
                WHERE version_id=? AND viewer=? AND filter_key=? AND page_size=?
                  AND created_ms<=? AND expires_ms>?
                """)) {
            ps.setString(1, version.toString());
            ps.setLong(2, scope.viewer());
            ps.setBytes(3, scope.key());
            ps.setInt(4, scope.size());
            ps.setLong(5, now);
            ps.setLong(6, now);
            try (var rs = ps.executeQuery()) {
                if (!rs.next()) throw new Unavailable();
                return rs.getInt(1);
            }
        }
    }

    static Page slice(Connection db, UUID version, int total, int number, int size) throws SQLException {
        long offset = (number - 1L) * size;
        if (offset >= total) return new Page(version, total, List.of());
        long end = Math.min(total, offset + size);
        var ids = new ArrayList<Long>();
        try (var ps = db.prepareStatement("""
                SELECT ordinal_no, activity_id FROM activity_view_item
                WHERE version_id=? AND ordinal_no>? AND ordinal_no<=? ORDER BY ordinal_no
                """)) {
            ps.setString(1, version.toString());
            ps.setLong(2, offset);
            ps.setLong(3, end);
            try (var rs = ps.executeQuery()) {
                while (rs.next()) {
                    if (rs.getLong(1) != offset + ids.size() + 1) throw new SQLException("ordinal gap");
                    ids.add(rs.getLong(2));
                }
            }
        }
        if (ids.size() != end - offset) throw new SQLException("incomplete page");
        return new Page(version, total, List.copyOf(ids));
    }

    int purge(long now) throws SQLException {
        try (var session = sessions.openSession(true);
             var delete = session.getConnection().prepareStatement("""
                     DELETE FROM activity_view WHERE expires_ms<=?
                     ORDER BY expires_ms, version_id LIMIT 100
                     """)) {
            delete.setLong(1, now);
            return delete.executeUpdate();
        }
    }
}
