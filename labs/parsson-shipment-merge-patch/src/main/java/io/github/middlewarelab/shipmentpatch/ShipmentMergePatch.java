package io.github.middlewarelab.shipmentpatch;

import jakarta.json.Json;
import jakarta.json.JsonArray;
import jakarta.json.JsonObject;
import jakarta.json.JsonString;
import jakarta.json.JsonValue;

import java.util.Set;

public final class ShipmentMergePatch {
    private static final Set<String> CHANNELS = Set.of("SMS", "EMAIL", "PUSH");

    private ShipmentMergePatch() {
    }

    public static JsonObject apply(JsonObject current, JsonValue request) {
        if (!(request instanceof JsonObject patch)) {
            throw new IllegalArgumentException("Shipment patch must be a JSON object");
        }

        for (var field : patch.entrySet()) {
            JsonValue value = field.getValue();
            boolean valid = switch (field.getKey()) {
                case "deliveryInstructions" ->
                        value instanceof JsonString || value.getValueType() == JsonValue.ValueType.NULL;
                case "notificationChannels" ->
                        value instanceof JsonArray channels && channels.stream().allMatch(channel ->
                                channel instanceof JsonString name && CHANNELS.contains(name.getString()));
                default -> throw new IllegalArgumentException("Field cannot be updated: " + field.getKey());
            };
            if (!valid) {
                throw new IllegalArgumentException("Invalid field value: " + field.getKey());
            }
        }

        return Json.createMergePatch(patch).apply(current).asJsonObject();
    }
}
