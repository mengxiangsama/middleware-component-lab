package io.github.middlewarelab.shipmentcsv;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentImportTest {
    @TempDir
    Path temp;

    private final ShipmentImport shipmentImport = new ShipmentImport();

    @Test
    void readsUtf8BomAndUsesHeaderNamesForMultilineRecordsAndExactFees() throws Exception {
        var fixture = Path.of(getClass().getResource("/shipments-utf8-bom.csv").toURI());
        try (var raw = Files.newInputStream(fixture)) {
            assertArrayEquals(new byte[]{(byte) 0xEF, (byte) 0xBB, (byte) 0xBF}, raw.readNBytes(3));
        }

        var rows = shipmentImport.read(fixture);

        assertEquals(List.of(
                new ShipmentImport.ShipmentCharge("SHP-42", new BigDecimal("0.10"), "大件,易碎\n请放一楼"),
                new ShipmentImport.ShipmentCharge("SHP-43", new BigDecimal("0.20"), "冷链")), rows);
        var total = rows.stream().map(ShipmentImport.ShipmentCharge::feeCny)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
        assertEquals(new BigDecimal("0.30"), total);
        System.out.printf("UTF-8 BOM, reordered headers and multiline note verified: %d shipments, total=%s CNY%n",
                rows.size(), total.toPlainString());
    }

    @Test
    void rejectsDuplicateHeaderBeforeReadingInvalidMoney() throws IOException {
        var file = Files.writeString(temp.resolve("duplicate.csv"),
                "shipment_id,fee_cny,fee_cny,note\nSHP-42,not-money,also-not-money,示例\n");

        var failure = assertThrows(IllegalArgumentException.class, () -> shipmentImport.read(file));

        assertTrue(failure.getMessage().contains("duplicate name"));
        assertTrue(failure.getMessage().contains("fee_cny"));
        System.out.println("Rejected header: " + failure.getMessage());
    }

    @Test
    void rejectsMissingHeaderBeforeReadingInvalidMoney() throws IOException {
        var file = Files.writeString(temp.resolve("missing.csv"),
                "shipment_id,other_fee,note\nSHP-42,not-money,示例\n");

        var failure = assertThrows(IllegalArgumentException.class, () -> shipmentImport.read(file));

        assertEquals("Missing required CSV header: fee_cny", failure.getMessage());
        System.out.println("Rejected header: " + failure.getMessage());
    }
}
