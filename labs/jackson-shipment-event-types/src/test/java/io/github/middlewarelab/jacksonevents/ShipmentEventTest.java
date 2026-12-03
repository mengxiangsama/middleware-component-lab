package io.github.middlewarelab.jacksonevents;

import com.fasterxml.jackson.annotation.JsonSubTypes;
import com.fasterxml.jackson.annotation.JsonTypeInfo;
import org.junit.jupiter.api.Test;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.exc.InvalidTypeIdException;
import tools.jackson.databind.json.JsonMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ShipmentEventTest {
    private final JsonMapper mapper = JsonMapper.builder().build();

    @Test
    void readsTwoTypedEventsFromOneShipmentTopic() {
        String batch = """
                [
                  {"eventType":"shipment.packed", "shipmentId":"S-42", "cartons":3},
                  {"eventType":"shipment.handed-over", "shipmentId":"S-42", "carrier":"east-courier"}
                ]
                """;
        List<ShipmentEvent> events = mapper.readValue(batch, new TypeReference<List<ShipmentEvent>>() {});
        assertEquals(List.of(new ShipmentPacked("S-42", 3),
                new ShipmentHandedOver("S-42", "east-courier")), events);

        String outgoing = mapper.writerFor(ShipmentEvent.class).writeValueAsString(events.get(0));
        assertEquals("shipment.packed", mapper.readTree(outgoing).get("eventType").asString());
        assertEquals(events.get(0), mapper.readValue(outgoing, ShipmentEvent.class));
        System.out.println("Event payload: " + outgoing);
    }

    @Test
    void rejectsUnregisteredEventTypesDuringDeserialization() {
        var unknown = assertThrows(InvalidTypeIdException.class,
                () -> mapper.readValue("""
                        {"eventType":"shipment.rerouted","shipmentId":"S-42"}
                        """, ShipmentEvent.class));
        assertEquals("shipment.rerouted", unknown.getTypeId());

        assertThrows(InvalidTypeIdException.class,
                () -> mapper.readValue("""
                        {"shipmentId":"S-42","cartons":3}
                        """, ShipmentEvent.class));
    }

    @JsonTypeInfo(use = JsonTypeInfo.Id.NAME, property = "eventType")
    @JsonSubTypes({
            @JsonSubTypes.Type(value = ShipmentPacked.class, name = "shipment.packed"),
            @JsonSubTypes.Type(value = ShipmentHandedOver.class, name = "shipment.handed-over")
    })
    sealed interface ShipmentEvent permits ShipmentPacked, ShipmentHandedOver {
        String shipmentId();
    }

    record ShipmentPacked(String shipmentId, int cartons) implements ShipmentEvent {}

    record ShipmentHandedOver(String shipmentId, String carrier) implements ShipmentEvent {}
}
