package io.github.middlewarelab.redisson;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.redisson.api.RScript;
import org.redisson.api.RateType;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.*;

@Timeout(60)
class QuoteQuotaTest extends ValkeyFixture {
    private static final String KEY = "quote:fixed:{vendor}";
    private final List<HttpServer> servers = new ArrayList<>();
    private final ExecutorService workers = Executors.newFixedThreadPool(8);
    private final HttpClient http = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(2)).build();
    private final Map<String, Integer> hits = new ConcurrentHashMap<>();
    private final AtomicBoolean failNext = new AtomicBoolean();
    private final AtomicBoolean dropNext = new AtomicBoolean();
    private final AtomicBoolean redirectNext = new AtomicBoolean();
    private final AtomicBoolean oversizedNext = new AtomicBoolean();
    private final AtomicInteger entries = new AtomicInteger();
    private final List<SupplierQuotes> suppliers = new ArrayList<>();
    private RedissonClient a, b;
    private URI supplier;

    @BeforeEach
    void startClients() throws IOException {
        a = connect(address);
        b = connect(address);
        // Use a separate dispatcher so blocked gateway handlers cannot starve the supplier.
        var server = localServer();
        server.createContext("/", exchange -> {
            hits.merge(exchange.getRequestURI().getPath().substring(1), 1, Integer::sum);
            if (dropNext.getAndSet(false)) {
                exchange.close(); // Count the request but send no response headers.
                return;
            }
            if (redirectNext.getAndSet(false)) {
                exchange.getResponseHeaders().set("Location", "/B");
                reply(exchange, 307, "redirect");
                return;
            }
            if (oversizedNext.getAndSet(false)) {
                reply(exchange, 200, "x".repeat(8193));
                return;
            }
            reply(exchange, failNext.getAndSet(false) ? 503 : 200, "supplier");
        });
        server.start();
        supplier = base(server);
    }

    @AfterEach
    void closeClients() throws IOException {
        servers.forEach(server -> server.stop(0));
        workers.shutdownNow();
        if (a != null) a.shutdown();
        if (b != null) b.shutdown();
        for (var outbound : suppliers) outbound.close();
    }

    private HttpServer localServer() throws IOException {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 32);
        servers.add(server);
        return server;
    }

    private static URI base(HttpServer server) {
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/");
    }

    private static void reply(HttpExchange exchange, int status, String text) throws IOException {
        try (exchange) {
            byte[] bytes = text.getBytes(UTF_8);
            exchange.sendResponseHeaders(status, bytes.length);
            exchange.getResponseBody().write(bytes);
        }
    }

    private static HttpRequest request(URI endpoint, String shop) {
        return HttpRequest.newBuilder(endpoint.resolve(shop)).timeout(Duration.ofSeconds(8)).GET().build();
    }

    private URI gateway(RedissonClient client, int seconds, int total, int perShop) throws IOException {
        return gateway(client, "vendor", seconds, total, perShop);
    }

    private URI gateway(RedissonClient client, String account, int seconds, int total, int perShop)
            throws IOException {
        return gateway(new QuoteQuota(client, account, seconds, total, perShop));
    }

    private URI gateway(QuoteQuota quota) throws IOException {
        var server = localServer();
        server.setExecutor(workers);
        var outbound = new SupplierQuotes(quota, supplier);
        suppliers.add(outbound);
        server.createContext("/", exchange -> {
            // Fixed test routes stand in for already verified shop identities.
            String shop = exchange.getRequestURI().getPath().substring(1);
            if (!List.of("A", "B", "C", "D").contains(shop)) {
                reply(exchange, 404, "unknown");
                return;
            }
            entries.incrementAndGet();
            var result = outbound.quote(shop);
            if (result.retryAfterSeconds() > 0) {
                exchange.getResponseHeaders().set("Retry-After", Long.toString(result.retryAfterSeconds()));
            }
            reply(exchange, result.status(), result.body());
        });
        server.start();
        return base(server);
    }

    private HttpResponse<String> call(URI gateway, String shop, int status, String body) throws Exception {
        var response = http.send(request(gateway, shop), HttpResponse.BodyHandlers.ofString());
        assertEquals(status, response.statusCode(), response.body());
        assertEquals(body, response.body());
        if (status == 429) assertTrue(retry(response) > 0);
        else assertTrue(response.headers().firstValue("Retry-After").isEmpty());
        return response;
    }

    private static long retry(HttpResponse<String> response) {
        return response.headers().firstValueAsLong("Retry-After").orElseThrow();
    }

    private Map<String, String> counters() {
        return a.<String, String>getMap(KEY, StringCodec.INSTANCE).readAllMap();
    }

    private long number(String script) {
        return a.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE, script,
                RScript.ReturnType.LONG, List.of(KEY));
    }

    // Wait on the real server clock only if a test would start too close to a boundary.
    private long window(int seconds, int needMillis) throws InterruptedException {
        long width = seconds * 1000L;
        for (int i = 0; i < 4; i++) {
            long now = number("local t=redis.call('TIME'); return t[1]*1000+math.floor(t[2]/1000)");
            long left = width - now % width;
            if (left >= needMillis) return now + left;
            Thread.sleep(left + 15);
        }
        throw new AssertionError("could not enter a fresh window");
    }

    @Test
    void wireLossMustNotSpendOneGrantTwice() throws Exception {
        publish("vendor", "v2:60:2:2");
        URI left = gateway(a, 60, 2, 2);
        URI right = gateway(b, 60, 2, 2);
        window(60, 15000);
        call(left, "A", 200, "supplier");
        assertEquals("1", counters().get("total"));
        assertEquals(Map.of("A", 1), hits);
        dropNext.set(true);
        var lost = http.send(request(left, "A"), HttpResponse.BodyHandlers.ofString());
        System.out.printf("WIRE loss: response=%d granted=%s supplier=%d%n",
                lost.statusCode(), counters().get("total"), hits.get("A"));
        assertEquals("2", counters().get("total"));
        assertEquals("2", counters().get("shop:A"));
        assertEquals("2", counters().get("copy:A"));
        assertFalse(dropNext.get());
        assertEquals(2, entries.get());
        assertEquals(2, hits.get("A"));
        assertEquals(502, lost.statusCode());
        assertEquals("supplier outcome unknown", lost.body());
        var before = counters();
        call(right, "A", 429, "SHOP_LIMIT");
        assertEquals(before, counters());
        assertEquals(Map.of("A", 2), hits);
    }

    @Test
    void wireExplicitRetryAtAnotherGatewayRequiresANewPermit() throws Exception {
        publish("vendor", "v2:60:3:3");
        URI left = gateway(a, 60, 3, 3);
        URI right = gateway(b, 60, 3, 3);
        window(60, 15000);
        call(left, "A", 200, "supplier");
        dropNext.set(true);
        call(left, "A", 502, "supplier outcome unknown");
        assertEquals(2, entries.get());
        assertEquals(Map.of("A", 2), hits);
        assertEquals("2", counters().get("total"));
        call(right, "A", 200, "supplier");
        call(left, "B", 429, "ACCOUNT_LIMIT");
        assertEquals(4, entries.get());
        assertEquals(Map.of("A", 3), hits);
        assertEquals("3", counters().get("total"));
        assertEquals("3", counters().get("shop:A"));
        assertFalse(counters().containsKey("shop:B"));
        System.out.println("WIRE retry: 200,502 -> explicit 200 on second gateway; B=429 granted=3 supplier=3");
    }

    @Test
    void wireRedirectCannotSpendAnotherShopsGrant() throws Exception {
        publish("vendor", "v2:60:2:2");
        URI endpoint = gateway(a, 60, 2, 2);
        window(60, 12000);
        redirectNext.set(true);
        call(endpoint, "A", 502, "supplier redirect blocked");
        assertEquals(1, entries.get());
        assertEquals(Map.of("A", 1), hits);
        assertEquals("1", counters().get("total"));
        call(endpoint, "B", 200, "supplier");
        assertEquals(Map.of("A", 1, "B", 1), hits);
        assertEquals("2", counters().get("total"));
        System.out.println("WIRE redirect: 307 not followed; B first reached supplier after its own grant");
    }

    @Test
    void wireBadReplyDoesNotReopenTheWindow() throws Exception {
        publish("vendor", "v2:60:2:2");
        URI endpoint = gateway(a, 60, 2, 2);
        window(60, 12000);
        oversizedNext.set(true);
        call(endpoint, "A", 502, "supplier response too large");
        failNext.set(true);
        call(endpoint, "B", 503, "supplier");
        call(endpoint, "C", 429, "ACCOUNT_LIMIT");
        assertEquals(Map.of("A", 1, "B", 1), hits);
        assertEquals("2", counters().get("total"));
        System.out.println("WIRE reply: oversized=502 then supplier=503; C=429 granted=2 supplier=2");
    }

    @Test
    void twoSeparateAcquisitionsLoseTheFirstPermit() {
        for (String first : List.of("account", "shop")) {
            var x = a.getRateLimiter("first:" + first);
            var y = b.getRateLimiter("second:" + first);
            assertTrue(x.trySetRate(RateType.OVERALL, 1, Duration.ofHours(1)));
            assertTrue(y.trySetRate(RateType.OVERALL, 1, Duration.ofHours(1)));
            assertTrue(y.tryAcquire());
            assertFalse(x.tryAcquire() && y.tryAcquire());
            assertEquals(0, x.availablePermits());
        }
        System.out.println("QUOTA split: account-first and shop-first both spent the first permit on denial");
    }

    // Only the test setup plays the role of an independent policy publisher.
    private void publish(String account, String policy) {
        var meta = a.<String, String>getMap("quote:policy:{" + account + "}", StringCodec.INSTANCE);
        // Provision only new test accounts. A policy update must keep the in-use deadline.
        if (!meta.isExists()) {
            meta.putAll(Map.of("rule", policy, "through", "0"));
        } else {
            meta.put("rule", policy);
        }
    }

    private static final String POLICY = "quote:policy:{vendor}";

    private Map<String, String> metadata() {
        return a.<String, String>getMap(POLICY, StringCodec.INSTANCE).readAllMap();
    }

    private void assertUnavailable(URI endpoint, String shop) throws Exception {
        var before = counters();
        var header = metadata();
        var sent = Map.copyOf(hits);
        long reset = number("return redis.call('PEXPIRETIME', KEYS[1])");
        call(endpoint, shop, 503, "quota unavailable");
        assertEquals(sent, hits);
        assertEquals(before, counters());
        assertEquals(header, metadata());
        assertEquals(reset, number("return redis.call('PEXPIRETIME', KEYS[1])"));
    }

    @Test
    void missingShopStopsBothGatewaysUntilTheOriginalReset() throws Exception {
        publish("vendor", "v2:4:3:2");
        URI first = gateway(a, 4, 3, 2);
        URI second = gateway(b, 4, 3, 2);
        long reset = window(4, 3000);
        call(first, "A", 200, "supplier");
        call(second, "A", 200, "supplier");
        call(first, "A", 429, "SHOP_LIMIT");
        assertEquals("2:1", counters().get("check"));
        assertEquals(1, number("return redis.call('HDEL', KEYS[1], 'shop:A')"));
        assertUnavailable(second, "A");
        assertUnavailable(first, "B");
        assertEquals(Map.of("A", 2), hits);
        assertEquals(reset, number("return redis.call('PEXPIRETIME', KEYS[1])"));
        waitUntilReset(reset);
        call(second, "B", 200, "supplier");
        assertEquals(Map.of("A", 2, "B", 1), hits);
        assertEquals(Map.of("policy", "v2:4:3:2", "total", "1", "check", "1:1",
                "shop:B", "1", "copy:B", "1"), counters());
        System.out.println("QUOTA lost shop:A: A=503 B=503 hits=2; deadline unchanged; next window B=200 total=1");
    }

    private void waitUntilReset(long reset) throws InterruptedException {
        long remaining = reset - number("local t=redis.call('TIME'); return t[1]*1000+math.floor(t[2]/1000)");
        Thread.sleep(Math.max(0, remaining) + 50);
    }

    @Test
    void loweredTotalOrMissingHeaderCannotReopenAFullAccount() throws Exception {
        publish("vendor", "v2:60:3:2");
        URI first = gateway(a, 60, 3, 2);
        URI second = gateway(b, 60, 3, 2);
        window(60, 12000);
        call(first, "A", 200, "supplier");
        call(second, "A", 200, "supplier");
        call(second, "B", 200, "supplier");
        call(first, "C", 429, "ACCOUNT_LIMIT");
        assertEquals("3:2", counters().get("check"));
        var hash = a.<String, String>getMap(KEY, StringCodec.INSTANCE);
        assertEquals("3", hash.put("total", "2"));
        assertUnavailable(second, "C");
        assertUnavailable(first, "A");
        // Test fixture only: restore the known value to isolate each new fault.
        hash.put("total", "3");
        assertEquals("3:2", hash.remove("check"));
        assertUnavailable(first, "C");
        assertEquals(Map.of("A", 2, "B", 1), hits);
        System.out.println("QUOTA lowered total or missing check: C=503 forwarded=3 cap=3");
    }

    @Test
    void lostPairCannotPassAsOneShopThatCouldHaveSpentTheTotal() throws Exception {
        publish("vendor", "v2:60:3:2");
        URI first = gateway(a, 60, 3, 2);
        URI second = gateway(b, 60, 3, 2);
        window(60, 12000);
        call(first, "A", 200, "supplier");
        call(second, "B", 200, "supplier");
        assertEquals(2, number("return redis.call('HDEL', KEYS[1], 'shop:A', 'copy:A')"));
        // A single remaining shop could have spent both grants. C sees no per-shop fields.
        assertEquals(5, number("return redis.call('HLEN', KEYS[1])"));
        assertEquals("2:2", counters().get("check"));
        assertUnavailable(second, "C");
        assertUnavailable(first, "A");
        assertEquals(Map.of("A", 1, "B", 1), hits);
        System.out.println("QUOTA lost pair: total=2 expected shops=2 HLEN=5 A=503 C=503 forwarded=2");
    }

    @Test
    void loweredShopCannotSpendAgainEvenWithUnchangedHashLength() throws Exception {
        publish("vendor", "v2:60:4:2");
        URI first = gateway(a, 60, 4, 2);
        URI second = gateway(b, 60, 4, 2);
        window(60, 12000);
        call(first, "A", 200, "supplier");
        call(second, "A", 200, "supplier");
        var hash = a.<String, String>getMap(KEY, StringCodec.INSTANCE);
        assertEquals("2", hash.put("shop:A", "1"));
        assertUnavailable(second, "A");
        // With only one active shop, the two copies must agree with the total as well.
        hash.put("copy:A", "1");
        assertUnavailable(first, "A");
        hash.put("copy:A", "2");
        // The check is local to the requested shop. B can spend the real remaining budget.
        call(first, "B", 200, "supplier");
        assertUnavailable(first, "A");
        assertEquals("3:2", counters().get("check"));
        assertEquals("1", counters().get("shop:A"));
        assertEquals("2", counters().get("copy:A"));
        assertEquals("1", hash.put("copy:B", "0"));
        assertUnavailable(second, "B");
        // Even equal copies cannot justify a count outside the feasible range.
        hash.put("shop:B", "0");
        assertUnavailable(first, "B");
        hash.putAll(Map.of("shop:B", "01", "copy:B", "01"));
        assertUnavailable(first, "B");
        assertEquals(Map.of("A", 2, "B", 1), hits);
        System.out.println("QUOTA lowered A with intact shape: A=503 B=200 A=503 hits A=2 B=1");
    }

    @Test
    void versionChangePreservesAnOldWindowInsteadOfReissuingPermits() throws Exception {
        URI endpoint = gateway(a, 4, 3, 2);
        publish("vendor", "4:3:2");
        assertUnavailable(endpoint, "A");
        long reset = window(4, 3000);
        // Recreate the exact pre-upgrade state, including the independent deadline.
        a.<String, String>getMap(POLICY, StringCodec.INSTANCE).put("through", Long.toString(reset));
        a.<String, String>getMap(KEY, StringCodec.INSTANCE).putAll(
                Map.of("policy", "4:3:2", "total", "1", "shop:A", "1"));
        assertEquals(1, number("return redis.call('PEXPIREAT', KEYS[1], " + reset + ")"));
        publish("vendor", "v2:4:3:2");
        assertEquals(Long.toString(reset), metadata().get("through"));
        assertUnavailable(endpoint, "B");
        assertTrue(hits.isEmpty());
        waitUntilReset(reset);
        call(endpoint, "B", 200, "supplier");
        assertEquals(Map.of("B", 1), hits);
        assertEquals("v2:4:3:2", counters().get("policy"));
        System.out.println("QUOTA old rule or old hash: 503; through preserved; first fresh grant B=200");
    }

    @Test
    void staleFirstCallerCannotPickTheCap() throws Exception {
        publish("vendor", "v2:60:3:2");
        URI stale = gateway(b, 60, 99, 2);
        call(stale, "A", 503, "quota unavailable");
        assertTrue(hits.isEmpty());
        assertTrue(counters().isEmpty());
    }

    @Test
    void denialDoesNotChargeTheOtherSide() throws Exception {
        publish("vendor", "v2:60:3:2");
        URI left = gateway(a, 60, 3, 2);
        URI right = gateway(b, 60, 3, 2);
        URI stale = gateway(b, 60, 99, 2);
        long reset = window(60, 10000);
        call(left, "unknown", 404, "unknown");
        assertTrue(counters().isEmpty());
        failNext.set(true);
        call(left, "A", 503, "supplier");
        call(right, "A", 200, "supplier");
        var before = counters();
        assertEquals("2", before.get("total"));
        assertEquals("2", before.get("shop:A"));
        call(left, "A", 429, "SHOP_LIMIT");
        call(stale, "B", 503, "quota unavailable");
        assertEquals(before, counters());
        call(right, "B", 200, "supplier");
        var full = counters();
        call(left, "C", 429, "ACCOUNT_LIMIT");
        assertEquals(full, counters());
        assertFalse(full.containsKey("shop:C"));
        assertEquals("3", full.get("total"));
        assertEquals("1", full.get("shop:B"));
        assertEquals(reset, number("return redis.call('PEXPIRETIME', KEYS[1])"));
        assertEquals(Map.of("A", 2, "B", 1), hits);
        System.out.println("QUOTA A=503,200,429 B=200 C=429; stale policy=503; supplier A=2 B=1 total=3 C absent");
    }

    @Test
    void separateAccountsAndIncompleteConfiguration() throws Exception {
        URI first = gateway(a, 60, 1, 1);
        URI second = gateway(b, "other", 60, 1, 1);
        window(60, 10000);
        call(first, "A", 503, "quota unavailable");
        assertTrue(counters().isEmpty());
        publish("vendor", "v2:60:1:1");
        publish("other", "v2:60:1:1");
        call(first, "A", 200, "supplier");
        call(first, "A", 429, "SHOP_LIMIT");
        call(second, "A", 200, "supplier");
        call(first, "B", 429, "ACCOUNT_LIMIT");
        var before = counters();
        // Changing the publisher alone must not replenish a partially used window.
        publish("vendor", "v2:60:4:2");
        call(first, "B", 503, "quota unavailable");
        call(gateway(b, 60, 4, 2), "B", 503, "quota unavailable");
        publish("vendor", "v2:60:1:1");
        call(first, "B", 429, "ACCOUNT_LIMIT");
        assertEquals(1, number("return redis.call('PERSIST', KEYS[1])"));
        call(first, "B", 503, "quota unavailable");
        assertEquals(before, counters());
        assertEquals(Map.of("A", 2), hits);
        System.out.println("QUOTA two accounts: A sent once per account; missing policy, mid-window change, lost expiry=503");
    }

    @Test
    void concurrentGatewaysRespectBothCaps() throws Exception {
        publish("vendor", "v2:60:5:2");
        URI[] endpoints = {gateway(a, 60, 5, 2), gateway(b, 60, 5, 2)};
        window(60, 10000);
        concurrentCalls(endpoints, List.of("A", "B", "C", "D"), 5);
        var stored = counters();
        assertEquals("5", stored.get("total"));
        for (String shop : List.of("A", "B", "C", "D")) {
            int sent = hits.getOrDefault(shop, 0);
            assertTrue(sent <= 2);
            assertEquals(sent, Integer.parseInt(stored.getOrDefault("shop:" + shop, "0")));
            assertEquals(stored.get("shop:" + shop), stored.get("copy:" + shop));
        }
        assertEquals("5:" + hits.size(), stored.get("check"));
        assertEquals(3 + hits.size() * 2, stored.size());
        System.out.println("QUOTA race: 16 requests, 5 forwarded, 11 denied, each shop <= 2; supplier=" + hits);
    }

    @Test
    void losingTheCounterDoesNotGrantANewBudget() throws Exception {
        publish("vendor", "v2:3:1:1");
        URI left = gateway(a, 3, 1, 1);
        URI right = gateway(b, 3, 1, 1);
        long reset = window(3, 2100);
        call(left, "A", 200, "supplier");
        assertEquals(reset, number("return redis.call('PEXPIRETIME', KEYS[1])"));
        // Simulate losing only this test account's counter, retaining the deadline.
        assertTrue(a.getMap(KEY, StringCodec.INSTANCE).delete());
        call(right, "B", 503, "quota unavailable");
        assertTrue(counters().isEmpty());
        assertEquals(Map.of("A", 1), hits);
        long remaining = reset - number("return tonumber(redis.call('TIME')[1])*1000");
        Thread.sleep(Math.max(0, remaining) + 50);
        call(right, "B", 200, "supplier");
        assertEquals(Map.of("A", 1, "B", 1), hits);
        assertFalse(counters().containsKey("shop:A"));
        System.out.println("QUOTA counter lost: B blocked 503 until reset, next window B=200");
    }

    @Test
    void aNewWindowRestoresBothCapsAndAnOutageStopsTraffic() throws Exception {
        publish("vendor", "v2:3:1:1");
        URI stale = gateway(b, 3, 80, 80);
        URI left = gateway(a, 3, 1, 1);
        URI right = gateway(b, 3, 1, 1);
        long reset = window(3, 2100);
        call(left, "A", 200, "supplier");
        assertEquals(reset, number("return redis.call('PEXPIRETIME', KEYS[1])"));
        long wait = retry(call(right, "A", 429, "SHOP_LIMIT"));
        assertTrue(wait >= 1 && wait <= 3);
        call(right, "B", 429, "ACCOUNT_LIMIT");
        Thread.sleep(wait * 1000 + 50);
        call(stale, "A", 503, "quota unavailable");
        assertTrue(counters().isEmpty());
        call(right, "A", 200, "supplier");
        assertEquals("1", counters().get("total"));
        assertEquals("1", counters().get("shop:A"));
        stopValkey();
        call(left, "B", 503, "quota unavailable");
        assertEquals(Map.of("A", 2), hits);
        System.out.println("QUOTA reset: Retry-After=" + wait + ", stale first=503, A recovered; Valkey down=503; supplier=2");
    }

    @Test
    void reservedLateShopGetsTheLastTwoAfterOrdinaryShopsRace() throws Exception {
        publish("vendor", "v3:60:5:3:A:2");
        URI left = gateway(QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A", 2));
        URI right = gateway(QuoteQuota.reserved(b, "vendor", 60, 5, 3, "A", 2));
        long reset = window(60, 15000);
        concurrentCalls(new URI[]{left, right}, List.of("B", "C", "D"), 3);
        var before = counters();
        assertEquals("3", before.get("total"));
        assertFalse(before.containsKey("shop:A"));
        for (String shop : List.of("B", "C", "D")) {
            int sent = hits.getOrDefault(shop, 0);
            assertEquals(sent, Integer.parseInt(before.getOrDefault("shop:" + shop, "0")));
            if (sent < 3) call(left, shop, 429, "RESERVED_FOR_SHOP");
        }
        assertEquals(before, counters());
        assertEquals(reset, number("return redis.call('PEXPIRETIME', KEYS[1])"));
        call(right, "A", 200, "supplier");
        call(left, "A", 200, "supplier");
        call(right, "A", 429, "ACCOUNT_LIMIT");
        assertEquals("5", counters().get("total"));
        assertEquals("2", counters().get("shop:A"));
        assertEquals(2, hits.get("A"));
        assertEquals(5, hits.values().stream().mapToInt(Integer::intValue).sum());
        System.out.println("RESERVED race: ordinary 3/12, late A 2/2, next ACCOUNT_LIMIT; supplier=" + hits);
    }

    @Test
    void reservedSupplierErrorSpendsOneWithoutHoldingItTwice() throws Exception {
        publish("vendor", "v3:60:5:3:A:2");
        URI left = gateway(QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A", 2));
        URI right = gateway(QuoteQuota.reserved(b, "vendor", 60, 5, 3, "A", 2));
        window(60, 10000);
        failNext.set(true);
        call(left, "A", 503, "supplier");
        for (String shop : List.of("B", "C", "D")) call(right, shop, 200, "supplier");
        call(left, "C", 429, "RESERVED_FOR_SHOP");
        assertEquals("4", counters().get("total"));
        call(right, "A", 200, "supplier");
        call(left, "A", 429, "ACCOUNT_LIMIT");
        assertEquals(Map.of("A", 2, "B", 1, "C", 1, "D", 1), hits);
        assertEquals("5", counters().get("total"));
        System.out.println("RESERVED supplier: A=503 B,C,D=200 C=429 A=200,429; total=5");
    }

    @Test
    void reservedShopCanCompeteAboveItsMinimumButNotAboveItsCap() throws Exception {
        publish("vendor", "v3:60:5:3:A:2");
        URI left = gateway(QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A", 2));
        URI right = gateway(QuoteQuota.reserved(b, "vendor", 60, 5, 3, "A", 2));
        window(60, 10000);
        for (int i = 0; i < 3; i++) call(left, "A", 200, "supplier");
        call(right, "A", 429, "SHOP_LIMIT");
        call(right, "B", 200, "supplier");
        call(left, "C", 200, "supplier");
        call(right, "D", 429, "ACCOUNT_LIMIT");
        assertEquals(Map.of("A", 3, "B", 1, "C", 1), hits);
        assertEquals("5", counters().get("total"));
        System.out.println("RESERVED early: A=3 then SHOP_LIMIT, B=C=1, D=ACCOUNT_LIMIT");
    }

    @Test
    void reservedCutoverKeepsOldDeadlineAndRejectsDamagedOwnerCount() throws Exception {
        URI ordinary = gateway(a, 5, 5, 3);
        URI current = gateway(QuoteQuota.reserved(b, "vendor", 5, 5, 3, "A", 2));
        URI stale = gateway(QuoteQuota.reserved(a, "vendor", 5, 5, 3, "B", 2));
        URI wrongSize = gateway(QuoteQuota.reserved(a, "vendor", 5, 5, 3, "A", 1));
        publish("vendor", "v2:5:5:3");
        long reset = window(5, 3500);
        call(ordinary, "B", 200, "supplier");
        publish("vendor", "v3:5:5:3:A:2");
        assertUnavailable(ordinary, "C");
        assertUnavailable(current, "A");
        assertEquals(Long.toString(reset), metadata().get("through"));
        waitUntilReset(reset);
        assertUnavailable(stale, "B");
        assertUnavailable(wrongSize, "D");
        call(current, "A", 200, "supplier");
        for (int i = 0; i < 3; i++) call(current, "C", 200, "supplier");
        call(current, "D", 429, "RESERVED_FOR_SHOP");
        // A=2 looks plausible given total=4 and two shops, but contradicts the mirror.
        // Trusting it would let D steal the final permit.
        assertEquals(0, number("return redis.call('HSET', KEYS[1], 'shop:A', '2')"));
        assertUnavailable(current, "D");
        assertUnavailable(current, "A");
        assertEquals(Map.of("A", 1, "B", 1, "C", 3), hits);
        waitUntilReset(Long.parseLong(metadata().get("through")));
        call(current, "D", 200, "supplier");
        assertEquals("1", counters().get("total"));
        assertEquals(1, hits.get("D"));
        System.out.println("RESERVED cutover: mixed rules=503, D=429 then damaged A makes D,A=503; next D=200");
    }

    @Test
    void reservedEntireWindowCannotBeOpenedByAnotherShop() throws Exception {
        assertThrows(IllegalArgumentException.class, () -> QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A", 4));
        assertThrows(IllegalArgumentException.class, () -> QuoteQuota.reserved(a, "vendor", 60, 2, 3, "A", 3));
        assertThrows(IllegalArgumentException.class, () -> QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A", 0));
        assertThrows(IllegalArgumentException.class, () -> QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A:2", 1));
        publish("vendor", "v3:60:2:2:A:2");
        URI endpoint = gateway(QuoteQuota.reserved(a, "vendor", 60, 2, 2, "A", 2));
        window(60, 10000);
        call(endpoint, "B", 429, "RESERVED_FOR_SHOP");
        assertTrue(counters().isEmpty());
        assertEquals("0", metadata().get("through"));
        call(endpoint, "A", 200, "supplier");
        call(endpoint, "B", 429, "RESERVED_FOR_SHOP");
        assertEquals(Map.of("A", 1), hits);
        System.out.println("RESERVED all: first ordinary denied without opening window; A=1, one held idle");
    }

    private void concurrentCalls(URI[] endpoints, List<String> shops, int expected) throws Exception {
        var calls = new ArrayList<CompletableFuture<HttpResponse<String>>>();
        for (int round = 0; round < 4; round++) {
            for (String shop : shops) {
                calls.add(http.sendAsync(request(endpoints[round % 2], shop), HttpResponse.BodyHandlers.ofString()));
            }
        }
        int accepted = 0;
        for (var call : calls) {
            var reply = call.get(12, SECONDS);
            if (reply.statusCode() == 200) accepted++;
            else {
                assertEquals(429, reply.statusCode());
                assertTrue(retry(reply) > 0 && retry(reply) <= 60);
            }
        }
        assertEquals(expected, accepted);
        assertEquals(expected, hits.values().stream().mapToInt(Integer::intValue).sum());
    }

    // Only the independent test publisher may initialize a confirmed unused account.
    // An empty store after an outage does not establish that an account is unused.
    private boolean provisionRolling(int seconds, int total, int perShop) {
        String rule = "rolling1:" + seconds + ":" + total + ":" + perShop;
        return provisionRule(rule);
    }

    private boolean provisionRule(String rule) {
        Long added = a.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE, """
                if redis.call('EXISTS', KEYS[1], KEYS[2]) ~= 0 then return 0 end
                redis.call('HSET', KEYS[2], 'rule', ARGV[1], 'through', ARGV[1],
                           'grants', '0|', 'mirror', '0|')
                return 1
                """, RScript.ReturnType.LONG, List.of(KEY, POLICY), rule);
        return added == 1;
    }

    private static final Map<String, Integer> MINIMUMS = Map.of("A", 2, "B", 1);

    private URI[] protectedGateways(int seconds) throws IOException {
        // Independent publisher fixture. The serving code must match it, even for reverse input order.
        assertTrue(provisionRule("rolling2:" + seconds + ":5:3:A:2:B:1"));
        var reversed = new java.util.LinkedHashMap<String, Integer>();
        reversed.put("B", 1);
        reversed.put("A", 2);
        var first = QuoteQuota.rollingReserved(a, "vendor", seconds, 5, 3, reversed);
        reversed.clear();
        return new URI[]{gateway(first),
                gateway(QuoteQuota.rollingReserved(b, "vendor", seconds, 5, 3, MINIMUMS))};
    }

    @Test
    void protectedLateShopsDoNotLoseTheirAttemptsToOrdinaryTraffic() throws Exception {
        var endpoints = protectedGateways(60);
        concurrentCalls(endpoints, List.of("C", "D"), 2);
        var sharedFull = metadata();
        call(endpoints[1], "C", 429, "RESERVED_FOR_SHOP");
        assertEquals(sharedFull, metadata());
        failNext.set(true);
        call(endpoints[0], "A", 503, "supplier");
        call(endpoints[1], "B", 200, "supplier");
        call(endpoints[0], "B", 429, "RESERVED_FOR_SHOP");
        call(endpoints[1], "A", 200, "supplier");
        call(endpoints[0], "D", 429, "ACCOUNT_LIMIT");
        assertEquals(2, hits.get("A"));
        assertEquals(1, hits.get("B"));
        assertEquals(5, grants().length);
        Map<String, Integer> paid = new java.util.HashMap<>();
        for (String owner : owners()) paid.merge(owner, 1, Integer::sum);
        assertEquals(hits, paid);
        System.out.println("PROTECTED race: ordinary 2/8, A=503,200 B=200,429; supplier=5 grants=5");
    }

    private long micros() {
        return number("local t=redis.call('TIME'); return t[1]*1000000+t[2]");
    }

    // Bound the true decision time by two server TIME calls, without using the JVM clock.
    private long expectRetry(URI endpoint, String shop, String reason, String releases, int seconds)
            throws Exception {
        long expiry = Long.parseLong(releases.split(":")[0]) + seconds * 1_000_000L;
        long before = micros();
        long actual = retry(call(endpoint, shop, 429, reason));
        long after = micros();
        long lower = (expiry - after + 999_999L) / 1_000_000L;
        long upper = (expiry - before + 999_999L) / 1_000_000L;
        assertTrue(lower <= actual && actual <= upper, shop + " retry " + actual + " outside " + lower + ".." + upper);
        return actual;
    }

    @Test
    @Timeout(140)
    void protectedExpiryRestoresTheOwnerBeforeSharedCapacity() throws Exception {
        int seconds = Boolean.getBoolean("quote.rolling.realMinute") ? 60 : 8;
        long width = seconds * 1000L;
        var endpoints = protectedGateways(seconds);
        call(endpoints[0], "A", 200, "supplier");
        long first = grantMillis(grants()[0]);
        waitUntilReset(first + width / 4);
        call(endpoints[1], "A", 200, "supplier");
        call(endpoints[0], "B", 200, "supplier");
        waitUntilReset(first + width / 2);
        call(endpoints[1], "C", 200, "supplier");
        call(endpoints[0], "C", 200, "supplier");
        String[] full = grants();
        assertArrayEquals(new String[]{"A", "A", "B", "C", "C"}, owners());
        var saved = metadata();
        long own = expectRetry(endpoints[1], "A", "ACCOUNT_LIMIT", full[0], seconds);
        long shared = expectRetry(endpoints[0], "D", "ACCOUNT_LIMIT", full[3], seconds);
        assertTrue(shared > own);
        assertEquals(saved, metadata());

        waitUntilReset(first + width);
        expectRetry(endpoints[1], "D", "RESERVED_FOR_SHOP", full[3], seconds);
        assertEquals(saved, metadata()); // rejecting does not even prune expired grants
        call(endpoints[0], "A", 200, "supplier");
        assertArrayEquals(new String[]{"A", "B", "C", "C", "A"}, owners());
        waitUntilReset(grantMillis(full[4]) + width);
        call(endpoints[1], "D", 200, "supplier");
        call(endpoints[0], "B", 200, "supplier");
        assertArrayEquals(new String[]{"A", "D", "B"}, owners());
        assertEquals(Map.of("A", 3, "B", 2, "C", 2, "D", 1), hits);
        System.out.println("PROTECTED expiry " + seconds + "s: A wait=" + own + " D wait=" + shared
                + "; first A aged -> D=429 A=200; both C aged -> D=200 B=200; active=A,D,B");
    }

    @Test
    void protectedExcessAndShopLimitUseDifferentExpiries() throws Exception {
        var endpoints = protectedGateways(60);
        var map = a.<String, String>getMap(POLICY, StringCodec.INSTANCE);
        long t = micros();
        // Seed two legal histories in a fresh fixture. No supplier requests generated by seeding.
        String first = (t - 40_000_000L) + ":C;";
        String other = (t - 20_000_000L) + ":A;";
        String last = t + ":B;";
        String full = "5|" + first + other.repeat(3) + last;
        map.putAll(Map.of("grants", full, "mirror", full));
        String[] entries = grants();
        expectRetry(endpoints[0], "D", "ACCOUNT_LIMIT", entries[0], 60);
        expectRetry(endpoints[1], "A", "SHOP_LIMIT", entries[1], 60);
        // A's third grant uses shared capacity. Even the oldest A expiry now frees it.
        full = "5|" + (t - 40_000_000L) + ":A;" + other.repeat(2) + t + ":C;" + last;
        map.putAll(Map.of("grants", full, "mirror", full));
        expectRetry(endpoints[1], "D", "ACCOUNT_LIMIT", grants()[0], 60);
        assertTrue(hits.isEmpty());
        assertEquals(full, metadata().get("grants"));
        System.out.println("PROTECTED seeded: C aged cannot bypass A cap; oldest of A3 releases shared; supplier=0");
    }

    @Test
    void protectedRuleMismatchAndImpossibleHistoryStopBothGateways() throws Exception {
        for (var invalid : List.of(Map.<String, Integer>of(), Map.of("A", 0), Map.of("A", 4),
                Map.of("A", 3, "B", 2), Map.of("A", 3, "B", 3), Map.of("bad:id", 1))) {
            assertThrows(IllegalArgumentException.class,
                    () -> QuoteQuota.rollingReserved(a, "vendor", 60, 5, 3, invalid));
        }
        var plain = gateway(QuoteQuota.rolling(b, "vendor", 60, 5, 3));
        var endpoints = protectedGateways(60);
        assertFalse(provisionRolling(60, 5, 3));
        assertUnavailable(plain, "C");
        assertUnavailable(gateway(QuoteQuota.reserved(a, "vendor", 60, 5, 3, "A", 2)), "A");
        assertUnavailable(gateway(QuoteQuota.rollingReserved(b, "vendor", 60, 5, 3,
                Map.of("A", 1, "B", 2))), "B");
        assertUnavailable(gateway(QuoteQuota.rollingReserved(b, "vendor", 60, 5, 3,
                Map.of("A", 2, "D", 1))), "D");
        for (int i = 0; i < 3; i++) call(endpoints[i % 2], "A", 200, "supplier");
        call(endpoints[1], "C", 200, "supplier");
        call(endpoints[0], "D", 429, "RESERVED_FOR_SHOP");
        var map = a.<String, String>getMap(POLICY, StringCodec.INSTANCE);
        var intact = metadata();
        String impossible = "3|" + (micros() + ":C;").repeat(3);
        map.putAll(Map.of("grants", impossible, "mirror", impossible));
        assertUnavailable(endpoints[0], "A");
        assertUnavailable(endpoints[1], "B");
        map.putAll(intact);
        map.put("through", "rolling2:60:5:3:A:1:B:2");
        assertUnavailable(endpoints[0], "A");
        map.putAll(intact);
        call(endpoints[1], "B", 200, "supplier");
        stopValkey();
        call(endpoints[0], "B", 503, "quota unavailable");
        assertEquals(Map.of("A", 3, "B", 1, "C", 1), hits);
        System.out.println("PROTECTED mixed rules, impossible C3 history, marker mismatch and outage=503; A=3 B=1 C=1");
    }

    private String[] grants() {
        var meta = metadata();
        String history = meta.get("grants");
        assertEquals(history, meta.get("mirror"));
        String[] parts = history.split("[|]", 2);
        String[] entries = parts[1].split(";");
        assertEquals(Integer.parseInt(parts[0]), entries.length);
        return entries;
    }

    private static long grantMillis(String entry) {
        return Long.parseLong(entry.substring(0, entry.indexOf(':'))) / 1000;
    }

    @Test
    @Timeout(180)
    void rollingGrantsAgeOneAtATimeAcrossFixedBoundary() throws Exception {
        int seconds = Boolean.getBoolean("quote.rolling.realMinute") ? 60 : 5;
        long millis = 1000L * seconds;
        assertTrue(provisionRolling(seconds, 3, 2));
        URI left = gateway(QuoteQuota.rolling(a, "vendor", seconds, 3, 2));
        URI right = gateway(QuoteQuota.rolling(b, "vendor", seconds, 3, 2));
        // Separate control account. Observe decisions only, with no supplier traffic.
        publish("control", "v2:" + seconds + ":3:2");
        var fixed = new QuoteQuota(a, "control", seconds, 3, 2);
        // Enter the same fixed window at about 30% and 73% of its duration.
        long boundary = window(seconds, 730 * seconds);
        waitUntilReset(boundary - 700L * seconds);
        failNext.set(true);
        call(left, "B", 503, "supplier"); // the request reached the supplier
        waitUntilReset(boundary - 270L * seconds);
        call(right, "A", 200, "supplier");
        call(left, "A", 200, "supplier");
        assertEquals(QuoteQuota.Result.ALLOW, fixed.acquire("A").result());
        assertEquals(QuoteQuota.Result.ALLOW, fixed.acquire("A").result());
        var entries = grants();
        assertEquals(3, entries.length);
        assertTrue(grantMillis(entries[2]) < boundary);
        var full = metadata();

        waitUntilReset(boundary);
        assertEquals(QuoteQuota.Result.ALLOW, fixed.acquire("A").result());
        long shopWait = retry(call(right, "A", 429, "SHOP_LIMIT"));
        long accountWait = retry(call(left, "C", 429, "ACCOUNT_LIMIT"));
        assertTrue(shopWait > accountWait && shopWait <= seconds);
        assertEquals(full, metadata());
        assertEquals(Map.of("A", 2, "B", 1), hits);

        waitUntilReset(grantMillis(entries[0]) + millis);
        call(right, "C", 200, "supplier");
        assertArrayEquals(new String[]{"A", "A", "C"}, owners());
        call(left, "A", 429, "SHOP_LIMIT");
        waitUntilReset(grantMillis(entries[2]) + millis);
        call(right, "A", 200, "supplier");
        assertArrayEquals(new String[]{"C", "A"}, owners());
        assertEquals(Map.of("A", 3, "B", 1, "C", 1), hits);
        System.out.println("ROLLING boundary " + seconds + "s: fixed A allowed, rolling A=429 wait=" + shopWait
                + " C=429 wait=" + accountWait + "; B aged -> C allowed A blocked; A aged -> A allowed");
    }

    private String[] owners() {
        return java.util.Arrays.stream(grants()).map(e -> e.substring(e.indexOf(':') + 1))
                .toArray(String[]::new);
    }

    @Test
    void rollingConcurrentGateways() throws Exception {
        assertTrue(provisionRolling(60, 5, 2));
        URI[] endpoints = {gateway(QuoteQuota.rolling(a, "vendor", 60, 5, 2)),
                           gateway(QuoteQuota.rolling(b, "vendor", 60, 5, 2))};
        concurrentCalls(endpoints, List.of("A", "B", "C", "D"), 5);
        Map<String, Integer> accounted = new java.util.HashMap<>();
        for (String owner : owners()) accounted.merge(owner, 1, Integer::sum);
        assertEquals(hits, accounted);
        assertEquals(5, grants().length);
        assertTrue(accounted.values().stream().allMatch(n -> n <= 2));
        assertFalse(provisionRolling(60, 5, 2));
        call(endpoints[1], "D", 429, accounted.getOrDefault("D", 0) == 2 ? "SHOP_LIMIT" : "ACCOUNT_LIMIT");
        System.out.println("ROLLING race: 16 requests, 5 forwarded, 11 denied, each shop <= 2; supplier=" + hits);
    }

    @Test
    void rollingRejectsMixedRulesAndBrokenHistory() throws Exception {
        URI endpoint = gateway(QuoteQuota.rolling(a, "vendor", 60, 3, 2));
        URI fixed = gateway(b, 60, 3, 2);
        assertUnavailable(endpoint, "A");
        assertTrue(provisionRolling(60, 3, 2));
        call(endpoint, "A", 200, "supplier");
        var map = a.<String, String>getMap(POLICY, StringCodec.INSTANCE);
        var intact = metadata();
        assertUnavailable(fixed, "B");
        map.put("rule", "v2:60:3:2");
        assertUnavailable(fixed, "B"); // through remains nonnumeric
        map.put("rule", "rolling1:60:4:2");
        assertUnavailable(gateway(QuoteQuota.rolling(b, "vendor", 60, 4, 2)), "B");
        map.putAll(intact);
        map.remove("grants");
        assertUnavailable(endpoint, "B");
        map.put("grants", "0|");
        assertUnavailable(endpoint, "B"); // mirror still has A
        String stamp = firstGrantMicros(intact.get("grants"));
        long t = Long.parseLong(stamp);
        for (String damaged : List.of("2|" + t + ":A;", "1|" + (t + 120_000_000) + ":B;",
                "2|" + t + ":A;" + (t - 1) + ":B;", "1|" + t + ":A;extra", "0|" + "x".repeat(300))) {
            map.putAll(Map.of("grants", damaged, "mirror", damaged));
            assertUnavailable(endpoint, "B");
        }
        map.putAll(intact);
        a.getMap(KEY, StringCodec.INSTANCE).put("total", "1");
        assertUnavailable(endpoint, "B");
        a.getMap(KEY, StringCodec.INSTANCE).delete();
        call(endpoint, "A", 200, "supplier");
        call(endpoint, "A", 429, "SHOP_LIMIT");
        call(endpoint, "B", 200, "supplier");
        assertTrue(map.expire(Duration.ofMinutes(5)));
        assertUnavailable(endpoint, "B");
        assertEquals(Map.of("A", 2, "B", 1), hits);
        stopValkey();
        call(endpoint, "B", 503, "quota unavailable");
        assertEquals(Map.of("A", 2, "B", 1), hits);
        System.out.println("ROLLING missing/mixed/damaged/future/expiring/down=503; A=2 B=1");
    }

    private static String firstGrantMicros(String history) {
        return history.substring(history.indexOf('|') + 1, history.indexOf(':'));
    }

    @Test
    void rollingSameMicrosecondIsNotDeduplicated() throws Exception {
        assertThrows(IllegalArgumentException.class, () -> QuoteQuota.rolling(a, "vendor", 60, 257, 1));
        assertTrue(provisionRolling(60, 3, 2));
        var endpoint = gateway(QuoteQuota.rolling(a, "vendor", 60, 3, 2));
        call(endpoint, "A", 200, "supplier");
        // Deliberate fixture for a tie. Do not claim two HTTP calls occurred in one microsecond.
        String t = firstGrantMicros(metadata().get("grants"));
        String same = "2|" + t + ":A;" + t + ":A;";
        a.<String, String>getMap(POLICY, StringCodec.INSTANCE).putAll(Map.of("grants", same, "mirror", same));
        call(endpoint, "A", 429, "SHOP_LIMIT");
        call(endpoint, "B", 200, "supplier");
        call(endpoint, "C", 429, "ACCOUNT_LIMIT");
        assertArrayEquals(new String[]{"A", "A", "B"}, owners());
        assertEquals(Map.of("A", 1, "B", 1), hits);
        System.out.println("ROLLING injected tie: two A entries retained; B spent last slot; C denied");
    }

    @Test
    void rollingDiscardedGrantDoesNotPayForARetry() throws Exception {
        assertTrue(provisionRolling(60, 2, 1));
        var quota = QuoteQuota.rolling(a, "vendor", 60, 2, 1);
        URI right = gateway(QuoteQuota.rolling(b, "vendor", 60, 2, 1));
        // The first caller never sends its request after receiving a grant.
        assertEquals(QuoteQuota.Result.ALLOW, quota.acquire("A").result());
        var before = metadata();
        call(right, "A", 429, "SHOP_LIMIT");
        assertEquals(before, metadata());
        assertTrue(hits.isEmpty());
        call(right, "B", 200, "supplier");
        call(right, "C", 429, "ACCOUNT_LIMIT");
        assertArrayEquals(new String[]{"A", "B"}, owners());
        assertTrue(a.getMap(POLICY, StringCodec.INSTANCE).delete());
        assertUnavailable(right, "C");
        assertTrue(metadata().isEmpty());
        assertEquals(Map.of("B", 1), hits);
        System.out.println("ROLLING unused grant: retry A denied, only B reached supplier; lost policy=503");
    }

    @Test
    void rollingBoundedHistoryAcceptsItsLargestValidRepresentation() {
        assertTrue(provisionRolling(60, 256, 256));
        String shop = "a".repeat(64);
        var quota = QuoteQuota.rolling(a, "vendor", 60, 256, 256);
        assertEquals(QuoteQuota.Result.ALLOW, quota.acquire(shop).result());
        String t = firstGrantMicros(metadata().get("grants"));
        String seeded = "255|" + (t + ":" + shop + ";").repeat(255);
        a.<String, String>getMap(POLICY, StringCodec.INSTANCE)
                .putAll(Map.of("grants", seeded, "mirror", seeded));
        assertEquals(QuoteQuota.Result.ALLOW, quota.acquire(shop).result());
        assertEquals(256, grants().length);
        var full = metadata();
        assertEquals(QuoteQuota.Result.ACCOUNT_LIMIT, quota.acquire("new").result());
        assertEquals(full, metadata());
        System.out.println("ROLLING seeded 255 grants: 256th accepted, further grant denied");
    }
}
