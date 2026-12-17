package io.github.middlewarelab.poishipment;

import io.github.middlewarelab.poishipment.ShipmentSheet.Shipment;
import org.apache.poi.xssf.streaming.SXSSFWorkbook;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.junit.jupiter.api.io.TempDir;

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

    // Read every row from the completed package. Never materialize a million rows in XSSF.
    private static void verify(Path file, int total, int capacity, String depot) throws Exception {
        int[] seen = {0};
        ShipmentReader.read(file, capacity, row -> {
            int i = ++seen[0];
            assertEquals("000123456789" + (10_000_000 + i), row.shipmentId());
            assertEquals(depot, row.warehouse());
            assertEquals(1 + i % 4, row.parcels());
        });
        assertEquals(total, seen[0]);
    }
}
