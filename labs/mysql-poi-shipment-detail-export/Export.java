import java.io.*;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;

class Export {
    record Detail(long order, long line, String sku, long cents) {}
    // KEYSET is the complete export. Other modes are deliberately limited controls.
    enum Mode { ALL, FIRST_ONLY, FIRST_PAGE_ONLY, READ_COMMITTED, KEYSET }
    static final int PAGE = 10, CHUNK = 1024, WINDOW = 32, LARGE = 25_000;
    static final long FIRST = 8_000_000_000_000_000_000L;
    static final long ORD_A = 91;

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(System.getenv("LAB_JDBC_URL"),
                "root", System.getenv("LAB_DB_PASSWORD"));
    }

    static void check(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    static List<Detail> fetch(Connection db, long account, long order, long after, Mode mode) throws SQLException {
        String sql = """
                SELECT line_id, sku, cents FROM export_line
                WHERE account_id = ? AND order_id = ? AND line_id > ?
                ORDER BY line_id
                """ + (mode == Mode.ALL ? "" : " LIMIT ?");
        try (var q = db.prepareStatement(sql)) {
            q.setLong(1, account);
            q.setLong(2, order);
            q.setLong(3, after);
            if (mode != Mode.ALL) q.setInt(4, CHUNK);
            try (var rows = q.executeQuery()) {
                var out = new ArrayList<Detail>();
                while (rows.next())
                    out.add(new Detail(order, rows.getLong(1), rows.getString(2), rows.getLong(3)));
                return out;
            }
        }
    }

    static void cells(Sheet sheet, int i, String... values) {
        var row = sheet.createRow(i);
        for (int j = 0; j < values.length; j++) row.createCell(j).setCellValue(values[j]);
    }

    @FunctionalInterface
    interface Probe { void afterBlock(long order, long line) throws Exception; }
    static final Probe NONE = (order, line) -> {};

    static List<Long> parents(Connection db, long account, long after) throws SQLException {
        try (var q = db.prepareStatement("""
                SELECT order_id FROM export_order
                WHERE account_id = ? AND order_id > ? ORDER BY order_id LIMIT ?
                """)) {
            q.setLong(1, account);
            q.setLong(2, after);
            q.setInt(3, PAGE);
            try (var rs = q.executeQuery()) {
                var ids = new ArrayList<Long>();
                while (rs.next()) ids.add(rs.getLong(1));
                return ids;
            }
        }
    }

    // The parent cursor spans pages. Each new order starts a new detail cursor.
    static final class Rows {
        final Sheet sheet;
        int next = 1, largest = 0, orders = 0, pages = 0;

        Rows(Sheet sheet) {
            this.sheet = sheet;
            cells(sheet, 0, "order", "line", "sku", "cents");
        }

        void writeOrder(Connection db, long account, long order, Mode mode, Probe probe) throws Exception {
            long after = 0;
            while (true) {
                var block = fetch(db, account, order, after, mode);
                largest = Math.max(largest, block.size());
                if (block.isEmpty()) {
                    if (after == 0) cells(sheet, next++, Long.toString(order), "", "", "");
                    return;
                }
                for (var d : block) {
                    cells(sheet, next++, Long.toString(d.order()), Long.toString(d.line()),
                            d.sku(), Long.toString(d.cents()));
                    after = d.line();
                }
                probe.afterBlock(order, after);
                if (mode == Mode.ALL || mode == Mode.FIRST_ONLY || block.size() < CHUNK) return;
            }
        }

        void writeAll(Connection db, long account, Mode mode, Probe probe) throws Exception {
            long after = 0;
            while (true) {
                var ids = parents(db, account, after);
                if (ids.isEmpty()) return;
                pages++;
                for (long order : ids) {
                    writeOrder(db, account, order, mode, probe);
                    after = order;
                    orders++;
                }
                if (mode == Mode.FIRST_PAGE_ONLY || ids.size() < PAGE) return;
            }
        }
    }

    record Stats(int pages, int parents, int maxChunk, int dataRows) {}

    static Stats publish(Path file, long account, Mode mode, Probe probe) throws Exception {
        Path staged = Files.createTempFile(file.getParent(), ".shipment-", ".part");
        try {
            Stats stats;
            try (var db = connect(); var wb = new SXSSFWorkbook(WINDOW)) {
                db.setReadOnly(true);
                db.setTransactionIsolation(mode == Mode.READ_COMMITTED
                        ? Connection.TRANSACTION_READ_COMMITTED : Connection.TRANSACTION_REPEATABLE_READ);
                db.setAutoCommit(false);
                var rows = new Rows(wb.createSheet("shipment"));
                try {
                    rows.writeAll(db, account, mode, probe);
                    db.commit();
                } catch (Exception | Error failure) {
                    try { db.rollback(); }
                    catch (SQLException rollback) { failure.addSuppressed(rollback); }
                    throw failure;
                }
                stats = new Stats(rows.pages, rows.orders, rows.largest, rows.next - 1);
                try (var stream = Files.newOutputStream(staged)) { wb.write(stream); }
            }
            // Same filesystem and a fresh, unique destination for this attempt.
            Files.move(staged, file, StandardCopyOption.ATOMIC_MOVE);
            return stats;
        } finally {
            Files.deleteIfExists(staged);
        }
    }

    static void originalScope(Path file, Mode mode, boolean fail, boolean concurrentInsert) throws Exception {
        var stats = publish(file, 7, mode, (order, after) -> {
            if (order != ORD_A || after != FIRST + CHUNK) return;
            if (fail) throw new IOException("simulated second-chunk failure");
            if (concurrentInsert) {
                try (var writer = connect(); var q = writer.prepareStatement(
                        "INSERT INTO export_line VALUES (7, 91, ?, 'new', 999)")) {
                    q.setLong(1, FIRST + LARGE + 1);
                    check(q.executeUpdate() == 1, "concurrent insert");
                }
            }
        });
        check(stats.parents() == 3 && stats.pages() == 1, "original parent scope");
        check(stats.maxChunk() == (mode == Mode.ALL ? LARGE : CHUNK), "largest JDBC list");
        System.out.printf("%s max_chunk=%d data_rows=%d%n", mode, stats.maxChunk(), stats.dataRows());
    }

    static long read(Path file, int count) throws Exception {
        try (var in = Files.newInputStream(file); var wb = new XSSFWorkbook(in)) {
            var sheet = wb.getSheet("shipment");
            check(sheet.getLastRowNum() == count + 4 && sheet.getPhysicalNumberOfRows() == count + 5,
                    "row count");
            long cents = 0;
            for (int n = 1; n <= count; n++) {
                var row = sheet.getRow(n);
                check(row.getCell(0).getStringCellValue().equals("91"), "order");
                check(row.getCell(1).getStringCellValue().equals(Long.toString(FIRST + n)), "stable detail ID");
                check(row.getCell(2).getStringCellValue().equals("repeat"), "duplicate SKU is not deduped");
                long value = Long.parseLong(row.getCell(3).getStringCellValue());
                check(value == n % 11, "row cents");
                cents += value;
            }
            var empty = sheet.getRow(count + 1);
            check(empty.getCell(0).getStringCellValue().equals("92")
                    && empty.getCell(1).getStringCellValue().isEmpty()
                    && empty.getCell(2).getStringCellValue().isEmpty()
                    && empty.getCell(3).getStringCellValue().isEmpty(), "empty parent");
            for (int n = 1; n <= 3; n++) {
                var row = sheet.getRow(count + 1 + n);
                check(row.getCell(0).getStringCellValue().equals("93")
                        && row.getCell(1).getStringCellValue().equals(Long.toString(FIRST + n))
                        && row.getCell(2).getStringCellValue().equals("repeat")
                        && row.getCell(3).getStringCellValue().equals("9"), "second nonempty parent");
                cents += 9;
            }
            return cents;
        }
    }

    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]);
        check("6.0.0".equals(org.apache.poi.Version.getVersion()), "expected POI 6.0.0");
        try (var checkDb = connect(); var stmt = checkDb.createStatement();
             var rs = stmt.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
            check(rs.next() && !rs.getString(2).isEmpty(), "expected TLS");
            check(checkDb.getMetaData().getDriverVersion().contains("8.4.0"), "expected Connector/J 8.4.0");
        }
        Path all = root.resolve("all.xlsx"), first = root.resolve("first-only.xlsx"),
                complete = root.resolve("complete.xlsx"), failed = root.resolve("failed.xlsx");
        originalScope(all, Mode.ALL, false, false);
        originalScope(first, Mode.FIRST_ONLY, false, false);
        try {
            originalScope(failed, Mode.KEYSET, true, false);
            throw new AssertionError("injected failure did not happen");
        } catch (IOException e) {
            check(e.getMessage().equals("simulated second-chunk failure"), "expected second-chunk exception");
        }
        check(Files.notExists(failed), "failed export was published");
        try (var paths = Files.list(root)) {
            check(paths.noneMatch(p -> p.toString().endsWith(".part")), "staged artifact leaked");
        }
        originalScope(complete, Mode.KEYSET, false, true);
        long completeCents = read(complete, LARGE);
        check(read(all, LARGE) == completeCents, "exact cents changed");
        long firstCents = read(first, CHUNK);
        check(firstCents < completeCents, "first-only loss not observable");
        try (var witness = connect()) {
            var fresh = fetch(witness, 7, ORD_A, FIRST + LARGE, Mode.KEYSET);
            check(fresh.equals(List.of(new Detail(ORD_A, FIRST + LARGE + 1, "new", 999))),
                    "new committed row not visible to fresh reader");
        }
        System.out.printf("readback: %d details + 1 empty parent; exact cents=%d; first_only_details=%d;"
                + " concurrent +999 excluded from snapshot; failure unpublished%n",
                LARGE + 3, completeCents, CHUNK + 3);
        PageChecks.verify(root);
    }
}
