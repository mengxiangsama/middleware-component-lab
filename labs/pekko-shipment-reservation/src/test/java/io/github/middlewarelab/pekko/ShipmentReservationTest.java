package io.github.middlewarelab.pekko;

import io.github.middlewarelab.pekko.ShipmentReservation.Command;
import io.github.middlewarelab.pekko.ShipmentReservation.Decision;
import io.github.middlewarelab.pekko.ShipmentReservation.State;
import org.apache.pekko.actor.testkit.typed.javadsl.ActorTestKit;
import org.apache.pekko.actor.testkit.typed.javadsl.TestProbe;
import org.apache.pekko.actor.typed.ActorRef;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.time.Duration;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeoutException;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentReservationTest {
    private static final Duration WAIT = Duration.ofSeconds(5);

    @Test
    @Timeout(30)
    void competingCommandsCannotOverReserveAndAnotherShipmentKeepsItsState() throws Exception {
        ActorTestKit kit = ActorTestKit.create("shipment-reservations");
        ExecutorService senders = Executors.newFixedThreadPool(2);
        try {
            ActorRef<Command> first = kit.spawn(ShipmentReservation.create("SHIP-101", 3), "ship-101");
            ActorRef<Command> second = kit.spawn(ShipmentReservation.create("SHIP-202", 4), "ship-202");
            TestProbe<Decision> decisions = kit.createTestProbe();
            TestProbe<State> states = kit.createTestProbe();

            var ready = new CountDownLatch(2);
            var send = new CountDownLatch(1);
            Future<Void> a = reserve(senders, ready, send, first, "REQ-A", decisions.ref());
            Future<Void> b = reserve(senders, ready, send, first, "REQ-B", decisions.ref());
            assertTrue(ready.await(5, SECONDS));
            send.countDown();
            a.get(5, SECONDS);
            b.get(5, SECONDS);

            List<Decision> results = List.of(decisions.receiveMessage(WAIT), decisions.receiveMessage(WAIT));
            assertEquals(Set.of("REQ-A", "REQ-B"), Set.copyOf(results.stream().map(Decision::requestId).toList()));
            assertEquals(1L, results.stream().filter(Decision::accepted).count());
            assertTrue(results.stream().allMatch(decision ->
                    decision.shipmentId().equals("SHIP-101") && decision.availableCartons() == 1));
            first.tell(new ShipmentReservation.GetState(states.ref()));
            assertEquals(new State("SHIP-101", 1), states.receiveMessage(WAIT));

            first.tell(ShipmentReservation.Stop.INSTANCE);
            states.expectTerminated(first, WAIT);

            second.tell(new ShipmentReservation.Reserve("REQ-C", 4, decisions.ref()));
            assertEquals(new Decision("SHIP-202", "REQ-C", true, 0), decisions.receiveMessage(WAIT));
            second.tell(new ShipmentReservation.GetState(states.ref()));
            assertEquals(new State("SHIP-202", 0), states.receiveMessage(WAIT));

            System.out.println("SHIP-101 (3 cartons): " + results + "; terminated");
            System.out.println("SHIP-202 (4 cartons): reserved 4 after SHIP-101 stopped");
        } finally {
            try {
                senders.shutdownNow();
                assertTrue(senders.awaitTermination(5, SECONDS));
            } finally {
                kit.shutdownTestKit();
            }
        }
    }

    private Future<Void> reserve(ExecutorService senders, CountDownLatch ready, CountDownLatch send,
                                 ActorRef<Command> target, String requestId, ActorRef<Decision> replyTo) {
        return senders.submit(() -> {
            ready.countDown();
            if (!send.await(5, SECONDS)) {
                throw new TimeoutException("the test did not release the senders");
            }
            target.tell(new ShipmentReservation.Reserve(requestId, 2, replyTo));
            return null;
        });
    }
}
