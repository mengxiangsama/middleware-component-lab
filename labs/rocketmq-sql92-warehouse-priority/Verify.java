import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.*;

import org.apache.rocketmq.client.consumer.DefaultMQPushConsumer;
import org.apache.rocketmq.client.consumer.MessageSelector;
import org.apache.rocketmq.client.consumer.listener.ConsumeConcurrentlyStatus;
import org.apache.rocketmq.client.consumer.listener.MessageListenerConcurrently;
import org.apache.rocketmq.client.producer.DefaultMQProducer;
import org.apache.rocketmq.client.producer.SendStatus;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.consumer.ConsumeFromWhere;
import org.apache.rocketmq.common.message.Message;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

class Verify {
    static final String TOPIC = "warehouse-priority-lab";
    static final String EXPRESSION = "warehouse = 'east' AND priority BETWEEN 7 AND 10";
    static final String BROKER = "warehouse-lab-broker";

    record Event(String id, String warehouse, String priority) {}

    static void check(boolean flag, String message) {
        if (!flag) throw new AssertionError(message);
    }

    static void setup(String namesrv, String address, String cluster) throws Exception {
        var admin = new DefaultMQAdminExt();
        admin.setNamesrvAddr(namesrv);
        admin.setInstanceName("warehouse-priority-admin");
        admin.setVipChannelEnabled(false);
        try {
            admin.start();
            long deadline = System.nanoTime() + Duration.ofSeconds(12).toNanos();
            while (System.nanoTime() < deadline) {
                var info = admin.examineBrokerClusterInfo();
                if (info.getClusterAddrTable().containsKey(cluster)) {
                    check(info.getClusterAddrTable().get(cluster).equals(Set.of(BROKER)),
                          "unexpected cluster membership");
                    check(address.equals(info.getBrokerAddrTable().get(BROKER).getBrokerAddrs().get(0L)),
                          "unexpected broker address");
                    var topic = new TopicConfig(TOPIC);
                    topic.setReadQueueNums(1);
                    topic.setWriteQueueNums(1);
                    admin.createAndUpdateTopicConfig(address, topic);
                    return;
                }
                Thread.sleep(150);
            }
            throw new AssertionError("isolated broker did not register");
        } finally {
            admin.shutdown();
        }
    }

    static DefaultMQPushConsumer consumer(String ns, String group, boolean filtered,
                                           Set<String> received, CountDownLatch ready)
            throws Exception {
        var c = new DefaultMQPushConsumer(group);
        c.setNamesrvAddr(ns);
        c.setVipChannelEnabled(false);
        c.setConsumeFromWhere(ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET);
        c.setConsumeThreadMin(1);
        c.setConsumeThreadMax(1);
        if (filtered) c.subscribe(TOPIC, MessageSelector.bySql(EXPRESSION));
        else c.subscribe(TOPIC, "*");
        c.registerMessageListener((MessageListenerConcurrently) (messages, context) -> {
            for (var message : messages) {
                if (received.add(new String(message.getBody(), StandardCharsets.UTF_8))) ready.countDown();
            }
            return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
        });
        return c;
    }

    public static void main(String[] args) throws Exception {
        String ns = args[0];
        setup(ns, args[1], args[2]);
        var all = ConcurrentHashMap.<String>newKeySet();
        var urgent = ConcurrentHashMap.<String>newKeySet();
        var allReady = new CountDownLatch(5);
        var urgentReady = new CountDownLatch(2);
        var general = consumer(ns, "priority-all", false, all, allReady);
        var east = consumer(ns, "priority-east", true, urgent, urgentReady);
        var producer = new DefaultMQProducer("shipment-priority-producer");
        producer.setNamesrvAddr(ns);
        producer.setVipChannelEnabled(false);
        producer.setRetryTimesWhenSendFailed(0);
        try {
            general.start();
            east.start();
            producer.start();
            for (var event : new Event[]{
                new Event("E7", "east", "7"), new Event("E6", "east", "6"),
                new Event("W9", "west", "9"), new Event("ENO", "east", null),
                new Event("E10", "east", "10")
            }) {
                var m = new Message(TOPIC, "SHIPMENT_READY", event.id().getBytes(StandardCharsets.UTF_8));
                m.putUserProperty("warehouse", event.warehouse());
                if (event.priority() != null) m.putUserProperty("priority", event.priority());
                check(producer.send(m, 5_000).getSendStatus() == SendStatus.SEND_OK, "send failed");
            }
            check(allReady.await(18, TimeUnit.SECONDS) && urgentReady.await(8, TimeUnit.SECONDS),
                  "missing consumer input all=" + all + " urgent=" + urgent);
            check(all.equals(Set.of("E7", "E6", "W9", "ENO", "E10")), "all: " + all);
            // E10 was the last queued record; the filtered consumer has one thread and one queue.
            check(urgent.equals(Set.of("E7", "E10")), "matched wrong inputs: " + urgent);
            System.out.println("all=5, SQL92 east 7..10=[E7,E10]; low, west and missing priority excluded");
        } finally {
            producer.shutdown();
            east.shutdown();
            general.shutdown();
        }
    }
}
