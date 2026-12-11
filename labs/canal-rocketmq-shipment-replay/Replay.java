import java.nio.file.Path;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;

import com.alibaba.otter.canal.client.CanalMessageDeserializer;
import com.alibaba.otter.canal.connector.core.util.CanalMessageSerializerUtil;
import com.alibaba.otter.canal.protocol.CanalEntry;
import com.alibaba.otter.canal.protocol.CanalEntry.*;
import com.alibaba.otter.canal.protocol.Message;
import org.apache.rocketmq.client.consumer.DefaultMQPushConsumer;
import org.apache.rocketmq.client.consumer.listener.ConsumeConcurrentlyStatus;
import org.apache.rocketmq.client.consumer.listener.MessageListenerConcurrently;
import org.apache.rocketmq.client.producer.DefaultMQProducer;
import org.apache.rocketmq.client.producer.SendStatus;
import org.apache.rocketmq.common.TopicConfig;
import org.apache.rocketmq.common.consumer.ConsumeFromWhere;
import org.apache.rocketmq.tools.admin.DefaultMQAdminExt;

class Replay {
    record Row(String id, int units) {}
    record State(int rows, int units) {}
    static final State EMPTY = new State(0,0), DONE = new State(2,7);
    static final String TOPIC = "lab_canal_shipment_replay";

    static void verify(boolean yes, String message) {
        if (!yes) throw new AssertionError(message);
    }

    static Column col(String name, String value) {
        return Column.newBuilder().setName(name).setValue(value).build();
    }

    static byte[] make(long envelope, Row... rows) {
        var change = RowChange.newBuilder().setEventType(EventType.INSERT);
        for (Row row : rows) {
            change.addRowDatas(RowData.newBuilder()
                .addAfterColumns(col("event_id", row.id()))
                .addAfterColumns(col("units", Integer.toString(row.units()))));
        }
        var header = Header.newBuilder().setLogfileName("binlog.000009").setLogfileOffset(145)
            .setSchemaName("lab").setTableName("shipment_outbox").setEventType(EventType.INSERT);
        var entry = Entry.newBuilder().setHeader(header).setEntryType(EntryType.ROWDATA)
            .setStoreValue(change.build().toByteString()).build();
        return CanalMessageSerializerUtil.serializer(new Message(envelope, List.of(entry)), true);
    }

    static List<Row> decode(byte[] bytes) throws Exception {
        var batch = CanalMessageDeserializer.deserializer(bytes);
        var rows = new ArrayList<Row>();
        for (CanalEntry.Entry entry : batch.getEntries()) {
            if (entry.getEntryType()==EntryType.TRANSACTIONBEGIN || entry.getEntryType()==EntryType.TRANSACTIONEND)
                continue;
            var header = entry.getHeader();
            if (entry.getEntryType() != EntryType.ROWDATA || !header.getSchemaName().equals("lab")
                    || !header.getTableName().equals("shipment_outbox"))
                throw new IllegalArgumentException("unexpected table or entry type");
            var change = RowChange.parseFrom(entry.getStoreValue());
            if (change.getEventType() != EventType.INSERT || change.getIsDdl())
                throw new IllegalArgumentException("expected immutable Outbox inserts");
            for (RowData row : change.getRowDatasList()) {
                Map<String,String> values = new HashMap<>();
                for (Column column : row.getAfterColumnsList()) {
                    if (column.getIsNull() || values.putIfAbsent(column.getName(), column.getValue()) != null)
                        throw new IllegalArgumentException("bad column " + column.getName());
                }
                String id = values.get("event_id");
                int units = Integer.parseInt(values.getOrDefault("units","0"));
                if (id == null || id.isBlank() || units <= 0) throw new IllegalArgumentException("bad event");
                rows.add(new Row(id,units));
            }
        }
        if (rows.isEmpty()) throw new IllegalArgumentException("no rows");
        return List.copyOf(rows);
    }

    static final class Injected extends SQLException {}
    static final class ConflictingEvent extends SQLException {}

    static int apply(String db, List<Row> events, boolean failAfterFirst) throws SQLException {
        try (var conn=DriverManager.getConnection(db)) {
            conn.setAutoCommit(false);
            int saved=0;
            try (var insert=conn.prepareStatement(
                        "INSERT INTO inbox(event_id,units) VALUES (?,?) ON CONFLICT(event_id) DO NOTHING");
                 var read=conn.prepareStatement("SELECT units FROM inbox WHERE event_id=?");
                 var add=conn.prepareStatement("UPDATE shipped SET total=total+? WHERE id=1")) {
                for (Row event : events) {
                    insert.setString(1,event.id()); insert.setInt(2,event.units());
                    if (insert.executeUpdate()==1) {
                        add.setInt(1,event.units());
                        verify(add.executeUpdate()==1,"missing business counter");
                        saved++;
                    } else {
                        read.setString(1,event.id());
                        try (var prior=read.executeQuery()) {
                            if (!prior.next() || prior.getInt(1)!=event.units()) throw new ConflictingEvent();
                        }
                    }
                    if (failAfterFirst) throw new Injected();
                }
                conn.commit();
            } catch (SQLException | RuntimeException | AssertionError error) {
                try { conn.rollback(); } catch (SQLException suppressed) { error.addSuppressed(suppressed); }
                throw error;
            }
            return saved;
        }
    }

    static State actual(String db) throws SQLException {
        try (var conn=DriverManager.getConnection(db); var stmt=conn.createStatement();
             var row=stmt.executeQuery("SELECT (SELECT COUNT(*) FROM inbox),total FROM shipped WHERE id=1")) {
            verify(row.next(),"missing business row");
            return new State(row.getInt(1),row.getInt(2));
        }
    }

    static void route(String names,int brokerPort) throws Exception {
        var admin=new DefaultMQAdminExt();
        admin.setNamesrvAddr(names); admin.start();
        try {
            admin.createAndUpdateTopicConfig("127.0.0.1:"+brokerPort,new TopicConfig(TOPIC,1,1,6));
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(14);
            while (true) {
                try {
                    if (!admin.examineTopicRouteInfo(TOPIC).getQueueDatas().isEmpty()) break;
                } catch (Exception notReady) {
                    if (System.nanoTime()>=deadline) throw notReady;
                }
                verify(System.nanoTime()<deadline,"topic route not visible");
                Thread.sleep(180);
            }
        } finally { admin.shutdown(); }
    }

    static void initDb(String db) throws SQLException {
        try (var conn=DriverManager.getConnection(db); var stmt=conn.createStatement()) {
            stmt.execute("CREATE TABLE inbox(event_id TEXT PRIMARY KEY NOT NULL, units INTEGER NOT NULL CHECK(units>0))");
            stmt.execute("CREATE TABLE shipped(id INTEGER PRIMARY KEY, total INTEGER NOT NULL)");
            stmt.execute("INSERT INTO shipped VALUES (1,0)");
            try (var v=stmt.executeQuery("SELECT sqlite_version()")) {
                verify(v.next(),"missing version");
                System.out.println("SQLite JDBC runtime version "+v.getString(1));
            }
        }
    }

    static void sourceCapture(String names, int port, String db, Path readyFile, String mode) throws Exception {
        boolean unflushed = "--source-unflushed".equals(mode);
        boolean restart = !"--source".equals(mode);
        boolean emptyMeta = "--source-empty-meta".equals(mode);
        boolean restoreMeta = "--source-restore-meta".equals(mode);
        String replayId = restoreMeta ? "RESTART-ONLINE" : "RESTART-UNFLUSHED";
        var sawCombined = new java.util.concurrent.atomic.AtomicBoolean();
        var finish = new CompletableFuture<Void>();
        var expected = new TreeMap<>(Map.of("COMMITTED-A",3,"COMMITTED-B",4,"AFTER-MARK",5));
        if (restart) {
            if (!emptyMeta) expected.put("RESTART-OFFLINE",6);
            expected.put("RESTART-ONLINE",8);
        }
        if (unflushed) expected.put(replayId,7);
        if (restoreMeta) expected.put("RESTORE-MARK",9);
        String endId = restoreMeta ? "RESTORE-MARK" : restart ? "RESTART-ONLINE" : "AFTER-MARK";
        var expectedCounts = new TreeMap<String,Integer>();
        expected.keySet().forEach(id -> expectedCounts.put(id,id.equals(replayId) ? 2 : 1));
        int expectedTotal = expected.values().stream().mapToInt(Integer::intValue).sum();
        var sightings = new TreeMap<String,Integer>();
        record Delivery(String binlog, long queueOffset) {}
        var resends = new ArrayList<Delivery>();
        var reader = new DefaultMQPushConsumer("lab-actual-canal-source-sink");
        reader.setNamesrvAddr(names);
        reader.setConsumeFromWhere(ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET);
        reader.setConsumeThreadMin(1); reader.setConsumeThreadMax(1);
        reader.setConsumeMessageBatchMaxSize(1);
        reader.setMaxReconsumeTimes(3);
        reader.subscribe(TOPIC,"*");
        reader.registerMessageListener((MessageListenerConcurrently)(messages,context) -> {
            try {
                verify(messages.size()==1,"consumer expects one Broker message per callback");
                var msg=messages.getFirst();
                verify(msg.getQueueId()==0,"expected explicitly configured queue 0");
                var entries=CanalMessageDeserializer.deserializer(msg.getBody()).getEntries();
                for (var en:entries) {
                    if (en.getEntryType()==EntryType.TRANSACTIONBEGIN || en.getEntryType()==EntryType.TRANSACTIONEND) continue;
                    verify(en.hasHeader() && en.getHeader().getLogfileName().startsWith("binlog."),
                           "expected real MySQL binlog header");
                    if (en.getEntryType()!=EntryType.ROWDATA) throw new AssertionError("expected the DML-only lab topic");
                    var data=RowChange.parseFrom(en.getStoreValue());
                    var mapped=data.getRowDatasList().stream().map(v -> v.getAfterColumnsList().stream()
                                     .filter(c -> c.getName().equals("event_id")).findFirst().orElseThrow().getValue()).toList();
                    if ((unflushed || restoreMeta) && mapped.contains(replayId)) {
                        verify(mapped.equals(List.of(replayId)) && msg.getReconsumeTimes()==0,
                               "expected original Broker delivery, not a consume retry");
                        resends.add(new Delivery(en.getHeader().getLogfileName()+":"+
                                                 en.getHeader().getLogfileOffset(),msg.getQueueOffset()));
                    }
                    if (mapped.contains("COMMITTED-A")) {
                        verify(mapped.equals(List.of("COMMITTED-A","COMMITTED-B")),"expected one Entry for both rows");
                        System.out.println("Source entry "+en.getHeader().getLogfileName()+":"+
                                           en.getHeader().getLogfileOffset()+" contains "+mapped);
                        sawCombined.set(true);
                    }
                }
                if (entries.stream().noneMatch(en -> en.getEntryType()==EntryType.ROWDATA))
                    return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
                var rows=decode(msg.getBody());
                for (var row:rows) {
                    verify(Objects.equals(expected.get(row.id()), row.units()),"unexpected source row "+row);
                    sightings.merge(row.id(),1,Integer::sum);
                }
                int added=apply(db,rows,false);
                if ((unflushed || restoreMeta) && rows.contains(new Row(replayId,expected.get(replayId)))) {
                    int attempts=sightings.get(replayId);
                    verify(attempts<=2 && added==rows.size()-(attempts==2 ? 1 : 0),
                           "replayed event modified the durable business result");
                }
                if (rows.contains(new Row(endId,expected.get(endId)))) {
                    verify(sawCombined.get() && actual(db).equals(new State(expected.size(),expectedTotal)),
                           "end marker failed to prove expected rows");
                    if (restart) {
                        verify(sightings.equals(expectedCounts),
                               "unexpected delivery counts through final marker: "+sightings);
                        if (unflushed || restoreMeta) {
                            verify(resends.size()==2 && resends.getFirst().binlog().equals(resends.getLast().binlog())
                                   && resends.getFirst().queueOffset()<resends.getLast().queueOffset(),
                                   "expected source replay into two distinct Broker messages: "+resends);
                            System.out.println("Source replay proved: "+resends+"; reconsumeTimes 0/0, second adds 0 for "+replayId);
                        }
                        System.out.println("Source raw row sightings through final marker: "+sightings);
                    }
                    finish.complete(null);
                }
                return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
            } catch (Exception | AssertionError e) {
                finish.completeExceptionally(e);
                return ConsumeConcurrentlyStatus.RECONSUME_LATER;
            }
        });
        route(names,port);
        reader.start();
        try {
            java.nio.file.Files.writeString(readyFile,"ready");
            finish.get(restoreMeta ? 175 : unflushed ? 145 : restart ? 110 : 70,TimeUnit.SECONDS);
        } finally { reader.shutdown(); }
        try (var c=DriverManager.getConnection(db); var s=c.createStatement();
             var r=s.executeQuery("SELECT event_id,units FROM inbox ORDER BY event_id")) {
            var durable=new TreeMap<String,Integer>();
            while (r.next()) durable.put(r.getString(1),r.getInt(2));
            verify(durable.equals(expected),"unexpected durable rows "+durable);
            System.out.println("Source stage PASS: "+durable+", durable total "+expectedTotal+
                               "; rolled-back 99 absent through end marker");
        }
    }


    public static void main(String[] args) throws Exception {
        String names=args[0], db="jdbc:sqlite:"+Path.of(args[2]);
        initDb(db);
        if (args.length>=4) {
            sourceCapture(names,Integer.parseInt(args[1]),db,Path.of(args[3]),args.length==4 ? "--source" : args[4]);
            return;
        }
        byte[] first=make(41,new Row("SHIP-A",3),new Row("SHIP-B",4));
        byte[] republished=make(99,new Row("SHIP-A",3),new Row("SHIP-B",4));
        var packet=CanalMessageDeserializer.deserializer(first);
        verify(packet.getEntries().size()==1 && decode(first).size()==2,"must be two rows in one entry");
        verify(packet.getId()==0 && CanalMessageDeserializer.deserializer(republished).getId()==0
               && Arrays.equals(first,republished),"expected this serializer not to preserve the batch ID");
        System.out.println("Canal 1.1.8 codec: one entry at binlog.000009:145, two rows 3+4; source batch 41/99 decoded as 0/0");
        route(names,Integer.parseInt(args[1]));
        var firstDone=new CompletableFuture<Void>();
        var secondDone=new CompletableFuture<Void>();
        var history=Collections.synchronizedList(new ArrayList<String>());
        var consumer=new DefaultMQPushConsumer("lab-canal-shipment-consumer");
        consumer.setNamesrvAddr(names);
        consumer.setConsumeFromWhere(ConsumeFromWhere.CONSUME_FROM_FIRST_OFFSET);
        consumer.setConsumeThreadMin(1); consumer.setConsumeThreadMax(1);
        consumer.setConsumeMessageBatchMaxSize(1);
        consumer.setMaxReconsumeTimes(4);
        consumer.subscribe(TOPIC,"*");
        consumer.registerMessageListener((MessageListenerConcurrently)(messages,context) -> {
            try {
                verify(messages.size()==1,"one broker envelope per application transaction");
                var message=messages.getFirst();
                var rows=decode(message.getBody());
                String key=message.getKeys();
                int attempt=message.getReconsumeTimes();
                if ("first".equals(key) && attempt==0) {
                    try {
                        apply(db,rows,true);
                        throw new AssertionError("expected injected rollback");
                    } catch (Injected expected) {
                        verify(actual(db).equals(EMPTY),"part of envelope persisted before commit");
                        history.add("first:0 rollback -> 0/0");
                    }
                } else if ("first".equals(key) && attempt==1) {
                    verify(apply(db,rows,false)==2 && actual(db).equals(DONE),"commit did not persist both rows");
                    history.add("first:1 commit -> 2/7, deliberately request retry");
                } else {
                    verify(("first".equals(key) && attempt==2) || ("republish".equals(key) && attempt==0),
                           "unexpected delivery "+key+":"+attempt);
                    verify(apply(db,rows,false)==0 && actual(db).equals(DONE),"replay changed business total");
                    history.add(key+":"+attempt+" dedup -> 2/7");
                    ("first".equals(key)?firstDone:secondDone).complete(null);
                    return ConsumeConcurrentlyStatus.CONSUME_SUCCESS;
                }
                context.setDelayLevelWhenNextConsume(1);
                return ConsumeConcurrentlyStatus.RECONSUME_LATER;
            } catch (Exception | AssertionError error) {
                firstDone.completeExceptionally(error);
                secondDone.completeExceptionally(error);
                return ConsumeConcurrentlyStatus.RECONSUME_LATER;
            }
        });
        var producer=new DefaultMQProducer("lab-canal-shipment-producer");
        producer.setNamesrvAddr(names); producer.setVipChannelEnabled(false);
        producer.setRetryTimesWhenSendFailed(0);
        consumer.start();
        try {
            producer.start();
            send(producer,"first",first);
            firstDone.get(28,TimeUnit.SECONDS);
            send(producer,"republish",republished);
            secondDone.get(12,TimeUnit.SECONDS);
        } finally { producer.shutdown(); consumer.shutdown(); }
        verify(history.size()==4,"unexpected delivery history "+history);
        System.out.println(history);
        try {
            apply(db,decode(make(200,new Row("SHIP-C",2),new Row("SHIP-B",40))),false);
            throw new AssertionError("same ID with changed units was accepted");
        } catch (ConflictingEvent correct) {
            verify(actual(db).equals(DONE),"conflict did not roll back the preceding row");
        }
        System.out.println("PASS: conflicting SHIP-B value rolled back preceding SHIP-C; final 2 rows, 7 units");
    }

    static void send(DefaultMQProducer producer,String key,byte[] body) throws Exception {
        var msg=new org.apache.rocketmq.common.message.Message(TOPIC,"outbox",key,body);
        verify(producer.send(msg,5000).getSendStatus()==SendStatus.SEND_OK,"broker publish failed");
    }
}
