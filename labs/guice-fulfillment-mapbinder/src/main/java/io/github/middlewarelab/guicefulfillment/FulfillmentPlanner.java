package io.github.middlewarelab.guicefulfillment;

import jakarta.inject.Inject;

import java.util.Map;

public final class FulfillmentPlanner {
    private final Map<Mode, HandoffStrategy> strategies;

    @Inject
    public FulfillmentPlanner(Map<Mode, HandoffStrategy> strategies) {
        this.strategies = strategies;
    }

    public HandoffPlan plan(String shipmentId, Mode mode) {
        HandoffStrategy strategy = strategies.get(mode);
        if (strategy == null) {
            throw new IllegalArgumentException("No fulfillment strategy for " + mode);
        }
        return strategy.plan(shipmentId);
    }

    public enum Mode {
        PICKUP, COURIER, LOCKER
    }

    @FunctionalInterface
    public interface HandoffStrategy {
        HandoffPlan plan(String shipmentId);
    }

    public record HandoffPlan(String shipmentId, String nextQueue) {
    }
}
