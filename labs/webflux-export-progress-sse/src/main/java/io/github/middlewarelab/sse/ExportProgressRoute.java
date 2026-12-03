package io.github.middlewarelab.sse;

import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.MediaType;
import org.springframework.http.codec.ServerSentEvent;
import org.springframework.web.reactive.function.server.RouterFunction;
import org.springframework.web.reactive.function.server.RouterFunctions;
import org.springframework.web.reactive.function.server.ServerResponse;
import reactor.core.publisher.Flux;

final class ExportProgressRoute {
    static final String LAST_EVENT_ID = "Last-Event-ID";
    static final ParameterizedTypeReference<ServerSentEvent<String>> SSE_TYPE = new ParameterizedTypeReference<>() {};

    private ExportProgressRoute() {
    }

    static RouterFunction<ServerResponse> build(String exportId, ExportProgress progress) {
        return RouterFunctions.route().GET("/exports/{exportId}/events", request -> {
            if (!exportId.equals(request.pathVariable("exportId"))) {
                return ServerResponse.notFound().build();
            }

            String header = request.headers().firstHeader(LAST_EVENT_ID);
            long cursor;
            try {
                cursor = header == null ? 0 : Long.parseLong(header);
            } catch (NumberFormatException invalidCursor) {
                return ServerResponse.badRequest().build();
            }
            if (cursor < 0) {
                return ServerResponse.badRequest().build();
            }

            Flux<ServerSentEvent<String>> events = progress.after(cursor)
                    .map(event -> ServerSentEvent.builder(event.status())
                            .id(Long.toString(event.id()))
                            .event("progress")
                            .build());
            return ServerResponse.ok().contentType(MediaType.TEXT_EVENT_STREAM).body(events, SSE_TYPE);
        }).build();
    }
}
