package io.github.middlewarelab.shipmentcalcite;

import org.apache.calcite.jdbc.CalciteConnection;
import org.apache.calcite.sql.SqlKind;
import org.junit.jupiter.api.Test;

import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class ShipmentTableTest {
    private final ShipmentTable table = new ShipmentTable(List.of(
            new ShipmentTable.Shipment("SHP-101", "east", 1),
            new ShipmentTable.Shipment("SHP-102", "east", 3),
            new ShipmentTable.Shipment("SHP-103", "east", 5),
            new ShipmentTable.Shipment("SHP-201", "west", 8),
            new ShipmentTable.Shipment("SHP-202", "west", 2)
    ));

    @Test
    void removesAStandaloneWarehouseEqualityAfterTheScanAppliesIt() throws SQLException {
        var results = query("""
                SELECT SHIPMENT_ID FROM SHIPMENTS
                WHERE WAREHOUSE = 'east'
                ORDER BY SHIPMENT_ID
                """);

        var scan = table.lastScan();
        assertEquals(List.of(SqlKind.EQUALS), scan.incoming());
        assertEquals("east", scan.warehouse());
        assertEquals(List.of(), scan.remaining());
        assertEquals(List.of("SHP-101", "SHP-102", "SHP-103"), scan.emittedIds());
        assertEquals(scan.emittedIds(), results);
        System.out.printf("Applied warehouse=%s; residual=%s; JDBC returned=%s%n",
                scan.warehouse(), scan.remaining(), results);
    }

    @Test
    void usesWarehouseToNarrowTheScanAndLeavesTheWholeConjunctionToCalcite() throws SQLException {
        var results = query("""
                SELECT SHIPMENT_ID FROM SHIPMENTS
                WHERE WAREHOUSE = 'east' AND PARCELS > 2
                ORDER BY SHIPMENT_ID
                """);

        var scan = table.lastScan();
        assertEquals(List.of(SqlKind.AND), scan.incoming());
        assertEquals("east", scan.warehouse());
        assertEquals(List.of("SHP-102", "SHP-103"), results);
        assertEquals(List.of(SqlKind.AND), scan.remaining());
        assertEquals(List.of("SHP-101", "SHP-102", "SHP-103"), scan.emittedIds());
        System.out.printf("Prefiltered warehouse=%s; residual=%s; scan emitted=%s; JDBC returned=%s%n",
                scan.warehouse(), scan.remaining(), scan.emittedIds(), results);
    }

    @Test
    void givesEqualityOnAnotherColumnBackToCalcite() throws SQLException {
        var results = query("""
                SELECT SHIPMENT_ID FROM SHIPMENTS
                WHERE SHIPMENT_ID = 'SHP-201'
                """);

        var scan = table.lastScan();
        assertNull(scan.warehouse());
        assertEquals(List.of(SqlKind.EQUALS), scan.remaining());
        assertEquals(5, scan.emittedIds().size());
        assertEquals(List.of("SHP-201"), results);
        System.out.printf("Shipment ID equality remains=%s; scan rows=%d; JDBC returned=%s%n",
                scan.remaining(), scan.emittedIds().size(), results);
    }

    private List<String> query(String sql) throws SQLException {
        try (var connection = DriverManager.getConnection("jdbc:calcite:");
             var statement = connection.createStatement()) {
            connection.unwrap(CalciteConnection.class).getRootSchema().add("SHIPMENTS", table);
            try (var result = statement.executeQuery(sql)) {
                var ids = new ArrayList<String>();
                while (result.next()) {
                    ids.add(result.getString(1));
                }
                return ids;
            }
        }
    }
}
