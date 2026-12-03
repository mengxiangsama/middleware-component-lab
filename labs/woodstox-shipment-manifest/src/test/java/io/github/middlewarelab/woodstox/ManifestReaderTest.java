package io.github.middlewarelab.woodstox;

import org.junit.jupiter.api.Test;

import javax.xml.stream.XMLStreamException;
import java.io.ByteArrayInputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ManifestReaderTest {
    private final ManifestReader reader = new ManifestReader();

    @Test
    void stagesTwoRecordsAtATimeAndPublishesAfterTheDocumentEnds() throws Exception {
        List<List<ManifestReader.Shipment>> stagedBatches = new ArrayList<>();
        List<Integer> publishedBatchCounts = new ArrayList<>();
        try (InputStream input = getClass().getResourceAsStream("/shipment-manifest.xml")) {
            assertNotNull(input);
            importManifest(input, stagedBatches::add, () -> publishedBatchCounts.add(stagedBatches.size()));
        }

        assertEquals(List.of(
                List.of(new ManifestReader.Shipment("S101", 2), new ManifestReader.Shipment("S102", 1)),
                List.of(new ManifestReader.Shipment("S103", 4), new ManifestReader.Shipment("S104", 3)),
                List.of(new ManifestReader.Shipment("S105", 2))
        ), stagedBatches);
        assertEquals(List.of(3), publishedBatchCounts);
        System.out.println("Batch sizes: " + stagedBatches.stream().map(List::size).toList());
        assertEquals(12, stagedBatches.stream().flatMap(List::stream).mapToInt(ManifestReader.Shipment::pieces).sum());
    }

    @Test
    void truncatedManifestCanLeaveStagingRowsButNeverPublishesTheImport() {
        var stagedBatches = new ArrayList<List<ManifestReader.Shipment>>();
        var publishedImports = new ArrayList<String>();
        InputStream input = xml("""
                <manifest xmlns="urn:example:shipment-manifest:1">
                  <shipment id="S101" pieces="2"/>
                  <shipment id="S102" pieces="1"/>
                  <shipment id="S103" pieces="4">
                """);

        var error = assertThrows(XMLStreamException.class, () -> {
            try (input) {
                importManifest(input, stagedBatches::add, () -> publishedImports.add("warehouse-import-1"));
            }
        });
        assertTrue(error.getLocation().getLineNumber() >= 4);
        assertEquals(List.of(List.of(
                new ManifestReader.Shipment("S101", 2), new ManifestReader.Shipment("S102", 1)
        )), stagedBatches);
        assertTrue(publishedImports.isEmpty());
        System.out.println("Truncated manifest: staged records=2, published imports=0");
    }

    @Test
    void reportsTheRowWhenPieceCountIsInvalid() throws Exception {
        try (InputStream input = xml("""
                <manifest xmlns="urn:example:shipment-manifest:1">
                  <shipment id="S101" pieces="0"/>
                </manifest>
                """)) {
            List<ManifestReader.Shipment> staged = new ArrayList<>();
            var error = assertThrows(XMLStreamException.class, () -> reader.read(input, staged::add));
            assertTrue(error.getMessage().contains("Pieces must be positive for S101"));
            assertEquals(2, error.getLocation().getLineNumber());
            assertTrue(staged.isEmpty());
        }
    }

    private void importManifest(InputStream input, Consumer<List<ManifestReader.Shipment>> stageBatch,
                                Runnable markReady) throws XMLStreamException {
        List<ManifestReader.Shipment> batch = new ArrayList<>(2);
        reader.read(input, shipment -> {
            batch.add(shipment);
            if (batch.size() == 2) {
                stageBatch.accept(List.copyOf(batch));
                batch.clear();
            }
        });
        if (!batch.isEmpty()) {
            stageBatch.accept(List.copyOf(batch));
        }
        markReady.run();
    }

    private static InputStream xml(String text) {
        return new ByteArrayInputStream(text.getBytes(StandardCharsets.UTF_8));
    }
}
