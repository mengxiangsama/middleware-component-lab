package io.github.middlewarelab.liteflow;

public record ShipmentRequest(String shipmentId, String warehouse, Method method, int cartons) {
    public enum Method {
        DELIVERY, PICKUP
    }
}
