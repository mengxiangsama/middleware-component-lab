import java.time.Duration;
import java.util.*;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.*;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;

class Verify {
    static final String TOPIC = "warehouse-reservations";
    static final TopicPartition P0 = new TopicPartition(TOPIC, 0);
    static final TopicPartition P1 = new TopicPartition(TOPIC, 1);
    static final Duration API = Duration.ofSeconds(9);
    static final String GROUP = "warehouse-pause-lab";

    static KafkaConsumer<String,String> consumer(String bootstrap) {
        return new KafkaConsumer<String,String>(Map.of(
            "bootstrap.servers", bootstrap, "group.id", GROUP,
            "auto.offset.reset", "earliest", "enable.auto.commit", false,
            "max.poll.records", 1, "default.api.timeout.ms", 9000
        ), new StringDeserializer(), new StringDeserializer());
    }

    static void check(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    static void next(KafkaConsumer<String,String> c, TopicPartition part, long offset, String value) {
        long deadline = System.nanoTime() + Duration.ofSeconds(8).toNanos();
        while (System.nanoTime() < deadline) {
            var records = c.poll(Duration.ofMillis(200));
            if (records.isEmpty()) continue;
            var event = records.iterator().next();
            check(records.count() == 1 && event.partition() == part.partition()
                  && event.offset() == offset && event.value().equals(value),
                  "unexpected record: " + event);
            return;
        }
        throw new AssertionError("no record from " + part + " at " + offset);
    }

    static void commit(KafkaConsumer<?,?> c, TopicPartition p, long nextOffset) {
        c.commitSync(Map.of(p, new OffsetAndMetadata(nextOffset)), API);
    }

    static void produce(KafkaProducer<String,String> producer, int partition, String value) throws Exception {
        producer.send(new ProducerRecord<>(TOPIC, partition, "warehouse-" + partition, value))
                .get(8, TimeUnit.SECONDS);
    }

    public static void main(String[] args) throws Exception {
        var server = args[0];
        try (var admin = Admin.create(Map.of("bootstrap.servers", server))) {
            check(admin.describeCluster().clusterId().get(10, TimeUnit.SECONDS).equals(args[1]),
                  "unexpected cluster; refuse to write");
            admin.createTopics(List.of(new NewTopic(TOPIC, 2, (short) 1))).all().get(10, TimeUnit.SECONDS);
        }
        try (var producer = new KafkaProducer<String,String>(
                 Map.of("bootstrap.servers", server, "acks", "all", "max.block.ms", 8000),
                 new StringSerializer(), new StringSerializer())) {
            produce(producer, 0, "A-reserve-101");
            produce(producer, 0, "A-reserve-102");
            produce(producer, 1, "B-reserve-201");

            try (var c = consumer(server)) {
                c.assign(List.of(P0, P1)); // fixed partition ownership for this lab
                c.pause(List.of(P1));
                next(c, P0, 0, "A-reserve-101"); // pretend application write failed
                c.seek(P0, 0);                   // poll position is not a committed offset
                c.pause(List.of(P0));
                c.resume(List.of(P1));
                next(c, P1, 0, "B-reserve-201");
                commit(c, P1, 1);
                produce(producer, 1, "B-reserve-202");
                next(c, P1, 1, "B-reserve-202");
                commit(c, P1, 2);

                var pending = c.committed(Set.of(P0, P1), API);
                check(pending.get(P0) == null && pending.get(P1).offset() == 2,
                      "paused partition advanced before success: " + pending);
                c.resume(List.of(P0));
                next(c, P0, 0, "A-reserve-101");
                next(c, P0, 1, "A-reserve-102");
                commit(c, P0, 2);
            }
            try (var reopened = consumer(server)) {
                reopened.assign(List.of(P0, P1));
                var persisted = reopened.committed(Set.of(P0, P1), API);
                check(persisted.get(P0).offset() == 2 && persisted.get(P1).offset() == 2,
                      "group offsets not preserved");
                produce(producer, 0, "A-reserve-103");
                next(reopened, P0, 2, "A-reserve-103");
            }
        }
        System.out.println("P0 failed offset=0; P1 reached commit=2; P0 replayed 0,1; reopened P0 started at 2");
    }
}
