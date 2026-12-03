package io.github.mengxiangsama.nacos;

import com.alibaba.nacos.api.NacosFactory;
import com.alibaba.nacos.api.config.ConfigService;
import com.alibaba.nacos.api.config.listener.Listener;
import java.io.IOException;
import java.io.StringReader;
import java.util.Properties;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.Executor;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

class OrderAdmissionTest {
    private static final String DATA_ID = "order-admission.properties";
    private static final String ORDER_GROUP = "ORDER_SERVICE";
    private static final String WAREHOUSE_GROUP = "WAREHOUSE_SERVICE";
    private static final String LIMIT = "maxOrdersPerMinute";
    private static final long READ_TIMEOUT_MS = 5_000;

    @Test
    @Timeout(90)
    void appliesLiveConfigWithoutMixingGroups() throws Exception {
        String server = System.getProperty("nacos.lab.server");
        if (server == null || !server.matches("127\\.0\\.0\\.1:[0-9]+")) {
            throw new IllegalArgumentException("Run verify.sh to start the loopback Nacos lab server.");
        }
        ConfigService publisher = NacosFactory.createConfigService(server);
        try {
            ConfigService subscriber = NacosFactory.createConfigService(server);
            try {
                verifyUpdates(publisher, subscriber);
            } finally {
                subscriber.shutDown();
            }
        } finally {
            publisher.shutDown();
        }
    }

    private static void verifyUpdates(ConfigService publisher, ConfigService subscriber) throws Exception {
        publish(publisher, ORDER_GROUP, 120);
        publish(publisher, WAREHOUSE_GROUP, 48);
        awaitVisible(subscriber, ORDER_GROUP, 120);
        awaitVisible(subscriber, WAREHOUSE_GROUP, 48);

        OrderLimit orders = new OrderLimit();
        OrderLimit warehouse = new OrderLimit();
        orders.applyInitial(subscriber.getConfigAndSignListener(DATA_ID, ORDER_GROUP, READ_TIMEOUT_MS, orders));
        warehouse.applyInitial(subscriber.getConfigAndSignListener(
                DATA_ID, WAREHOUSE_GROUP, READ_TIMEOUT_MS, warehouse));

        assertEquals(120, orders.get());
        assertEquals(48, warehouse.get());
        assertFalse(orders.canAdmit(135));
        System.out.println("Initial limits: ORDER_SERVICE=120, WAREHOUSE_SERVICE=48; order 136 not admitted.");

        publish(publisher, WAREHOUSE_GROUP, 30);
        warehouse.awaitUpdate(48, 30);
        assertEquals(120, orders.get());
        assertEquals(config(120), publisher.getConfig(DATA_ID, ORDER_GROUP, READ_TIMEOUT_MS));
        assertFalse(orders.canAdmit(135));
        System.out.println("Warehouse listener applied 30; order limit and server value stayed 120.");

        publish(publisher, ORDER_GROUP, 180);
        orders.awaitUpdate(120, 180);
        assertEquals(180, orders.get());
        assertEquals(30, warehouse.get());
        assertEquals(config(180), publisher.getConfig(DATA_ID, ORDER_GROUP, READ_TIMEOUT_MS));
        assertEquals(config(30), publisher.getConfig(DATA_ID, WAREHOUSE_GROUP, READ_TIMEOUT_MS));
        assertTrue(orders.canAdmit(135));
        System.out.println("Order listener applied 180; order 136 admitted; warehouse stayed at 30.");
    }

    private static void publish(ConfigService client, String group, int limit) throws Exception {
        assertTrue(client.publishConfig(DATA_ID, group, config(limit)),
                () -> "Nacos did not accept the publish for " + group);
    }

    private static void awaitVisible(ConfigService client, String group, int expected) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        do {
            if (config(expected).equals(client.getConfig(DATA_ID, group, READ_TIMEOUT_MS))) {
                return;
            }
            TimeUnit.MILLISECONDS.sleep(100);
        } while (System.nanoTime() < deadline);
        fail("Nacos did not make the initial " + group + " value readable: " + expected);
    }

    private static String config(int limit) {
        return LIMIT + "=" + limit;
    }

    private static final class OrderLimit implements Listener {
        private final AtomicInteger current = new AtomicInteger();
        private final BlockingQueue<Integer> appliedUpdates = new LinkedBlockingQueue<>();

        void applyInitial(String content) {
            current.set(parse(content));
        }

        @Override
        public Executor getExecutor() {
            return null;
        }

        @Override
        public void receiveConfigInfo(String content) {
            int value = parse(content);
            current.set(value);
            appliedUpdates.add(value);
        }

        int get() {
            return current.get();
        }

        boolean canAdmit(int alreadyAccepted) {
            return alreadyAccepted < get();
        }

        void awaitUpdate(int initial, int expected) throws InterruptedException {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(25);
            long remaining;
            while ((remaining = deadline - System.nanoTime()) > 0) {
                Integer applied = appliedUpdates.poll(remaining, TimeUnit.NANOSECONDS);
                if (applied == null) {
                    break;
                }
                if (applied == expected) {
                    return;
                }
                assertEquals(initial, applied, "Unexpected configuration from a listener");
            }
            fail("Listener did not apply " + expected + " before its deadline; current limit=" + get());
        }

        private static int parse(String content) {
            if (content == null) {
                throw new IllegalArgumentException("Configuration must exist.");
            }
            Properties settings = new Properties();
            try {
                settings.load(new StringReader(content));
            } catch (IOException e) {
                throw new IllegalArgumentException("Invalid properties configuration.", e);
            }
            int limit = Integer.parseInt(settings.getProperty(LIMIT));
            if (limit <= 0) {
                throw new IllegalArgumentException(LIMIT + " must be positive.");
            }
            return limit;
        }
    }
}
