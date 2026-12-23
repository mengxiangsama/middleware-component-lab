import com.alibaba.otter.canal.client.CanalConnector;
import com.alibaba.otter.canal.client.CanalConnectors;
import com.alibaba.otter.canal.protocol.CanalEntry.*;
import com.alibaba.otter.canal.protocol.Message;
import java.net.InetSocketAddress;
import java.util.*;
import java.util.concurrent.TimeUnit;

public class InspectShipment {
    static Map<String,String> columns(List<Column> list) {
        Map<String,String> map = new LinkedHashMap<>();
        for (Column c : list) {
            if (map.containsKey(c.getName())) throw new IllegalStateException("duplicate column " + c.getName());
            map.put(c.getName(), c.getIsNull() ? null : c.getValue());
        }
        return map;
    }

    record Change(Map<String,String> before, Map<String,String> after) {}

    static void expect(boolean ok, String failure) {
        if (!ok) throw new IllegalStateException(failure);
    }

    static String event(Change c) {
        if (!c.before.containsKey("status_code") || !c.after.containsKey("status_code")
                || !c.after.containsKey("tracking_no")) return "INCOMPLETE";
        if (!"10".equals(c.before.get("status_code")) || !"20".equals(c.after.get("status_code"))) return "NO_EVENT";
        if (c.after.get("tracking_no") == null) return "TRACKING_REQUIRED";
        return c.before.get("id") + ":" + c.after.get("rev") + ":" + c.after.get("tracking_no");
    }

    public static void main(String[] args) throws Exception {
        var connector = CanalConnectors.newSingleConnector(
            new InetSocketAddress("127.0.0.1", Integer.parseInt(args[0])), "example", "", "");
        Map<String,Change> changes = new LinkedHashMap<>();
        connector.connect();
        try {
            connector.subscribe("lab_shipping[.]shipment");
            connector.rollback();
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(35);
            while (changes.size() < 6 && System.nanoTime() < until) {
                Message batch = connector.getWithoutAck(100, 1L, TimeUnit.SECONDS);
                if (batch.getId() == -1) continue;
                for (Entry e : batch.getEntries()) {
                    if (e.getEntryType() != EntryType.ROWDATA) continue;
                    if (!"lab_shipping".equals(e.getHeader().getSchemaName()) || !"shipment".equals(e.getHeader().getTableName())) continue;
                    RowChange change = RowChange.parseFrom(e.getStoreValue());
                    if (change.getEventType() != EventType.UPDATE) continue;
                    for (RowData row : change.getRowDatasList()) {
                        var before = columns(row.getBeforeColumnsList());
                        var after = columns(row.getAfterColumnsList());
                        String key = before.get("id") + ":" + after.get("rev");
                        expect(changes.putIfAbsent(key, new Change(before, after)) == null, "duplicate " + key);
                        System.out.println(key + " before=" + before + " after=" + after);
                    }
                }
                // Capture-only connection, not a production business acknowledgement.
                connector.ack(batch.getId());
            }
        } finally {
            connector.disconnect();
        }
        expect(changes.keySet().equals(Set.of("1:2", "1:3", "1:4", "2:2", "2:3", "2:4")), "wrong revision set: " + changes.keySet());
        Change min = changes.get("1:2");
        Change clear = changes.get("1:3");
        expect(!min.before.containsKey("status_code") && !min.after.containsKey("tracking_no"), "MINIMAL must preserve omission");
        expect(clear.after.containsKey("tracking_no") && clear.after.get("tracking_no") == null, "clear must preserve explicit NULL");
        expect(event(min).equals("INCOMPLETE"), "MINIMAL must not construct a snapshot");
        expect(event(changes.get("2:2")).equals("2:2:881234"), "FULL should construct the historical event");
        expect(event(changes.get("2:3")).equals("NO_EVENT"), "clear must not reissue the original shipment");
        System.out.println("PASS: Canal TCP omitted != SQL NULL; historical event=2:2:881234; six committed updates only");
    }
}
