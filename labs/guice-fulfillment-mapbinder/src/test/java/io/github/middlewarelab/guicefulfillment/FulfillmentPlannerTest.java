package io.github.middlewarelab.guicefulfillment;

import com.google.inject.CreationException;
import com.google.inject.Guice;
import com.google.inject.Module;
import com.google.inject.multibindings.MapBinder;
import org.junit.jupiter.api.Test;
import io.github.middlewarelab.guicefulfillment.FulfillmentPlanner.HandoffPlan;
import io.github.middlewarelab.guicefulfillment.FulfillmentPlanner.HandoffStrategy;
import io.github.middlewarelab.guicefulfillment.FulfillmentPlanner.Mode;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FulfillmentPlannerTest {
    @Test
    void usesTheStrategyContributedByEachModule() {
        var injector = Guice.createInjector(new PickupModule(), new CourierModule());
        var planner = injector.getInstance(FulfillmentPlanner.class);

        assertEquals(new HandoffPlan("SHP-42", "pickup-desk"), planner.plan("SHP-42", Mode.PICKUP));
        assertEquals(new HandoffPlan("SHP-42", "carrier-handoff"), planner.plan("SHP-42", Mode.COURIER));
        System.out.println("SHP-42: PICKUP -> pickup-desk, COURIER -> carrier-handoff");
    }

    @Test
    void rejectsAModeWithNoModuleContribution() {
        var planner = Guice.createInjector(new PickupModule(), new CourierModule())
                .getInstance(FulfillmentPlanner.class);

        var error = assertThrows(IllegalArgumentException.class, () -> planner.plan("SHP-42", Mode.LOCKER));
        assertEquals("No fulfillment strategy for LOCKER", error.getMessage());
    }

    @Test
    void failsDuringInjectorCreationIfTwoModulesContributeTheSameKey() {
        Module duplicatePickup = binder -> MapBinder.newMapBinder(binder, Mode.class, HandoffStrategy.class)
                .addBinding(Mode.PICKUP)
                .toInstance(shipment -> new HandoffPlan(shipment, "alternate-pickup"));

        var error = assertThrows(CreationException.class,
                () -> Guice.createInjector(new PickupModule(), new CourierModule(), duplicatePickup));
        assertTrue(error.getMessage().contains("DuplicateMapKey"), error.getMessage());
        assertTrue(error.getMessage().contains("PICKUP"), error.getMessage());
        System.out.println("Injector creation rejected duplicate PICKUP: DuplicateMapKey");
    }
}
