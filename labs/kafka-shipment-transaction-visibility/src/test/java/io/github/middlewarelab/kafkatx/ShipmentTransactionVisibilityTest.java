package io.github.middlewarelab.kafkatx;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.AdminClientConfig;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerConfig;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.clients.producer.RecordMetadata;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentTransactionVisibilityTest {
    private static final Duration API_TIMEOUT = Duration.ofSeconds(10);

    @Test
    @Timeout(70)
    void consumerIsolationDeterminesWhichShipmentIsVisible() throws Exception {
        String bootstrap = System.getProperty("lab.bootstrap");
        assertNotNull(bootstrap, "Run python3 labs/kafka-shipment-transaction-visibility/verify.py");
        String suffix = UUID.randomUUID().toString();
        String topic = "shipment-events-" + suffix;
        var partition = new TopicPartition(topic, 0);
        try (var admin = Admin.create(Map.of(
                AdminClientConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap,
                AdminClientConfig.REQUEST_TIMEOUT_MS_CONFIG, 10_000,
                AdminClientConfig.DEFAULT_API_TIMEOUT_MS_CONFIG, 15_000))) {
            admin.createTopics(List.of(new NewTopic(topic, 1, (short) 1))).all().get(15, SECONDS);
        }

        String abortedKey = "shipment-101";
        String abortedValue = "carrier-booking-request";
        String committedKey = "shipment-102";
        String committedValue = "carrier-booking-confirmed";

        RecordMetadata aborted;
        RecordMetadata committed;
        var producer = new KafkaProducer<String, String>(Map.of(
                ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap,
                ProducerConfig.TRANSACTIONAL_ID_CONFIG, "shipment-producer-" + suffix,
                ProducerConfig.MAX_BLOCK_MS_CONFIG, 15_000,
                ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class,
                ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, StringSerializer.class));
        try {
            producer.initTransactions();

            producer.beginTransaction();
            aborted = producer.send(new ProducerRecord<>(topic, 0, abortedKey, abortedValue))
                    .get(10, SECONDS);
            producer.abortTransaction();

            producer.beginTransaction();
            committed = producer.send(new ProducerRecord<>(topic, 0, committedKey, committedValue))
                    .get(10, SECONDS);
            producer.commitTransaction();
        } finally {
            producer.close(Duration.ofSeconds(5));
        }

        assertEquals(0, aborted.partition());
        assertEquals(0, committed.partition());
        assertTrue(aborted.offset() < committed.offset());
        var publishedAborted = new Event(aborted.offset(), abortedKey, abortedValue);
        var publishedCommitted = new Event(committed.offset(), committedKey, committedValue);

        var committedRead = readPartition(bootstrap, partition, "read_committed");
        var uncommittedRead = readPartition(bootstrap, partition, "read_uncommitted");
        assertEquals(List.of(publishedCommitted), committedRead.events());
        assertEquals(List.of(publishedAborted, publishedCommitted), uncommittedRead.events());
        assertEquals(committedRead.end(), uncommittedRead.end());
        assertTrue(committedRead.end() > committed.offset());

        System.out.printf("aborted %s offset=%d, committed %s offset=%d%n",
                abortedKey, aborted.offset(), committedKey, committed.offset());
        System.out.printf("read_committed end=%d events=%s%n", committedRead.end(), committedRead.events());
        System.out.printf("read_uncommitted end=%d events=%s%n", uncommittedRead.end(), uncommittedRead.events());
    }

    private static Reading readPartition(String bootstrap, TopicPartition partition, String isolation) {
        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                ConsumerConfig.BOOTSTRAP_SERVERS_CONFIG, bootstrap,
                ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, false,
                ConsumerConfig.ISOLATION_LEVEL_CONFIG, isolation,
                ConsumerConfig.DEFAULT_API_TIMEOUT_MS_CONFIG, 10_000,
                ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG, StringDeserializer.class,
                ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG, StringDeserializer.class))) {
            var assignment = List.of(partition);
            consumer.assign(assignment);
            long start = consumer.beginningOffsets(assignment, API_TIMEOUT).get(partition);
            long end = consumer.endOffsets(assignment, API_TIMEOUT).get(partition);
            consumer.seek(partition, start);

            var events = new ArrayList<Event>();
            long deadline = System.nanoTime() + API_TIMEOUT.toNanos();
            while (consumer.position(partition, API_TIMEOUT) < end && System.nanoTime() < deadline) {
                for (var record : consumer.poll(Duration.ofMillis(250)).records(partition)) {
                    events.add(new Event(record.offset(), record.key(), record.value()));
                }
            }
            assertEquals(end, consumer.position(partition, API_TIMEOUT),
                    "Consumer did not scan to the end in " + isolation);
            return new Reading(end, events);
        }
    }

    private record Event(long offset, String key, String value) {}

    private record Reading(long end, List<Event> events) {}
}
