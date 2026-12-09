import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.TimeUnit;

import com.alibaba.fastjson2.JSON;
import com.alibaba.fastjson2.JSONObject;
import org.apache.rocketmq.client.consumer.DefaultMQPullConsumer;
import org.apache.rocketmq.client.consumer.PullStatus;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.message.MessageQueue;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

/** Inspect the real Broker's single queues, from offset zero through a committed end marker. */
class FlatRoutes {
    static final String SHIP = "lab_cdc_shipping", STOCK = "lab_cdc_stock", FALLBACK = "lab_cdc_default";
    static final List<String> TOPICS = List.of(SHIP, STOCK, FALLBACK);
    record Row(String table, String id, int units) {}

    static void require(boolean value, String why) {
        if (!value) throw new AssertionError(why);
    }

    public static void main(String[] args) throws Exception {
        String names = args[0];
        boolean broadFirst = args[3].equals("--source-routing-broad");
        var admin = new DefaultMQAdminExt();
        admin.setNamesrvAddr(names);
        admin.start();
        try {
            for (var topic : TOPICS)
                admin.createAndUpdateTopicConfig("127.0.0.1:" + args[1], new TopicConfig(topic, 1, 1, 6));
        } finally {
            admin.shutdown();
        }
        var reader = new DefaultMQPullConsumer("lab-cdc-flat-route-observer");
        reader.setNamesrvAddr(names);
        reader.start();
        try {
            var queues = new LinkedHashMap<String, MessageQueue>();
            long readyDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(17);
            while (queues.size() < TOPICS.size()) {
                for (var topic : TOPICS) {
                    if (queues.containsKey(topic)) continue;
                    try {
                        var found = reader.fetchSubscribeMessageQueues(topic);
                        if (found.isEmpty()) continue;
                        var q = found.iterator().next();
                        require(found.size() == 1 && q.getQueueId() == 0, "expected single queue 0");
                        queues.put(topic, q);
                    } catch (org.apache.rocketmq.client.exception.MQClientException notReady) {
                        if (System.nanoTime() >= readyDeadline) throw notReady;
                    }
                }
                require(System.nanoTime() < readyDeadline, "Topic routes unavailable");
                if (queues.size() < TOPICS.size()) Thread.sleep(120);
            }
            Files.createFile(Path.of(args[2]));
            Map<String, Map<String, Row>> expected = Map.of(
                SHIP, broadFirst ? Map.of() : Map.of("S-100", new Row("shipment_outbox", "S-100", 3)),
                STOCK, broadFirst
                    ? Map.of("S-100", new Row("shipment_outbox", "S-100", 3),
                             "I-100", new Row("stock_change", "I-100", 4))
                    : Map.of("I-100", new Row("stock_change", "I-100", 4)),
                FALLBACK, Map.of("A-100", new Row("route_audit", "A-100", 5)));
            var markerTable = Map.of(SHIP, "shipment_probe", STOCK, "stock_change", FALLBACK, "route_audit");
            var rows = new LinkedHashMap<String, Map<String, Row>>();
            var done = new HashSet<String>();
            var offsets = new HashMap<String, Long>();
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(36);
            while (done.size() < TOPICS.size() && System.nanoTime() < deadline) {
                for (var entry : queues.entrySet()) {
                    String topic = entry.getKey();
                    if (done.contains(topic)) continue;
                    long offset = offsets.getOrDefault(topic, 0L);
                    var result = reader.pull(entry.getValue(), "*", offset, 32, 1200);
                    if (result.getPullStatus() == PullStatus.NO_NEW_MSG) continue;
                    require(result.getPullStatus() == PullStatus.FOUND, "pull " + topic + ": " + result);
                    long next = offset;
                    for (var message : result.getMsgFoundList()) {
                        require(!done.contains(topic) && message.getQueueOffset() == next++,
                                "gap or unexpected row after the end marker in " + topic);
                        JSONObject body = JSON.parseObject(new String(message.getBody(), StandardCharsets.UTF_8));
                        require("lab".equals(body.getString("database")) && "INSERT".equals(body.getString("type"))
                                && Boolean.FALSE.equals(body.getBoolean("isDdl")), "unexpected Canal envelope");
                        var table = body.getString("table");
                        var payload = body.getJSONArray("data");
                        require(payload != null && !payload.isEmpty(), "missing Canal row data");
                        for (int i = 0; i < payload.size(); i++) {
                            var data = payload.getJSONObject(i);
                            String id = data.getString("event_id");
                            int units = data.getIntValue("units");
                            if (id.equals("END-" + topic)) {
                                require(i == payload.size() - 1 && units == 0 && markerTable.get(topic).equals(table),
                                        "wrong marker row in " + topic);
                                done.add(topic);
                            } else {
                                var row = new Row(table, id, units);
                                require(Objects.equals(expected.get(topic).get(id), row),
                                        "unexpected " + topic + " row " + row);
                                require(rows.computeIfAbsent(topic, t -> new TreeMap<>()).putIfAbsent(id, row) == null,
                                        "duplicate business ID " + id);
                            }
                        }
                    }
                    require(result.getNextBeginOffset() == next, "unexpected next offset for " + topic);
                    offsets.put(topic, next);
                }
                if (done.size() < TOPICS.size()) Thread.sleep(100);
            }
            require(done.size() == TOPICS.size(), "missing end markers: " + done + "; rows: " + rows);
            for (var topic : TOPICS) {
                var actual = rows.getOrDefault(topic, Map.of());
                require(expected.get(topic).equals(actual), "wrong full inventory before marker: " + topic + ": " + actual);
                System.out.println("Routing " + topic + " => " + actual.values() + "; end offset " + (offsets.get(topic)-1));
            }
            System.out.println("Routing PASS: " + (broadFirst ? "broad-first rule shadows shipping" : "specific rules and default")
                               + "; all three source markers seen; excluded/rolled-back rows unseen");
        } finally {
            reader.shutdown();
        }
    }
}
