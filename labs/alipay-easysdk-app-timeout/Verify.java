import com.alipay.easysdk.factory.Factory;
import com.alipay.easysdk.kernel.Config;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.SocketTimeoutException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.PublicKey;
import java.security.Signature;
import java.util.Base64;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Collectors;

class Verify {
    private static final String SUBJECT = "最后一件样品";
    private static final String AMOUNT_YUAN = "19.90";

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static Map<String, String> form(String body) {
        var fields = new TreeMap<String, String>();
        for (String item : body.split("&")) {
            var pair = item.split("=", 2);
            require(pair.length == 2, "incomplete form pair");
            var key = URLDecoder.decode(pair[0], StandardCharsets.UTF_8);
            var val = URLDecoder.decode(pair[1], StandardCharsets.UTF_8);
            require(fields.putIfAbsent(key, val) == null, "duplicate field: " + key);
        }
        return fields;
    }

    static boolean verifies(PublicKey key, Map<String, String> fields) throws Exception {
        var canonical = fields.entrySet().stream()
            .filter(e -> !e.getKey().equals("sign") && !e.getValue().isEmpty())
            .map(e -> e.getKey() + "=" + e.getValue()).collect(Collectors.joining("&"));
        var signature = Signature.getInstance("SHA256withRSA");
        signature.initVerify(key);
        signature.update(canonical.getBytes(StandardCharsets.UTF_8));
        return signature.verify(Base64.getDecoder().decode(fields.get("sign")));
    }

    static JsonObject inspect(PublicKey key, Map<String, String> fields, String expectedId)
        throws Exception {
        require("alipay.trade.app.pay".equals(fields.get("method")), "unexpected API");
        require("RSA2".equals(fields.get("sign_type")), "unexpected signature type");
        require(verifies(key, fields), "the signed form did not verify");
        var biz = JsonParser.parseString(fields.get("biz_content")).getAsJsonObject();
        require(SUBJECT.equals(biz.get("subject").getAsString()), "subject changed");
        require(expectedId.equals(biz.get("out_trade_no").getAsString()), "order ID changed");
        require(biz.get("total_amount").getAsJsonPrimitive().isString()
            && AMOUNT_YUAN.equals(biz.get("total_amount").getAsString()), "amount changed");
        return biz;
    }

    public static void main(String[] args) throws Exception {
        var generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        var keys = generator.generateKeyPair();
        try (var endpoint = new ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))) {
            endpoint.setSoTimeout(350);
            var config = new Config();
            config.protocol = "http";
            config.gatewayHost = "127.0.0.1:" + endpoint.getLocalPort();
            config.appId = "2026000000000001"; // fixture, never sent to a provider
            config.signType = "RSA2";
            config.merchantPrivateKey = Base64.getEncoder().encodeToString(keys.getPrivate().getEncoded());
            config.alipayPublicKey = Base64.getEncoder().encodeToString(keys.getPublic().getEncoded());
            Factory.setOptions(config);

            var app = Factory.Payment.App().optional("timeout_express", "15m");
            var signed = form(app.pay(SUBJECT, "LAB-APP-001", AMOUNT_YUAN).body);
            var first = inspect(keys.getPublic(), signed, "LAB-APP-001");
            require(first.get("timeout_express").getAsJsonPrimitive().isString()
                && "15m".equals(first.get("timeout_express").getAsString()), "timeout not in biz_content");
            var tampered = new TreeMap<>(signed);
            first.addProperty("timeout_express", "16m");
            tampered.put("biz_content", first.toString());
            require(!verifies(keys.getPublic(), tampered), "tampered timeout accepted");

            var fresh = form(Factory.Payment.App().pay(SUBJECT, "LAB-APP-002", AMOUNT_YUAN).body);
            require(!inspect(keys.getPublic(), fresh, "LAB-APP-002").has("timeout_express"),
                "timeout leaked to a fresh App client");

            var reused = form(app.pay(SUBJECT, "LAB-APP-003", AMOUNT_YUAN).body);
            var third = inspect(keys.getPublic(), reused, "LAB-APP-003");
            require("15m".equals(third.get("timeout_express").getAsString()),
                "expected this version to retain options on a reused client");

            try (var unexpected = endpoint.accept()) {
                throw new AssertionError("SDK attempted to contact the configured gateway");
            } catch (SocketTimeoutException expected) {
                // No connection reached the configured local gateway.
            }
            System.out.println("App Pay: LAB-APP-001 signed timeout=15m and amount_yuan=19.90");
            System.out.println("RSA2: 3 signatures checked; modified timeout rejected");
            System.out.println("Optional state: fresh client absent; reused client retained 15m");
            System.out.println("Configured loopback gateway: 0 connections (no provider called)");
        }
    }
}
