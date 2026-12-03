package io.github.middlewarelab.undertow;

import io.undertow.Handlers;
import io.undertow.Undertow;
import io.undertow.server.HttpHandler;
import io.undertow.util.Headers;
import io.undertow.util.HttpString;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ReportDispatchTest {
    private static final HttpString EXECUTION_THREAD = new HttpString("X-Lab-Execution-Thread");

    @Test
    void oneIoThreadServesStatusWhileWorkerWaitsForReport() throws Exception {
        var reportEntered = new CountDownLatch(1);
        var releaseReport = new CountDownLatch(1);
        var reportArrivedOnIo = new AtomicBoolean();
        HttpHandler report = exchange -> {
            reportArrivedOnIo.set(exchange.isInIoThread());
            exchange.dispatch(() -> {
                exchange.getResponseHeaders().put(EXECUTION_THREAD, exchange.isInIoThread() ? "io" : "worker");
                reportEntered.countDown();
                try {
                    if (!releaseReport.await(8, TimeUnit.SECONDS)) {
                        exchange.setStatusCode(504);
                        exchange.endExchange();
                        return;
                    }
                    exchange.getResponseSender().send("east:42");
                } catch (InterruptedException exception) {
                    Thread.currentThread().interrupt();
                    exchange.setStatusCode(503);
                    exchange.endExchange();
                }
            });
        };
        var server = Undertow.builder()
                .setIoThreads(1)
                .setWorkerThreads(2)
                .addHttpListener(0, "127.0.0.1")
                .setHandler(Handlers.path()
                        .addExactPath("/shipment-report", report)
                        .addExactPath("/status", exchange -> {
                            exchange.getResponseHeaders().put(EXECUTION_THREAD, exchange.isInIoThread() ? "io" : "worker");
                            exchange.getResponseHeaders().put(Headers.CONTENT_TYPE, "text/plain");
                            exchange.getResponseSender().send("ready");
                        }))
                .build();
        server.start();
        try (var client = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(2))
                .build()) {
            int port = ((InetSocketAddress) server.getListenerInfo().getFirst().getAddress()).getPort();
            var reportResponse = client.sendAsync(request(port, "/shipment-report"), HttpResponse.BodyHandlers.ofString());
            try {
                assertTrue(reportEntered.await(3, TimeUnit.SECONDS), "Report did not reach the worker");
                assertTrue(reportArrivedOnIo.get(), "The initial handler did not run on the I/O thread");
                var status = client.send(request(port, "/status"), HttpResponse.BodyHandlers.ofString());
                assertEquals(200, status.statusCode());
                assertEquals("ready", status.body());
                assertEquals("io", status.headers().firstValue(EXECUTION_THREAD.toString()).orElseThrow());
                assertFalse(reportResponse.isDone(), "The report must still be held when status responds");
                System.out.println("Status returned 200 on the only I/O thread while the report was still held");
            } finally {
                releaseReport.countDown();
            }
            var completed = reportResponse.get(3, TimeUnit.SECONDS);
            assertEquals(200, completed.statusCode());
            assertEquals("east:42", completed.body());
            assertEquals("worker", completed.headers().firstValue(EXECUTION_THREAD.toString()).orElseThrow());
            System.out.println("Report returned 200 and east:42 from the worker after release");
        } finally {
            server.stop();
        }
    }

    private static HttpRequest request(int port, String path) {
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
    }
}
