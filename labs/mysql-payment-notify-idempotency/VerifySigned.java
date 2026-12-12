import com.alipay.easysdk.factory.Factory;
import com.alipay.easysdk.kernel.Config;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.PrivateKey;
import java.security.Signature;
import java.util.Base64;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Collectors;

class VerifySigned {
    static final String APP = "2026000000000001";
    static final String SELLER = "2088000000000001";
    static final String OPEN_GATE = "CAPTURE";
    static final Base64.Encoder B64 = Base64.getEncoder();

    // Fixture-side signing; the application side uses the pinned EasySDK verifier.
    static Map<String,String> signed(Map<String,String> fields, PrivateKey key) throws Exception {
        var data = new TreeMap<>(fields);
        var canonical = data.entrySet().stream()
            .filter(e -> !e.getKey().equals("sign_type") && !e.getKey().equals("sign"))
            .map(e -> e.getKey() + "=" + e.getValue()).collect(Collectors.joining("&"));
        var signing = Signature.getInstance("SHA256withRSA");
        signing.initSign(key);
        signing.update(canonical.getBytes(StandardCharsets.UTF_8));
        data.put("sign", B64.encodeToString(signing.sign()));
        return data;
    }

    record Verdict(String code, long amount) {}

    static boolean token(String value) {
        return value != null && value.matches("[A-Za-z0-9-]{1,64}");
    }

    static Verdict gate(Map<String,String> form) throws Exception {
        if (!"RSA2".equals(form.get("sign_type")) ||
            !Factory.Payment.Common().verifyNotify(new TreeMap<>(form)))
            return new Verdict("BAD_SIGNATURE", 0);
        if (!APP.equals(form.get("app_id")) || !SELLER.equals(form.get("seller_id")))
            return new Verdict("WRONG_ACCOUNT", 0);
        if (!"TRADE_SUCCESS".equals(form.get("trade_status")))
            return new Verdict("NOT_CAPTURE_STATUS", 0);
        var money = form.get("total_amount");
        var order = form.get("out_trade_no");
        if (!token(form.get("notify_id")) || !token(form.get("trade_no")) ||
            order == null || !order.matches("[1-9][0-9]{0,17}") ||
            money == null || !money.matches("[0-9]{1,12}(\\.[0-9]{1,8})?"))
            return new Verdict("INVALID_EVIDENCE", 0);
        try {
            long minor = new BigDecimal(money).movePointRight(2).longValueExact();
            return minor > 0 ? new Verdict(OPEN_GATE, minor) : new Verdict("INVALID_EVIDENCE", 0);
        } catch (ArithmeticException e) {
            return new Verdict("INVALID_EVIDENCE", 0);
        }
    }

    static void emit(String label, Map<String,String> form, String expected) throws Exception {
        var v = gate(form);
        if (!expected.equals(v.code())) throw new AssertionError(label + " got " + v.code());
        if (OPEN_GATE.equals(v.code())) {
            // Only a local test bridge, not an application endpoint. Currency fixed by this fixture's contract.
            System.out.printf("%s\t%s\t%s\t%s\t%s\t%d%n", label, v.code(),
                form.get("out_trade_no"), form.get("notify_id"), form.get("trade_no"), v.amount());
        } else System.out.printf("%s\t%s%n", label, v.code());
    }

    static Map<String,String> field(Map<String,String> form, String name, String value) {
        var changed = new TreeMap<>(form);
        changed.put(name, value);
        return changed;
    }

    public static void main(String[] args) throws Exception {
        var keys = KeyPairGenerator.getInstance("RSA");
        keys.initialize(2048);
        var merchant = keys.generateKeyPair();
        var platform = keys.generateKeyPair();
        var config = new Config();
        config.protocol = "http";
        config.gatewayHost = "127.0.0.1:1"; // verification only, no provider requests
        config.appId = APP;
        config.signType = "RSA2";
        config.merchantPrivateKey = B64.encodeToString(merchant.getPrivate().getEncoded());
        config.alipayPublicKey = B64.encodeToString(platform.getPublic().getEncoded());
        Factory.setOptions(config);

        var fields = Map.of("app_id", APP, "seller_id", SELLER, "out_trade_no", "801",
            "total_amount", "19.90", "sign_type", "RSA2", "notify_id", "N-SIGNED-1",
            "trade_no", "TX-SIGNED-1", "trade_status", "TRADE_SUCCESS");
        var key = platform.getPrivate();
        var good = signed(fields, key);
        emit("changed_after_signing", field(good,"total_amount","19.91"), "BAD_SIGNATURE");
        emit("different_signing_key", signed(fields,merchant.getPrivate()), "BAD_SIGNATURE");
        emit("signed_other_app", signed(field(fields,"app_id","2026000000000002"),key), "WRONG_ACCOUNT");
        emit("signed_other_seller", signed(field(fields,"seller_id","2088000000000002"),key), "WRONG_ACCOUNT");
        emit("signed_waiting", signed(field(fields,"trade_status","WAIT_BUYER_PAY"),key), "NOT_CAPTURE_STATUS");
        emit("signed_fractional_cent", signed(field(fields,"total_amount","19.901"),key), "INVALID_EVIDENCE");
        emit("signed_wrong_amount", signed(field(fields,"total_amount","19.91"),key), OPEN_GATE);
        emit("signed_other_order", signed(field(fields,"out_trade_no","802"),key), OPEN_GATE);
        emit("correct", good, OPEN_GATE);
        emit("correct_replay", good, OPEN_GATE);
        var again = field(field(fields,"notify_id","N-SIGNED-2"),"total_amount","19.9000");
        emit("correct_new_notice", signed(again,key), OPEN_GATE);
    }
}
