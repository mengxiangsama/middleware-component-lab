import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import org.apache.rocketmq.client.consumer.DefaultMQPullConsumer;
import org.apache.rocketmq.client.consumer.DefaultMQPushConsumer;
import org.apache.rocketmq.client.consumer.PullStatus;
import org.apache.rocketmq.client.consumer.listener.ConsumeConcurrentlyStatus;
import org.apache.rocketmq.client.consumer.listener.MessageListenerConcurrently;
import org.apache.rocketmq.client.producer.DefaultMQProducer;
import org.apache.rocketmq.client.producer.SendStatus;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.consumer.ConsumeFromWhere;
import org.apache.rocketmq.common.message.Message;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

class SignupCoupons {
    static final String TOPIC = "lab_signup_coupon";
    static final String GROUP = "lab-signup-coupon-consumer";
    static final String DLQ = "%DLQ%" + GROUP;
    static final byte[] BAD_ID = """
            {"database":"lab","table":"signup_member","type":"INSERT","isDdl":false,
            "data":[{"member_id":"9007199254740994"},{"member_id":"9223372036854775808"}]}
            """.getBytes(StandardCharsets.UTF_8);
    static final List<Long> EXPECTED = List.of(9007199254740992L, 9007199254740993L);
    record Delivery(int reconsumed, List<Long> ids, int added, byte[] original) {}
    record Rejected(int reconsumed, String reason) {}
    static void check(boolean assertion, String why) {
        if (!assertion) throw new AssertionError(why);
    }

    static List<Long> decode(byte[] raw) {
        JSONObject event = JSON.parseObject(new String(raw, StandardCharsets.UTF_8));
        if (!"lab".equals(event.getString("database")) || !"signup_member".equals(event.getString("table"))
                || !"INSERT".equals(event.getString("type")) || !Boolean.FALSE.equals(event.getBoolean("isDdl"))) {
            throw new IllegalArgumentException("not a signup insert");
        }
        var data = event.getJSONArray("data");
        if (data == null || data.isEmpty()) throw new IllegalArgumentException("missing data");
        var ids = new ArrayList<Long>();
        for (int i = 0; i < data.size(); i++) {
            Object id = data.getJSONObject(i).get("member_id");
            if (!(id instanceof String value) || !value.matches("[1-9][0-9]{0,18}")) {
                throw new IllegalArgumentException("member_id is not positive decimal text");
            }
            ids.add(Long.parseLong(value));
        }
        return List.copyOf(ids);
    }

    static Connection connect() throws SQLException {
        var p = new Properties();
        p.setProperty("user","coupon_lab");
        p.setProperty("password",System.getenv("LAB_COUPON_PASSWORD"));
        p.setProperty("sslMode","VERIFY_CA");
        p.setProperty("fallbackToSystemTrustStore","false");
        p.setProperty("trustCertificateKeyStoreType","PKCS12");
        p.setProperty("trustCertificateKeyStoreUrl",System.getenv("LAB_COUPON_TRUST"));
        p.setProperty("trustCertificateKeyStorePassword",System.getenv("LAB_COUPON_TRUST_PASSWORD"));
        p.setProperty("connectTimeout","2500");
        p.setProperty("socketTimeout","4000");
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:"+System.getenv("LAB_MYSQL_PORT")+"/lab",p);
    }

    static int grant(long member) throws SQLException {
        // One autocommit INSERT is both coupon issuance and the business key.
        try (var c = connect(); var s = c.prepareStatement("INSERT INTO signup_coupon VALUES (7,?)")) {
            s.setLong(1,member);
            return s.executeUpdate();
        } catch (SQLIntegrityConstraintViolationException e) {
            if (e.getErrorCode()!=1062) throw e;
            return 0; // Only unique constraint in this schema: campaign plus member.
        }
    }

    static List<Long> granted() throws SQLException {
        var ids = new ArrayList<Long>();
        try (var c=connect(); var s=c.createStatement();
             var r=s.executeQuery("SELECT member_id FROM signup_coupon WHERE campaign_id=7 ORDER BY member_id")) {
            while(r.next()) ids.add(r.getLong(1));
        }
        return ids;
    }

    static <T> T get(BlockingQueue<Object> attempts, Class<T> expected) throws Exception {
        var item = attempts.poll(24,TimeUnit.SECONDS);
        if (item == null) throw new TimeoutException("no RocketMQ callback");
        if (item instanceof Throwable error) throw new Exception("unexpected callback failure",error);
        return expected.cast(item);
    }

    static void verifyDeadLetter(String names) throws Exception {
        var observer = new DefaultMQPullConsumer("lab-signup-dlq-observer");
        observer.setNamesrvAddr(names);
        observer.start();
        try {
            var queues = observer.fetchSubscribeMessageQueues(DLQ);
            check(queues.size()==1,"expected one fixture dead-letter queue");
            long deadline = System.nanoTime()+TimeUnit.SECONDS.toNanos(12);
            while (System.nanoTime()<deadline) {
                var data = observer.pull(queues.iterator().next(), "*", 0, 8, 1000);
                if (data.getPullStatus()==PullStatus.FOUND) {
                    var messages=data.getMsgFoundList();
                    check(messages.size()==1 && Arrays.equals(BAD_ID,messages.getFirst().getBody()),
                            "dead-letter payload must match the injected invalid message");
                    return;
                }
                Thread.sleep(100);
            }
            throw new AssertionError("invalid message never reached DLQ");
        } finally { observer.shutdown(); }
    }

    public static void main(String[] args) throws Exception {
        var admin = new DefaultMQAdminExt();
        admin.setNamesrvAddr(args[0]);
        admin.start();
        try {
            admin.createAndUpdateTopicConfig("127.0.0.1:"+args[1],new TopicConfig(TOPIC,1,1,6));
            // Enable explicit observation on the disposable broker only.
            admin.createAndUpdateTopicConfig("127.0.0.1:"+args[1],new TopicConfig(DLQ,1,1,6));
        } finally { admin.shutdown(); }

        var attempts = new LinkedBlockingQueue<Object>();
        var inject = new java.util.concurrent.atomic.AtomicBoolean(true);
        var consumer = new DefaultMQPushConsumer(GROUP);
        consumer.setNamesrvAddr(args[0]);
        consumer.setConsumeFromWhere(ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET);
        consumer.setConsumeThreadMin(1); consumer.setConsumeThreadMax(1);
        consumer.setConsumeMessageBatchMaxSize(1);
        consumer.setMaxReconsumeTimes(1);
        consumer.subscribe(TOPIC,"*");
        consumer.registerMessageListener((MessageListenerConcurrently)(messages, ctx) -> {
            try {
                check(messages.size()==1,"expected one Broker message in callback");
                var message=messages.getFirst();
                byte[] body=message.getBody().clone();
                List<Long> ids;
                try {
                    ids=decode(body);
                } catch (IllegalArgumentException invalid) {
                    var reason = invalid instanceof NumberFormatException ? "ID_OUT_OF_RANGE" : "INVALID_ENVELOPE";
                    attempts.add(new Rejected(message.getReconsumeTimes(),reason));
                    ctx.setDelayLevelWhenNextConsume(1);
                    return ConsumeConcurrentlyStatus.RECONSUME_LATER;
                }
                check(ids.equals(EXPECTED),"actual DATA shape differs from two expected exact rows: "+ids);
                int added=0;
                for (long id: ids) {
                    added+=grant(id);
                    if (inject.compareAndSet(true,false)) {
                        check(added==1 && granted().equals(List.of(EXPECTED.getFirst())),
                              "first grant must be durable, second not issued");
                        attempts.add(new Delivery(message.getReconsumeTimes(),ids,added,body));
                        ctx.setDelayLevelWhenNextConsume(1);
                        return ConsumeConcurrentlyStatus.RECONSUME_LATER;
                    }
                }
                attempts.add(new Delivery(message.getReconsumeTimes(),ids,added,body));
                return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
            } catch (Exception | AssertionError failure) {
                attempts.add(failure);
                return ConsumeConcurrentlyStatus.RECONSUME_LATER;
            }
        });
        var producer = new DefaultMQProducer("lab-signup-explicit-replay");
        producer.setNamesrvAddr(args[0]);
        consumer.start();
        try {
            producer.start();
            Files.createFile(Path.of(args[2]));
            var first=get(attempts,Delivery.class);
            check(first.reconsumed()==0 && first.added()==1,"first callback outcomes");
            var retry=get(attempts,Delivery.class);
            check(retry.reconsumed()==1 && retry.added()==1
                    && Arrays.equals(first.original(),retry.original()) && granted().equals(EXPECTED),
                    "expected broker retry of the same body and two durable grants");
            check(producer.send(new Message(TOPIC,first.original())).getSendStatus()==SendStatus.SEND_OK,
                    "intentional replay failed");
            var replay=get(attempts,Delivery.class);
            check(replay.reconsumed()==0 && replay.added()==0 && granted().equals(EXPECTED),
                    "explicit replay must add zero");
            System.out.println("Coupon one real Canal INSERT data rows: "+first.ids());
            System.out.println("Coupon first commits 1 and requests retry; Broker reconsumeTimes=1 adds 1; new delivery adds 0");
            check(producer.send(new Message(TOPIC,BAD_ID)).getSendStatus()==SendStatus.SEND_OK,
                    "synthetic invalid message send failed");
            check(get(attempts,Rejected.class).equals(new Rejected(0,"ID_OUT_OF_RANGE")),
                    "initial invalid packet not rejected");
            check(get(attempts,Rejected.class).equals(new Rejected(1,"ID_OUT_OF_RANGE")),
                    "invalid packet retry not rejected");
            verifyDeadLetter(args[0]);
            check(granted().equals(EXPECTED),"invalid message must not grant even its well-formed first row");
            System.out.println("Coupon invalid ID in second row: attempts 0/1; identical DLQ body; adds 0");
        } finally {
            producer.shutdown();
            consumer.shutdown();
        }
    }
}
