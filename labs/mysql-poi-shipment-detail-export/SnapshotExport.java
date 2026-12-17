import io.github.middlewarelab.poishipment.ShipmentReader;
import io.github.middlewarelab.poishipment.ShipmentSheet;
import io.github.middlewarelab.poishipment.ShipmentSheet.Shipment;

import java.io.*;
import java.nio.file.*;
import java.security.DigestOutputStream;
import java.security.MessageDigest;
import java.sql.*;
import java.util.*;

/** One authorized account, one row per waybill. The caller supplies a new private target. */
final class SnapshotExport {
    static final int BATCH = 4096;

    record Manifest(long rows, long parcels, String sha256) {}

    // Frame both strings and encode the integer in binary, independent of XLSX formatting.
    static final class Audit {
        private final MessageDigest digest;
        private final DataOutputStream out;
        private long rows, parcels;

        Audit() throws Exception {
            digest = MessageDigest.getInstance("SHA-256");
            out = new DataOutputStream(new DigestOutputStream(OutputStream.nullOutputStream(), digest));
        }

        void add(String id, String depot, int count) throws IOException {
            out.writeUTF(id);
            out.writeUTF(depot);
            out.writeInt(count);
            rows++;
            parcels += count;
        }

        Manifest finish() {
            return new Manifest(rows, parcels, HexFormat.of().formatHex(digest.digest()));
        }
    }

    // Independent full scan: a pagination error must not also define the expected file.
    private static Manifest source(Connection db, long account) throws Exception {
        var audit = new Audit();
        try (var query = db.prepareStatement("""
                SELECT waybill, warehouse, parcels FROM dispatch
                WHERE account_id=? ORDER BY id
                """, ResultSet.TYPE_FORWARD_ONLY, ResultSet.CONCUR_READ_ONLY)) {
            query.setLong(1, account);
            query.setFetchSize(Integer.MIN_VALUE); // Connector/J streaming, finish before next query
            try (var rs = query.executeQuery()) {
                while (rs.next()) audit.add(rs.getString(1), rs.getString(2), rs.getInt(3));
            }
        }
        return audit.finish();
    }

    @FunctionalInterface
    interface AfterBatch { void run(long lastId) throws SQLException; }

    private static final class Cursor implements Iterator<Shipment> {
        private final PreparedStatement page;
        private final AfterBatch probe;
        private final ArrayDeque<Shipment> buffer = new ArrayDeque<>();
        private long after;
        private boolean done;

        Cursor(PreparedStatement page, AfterBatch probe) {
            this.page = page;
            this.probe = probe;
        }

        public boolean hasNext() {
            if (!buffer.isEmpty()) return true;
            if (done) return false;
            try {
                if (after > 0) probe.run(after);
                page.setLong(2, after);
                try (var rs = page.executeQuery()) {
                    while (rs.next()) {
                        after = rs.getLong(1);
                        buffer.add(new Shipment(rs.getString(2), rs.getString(3), rs.getInt(4)));
                    }
                }
                done = buffer.size() < BATCH;
                return !buffer.isEmpty();
            } catch (SQLException failure) {
                throw new IllegalStateException("waybill batch failed", failure);
            }
        }

        public Shipment next() {
            if (!hasNext()) throw new NoSuchElementException();
            return buffer.remove();
        }
    }

    static Manifest export(long account, Path target) throws Exception {
        return export(account, target, Connection.TRANSACTION_REPEATABLE_READ, last -> {});
    }

    // Only the experiment changes isolation or injects a concurrent commit.
    static Manifest export(long account, Path target, int isolation, AfterBatch probe) throws Exception {
        Path dir = Files.createTempDirectory(target.toAbsolutePath().getParent(), ".audit-");
        Path staged = dir.resolve("check.xlsx");
        try {
            Manifest expected;
            try (var db = Export.connect()) {
                db.setTransactionIsolation(isolation);
                db.setReadOnly(true);
                db.setAutoCommit(false);
                try {
                    expected = source(db, account);
                    try (var page = db.prepareStatement("""
                            SELECT id, waybill, warehouse, parcels FROM dispatch
                            WHERE account_id=? AND id>? ORDER BY id LIMIT ?
                            """)) {
                        page.setLong(1, account);
                        page.setInt(3, BATCH);
                        new ShipmentSheet().writeOnce(staged, () -> new Cursor(page, probe));
                    }
                    db.commit();
                } catch (Exception e) {
                    db.rollback();
                    throw e;
                }
            }
            Manifest actual = readBack(staged);
            if (!expected.equals(actual)) throw new Mismatch(expected, actual);
            Files.createLink(target, staged);
            return actual;
        } finally {
            Files.deleteIfExists(staged);
            Files.deleteIfExists(dir);
        }
    }

    static final class Mismatch extends IOException {
        final Manifest expected, actual;

        Mismatch(Manifest expected, Manifest actual) {
            super("source and workbook differ");
            this.expected = expected;
            this.actual = actual;
        }
    }

    static Manifest readBack(Path file) throws Exception {
        var audit = new Audit();
        ShipmentReader.read(file, s -> audit.add(s.shipmentId(), s.warehouse(), s.parcels()));
        return audit.finish();
    }
}
