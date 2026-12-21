package io.github.middlewarelab.redisson;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.redisson.api.RScript;
import org.redisson.api.RedissonClient;
import org.redisson.client.codec.StringCodec;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CopyOnWriteArrayList;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Run explicitly with -Dtest=ProxyQuotaIT and NGINX_BIN pointing at a local nginx executable. */
@Timeout(65)
class ProxyQuotaIT extends ValkeyFixture {
    private static final String KEY = "quote:fixed:{vendor}";
    private static final String HOST = "127.0.0.1";
    private final List<String> receipts = new CopyOnWriteArrayList<>();
    private HttpServer primary;
    private HttpServer backup;
    private Process proxy;
    private RedissonClient a;
    private RedissonClient b;

    @AfterEach
    void closeServices() throws InterruptedException {
        if (proxy != null) stop(proxy);
        if (primary != null) primary.stop(0);
        if (backup != null) backup.stop(0);
        if (a != null) a.shutdown();
        if (b != null) b.shutdown();
    }

    private HttpServer supplier(String name) throws IOException {
        var server = HttpServer.create(new InetSocketAddress(HOST, 0), 16);
        server.createContext("/", exchange -> {
            try (exchange) {
                receipts.add(name + exchange.getRequestURI());
                // The first primary GET is counted, then the connection dies before response headers.
                if (name.equals("primary") && receipts.size() == 1) return;
                byte[] body = name.getBytes(UTF_8);
                exchange.sendResponseHeaders(200, body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        return server;
    }

    private static String peer(HttpServer server) {
        return HOST + ":" + server.getAddress().getPort();
    }

    private URI start(boolean singleAttempt) throws Exception {
        a = connect(address);
        b = connect(address);
        a.<String, String>getMap("quote:policy:{vendor}", StringCodec.INSTANCE)
                .putAll(Map.of("rule", "v2:60:2:2", "through", "0"));
        primary = supplier("primary");
        backup = supplier("backup");
        int port;
        try (var socket = new ServerSocket()) {
            socket.bind(new InetSocketAddress(HOST, 0));
            port = socket.getLocalPort();
        }
        Files.createDirectories(workspace.resolve("logs"));
        try (var snippet = getClass().getResourceAsStream("/supplier-attempt.conf")) {
            Files.copy(Objects.requireNonNull(snippet), workspace.resolve("supplier-attempt.conf"));
        }
        // max_fails=0 keeps the next independent application attempt on the primary in this test.
        Files.writeString(workspace.resolve("nginx.conf"), """
                daemon off;
                master_process off;
                pid nginx.pid;
                error_log stderr notice;
                events { worker_connections 64; }
                http {
                    client_body_temp_path client_tmp;
                    proxy_temp_path proxy_tmp;
                    fastcgi_temp_path fastcgi_tmp;
                    uwsgi_temp_path uwsgi_tmp;
                    scgi_temp_path scgi_tmp;
                    log_format attempts '$status|$upstream_addr|$upstream_status';
                    access_log off;
                    upstream supplier {
                        server %s max_fails=0;
                        server %s backup;
                    }
                    server {
                        listen 127.0.0.1:%d;
                        location / {
                            access_log attempts.log attempts;
                            proxy_connect_timeout 500ms;
                            proxy_read_timeout 1s;
                            %s
                            proxy_pass http://supplier;
                        }
                    }
                }
                """.formatted(peer(primary), peer(backup), port,
                singleAttempt ? "include supplier-attempt.conf;" : ""));
        var binary = Path.of(Objects.requireNonNull(System.getenv("NGINX_BIN"), "Set NGINX_BIN"));
        assertTrue(binary.isAbsolute() && Files.isExecutable(binary));
        var log = workspace.resolve("nginx.log");
        proxy = new ProcessBuilder(binary.toString(), "-p", workspace + "/", "-c", "nginx.conf", "-e", "stderr")
                .directory(workspace.toFile()).redirectErrorStream(true).redirectOutput(log.toFile()).start();
        var pidFile = workspace.resolve("nginx.pid");
        long deadline = System.nanoTime() + SECONDS.toNanos(5);
        while (proxy.isAlive() && System.nanoTime() < deadline) {
            if (Files.exists(pidFile) && Files.readString(pidFile).trim().equals(Long.toString(proxy.pid()))) {
                return URI.create("http://" + HOST + ":" + port + "/");
            }
            Thread.sleep(25);
        }
        throw new AssertionError("NGINX did not start: " + Files.readString(log));
    }

    private void readyWindow() throws InterruptedException {
        long now = a.getScript(StringCodec.INSTANCE).eval(RScript.Mode.READ_WRITE,
                "local t=redis.call('TIME'); return t[1]*1000+math.floor(t[2]/1000)",
                RScript.ReturnType.LONG, List.of(KEY));
        long left = 60000 - now % 60000;
        if (left < 15000) Thread.sleep(left + 15);
    }

    private Map<String, String> checkGrants(String count) {
        var state = a.<String, String>getMap(KEY, StringCodec.INSTANCE).readAllMap();
        for (String field : List.of("total", "shop:A", "copy:A")) assertEquals(count, state.get(field), field);
        return state;
    }

    private void checkAttempts(String... lines) throws Exception {
        assertTrue(proxy.isAlive());
        stop(proxy);
        assertEquals(List.of(lines), Files.readAllLines(workspace.resolve("attempts.log")));
    }

    @Test
    void defaultCanHideTwoReceiptsBehindOneGrant() throws Exception {
        var endpoint = start(false);
        try (var left = new SupplierQuotes(new QuoteQuota(a, "vendor", 60, 2, 2), endpoint)) {
            readyWindow();
            assertEquals(new SupplierQuotes.Reply(200, "backup", 0), left.quote("A"));
            checkGrants("1");
            assertEquals(List.of("primary/A", "backup/A"), receipts);
            checkAttempts("200|" + peer(primary) + ", " + peer(backup) + "|502, 200");
            System.out.println("PROXY default grants=1 proxy=1 primary=1 backup=1 status=200");
        }
    }

    @Test
    void offRequiresNewGrantAcrossClientsAndKeepsRejectionsLocal() throws Exception {
        var endpoint = start(true);
        try (var left = new SupplierQuotes(new QuoteQuota(a, "vendor", 60, 2, 2), endpoint);
             var right = new SupplierQuotes(new QuoteQuota(b, "vendor", 60, 2, 2), endpoint)) {
            readyWindow();
            assertEquals(502, left.quote("A").status());
            checkGrants("1");
            assertEquals(List.of("primary/A"), receipts);
            assertEquals(new SupplierQuotes.Reply(200, "primary", 0), right.quote("A"));
            var full = checkGrants("2");
            var shopDenied = left.quote("A");
            var accountDenied = right.quote("B");
            assertEquals(429, shopDenied.status());
            assertEquals("SHOP_LIMIT", shopDenied.body());
            assertEquals(429, accountDenied.status());
            assertEquals("ACCOUNT_LIMIT", accountDenied.body());
            a.getMap("quote:policy:{vendor}", StringCodec.INSTANCE).delete();
            assertEquals(503, right.quote("B").status());
            assertEquals(full, checkGrants("2"));
            assertEquals(List.of("primary/A", "primary/A"), receipts);
            checkAttempts("502|" + peer(primary) + "|502", "200|" + peer(primary) + "|200");
            System.out.println("PROXY off grants=2 proxy=2 primary=2 backup=0 status=502,200,429,429,503");
        }
    }
}
