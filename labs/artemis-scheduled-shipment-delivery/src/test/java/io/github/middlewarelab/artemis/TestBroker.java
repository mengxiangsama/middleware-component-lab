package io.github.middlewarelab.artemis;

import org.apache.activemq.artemis.api.core.QueueConfiguration;
import org.apache.activemq.artemis.api.core.RoutingType;
import org.apache.activemq.artemis.core.config.CoreAddressConfiguration;
import org.apache.activemq.artemis.core.config.impl.ConfigurationImpl;
import org.apache.activemq.artemis.core.server.embedded.EmbeddedActiveMQ;

import java.nio.file.Path;

final class TestBroker {
    static EmbeddedActiveMQ create(Path data, String url, String destination) throws Exception {
        var address = new CoreAddressConfiguration()
                .setName(destination)
                .addRoutingType(RoutingType.ANYCAST)
                .addQueueConfiguration(QueueConfiguration.of(destination)
                        .setAddress(destination)
                        .setRoutingType(RoutingType.ANYCAST)
                        .setDurable(false));
        var configuration = new ConfigurationImpl()
                .setPersistenceEnabled(false)
                .setSecurityEnabled(false)
                .setJMXManagementEnabled(false)
                .setBindingsDirectory(data.resolve("bindings").toString())
                .setJournalDirectory(data.resolve("journal").toString())
                .setPagingDirectory(data.resolve("paging").toString())
                .setLargeMessagesDirectory(data.resolve("large-messages").toString())
                .addAcceptorConfiguration("in-vm", url)
                .addAddressConfiguration(address);

        return new EmbeddedActiveMQ().setConfiguration(configuration);
    }
}
