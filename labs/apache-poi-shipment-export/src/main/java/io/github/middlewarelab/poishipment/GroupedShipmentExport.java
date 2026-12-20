package io.github.middlewarelab.poishipment;

import org.apache.poi.xssf.streaming.SXSSFSheet;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.SQLException;

/** Local SQLite WAL, one account, one read transaction, never split a shipment across sheets. */
public final class GroupedShipmentExport {
    private GroupedShipmentExport() {}

    private static final String HEADERS = """
            SELECT s.id, s.warehouse, COUNT(w.line_id)
            FROM shipment s LEFT JOIN waybill w
              ON w.account_id = s.account_id AND w.shipment_id = s.id
            WHERE s.account_id = ?
            GROUP BY s.id, s.warehouse ORDER BY s.id
            """;
    private static final String DETAILS = """
            SELECT shipment_id, line_id, tracking_no, parcels
            FROM waybill WHERE account_id = ? ORDER BY shipment_id, line_id
            """;

    /** The caller authorizes the account and supplies a new name in a trusted local directory. */
    public static void writeOnce(Path database, long account, Path target) throws SQLException, IOException {
        writeOnce(database, account, target, ShipmentSheet.MAX_DATA_ROWS, id -> {});
    }

    @FunctionalInterface
    interface AfterCount {
        void accept(long shipment) throws SQLException, IOException;
    }

    static void writeOnce(Path database, long account, Path target, int capacity, AfterCount probe)
            throws SQLException, IOException {
        if (account <= 0 || capacity < 1 || capacity > ShipmentSheet.MAX_DATA_ROWS)
            throw new IllegalArgumentException("invalid account or sheet capacity");
        String jdbc = "jdbc:sqlite:" + database.toRealPath().toUri().toASCIIString() + "?mode=ro";
        Path part = Files.createTempFile(target.toAbsolutePath().getParent(), ".grouped-", ".part");
        try {
            try (var book = new SXSSFWorkbook(8)) {
                book.setCompressTempFiles(true);
                try (var db = DriverManager.getConnection(jdbc)) {
                    try (var stmt = db.createStatement(); var mode = stmt.executeQuery("PRAGMA journal_mode")) {
                        if (!mode.next() || !"wal".equalsIgnoreCase(mode.getString(1)))
                            throw new SQLException("expected a local WAL database");
                    }
                    db.setAutoCommit(false);
                    export(db, book, account, capacity, probe);
                    db.commit(); // Release the read snapshot before assembling the ZIP.
                }
                try (var out = Files.newOutputStream(part)) {
                    book.write(out);
                }
            }
            Files.createLink(target, part);
        } finally {
            Files.deleteIfExists(part);
        }
    }

    private static void export(Connection db, SXSSFWorkbook book, long account, int capacity, AfterCount probe)
            throws SQLException, IOException {
        var sheet = start(book);
        int used = 0;
        try (var headers = db.prepareStatement(HEADERS); var details = db.prepareStatement(DETAILS)) {
            headers.setLong(1, account);
            details.setLong(1, account);
            try (var parents = headers.executeQuery()) {
                boolean more = parents.next();
                if (more) probe.accept(parents.getLong(1)); // First read pins the snapshot.
                try (var lines = details.executeQuery()) {
                    long previous = 0;
                    while (more) {
                        long id = parents.getLong(1);
                        String warehouse = parents.getString(2);
                        long count = parents.getLong(3);
                        if (id <= previous || warehouse == null || warehouse.isBlank())
                            throw new IOException("invalid shipment");
                        previous = id;
                        long needed = Math.max(1, count);
                        if (needed > capacity) throw new IOException("shipment exceeds sheet: " + id);
                        if (needed > capacity - used) {
                            sheet.flushRows();
                            sheet = start(book);
                            used = 0;
                        }
                        used = writeGroup(sheet, used, lines, id, warehouse, count);
                        more = parents.next();
                    }
                    if (lines.next()) throw new IOException("unexpected extra waybill");
                }
            }
        }
    }

    private static int writeGroup(SXSSFSheet sheet, int used, ResultSet lines, long id, String warehouse,
                                  long count) throws SQLException, IOException {
        long lastLine = 0;
        for (long i = 0; i < Math.max(1, count); i++) {
            var row = sheet.createRow(++used);
            row.createCell(0).setCellValue(Long.toString(id));
            row.createCell(1).setCellValue(warehouse);
            if (count == 0) {
                row.createCell(2).setCellValue("无运单");
                continue;
            }
            if (!lines.next() || lines.getLong(1) != id)
                throw new IOException("missing or misassigned waybill");
            long line = lines.getLong(2);
            String number = lines.getString(3);
            long parcels = lines.getLong(4);
            if (line <= lastLine || number == null || number.isBlank()
                    || parcels < 1 || parcels > Integer.MAX_VALUE)
                throw new IOException("invalid waybill");
            lastLine = line;
            row.createCell(2).setCellValue(Long.toString(line));
            row.createCell(3).setCellValue(number);
            row.createCell(4).setCellValue((int) parcels);
        }
        return used;
    }

    private static SXSSFSheet start(SXSSFWorkbook book) {
        var sheet = book.createSheet("发货-" + (book.getNumberOfSheets() + 1));
        var row = sheet.createRow(0);
        String[] columns = {"发货单号", "仓库", "明细ID", "运单号", "包裹数"};
        for (int i = 0; i < columns.length; i++) row.createCell(i).setCellValue(columns[i]);
        return sheet;
    }
}
