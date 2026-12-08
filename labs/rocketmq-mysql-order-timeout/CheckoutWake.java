import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import org.apache.rocketmq.client.consumer.DefaultMQPushConsumer;
import org.apache.rocketmq.client.consumer.listener.ConsumeConcurrentlyStatus;
import org.apache.rocketmq.client.consumer.listener.MessageListenerConcurrently;
import org.apache.rocketmq.client.producer.DefaultMQProducer;
import org.apache.rocketmq.client.producer.SendStatus;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.consumer.ConsumeFromWhere;
import org.apache.rocketmq.common.message.Message;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

public class CheckoutWake {
    // This bridge never decides order state; it reports success only after the business endpoint replies.
    static int post(HttpClient http, String base, String path, String body) throws Exception {
        var request=HttpRequest.newBuilder(URI.create(base+path)).timeout(Duration.ofSeconds(3))
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
        return http.send(request,HttpResponse.BodyHandlers.discarding()).statusCode();
    }

    public static void main(String[] args) throws Exception {
        String namesrv=args[0], broker=args[1], api=args[2];
        String topic="lab_order_expiry";
        var admin=new DefaultMQAdminExt();
        admin.setNamesrvAddr(namesrv); admin.start();
        try {
            TopicConfig config=new TopicConfig(topic,1,1,6);
            config.setAttributes(Map.of("+message.type","DELAY"));
            admin.createAndUpdateTopicConfig(broker,config);
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(12);
            while (true) {
                try {
                    if (!admin.examineTopicRouteInfo(topic).getQueueDatas().isEmpty()) break;
                } catch (Exception routeNotReady) {
                    if (System.nanoTime()>deadline) throw routeNotReady;
                }
                if (System.nanoTime()>deadline) throw new IllegalStateException("delay topic not routable");
                Thread.sleep(180);
            }
        } finally { admin.shutdown(); }
        var http=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
        var consumer=new DefaultMQPushConsumer("lab-order-expiry-consumer");
        consumer.setNamesrvAddr(namesrv);
        consumer.setConsumeFromWhere(ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET);
        consumer.setConsumeThreadMin(1); consumer.setConsumeThreadMax(2);
        consumer.setConsumeMessageBatchMaxSize(1);
        consumer.setMaxReconsumeTimes(3);
        consumer.subscribe(topic,"*");
        var completed=new CountDownLatch(5); // 11 twice; 12, 14, 15 once successfully.
        consumer.registerMessageListener((MessageListenerConcurrently)(messages,context)-> {
            try {
                for (var message:messages) {
                    String id=new String(message.getBody(),StandardCharsets.UTF_8);
                    int rc=post(http,api,"/order/"+id,Integer.toString(message.getReconsumeTimes()));
                    if (rc!=200) {
                        context.setDelayLevelWhenNextConsume(1);
                        return ConsumeConcurrentlyStatus.RECONSUME_LATER;
                    }
                    completed.countDown();
                }
                return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
            } catch (Exception retry) {
                context.setDelayLevelWhenNextConsume(1);
                return ConsumeConcurrentlyStatus.RECONSUME_LATER;
            }
        });
        var producer=new DefaultMQProducer("lab-order-expiry-producer");
        producer.setNamesrvAddr(namesrv); producer.setVipChannelEnabled(false);
        consumer.start();
        try {
            producer.start();
            long due=((System.currentTimeMillis()+5500)/1000)*1000;
            if(post(http,api,"/prepare",Long.toString(due))!=200)
                throw new IllegalStateException("local business fixture not ready");
            for (String id:List.of("11","11","12","14","15")) {
                var message=new Message(topic,id.getBytes(StandardCharsets.UTF_8));
                message.setDeliverTimeMs(due);
                if(producer.send(message,4000).getSendStatus()!=SendStatus.SEND_OK)
                    throw new IllegalStateException("local Broker rejected the schedule");
            }
            System.out.println("sent five delayed messages; order 13 deliberately has no message");
            if(!completed.await(27,TimeUnit.SECONDS)) throw new IllegalStateException("missing confirmed delivery");
        } finally { producer.shutdown(); consumer.shutdown(); }
    }
}
