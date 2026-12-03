package io.github.middlewarelab.sse;

import java.time.Duration;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.http.server.reactive.ReactorHttpHandlerAdapter;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.server.RouterFunctions;
import reactor.core.publisher.Flux;
import reactor.netty.DisposableServer;
import reactor.netty.http.server.HttpServer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ExportProgressHttpTest {
    private static final Duration WAIT = Duration.ofSeconds(5);
    private static final String EXPORT_ID = "warehouse-batch-1";
    private static final String EVENTS_PATH = "/exports/" + EXPORT_ID + "/events";

    @Test
    void reconnectReplaysMissedProgressThenStreamsNewProgress() {
        ExportProgress progress = new ExportProgress();
        DisposableServer server = start(progress);
        try {
            WebClient client = client(server);
            progress.record("reading-stock");
            ServerSentEvent<String> first = events(client, null).take(1).blockLast(WAIT);

            assertNotNull(first);
            assertEquals("1", first.id());
            assertEquals("progress", first.event());
            assertEquals("reading-stock", first.data());

            progress.record("writing-csv");
            List<ServerSentEvent<String>> resumed = events(client, first.id())
                    .doOnNext(event -> {
                        if ("2".equals(event.id())) {
                            progress.record("completed");
                            progress.finish();
                        }
                    })
                    .collectList()
                    .block(WAIT);

            assertNotNull(resumed);
            assertEquals(List.of("2", "3"), resumed.stream().map(ServerSentEvent::id).toList());
            assertEquals(List.of("progress", "progress"), resumed.stream().map(ServerSentEvent::event).toList());
            assertEquals(List.of("writing-csv", "completed"), resumed.stream().map(ServerSentEvent::data).toList());
        } finally {
            server.disposeNow(WAIT);
        }
    }

    @Test
    void rejectsInvalidCursorAndUnknownExport() {
        DisposableServer server = start(new ExportProgress());
        try {
            WebClient client = client(server);
            assertEquals(HttpStatus.BAD_REQUEST, status(client, EVENTS_PATH, "invalid"));
            assertEquals(HttpStatus.BAD_REQUEST, status(client, EVENTS_PATH, "-1"));
            assertEquals(HttpStatus.NOT_FOUND, status(client, "/exports/unknown/events", "1"));
        } finally {
            server.disposeNow(WAIT);
        }
    }

    private static DisposableServer start(ExportProgress progress) {
        var handler = RouterFunctions.toHttpHandler(ExportProgressRoute.build(EXPORT_ID, progress));
        return HttpServer.create().host("127.0.0.1").port(0)
                .handle(new ReactorHttpHandlerAdapter(handler))
                .bindNow(WAIT);
    }

    private static WebClient client(DisposableServer server) {
        return WebClient.create("http://127.0.0.1:" + server.port());
    }

    private static Flux<ServerSentEvent<String>> events(WebClient client, String lastEventId) {
        var request = client.get().uri(EVENTS_PATH).accept(MediaType.TEXT_EVENT_STREAM);
        if (lastEventId != null) {
            request.header(ExportProgressRoute.LAST_EVENT_ID, lastEventId);
        }
        return request.exchangeToFlux(response -> {
            assertEquals(HttpStatus.OK, response.statusCode());
            assertTrue(response.headers().contentType()
                    .filter(MediaType.TEXT_EVENT_STREAM::isCompatibleWith)
                    .isPresent());
            return response.bodyToFlux(ExportProgressRoute.SSE_TYPE);
        });
    }

    private static HttpStatusCode status(WebClient client, String path, String lastEventId) {
        return client.get().uri(path).header(ExportProgressRoute.LAST_EVENT_ID, lastEventId)
                .exchangeToMono(response -> response.releaseBody().thenReturn(response.statusCode()))
                .block(WAIT);
    }
}
