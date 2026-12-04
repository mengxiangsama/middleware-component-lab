import java.nio.file.*;
import java.util.*;
import org.apache.poi.openxml4j.opc.*;
import org.apache.poi.ss.usermodel.DataFormatter;
import org.apache.poi.ss.util.CellReference;
import org.apache.poi.util.XMLHelper;
import org.apache.poi.xssf.eventusermodel.*;
import org.apache.poi.ss.usermodel.Comment;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.xml.sax.InputSource;

class Verify {
    record Imported(String reference, String sku, int quantity) {}
    record Rejected(String cell, String reason) {}

    static void fixture(Path path) throws Exception {
        try (var wb = new XSSFWorkbook()) {
            var ws = wb.createSheet("Shipment");
            var header = ws.createRow(0);
            header.createCell(0).setCellValue("shipment_id");
            header.createCell(1).setCellValue("sku");
            header.createCell(2).setCellValue("quantity");
            var good = ws.createRow(1);
            good.createCell(0).setCellValue("000123-1");
            good.createCell(1).setCellValue("SKU-A");
            good.createCell(2).setCellValue(2);
            var gap = ws.createRow(2);
            gap.createCell(0).setCellValue("000123-2");
            gap.createCell(2).setCellValue(3); // there is no physical B3 cell
            var zero = ws.createRow(3);
            zero.createCell(0).setCellValue("000123-3");
            zero.createCell(1).setCellValue("SKU-B");
            zero.createCell(2).setCellValue(0);
            var noQty = ws.createRow(4);
            noQty.createCell(0).setCellValue("000123-4");
            noQty.createCell(1).setCellValue("SKU-C");
            try (var out = Files.newOutputStream(path)) {
                wb.write(out);
            }
        }
    }

    static class Reader implements XSSFSheetXMLHandler.SheetContentsHandler {
        final List<Imported> imported = new ArrayList<>();
        final List<Rejected> rejected = new ArrayList<>();
        final List<String> sparse = new ArrayList<>();
        final String[] cells = new String[3];

        @Override public void startRow(int rowNum) { Arrays.fill(cells, null); }

        @Override public void cell(String address, String value, Comment comment) {
            var cell = new CellReference(address);
            if (cell.getRow() == 2) sparse.add(address);
            int column = cell.getCol();
            if (column < cells.length) cells[column] = value;
        }

        @Override public void endRow(int rowNum) {
            int row = rowNum + 1;
            if (rowNum == 0) {
                if (!Arrays.equals(cells, new String[]{"shipment_id", "sku", "quantity"}))
                    throw new IllegalArgumentException("unexpected template");
                return;
            }
            // Classify only the first bad cell for this lab.
            for (int i = 0; i < cells.length; i++) {
                if (cells[i] == null || cells[i].isBlank()) {
                    rejected.add(new Rejected(new CellReference(rowNum, i).formatAsString(), "missing"));
                    return;
                }
            }
            int quantity;
            try {
                quantity = Integer.parseInt(cells[2]);
            } catch (NumberFormatException ex) {
                rejected.add(new Rejected("C" + row, "not an integer"));
                return;
            }
            if (quantity <= 0) {
                rejected.add(new Rejected("C" + row, "not positive"));
                return;
            }
            imported.add(new Imported(cells[0], cells[1], quantity));
        }

        @Override public void headerFooter(String text, boolean header, String tagName) {}
    }

    public static void main(String[] args) throws Exception {
        Path path = Path.of(args[0]);
        fixture(path);
        var result = new Reader();
        try (var workbook = OPCPackage.open(path.toFile(), PackageAccess.READ)) {
            var input = new XSSFReader(workbook);
            var parser = XMLHelper.newXMLReader();
            parser.setContentHandler(new XSSFSheetXMLHandler(input.getStylesTable(), null,
                new ReadOnlySharedStringsTable(workbook), result, new DataFormatter(Locale.ROOT), false));
            var sheets = input.getSheetsData();
            try (var first = sheets.next()) {
                parser.parse(new InputSource(first));
            }
        }
        if (!result.sparse.equals(List.of("A3", "C3"))
            || !result.imported.equals(List.of(new Imported("000123-1", "SKU-A", 2)))
            || !result.rejected.equals(List.of(new Rejected("B3", "missing"),
                                              new Rejected("C4", "not positive"),
                                              new Rejected("C5", "missing")))) {
            throw new AssertionError(result.sparse + " / " + result.imported + " / " + result.rejected);
        }
        System.out.println("SAX sparse row: A3,C3; accepted 000123-1/SKU-A/2; rejected B3,C4,C5");
    }
}
