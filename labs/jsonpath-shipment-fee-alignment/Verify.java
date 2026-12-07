import com.jayway.jsonpath.Configuration;
import com.jayway.jsonpath.JsonPath;
import com.jayway.jsonpath.Option;
import com.jayway.jsonpath.PathNotFoundException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

class Verify {
    static final String SNAPSHOT = """
        { "shipments": [
          {"shipment_id":"000042","fee_cents":1190},
          {"shipment_id":"000043"},
          {"shipment_id":"000044","fee_cents":null},
          {"shipment_id":"000045","fee_cents":0}
        ] }
        """;
    static final String PATH = "$.shipments[*].fee_cents";

    static void require(boolean ok, Object evidence) {
        if (!ok) throw new AssertionError(evidence);
    }

    public static void main(String[] args) {
        var parsed = JsonPath.parse(SNAPSHOT);
        List<Object> amounts = parsed.read(PATH);
        require(amounts.equals(Arrays.asList(1190, null, 0)), amounts);
        var padded = Configuration.defaultConfiguration().addOptions(Option.DEFAULT_PATH_LEAF_TO_NULL);
        List<Object> fields = JsonPath.using(padded).parse(SNAPSHOT).read(PATH);
        require(fields.equals(Arrays.asList(1190, null, null, 0)), fields);
        var strict = Configuration.defaultConfiguration().addOptions(Option.REQUIRE_PROPERTIES);
        try {
            JsonPath.using(strict).parse(SNAPSHOT).read(PATH);
            throw new AssertionError("missing leaf not detected");
        } catch (PathNotFoundException expected) {
            // This is a path-existence check, not a type, uniqueness or non-null assertion.
        }

        List<Map<String, Object>> rows = parsed.read("$.shipments[*]");
        Map<String, Object> ledger = new LinkedHashMap<>();
        List<String> missing = new ArrayList<>();
        for (var row : rows) {
            Object id = row.get("shipment_id");
            require(id instanceof String text && !text.isBlank(), row);
            String key = (String) id;
            require(!ledger.containsKey(key) && !missing.contains(key), row);
            if (!row.containsKey("fee_cents")) {
                missing.add(key);
                continue;
            }
            Object fee = row.get("fee_cents");
            require(fee == null || fee instanceof Integer number && number >= 0, row);
            ledger.put(key, fee);
        }
        require(missing.equals(List.of("000043")), missing);
        require(ledger.size() == 3 && ledger.get("000042").equals(1190)
                && ledger.containsKey("000044") && ledger.get("000044") == null
                && ledger.get("000045").equals(0), ledger);
        System.out.printf("rows=%s default=%s padded=%s strict_rejected=true missing_ids=%s aligned=%s%n",
                rows.size(), amounts, fields, missing, ledger);
    }
}
