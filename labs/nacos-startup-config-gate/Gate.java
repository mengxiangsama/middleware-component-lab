import java.io.StringReader;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.HashMap;
import java.util.Map;
import java.util.Properties;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.context.support.GenericApplicationContext;
import org.springframework.core.env.MapPropertySource;
import tools.jackson.databind.json.JsonMapper;

class Gate {
    static final String DS = "gate.datasource";
    static final String REDIS = "gate.redis";
    static final String REV = "gate.revision";

    static Map<String,Object> fetch(String base, String id) throws Exception {
        if (!id.matches("[a-z.]+")) throw new IllegalArgumentException("unexpected fixture ID");
        var uri = URI.create(base + "/nacos/v3/client/cs/config?namespaceId=public&groupName=ORDERS&dataId=" + id);
        var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(5)).GET().build();
        var response = HttpClient.newHttpClient().send(request,HttpResponse.BodyHandlers.ofString());
        var json = JsonMapper.shared().readTree(response.body());
        if (response.statusCode() != 200 || json.path("code").asInt(-1) != 0)
            return Map.of();
        var data = json.path("data");
        if (!data.path("success").asBoolean(false) || !data.path("content").isString()) return Map.of();
        var p = new Properties();
        p.load(new StringReader(data.path("content").asString()));
        Map<String,Object> values = new HashMap<>();
        for (String key : p.stringPropertyNames()) values.put(key,p.getProperty(key));
        return values;
    }

    static String check(GenericApplicationContext app, Map<String,Object> remote, String mode, boolean allow) {
        var sources = app.getEnvironment().getPropertySources();
        sources.addFirst(new MapPropertySource("lab-defaults", Map.of(DS,"loopback")));
        sources.addFirst(new MapPropertySource("nacos-orders",remote));
        if (!mode.equals("none"))
            sources.addFirst(new MapPropertySource("lab-override",Map.of(DS,
                switch (mode) {
                    case "approved" -> "orders-standby";
                    case "same" -> "orders-primary";
                    default -> "loopback";
                })));
        // Revision comes from the *required remote reply*, not whichever source wins.
        if (!"12".equals(remote.get(REV)) || !"orders-primary".equals(remote.get(DS)) ||
            !"orders-cache".equals(remote.get(REDIS))) return "BLOCKED missing-remote";

        var binder = Binder.get(app.getEnvironment());
        String ds = binder.bind(DS,String.class).orElse("");
        String redis = binder.bind(REDIS,String.class).orElse("");
        String dsSource = null;
        for (var src : sources) {
            if (!src.getName().equals("configurationProperties") && src.containsProperty(DS)) {
                dsSource = src.getName(); break;
            }
        }
        if (!redis.equals("orders-cache")) return "BLOCKED invalid-redis";
        if ("nacos-orders".equals(dsSource) && ds.equals("orders-primary"))
            return "READY source=remote";
        if (!allow) return "BLOCKED unexpected-source";
        if ("lab-override".equals(dsSource) && ds.equals("orders-standby"))
            return "READY source=approved-override";
        return "BLOCKED rejected-override";
    }

    public static void main(String[] args) throws Exception {
        String result;
        try (var app = new GenericApplicationContext()) {
            result = check(app,fetch(args[0],args[1]),args[2],args[3].equals("allow"));
            if (result.startsWith("READY")) app.refresh();
        }
        System.out.println(result);
        if (result.startsWith("BLOCKED")) System.exit(2);
    }
}
