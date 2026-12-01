package io.github.middlewarelab.kafkashare;

import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.AlterConfigOp;
import org.apache.kafka.clients.admin.ConfigEntry;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.AcknowledgeType;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaShareConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.config.ConfigResource;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShareGroupDeliveryTest {
    private static final int PARTITION = 0;
    private static final Duration REQUEST_TIMEOUT = Duration.ofSeconds(10);
    private static final Duration POLL_TIMEOUT = Duration.ofMillis(250);

    @Test
    @Timeout(75)
    void twoWorkersShareOnePartitionAndRedeliverReleasedOffsets() throws Exception {
        var bootstrap = System.getProperty("kafka.bootstrap.servers", "127.0.0.1:19092");
        var suffix = UUID.randomUUID();
        var topic = "shipment-work-" + suffix;
        var group = "shipment-share-" + suffix;

        prepareTopicAndGroup(bootstrap, topic, group);
        sendOrders(bootstrap, topic);

        try (var workerA = worker(bootstrap, group, "warehouse-a");
             var workerB = worker(bootstrap, group, "warehouse-b")) {
            workerA.subscribe(List.of(topic));
            workerB.subscribe(List.of(topic));

            var first = takeOne(workerA, "warehouse-a");
            assertRecord(first, topic, 0, "order-101", 1);

            var second = takeOne(workerB, "warehouse-b");
            assertRecord(second, topic, 1, "order-102", 1);
            acknowledge(workerB, second, AcknowledgeType.ACCEPT);
            System.out.println("warehouse-a holds partition=0 offset=0; warehouse-b accepted partition=0 offset=1");

            acknowledge(workerA, first, AcknowledgeType.RELEASE);
            var retried = takeOne(workerB, "warehouse-b");
            assertRecord(retried, topic, first.offset(), first.key(), 2);
            acknowledge(workerB, retried, AcknowledgeType.ACCEPT);
            System.out.printf("warehouse-a released partition=%d offset=%d; warehouse-b accepted %s at same offset, delivery=%d%n",
                    retried.partition(), retried.offset(), retried.key(), retried.deliveryCount().orElseThrow());
        }
    }

    private static void prepareTopicAndGroup(String bootstrap, String topic, String group) throws Exception {
        try (var admin = Admin.create(Map.of(
                "bootstrap.servers", bootstrap,
                "request.timeout.ms", (int) REQUEST_TIMEOUT.toMillis(),
                "default.api.timeout.ms", (int) REQUEST_TIMEOUT.toMillis()))) {
            admin.createTopics(List.of(new NewTopic(topic, 1, (short) 1)))
                    .all().get(REQUEST_TIMEOUT.toSeconds(), SECONDS);

            var groupResource = new ConfigResource(ConfigResource.Type.GROUP, group);
            var earliest = new AlterConfigOp(new ConfigEntry("share.auto.offset.reset", "earliest"),
                    AlterConfigOp.OpType.SET);
            admin.incrementalAlterConfigs(Map.of(groupResource, List.of(earliest)))
                    .all().get(REQUEST_TIMEOUT.toSeconds(), SECONDS);
        }
    }

    private static void sendOrders(String bootstrap, String topic) throws Exception {
        try (var producer = new KafkaProducer<>(Map.of(
                "bootstrap.servers", bootstrap,
                "max.block.ms", REQUEST_TIMEOUT.toMillis()),
                new StringSerializer(), new StringSerializer())) {
            var first = producer.send(new ProducerRecord<>(topic, PARTITION, "order-101", "label:order-101"))
                    .get(REQUEST_TIMEOUT.toSeconds(), SECONDS);
            var second = producer.send(new ProducerRecord<>(topic, PARTITION, "order-102", "label:order-102"))
                    .get(REQUEST_TIMEOUT.toSeconds(), SECONDS);
            assertEquals(0L, first.offset());
            assertEquals(1L, second.offset());
        }
    }

    private static KafkaShareConsumer<String, String> worker(String bootstrap, String group, String clientId) {
        return new KafkaShareConsumer<>(Map.of(
                "bootstrap.servers", bootstrap,
                "group.id", group,
                "client.id", clientId,
                "share.acknowledgement.mode", "explicit",
                "share.acquire.mode", "record_limit",
                "max.poll.records", 1,
                "request.timeout.ms", (int) REQUEST_TIMEOUT.toMillis(),
                "default.api.timeout.ms", (int) REQUEST_TIMEOUT.toMillis()),
                new StringDeserializer(), new StringDeserializer());
    }

    private static ConsumerRecord<String, String> takeOne(KafkaShareConsumer<String, String> worker, String name) {
        long deadline = System.nanoTime() + REQUEST_TIMEOUT.toNanos();
        while (System.nanoTime() < deadline) {
            var records = worker.poll(POLL_TIMEOUT);
            if (!records.isEmpty()) {
                assertEquals(1, records.count());
                return records.iterator().next();
            }
        }
        throw new AssertionError("No share-group record within " + REQUEST_TIMEOUT + " for " + name);
    }

    private static void assertRecord(ConsumerRecord<String, String> record, String topic,
                                     long offset, String key, int deliveryCount) {
        assertEquals(topic, record.topic());
        assertEquals(PARTITION, record.partition());
        assertEquals(offset, record.offset());
        assertEquals(key, record.key());
        assertEquals("label:" + key, record.value());
        assertEquals(deliveryCount, record.deliveryCount().orElseThrow().intValue());
    }

    private static void acknowledge(KafkaShareConsumer<String, String> worker,
                                    ConsumerRecord<String, String> record, AcknowledgeType type) {
        worker.acknowledge(record, type);
        var result = worker.commitSync(REQUEST_TIMEOUT);
        assertEquals(1, result.size());
        var entry = result.entrySet().iterator().next();
        assertEquals(new TopicPartition(record.topic(), record.partition()), entry.getKey().topicPartition());
        assertTrue(entry.getValue().isEmpty(), () -> "Failed to commit " + type + " for offset "
                + record.offset() + ": " + entry.getValue());
    }
}
