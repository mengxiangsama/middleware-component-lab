package io.github.middlewarelab.poishipment;

import org.apache.poi.openxml4j.opc.OPCPackage;
import org.apache.poi.openxml4j.opc.PackageAccess;
import org.apache.poi.ss.usermodel.CellType;
import org.apache.poi.ss.usermodel.Comment;
import org.apache.poi.util.XMLHelper;
import org.apache.poi.xssf.eventusermodel.XSSFReader;
import org.apache.poi.xssf.eventusermodel.XSSFSheetXMLHandler;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.junit.jupiter.api.io.TempDir;
import org.xml.sax.InputSource;

import java.io.IOException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;

class GroupedShipmentExportTest {
    private static final long A = 8_000_000_000_000_000_001L, B = A + 1;
    private static final List<String> COLUMNS = List.of("发货单号", "仓库", "明细ID", "运单号", "包裹数");
    @TempDir Path dir;
    private Connection writer;
    private Path db, target;

    @BeforeEach
    void setup() throws Exception {
        db = dir.resolve("local shipments.db");
        target = Files.createDirectory(dir.resolve("files")).resolve("report.xlsx");
        writer = DriverManager.getConnection("jdbc:sqlite:" + db);
        try (var stmt = writer.createStatement(); var r = stmt.executeQuery("PRAGMA journal_mode=WAL")) {
            assertTrue(r.next());
            assertEquals("wal", r.getString(1));
        }
        execute("""
                CREATE TABLE shipment(account_id INTEGER, id INTEGER, warehouse TEXT NOT NULL,
                  PRIMARY KEY(account_id, id)) STRICT
                """);
        execute("""
                CREATE TABLE waybill(account_id INTEGER, shipment_id INTEGER, line_id INTEGER,
                  tracking_no TEXT NOT NULL, parcels INTEGER NOT NULL,
                  PRIMARY KEY(account_id, shipment_id, line_id)) STRICT
                """);
        // Same identifiers in a different account must affect neither counts nor rows.
        execute("INSERT INTO shipment VALUES (8," + A + ",'other')");
        execute("INSERT INTO waybill VALUES (8," + A + ",1,'foreign',9)");
    }

    @AfterEach
    void close() throws SQLException {
        if (writer != null) writer.close();
    }

    private void execute(String sql) throws SQLException {
        try (var stmt = writer.createStatement()) {
            stmt.executeUpdate(sql);
        }
    }

    private void seed(long parent, String warehouse, int count) throws SQLException {
        execute("INSERT INTO shipment VALUES (7," + parent + ",'" + warehouse + "')");
        if (count == 0) return;
        execute("""
                WITH RECURSIVE seq(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM seq WHERE i < %d)
                INSERT INTO waybill SELECT 7, %d, i, printf('%%020d', i), (i %% 4) + 1 FROM seq
                """.formatted(count, parent));
    }

    private void write(int capacity) throws Exception {
        GroupedShipmentExport.writeOnce(db, 7, target, capacity, ignored -> {});
    }

    private void noOutput() throws IOException {
        try (var files = Files.list(target.getParent())) {
            assertEquals(0, files.count());
        }
    }

    @Test
    void shortSheetExactFitEmptyShipmentAndNoRows() throws Exception {
        write(3);
        try (var in = Files.newInputStream(target); var wb = new XSSFWorkbook(in)) {
            assertEquals(1, wb.getNumberOfSheets());
            assertEquals(1, wb.getSheetAt(0).getPhysicalNumberOfRows());
        }
        Files.delete(target);
        seed(A, "east", 2);
        seed(B, "west", 2);
        seed(B + 1, "north", 0);
        write(3);
        try (var in = Files.newInputStream(target); var wb = new XSSFWorkbook(in)) {
            assertEquals(2, wb.getNumberOfSheets());
            assertEquals(2, wb.getSheetAt(0).getLastRowNum());
            assertEquals(3, wb.getSheetAt(1).getLastRowNum());
            for (int n = 0; n < 2; n++) {
                for (int i = 1; i <= 2; i++) {
                    var row = wb.getSheetAt(n).getRow(i);
                    assertEquals(Long.toString(A + n), row.getCell(0).getStringCellValue());
                    assertEquals(n == 0 ? "east" : "west", row.getCell(1).getStringCellValue());
                    assertEquals(Integer.toString(i), row.getCell(2).getStringCellValue());
                    assertEquals(number(i), row.getCell(3).getStringCellValue());
                    assertEquals(CellType.NUMERIC, row.getCell(4).getCellType());
                    assertEquals(1 + i, row.getCell(4).getNumericCellValue());
                }
            }
            var empty = wb.getSheetAt(1).getRow(3);
            assertEquals(Long.toString(B + 1), empty.getCell(0).getStringCellValue());
            assertEquals("无运单", empty.getCell(2).getStringCellValue());
            assertEquals(3, empty.getLastCellNum());
        }
        System.out.println("GROUP capacity=3: empty input header only, A=2 | B=2 + empty=1, no tail");
    }

    @Test
    void changeAfterCountDoesNotMixVersions() throws Exception {
        seed(A, "east", 2);
        seed(B, "west", 2);
        try (var stmt = writer.createStatement(); var r = stmt.executeQuery("SELECT sqlite_version()")) {
            assertTrue(r.next());
            System.out.println("GROUP SQLite " + r.getString(1) + " WAL, JDBC " + writer.getMetaData().getDriverVersion());
        }
        GroupedShipmentExport.writeOnce(db, 7, target, 3, first -> {
            assertEquals(A, first);
            assertTrue(writer.getAutoCommit());
            execute("UPDATE waybill SET tracking_no='000099' WHERE account_id=7 AND shipment_id=" + B + " AND line_id=2");
        });
        var revised = target.resolveSibling("revised.xlsx");
        GroupedShipmentExport.writeOnce(db, 7, revised, 3, ignored -> {});
        assertEquals(number(2), lastNumber(target));
        assertEquals("000099", lastNumber(revised));
        byte[] original = Files.readAllBytes(target);
        assertThrows(FileAlreadyExistsException.class, () -> write(3));
        assertArrayEquals(original, Files.readAllBytes(target));
        System.out.println("GROUP WAL: same counts, B/2 old=00000000000000000002 new=000099, retry preserved original");
    }

    @Test
    void lateWorkerCannotOverwriteANewerCompletedFile() throws Exception {
        seed(A, "east", 2);
        seed(B, "west", 2);
        var firstRead = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var pool = Executors.newSingleThreadExecutor();
        try {
            var older = pool.submit(() -> assertThrows(FileAlreadyExistsException.class, () ->
                    GroupedShipmentExport.writeOnce(db, 7, target, 3, first -> {
                        firstRead.countDown();
                        try {
                            if (!release.await(15, TimeUnit.SECONDS)) throw new IOException("timeout");
                        } catch (InterruptedException e) {
                            Thread.currentThread().interrupt();
                            throw new IOException(e);
                        }
                    })));
            assertTrue(firstRead.await(10, TimeUnit.SECONDS));
            execute("UPDATE waybill SET tracking_no='000088' WHERE account_id=7 AND shipment_id=" + B + " AND line_id=2");
            write(3);
            byte[] winner = Files.readAllBytes(target);
            release.countDown();
            older.get(15, TimeUnit.SECONDS);
            assertArrayEquals(winner, Files.readAllBytes(target));
            assertEquals("000088", lastNumber(target));
            try (var files = Files.list(target.getParent())) {
                assertEquals(List.of(target), files.toList());
            }
        } finally {
            release.countDown();
            pool.shutdownNow();
            assertTrue(pool.awaitTermination(10, TimeUnit.SECONDS));
        }
        System.out.println("GROUP stale worker: first publisher kept B/2=000088, late snapshot refused, no part");
    }

    private String lastNumber(Path file) throws IOException {
        try (var in = Files.newInputStream(file); var wb = new XSSFWorkbook(in)) {
            return wb.getSheetAt(1).getRow(2).getCell(3).getStringCellValue();
        }
    }

    @Test
    void lateFailureOrOrphanAbortsAndCorrectionCanRetry() throws Exception {
        seed(A, "east", 2);
        seed(B, "west", 2);
        String where = " WHERE account_id=7 AND shipment_id=" + B + " AND line_id=2";
        execute("UPDATE waybill SET parcels=0" + where);
        assertEquals("invalid waybill", assertThrows(IOException.class, () -> write(3)).getMessage());
        noOutput();
        execute("UPDATE waybill SET parcels=3" + where);
        execute("INSERT INTO waybill VALUES (7,1,1,'001',1)");
        assertEquals("missing or misassigned waybill", assertThrows(IOException.class, () -> write(3)).getMessage());
        noOutput();
        execute("UPDATE waybill SET shipment_id=" + (B + 1) + " WHERE shipment_id=1");
        assertEquals("unexpected extra waybill", assertThrows(IOException.class, () -> write(3)).getMessage());
        noOutput();
        execute("DELETE FROM waybill WHERE shipment_id=" + (B + 1));
        write(3);
        assertEquals(number(2), lastNumber(target));
        System.out.println("GROUP invalid second sheet, early and trailing orphan: no target or part, retry OK");
    }

    @Test
    void singleOversizeShipmentCannotBeSplit() throws Exception {
        seed(A, "east", 1);
        seed(B, "west", 4);
        assertEquals("shipment exceeds sheet: " + B, assertThrows(IOException.class, () -> write(3)).getMessage());
        noOutput();
        for (int n : new int[]{0, 1_048_576}) {
            assertThrows(IllegalArgumentException.class, () -> write(n));
            noOutput();
        }
        System.out.println("GROUP capacity=3: second shipment has 4 rows, whole file rejected");
    }

    private static String number(int i) {
        String digits = Integer.toString(i);
        return "0".repeat(20 - digits.length()) + digits;
    }

    @Test
    @EnabledIfSystemProperty(named = "shipment.full", matches = "true")
    void fullWorkbookKeepsTheTwoWaybillsTogether() throws Exception {
        seed(A, "east", 1_048_574);
        seed(B, "west", 2);
        GroupedShipmentExport.writeOnce(db, 7, target);
        try (var pkg = OPCPackage.open(target.toFile(), PackageAccess.READ)) {
            var reader = new XSSFReader(pkg);
            var sheets = (XSSFReader.SheetIterator) reader.getSheetsData();
            for (int index = 1; index <= 2; index++) {
                assertTrue(sheets.hasNext());
                try (var stream = sheets.next()) {
                    assertEquals("发货-" + index, sheets.getSheetName());
                    var counter = new CheckRows(index);
                    var parser = XMLHelper.newXMLReader();
                    parser.setContentHandler(new XSSFSheetXMLHandler(reader.getStylesTable(),
                            reader.getSharedStringsTable(), counter, false));
                    parser.parse(new InputSource(stream));
                    assertEquals(index == 1 ? 1_048_574 : 2, counter.last);
                }
            }
            assertFalse(sheets.hasNext());
        }
        System.out.println("GROUP readback: A=1048574 | B=2, 1048576 rows, 2 headers, all five columns verified");
        execute("INSERT INTO waybill VALUES (7," + A + ",1048575,'010',1),(7," + A + ",1048576,'011',1)");
        var impossible = target.resolveSibling("oversize.xlsx");
        assertEquals("shipment exceeds sheet: " + A, assertThrows(IOException.class,
                () -> GroupedShipmentExport.writeOnce(db, 7, impossible)).getMessage());
        try (var files = Files.list(target.getParent())) {
            assertEquals(List.of(target), files.toList());
        }
        System.out.println("GROUP single shipment=1048576 refused, only original file remains");
    }

    private static final class CheckRows implements XSSFSheetXMLHandler.SheetContentsHandler {
        final int sheet;
        int last = -1, column;
        CheckRows(int sheet) { this.sheet = sheet; }

        public void startRow(int rowNum) {
            assertEquals(++last, rowNum);
            column = 0;
        }

        public void endRow(int rowNum) { assertEquals(5, column); }

        public void cell(String ref, String value, Comment comment) {
            assertEquals("ABCDE".charAt(column) + Integer.toString(last + 1), ref);
            String expected = last == 0 ? COLUMNS.get(column) : switch (column) {
                case 0 -> Long.toString(sheet == 1 ? A : B);
                case 1 -> sheet == 1 ? "east" : "west";
                case 2 -> Integer.toString(last);
                case 3 -> number(last);
                case 4 -> Integer.toString(last % 4 + 1);
                default -> throw new AssertionError("extra cell");
            };
            assertEquals(expected, value);
            column++;
        }
    }
}
