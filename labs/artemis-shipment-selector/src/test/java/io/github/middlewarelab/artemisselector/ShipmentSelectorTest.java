package io.github.middlewarelab.artemisselector;

import java.nio.file.Path;
import java.util.HashSet;
import java.util.Set;

import jakarta.jms.JMSContext;
import jakarta.jms.Queue;
import jakarta.jms.TextMessage;

import org.apache.activemq.artemis.api.core.QueueConfiguration;
import org.apache.activemq.artemis.api.core.RoutingType;
import org.apache.activemq.artemis.core.config.CoreAddressConfiguration;
import org.apache.activemq.artemis.core.config.impl.ConfigurationImpl;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;
import org.apache.activemq.artemis.jms.client.ActiveMQConnectionFactory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;

class ShipmentSelectorTest {
    private static final String SHIPMENTS = "shipments.work";
    private static final String CONNECTION = "vm://0";

    @TempDir
    Path data;

    @Test
    void onlyConsumesMatchingPropertiesWhileOrdinaryWorkStaysQueued() throws Exception {
        var configuration = new ConfigurationImpl()
                .setPersistenceEnabled(false)
                .setSecurityEnabled(false)
                .setBindingsDirectory(data.resolve("bindings").toString())
                .setJournalDirectory(data.resolve("journal").toString())
                .setPagingDirectory(data.resolve("paging").toString())
                .setLargeMessagesDirectory(data.resolve("large-messages").toString())
                .addAcceptorConfiguration("in-vm", CONNECTION)
                .addAddressConfiguration(new CoreAddressConfiguration()
                        .setName(SHIPMENTS)
                        .addRoutingType(RoutingType.ANYCAST)
                        .addQueueConfiguration(QueueConfiguration.of(SHIPMENTS)
                                .setAddress(SHIPMENTS).setRoutingType(RoutingType.ANYCAST).setDurable(false)));
        var broker = new EmbeddedActiveMQ().setConfiguration(configuration);
        try {
            broker.start();
            try (var factory = new ActiveMQConnectionFactory(CONNECTION);
                 var sending = factory.createContext();
                 var selecting = factory.createContext();
                 var ordinary = factory.createContext()) {
                Queue queue = sending.createQueue(SHIPMENTS);
                send(sending, queue, "shipment-101", "STANDARD", "east");
                send(sending, queue, "shipment-102", "EXPRESS", "west");
                send(sending, queue, "shipment-103 EXPRESS in the body", null, "east");
                send(sending, queue, "shipment-104", "EXPRESS", "east");

                try (var express = selecting.createConsumer(queue, "carrier = 'EXPRESS' AND warehouse = 'east'")) {
                    var selected = assertInstanceOf(TextMessage.class, express.receive(5_000));
                    assertEquals("shipment-104", selected.getText());
                    assertEquals("EXPRESS", selected.getStringProperty("carrier"));
                    assertEquals("east", selected.getStringProperty("warehouse"));
                    assertNull(express.receive(250), "no other queued record matches both properties");
                }

                try (var general = ordinary.createConsumer(queue)) {
                    var remaining = new HashSet<String>();
                    for (int delivery = 0; delivery < 3; delivery++) {
                        remaining.add(assertInstanceOf(TextMessage.class, general.receive(5_000)).getText());
                    }
                    assertEquals(Set.of("shipment-101", "shipment-102", "shipment-103 EXPRESS in the body"), remaining);
                    assertNull(general.receive(250), "every record should have been consumed once");
                }
                System.out.println("Artemis " + broker.getActiveMQServer().getVersion().getFullVersion());
                System.out.println("Selector received only shipment-104; three unmatched records remained for the general worker.");
            }
        } finally {
            broker.stop();
        }
    }

    private static void send(JMSContext context, Queue queue, String body, String carrier, String warehouse)
            throws Exception {
        var message = context.createTextMessage(body);
        message.setStringProperty("warehouse", warehouse);
        if (carrier != null) {
            message.setStringProperty("carrier", carrier);
        }
        context.createProducer().send(queue, message);
    }
}
