import com.fasterxml.jackson.annotation.JsonAlias;
import tools.jackson.core.JacksonException;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import java.util.Set;

class Verify {
    static final JsonMapper JSON = JsonMapper.builder()
        .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
        .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
        .build();

    static class AliasOnly {
        @JsonAlias("shipment_id")
        public String shipmentId;
    }

    record Shipment(String shipmentId) {}

    static Shipment readShipment(String document) {
        var node = JSON.readTree(document);
        if (!node.isObject()) throw new IllegalArgumentException("expected an object");
        for (var field : node.propertyNames()) {
            if (!Set.of("shipment_id", "shipmentId").contains(field)) {
                throw new IllegalArgumentException("unknown field");
            }
        }
        String oldId = text(node.get("shipment_id"));
        String newId = text(node.get("shipmentId"));
        if (oldId != null && newId != null && !oldId.equals(newId)) {
            throw new IllegalArgumentException("conflicting shipment IDs");
        }
        if (oldId == null && newId == null) throw new IllegalArgumentException("missing ID");
        return new Shipment(newId == null ? oldId : newId);
    }

    static String text(JsonNode node) {
        if (node == null) return null;
        if (!node.isString() || node.asString().isBlank()) {
            throw new IllegalArgumentException("ID must be a nonblank string");
        }
        return node.asString();
    }

    static void check(boolean ok, String error) {
        if (!ok) throw new AssertionError(error);
    }

    public static void main(String[] args) {
        String first = "{\"shipment_id\":\"000123-1\",\"shipmentId\":\"000124-1\"}";
        String reverse = "{\"shipmentId\":\"000124-1\",\"shipment_id\":\"000123-1\"}";
        check(JSON.readValue(first, AliasOnly.class).shipmentId.equals("000124-1"), "alias only (forward)");
        check(JSON.readValue(reverse, AliasOnly.class).shipmentId.equals("000123-1"), "alias only (reverse)");

        int accepted = 0;
        for (String input : new String[]{
                "{\"shipment_id\":\"000123-1\"}", "{\"shipmentId\":\"000123-1\"}",
                "{\"shipment_id\":\"000123-1\",\"shipmentId\":\"000123-1\"}"}) {
            var result = readShipment(input);
            check(result.shipmentId().equals("000123-1"), "string ID altered");
            var encoded = JSON.readTree(JSON.writeValueAsString(result));
            check(encoded.size() == 1 && encoded.get("shipmentId").asString().equals("000123-1"),
                  "missing canonical output");
            accepted++;
        }
        int rejected = 0;
        for (String input : new String[]{first, reverse, "{\"shipmentId\":123}",
                 "{\"shipmentId\":null}", "{}",
                 "{\"shipmentId\":\"000123-1\",\"shipmentId\":\"000123-1\"}",
                 "{\"shipmentId\":\"000123-1\"} {}",
                 "{\"shipmentId\":\"000123-1\",\"orderId\":\"99\"}"}) {
            try {
                readShipment(input);
                throw new AssertionError("unacceptable payload reached the business boundary");
            } catch (JacksonException | IllegalArgumentException expected) {
                rejected++;
            }
        }
        check(accepted == 3 && rejected == 8, "unexpected outcomes");
        System.out.println("alias-only: last assignment won for both orders; guarded: accepted=3 rejected=8");
    }
}
