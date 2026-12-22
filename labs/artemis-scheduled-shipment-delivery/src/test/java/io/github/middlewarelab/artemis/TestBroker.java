package io.github.middlewarelab.artemis;

import org.apache.activemq.artemis.api.core.QueueConfiguration;
import org.apache.activemq.artemis.api.core.RoutingType;
import org.apache.activemq.artemis.core.config.CoreAddressConfiguration;
import org.apache.activemq.artemis.core.config.impl.ConfigurationImpl;
import org.apache.activemq.artemis.core.server.JournalType;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;

import java.nio.file.Path;

final class TestBroker {
    static EmbeddedActiveMQ create(Path data, String url, String destination) throws Exception {
        return create(data, url, destination, false);
    }

    static EmbeddedActiveMQ persistent(Path data, String url, String destination) throws Exception {
        return create(data, url, destination, true);
    }

    private static EmbeddedActiveMQ create(Path data, String url, String destination, boolean durable)
            throws Exception {
        var address = new CoreAddressConfiguration()
                .setName(destination)
                .addRoutingType(RoutingType.ANYCAST)
                .addQueueConfiguration(QueueConfiguration.of(destination)
                        .setAddress(destination)
                        .setRoutingType(RoutingType.ANYCAST)
                        .setDurable(durable));
        var configuration = new ConfigurationImpl()
                .setPersistenceEnabled(durable)
                .setSecurityEnabled(false)
                .setJMXManagementEnabled(false)
                .setBindingsDirectory(data.resolve("bindings").toString())
                .setJournalDirectory(data.resolve("journal").toString())
                .setPagingDirectory(data.resolve("paging").toString())
                .setLargeMessagesDirectory(data.resolve("large-messages").toString())
                .addAcceptorConfiguration("in-vm", url)
                .addAddressConfiguration(address);

        if (durable) {
            configuration.setJournalType(JournalType.NIO)
                    .setJournalSyncTransactional(true)
                    .setJournalSyncNonTransactional(true);
        }
        return new EmbeddedActiveMQ().setConfiguration(configuration);
    }
}
