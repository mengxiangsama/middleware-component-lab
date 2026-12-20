package io.github.middlewarelab.threadbulkhead;

import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;
import org.apache.hc.client5.http.classic.methods.HttpGet;
import org.apache.hc.client5.http.config.RequestConfig;
import org.apache.hc.client5.http.impl.classic.CloseableHttpClient;
import org.apache.hc.client5.http.impl.classic.HttpClients;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManager;
import org.apache.hc.core5.http.io.entity.EntityUtils;
import org.apache.hc.core5.util.Timeout;

import java.io.IOException;
import java.net.URI;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeoutException;
import java.util.function.BooleanSupplier;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.NANOSECONDS;

/** Share across carriers. The application owns the supplied connection manager and worker pools. */
public final class ApacheQuoteTransport implements AutoCloseable {
    private final ScheduledThreadPoolExecutor deadlines = new ScheduledThreadPoolExecutor(1);
    private final CloseableHttpClient http;

    public ApacheQuoteTransport(PoolingHttpClientConnectionManager connections) {
        deadlines.setRemoveOnCancelPolicy(true);
        http = HttpClients.custom().setConnectionManager(connections).setConnectionManagerShared(true)
                .disableAutomaticRetries().disableRedirectHandling().disableCookieManagement().build();
    }

    public CarrierQuoteClient carrier(ThreadPoolBulkhead workers, URI endpoint) {
        return new CarrierQuoteClient(workers, this::get, endpoint);
    }

    private String get(URI uri, CarrierQuoteClient.Deadline deadline, BooleanSupplier done)
            throws IOException, TimeoutException {
        var request = new HttpGet(uri);
        long left = deadline.remaining();
        if (left <= 0) {
            throw new TimeoutException("Expired before leasing a connection");
        }
        // Zero can mean an unbounded timeout. These limits alone would restart the clock per phase.
        var limit = Timeout.ofMilliseconds(1 + NANOSECONDS.toMillis(left - 1));
        request.setConfig(RequestConfig.custom()
                .setConnectionRequestTimeout(limit).setResponseTimeout(limit).build());
        var expiry = deadlines.schedule(request::cancel, deadline.remaining(), NANOSECONDS);
        try {
            if (deadline.remaining() <= 0 || done.getAsBoolean()) {
                throw new TimeoutException("Checkout no longer waiting");
            }
            return http.execute(request, response -> {
                if (response.getCode() != 200) {
                    throw new IOException("Quote HTTP " + response.getCode());
                }
                if (response.getEntity() == null) {
                    throw new IOException("Missing freight price");
                }
                return EntityUtils.toString(response.getEntity(), UTF_8);
            });
        } finally {
            expiry.cancel(false);
        }
    }

    @Override
    public void close() throws IOException {
        try {
            http.close();
        } finally {
            deadlines.shutdownNow();
        }
    }
}
