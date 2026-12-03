package io.github.middlewarelab.eventbus;

import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;

import io.vertx.core.Context;
import io.vertx.core.DeploymentOptions;
import io.vertx.core.Future;
import io.vertx.core.ThreadingModel;
import io.vertx.core.Vertx;
import io.vertx.core.eventbus.DeliveryOptions;
import io.vertx.core.eventbus.Message;
import io.vertx.core.eventbus.ReplyException;
import io.vertx.core.eventbus.ReplyFailure;
import io.vertx.core.json.JsonObject;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ShipmentEligibilityTest {
    @Test
    void workerDistinguishesShortStockFromMissingHandler() throws Exception {
        Vertx vertx = Vertx.vertx();
        try {
            Map<String, Integer> inventory = Map.of("sku-box", 6);
            var workerChecks = new ConcurrentLinkedQueue<Boolean>();
            var worker = new ShipmentEligibilityVerticle(sku -> {
                workerChecks.add(Context.isOnWorkerThread());
                return inventory.getOrDefault(sku, 0);
            });
            String deploymentId = await(vertx.deployVerticle(worker,
                    new DeploymentOptions().setThreadingModel(ThreadingModel.WORKER)));

            JsonObject accepted = await(request(vertx, 2)).body();
            assertEquals(new JsonObject().put("shipmentId", "shipment-11").put("eligible", true), accepted);

            ReplyException shortage = failed(request(vertx, 7));
            assertEquals(ReplyFailure.RECIPIENT_FAILURE, shortage.failureType());
            assertEquals(409, shortage.failureCode());
            assertEquals("insufficient-stock", shortage.getMessage());

            ReplyException malformed = failed(request(vertx, 0));
            assertEquals(ReplyFailure.RECIPIENT_FAILURE, malformed.failureType());
            assertEquals(400, malformed.failureCode());

            await(vertx.undeploy(deploymentId));
            ReplyException noHandler = failed(request(vertx, 2));
            assertEquals(ReplyFailure.NO_HANDLERS, noHandler.failureType());
            assertEquals(List.of(true, true), List.copyOf(workerChecks));
        } finally {
            await(vertx.close());
        }
    }

    private static Future<Message<JsonObject>> request(Vertx vertx, int units) {
        JsonObject body = new JsonObject()
                .put("shipmentId", "shipment-11")
                .put("sku", "sku-box")
                .put("units", units);
        return vertx.eventBus().request(ShipmentEligibilityVerticle.ADDRESS, body,
                new DeliveryOptions().setLocalOnly(true).setSendTimeout(2_000));
    }

    private static ReplyException failed(Future<?> result) {
        ExecutionException exception = assertThrows(ExecutionException.class, () -> await(result));
        return assertInstanceOf(ReplyException.class, exception.getCause());
    }

    private static <T> T await(Future<T> future) throws Exception {
        return future.toCompletionStage().toCompletableFuture().get(5, TimeUnit.SECONDS);
    }
}
