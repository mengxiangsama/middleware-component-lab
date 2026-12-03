package io.github.middlewarelab.ordereventschema;

import com.networknt.schema.Error;
import com.networknt.schema.InputFormat;
import com.networknt.schema.Schema;
import com.networknt.schema.SchemaRegistry;
import com.networknt.schema.SpecificationVersion;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class OrderEventSchemaTest {
    @Test
    void publishesPickupAndShipmentEventsOnlyWhenTheirSchemaValidationPasses() throws IOException {
        var registry = SchemaRegistry.withDefaultDialect(SpecificationVersion.DRAFT_2020_12);
        Schema schema;
        try (var stream = Objects.requireNonNull(
                OrderEventSchemaTest.class.getResourceAsStream("/order-fulfillment.schema.json"),
                "missing order fulfillment schema")) {
            schema = registry.getSchema(stream, InputFormat.JSON);
        }
        var sent = new ArrayList<String>();

        String pickup = """
                {"orderId":"order-101","fulfillmentMethod":"PICKUP"}
                """;
        String shipment = """
                {
                  "orderId": "order-102",
                  "fulfillmentMethod": "SHIP",
                  "shippingAddress": {"city":"Shanghai","line1":"Example Road 8"}
                }
                """;
        assertTrue(validateAndPublish(schema, pickup, sent::add).isEmpty());
        assertTrue(validateAndPublish(schema, shipment, sent::add).isEmpty());

        String missingAddress = """
                {"orderId":"order-103","fulfillmentMethod":"SHIP"}
                """;
        assertDiagnostic(validateAndPublish(schema, missingAddress, sent::add),
                "required", "", "shippingAddress");

        String unknownEventField = """
                {"orderId":"order-104","fulfillmentMethod":"PICKUP","shipmentNote":"example"}
                """;
        assertDiagnostic(validateAndPublish(schema, unknownEventField, sent::add),
                "additionalProperties", "", "shipmentNote");

        String unknownAddressField = """
                {
                  "orderId": "order-105",
                  "fulfillmentMethod": "SHIP",
                  "shippingAddress": {"city":"Shanghai","line1":"Example Road 8","cityCode":"example"}
                }
                """;
        assertDiagnostic(validateAndPublish(schema, unknownAddressField, sent::add),
                "additionalProperties", "/shippingAddress", "cityCode");

        assertEquals(List.of(pickup, shipment), sent);
        System.out.printf("Publisher invoked %d times, for valid PICKUP and SHIP events%n", sent.size());
    }

    private static List<Error> validateAndPublish(Schema schema, String json, Consumer<String> publisher) {
        var errors = schema.validate(json, InputFormat.JSON);
        if (errors.isEmpty()) {
            publisher.accept(json);
        }
        return errors;
    }

    private static void assertDiagnostic(List<Error> errors, String keyword, String location, String property) {
        assertEquals(1, errors.size(), errors.toString());
        var error = errors.get(0);
        assertEquals(keyword, error.getKeyword());
        assertEquals(location, error.getInstanceLocation().toString());
        assertEquals(property, error.getProperty());
        System.out.printf("Rejected %s at %s for property %s%n",
                error.getKeyword(), location.isEmpty() ? "(root)" : location, error.getProperty());
    }
}
