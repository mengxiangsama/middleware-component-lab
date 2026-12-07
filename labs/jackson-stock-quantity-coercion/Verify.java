import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.MapperFeature;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.core.JacksonException;

class Verify {
    record Stock(String sku, int units) {}

    static final JsonMapper DEFAULT = JsonMapper.builder().build();
    static final JsonMapper STRICT = JsonMapper.builder()
        .disable(MapperFeature.ALLOW_COERCION_OF_SCALARS)
        .disable(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
        .enable(DeserializationFeature.FAIL_ON_MISSING_CREATOR_PROPERTIES)
        .enable(DeserializationFeature.FAIL_ON_NULL_CREATOR_PROPERTIES)
        .enable(DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES)
        .build();

    static Stock importStock(String payload, Stock last) {
        final Stock incoming = STRICT.readValue(payload, Stock.class);
        if (!last.sku().equals(incoming.sku()) || incoming.units() < 0) {
            throw new IllegalArgumentException("invalid SKU or negative stock");
        }
        return incoming;
    }

    static void equals(Object expected, Object actual) {
        if (!expected.equals(actual)) throw new AssertionError("expected=" + expected + "; got=" + actual);
    }

    public static void main(String[] args) {
        var fractional = """
            {"sku":"000021","units":3.75}
            """;
        var textual = """
            {"sku":"000021","units":"5"}
            """;
        equals(3, DEFAULT.readValue(fractional, Stock.class).units());
        equals(5, DEFAULT.readValue(textual, Stock.class).units());
        Stock last = new Stock("000021", 7);
        String[] bad = {fractional, textual, """
            {"sku":"000021"}
            """, """
            {"sku":"000021","units":null}
            """, """
            {"sku":"000021","units":2147483648}
            """, """
            {"sku":"000021","units":-1}
            """};
        for (String sample : bad) {
            boolean rejected = false;
            try {
                last = importStock(sample, last);
            } catch (JacksonException | IllegalArgumentException expected) {
                rejected = true;
            }
            if (!rejected) throw new AssertionError("incorrectly accepted " + sample);
            equals(new Stock("000021", 7), last);
        }
        last = importStock("""
            {"sku":"000021","units":0}
            """, last);
        equals(new Stock("000021", 0), last);
        System.out.println("Jackson " + STRICT.version() + ": default accepts fractional=3 and text=5");
        System.out.println("strict mapping + domain guard rejects 6 invalid inputs, retains 7; integer 0 applied");
    }
}
