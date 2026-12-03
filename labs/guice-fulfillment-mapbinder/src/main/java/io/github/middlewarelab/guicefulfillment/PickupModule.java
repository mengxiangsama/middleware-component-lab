package io.github.middlewarelab.guicefulfillment;

import com.google.inject.AbstractModule;
import com.google.inject.multibindings.MapBinder;
import io.github.middlewarelab.guicefulfillment.FulfillmentPlanner.HandoffPlan;
import io.github.middlewarelab.guicefulfillment.FulfillmentPlanner.HandoffStrategy;
import io.github.middlewarelab.guicefulfillment.FulfillmentPlanner.Mode;

public final class PickupModule extends AbstractModule {
    @Override
    protected void configure() {
        MapBinder.newMapBinder(binder(), Mode.class, HandoffStrategy.class)
                .addBinding(Mode.PICKUP)
                .toInstance(shipment -> new HandoffPlan(shipment, "pickup-desk"));
    }
}
