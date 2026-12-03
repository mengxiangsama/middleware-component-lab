package io.github.middlewarelab.grpcready;

import io.grpc.ManagedChannel;
import io.grpc.Server;
import io.grpc.Status;
import io.grpc.StatusRuntimeException;
import io.grpc.netty.shaded.io.grpc.netty.NettyChannelBuilder;
import io.grpc.netty.shaded.io.grpc.netty.NettyServerBuilder;
import io.grpc.stub.StreamObserver;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;

import static io.grpc.ConnectivityState.TRANSIENT_FAILURE;
import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.NANOSECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

@Timeout(20)
class WaitForReadyTest {
    private static final String LOOPBACK = "127.0.0.1";
    private static final ShipmentRequest REQUEST = ShipmentRequest.newBuilder()
            .setOrderId("order-101").build();

    private final List<Server> servers = new ArrayList<>();
    private final List<ManagedChannel> channels = new ArrayList<>();

    @Test
    void waitsForTheRestartedShipmentBackend() throws Exception {
        var oldCalls = new AtomicInteger();
        var oldBackend = startBackend(0, "PACKED", oldCalls);
        int port = oldBackend.getPort();
        var channel = connect(port);
        var blocking = ShipmentQueryGrpc.newBlockingStub(channel);
        var beforeRestart = blocking.withDeadlineAfter(5, SECONDS).getShipment(REQUEST);
        assertEquals("PACKED", beforeRestart.getStatus());
        assertTrue(oldBackend.shutdownNow().awaitTermination(5, SECONDS), "old backend did not stop");
        awaitTransientFailure(channel);

        long failFastStarted = System.nanoTime();
        var unavailable = assertThrows(StatusRuntimeException.class, () ->
                blocking.withDeadlineAfter(5, SECONDS).getShipment(REQUEST));
        long unavailableMillis = elapsedMillis(failFastStarted);
        assertEquals(Status.Code.UNAVAILABLE, unavailable.getStatus().getCode());
        assertTrue(unavailableMillis < 5_000, "default call should fail before its deadline");

        long pendingStarted = System.nanoTime();
        var pending = ShipmentQueryGrpc.newFutureStub(channel)
                .withWaitForReady()
                .withDeadlineAfter(8, SECONDS)
                .getShipment(REQUEST);
        assertThrows(TimeoutException.class, () -> pending.get(150, MILLISECONDS),
                "the call should remain pending while the backend is stopped");

        var restartedCalls = new AtomicInteger();
        startBackend(port, "SHIPPED", restartedCalls);
        var afterRestart = pending.get(8, SECONDS);
        assertEquals("order-101", afterRestart.getOrderId());
        assertEquals("SHIPPED", afterRestart.getStatus());
        assertEquals(1, oldCalls.get());
        assertEquals(1, restartedCalls.get());

        System.out.printf("TRANSIENT_FAILURE: default RPC=UNAVAILABLE (%d ms)%n", unavailableMillis);
        System.out.printf("Wait-for-Ready: order-101 SHIPPED (%d ms), restarted backend handled one call%n",
                elapsedMillis(pendingStarted));
    }

    @Test
    void stillHonorsTheDeadlineWhenNoBackendStarts() throws Exception {
        int port;
        try (var reservation = new ServerSocket(0, 1, InetAddress.getByName(LOOPBACK))) {
            port = reservation.getLocalPort();
        }
        var channel = connect(port);
        awaitTransientFailure(channel);

        long started = System.nanoTime();
        var expired = assertThrows(StatusRuntimeException.class, () ->
                ShipmentQueryGrpc.newBlockingStub(channel)
                        .withWaitForReady()
                        .withDeadlineAfter(500, MILLISECONDS)
                        .getShipment(REQUEST));
        long elapsed = elapsedMillis(started);
        assertEquals(Status.Code.DEADLINE_EXCEEDED, expired.getStatus().getCode());
        assertTrue(elapsed >= 450, "the call should wait for its deadline");
        System.out.printf("Wait-for-Ready with backend absent: DEADLINE_EXCEEDED (%d ms)%n", elapsed);
    }

    private Server startBackend(int port, String status, AtomicInteger calls) throws IOException {
        var service = new ShipmentQueryGrpc.ShipmentQueryImplBase() {
            @Override
            public void getShipment(ShipmentRequest request, StreamObserver<ShipmentReply> reply) {
                calls.incrementAndGet();
                reply.onNext(ShipmentReply.newBuilder()
                        .setOrderId(request.getOrderId()).setStatus(status).build());
                reply.onCompleted();
            }
        };
        var server = NettyServerBuilder.forAddress(new InetSocketAddress(LOOPBACK, port))
                .addService(service).build();
        servers.add(server);
        return server.start();
    }

    private ManagedChannel connect(int port) {
        var channel = NettyChannelBuilder.forAddress(new InetSocketAddress(LOOPBACK, port))
                .usePlaintext()
                .disableRetry()
                .build();
        channels.add(channel);
        return channel;
    }

    private static void awaitTransientFailure(ManagedChannel channel) throws InterruptedException {
        long deadline = System.nanoTime() + SECONDS.toNanos(5);
        var state = channel.getState(true);
        while (state != TRANSIENT_FAILURE) {
            var changed = new CountDownLatch(1);
            channel.notifyWhenStateChanged(state, changed::countDown);
            long remaining = deadline - System.nanoTime();
            assertTrue(remaining > 0 && changed.await(remaining, NANOSECONDS),
                    "the channel should reach TRANSIENT_FAILURE while the backend is absent");
            state = channel.getState(true);
        }
    }

    private static long elapsedMillis(long started) {
        return NANOSECONDS.toMillis(System.nanoTime() - started);
    }

    @AfterEach
    void closeTransport() throws InterruptedException {
        channels.forEach(ManagedChannel::shutdownNow);
        servers.forEach(Server::shutdownNow);
        for (var channel : channels) {
            assertTrue(channel.awaitTermination(5, SECONDS), "channel did not terminate");
        }
        for (var server : servers) {
            assertTrue(server.awaitTermination(5, SECONDS), "backend did not terminate");
        }
    }
}
