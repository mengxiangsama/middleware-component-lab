package io.github.middlewarelab.quotes;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.publisher.Sinks;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class WarehouseQuoteOrderTest {
    private static final List<String> WAREHOUSES = List.of("east", "west", "north");

    @Test
    void flatMapEmitsAsEachQuoteIsReady() {
        var service = new QuoteFixture();
        var observed = new Observation();
        var subscription = Flux.fromIterable(WAREHOUSES)
                .flatMap(service::request, 2)
                .subscribe(observed.results::add, observed.errors::add, () -> observed.completed = true);
        try {
            assertEquals(List.of("east", "west"), service.started);
            service.reply("west");
            assertEquals(List.of("west"), observed.results);
            assertEquals(WAREHOUSES, service.started);
            assertFalse(observed.completed);
            service.reply("north");
            service.reply("east");
            assertEquals(List.of("west", "north", "east"), observed.results);
            assertTrue(observed.errors.isEmpty(), observed.errors.toString());
            assertTrue(observed.completed);
            System.out.println("flatMap: west emitted immediately and north started while east was still pending");
        } finally {
            subscription.dispose();
        }
    }

    @Test
    void flatMapSequentialKeepsInputOrderWithEarlySubscriptions() {
        var service = new QuoteFixture();
        var observed = new Observation();
        var subscription = Flux.fromIterable(WAREHOUSES)
                .flatMapSequential(service::request, 2)
                .subscribe(observed.results::add, observed.errors::add, () -> observed.completed = true);
        try {
            assertEquals(List.of("east", "west"), service.started);
            service.reply("west");
            assertTrue(observed.results.isEmpty());
            assertEquals(List.of("east", "west"), service.started);
            assertFalse(observed.completed);
            service.reply("east");
            assertEquals(List.of("east", "west"), observed.results);
            assertEquals(WAREHOUSES, service.started);
            service.reply("north");
            assertEquals(WAREHOUSES, observed.results);
            assertTrue(observed.errors.isEmpty(), observed.errors.toString());
            assertTrue(observed.completed);
            System.out.println("flatMapSequential: west finished early, results emitted in order east, west, north");
        } finally {
            subscription.dispose();
        }
    }

    private static final class Observation {
        private final List<String> results = new ArrayList<>();
        private final List<Throwable> errors = new ArrayList<>();
        private boolean completed;
    }

    private static final class QuoteFixture {
        private final List<String> started = new ArrayList<>();
        private final Map<String, Sinks.One<String>> replies = Map.of(
                "east", Sinks.one(), "west", Sinks.one(), "north", Sinks.one());

        private Mono<String> request(String warehouse) {
            return Mono.defer(() -> {
                started.add(warehouse);
                return replies.get(warehouse).asMono();
            });
        }

        private void reply(String warehouse) {
            assertEquals(Sinks.EmitResult.OK, replies.get(warehouse).tryEmitValue(warehouse));
        }
    }
}
