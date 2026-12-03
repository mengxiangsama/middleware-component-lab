package io.github.middlewarelab.tracking;

import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.service.annotation.GetExchange;
import org.springframework.web.service.annotation.HttpExchange;

@HttpExchange(url = "/api/tracking", accept = MediaType.APPLICATION_JSON_VALUE)
public interface ShipmentTrackingClient {
    @GetExchange("/{shipmentId}")
    TrackingStatus lookup(
            @PathVariable("shipmentId") String shipmentId,
            @RequestParam("warehouse") String warehouse,
            @RequestHeader("X-Request-Id") String requestId
    );

    record TrackingStatus(String shipmentId, String warehouse, String state) {
    }
}
