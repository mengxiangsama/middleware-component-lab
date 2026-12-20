package io.github.middlewarelab.redisson;

import org.apache.hc.client5.http.classic.methods.HttpGet;
import org.apache.hc.client5.http.config.ConnectionConfig;
import org.apache.hc.client5.http.config.RequestConfig;
import org.apache.hc.client5.http.impl.classic.CloseableHttpClient;
import org.apache.hc.client5.http.impl.classic.HttpClients;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManagerBuilder;
import org.apache.hc.core5.util.Timeout;
import org.redisson.client.RedisException;

import java.io.Closeable;
import java.io.IOException;
import java.net.URI;
import java.util.Objects;

import static java.nio.charset.StandardCharsets.UTF_8;

/** Reuse one instance per trusted supplier endpoint and account. The lab supplier returns small UTF-8 bodies. */
public final class SupplierQuotes implements Closeable {
    public record Reply(int status, String body, long retryAfterSeconds) {}

    private final QuoteQuota quota;
    private final URI endpoint;
    private final CloseableHttpClient http;

    public SupplierQuotes(QuoteQuota quota, URI endpoint) {
        this.quota = Objects.requireNonNull(quota);
        if (endpoint.getHost() == null || endpoint.getRawUserInfo() != null
                || !("http".equals(endpoint.getScheme()) || "https".equals(endpoint.getScheme()))
                || !endpoint.getRawPath().endsWith("/") || endpoint.getRawQuery() != null
                || endpoint.getRawFragment() != null) {
            throw new IllegalArgumentException("Expected a configured HTTP(S) base ending in /");
        }
        this.endpoint = endpoint;
        var timeout = Timeout.ofSeconds(2);
        var pool = PoolingHttpClientConnectionManagerBuilder.create()
                .setDefaultConnectionConfig(ConnectionConfig.custom()
                        .setConnectTimeout(timeout).build())
                .build();
        http = HttpClients.custom()
                .setConnectionManager(pool)
                .setDefaultRequestConfig(RequestConfig.custom()
                        .setConnectionRequestTimeout(timeout)
                        .setResponseTimeout(timeout)
                        .setAuthenticationEnabled(false)
                        .build())
                .disableAutomaticRetries()
                .disableRedirectHandling()
                .disableCookieManagement()
                .build();
    }

    /** One explicit call per attempt. Never refund an ambiguous failure. */
    public Reply quote(String verifiedShopId) {
        QuoteQuota.Decision decision;
        try {
            decision = quota.acquire(verifiedShopId);
        } catch (RedisException unavailable) {
            return new Reply(503, "quota unavailable", 0);
        }
        if (decision.result() != QuoteQuota.Result.ALLOW) {
            return new Reply(429, decision.result().name(), decision.retryAfterSeconds());
        }

        // acquire has already validated the shop ID as a single safe path segment.
        var request = new HttpGet(endpoint.resolve(verifiedShopId));
        try {
            return http.execute(request, response -> {
                int status = response.getCode();
                if (status >= 300 && status < 400) {
                    return new Reply(502, "supplier redirect blocked", 0);
                }
                var entity = response.getEntity();
                if (entity == null) return new Reply(status, "", 0);
                byte[] bytes = entity.getContent().readNBytes(8193);
                if (bytes.length > 8192) return new Reply(502, "supplier response too large", 0);
                return new Reply(status, new String(bytes, UTF_8), 0);
            });
        } catch (IOException unavailable) {
            return new Reply(502, "supplier outcome unknown", 0);
        }
    }

    @Override
    public void close() throws IOException {
        http.close();
    }
}
