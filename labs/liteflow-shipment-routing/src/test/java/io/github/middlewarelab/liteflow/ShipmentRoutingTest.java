package io.github.middlewarelab.liteflow;

import com.yomahub.liteflow.core.FlowExecutor;
import com.yomahub.liteflow.core.FlowExecutorHolder;
import com.yomahub.liteflow.flow.LiteflowResponse;
import com.yomahub.liteflow.flow.entity.CmpStep;
import com.yomahub.liteflow.property.LiteflowConfig;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import java.util.List;

import static io.github.middlewarelab.liteflow.ShipmentContext.Status.READY_FOR_PICKUP;
import static io.github.middlewarelab.liteflow.ShipmentContext.Status.READY_TO_SHIP;
import static io.github.middlewarelab.liteflow.ShipmentContext.Status.REJECTED;
import static io.github.middlewarelab.liteflow.ShipmentRequest.Method.DELIVERY;
import static io.github.middlewarelab.liteflow.ShipmentRequest.Method.PICKUP;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentRoutingTest {
    private static FlowExecutor executor;

    @BeforeAll
    static void loadRule() {
        LiteflowConfig config = new LiteflowConfig();
        config.setRuleSource("rules/shipment-routing.el.xml");
        executor = FlowExecutorHolder.loadInstance(config);
    }

    @Test
    void deliveryRunsOnlyTheDispatchAction() {
        assertRoute(
                new ShipmentRequest("SHIP-101", "east", DELIVERY, 2),
                List.of("validate", "chooseMethod", "shipOrder"),
                new ShipmentContext.Result(READY_TO_SHIP, "dispatch-east")
        );
    }

    @Test
    void pickupRunsOnlyThePickupAction() {
        assertRoute(
                new ShipmentRequest("SHIP-102", "west", PICKUP, 1),
                List.of("validate", "chooseMethod", "authorizePickup"),
                new ShipmentContext.Result(READY_FOR_PICKUP, "pickup-west-SHIP-102")
        );
    }

    @Test
    void invalidShipmentDoesNotChooseOrRunAnyFulfillmentAction() {
        assertRoute(
                new ShipmentRequest("SHIP-103", "east", DELIVERY, 0),
                List.of("validate", "rejectOrder"),
                new ShipmentContext.Result(REJECTED, "cartons must be positive")
        );
    }

    private void assertRoute(ShipmentRequest request, List<String> expectedNodes, ShipmentContext.Result expectedResult) {
        LiteflowResponse response = executor.execute2Resp("shipmentRouting", request, ShipmentContext.class);
        assertTrue(response.isSuccess(), response::getMessage);

        List<String> executedNodes = response.getExecuteStepQueue().stream().map(CmpStep::getNodeId).toList();
        ShipmentContext context = response.getFirstContextBean();
        assertEquals(expectedNodes, executedNodes);
        assertEquals(expectedResult, context.result());
        System.out.printf("%s %s %s%n", request.shipmentId(), executedNodes, context.result());
    }
}
