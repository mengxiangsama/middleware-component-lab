package io.github.middlewarelab.pekko;

import org.apache.pekko.actor.typed.ActorRef;
import org.apache.pekko.actor.typed.Behavior;
import org.apache.pekko.actor.typed.javadsl.Behaviors;

public final class ShipmentReservation {
    private ShipmentReservation() {
    }

    public static Behavior<Command> create(String shipmentId, int initialCartons) {
        if (initialCartons < 0) {
            throw new IllegalArgumentException("initialCartons must be nonnegative");
        }
        return acceptingReservations(shipmentId, initialCartons);
    }

    private static Behavior<Command> acceptingReservations(String shipmentId, int availableCartons) {
        return Behaviors.receive(Command.class)
                .onMessage(Reserve.class, command -> {
                    if (command.cartons() > availableCartons) {
                        command.replyTo().tell(new Decision(shipmentId, command.requestId(), false, availableCartons));
                        return Behaviors.same();
                    }
                    int remaining = availableCartons - command.cartons();
                    command.replyTo().tell(new Decision(shipmentId, command.requestId(), true, remaining));
                    return acceptingReservations(shipmentId, remaining);
                })
                .onMessage(GetState.class, command -> {
                    command.replyTo().tell(new State(shipmentId, availableCartons));
                    return Behaviors.same();
                })
                .onMessage(Stop.class, command -> Behaviors.stopped())
                .build();
    }

    public sealed interface Command permits Reserve, GetState, Stop {
    }

    public record Reserve(String requestId, int cartons, ActorRef<Decision> replyTo) implements Command {
        public Reserve {
            if (cartons <= 0) {
                throw new IllegalArgumentException("cartons must be positive");
            }
        }
    }

    public record GetState(ActorRef<State> replyTo) implements Command {
    }

    public enum Stop implements Command {
        INSTANCE
    }

    public record Decision(String shipmentId, String requestId, boolean accepted, int availableCartons) {
    }

    public record State(String shipmentId, int availableCartons) {
    }
}
