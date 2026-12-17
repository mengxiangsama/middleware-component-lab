package io.github.middlewarelab.poishipment;

import io.github.middlewarelab.poishipment.ShipmentSheet.Shipment;
import org.apache.poi.openxml4j.opc.OPCPackage;
import org.apache.poi.openxml4j.opc.PackageAccess;
import org.apache.poi.xssf.eventusermodel.XSSFReader;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.junit.jupiter.api.io.TempDir;

import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamReader;
import java.io.InputStream;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.stream.IntStream;

import static org.junit.jupiter.api.Assertions.*;

class ShipmentRolloverTest {
    @TempDir
    Path work;
    private final ShipmentSheet writer = new ShipmentSheet();

    private static Shipment shipment(int i, String depot) {
        return new Shipment("000123456789" + (10_000_000 + i), depot, 1 + i % 4);
    }

    private static Iterable<Shipment> shipments(int count, String depot) {
        return () -> IntStream.rangeClosed(1, count).mapToObj(i -> shipment(i, depot)).iterator();
    }

    @Test
    void rotatesOnlyOnDemand() throws Exception {
        for (int count : new int[]{0, 1, 2, 3, 4, 5}) {
            var target = work.resolve(count + ".xlsx");
            writer.writeOnce(target, shipments(count, "east"), 2);
            verify(target, count, 2, "east");
        }
        for (int invalid : new int[]{0, 1_048_576}) {
            assertThrows(IllegalArgumentException.class,
                    () -> writer.writeOnce(work.resolve("bad.xlsx"), shipments(1, "east"), invalid));
        }
        System.out.println("PASS capacity=2 rows=0..5 header-only, exact fills and three sheets");
    }

    @Test
    void abortOnSecondSheetThenRetry() throws Exception {
        var target = work.resolve("retry.xlsx");
        Iterable<Shipment> broken = () -> IntStream.rangeClosed(1, 4).mapToObj(i -> {
            if (i == 4) throw new IllegalStateException("reader failed");
            return shipment(i, "east");
        }).iterator();
        var error = assertThrows(IllegalStateException.class, () -> writer.writeOnce(target, broken, 2));
        assertEquals("reader failed", error.getMessage());
        try (var files = Files.list(work)) {
            assertEquals(0, files.count());
        }
        writer.writeOnce(target, shipments(4, "east"), 2);
        verify(target, 4, 2, "east");
        System.out.println("PASS second sheet interrupted: no final or part; retry=4");
    }

    @Test
    void onlyOneFileWins() throws Exception {
        var target = work.resolve("same.xlsx");
        var barrier = new CyclicBarrier(2);
        var pool = Executors.newFixedThreadPool(2);
        try {
            var attempts = List.of("east", "west").stream().map(depot -> pool.submit(() -> {
                barrier.await(10, TimeUnit.SECONDS);
                try {
                    writer.writeOnce(target, shipments(5, depot), 2);
                    return depot;
                } catch (FileAlreadyExistsException lost) {
                    return "";
                }
            })).toList();
            var winners = new ArrayList<String>();
            for (var attempt : attempts) {
                String value = attempt.get(20, TimeUnit.SECONDS);
                if (!value.isEmpty()) winners.add(value);
            }
            assertEquals(1, winners.size());
            verify(target, 5, 2, winners.get(0));
            byte[] before = Files.readAllBytes(target);
            assertThrows(FileAlreadyExistsException.class,
                    () -> writer.writeOnce(target, shipments(1, "other"), 2));
            assertArrayEquals(before, Files.readAllBytes(target));
            try (var files = Files.list(work)) {
                assertEquals(List.of(target), files.toList());
            }
        } finally {
            pool.shutdownNow();
            assertTrue(pool.awaitTermination(10, TimeUnit.SECONDS));
        }
        System.out.println("PASS two writers: one winner, no mixed rows, retry preserved bytes");
    }

    @Test
    @EnabledIfSystemProperty(named = "shipment.full", matches = "true")
    void realXlsxBoundary() throws Exception {
        try (var book = new SXSSFWorkbook(8)) {
            var sheet = book.createSheet();
            assertThrows(IllegalArgumentException.class, () -> sheet.createRow(1_048_576));
        }
        Path exact = work.resolve("exact.xlsx");
        writer.writeOnce(exact, shipments(1_048_575, "east"));
        verify(exact, 1_048_575, 1_048_575, "east");
        System.out.println("PASS XLSX 1048575 details, one header, no empty tail sheet");

        Path target = work.resolve("full.xlsx");
        writer.writeOnce(target, shipments(1_048_577, "east"));
        verify(target, 1_048_577, 1_048_575, "east");
        System.out.println("PASS XLSX 1048575 + 2 details, two headers, all 1048577 text IDs and parcels");
    }

    // Read the actual package in workbook order. Never materialize a million rows in XSSF.
    private static void verify(Path file, int total, int capacity, String depot) throws Exception {
        try (var pkg = OPCPackage.open(file.toFile(), PackageAccess.READ)) {
            var sheets = (XSSFReader.SheetIterator) new XSSFReader(pkg).getSheetsData();
            int seen = 0;
            int number = 0;
            while (sheets.hasNext()) {
                try (var input = sheets.next()) {
                    number++;
                    assertEquals(number == 1 ? "shipments" : "shipments-" + number, sheets.getSheetName());
                    int expected = Math.min(capacity, total - seen);
                    checkRows(input, seen, expected, depot);
                    seen += expected;
                }
            }
            assertEquals(Math.max(1, (total + capacity - 1) / capacity), number);
            assertEquals(total, seen);
        }
    }

    // This fixture emits inline strings and numeric parcel counts. Check types before values.
    private static void checkRows(InputStream input, int offset, int expected, String depot) throws Exception {
        var factory = XMLInputFactory.newFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        XMLStreamReader xml = factory.createXMLStreamReader(input);
        String[] header = {"运单号", "仓库", "包裹数"};
        int row = 0;
        boolean inCell = false;
        int column = 0;
        try {
            while (xml.hasNext()) {
                int event = xml.next();
                if (event == XMLStreamConstants.END_ELEMENT) {
                    if (xml.getLocalName().equals("row")) assertEquals(3, column);
                    if (xml.getLocalName().equals("c")) assertFalse(inCell, "empty cell");
                }
                if (event != XMLStreamConstants.START_ELEMENT) continue;
                switch (xml.getLocalName()) {
                    case "row" -> {
                        column = 0;
                        row++;
                        assertEquals(Integer.toString(row), xml.getAttributeValue(null, "r"));
                    }
                    case "c" -> {
                        inCell = true;
                        assertTrue(column < 3);
                        assertEquals("ABC".charAt(column) + Integer.toString(row), xml.getAttributeValue(null, "r"));
                        assertEquals(row == 1 || column < 2 ? "inlineStr" : "n", xml.getAttributeValue(null, "t"));
                    }
                    case "t", "v" -> {
                        assertTrue(inCell);
                        inCell = false;
                        String value = xml.getElementText();
                        int i = offset + row - 1;
                        if (row == 1) assertEquals(header[column], value);
                        else if (column == 0) assertEquals("000123456789" + (10_000_000 + i), value);
                        else if (column == 1) assertEquals(depot, value);
                        else assertEquals(1 + i % 4, Double.parseDouble(value));
                        column++;
                    }
                    case "f" -> fail("unexpected formula");
                }
            }
            assertEquals(expected + 1, row);
        } finally {
            xml.close();
        }
    }
}
