import java.time.Duration;
import java.util.*;
import java.util.concurrent.TimeUnit;
import org.apache.kafka.clients.admin.*;
import org.apache.kafka.clients.consumer.*;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;

class Verify {
    static final String TOPIC = "order-updates";
    static final TopicPartition WEST = new TopicPartition(TOPIC, 0);
    static final TopicPartition EAST = new TopicPartition(TOPIC, 1);
    static final List<TopicPartition> PARTITIONS = List.of(WEST, EAST);
    static final Duration SHORT = Duration.ofSeconds(7);

    static void check(boolean condition, Object detail) {
        if (!condition) throw new AssertionError(detail);
    }

    static KafkaProducer<String, String> producer(String bootstrap, boolean tx) {
        var p = new Properties();
        p.put("bootstrap.servers", bootstrap);
        p.put("acks", "all");
        p.put("max.block.ms", "12000");
        p.put("request.timeout.ms", "8000");
        p.put("delivery.timeout.ms", "13000");
        if (tx) {
            p.put("transactional.id", "open-west-review");
            p.put("transaction.timeout.ms", "45000");
        }
        return new KafkaProducer<>(p, new StringSerializer(), new StringSerializer());
    }

    static KafkaConsumer<String, String> reader(String bootstrap, String isolation) {
        var p = new Properties();
        p.put("bootstrap.servers", bootstrap);
        p.put("enable.auto.commit", "false");
        p.put("isolation.level", isolation);
        var c = new KafkaConsumer<>(p, new StringDeserializer(), new StringDeserializer());
        c.assign(PARTITIONS);
        for (var part : PARTITIONS) c.seek(part, 0);
        return c;
    }

    static long send(KafkaProducer<String, String> p, int part, String id, String state) throws Exception {
        return p.send(new ProducerRecord<>(TOPIC, part, id, state)).get(12, TimeUnit.SECONDS).offset();
    }

    static Map<TopicPartition, Long> awaitEnds(KafkaConsumer<String, String> c,
                                              long west, long east) {
        var expected = Map.of(WEST, west, EAST, east);
        var deadline = System.nanoTime() + SHORT.toNanos();
        Map<TopicPartition, Long> ends;
        do {
            ends = c.endOffsets(PARTITIONS, Duration.ofSeconds(2));
            if (expected.equals(ends)) return ends;
        } while (System.nanoTime() < deadline);
        throw new AssertionError("expected ends=" + expected + ", actual=" + ends);
    }

    record Event(int partition, long offset, String id, String state) {}
    static Set<Event> readUntil(KafkaConsumer<String, String> c, Map<TopicPartition, Long> ends) {
        var seen = new HashSet<Event>();
        var deadline = System.nanoTime() + SHORT.toNanos();
        while (System.nanoTime() < deadline) {
            for (var r : c.poll(Duration.ofMillis(200))) {
                check(seen.add(new Event(r.partition(), r.offset(), r.key(), r.value())), "duplicate " + r);
            }
            if (c.position(WEST, SHORT) >= ends.get(WEST) && c.position(EAST, SHORT) >= ends.get(EAST)) {
                return seen;
            }
        }
        throw new AssertionError("did not reach " + ends + ", saw " + seen);
    }

    public static void main(String[] args) throws Exception {
        String bootstrap = args[0];
        check(bootstrap.startsWith("127.0.0.1:"), bootstrap);
        try (var admin = Admin.create(Map.of("bootstrap.servers", bootstrap, "request.timeout.ms", "7000"))) {
            String identified = admin.describeCluster().clusterId().get(12, TimeUnit.SECONDS);
            check(args[1].equals(identified), "Unexpected Kafka cluster");
            admin.createTopics(List.of(new NewTopic(TOPIC, 2, (short) 1))).all().get(10, TimeUnit.SECONDS);
        }
        try (var ordinary = producer(bootstrap, false);
             var transactional = producer(bootstrap, true);
             var committed = reader(bootstrap, "read_committed");
             var raw = reader(bootstrap, "read_uncommitted")) {
            check(send(ordinary, 0, "west-100", "verified") == 0, "west seed");
            transactional.initTransactions();
            transactional.beginTransaction();
            check(send(transactional, 0, "west-101", "under-review") == 1, "open update");
            check(send(ordinary, 0, "west-102", "verified") == 2, "later west");
            check(send(ordinary, 1, "east-201", "verified") == 0, "east update");

            Event seed = new Event(0, 0, "west-100", "verified");
            Event pending = new Event(0, 1, "west-101", "under-review");
            Event nextWest = new Event(0, 2, "west-102", "verified");
            Event east = new Event(1, 0, "east-201", "verified");
            var rawEnds = awaitEnds(raw, 3, 1);
            var visibleEnds = awaitEnds(committed, 1, 1);
            var rawBefore = readUntil(raw, rawEnds);
            var visibleBefore = readUntil(committed, visibleEnds);
            check(rawBefore.equals(Set.of(seed, pending, nextWest, east)), rawBefore);
            check(visibleBefore.equals(Set.of(seed, east)), visibleBefore);
            System.out.println("open: west high watermark=3, last stable offset=1; east visible; west-102 stored but withheld");

            transactional.abortTransaction();
            var afterEnds = awaitEnds(committed, 4, 1);
            var visibleAfter = readUntil(committed, afterEnds);
            check(visibleAfter.equals(Set.of(nextWest)), visibleAfter);
            check(committed.position(WEST, SHORT) == 4, "expected position after abort marker");
            System.out.println("PASS after abort: west position=4, west-102 released, west-101 never delivered");
        }
    }
}
