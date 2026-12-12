import com.alipay.easysdk.factory.Factory;
import com.alipay.easysdk.kernel.Config;
import com.alipay.easysdk.payment.common.models.AlipayTradeFastpayRefundQueryResponse;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.sun.net.httpserver.HttpServer;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.math.BigDecimal;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.Signature;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.stream.Collectors;

class Verify {
    static final String ORDER = "LAB-ORDER-1", TRADE = "LAB-TRADE-1";
    static final String FIRST = "LAB-REFUND-1", SECOND = "LAB-REFUND-2";
    static final String REFUND = "alipay.trade.refund", QUERY = "alipay.trade.fastpay.refund.query";

    record Step(String method, String request, String amount, String responseOrder,
                String responseRequest, String status, boolean validSignature) {}

    static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static Map<String, String> form(String body) {
        var fields = new TreeMap<String, String>();
        for (String item : body.split("&")) {
            var pair = item.split("=", 2);
            require(pair.length == 2, "incomplete form");
            var key = URLDecoder.decode(pair[0], StandardCharsets.UTF_8);
            var val = URLDecoder.decode(pair[1], StandardCharsets.UTF_8);
            require(fields.putIfAbsent(key, val) == null, "duplicate field: " + key);
        }
        return fields;
    }

    static JsonObject inspect(PublicKey key, String query, String body) throws Exception {
        var params = form(query);
        for (var field : form(body).entrySet()) {
            require(params.putIfAbsent(field.getKey(), field.getValue()) == null, "duplicate field");
        }
        require("RSA2".equals(params.get("sign_type")), "wrong signature type");
        var canonical = params.entrySet().stream()
            .filter(e -> !e.getKey().equals("sign") && !e.getValue().isEmpty())
            .map(e -> e.getKey() + "=" + e.getValue()).collect(Collectors.joining("&"));
        var signature = Signature.getInstance("SHA256withRSA");
        signature.initVerify(key);
        signature.update(canonical.getBytes(StandardCharsets.UTF_8));
        require(signature.verify(Base64.getDecoder().decode(params.get("sign"))), "bad request signature");
        var biz = JsonParser.parseString(params.get("biz_content")).getAsJsonObject();
        biz.addProperty("method", params.get("method"));
        return biz;
    }

    static String signedReply(Step step, PrivateKey key) throws Exception {
        var reply = new JsonObject();
        reply.addProperty("code", "10000");
        reply.addProperty("msg", "Success");
        reply.addProperty("out_trade_no", step.responseOrder());
        reply.addProperty("trade_no", TRADE);
        if (REFUND.equals(step.method())) {
            reply.addProperty("fund_change", step.status());
            reply.addProperty("refund_fee", FIRST.equals(step.request()) ? "60.00" : "99.99");
        } else {
            reply.addProperty("out_request_no", step.responseRequest());
            reply.addProperty("refund_amount", step.amount());
            if (step.status() != null) reply.addProperty("refund_status", step.status());
        }
        var signature = Signature.getInstance("SHA256withRSA");
        signature.initSign(key);
        signature.update(reply.toString().getBytes(StandardCharsets.UTF_8));
        var sig = signature.sign();
        if (!step.validSignature()) sig[0] ^= 1;
        return "{\"" + step.method().replace('.', '_') + "_response\":" + reply
            + ",\"sign\":\"" + Base64.getEncoder().encodeToString(sig) + "\"}";
    }

    static boolean confirms(AlipayTradeFastpayRefundQueryResponse reply, String request, long expectedCents) {
        if (!"10000".equals(reply.getCode()) || !"REFUND_SUCCESS".equals(reply.getRefundStatus())
            || !ORDER.equals(reply.getOutTradeNo()) || !TRADE.equals(reply.getTradeNo())
            || !request.equals(reply.getOutRequestNo()) || reply.getRefundAmount() == null
            || !reply.getRefundAmount().matches("[0-9]+(?:\\.[0-9]{1,2})?")) return false;
        try {
            return expectedCents > 0
                && new BigDecimal(reply.getRefundAmount()).movePointRight(2).longValueExact() == expectedCents;
        } catch (ArithmeticException badAmount) {
            return false;
        }
    }

    static Step query(String order, String request, String amount, String status, boolean signed) {
        return new Step(QUERY, SECOND, amount, order, request, status, signed);
    }

    static final String BUDGET_REF = "p1-B";

    static void exerciseBudgetAdapter() throws Exception {
        // Only the integration verifier uses this stdin/stdout transport. It is not an API.
        var in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = in.readLine()) != null;) {
            var parts = line.split("\t", -1);
            require(parts.length == 4 && ORDER.equals(parts[1]) && BUDGET_REF.equals(parts[2])
                && "3999".equals(parts[3]), "unexpected fixture operation");
            var operation = parts[0];
            var ref = parts[2];
            var cents = Long.parseLong(parts[3]);
            if ("SEND".equals(operation)) {
                var result = Factory.Payment.Common().optional("out_request_no", ref)
                    .refund(parts[1], BigDecimal.valueOf(cents, 2).toPlainString());
                require("10000".equals(result.getCode()) && "Y".equals(result.getFundChange())
                    && "99.99".equals(result.getRefundFee()), "wrong aggregate refund result");
                System.out.println("AGGREGATE_ONLY\t" + result.getRefundFee());
            } else {
                require("QUERY".equals(operation), "expected QUERY");
                AlipayTradeFastpayRefundQueryResponse result;
                try {
                    result = Factory.Payment.Common().queryRefund(parts[1], ref);
                } catch (RuntimeException rejected) {
                    require(rejected.toString().contains("验签失败"), "unexpected SDK failure");
                    System.out.println("BAD_SIGNATURE");
                    continue;
                }
                if (!confirms(result, ref, cents)) {
                    System.out.println("NO_MATCH");
                    continue;
                }
                var found = new BigDecimal(result.getRefundAmount()).movePointRight(2).longValueExact();
                System.out.println("CONFIRMED\t" + result.getTradeNo() + "\t"
                    + result.getOutRequestNo() + "\t" + found);
            }
        }
    }

    public static void main(String[] args) throws Exception {
        boolean budget = args.length == 1 && "--budget-bridge".equals(args[0]);
        require(budget || args.length == 0, "unsupported mode");
        var generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(2048);
        var merchant = generator.generateKeyPair();
        var gateway = generator.generateKeyPair();
        var steps = budget ? List.of(
            new Step(REFUND, BUDGET_REF, "39.99", ORDER, null, "Y", true),
            new Step(QUERY, BUDGET_REF, "39.99", ORDER, BUDGET_REF, "REFUND_SUCCESS", false),
            new Step(QUERY, BUDGET_REF, "39.99", ORDER, "p1-A", "REFUND_SUCCESS", true),
            new Step(QUERY, BUDGET_REF, "39.98", ORDER, BUDGET_REF, "REFUND_SUCCESS", true),
            new Step(QUERY, BUDGET_REF, "39.99", ORDER, BUDGET_REF, "REFUND_SUCCESS", true)
        ) : List.of(
            new Step(REFUND, FIRST, "60.00", ORDER, null, "Y", true),
            new Step(REFUND, SECOND, "39.99", ORDER, null, "Y", true),
            new Step(REFUND, SECOND, "39.99", ORDER, null, "N", true),
            query(ORDER, SECOND, "39.99", null, true),
            query(ORDER, FIRST, "39.99", "REFUND_SUCCESS", true),
            query("ANOTHER-ORDER", SECOND, "39.99", "REFUND_SUCCESS", true),
            query(ORDER, SECOND, "39.98", "REFUND_SUCCESS", true),
            query(ORDER, SECOND, "39.99", "REFUND_SUCCESS", false),
            query(ORDER, SECOND, "39.99", "REFUND_SUCCESS", true));
        var cursor = new AtomicInteger();
        var error = new AtomicReference<Throwable>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/gateway.do", exchange -> {
            try (exchange) {
                var step = steps.get(cursor.getAndIncrement());
                require("POST".equals(exchange.getRequestMethod()), "wrong HTTP method");
                byte[] raw = exchange.getRequestBody().readAllBytes();
                var body = new String(raw, StandardCharsets.UTF_8);
                var biz = inspect(merchant.getPublic(), exchange.getRequestURI().getRawQuery(), body);
                require(step.method().equals(biz.get("method").getAsString()), "wrong API");
                require(ORDER.equals(biz.get("out_trade_no").getAsString()), "wrong order");
                require(step.request().equals(biz.get("out_request_no").getAsString()), "wrong refund number");
                if (REFUND.equals(step.method())) {
                    require(biz.get("refund_amount").getAsJsonPrimitive().isString()
                        && step.amount().equals(biz.get("refund_amount").getAsString()), "wrong request amount");
                } else {
                    require(!biz.has("refund_amount"), "refund amount leaked into query");
                }
                byte[] response = signedReply(step, gateway.getPrivate()).getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json; charset=UTF-8");
                exchange.sendResponseHeaders(200, response.length);
                exchange.getResponseBody().write(response);
            } catch (Throwable e) {
                error.compareAndSet(null, e);
            }
        });
        server.start();
        try {
            var config = new Config();
            config.protocol = "http"; // Only the local fixture. A real gateway must use HTTPS.
            config.gatewayHost = "127.0.0.1:" + server.getAddress().getPort();
            config.appId = "2026000000000001";
            config.signType = "RSA2";
            config.merchantPrivateKey = Base64.getEncoder().encodeToString(merchant.getPrivate().getEncoded());
            config.alipayPublicKey = Base64.getEncoder().encodeToString(gateway.getPublic().getEncoded());
            Factory.setOptions(config);

            if (budget) {
                exerciseBudgetAdapter();
                require(cursor.get() == steps.size(), "wrong number of signed HTTP exchanges");
                return;
            }

            var first = Factory.Payment.Common().optional("out_request_no", FIRST).refund(ORDER, "60.00");
            var second = Factory.Payment.Common().optional("out_request_no", SECOND).refund(ORDER, "39.99");
            var replay = Factory.Payment.Common().optional("out_request_no", SECOND).refund(ORDER, "39.99");
            require("10000".equals(first.getCode()) && "Y".equals(first.getFundChange())
                && "60.00".equals(first.getRefundFee()), "first response");
            require("10000".equals(second.getCode()) && "Y".equals(second.getFundChange())
                && "99.99".equals(second.getRefundFee()), "second response");
            require("10000".equals(replay.getCode()) && "N".equals(replay.getFundChange())
                && "99.99".equals(replay.getRefundFee()), "replay response");

            var rejected = new ArrayList<String>();
            for (String label : List.of("missing_status", "wrong_refund_id", "wrong_order", "wrong_cent")) {
                var result = Factory.Payment.Common().queryRefund(ORDER, SECOND);
                require("10000".equals(result.getCode()) && !confirms(result, SECOND, 3999),
                    "accepted invalid evidence: " + label);
                rejected.add(label);
            }
            try {
                Factory.Payment.Common().queryRefund(ORDER, SECOND);
                throw new AssertionError("forged gateway signature accepted");
            } catch (RuntimeException e) {
                require(e.toString().contains("验签失败"), "unexpected exception: " + e);
            }
            var result = Factory.Payment.Common().queryRefund(ORDER, SECOND);
            require(confirms(result, SECOND, 3999), "matching signed query did not confirm");
            require(cursor.get() == steps.size(), "wrong number of HTTP exchanges");
            System.out.println("refund: first=60.00, second request=39.99, second cumulative refund_fee=99.99");
            System.out.println("same refund number/amount replay: code=10000 fund_change=N; query required");
            System.out.println("query rejected: " + rejected + ", invalid_signature");
            System.out.println("same-number query confirmed: REFUND_SUCCESS refund_amount=39.99 (3999 cents)");
            System.out.println("loopback HTTP: 3 refund + 6 query; all 9 request RSA2 signatures verified");
        } finally {
            server.stop(0);
            if (error.get() != null) throw new AssertionError("fixture failed", error.get());
        }
    }
}
