package io.github.middlewarelab.shipmentpatch;

import jakarta.json.Json;
import jakarta.json.JsonObject;
import jakarta.json.JsonValue;
import jakarta.json.spi.JsonProvider;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

import java.io.StringReader;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ShipmentMergePatchTest {
    private static final JsonObject CURRENT = parse("""
            {
              "shipmentId": "SHP-42",
              "warehouseId": "east",
              "status": "PACKING",
              "deliveryInstructions": "Leave at reception",
              "notificationChannels": ["SMS", "EMAIL"]
            }
            """).asJsonObject();

    @BeforeAll
    static void usesParssonProvider() {
        assertEquals("org.eclipse.parsson.JsonProviderImpl", JsonProvider.provider().getClass().getName());
    }

    @Test
    void preservesOmittedInstructionsAndReplacesTheWholeArray() {
        JsonObject updated = apply("""
                {"notificationChannels":["PUSH"]}
                """);

        assertEquals(Json.createObjectBuilder(CURRENT)
                .add("notificationChannels", Json.createArrayBuilder().add("PUSH"))
                .build(), updated);
        System.out.println("Omitted instructions kept; channels replaced: " + updated.getJsonArray("notificationChannels"));
    }

    @Test
    void removesExplicitNullAndKeepsAnExplicitEmptyArray() {
        JsonObject updated = apply("""
                {"deliveryInstructions":null,"notificationChannels":[]}
                """);

        assertFalse(updated.containsKey("deliveryInstructions"));
        assertEquals(Json.createObjectBuilder(CURRENT)
                .remove("deliveryInstructions")
                .add("notificationChannels", Json.createArrayBuilder())
                .build(), updated);
        assertEquals("Leave at reception", CURRENT.getString("deliveryInstructions"));
        assertEquals(2, CURRENT.getJsonArray("notificationChannels").size());
        System.out.println("Explicit null removed instructions; empty channels retained");
    }

    @Test
    void updatesSuppliedInstructionsAndPreservesOmittedChannels() {
        JsonObject updated = apply("""
                {"deliveryInstructions":"Use east entrance"}
                """);

        assertEquals(Json.createObjectBuilder(CURRENT)
                .add("deliveryInstructions", "Use east entrance")
                .build(), updated);
    }

    @ParameterizedTest
    @ValueSource(strings = {"shipmentId", "warehouseId", "status", "extraField"})
    void rejectsFieldsOutsideTheAllowlist(String field) {
        String patch = Json.createObjectBuilder()
                .add("deliveryInstructions", "Use east entrance")
                .add(field, "replacement")
                .build()
                .toString();

        assertEquals("Field cannot be updated: " + field,
                assertThrows(IllegalArgumentException.class, () -> apply(patch)).getMessage());
    }

    @ParameterizedTest
    @CsvSource(delimiter = '|', textBlock = """
            {"deliveryInstructions":17}              | deliveryInstructions
            {"notificationChannels":null}            | notificationChannels
            {"notificationChannels":["FAX"]}         | notificationChannels
            {"notificationChannels":[17]}            | notificationChannels
            """)
    void rejectsInvalidValues(String patch, String field) {
        assertEquals("Invalid field value: " + field,
                assertThrows(IllegalArgumentException.class, () -> apply(patch)).getMessage());
    }

    @Test
    void rejectsWholeResourceReplacement() {
        assertEquals("Shipment patch must be a JSON object",
                assertThrows(IllegalArgumentException.class, () -> apply("[]")).getMessage());
    }

    private static JsonObject apply(String patch) {
        return ShipmentMergePatch.apply(CURRENT, parse(patch));
    }

    private static JsonValue parse(String document) {
        try (var reader = Json.createReader(new StringReader(document))) {
            return reader.readValue();
        }
    }
}
