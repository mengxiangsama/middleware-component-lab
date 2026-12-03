package io.github.middlewarelab.kstreams;

import java.nio.file.Path;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Properties;

import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.apache.kafka.streams.StreamsConfig;
import org.apache.kafka.streams.TestInputTopic;
import org.apache.kafka.streams.TestOutputTopic;
import org.apache.kafka.streams.TopologyTestDriver;
import org.apache.kafka.streams.state.ValueTimestampHeaders;
import org.apache.kafka.streams.state.WindowStoreIterator;
import org.apache.kafka.streams.test.TestRecord;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentEventJoinTest {
    private static final String ORDER_ID = "order-101";
    private static final Instant ORDER_TIME = Instant.parse("2026-12-01T02:00:00Z");
    private static final Instant SHIPMENT_TIME = ORDER_TIME.plus(4, ChronoUnit.MINUTES);

    @TempDir
    Path stateDirectory;

    @Test
    void joinsShipmentArrivingAfterFiveMinutesWhileOrderIsStillInGrace() {
        try (TopologyTestDriver driver = driver()) {
            TestInputTopic<String, String> orders = input(driver, ShipmentEventJoin.ORDERS);
            TestInputTopic<String, String> shipments = input(driver, ShipmentEventJoin.SHIPMENTS);
            TestOutputTopic<String, String> reconciliation = output(driver);
            orders.pipeInput(ORDER_ID, "confirmed", ORDER_TIME);
            orders.pipeInput("order-102", "confirmed", ORDER_TIME.plus(6, ChronoUnit.MINUTES));

            assertTrue(reconciliation.isEmpty());
            try (var storedOrders = matchingOrders(driver)) {
                assertTrue(storedOrders.hasNext());
                assertEquals("confirmed", storedOrders.next().value.value());
            }
            shipments.pipeInput(ORDER_ID, "tracking-101", SHIPMENT_TIME);

            TestRecord<String, String> joined = reconciliation.readRecord();
            assertEquals(ORDER_ID, joined.key());
            assertEquals("confirmed|tracking-101", joined.value());
            assertEquals(SHIPMENT_TIME, joined.getRecordTime());
            assertTrue(reconciliation.isEmpty());
        }
    }

    @Test
    void skipsShipmentWithTheSameEventTimestampAfterOrderStateExpires() {
        try (TopologyTestDriver driver = driver()) {
            TestInputTopic<String, String> orders = input(driver, ShipmentEventJoin.ORDERS);
            TestInputTopic<String, String> shipments = input(driver, ShipmentEventJoin.SHIPMENTS);
            TestOutputTopic<String, String> reconciliation = output(driver);
            orders.pipeInput(ORDER_ID, "confirmed", ORDER_TIME);
            orders.pipeInput("order-102", "confirmed", ORDER_TIME.plus(8, ChronoUnit.MINUTES));
            shipments.pipeInput(ORDER_ID, "tracking-101", SHIPMENT_TIME);

            assertTrue(reconciliation.isEmpty(), "the expired order must not produce a reconciliation record");
            try (var storedOrders = matchingOrders(driver)) {
                assertFalse(storedOrders.hasNext());
            }
        }
    }

    private TopologyTestDriver driver() {
        Properties properties = new Properties();
        properties.put(StreamsConfig.APPLICATION_ID_CONFIG, "shipment-join-test");
        properties.put(StreamsConfig.BOOTSTRAP_SERVERS_CONFIG, "unused:9092");
        properties.put(StreamsConfig.STATE_DIR_CONFIG, stateDirectory.toString());
        return new TopologyTestDriver(ShipmentEventJoin.build(), properties, ORDER_TIME);
    }

    private static TestInputTopic<String, String> input(TopologyTestDriver driver, String topic) {
        return driver.createInputTopic(topic, new StringSerializer(), new StringSerializer());
    }

    private static TestOutputTopic<String, String> output(TopologyTestDriver driver) {
        return driver.createOutputTopic(ShipmentEventJoin.RECONCILIATION,
                new StringDeserializer(), new StringDeserializer());
    }

    private static WindowStoreIterator<ValueTimestampHeaders<String>> matchingOrders(TopologyTestDriver driver) {
        return driver.<String, String>getTimestampedWindowStoreWithHeaders(ShipmentEventJoin.JOIN_STORE + "-this-join-store")
                .fetch(ORDER_ID, ORDER_TIME, ORDER_TIME);
    }
}
