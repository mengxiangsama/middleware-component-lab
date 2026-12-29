import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.MapperFeature;
import tools.jackson.databind.cfg.CoercionAction;
import tools.jackson.databind.cfg.CoercionInputShape;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.core.JacksonException;
import tools.jackson.core.StreamReadFeature;

class Verify {
    record Stock(String sku, int units) {}

    static final JsonMapper DEFAULT = JsonMapper.builder().build();
    static final JsonMapper STRICT = JsonMapper.builder()
        .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
        .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
        .disable(MapperFeature.ALLOW_COERCION_OF_SCALARS)
        .withCoercionConfig(String.class, config -> config
            .setCoercion(CoercionInputShape.Integer, CoercionAction.Fail)
            .setCoercion(CoercionInputShape.Float, CoercionAction.Fail)
            .setCoercion(CoercionInputShape.Boolean, CoercionAction.Fail))
        .disable(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
        .enable(DeserializationFeature.FAIL_ON_MISSING_CREATOR_PROPERTIES)
        .enable(DeserializationFeature.FAIL_ON_NULL_CREATOR_PROPERTIES)
        .enable(DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES)
        .build();

    static Stock importStock(String payload, Stock last) {
        final Stock incoming = STRICT.readValue(payload, Stock.class);
        if (incoming == null) throw new IllegalArgumentException("missing stock snapshot");
        if (!last.sku().equals(incoming.sku()) || incoming.units() < 0) {
            throw new IllegalArgumentException("invalid SKU or negative stock");
        }
        return incoming;
    }

    static void equals(Object expected, Object actual) {
        if (!expected.equals(actual)) throw new AssertionError("expected=" + expected + "; got=" + actual);
    }

    static void verifyTextSku() {
        // Compare identical spellings so a different-SKU guard cannot mask coercion.
        for (String sku : new String[]{"21", "21.5", "true"}) {
            Stock current = new Stock(sku, 7);
            String malformed = "{\"sku\":" + sku + ",\"units\":0}";
            try {
                importStock(malformed, current);
                throw new AssertionError("non-text SKU accepted: " + malformed);
            } catch (JacksonException expected) {
                equals(7, current.units());
            }
            String valid = "{\"sku\":\"" + sku + "\",\"units\":0}";
            equals(new Stock(sku, 0), importStock(valid, current));
        }
        System.out.println("SKU: 3 non-text rejected at 7; 3 matching strings applied at 0");
    }

    public static void main(String[] args) {
        verifyTextSku();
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
            """, """
            {"units":7,"units":0,"sku":"000021"}
            """, """
            {"sku":"other","sku":"000021","units":0}
            """, """
            {"sku":"000021","units":0,"units":7}
            """, """
            {"sku":"000021","units":0,"units":0}
            """, """
            {"sku":"000021","units":0} {"sku":"000021","units":7}
            """, "null"};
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
        System.out.println("strict mapping + domain guard rejects " + bad.length + " invalid inputs, retains 7; integer 0 applied");
    }
}
