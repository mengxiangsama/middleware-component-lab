import java.nio.file.Path;
import org.apache.activemq.artemis.api.core.*;
import org.apache.activemq.artemis.api.core.client.*;
import org.apache.activemq.artemis.core.config.CoreAddressConfiguration;
import org.apache.activemq.artemis.core.config.impl.ConfigurationImpl;
import org.apache.activemq.artemis.core.remoting.impl.invm.InVMConnectorFactory;
import org.apache.activemq.artemis.core.remoting.impl.invm.InVMConnector;
import org.apache.activemq.artemis.core.server.JournalType;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;

class Verify {
    static final String SHIPMENTS = "lab.shipments";
    static final String AUDIT = "lab.audit";

    @FunctionalInterface
    interface Running { void run(ClientSession session) throws Exception; }

    static void broker(Path data, Running action) throws Exception {
        var cfg = new ConfigurationImpl()
            .setPersistenceEnabled(true).setSecurityEnabled(false).setJournalType(JournalType.NIO)
            .setBindingsDirectory(data.resolve("bindings").toString())
            .setJournalDirectory(data.resolve("journal").toString())
            .setPagingDirectory(data.resolve("paging").toString())
            .setLargeMessagesDirectory(data.resolve("large").toString())
            .setIDCacheSize(2).setPersistIDCache(true)
            .addAcceptorConfiguration("local-only", "vm://0");
        for (String name : new String[]{SHIPMENTS, AUDIT}) {
            cfg.addAddressConfiguration(new CoreAddressConfiguration()
                .setName(name).addRoutingType(RoutingType.ANYCAST)
                .addQueueConfiguration(QueueConfiguration.of(name)
                    .setAddress(name).setRoutingType(RoutingType.ANYCAST).setDurable(true)));
        }
        var broker = new EmbeddedActiveMQ().setConfiguration(cfg);
        try {
            broker.start();
            try (var locator = ActiveMQClient.createServerLocatorWithoutHA(
                    new TransportConfiguration(InVMConnectorFactory.class.getName()));
                 var factory = locator.setUseGlobalPools(false).setBlockOnDurableSend(true).setBlockOnAcknowledge(true)
                                      .createSessionFactory();
                 var session = factory.createSession(false, true, true)) {
                session.start();
                action.run(session);
            }
        } finally {
            broker.stop();
        }
    }

    static void send(ClientSession session, String address, String id) throws Exception {
        try (var producer = session.createProducer(SimpleString.of(address))) {
            var message = session.createMessage(true);
            message.putStringProperty(Message.HDR_DUPLICATE_DETECTION_ID, SimpleString.of(id));
            message.getBodyBuffer().writeString(id);
            producer.send(message);
        }
    }

    static void receive(ClientConsumer consumer, String id) throws Exception {
        var delivered = consumer.receive(3_000);
        if (delivered == null || !delivered.getBodyBuffer().readString().equals(id)) {
            throw new AssertionError("expected delivery: " + id);
        }
        delivered.acknowledge();
    }

    static void empty(ClientConsumer consumer) throws Exception {
        if (consumer.receive(300) != null) throw new AssertionError("duplicate reached queue");
    }

    public static void main(String[] args) throws Exception {
        var data = Path.of(args[0]);
        try {
            verify(data);
        } finally {
            ActiveMQClient.clearThreadPools(); // only this dedicated verification JVM
            InVMConnector.resetThreadPool(); // only isolated embedded broker tests
        }
    }

    static void verify(Path data) throws Exception {
        broker(data, session -> {
            try (var shipment = session.createConsumer(SHIPMENTS);
                 var audit = session.createConsumer(AUDIT)) {
                send(session, SHIPMENTS, "shipment-101");
                receive(shipment, "shipment-101");
                send(session, SHIPMENTS, "shipment-101"); // retry with original stable ID
                empty(shipment);
                send(session, AUDIT, "shipment-101");
                receive(audit, "shipment-101"); // duplicate cache is scoped to address
            }
        });
        broker(data, session -> {
            try (var shipment = session.createConsumer(SHIPMENTS)) {
                send(session, SHIPMENTS, "shipment-101");
                empty(shipment); // retained across clean restart
                send(session, SHIPMENTS, "shipment-102");
                receive(shipment, "shipment-102");
                send(session, SHIPMENTS, "shipment-103");
                receive(shipment, "shipment-103"); // capacity of 2 has evicted shipment-101
                send(session, SHIPMENTS, "shipment-101");
                receive(shipment, "shipment-101");
            }
        });
        System.out.println("same address rejected before/after restart; other address and evicted replay delivered");
    }
}
