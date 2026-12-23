import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.BooleanSupplier;
import org.apache.rocketmq.client.consumer.DefaultMQPushConsumer;
import org.apache.rocketmq.client.consumer.listener.*;
import org.apache.rocketmq.client.producer.DefaultMQProducer;
import org.apache.rocketmq.client.producer.SendStatus;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.consumer.ConsumeFromWhere;
import org.apache.rocketmq.common.message.Message;
import org.apache.rocketmq.common.message.MessageQueue;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

class StartOffsets {
    static final String TOPIC = "lab_order_notify_start";
    static final String LIVE = "lab_live_notify";
    static final String REBUILD = "lab_rebuild_notify";

    static void require(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }

    static void waitFor(BooleanSupplier ready, String why) throws Exception {
        long until = System.nanoTime() + 13_000_000_000L;
        while (System.nanoTime() < until) {
            if (ready.getAsBoolean()) return;
            Thread.sleep(100);
        }
        throw new AssertionError(why);
    }

    static class Receiver implements AutoCloseable {
        final DefaultMQPushConsumer consumer;
        final List<String> seen = new CopyOnWriteArrayList<>();
        final List<String> liveEffects = new CopyOnWriteArrayList<>();
        Receiver(String names, String group, ConsumeFromWhere mode, String instance, long floor) throws Exception {
            consumer = new DefaultMQPushConsumer(group);
            consumer.setNamesrvAddr(names);
            consumer.setInstanceName(instance);
            consumer.setConsumeFromWhere(mode);
            consumer.setPersistConsumerOffsetInterval(1000);
            consumer.setConsumeThreadMin(1);
            consumer.setConsumeThreadMax(1);
            consumer.setConsumeMessageBatchMaxSize(1);
            consumer.subscribe(TOPIC, "PAID");
            consumer.registerMessageListener((MessageListenerOrderly) (messages, ctx) -> {
                for (var message : messages) {
                    String id = new String(message.getBody(), StandardCharsets.UTF_8);
                    if (message.getQueueOffset() >= floor) liveEffects.add(id);
                    seen.add(id);
                }
                return ConsumeOrderlyStatus.SUCCESS;
            });
            try { consumer.start(); }
            catch (Exception failure) { consumer.shutdown(); throw failure; }
        }
        void assigned(MessageQueue queue) throws Exception {
            waitFor(() -> consumer.getDefaultMQPushConsumerImpl().getRebalanceImpl()
                    .getProcessQueueTable().containsKey(queue), "receive queue was not assigned");
        }
        void see(String last, List<String> expected) throws Exception {
            waitFor(() -> seen.contains(last), "missing marker " + last + ", saw " + seen);
            require(seen.equals(expected), "wrong business IDs: " + seen + ", expected " + expected);
        }
        public void close() { consumer.shutdown(); }
    }

    static void offset(DefaultMQAdminExt admin, String group, MessageQueue queue, long expected) throws Exception {
        waitFor(() -> {
            try {
                var wrapper = admin.examineConsumeStats(group, TOPIC).getOffsetTable().get(queue);
                return wrapper != null && wrapper.getConsumerOffset() == expected;
            } catch (Exception pending) {
                return false;
            }
        }, "broker did not confirm next offset " + expected + " for " + group);
    }

    static void send(DefaultMQProducer producer, String id, long expectedOffset) throws Exception {
        var message = new Message(TOPIC, "PAID", id, id.getBytes(StandardCharsets.UTF_8));
        var sent = producer.send(message, 3500);
        require(sent.getSendStatus() == SendStatus.SEND_OK && sent.getQueueOffset() == expectedOffset,
                "unexpected send " + sent);
    }

    public static void main(String[] args) {
        // This disposable CLI owns its JVM. Flush/shut down clients before exit.
        try {
            exercise(args);
            System.exit(0);
        } catch (Throwable failure) {
            failure.printStackTrace();
            System.exit(1);
        }
    }

    static void exercise(String[] args) throws Exception {
        String names = args[0];
        var admin = new DefaultMQAdminExt();
        admin.setNamesrvAddr(names);
        admin.setInstanceName("offset-admin");
        admin.start();
        var producer = new DefaultMQProducer("lab_offset_producer");
        producer.setNamesrvAddr(names);
        producer.setInstanceName("offset-producer");
        try {
            admin.createAndUpdateTopicConfig("127.0.0.1:" + args[1], new TopicConfig(TOPIC, 1, 1, 6));
            producer.start();
            send(producer, "ORDER-OLD-A", 0);
            send(producer, "ORDER-OLD-B", 1);
            var queues = producer.fetchPublishMessageQueues(TOPIC);
            require(queues.size() == 1 && queues.get(0).getQueueId() == 0, "need one queue");
            var queue = queues.get(0);
            waitFor(() -> {
                try { return admin.examineTopicStats(TOPIC).getOffsetTable().get(queue).getMaxOffset() == 2; }
                catch (Exception notReady) { return false; }
            }, "histories not yet visible at broker queue end");
            try (var reader = new Receiver(names, LIVE, ConsumeFromWhere.CONSUME_FROM_LAST_OFFSET, "live-start", 2)) {
                reader.assigned(queue);
                send(producer, "ORDER-LIVE-C", 2);
                reader.see("ORDER-LIVE-C", List.of("ORDER-OLD-A","ORDER-OLD-B","ORDER-LIVE-C"));
                require(reader.liveEffects.equals(List.of("ORDER-LIVE-C")), "old messages leaked into live effects");
                offset(admin, LIVE, queue, 3);
                System.out.println("Offsets NEW LAST: [ORDER-OLD-A, ORDER-OLD-B, ORDER-LIVE-C]; live gate [ORDER-LIVE-C], broker next=3");
            }
            try (var reader = new Receiver(names, REBUILD, ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET, "archive-start", 0)) {
                reader.see("ORDER-LIVE-C", List.of("ORDER-OLD-A","ORDER-OLD-B","ORDER-LIVE-C"));
                offset(admin, REBUILD, queue, 3);
                System.out.println("Offsets NEW FIRST: [ORDER-OLD-A, ORDER-OLD-B, ORDER-LIVE-C]; broker next=3");
            }
            try (var reader = new Receiver(names, LIVE, ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET, "live-restart", 2)) {
                reader.assigned(queue);
                send(producer, "ORDER-LIVE-D", 3);
                reader.see("ORDER-LIVE-D", List.of("ORDER-LIVE-D"));
                offset(admin, LIVE, queue, 4);
                offset(admin, REBUILD, queue, 3);
                System.out.println("Offsets EXISTING then FIRST: [ORDER-LIVE-D]; live next=4, rebuild next=3");
            }
        } finally {
            producer.shutdown();
            admin.shutdown();
        }
    }
}
