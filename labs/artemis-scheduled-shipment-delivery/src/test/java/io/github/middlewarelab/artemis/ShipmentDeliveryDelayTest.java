package io.github.middlewarelab.artemis;

import jakarta.jms.JMSContext;
import jakarta.jms.TextMessage;
import org.apache.activemq.artemis.api.core.QueueConfiguration;
import org.apache.activemq.artemis.api.core.RoutingType;
import org.apache.activemq.artemis.core.config.CoreAddressConfiguration;
import org.apache.activemq.artemis.core.config.impl.ConfigurationImpl;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;
import org.apache.activemq.artemis.jms.client.ActiveMQConnectionFactory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentDeliveryDelayTest {
    private static final String DESTINATION = "shipment.tasks";
    private static final String BROKER_URL = "vm://0";
    private static final long REMINDER_DELAY_MS = 5_000;
    private static final long EARLY_PROBE_MS = 250;

    @TempDir
    Path data;

    @Test
    @Timeout(25)
    void brokerDeliversAnImmediateShipmentBeforeTheEarlierScheduledReminder() throws Exception {
        var address = new CoreAddressConfiguration()
                .setName(DESTINATION)
                .addRoutingType(RoutingType.ANYCAST)
                .addQueueConfiguration(QueueConfiguration.of(DESTINATION)
                        .setAddress(DESTINATION)
                        .setRoutingType(RoutingType.ANYCAST)
                        .setDurable(false));
        var configuration = new ConfigurationImpl()
                .setPersistenceEnabled(false)
                .setSecurityEnabled(false)
                .setJMXManagementEnabled(false)
                .setBindingsDirectory(data.resolve("bindings").toString())
                .setJournalDirectory(data.resolve("journal").toString())
                .setPagingDirectory(data.resolve("paging").toString())
                .setLargeMessagesDirectory(data.resolve("large-messages").toString())
                .addAcceptorConfiguration("in-vm", BROKER_URL)
                .addAddressConfiguration(address);

        var broker = new EmbeddedActiveMQ().setConfiguration(configuration);
        try {
            broker.start();
            try (var factory = new ActiveMQConnectionFactory(BROKER_URL);
                 var publisher = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var worker = factory.createContext(JMSContext.AUTO_ACKNOWLEDGE);
                 var consumer = worker.createConsumer(worker.createQueue(DESTINATION))) {
                var producer = publisher.createProducer();
                var queue = publisher.createQueue(DESTINATION);
                TextMessage reminder = publisher.createTextMessage("remind-pickup:SHIP-101");
                TextMessage immediate = publisher.createTextMessage("dispatch:SHIP-202");

                long started = System.currentTimeMillis();
                producer.setDeliveryDelay(REMINDER_DELAY_MS).send(queue, reminder);
                long due = reminder.getJMSDeliveryTime();
                assertTrue(due >= started + REMINDER_DELAY_MS);

                producer.setDeliveryDelay(0).send(queue, immediate);
                TextMessage first = assertInstanceOf(TextMessage.class, consumer.receive(3_000));
                assertEquals("dispatch:SHIP-202", first.getText());
                assertEquals(immediate.getJMSMessageID(), first.getJMSMessageID());

                var actualQueue = broker.getActiveMQServer().locateQueue(DESTINATION);
                assertEquals(1, actualQueue.getScheduledCount());
                var pending = actualQueue.peekFirstScheduledMessage();
                assertNotNull(pending);
                assertEquals(due, pending.getScheduledDeliveryTime());
                assertTrue(System.currentTimeMillis() + EARLY_PROBE_MS < due,
                        "the early receive window must end before the scheduled time");
                assertNull(consumer.receive(EARLY_PROBE_MS), "reminder must not be delivered before its due time");

                TextMessage second = assertInstanceOf(TextMessage.class, consumer.receive(10_000));
                long receivedAt = System.currentTimeMillis();
                assertEquals("remind-pickup:SHIP-101", second.getText());
                assertEquals(reminder.getJMSMessageID(), second.getJMSMessageID());
                assertTrue(receivedAt >= due, "reminder must reach the consumer on or after its due time");
                assertEquals(0, actualQueue.getScheduledCount());
                assertNull(consumer.receiveNoWait());

                System.out.printf("First %s, then %s. Early poll empty. Broker due=%d, received=%d.%n",
                        first.getText(), second.getText(), due, receivedAt);
            }
        } finally {
            broker.stop();
        }
    }
}
