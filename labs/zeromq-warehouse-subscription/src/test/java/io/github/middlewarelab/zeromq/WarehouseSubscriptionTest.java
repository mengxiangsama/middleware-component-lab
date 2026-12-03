package io.github.middlewarelab.zeromq;

import java.util.Set;
import org.junit.jupiter.api.Test;
import org.zeromq.SocketType;
import org.zeromq.ZContext;
import org.zeromq.ZMQ;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class WarehouseSubscriptionTest {
    private static final String EAST = "shipment/east/";
    private static final String WEST = "shipment/west/";

    @Test
    void publishesUpdatesOnlyAfterReceivingTwoWarehouseSubscriptions() {
        try (var context = new ZContext();
             var publisher = context.createSocket(SocketType.XPUB);
             var east = context.createSocket(SocketType.SUB);
             var west = context.createSocket(SocketType.SUB)) {
            publisher.setLinger(0);
            east.setLinger(0);
            west.setLinger(0);
            publisher.setReceiveTimeOut(2000);
            east.setReceiveTimeOut(2000);
            west.setReceiveTimeOut(2000);

            int port = publisher.bindToRandomPort("tcp://127.0.0.1");
            String endpoint = "tcp://127.0.0.1:" + port;
            assertTrue(east.connect(endpoint));
            assertTrue(west.connect(endpoint));
            assertTrue(east.subscribe(EAST.getBytes(UTF_8)));
            assertTrue(west.subscribe(WEST.getBytes(UTF_8)));

            assertEquals(Set.of(EAST, WEST), Set.of(readSubscription(publisher), readSubscription(publisher)));
            assertTrue(publisher.sendMore(EAST + "status"));
            assertTrue(publisher.send("SHIP-101:PACKED"));
            assertTrue(publisher.sendMore(WEST + "status"));
            assertTrue(publisher.send("SHIP-102:SHIPPED"));

            assertUpdate(east, EAST + "status", "SHIP-101:PACKED");
            assertUpdate(west, WEST + "status", "SHIP-102:SHIPPED");
            east.setReceiveTimeOut(150);
            west.setReceiveTimeOut(150);
            assertNull(east.recv());
            assertNull(west.recv());
            System.out.println("XPUB saw east and west subscriptions before sending either event");
            System.out.println("Each TCP subscriber received exactly its warehouse topic and payload");
        }
    }

    private static String readSubscription(ZMQ.Socket publisher) {
        byte[] frame = publisher.recv();
        assertNotNull(frame, "XPUB did not receive a subscription frame");
        assertTrue(frame.length > 1);
        assertEquals(1, frame[0], "Expected a subscribe frame");
        return new String(frame, 1, frame.length - 1, UTF_8);
    }

    private static void assertUpdate(ZMQ.Socket subscriber, String expectedTopic, String expectedPayload) {
        assertEquals(expectedTopic, subscriber.recvStr());
        assertTrue(subscriber.hasReceiveMore());
        assertEquals(expectedPayload, subscriber.recvStr());
        assertFalse(subscriber.hasReceiveMore());
    }
}
