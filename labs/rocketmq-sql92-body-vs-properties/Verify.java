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
    static final String TOPIC = "canal-style-body-metadata";
    static final String EXPRESSION = "warehouse = 'east' AND priority BETWEEN 7 AND 10";
    static final String BROKER = "warehouse-lab-broker";


    record Event(String id, String bodyWarehouse, String bodyPriority,
                 String propertyWarehouse, String propertyPriority) {
        String body() {
            return """
                {"database":"demo","table":"shipment","type":"INSERT","data":[{"shipment_id":"%s","warehouse":"%s","priority":"%s"}]}
                """.formatted(id,bodyWarehouse,bodyPriority).strip();
        }
    }
    record Seen(String body, String warehouse, String priority) {}


    static void check(boolean flag, String message) {
        if (!flag) throw new AssertionError(message);
    }

    static void setup(String namesrv, String address, String cluster) throws Exception {
        var admin = new DefaultMQAdminExt();
        admin.setNamesrvAddr(namesrv);
        admin.setInstanceName("canal-style-filter-admin");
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
                                           Map<String,Seen> received, CountDownLatch ready)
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
                var row=new Seen(new String(message.getBody(),StandardCharsets.UTF_8),
                                 message.getUserProperty("warehouse"),message.getUserProperty("priority"));
                if (received.putIfAbsent(message.getKeys(), row)==null) ready.countDown();
            }
            return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
        });
        return c;
    }

    public static void main(String[] args) throws Exception {
        String ns = args[0];
        setup(ns, args[1], args[2]);
        var all=new ConcurrentHashMap<String,Seen>();
        var filtered=new ConcurrentHashMap<String,Seen>();
        var allReady=new CountDownLatch(4);
        var selectedReady=new CountDownLatch(2);
        var general=consumer(ns,"canal-body-all",false,all,allReady);
        var east=consumer(ns,"canal-body-filtered",true,filtered,selectedReady);
        var producer=new DefaultMQProducer("canal-body-producer");
        producer.setNamesrvAddr(ns);
        producer.setVipChannelEnabled(false);
        producer.setRetryTimesWhenSendFailed(0);
        var source=new Event[]{
            new Event("A","east","7",null,null),             // body only
            new Event("B","east","7","east","7"),           // matching body and properties
            new Event("C","east","7","west","9"),           // body matches, properties don't
            new Event("D","west","9","east","9")            // body clashes, properties match
        };
        try {
            general.start();
            east.start();
            producer.start();
            for(var event:source) {
                var m=new Message(TOPIC,"canal",event.body().getBytes(StandardCharsets.UTF_8));
                m.setKeys(event.id());
                if(event.propertyWarehouse()!=null) {
                    m.putUserProperty("warehouse",event.propertyWarehouse());
                    m.putUserProperty("priority",event.propertyPriority());
                }
                check(producer.send(m,5_000).getSendStatus()==SendStatus.SEND_OK,"send failed");
            }
            check(allReady.await(18,TimeUnit.SECONDS) && selectedReady.await(8,TimeUnit.SECONDS),
                  "missing consumer input all="+all+" filtered="+filtered);
            check(all.keySet().equals(Set.of("A","B","C","D")),"unexpected all group "+all);
            for(var event:source)
                check(new Seen(event.body(),event.propertyWarehouse(),event.propertyPriority()).equals(all.get(event.id())),
                    "unrestricted group did not preserve the body/properties of "+event.id());
            // D was the last record in the single queue; compare exact records received by both groups.
            check(filtered.equals(Map.of("B",all.get("B"),"D",all.get("D"))),"unexpected filtered group "+filtered);
            System.out.println("all=[A,B,C,D]; SQL92=[B,D]; body-only and body/property mismatch verified");
        } finally {
            producer.shutdown();
            east.shutdown();
            general.shutdown();
        }
    }
}
