import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import com.alibaba.fastjson2.JSON;
import com.alibaba.otter.canal.client.CanalMessageDeserializer;
import com.alibaba.otter.canal.protocol.CanalEntry.*;
import org.apache.rocketmq.client.consumer.*;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.message.MessageQueue;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

class ShipmentImages {
    static final String TOPIC = "lab_cdc_shipment_images";
    record Row(Map<String,String> before, Map<String,String> after) {}
    static void require(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }
    static Map<String,String> columns(List<Column> list) {
        var m = new LinkedHashMap<String,String>();
        for (var c : list) m.put(c.getName(), c.getIsNull() ? null : c.getValue());
        return m;
    }
    static Map<String,String> stringMap(Map<String,Object> input) {
        var m = new LinkedHashMap<String,String>();
        if (input != null) input.forEach((k,v) -> m.put(k, v == null ? null : v.toString()));
        return m;
    }
    static boolean stop(String type, Map<String,String> before, Map<String,String> after, Map<String,Row> updates) {
        if (type.equals("INSERT")) {
            require("99".equals(after.get("id")) && "99".equals(after.get("rev")), "unexpected insert " + after);
            return true;
        }
        require(type.equals("UPDATE"), "unexpected DML " + type);
        var rev = after.get("rev");
        require(rev != null && updates.putIfAbsent(rev, new Row(before, after)) == null, "missing or duplicate revision " + rev);
        System.out.println("Image rev=" + rev + " before/old=" + before + " after/data=" + after);
        return false;
    }
    static String shipmentEvent(Row row, boolean flat) {
        String id = (flat ? row.after : row.before).get("id");
        if (id == null || !row.before.containsKey("status_code")
                || !row.after.containsKey("status_code") || !row.after.containsKey("tracking_no"))
            return "HISTORY_INCOMPLETE";
        if (!"10".equals(row.before.get("status_code")) || !"20".equals(row.after.get("status_code")))
            return "NO_SHIPMENT_TRANSITION";
        String tracking = row.after.get("tracking_no");
        return tracking == null ? "TRACKING_REQUIRED" : id + ":" + row.after.get("rev") + ":" + tracking;
    }

    public static void main(String[] args) throws Exception {
        boolean flat = args[3].equals("--source-row-image-flat");
        var admin = new DefaultMQAdminExt();
        admin.setNamesrvAddr(args[0]);
        admin.start();
        try { admin.createAndUpdateTopicConfig("127.0.0.1:" + args[1], new TopicConfig(TOPIC, 1, 1, 6)); }
        finally { admin.shutdown(); }
        var reader = new DefaultMQPullConsumer("lab-cdc-image-observer");
        reader.setNamesrvAddr(args[0]);
        reader.start();
        try {
            MessageQueue queue = null;
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(17);
            while (queue == null && System.nanoTime() < until) {
                try {
                    var queues = reader.fetchSubscribeMessageQueues(TOPIC);
                    if (!queues.isEmpty()) {
                        require(queues.size() == 1 && queues.iterator().next().getQueueId() == 0, "need queue 0");
                        queue = queues.iterator().next();
                    }
                } catch (org.apache.rocketmq.client.exception.MQClientException notReady) {
                    if (System.nanoTime() >= until) throw notReady;
                }
                if (queue == null) Thread.sleep(120);
            }
            require(queue != null, "no broker route");
            Files.createFile(Path.of(args[2]));
            var rows = new LinkedHashMap<String,Row>();
            boolean done = false;
            long offset = 0;
            until = System.nanoTime() + TimeUnit.SECONDS.toNanos(38);
            while (!done && System.nanoTime() < until) {
                var result = reader.pull(queue, "*", offset, 32, 1200);
                if (result.getPullStatus() == PullStatus.NO_NEW_MSG) { Thread.sleep(100); continue; }
                require(result.getPullStatus() == PullStatus.FOUND, "unexpected pull result");
                for (var message : result.getMsgFoundList()) {
                    require(!done && message.getQueueOffset() == offset++, "gap or later message");
                    if (flat) {
                        var body = JSON.parseObject(new String(message.getBody(), StandardCharsets.UTF_8));
                        require("lab".equals(body.getString("database")) &&
                                "shipment_image".equals(body.getString("table")) &&
                                Boolean.FALSE.equals(body.getBoolean("isDdl")), "unexpected JSON envelope");
                        var data = body.getJSONArray("data");
                        var old = body.getJSONArray("old");
                        require(data != null && !data.isEmpty() && (old == null || old.size() == data.size()), "unexpected row pairing");
                        for (int i=0; i<data.size(); i++) {
                            require(!done, "row after marker");
                            done = stop(body.getString("type"), old == null ? Map.of() : stringMap(old.getJSONObject(i)),
                                        stringMap(data.getJSONObject(i)), rows);
                        }
                    } else {
                        for (var entry : CanalMessageDeserializer.deserializer(message.getBody()).getEntries()) {
                            if (entry.getEntryType() == EntryType.TRANSACTIONBEGIN || entry.getEntryType() == EntryType.TRANSACTIONEND) continue;
                            require(!done && entry.getEntryType() == EntryType.ROWDATA && "lab".equals(entry.getHeader().getSchemaName())
                                    && "shipment_image".equals(entry.getHeader().getTableName()), "unexpected Protobuf envelope");
                            var change = RowChange.parseFrom(entry.getStoreValue());
                            for (var row : change.getRowDatasList()) {
                                require(!done, "row after marker");
                                done = stop(change.getEventType().name(), columns(row.getBeforeColumnsList()),
                                            columns(row.getAfterColumnsList()), rows);
                            }
                        }
                    }
                }
                require(offset == result.getNextBeginOffset(), "unexpected next offset");
            }
            require(done && rows.keySet().equals(Set.of("2","3","4","12","13","14")), "wrong source coverage " + rows.keySet());
            Row minimal = rows.get("2"), clear = rows.get("3"), full = rows.get("12");
            require(!minimal.before.containsKey("status_code") && !minimal.after.containsKey("tracking_no"),
                    "MINIMAL fields unexpectedly complete");
            require(clear.after.containsKey("tracking_no") && clear.after.get("tracking_no") == null,
                    "explicit SQL NULL was not preserved");
            require(flat ? !minimal.before.containsKey("id") && !minimal.after.containsKey("id")
                            : "1".equals(minimal.before.get("id")) && !minimal.after.containsKey("id"),
                    "unexpected primary key availability");
            require(!flat || (full.before.keySet().equals(Set.of("status_code", "rev"))
                            && "881234".equals(rows.get("13").before.get("tracking_no"))),
                    "Flat old must not be mistaken for a complete before image");
            require("HISTORY_INCOMPLETE".equals(shipmentEvent(minimal, flat)), "accepted incomplete history");
            require("2:12:881234".equals(shipmentEvent(full, flat)), "wrong historical shipment");
            require((flat ? "HISTORY_INCOMPLETE" : "NO_SHIPMENT_TRANSITION").equals(shipmentEvent(rows.get("13"), flat)), "clear emitted the old shipment");
            System.out.println("Image " + (flat ? "FLAT" : "BINARY")
                    + " PASS: absent != NULL; historical event=2:12:881234; six updates and end marker");
        } finally { reader.shutdown(); }
    }
}
