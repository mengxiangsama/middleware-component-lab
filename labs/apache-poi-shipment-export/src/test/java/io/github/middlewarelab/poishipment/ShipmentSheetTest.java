package io.github.middlewarelab.poishipment;

import org.apache.poi.ss.usermodel.Row;
import org.apache.poi.util.DefaultTempFileCreationStrategy;
import org.apache.poi.util.TempFile;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Iterator;
import java.util.List;
import java.util.stream.IntStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentSheetTest {
    private static final int SHIPMENTS = 250;
    private static final int ROW_WINDOW = 8;

    @TempDir
    Path work;

    @Test
    void flushesRowsToDiskAndWritesEveryShipmentToTheFinalWorkbook() throws IOException {
        var spillDirectory = Files.createDirectory(work.resolve("poi-spill"));
        var result = work.resolve("shipments.xlsx");
        TempFile.setThreadLocalTempFileCreationStrategy(new DefaultTempFileCreationStrategy(spillDirectory.toFile()));
        try {
            try (var workbook = new SXSSFWorkbook(ROW_WINDOW)) {
                var sheet = new ShipmentSheet().appendTo(workbook, ShipmentSheetTest::shipments);
                int lastFlushed = sheet.getLastFlushedRowNum();

                assertEquals(242, lastFlushed);
                assertNull(sheet.getRow(1));
                assertNull(sheet.getRow(lastFlushed));
                assertNotNull(sheet.getRow(lastFlushed + 1));
                assertNotNull(sheet.getRow(SHIPMENTS));
                var files = tempFiles(spillDirectory);
                assertEquals(1, files.size());
                assertTrue(Files.size(files.get(0)) > 0, "SXSSF spill file should contain flushed rows");
                System.out.printf("SXSSF window=%d, lastFlushedRow=%d, spill files=%d%n",
                        ROW_WINDOW, lastFlushed, files.size());

                try (var output = Files.newOutputStream(result)) {
                    workbook.write(output);
                }
            }
            assertTrue(tempFiles(spillDirectory).isEmpty(), "closing SXSSF must delete sheet spill files");
            try (var input = Files.newInputStream(result); var workbook = new XSSFWorkbook(input)) {
                var sheet = workbook.getSheet("shipments");

                assertEquals(SHIPMENTS + 1, sheet.getPhysicalNumberOfRows());
                assertEquals(SHIPMENTS, sheet.getLastRowNum());
                assertEquals("运单号", sheet.getRow(0).getCell(0).getStringCellValue());
                assertShipment(sheet.getRow(1), "SHP-1", "east", 2);
                assertShipment(sheet.getRow(SHIPMENTS), "SHP-250", "west", 3);
                System.out.printf("XSSF readback: %d shipments from SHP-1 through SHP-250; remaining spill files=0%n",
                        sheet.getPhysicalNumberOfRows() - 1);
            }
        } finally {
            TempFile.setThreadLocalTempFileCreationStrategy(null);
            Files.deleteIfExists(result);
        }
    }

    private static Iterator<ShipmentSheet.Shipment> shipments() {
        return IntStream.rangeClosed(1, SHIPMENTS)
                .mapToObj(index -> new ShipmentSheet.Shipment(
                        "SHP-" + index, index % 2 == 1 ? "east" : "west", index % 4 + 1))
                .iterator();
    }

    private static List<Path> tempFiles(Path directory) throws IOException {
        try (var paths = Files.walk(directory)) {
            return paths.filter(Files::isRegularFile).toList();
        }
    }

    private static void assertShipment(Row row, String id, String warehouse, int parcels) {
        assertEquals(id, row.getCell(0).getStringCellValue());
        assertEquals(warehouse, row.getCell(1).getStringCellValue());
        assertEquals((double) parcels, row.getCell(2).getNumericCellValue());
    }
}
