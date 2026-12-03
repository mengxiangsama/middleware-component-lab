package io.github.middlewarelab.kafkadlt;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.AdminClientConfig;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.RecordMetadata;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.Test;
import org.springframework.kafka.core.DefaultKafkaConsumerFactory;
import org.springframework.kafka.core.DefaultKafkaProducerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.ContainerProperties;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.kafka.listener.KafkaMessageListenerContainer;
import org.springframework.kafka.listener.MessageListener;
import org.springframework.kafka.support.KafkaHeaders;
import org.springframework.util.backoff.FixedBackOff;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

class ShipmentDeadLetterTest {
    private static final String TOPIC = "shipment-events";
    private static final String DLT = "shipment-events.DLT";
    private static final String GROUP = "shipping-worker";
    private static final String POISON = "shipment-101";
    private static final String HEALTHY = "shipment-102";
    private static final String AFTER_RESTART = "shipment-103";
    private static final String POISON_PAYLOAD = "carrier=UNKNOWN";
    private static final String HEALTHY_PAYLOAD = "carrier=STANDARD";

    @Test
    void retriesFailedShipmentThenContinuesTheSamePartition() throws Exception {
        String bootstrap = System.getProperty("lab.bootstrap");
        assertNotNull(bootstrap, "Run labs/spring-kafka-shipment-dlt/verify.py to provide an isolated Kafka broker");
        createTopics(bootstrap);

        var producerFactory = new DefaultKafkaProducerFactory<String, String>(Map.of(
                ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap,
                ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class,
                ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, StringSerializer.class));
        var template = new KafkaTemplate<>(producerFactory);
        var deliveries = new ArrayList<String>();
        var processed = new CompletableFuture<ConsumerRecord<String, String>>();
        var container = shipmentListener(bootstrap, template, deliveries, processed);

        try {
            RecordMetadata poison = template.send(TOPIC, 0, POISON, POISON_PAYLOAD)
                    .get(15, TimeUnit.SECONDS).getRecordMetadata();
            RecordMetadata healthy = template.send(TOPIC, 0, HEALTHY, HEALTHY_PAYLOAD)
                    .get(15, TimeUnit.SECONDS).getRecordMetadata();
            assertEquals(0L, poison.offset());
            assertEquals(poison.partition(), healthy.partition());
            assertEquals(poison.offset() + 1, healthy.offset());

            ConsumerRecord<String, String> marker;
            long nextOffset = healthy.offset() + 1;
            try {
                container.start();
                marker = processed.get(25, TimeUnit.SECONDS);
                assertEquals(HEALTHY, marker.key());
                assertEquals(HEALTHY_PAYLOAD, marker.value());
                assertEquals(healthy.partition(), marker.partition());
                assertEquals(healthy.offset(), marker.offset());
                awaitCommittedOffset(bootstrap, new TopicPartition(TOPIC, healthy.partition()), nextOffset);
            }
            finally {
                container.stop();
            }
            assertEquals(List.of(POISON, POISON, POISON, HEALTHY), deliveries);

            verifyRestart(bootstrap, template, healthy.partition(), nextOffset);

            ConsumerRecord<String, String> failed = readDeadLetter(bootstrap);
            assertEquals(DLT, failed.topic());
            assertEquals(poison.partition(), failed.partition());
            assertEquals(POISON, failed.key());
            assertEquals(POISON_PAYLOAD, failed.value());
            assertEquals(poison.topic(), new String(header(failed, KafkaHeaders.DLT_ORIGINAL_TOPIC),
                    StandardCharsets.UTF_8));
            assertEquals(poison.partition(), ByteBuffer.wrap(header(failed, KafkaHeaders.DLT_ORIGINAL_PARTITION))
                    .getInt());
            assertEquals(poison.offset(), ByteBuffer.wrap(header(failed, KafkaHeaders.DLT_ORIGINAL_OFFSET)).getLong());

            System.out.printf("Deliveries %s; DLT saved %s=%s from %s-%d offset %d; %s consumed at offset %d%n",
                    deliveries, failed.key(), failed.value(), poison.topic(), poison.partition(), poison.offset(),
                    marker.key(), marker.offset());
        }
        finally {
            template.destroy();
            producerFactory.destroy();
        }
    }

    private static void createTopics(String bootstrap) throws Exception {
        try (var admin = Admin.create(Map.of(AdminClientConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 1, (short) 1), new NewTopic(DLT, 1, (short) 1)))
                    .all().get(25, TimeUnit.SECONDS);
        }
    }

    private static KafkaMessageListenerContainer<String, String> shipmentListener(
            String bootstrap, KafkaTemplate<String, String> template, List<String> deliveries,
            CompletableFuture<ConsumerRecord<String, String>> processed) {
        var containerProperties = new ContainerProperties(TOPIC);
        containerProperties.setGroupId(GROUP);
        containerProperties.setAckMode(ContainerProperties.AckMode.RECORD);
        containerProperties.setMessageListener((MessageListener<String, String>) record -> {
            deliveries.add(record.key());
            if (POISON_PAYLOAD.equals(record.value())) {
                throw new IllegalStateException("Unsupported carrier service");
            }
            processed.complete(record);
        });
        var factory = new DefaultKafkaConsumerFactory<String, String>(consumerProperties(bootstrap));
        var container = new KafkaMessageListenerContainer<>(factory, containerProperties);
        var recoverer = new DeadLetterPublishingRecoverer(template,
                (record, failure) -> new TopicPartition(DLT, record.partition()));
        recoverer.setFailIfSendResultIsError(true);
        container.setCommonErrorHandler(new DefaultErrorHandler(recoverer, new FixedBackOff(100L, 2L)));
        return container;
    }

    private static void awaitCommittedOffset(String bootstrap, TopicPartition partition, long expected)
            throws Exception {
        try (var admin = Admin.create(Map.of(AdminClientConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap))) {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            OffsetAndMetadata committed = null;
            while (System.nanoTime() < deadline) {
                committed = admin.listConsumerGroupOffsets(GROUP).partitionsToOffsetAndMetadata()
                        .get(2, TimeUnit.SECONDS).get(partition);
                if (committed != null && committed.offset() >= expected) {
                    break;
                }
                Thread.sleep(50);
            }
            assertNotNull(committed, "The broker returned no committed offset for " + GROUP);
            assertEquals(expected, committed.offset(), "The broker must store the next record's offset");
        }
    }

    private static void verifyRestart(String bootstrap, KafkaTemplate<String, String> template,
            int partition, long nextOffset) throws Exception {
        RecordMetadata sent = template.send(TOPIC, partition, AFTER_RESTART, HEALTHY_PAYLOAD)
                .get(15, TimeUnit.SECONDS).getRecordMetadata();
        assertEquals(nextOffset, sent.offset());

        var deliveries = new ArrayList<String>();
        var processed = new CompletableFuture<ConsumerRecord<String, String>>();
        var restarted = shipmentListener(bootstrap, template, deliveries, processed);
        try {
            restarted.start();
            ConsumerRecord<String, String> marker = processed.get(25, TimeUnit.SECONDS);
            assertEquals(AFTER_RESTART, marker.key());
            assertEquals(HEALTHY_PAYLOAD, marker.value());
            assertEquals(partition, marker.partition());
            assertEquals(nextOffset, marker.offset());
        }
        finally {
            restarted.stop();
        }
        assertEquals(List.of(AFTER_RESTART), deliveries);
        System.out.printf("%s committed next offset %d; restarted listener received only %s at offset %d%n",
                GROUP, nextOffset, AFTER_RESTART, nextOffset);
    }

    private static ConsumerRecord<String, String> readDeadLetter(String bootstrap) {
        var partition = new TopicPartition(DLT, 0);
        var partitions = List.of(partition);
        try (var consumer = new KafkaConsumer<String, String>(consumerProperties(bootstrap))) {
            consumer.assign(partitions);
            consumer.seekToBeginning(partitions);
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            while (System.nanoTime() < deadline) {
                var records = consumer.poll(Duration.ofMillis(250));
                if (!records.isEmpty()) {
                    assertEquals(1, records.count());
                    assertEquals(1L, consumer.endOffsets(partitions, Duration.ofSeconds(5)).get(partition));
                    return records.iterator().next();
                }
            }
        }
        throw new AssertionError("No record arrived in the dead-letter topic");
    }

    private static Map<String, Object> consumerProperties(String bootstrap) {
        return Map.of(
                ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap,
                ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "earliest",
                ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, false,
                ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG, StringDeserializer.class,
                ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG, StringDeserializer.class);
    }

    private static byte[] header(ConsumerRecord<String, String> record, String name) {
        var header = record.headers().lastHeader(name);
        assertNotNull(header, name);
        return header.value();
    }
}
