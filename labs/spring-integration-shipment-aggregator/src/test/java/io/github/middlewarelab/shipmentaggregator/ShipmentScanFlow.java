package io.github.middlewarelab.shipmentaggregator;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.integration.channel.DirectChannel;
import org.springframework.integration.channel.QueueChannel;
import org.springframework.integration.config.EnableIntegration;
import org.springframework.integration.dsl.IntegrationFlow;
import org.springframework.integration.store.MessageGroup;
import org.springframework.integration.store.SimpleMessageStore;
import org.springframework.messaging.Message;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

@Configuration(proxyBeanMethods = false)
@EnableIntegration
class ShipmentScanFlow {
    private static final Map<Long, Set<String>> MANIFESTS = Map.of(
            42L, Set.of("A-1", "A-2"),
            43L, Set.of("B-1", "B-2"));

    record Scan(long shipmentId, String packageId) {
    }

    record ShipmentReady(long shipmentId, List<String> packageIds) {
    }

    @Bean
    DirectChannel packageScans() {
        return new DirectChannel();
    }

    @Bean
    QueueChannel completedShipments() {
        return new QueueChannel();
    }

    @Bean
    QueueChannel discardedScans() {
        return new QueueChannel();
    }

    @Bean
    IntegrationFlow aggregateScans(@Qualifier("packageScans") DirectChannel input,
                                   @Qualifier("completedShipments") QueueChannel output,
                                   @Qualifier("discardedScans") QueueChannel discarded) {
        return IntegrationFlow.from(input)
                .<Scan>filter(scan -> expectedPackages(scan.shipmentId()).contains(scan.packageId()),
                        spec -> spec.discardChannel(discarded))
                .aggregate(spec -> spec.messageStore(new SimpleMessageStore())
                        .correlationStrategy(message -> scan(message).shipmentId())
                        .releaseStrategy(group -> packageIds(group).equals(expectedPackages(shipmentId(group))))
                        .outputProcessor(group -> new ShipmentReady(shipmentId(group),
                                packageIds(group).stream().sorted().toList()))
                        .expireGroupsUponCompletion(false)
                        .discardChannel(discarded))
                .channel(output)
                .get();
    }

    private static Set<String> expectedPackages(long shipmentId) {
        return MANIFESTS.getOrDefault(shipmentId, Set.of());
    }

    private static long shipmentId(MessageGroup group) {
        return scan(group.getMessages().iterator().next()).shipmentId();
    }

    private static Set<String> packageIds(MessageGroup group) {
        return group.getMessages().stream().map(ShipmentScanFlow::scan)
                .map(Scan::packageId).collect(Collectors.toSet());
    }

    private static Scan scan(Message<?> message) {
        return (Scan) message.getPayload();
    }
}
