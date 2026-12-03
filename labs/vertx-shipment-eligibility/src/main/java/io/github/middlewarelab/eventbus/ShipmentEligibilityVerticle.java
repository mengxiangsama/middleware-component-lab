package io.github.middlewarelab.eventbus;

import java.util.function.ToIntFunction;

import io.vertx.core.Future;
import io.vertx.core.VerticleBase;
import io.vertx.core.eventbus.Message;
import io.vertx.core.json.JsonObject;

final class ShipmentEligibilityVerticle extends VerticleBase {
    static final String ADDRESS = "shipment.check-eligibility";
    static final int INVALID_REQUEST = 400;
    static final int INSUFFICIENT_STOCK = 409;

    private final ToIntFunction<String> availableUnits;

    ShipmentEligibilityVerticle(ToIntFunction<String> availableUnits) {
        this.availableUnits = availableUnits;
    }

    @Override
    public Future<?> start() {
        return vertx.eventBus().<JsonObject>localConsumer(ADDRESS)
                .handler(this::checkEligibility)
                .completion();
    }

    private void checkEligibility(Message<JsonObject> message) {
        JsonObject request = message.body();
        if (request == null
                || !(request.getValue("shipmentId") instanceof String shipmentId) || shipmentId.isBlank()
                || !(request.getValue("sku") instanceof String sku) || sku.isBlank()
                || !(request.getValue("units") instanceof Integer units) || units < 1) {
            message.fail(INVALID_REQUEST, "invalid-shipment");
            return;
        }

        if (units > availableUnits.applyAsInt(sku)) {
            message.fail(INSUFFICIENT_STOCK, "insufficient-stock");
            return;
        }

        message.reply(new JsonObject().put("shipmentId", shipmentId).put("eligible", true));
    }
}
