import java.io.*;
import java.nio.file.*;
import java.sql.*;
import java.util.*;
import org.apache.poi.ss.usermodel.*;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;

class Export {
    record Detail(long order, long line, String sku, long cents) {}
    enum Mode { ALL, FIRST_ONLY, KEYSET }
    static final int CHUNK = 1024, WINDOW = 32, LARGE = 25_000;
    static final long FIRST = 8_000_000_000_000_000_000L;
    static final long ORD_A = 91, ORD_EMPTY = 92, ORD_C = 93;

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(System.getenv("LAB_JDBC_URL"),
                "root", System.getenv("LAB_DB_PASSWORD"));
    }

    static void check(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    static List<Detail> fetch(Connection db, long order, long after, Mode mode) throws SQLException {
        String sql = """
                SELECT line_id, sku, cents FROM export_line
                WHERE account_id = ? AND order_id = ? AND line_id > ?
                ORDER BY line_id
                """ + (mode == Mode.ALL ? "" : " LIMIT ?");
        try (var q = db.prepareStatement(sql)) {
            q.setLong(1, 7);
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

    static void publish(Path file, Mode mode, boolean fail, boolean concurrentInsert) throws Exception {
        Path staged = Files.createTempFile(file.getParent(), ".shipment-", ".part");
        int row = 1, largest = 0;
        try {
            try (var db = connect(); var wb = new SXSSFWorkbook(WINDOW)) {
                db.setReadOnly(true);
                db.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
                db.setAutoCommit(false);
                var sheet = wb.createSheet("shipment");
                cells(sheet, 0, "order", "line", "sku", "cents");
                // Use the same connection for scope and all chunks.
                var parents = new ArrayList<Long>();
                try (var q = db.prepareStatement("""
                        SELECT order_id FROM export_order
                        WHERE account_id = ? AND order_id > ? ORDER BY order_id LIMIT ?
                        """)) {
                    q.setLong(1, 7);
                    q.setLong(2, 0);
                    q.setInt(3, 10);
                    try (var rs = q.executeQuery()) {
                        while (rs.next()) parents.add(rs.getLong(1));
                    }
                }
                check(parents.equals(List.of(ORD_A, ORD_EMPTY, ORD_C)), "parent scope");
                for (long order : parents) {
                    long after = 0;
                    while (true) {
                        var block = fetch(db, order, after, mode);
                        largest = Math.max(largest, block.size());
                        if (block.isEmpty()) {
                            if (after == 0) cells(sheet, row++, Long.toString(order), "", "", "");
                            break;
                        }
                        for (var d : block) {
                            cells(sheet, row++, Long.toString(d.order()), Long.toString(d.line()),
                                    d.sku(), Long.toString(d.cents()));
                            after = d.line();
                        }
                        if (order == ORD_A && after == FIRST + CHUNK) {
                            if (fail) throw new IOException("simulated second-chunk failure");
                            if (concurrentInsert) {
                                try (var writer = connect(); var q = writer.prepareStatement(
                                        "INSERT INTO export_line VALUES (7, 91, ?, 'new', 999)")) {
                                    q.setLong(1, FIRST + LARGE + 1);
                                    check(q.executeUpdate() == 1, "concurrent insert");
                                }
                            }
                        }
                        if (mode != Mode.KEYSET || block.size() < CHUNK) break;
                    }
                }
                db.commit();
                try (var stream = Files.newOutputStream(staged)) { wb.write(stream); }
            }
            // Same filesystem and a fresh, unique destination for this attempt.
            Files.move(staged, file, StandardCopyOption.ATOMIC_MOVE);
        } finally {
            Files.deleteIfExists(staged);
        }
        check(largest == (mode == Mode.ALL ? LARGE : CHUNK), "largest JDBC list");
        System.out.printf("%s max_chunk=%d data_rows=%d%n", mode, largest, row - 1);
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
        Path all = root.resolve("all.xlsx"), first = root.resolve("first-only.xlsx"),
                complete = root.resolve("complete.xlsx"), failed = root.resolve("failed.xlsx");
        publish(all, Mode.ALL, false, false);
        publish(first, Mode.FIRST_ONLY, false, false);
        try {
            publish(failed, Mode.KEYSET, true, false);
            throw new AssertionError("injected failure did not happen");
        } catch (IOException e) {
            check(e.getMessage().equals("simulated second-chunk failure"), "expected second-chunk exception");
        }
        check(Files.notExists(failed), "failed export was published");
        try (var paths = Files.list(root)) {
            check(paths.noneMatch(p -> p.toString().endsWith(".part")), "staged artifact leaked");
        }
        publish(complete, Mode.KEYSET, false, true);
        long completeCents = read(complete, LARGE);
        check(read(all, LARGE) == completeCents, "exact cents changed");
        long firstCents = read(first, CHUNK);
        check(firstCents < completeCents, "first-only loss not observable");
        try (var witness = connect()) {
            var fresh = fetch(witness, ORD_A, FIRST + LARGE, Mode.KEYSET);
            check(fresh.equals(List.of(new Detail(ORD_A, FIRST + LARGE + 1, "new", 999))),
                    "new committed row not visible to fresh reader");
        }
        System.out.printf("readback: %d details + 1 empty parent; exact cents=%d; first_only_details=%d;"
                + " concurrent +999 excluded from snapshot; failure unpublished%n",
                LARGE + 3, completeCents, CHUNK + 3);
    }
}
