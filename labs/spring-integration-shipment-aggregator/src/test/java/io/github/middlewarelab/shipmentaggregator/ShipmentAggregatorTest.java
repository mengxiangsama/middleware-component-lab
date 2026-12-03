package io.github.middlewarelab.shipmentaggregator;

import io.github.middlewarelab.shipmentaggregator.ShipmentScanFlow.Scan;
import io.github.middlewarelab.shipmentaggregator.ShipmentScanFlow.ShipmentReady;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.integration.channel.DirectChannel;
import org.springframework.integration.channel.QueueChannel;
import org.springframework.messaging.support.MessageBuilder;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

@Timeout(20)
class ShipmentAggregatorTest {
    @Test
    void releasesEachShipmentOnlyAfterAllUniquePackagesAndDiscardsLateScans() {
        try (var context = new AnnotationConfigApplicationContext(ShipmentScanFlow.class)) {
            var input = context.getBean("packageScans", DirectChannel.class);
            var output = context.getBean("completedShipments", QueueChannel.class);
            var discarded = context.getBean("discardedScans", QueueChannel.class);

            send(input, new Scan(42, "A-2"));
            send(input, new Scan(43, "B-1"));
            send(input, new Scan(42, "A-2"));
            assertNull(output.receive(0), "duplicates and partial groups must not complete a shipment");

            send(input, new Scan(42, "A-1"));
            var first = receive(output);
            assertEquals(new ShipmentReady(42, List.of("A-1", "A-2")), first);
            assertNull(output.receive(0), "shipment 43 is still incomplete");
            System.out.println("Completed after unique scans: " + first);

            send(input, new Scan(42, "A-2"));
            assertEquals(new Scan(42, "A-2"), receive(discarded));
            assertNull(output.receive(0), "late scans must not produce another ready message");

            send(input, new Scan(43, "B-2"));
            var second = receive(output);
            assertEquals(new ShipmentReady(43, List.of("B-1", "B-2")), second);
            assertNull(output.receive(0));
            assertNull(discarded.receive(0));
            System.out.println("Second shipment completed after its own missing package: " + second);
        }
    }

    @Test
    void routesAPackageOutsideTheManifestToDiscardWithoutCompleting() {
        try (var context = new AnnotationConfigApplicationContext(ShipmentScanFlow.class)) {
            var input = context.getBean("packageScans", DirectChannel.class);
            var output = context.getBean("completedShipments", QueueChannel.class);
            var discarded = context.getBean("discardedScans", QueueChannel.class);

            send(input, new Scan(42, "A-1"));
            var outOfManifest = new Scan(42, "B-2");
            send(input, outOfManifest);

            assertEquals(outOfManifest, receive(discarded));
            assertNull(output.receive(0), "another shipment's package must not complete shipment 42");
            System.out.println("Rejected scan outside shipment 42 manifest: " + outOfManifest);
        }
    }

    private static void send(DirectChannel input, Scan scan) {
        assertTrue(input.send(MessageBuilder.withPayload(scan).build()));
    }

    private static Object receive(QueueChannel channel) {
        var message = channel.receive(0);
        assertNotNull(message);
        return message.getPayload();
    }
}
