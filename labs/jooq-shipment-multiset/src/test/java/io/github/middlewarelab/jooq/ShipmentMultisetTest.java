package io.github.middlewarelab.jooq;

import org.h2.tools.RunScript;
import org.jooq.ExecuteListener;
import org.jooq.SQLDialect;
import org.jooq.impl.DefaultConfiguration;
import org.junit.jupiter.api.Test;

import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.DriverManager;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ShipmentMultisetTest {
    @Test
    void fetchesEachShipmentWithItsOrderedLinesInOneStatement() throws Exception {
        List<String> executedSql = new ArrayList<>();
        try (Connection connection = DriverManager.getConnection("jdbc:h2:mem:");
             InputStreamReader schema = new InputStreamReader(
                     getClass().getResourceAsStream("/shipments.sql"), StandardCharsets.UTF_8)) {
            RunScript.execute(connection, schema);
            DefaultConfiguration configuration = new DefaultConfiguration();
            configuration.set(connection);
            configuration.set(SQLDialect.H2);
            configuration.set(ExecuteListener.onExecuteStart(context -> executedSql.add(context.sql())));

            List<ShipmentMultiset.Shipment> shipments = new ShipmentMultiset(configuration.dsl()).findShipments();

            assertEquals(List.of(
                    new ShipmentMultiset.Shipment(101, "east", List.of(
                            new ShipmentMultiset.Line("TAPE", 3),
                            new ShipmentMultiset.Line("TAPE", 3),
                            new ShipmentMultiset.Line("BOX", 2),
                            new ShipmentMultiset.Line("PAD", 1)
                    )),
                    new ShipmentMultiset.Shipment(102, "west", List.of(new ShipmentMultiset.Line("LABEL", 1))),
                    new ShipmentMultiset.Shipment(103, "east", List.of())
            ), shipments);
            assertEquals(1, executedSql.size(), "prepared query executions after schema and seed");
            System.out.println("Statements executed: " + executedSql.size());
            System.out.println("H2 SQL: " + executedSql.getFirst());
            shipments.forEach(System.out::println);
        }
    }
}
