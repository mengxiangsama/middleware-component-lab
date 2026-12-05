import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import org.apache.kafka.clients.admin.*;
import org.apache.kafka.clients.consumer.*;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import org.springframework.kafka.core.DefaultKafkaConsumerFactory;
import org.springframework.kafka.listener.*;

class Verify {
    static final String TOPIC="warehouse-reservation";
    static final String GROUP="warehouse-processor";
    static final TopicPartition EAST=new TopicPartition(TOPIC,0), WEST=new TopicPartition(TOPIC,1);
    static void check(boolean ok,Object got){if(!ok) throw new AssertionError(got);}
    static Map<String,Object> config(String bootstrap) {
        var props=new HashMap<String,Object>();
        props.put("bootstrap.servers",bootstrap);
        props.put("group.id",GROUP);
        props.put("enable.auto.commit",false);
        props.put("auto.offset.reset","earliest");
        props.put("key.deserializer","org.apache.kafka.common.serialization.StringDeserializer");
        props.put("value.deserializer","org.apache.kafka.common.serialization.StringDeserializer");
        props.put("max.poll.records",10);
        return props;
    }
    static void offsets(Admin admin,long east,long west) throws Exception {
        var got=admin.listConsumerGroupOffsets(GROUP).partitionsToOffsetAndMetadata().get(6,TimeUnit.SECONDS);
        check(got.containsKey(EAST) && got.get(EAST).offset()==east
            && got.containsKey(WEST) && got.get(WEST).offset()==west,got);
    }
    static void produce(String address) throws Exception {
        try(var p=new KafkaProducer<String,String>(Map.of("bootstrap.servers",address,
            "key.serializer","org.apache.kafka.common.serialization.StringSerializer",
            "value.serializer","org.apache.kafka.common.serialization.StringSerializer"))) {
            for(int n=0;n<2;n++) {
                p.send(new ProducerRecord<>(TOPIC,0,"E"+n,"east")).get(7,TimeUnit.SECONDS);
                p.send(new ProducerRecord<>(TOPIC,1,"W"+n,"west")).get(7,TimeUnit.SECONDS);
            }
        }
    }
    static boolean apply(ConsumerRecord<String,String> row,List<String> writes) {
        if(row.key().equals("E0")) return false; // simulated temporary failure at the business boundary
        return writes.add(row.key());
    }
    public static void main(String[] args) throws Exception {
        var c=config(args[0]);
        try(var admin=Admin.create(Map.of("bootstrap.servers",args[0]))) {
            check(args[1].equals(admin.describeCluster().clusterId().get(8,TimeUnit.SECONDS)),
                "refuse to write to an unexpected broker");
            admin.createTopics(List.of(new NewTopic(TOPIC,2,(short)1))).all().get(10,TimeUnit.SECONDS);
            produce(args[0]);
            try(var seed=new KafkaConsumer<String,String>(c)) {
                seed.assign(List.of(EAST,WEST));
                seed.commitSync(Map.of(EAST,new OffsetAndMetadata(0),WEST,new OffsetAndMetadata(0)),Duration.ofSeconds(7));
            }
            offsets(admin,0,0);

            var properties=new ContainerProperties(TOPIC);
            properties.setAckMode(ContainerProperties.AckMode.MANUAL_IMMEDIATE);
            properties.setPollTimeout(300);
            var done=new CompletableFuture<List<String>>();
            var factory=new DefaultKafkaConsumerFactory<String,String>(c);
            var container=new KafkaMessageListenerContainer<String,String>(factory,properties);
            properties.setMessageListener((BatchAcknowledgingConsumerAwareMessageListener<String,String>)(rows,ack,consumer)->{
                if(done.isDone()) return;
                try {
                    var all=rows.stream().map(ConsumerRecord::key).toList();
                    check(new HashSet<>(all).equals(Set.of("E0","E1","W0","W1")) && all.size()==4,
                        "fixture requires both partitions in the same poll: "+all);
                    var writes=new ArrayList<String>();
                    boolean blocked=false;
                    for(var row:rows) {
                        if(row.partition()!=EAST.partition() || blocked) continue;
                        if(!apply(row,writes)) {
                            blocked=true;
                            consumer.seek(EAST,row.offset());
                            container.pausePartition(EAST);
                        }
                    }
                    check(blocked && writes.isEmpty(),"East must not apply any change");
                    for(var row:rows) if(row.partition()==WEST.partition())
                        check(apply(row,writes),row.key());
                    check(writes.equals(List.of("W0","W1")),writes);
                    consumer.commitSync(Map.of(WEST,new OffsetAndMetadata(2)),Duration.ofSeconds(5));
                    done.complete(writes);
                } catch(Throwable failure) {
                    done.completeExceptionally(failure);
                }
            });
            // Container properties are copied at construction; register before starting.
            container.setupMessageListener(properties.getMessageListener());
            container.start();
            try {
                check(done.get(16,TimeUnit.SECONDS).equals(List.of("W0","W1")),"west writes");
                long expires=System.nanoTime()+TimeUnit.SECONDS.toNanos(6);
                while(!container.isPartitionPaused(EAST) && System.nanoTime()<expires) Thread.sleep(30);
                check(container.isPartitionPaused(EAST) && !container.isPartitionPaused(WEST),"partition pause");
                offsets(admin,0,2);
            } finally {
                container.stop();
            }

            try(var replacement=new KafkaConsumer<String,String>(c)) {
                replacement.subscribe(List.of(TOPIC));
                var seen=new ArrayList<String>();
                long expires=System.nanoTime()+TimeUnit.SECONDS.toNanos(12);
                while(seen.size()<2 && System.nanoTime()<expires) {
                    for(var row:replacement.poll(Duration.ofMillis(500))) {
                        check(row.partition()==0,"West must resume after its last committed entry");
                        seen.add(row.key());
                    }
                }
                check(seen.equals(List.of("E0","E1")),seen);
                replacement.commitSync(Map.of(EAST,new OffsetAndMetadata(2)),Duration.ofSeconds(6));
            }
            offsets(admin,2,2);
            System.out.println("mixed poll E0/E1/W0/W1: old owner wrote only West; broker offsets E=0,W=2");
            System.out.println("new group member replayed E0,E1 from 0; final broker offsets E=2,W=2");
        }
    }
}
