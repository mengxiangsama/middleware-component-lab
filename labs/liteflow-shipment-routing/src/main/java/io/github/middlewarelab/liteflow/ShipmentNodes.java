package io.github.middlewarelab.liteflow;

import com.yomahub.liteflow.core.NodeBooleanComponent;
import com.yomahub.liteflow.core.NodeComponent;
import com.yomahub.liteflow.core.NodeSwitchComponent;

import static io.github.middlewarelab.liteflow.ShipmentContext.Status.READY_FOR_PICKUP;
import static io.github.middlewarelab.liteflow.ShipmentContext.Status.READY_TO_SHIP;
import static io.github.middlewarelab.liteflow.ShipmentContext.Status.REJECTED;

public final class ShipmentNodes {
    private ShipmentNodes() {
    }

    public static final class Validate extends NodeBooleanComponent {
        @Override
        public boolean processBoolean() {
            ShipmentRequest request = getRequestData();
            ShipmentContext context = getFirstContextBean();
            if (request.cartons() <= 0) {
                context.rejectBecause("cartons must be positive");
                return false;
            }
            return true;
        }
    }

    public static final class ChooseMethod extends NodeSwitchComponent {
        @Override
        public String processSwitch() {
            ShipmentRequest request = getRequestData();

            return switch (request.method()) {
                case DELIVERY -> "shipOrder";
                case PICKUP -> "authorizePickup";
            };
        }
    }

    public static final class ShipOrder extends NodeComponent {
        @Override
        public void process() {
            ShipmentRequest request = getRequestData();
            ShipmentContext context = getFirstContextBean();
            context.finish(READY_TO_SHIP, "dispatch-" + request.warehouse());
        }
    }

    public static final class AuthorizePickup extends NodeComponent {
        @Override
        public void process() {
            ShipmentRequest request = getRequestData();
            ShipmentContext context = getFirstContextBean();
            context.finish(READY_FOR_PICKUP, "pickup-" + request.warehouse() + "-" + request.shipmentId());
        }
    }

    public static final class RejectOrder extends NodeComponent {
        @Override
        public void process() {
            ShipmentContext context = getFirstContextBean();
            context.finish(REJECTED, context.rejectionReason());
        }
    }
}
