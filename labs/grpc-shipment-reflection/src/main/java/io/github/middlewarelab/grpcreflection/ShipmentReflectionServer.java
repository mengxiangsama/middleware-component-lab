package io.github.middlewarelab.grpcreflection;

import io.grpc.Server;
import io.grpc.Status;
import io.grpc.netty.shaded.io.grpc.netty.NettyServerBuilder;
import io.grpc.protobuf.services.ProtoReflectionServiceV1;
import io.grpc.stub.StreamObserver;

import java.io.IOException;
import java.net.InetSocketAddress;

public final class ShipmentReflectionServer {
    private ShipmentReflectionServer() {
    }

    public static void main(String[] args) throws IOException, InterruptedException {
        int port = args.length == 0 ? 0 : Integer.parseInt(args[0]);
        Server server = start(port, true);
        Runtime.getRuntime().addShutdownHook(new Thread(server::shutdownNow, "shipment-grpc-shutdown"));
        System.out.printf("Listening on 127.0.0.1:%d%n", server.getPort());
        try {
            server.awaitTermination();
        } finally {
            server.shutdownNow();
        }
    }

    static Server start(int port, boolean reflectionEnabled) throws IOException {
        var builder = NettyServerBuilder.forAddress(new InetSocketAddress("127.0.0.1", port))
                .addService(new ShipmentStatusService());
        if (reflectionEnabled) {
            builder.addService(ProtoReflectionServiceV1.newInstance());
        }
        return builder.build().start();
    }

    private static final class ShipmentStatusService extends ShipmentStatusServiceGrpc.ShipmentStatusServiceImplBase {
        @Override
        public void getStatus(GetStatusRequest request, StreamObserver<GetStatusResponse> observer) {
            if (!request.getShipmentId().equals("SHP-42")) {
                observer.onError(Status.NOT_FOUND.withDescription("Shipment not found").asRuntimeException());
                return;
            }

            observer.onNext(GetStatusResponse.newBuilder()
                    .setShipmentId(request.getShipmentId())
                    .setStatus("READY")
                    .build());
            observer.onCompleted();
        }
    }
}
