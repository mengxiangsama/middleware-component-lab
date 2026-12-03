package io.github.middlewarelab.retrofithttp;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import okhttp3.OkHttpClient;
import okhttp3.ResponseBody;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import retrofit2.Call;
import retrofit2.Response;
import retrofit2.Retrofit;
import retrofit2.http.GET;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentExportStreamingTest {
    private static final String FIRST = "shipment_id,status\nSHP-42,READY\n";
    private static final String LAST = "SHP-43,PACKING\n";
    private static final byte[] HEAD = FIRST.getBytes(StandardCharsets.UTF_8);
    private static final byte[] TAIL = LAST.getBytes(StandardCharsets.UTF_8);
    private static final byte[] CSV = (FIRST + LAST).getBytes(StandardCharsets.UTF_8);

    @TempDir
    Path directory;

    private final OkHttpClient transport = new OkHttpClient.Builder()
            .connectTimeout(Duration.ofSeconds(2))
            .readTimeout(Duration.ofSeconds(5))
            .callTimeout(Duration.ofSeconds(10))
            .build();
    private final ExecutorService worker = Executors.newSingleThreadExecutor();

    @AfterEach
    void closeClient() throws InterruptedException {
        transport.dispatcher().cancelAll();
        transport.connectionPool().evictAll();
        transport.dispatcher().executorService().shutdown();
        worker.shutdownNow();
        assertTrue(worker.awaitTermination(5, TimeUnit.SECONDS));
    }

    @Test
    void streamingBodyCanBeReadAndWrittenBeforeTheLastRowIsSent() throws Exception {
        try (var export = new GatedExport()) {
            var api = retrofit(export).create(ShipmentExportClient.class);
            var response = worker.submit(api.download()::execute);
            export.awaitFirstPart();
            Path destination = directory.resolve("shipments.csv");

            try (var body = successBody(response.get(3, TimeUnit.SECONDS));
                 var output = Files.newOutputStream(destination)) {
                var input = body.byteStream();
                byte[] first = new byte[HEAD.length];
                assertEquals(first.length, input.readNBytes(first, 0, first.length));
                assertArrayEquals(HEAD, first);
                output.write(first);
                assertEquals(1, export.releaseTail.getCount());

                export.releaseTail.countDown();
                assertEquals(TAIL.length, input.transferTo(output));
            }

            assertEquals(CSV.length, Files.size(destination));
            byte[] downloaded = Files.readAllBytes(destination);
            assertArrayEquals(CSV, downloaded);
            String sha256 = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(downloaded));
            System.out.printf("Streaming read %d bytes before last row; saved %d bytes, SHA-256=%s%n",
                    HEAD.length, downloaded.length, sha256);
        }
    }

    @Test
    void defaultResponseBodyWaitsForTheCompleteHttpResponse() throws Exception {
        try (var export = new GatedExport()) {
            var api = retrofit(export).create(BufferedShipmentExport.class);
            var response = worker.submit(api.download()::execute);
            export.awaitFirstPart();

            assertThrows(TimeoutException.class, () -> response.get(250, TimeUnit.MILLISECONDS));
            export.releaseTail.countDown();

            try (var body = successBody(response.get(3, TimeUnit.SECONDS))) {
                assertArrayEquals(CSV, body.bytes());
            }
            System.out.println("Default response waited for the final CSV row");
        }
    }

    private Retrofit retrofit(GatedExport export) {
        return new Retrofit.Builder()
                .baseUrl("http://127.0.0.1:" + export.port() + "/")
                .client(transport)
                .build();
    }

    private static ResponseBody successBody(Response<ResponseBody> response) {
        assertEquals(200, response.code());
        var body = response.body();
        assertNotNull(body);
        return body;
    }

    private interface BufferedShipmentExport {
        @GET("exports/shipments.csv")
        Call<ResponseBody> download();
    }

    private static final class GatedExport implements AutoCloseable {
        private final CountDownLatch firstFlushed = new CountDownLatch(1);
        private final CountDownLatch releaseTail = new CountDownLatch(1);
        private final HttpServer server;

        private GatedExport() throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/exports/shipments.csv", this::send);
            server.start();
        }

        private int port() {
            return server.getAddress().getPort();
        }

        private void awaitFirstPart() throws InterruptedException {
            assertTrue(firstFlushed.await(3, TimeUnit.SECONDS), "HTTP server did not flush the first part");
        }

        private void send(HttpExchange exchange) throws IOException {
            try (exchange) {
                exchange.getResponseHeaders().set("Content-Type", "text/csv; charset=UTF-8");
                exchange.sendResponseHeaders(200, CSV.length);
                try (var output = exchange.getResponseBody()) {
                    output.write(HEAD);
                    output.flush();
                    firstFlushed.countDown();
                    if (releaseTail.await(8, TimeUnit.SECONDS)) {
                        output.write(TAIL);
                    }
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                }
            }
        }

        @Override
        public void close() {
            releaseTail.countDown();
            server.stop(0);
        }
    }
}
