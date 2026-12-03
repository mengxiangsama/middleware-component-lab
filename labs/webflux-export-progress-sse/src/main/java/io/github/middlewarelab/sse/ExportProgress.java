package io.github.middlewarelab.sse;

import reactor.core.publisher.Flux;
import reactor.core.publisher.Sinks;

final class ExportProgress {
    record Event(long id, String status) {
    }

    private final Sinks.Many<Event> history = Sinks.many().replay().all();
    private long lastId;

    synchronized void record(String status) {
        long id = lastId + 1;
        history.tryEmitNext(new Event(id, status)).orThrow();
        lastId = id;
    }

    synchronized void finish() {
        history.tryEmitComplete().orThrow();
    }

    Flux<Event> after(long id) {
        return history.asFlux().filter(event -> event.id() > id);
    }
}
