package io.github.middlewarelab.pulsar;

import java.util.UUID;

import org.apache.pulsar.client.api.Consumer;
import org.apache.pulsar.client.api.DeadLetterPolicy;
import org.apache.pulsar.client.api.Message;
import org.apache.pulsar.client.api.PulsarClient;
import org.apache.pulsar.client.api.PulsarClientException;
import org.apache.pulsar.client.api.Schema;
import org.apache.pulsar.client.api.SubscriptionInitialPosition;
import org.apache.pulsar.client.api.SubscriptionType;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;

class ShipmentDeadLetterTest {
    private static final int MAX_RETRIES = 2;
    private static final String INVALID_KEY = "shipment-101";
    private static final String INVALID_PAYLOAD = "shipment-101 carrier=UNKNOWN";

    @Test
    @Timeout(75)
    void isolatesInvalidShipmentAndContinuesProcessing() throws PulsarClientException {
        String serviceUrl = System.getenv("PULSAR_LAB_URL");
        assertNotNull(serviceUrl, "Run sh labs/pulsar-shipment-dead-letter/verify.sh");
        String shipmentTopic = "persistent://public/default/shipment-events-" + UUID.randomUUID();
        String retryTopic = shipmentTopic + "-retry";
        String deadLetterTopic = shipmentTopic + "-dead-letter";

        try (var client = PulsarClient.builder().serviceUrl(serviceUrl)
                     .ioThreads(1).listenerThreads(1).operationTimeout(12, SECONDS).build();
             var deadLetters = client.newConsumer(Schema.STRING).topic(deadLetterTopic)
                     .subscriptionName("shipment-investigators")
                     .subscriptionInitialPosition(SubscriptionInitialPosition.Earliest)
                     .subscribe();
             var worker = client.newConsumer(Schema.STRING).topic(shipmentTopic)
                     .subscriptionName("shipment-workers").subscriptionType(SubscriptionType.Shared)
                     .acknowledgmentGroupTime(0, MILLISECONDS).isAckReceiptEnabled(true)
                     .enableRetry(true)
                     .deadLetterPolicy(DeadLetterPolicy.builder().maxRedeliverCount(MAX_RETRIES)
                             .retryLetterTopic(retryTopic).deadLetterTopic(deadLetterTopic).build())
                     .subscribe();
             var producer = client.newProducer(Schema.STRING).topic(shipmentTopic)
                     .enableBatching(false).create()) {
            String originalId = producer.newMessage().key(INVALID_KEY).value(INVALID_PAYLOAD).send().toString();
            var original = receive(worker);
            assertEquals(shipmentTopic, original.getTopicName());
            assertEquals(originalId, original.getMessageId().toString());
            assertNull(original.getProperty("RECONSUMETIMES"));
            assertShipment(original, INVALID_KEY, INVALID_PAYLOAD);
            System.out.println("shipment-101 main delivery, carrier=UNKNOWN");
            worker.reconsumeLater(original, 200, MILLISECONDS);

            for (int retryNumber = 1; retryNumber <= MAX_RETRIES; retryNumber++) {
                var retry = receive(worker);
                assertEquals(retryTopic, retry.getTopicName());
                assertEquals(Integer.toString(retryNumber), retry.getProperty("RECONSUMETIMES"));
                assertOrigin(retry, shipmentTopic, originalId);
                assertShipment(retry, INVALID_KEY, INVALID_PAYLOAD);
                System.out.printf("shipment-101 retry number=%d, carrier=UNKNOWN%n", retryNumber);
                worker.reconsumeLater(retry, 200, MILLISECONDS);
            }

            var deadLetter = receive(deadLetters);
            assertEquals(deadLetterTopic, deadLetter.getTopicName());
            assertOrigin(deadLetter, shipmentTopic, originalId);
            assertShipment(deadLetter, INVALID_KEY, INVALID_PAYLOAD);
            deadLetters.acknowledge(deadLetter);
            System.out.println("shipment-101 dead letter preserved original topic, ID, key and payload");

            producer.newMessage().key("shipment-102").value("shipment-102 carrier=STANDARD").send();
            var valid = receive(worker);
            assertEquals(shipmentTopic, valid.getTopicName());
            assertNull(valid.getProperty("RECONSUMETIMES"));
            assertShipment(valid, "shipment-102", "shipment-102 carrier=STANDARD");
            worker.acknowledge(valid);
            System.out.println("shipment-102 acknowledged from the main topic by shipment-workers");
        }
    }

    private static Message<String> receive(Consumer<String> consumer) throws PulsarClientException {
        var message = consumer.receive(12, SECONDS);
        assertNotNull(message, "No message received for " + consumer.getSubscription());
        return message;
    }

    private static void assertOrigin(Message<String> message, String topic, String id) {
        assertEquals(topic, message.getProperty("REAL_TOPIC"));
        assertEquals(id, message.getProperty("ORIGIN_MESSAGE_ID"));
    }

    private static void assertShipment(Message<String> message, String key, String payload) {
        assertEquals(key, message.getKey());
        assertEquals(payload, message.getValue());
    }
}
