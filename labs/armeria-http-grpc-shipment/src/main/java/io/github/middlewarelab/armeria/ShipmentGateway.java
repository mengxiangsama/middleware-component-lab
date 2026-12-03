package io.github.middlewarelab.armeria;

import java.net.InetSocketAddress;
import java.util.Map;

import com.linecorp.armeria.common.HttpResponse;
import com.linecorp.armeria.common.HttpStatus;
import com.linecorp.armeria.common.MediaType;
import com.linecorp.armeria.server.Server;
import com.linecorp.armeria.server.grpc.GrpcService;
import io.github.middlewarelab.armeria.rpc.GetShipmentRequest;
import io.github.middlewarelab.armeria.rpc.GetShipmentResponse;
import io.github.middlewarelab.armeria.rpc.ShipmentQueryGrpc;
import io.grpc.Status;
import io.grpc.stub.StreamObserver;

public final class ShipmentGateway {
    private ShipmentGateway() {
    }

    public static Server build(InetSocketAddress address, Map<String, String> shipmentStatuses) {
        return Server.builder()
                .http(address)
                .route().get("/ops/status")
                .build((ctx, request) -> HttpResponse.of(HttpStatus.OK, MediaType.PLAIN_TEXT_UTF_8, "ok\n"))
                .service(GrpcService.builder().addService(new ShipmentQueryService(shipmentStatuses)).build())
                .build();
    }

    private static final class ShipmentQueryService extends ShipmentQueryGrpc.ShipmentQueryImplBase {
        private final Map<String, String> shipmentStatuses;

        private ShipmentQueryService(Map<String, String> shipmentStatuses) {
            this.shipmentStatuses = Map.copyOf(shipmentStatuses);
        }

        @Override
        public void getShipment(GetShipmentRequest request, StreamObserver<GetShipmentResponse> response) {
            String shipmentId = request.getShipmentId();
            String status = shipmentStatuses.get(shipmentId);
            if (status == null) {
                response.onError(Status.NOT_FOUND.withDescription("shipment not found").asRuntimeException());
                return;
            }

            response.onNext(GetShipmentResponse.newBuilder().setShipmentId(shipmentId).setStatus(status).build());
            response.onCompleted();
        }
    }
}
