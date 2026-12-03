package io.github.middlewarelab.armeria;

import java.net.InetSocketAddress;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import com.linecorp.armeria.client.ClientFactory;
import com.linecorp.armeria.client.WebClient;
import com.linecorp.armeria.client.grpc.GrpcClients;
import com.linecorp.armeria.common.HttpStatus;
import com.linecorp.armeria.server.Server;
import io.github.middlewarelab.armeria.rpc.GetShipmentRequest;
import io.github.middlewarelab.armeria.rpc.GetShipmentResponse;
import io.github.middlewarelab.armeria.rpc.ShipmentQueryGrpc;
import io.grpc.Status;
import io.grpc.StatusRuntimeException;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ShipmentGatewayHttpTest {
    @Test
    void servesHttpAndGrpcOnTheSameListener() throws Exception {
        Server server = ShipmentGateway.build(new InetSocketAddress("127.0.0.1", 0),
                Map.of("shipment-101", "packed"));
        try (ClientFactory factory = ClientFactory.builder().build()) {
            server.start().get(5, TimeUnit.SECONDS);
            String address = "127.0.0.1:" + server.activeLocalPort();
            WebClient http = WebClient.builder("h1c://" + address)
                    .factory(factory)
                    .responseTimeout(Duration.ofSeconds(5))
                    .build();
            var health = http.get("/ops/status").aggregate().get(5, TimeUnit.SECONDS);
            assertEquals(HttpStatus.OK, health.status());
            assertEquals("ok\n", health.contentUtf8());

            var grpc = GrpcClients.builder("gproto+h2c://" + address)
                    .factory(factory)
                    .responseTimeout(Duration.ofSeconds(5))
                    .build(ShipmentQueryGrpc.ShipmentQueryBlockingStub.class);
            GetShipmentResponse shipment = grpc.getShipment(request("shipment-101"));
            assertEquals("shipment-101", shipment.getShipmentId());
            assertEquals("packed", shipment.getStatus());

            var missing = assertThrows(StatusRuntimeException.class, () -> grpc.getShipment(request("unknown")));
            assertEquals(Status.Code.NOT_FOUND, missing.getStatus().getCode());
        } finally {
            server.stop().get(5, TimeUnit.SECONDS);
        }
    }

    private static GetShipmentRequest request(String shipmentId) {
        return GetShipmentRequest.newBuilder().setShipmentId(shipmentId).build();
    }
}
