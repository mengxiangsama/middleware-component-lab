package io.github.middlewarelab.grpcflow;

import io.github.middlewarelab.grpcflow.generated.ShipmentUpdate;
import io.github.middlewarelab.grpcflow.generated.WarehouseRequest;
import io.github.middlewarelab.grpcflow.generated.WarehouseUpdatesGrpc;
import io.grpc.Status;
import io.grpc.netty.shaded.io.grpc.netty.NettyChannelBuilder;
import io.grpc.netty.shaded.io.grpc.netty.NettyServerBuilder;
import io.grpc.stub.ClientCallStreamObserver;
import io.grpc.stub.ClientResponseObserver;
import io.grpc.stub.StreamObserver;
import java.net.InetSocketAddress;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentFlowControlTest {
    private static final List<String> SHIPMENTS = List.of("SHIP-101", "SHIP-102", "SHIP-103");

    @Test
    void manualInboundDemandDeliversOnlyRequestedUpdates() throws Exception {
        var offered = new CountDownLatch(1);
        var service = new WarehouseUpdatesGrpc.WarehouseUpdatesImplBase() {
            @Override
            public void streamShipments(WarehouseRequest request, StreamObserver<ShipmentUpdate> response) {
                if (!request.getWarehouse().equals("east")) {
                    response.onError(Status.INVALID_ARGUMENT.asRuntimeException());
                    return;
                }
                for (String shipment : SHIPMENTS) {
                    response.onNext(ShipmentUpdate.newBuilder().setShipmentId(shipment).build());
                }
                response.onCompleted();
                offered.countDown();
            }
        };
        var server = NettyServerBuilder.forAddress(new InetSocketAddress("127.0.0.1", 0))
                .addService(service)
                .build()
                .start();
        var channel = NettyChannelBuilder.forAddress("127.0.0.1", server.getPort())
                .usePlaintext()
                .build();
        try {
            var observer = new DemandObserver();
            var stub = WarehouseUpdatesGrpc.newStub(channel).withDeadlineAfter(8, TimeUnit.SECONDS);
            stub.streamShipments(WarehouseRequest.newBuilder().setWarehouse("east").build(), observer);
            assertTrue(offered.await(3, TimeUnit.SECONDS), "Server did not submit all records");
            assertEquals("SHIP-101", observer.updates.poll(3, TimeUnit.SECONDS));
            assertNull(observer.updates.poll(150, TimeUnit.MILLISECONDS));
            assertFalse(observer.finished.await(0, TimeUnit.MILLISECONDS));

            observer.requestStream.request(1);
            assertEquals("SHIP-102", observer.updates.poll(3, TimeUnit.SECONDS));
            assertNull(observer.updates.poll(150, TimeUnit.MILLISECONDS));
            assertFalse(observer.finished.await(0, TimeUnit.MILLISECONDS));

            observer.requestStream.request(1);
            assertEquals("SHIP-103", observer.updates.poll(3, TimeUnit.SECONDS));
            assertTrue(observer.finished.await(3, TimeUnit.SECONDS));
            assertNull(observer.error.get());
            assertTrue(observer.updates.isEmpty());
            System.out.println("Server submitted 3 updates; client callbacks received 101, 102, 103 one by one");
        } finally {
            channel.shutdownNow();
            server.shutdownNow();
            assertTrue(channel.awaitTermination(5, TimeUnit.SECONDS));
            assertTrue(server.awaitTermination(5, TimeUnit.SECONDS));
        }
    }

    private static final class DemandObserver implements ClientResponseObserver<WarehouseRequest, ShipmentUpdate> {
        private final LinkedBlockingQueue<String> updates = new LinkedBlockingQueue<>();
        private final CountDownLatch finished = new CountDownLatch(1);
        private final AtomicReference<Throwable> error = new AtomicReference<>();
        private ClientCallStreamObserver<WarehouseRequest> requestStream;

        @Override
        public void beforeStart(ClientCallStreamObserver<WarehouseRequest> stream) {
            requestStream = stream;
            requestStream.disableAutoRequestWithInitial(1);
        }

        @Override
        public void onNext(ShipmentUpdate update) {
            updates.add(update.getShipmentId());
        }

        @Override
        public void onError(Throwable failure) {
            error.set(failure);
            finished.countDown();
        }

        @Override
        public void onCompleted() {
            finished.countDown();
        }
    }
}
