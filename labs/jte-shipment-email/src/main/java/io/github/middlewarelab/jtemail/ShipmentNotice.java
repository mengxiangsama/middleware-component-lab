package io.github.middlewarelab.jtemail;

public record ShipmentNotice(long shipmentId, String recipientName, int parcelCount) {
}
