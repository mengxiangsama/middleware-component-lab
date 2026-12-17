package io.github.middlewarelab.poishipment;

import org.apache.poi.ss.SpreadsheetVersion;
import org.apache.poi.xssf.streaming.SXSSFSheet;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

public class ShipmentSheet {
    static final int MAX_DATA_ROWS = SpreadsheetVersion.EXCEL2007.getMaxRows() - 1;

    public record Shipment(String shipmentId, String warehouse, int parcels) {
    }

    /** Original single-sheet example for a bounded input. */
    public SXSSFSheet appendTo(SXSSFWorkbook workbook, Iterable<Shipment> shipments) {
        var sheet = startSheet(workbook, 1);
        int index = 1;
        for (var shipment : shipments) {
            appendRow(sheet, index++, shipment);
        }
        return sheet;
    }

    /** Publish without replacing an existing target in a trusted directory supporting hard links. */
    public void writeOnce(Path target, Iterable<Shipment> shipments) throws IOException {
        writeOnce(target, shipments, MAX_DATA_ROWS);
    }

    void writeOnce(Path target, Iterable<Shipment> shipments, int dataRows) throws IOException {
        if (dataRows < 1 || dataRows > MAX_DATA_ROWS) {
            throw new IllegalArgumentException("invalid data rows per sheet");
        }
        Path part = Files.createTempFile(target.toAbsolutePath().getParent(), ".shipments-", ".part");
        try {
            try (var book = new SXSSFWorkbook(8)) {
                book.setCompressTempFiles(true);
                var sheet = startSheet(book, 1);
                int index = 1;
                for (var shipment : shipments) {
                    // Rotate only when another detail actually exists.
                    if (index > dataRows) {
                        sheet.flushRows();
                        sheet = startSheet(book, book.getNumberOfSheets() + 1);
                        index = 1;
                    }
                    appendRow(sheet, index++, shipment);
                }
                try (var out = Files.newOutputStream(part)) {
                    book.write(out);
                }
            }
            // A concurrent winner must never be replaced. No fallback to copying.
            Files.createLink(target, part);
        } finally {
            Files.deleteIfExists(part);
        }
    }

    private SXSSFSheet startSheet(SXSSFWorkbook workbook, int number) {
        var sheet = workbook.createSheet(number == 1 ? "shipments" : "shipments-" + number);
        var header = sheet.createRow(0);
        header.createCell(0).setCellValue("运单号");
        header.createCell(1).setCellValue("仓库");
        header.createCell(2).setCellValue("包裹数");
        return sheet;
    }

    private void appendRow(SXSSFSheet sheet, int index, Shipment shipment) {
        var row = sheet.createRow(index);
        row.createCell(0).setCellValue(shipment.shipmentId());
        row.createCell(1).setCellValue(shipment.warehouse());
        row.createCell(2).setCellValue(shipment.parcels());
    }
}
