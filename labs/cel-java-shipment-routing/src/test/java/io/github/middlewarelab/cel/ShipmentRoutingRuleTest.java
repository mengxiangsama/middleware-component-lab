package io.github.middlewarelab.cel;

import dev.cel.common.CelValidationException;
import io.github.middlewarelab.cel.ShipmentRoutingRule.Shipment;
import org.junit.jupiter.api.Test;

import static io.github.middlewarelab.cel.ShipmentRoutingRule.Route.STANDARD_DELIVERY;
import static io.github.middlewarelab.cel.ShipmentRoutingRule.Route.SAME_DAY_EXPRESS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentRoutingRuleTest {
    private static final String EXPRESS_RULE =
            "merchantExpressEnabled && warehouse == 'EAST' && cartons <= 4 && weightGrams <= 12000";

    @Test
    void evaluatesDifferentShipmentsWithTheSameCompiledRule() throws Exception {
        ShipmentRoutingRule rule = ShipmentRoutingRule.compile(EXPRESS_RULE);

        var eligible = rule.route(new Shipment("EAST", 4, 12_000, true));
        var otherWarehouse = rule.route(new Shipment("WEST", 4, 12_000, true));
        var tooManyCartons = rule.route(new Shipment("EAST", 5, 12_000, true));
        var tooHeavy = rule.route(new Shipment("EAST", 4, 12_001, true));
        var expressDisabled = rule.route(new Shipment("EAST", 4, 12_000, false));

        assertEquals(SAME_DAY_EXPRESS, eligible);
        assertEquals(STANDARD_DELIVERY, otherWarehouse);
        assertEquals(STANDARD_DELIVERY, tooManyCartons);
        assertEquals(STANDARD_DELIVERY, tooHeavy);
        assertEquals(STANDARD_DELIVERY, expressDisabled);
        System.out.printf("eligible=%s, west=%s, five cartons=%s, 12001g=%s, express disabled=%s%n",
                eligible, otherWarehouse, tooManyCartons, tooHeavy, expressDisabled);
    }

    @Test
    void rejectsARuleThatComparesCartonsWithText() {
        CelValidationException invalid = assertThrows(CelValidationException.class,
                () -> ShipmentRoutingRule.compile("cartons <= '4'"));

        assertTrue(invalid.getMessage().contains("no matching overload"), invalid::getMessage);
        System.out.println("Rejected comparison: " + invalid.getMessage());
    }

    @Test
    void rejectsARuleThatReturnsTextInsteadOfARoutingDecision() {
        CelValidationException invalid = assertThrows(CelValidationException.class,
                () -> ShipmentRoutingRule.compile("warehouse"));

        assertTrue(invalid.getMessage().contains("bool"), invalid::getMessage);
        System.out.println("Rejected result type: " + invalid.getMessage());
    }
}
