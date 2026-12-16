import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import org.apache.poi.ss.usermodel.CellType;
import org.apache.poi.ss.usermodel.Sheet;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;

/** Independent expected rows for the 20-order account in verify.py. */
final class PageChecks {
    static final long ACCOUNT = 17;

    enum Version { BEFORE, MIXED, AFTER }

    static void one(java.sql.Connection writer, long account, String sql) throws Exception {
        try (var q = writer.prepareStatement(sql)) {
            q.setLong(1, account);
            Export.check(q.executeUpdate() == 1, "fixture change failed");
        }
    }

    static Export.Probe betweenPages(long account) {
        return (order, line) -> {
            if (order != 244) return; // Last order of page one, exactly one detail.
            try (var writer = Export.connect()) {
                writer.setAutoCommit(false);
                one(writer, account, "UPDATE export_line SET cents=101 WHERE account_id=? AND order_id=91");
                one(writer, account, "UPDATE export_line SET cents=200 WHERE account_id=? AND order_id=278");
                one(writer, account, "DELETE FROM export_line WHERE account_id=? AND order_id=295");
                one(writer, account, "DELETE FROM export_order WHERE account_id=? AND order_id=295");
                one(writer, account, "INSERT INTO export_order VALUES (?,296)");
                one(writer, account, "INSERT INTO export_line VALUES (?,296,8000000000000000001,'repeat',707)");
                writer.commit();
            }
        };
    }

    static void expect(Sheet sheet, int index, String... values) {
        var row = sheet.getRow(index);
        Export.check(row != null && row.getLastCellNum() == 4, "missing or extra column at " + index);
        for (int j = 0; j < values.length; j++) {
            var cell = row.getCell(j);
            Export.check(cell != null && cell.getCellType() == CellType.STRING
                    && cell.getStringCellValue().equals(values[j]), "mismatch at " + index + "/" + j);
        }
    }

    // Equal counts can hide both a missing order and its unexpected replacement.
    static long read(Path file, int parents, Version version) throws Exception {
        try (var in = Files.newInputStream(file); var wb = new XSSFWorkbook(in)) {
            Export.check(wb.getNumberOfSheets() == 1, "unexpected sheet count");
            var sheet = wb.getSheet("shipment");
            expect(sheet, 0, "order", "line", "sku", "cents");
            boolean changed = version != Version.BEFORE;
            int i = 1;
            long total = 0;
            for (int n = 1; n <= parents; n++) {
                String id = Integer.toString(changed && n == 13 ? 296 : 91 + 17 * (n - 1));
                if (n == 20) {
                    expect(sheet, i++, id, "", "", "");
                    continue;
                }
                int cents = n;
                if (version == Version.AFTER && n == 1) cents = 101;
                if (changed && n == 12) cents = 200;
                if (changed && n == 13) cents = 707;
                int size = n == 11 ? 1024 : 1;
                for (int line = 1; line <= size; line++) {
                    expect(sheet, i, id, Long.toString(8_000_000_000_000_000_000L + line),
                            "repeat", Integer.toString(cents));
                    total += Long.parseLong(sheet.getRow(i++).getCell(3).getStringCellValue());
                }
            }
            Export.check(sheet.getPhysicalNumberOfRows() == i && sheet.getLastRowNum() == i - 1,
                    "missing or extra rows");
            return total;
        }
    }

    static void verify(Path root) throws Exception {
        var first = root.resolve("first-page.xlsx");
        var stats = Export.publish(first, ACCOUNT, Export.Mode.FIRST_PAGE_ONLY, Export.NONE);
        Export.check(stats.equals(new Export.Stats(1, 10, 1, 10)) && read(first, 10, Version.BEFORE) == 55,
                "first page control");
        System.out.println("PASS one parent page: 10 orders, 10 details, 55 cents");

        var complete = new Export.Stats(2, 20, 1024, 1043);
        var mixed = root.resolve("mixed.xlsx");
        stats = Export.publish(mixed, 27, Export.Mode.READ_COMMITTED, betweenPages(27));
        Export.check(stats.equals(complete) && read(mixed, 20, Version.MIXED) == 12325, "mixed control");
        System.out.println("PASS READ COMMITTED: 20 orders, 12325 cents; 91=1, 278=200, 296 replaces 295");

        var snapshot = root.resolve("snapshot.xlsx");
        stats = Export.publish(snapshot, ACCOUNT, Export.Mode.KEYSET, betweenPages(ACCOUNT));
        Export.check(stats.equals(complete) && read(snapshot, 20, Version.BEFORE) == 11443, "snapshot changed");
        System.out.println("PASS snapshot: 20 orders, 1042 details + 1 empty, 11443 cents; 91=1, 278=12, 295 kept");

        var failed = root.resolve("page-two-failed.xlsx");
        try {
            Export.publish(failed, ACCOUNT, Export.Mode.KEYSET, (order, line) -> {
                if (order == 261 && line == Export.FIRST + 1024) throw new IOException("page two");
            });
            throw new AssertionError("expected failure on second page");
        } catch (IOException e) {
            Export.check("page two".equals(e.getMessage()), "unexpected IOException");
        }
        try (var files = Files.list(root)) {
            Export.check(Files.notExists(failed) && files.noneMatch(p -> p.toString().endsWith(".part")),
                    "partial delivery");
        }
        System.out.println("PASS failed after 1024 details on page two: no final file or staged part");

        var retry = root.resolve("retry.xlsx");
        stats = Export.publish(retry, ACCOUNT, Export.Mode.KEYSET, Export.NONE);
        Export.check(stats.equals(complete) && read(retry, 20, Version.AFTER) == 12425, "fresh retry");
        Export.check(read(snapshot, 20, Version.BEFORE) == 11443, "prior file overwritten");
        System.out.println("PASS new snapshot: 20 orders, 1042 details + 1 empty, 12425 cents; 91=101, 278=200, 296 replaces 295");

        var empty = root.resolve("empty.xlsx");
        stats = Export.publish(empty, 18, Export.Mode.KEYSET, Export.NONE);
        Export.check(stats.equals(new Export.Stats(0, 0, 0, 0)) && read(empty, 0, Version.BEFORE) == 0,
                "empty scope");
        System.out.println("PASS account with no orders: header only");
    }
}
