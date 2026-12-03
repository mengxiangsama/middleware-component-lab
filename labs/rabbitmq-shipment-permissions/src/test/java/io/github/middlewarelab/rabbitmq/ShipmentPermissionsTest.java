package io.github.middlewarelab.rabbitmq;

import com.rabbitmq.client.AMQP;
import com.rabbitmq.client.BuiltinExchangeType;
import com.rabbitmq.client.Channel;
import com.rabbitmq.client.Connection;
import com.rabbitmq.client.ConnectionFactory;
import com.rabbitmq.client.ShutdownSignalException;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.util.concurrent.CompletableFuture;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentPermissionsTest {
    private static final String EXCHANGE = "shipment.events";
    private static final String QUEUE = "shipment.ready";
    private static final String ROUTING_KEY = "shipment.ready";
    private static final byte[] MESSAGE = "order-101".getBytes(UTF_8);

    @Test
    void publisherAndWorkerCanOnlyPerformTheirOwnOperations() throws Exception {
        createTopology();
        try (Connection publisher = connect("orders_publisher", "RABBITMQ_PUBLISHER_PASSWORD");
             Connection worker = connect("shipment_worker", "RABBITMQ_WORKER_PASSWORD")) {
            expectDenied(publisher, "publisher basic.get", 60, 70, ch -> ch.basicGet(QUEUE, true));
            expectDenied(worker, "worker basic.publish", 60, 40,
                    ch -> ch.basicPublish(EXCHANGE, ROUTING_KEY, null, MESSAGE));
            expectDenied(publisher, "publisher queue.declare", 50, 10,
                    ch -> ch.queueDeclare(QUEUE, true, false, false, null));
            expectDenied(worker, "worker queue.declare", 50, 10,
                    ch -> ch.queueDeclare(QUEUE, true, false, false, null));

            try (Channel outgoing = publisher.createChannel(); Channel incoming = worker.createChannel()) {
                outgoing.confirmSelect();
                outgoing.basicPublish(EXCHANGE, ROUTING_KEY, true, null, MESSAGE);
                outgoing.waitForConfirmsOrDie(5_000);

                var message = incoming.basicGet(QUEUE, false);
                assertNotNull(message, "publisher's message must reach the worker's queue");
                assertArrayEquals(MESSAGE, message.getBody());
                incoming.basicAck(message.getEnvelope().getDeliveryTag(), false);
                assertNull(incoming.basicGet(QUEUE, false), "denied publish must leave no extra messages");
            }
            System.out.println("RabbitMQ " + publisher.getServerProperties().get("version"));
            System.out.println("Allowed publisher confirmed order-101; allowed worker received and ACKed it.");
        }
    }

    @Test
    void shippingAccountsCannotOpenTheInventoryVhost() {
        expectVhostDenied("orders_publisher", "RABBITMQ_PUBLISHER_PASSWORD");
        expectVhostDenied("shipment_worker", "RABBITMQ_WORKER_PASSWORD");
    }

    private static void expectVhostDenied(String user, String passwordEnvironment) {
        var refusal = assertThrows(IOException.class, () -> {
            try (Connection unexpected = connect(user, passwordEnvironment, "inventory_lab")) {
                // Close the connection if a permission change mistakenly lets the account in.
            }
        });
        Throwable reason = refusal;
        while (reason != null && !(reason instanceof ShutdownSignalException)) {
            reason = reason.getCause();
        }
        var signal = assertInstanceOf(ShutdownSignalException.class, reason);
        assertTrue(signal.isHardError());
        var response = assertInstanceOf(AMQP.Connection.Close.class, signal.getReason());
        assertEquals(530, response.getReplyCode());
        assertTrue(response.getReplyText().contains("inventory_lab"));
        System.out.println(user + " cannot open inventory_lab (530 NOT_ALLOWED)");
    }

    private static void createTopology() throws Exception {
        try (Connection admin = connect("topology_lab", "RABBITMQ_TOPOLOGY_PASSWORD");
             Channel channel = admin.createChannel()) {
            channel.exchangeDeclare(EXCHANGE, BuiltinExchangeType.DIRECT, true);
            channel.queueDeclare(QUEUE, true, false, false, null);
            channel.queueBind(QUEUE, EXCHANGE, ROUTING_KEY);
        }
    }

    private static Connection connect(String user, String passwordEnvironment) throws Exception {
        return connect(user, passwordEnvironment, "shipping_lab");
    }

    private static Connection connect(String user, String passwordEnvironment, String vhost) throws Exception {
        var factory = new ConnectionFactory();
        factory.setHost("127.0.0.1");
        factory.setPort(Integer.parseInt(required("RABBITMQ_LAB_PORT")));
        factory.setVirtualHost(vhost);
        factory.setUsername(user);
        factory.setPassword(required(passwordEnvironment));
        factory.setConnectionTimeout(5_000);
        factory.setHandshakeTimeout(5_000);
        factory.setChannelRpcTimeout(5_000);
        factory.setAutomaticRecoveryEnabled(false);
        return factory.newConnection(user);
    }

    private static void expectDenied(Connection connection, String operation, int classId,
                                     int methodId, ChannelOperation attempt) throws Exception {
        Channel channel = connection.createChannel();
        var shutdown = new CompletableFuture<ShutdownSignalException>();
        channel.addShutdownListener(shutdown::complete);
        try {
            try {
                attempt.run(channel);
            } catch (IOException | ShutdownSignalException failure) {
                if (!shutdown.isDone() && channel.isOpen()) {
                    throw failure;
                }
            }
            var signal = shutdown.get(6, SECONDS);
            assertFalse(signal.isHardError(), operation);
            var response = assertInstanceOf(AMQP.Channel.Close.class, signal.getReason(), operation);
            assertEquals(403, response.getReplyCode(), operation);
            assertEquals(classId, response.getClassId(), operation);
            assertEquals(methodId, response.getMethodId(), operation);
            assertTrue(connection.isOpen(), "denial should only close the channel");
            System.out.println(operation + " denied (403 ACCESS_REFUSED)");
        } finally {
            if (channel.isOpen()) {
                channel.close();
            }
        }
    }

    private static String required(String variable) {
        String value = System.getenv(variable);
        if (value == null || value.isBlank()) {
            throw new IllegalStateException("Run the lab's verify.sh to set " + variable);
        }
        return value;
    }

    @FunctionalInterface
    private interface ChannelOperation {
        void run(Channel channel) throws IOException;
    }
}
