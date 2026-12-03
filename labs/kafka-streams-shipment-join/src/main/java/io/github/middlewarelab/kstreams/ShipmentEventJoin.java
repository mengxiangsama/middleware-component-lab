package io.github.middlewarelab.kstreams;

import java.time.Duration;

import org.apache.kafka.common.serialization.Serde;
import org.apache.kafka.common.serialization.Serdes;
import org.apache.kafka.streams.StreamsBuilder;
import org.apache.kafka.streams.Topology;
import org.apache.kafka.streams.kstream.Consumed;
import org.apache.kafka.streams.kstream.JoinWindows;
import org.apache.kafka.streams.kstream.KStream;
import org.apache.kafka.streams.kstream.Produced;
import org.apache.kafka.streams.kstream.StreamJoined;
import org.apache.kafka.streams.state.BuiltInDslStoreSuppliers;

public final class ShipmentEventJoin {
    static final String ORDERS = "orders-confirmed";
    static final String SHIPMENTS = "shipments-booked";
    static final String RECONCILIATION = "shipment-reconciliation";
    static final String JOIN_STORE = "shipment-join";

    private ShipmentEventJoin() {
    }

    public static Topology build() {
        StreamsBuilder builder = new StreamsBuilder();
        Serde<String> strings = Serdes.String();
        KStream<String, String> orders = builder.stream(ORDERS, Consumed.with(strings, strings));
        KStream<String, String> shipments = builder.stream(SHIPMENTS, Consumed.with(strings, strings));

        JoinWindows window = JoinWindows.ofTimeDifferenceAndGrace(Duration.ofMinutes(5), Duration.ofMinutes(2))
                .before(Duration.ZERO);
        StreamJoined<String, String, String> join = StreamJoined.with(strings, strings, strings)
                .withStoreName(JOIN_STORE)
                .withDslStoreSuppliers(new BuiltInDslStoreSuppliers.InMemoryDslStoreSuppliers());

        orders.join(shipments, (status, trackingNumber) -> status + "|" + trackingNumber, window, join)
                .to(RECONCILIATION, Produced.with(strings, strings));
        return builder.build();
    }
}
