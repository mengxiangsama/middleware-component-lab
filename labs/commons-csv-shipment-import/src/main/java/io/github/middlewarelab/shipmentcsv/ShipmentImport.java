package io.github.middlewarelab.shipmentcsv;

import org.apache.commons.csv.CSVFormat;
import org.apache.commons.csv.DuplicateHeaderMode;
import org.apache.commons.io.ByteOrderMark;
import org.apache.commons.io.input.BOMInputStream;

import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.math.BigDecimal;
import java.nio.file.Path;
import java.nio.charset.CodingErrorAction;
import java.util.ArrayList;
import java.util.List;

import static java.nio.charset.StandardCharsets.UTF_8;

public class ShipmentImport {
    private static final List<String> REQUIRED_HEADERS = List.of("shipment_id", "fee_cny", "note");
    private static final CSVFormat FORMAT = CSVFormat.RFC4180.builder()
            .setHeader()
            .setDuplicateHeaderMode(DuplicateHeaderMode.DISALLOW)
            .get();

    public record ShipmentCharge(String shipmentId, BigDecimal feeCny, String note) {
    }

    public List<ShipmentCharge> read(Path file) throws IOException {
        try (var reader = new InputStreamReader(BOMInputStream.builder()
                .setPath(file)
                .setByteOrderMarks(ByteOrderMark.UTF_8)
                .setInclude(false)
                .get(), UTF_8.newDecoder()
                        .onMalformedInput(CodingErrorAction.REPORT)
                        .onUnmappableCharacter(CodingErrorAction.REPORT));
             var parser = FORMAT.parse(reader)) {
            var headers = parser.getHeaderMap();
            for (String required : REQUIRED_HEADERS) {
                if (!headers.containsKey(required)) {
                    throw new IllegalArgumentException("Missing required CSV header: " + required);
                }
            }

            var charges = new ArrayList<ShipmentCharge>();
            for (var row : parser) {
                if (!row.isConsistent()) {
                    throw new IllegalArgumentException("Column count does not match header at record "
                            + row.getRecordNumber());
                }
                charges.add(new ShipmentCharge(row.get("shipment_id"),
                        new BigDecimal(row.get("fee_cny")), row.get("note")));
            }
            return List.copyOf(charges);
        } catch (UncheckedIOException failure) {
            // Commons CSV wraps I/O failures while the iterator is advancing.
            throw failure.getCause();
        }
    }
}
