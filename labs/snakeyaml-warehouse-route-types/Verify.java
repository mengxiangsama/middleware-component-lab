import java.util.Map;
import java.util.Set;
import org.snakeyaml.engine.v2.api.Load;
import org.snakeyaml.engine.v2.api.LoadSettings;
import org.snakeyaml.engine.v2.exceptions.DuplicateKeyException;
import org.snakeyaml.engine.v2.schema.CoreSchema;

class Verify {
    record Rule(String routeCode, String service, boolean enabled) {}
    static final Load LOADER = new Load(LoadSettings.builder()
        .setLabel("warehouse-route.yaml")
        .setSchema(new CoreSchema())
        .setAllowDuplicateKeys(false)
        .setCodePointLimit(16_384).setMaxAliasesForCollections(8).build());

    static Rule rule(String yaml) {
        Object decoded = LOADER.loadFromString(yaml);
        if (!(decoded instanceof Map<?, ?> m) || !m.keySet().equals(Set.of("route_code", "service", "enabled")))
            throw new IllegalArgumentException("expected route_code, service, enabled");
        if (!(m.get("route_code") instanceof String route) || !route.matches("[0-9]{5}"))
            throw new IllegalArgumentException("route_code must be a text ID with five digits");
        if (!(m.get("service") instanceof String service) || service.isBlank())
            throw new IllegalArgumentException("service must be non-empty text");
        if (!(m.get("enabled") instanceof Boolean enabled))
            throw new IllegalArgumentException("enabled must be YAML true or false");
        return new Rule(route, service, enabled);
    }

    static void expect(Object got, Object want) {
        if (!java.util.Objects.equals(got,want)) throw new AssertionError("got "+got+" wanted "+want);
    }
    static void invalid(String yaml, String reason) {
        try {rule(yaml); throw new AssertionError("invalid route accepted");}
        catch(IllegalArgumentException e){expect(e.getMessage(),reason);}
    }
    public static void main(String[] args) {
        String correct="route_code: '00123'\nservice: on\nenabled: true\n";
        expect(rule(correct),new Rule("00123","on",true));
        expect(rule(correct.replace("true","false")),new Rule("00123","on",false));
        Object bare=LOADER.loadFromString("route_code: 00123\nservice: on\nenabled: on\n");
        expect(((Map<?,?>)bare).get("route_code"),123);
        expect(((Map<?,?>)bare).get("enabled"),"on");
        invalid(correct.replace("'00123'","00123"),"route_code must be a text ID with five digits");
        invalid(correct.replace("enabled: true","enabled: on"),"enabled must be YAML true or false");
        invalid(correct.replace("enabled:","enbaled:"),"expected route_code, service, enabled");
        try {rule(correct+"enabled: false\n"); throw new AssertionError("duplicate enabled accepted");}
        catch(DuplicateKeyException expected) {}
        System.out.println("quoted route_code=00123; service on is text; enabled true/false is boolean");
        System.out.println("bare numeric route, on as boolean, unknown field, and duplicate key rejected");
    }
}
