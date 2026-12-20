package io.github.middlewarelab.threadbulkhead;

import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;
import org.apache.hc.client5.http.classic.methods.HttpGet;
import org.apache.hc.client5.http.config.RequestConfig;
import org.apache.hc.client5.http.impl.classic.CloseableHttpClient;
import org.apache.hc.client5.http.impl.classic.HttpClients;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManager;
import org.apache.hc.client5.http.protocol.HttpClientContext;
import org.apache.hc.core5.http.ClassicHttpResponse;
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
    private static final String ADMISSION = "quote.admission";

    @FunctionalInterface
    private interface Admission {
        void check() throws IOException;
    }

    public ApacheQuoteTransport(PoolingHttpClientConnectionManager connections) {
        deadlines.setRemoveOnCancelPolicy(true);
        http = HttpClients.custom().setConnectionManager(connections).setConnectionManagerShared(true)
                .disableAutomaticRetries().disableRedirectHandling().disableCookieManagement()
                .addRequestInterceptorLast((request, entity, context) -> {
                    // Classic 5.6.5 runs request interceptors after leasing and before sending.
                    if (!(context.getAttribute(ADMISSION) instanceof Admission admission)) {
                        throw new IOException("Missing quote admission");
                    }
                    admission.check();
                }).build();
    }

    public CarrierQuoteClient carrier(ThreadPoolBulkhead workers, URI endpoint) {
        return new CarrierQuoteClient(workers, this::get, endpoint);
    }

    static final class RetryAfter extends IOException {
        final long delayNanos;

        private RetryAfter(int seconds) {
            super("Quote HTTP 503");
            delayNanos = java.util.concurrent.TimeUnit.SECONDS.toNanos(seconds);
        }
    }

    private String get(URI uri, CarrierQuoteClient.Deadline deadline, BooleanSupplier done)
            throws IOException, TimeoutException {
        return get(uri, deadline, done, 1, () -> true);
    }

    String get(URI uri, CarrierQuoteClient.Deadline deadline, BooleanSupplier done,
               long minimumNanos, BooleanSupplier acquire) throws IOException, TimeoutException {
        var request = new HttpGet(uri);
        var context = HttpClientContext.create();
        context.setAttribute(ADMISSION, (Admission) () -> {
            if (done.getAsBoolean() || deadline.remaining() < minimumNanos) {
                throw new IOException("Quote no longer eligible after lease");
            }
            if (!acquire.getAsBoolean()) {
                throw new IOException("No local quote permit");
            }
        });
        long left = deadline.remaining();
        if (left <= 0) {
            throw new TimeoutException("Expired before leasing a connection");
        }
        // Zero can mean an unbounded timeout. These limits alone would restart the clock per phase.
        var limit = Timeout.ofMilliseconds(1 + NANOSECONDS.toMillis(left - 1));
        request.setConfig(RequestConfig.custom()
                .setConnectionRequestTimeout(limit).setResponseTimeout(limit).setAuthenticationEnabled(false).build());
        var expiry = deadlines.schedule(request::cancel, deadline.remaining(), NANOSECONDS);
        try {
            if (deadline.remaining() <= 0 || done.getAsBoolean()) {
                throw new TimeoutException("Checkout no longer waiting");
            }
            return http.execute(request, context, response -> {
                if (response.getCode() != 200) {
                    throw unavailable(response);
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

    private static IOException unavailable(ClassicHttpResponse response) {
        var headers = response.getHeaders("Retry-After");
        // This supplier contract accepts one positive delay in seconds, never an HTTP date.
        if (response.getCode() == 503 && headers.length == 1) {
            String value = headers[0].getValue();
            if (value != null && value.matches("[0-9]{1,9}")) {
                int seconds = Integer.parseInt(value);
                if (seconds > 0) {
                    return new RetryAfter(seconds);
                }
            }
        }
        return new IOException("Quote HTTP " + response.getCode());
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
