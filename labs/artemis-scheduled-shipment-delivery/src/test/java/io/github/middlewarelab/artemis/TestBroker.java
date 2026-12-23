package io.github.middlewarelab.artemis;

import org.apache.activemq.artemis.api.core.QueueConfiguration;
import org.apache.activemq.artemis.api.core.RoutingType;
import org.apache.activemq.artemis.api.core.SimpleString;
import org.apache.activemq.artemis.core.config.CoreAddressConfiguration;
import org.apache.activemq.artemis.core.config.impl.ConfigurationImpl;
import org.apache.activemq.artemis.core.server.JournalType;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;
import org.apache.activemq.artemis.core.settings.impl.AddressSettings;

import java.nio.file.Path;

final class TestBroker {
    static EmbeddedActiveMQ create(Path data, String url, String destination) throws Exception {
        return create(data, url, destination, false, null);
    }

    static EmbeddedActiveMQ persistent(Path data, String url, String destination) throws Exception {
        return create(data, url, destination, true, null);
    }

    static EmbeddedActiveMQ withDeadLetter(Path data, String url, String destination, String dead)
            throws Exception {
        if (dead.equals(destination)) throw new IllegalArgumentException("require a distinct dead-letter address");
        return create(data, url, destination, true, dead);
    }

    private static CoreAddressConfiguration address(String name, boolean durable) {
        return new CoreAddressConfiguration()
                .setName(name)
                .addRoutingType(RoutingType.ANYCAST)
                .addQueueConfiguration(QueueConfiguration.of(name)
                        .setAddress(name)
                        .setRoutingType(RoutingType.ANYCAST)
                        .setDurable(durable));
    }

    private static EmbeddedActiveMQ create(Path data, String url, String destination, boolean durable,
                                          String dead) throws Exception {
        var configuration = new ConfigurationImpl()
                .setPersistenceEnabled(durable)
                .setSecurityEnabled(false)
                .setJMXManagementEnabled(false)
                .setBindingsDirectory(data.resolve("bindings").toString())
                .setJournalDirectory(data.resolve("journal").toString())
                .setPagingDirectory(data.resolve("paging").toString())
                .setLargeMessagesDirectory(data.resolve("large-messages").toString())
                .addAcceptorConfiguration("in-vm", url)
                .addAddressConfiguration(address(destination, durable));
        if (dead != null) {
            configuration.addAddressConfiguration(address(dead, durable))
                    .addAddressSetting(destination, new AddressSettings()
                            .setDeadLetterAddress(SimpleString.of(dead))
                            .setMaxDeliveryAttempts(2)
                            .setRedeliveryDelay(100));
        }

        if (durable) {
            configuration.setJournalType(JournalType.NIO)
                    .setJournalSyncTransactional(true)
                    .setJournalSyncNonTransactional(true);
        }
        return new EmbeddedActiveMQ().setConfiguration(configuration);
    }
}
