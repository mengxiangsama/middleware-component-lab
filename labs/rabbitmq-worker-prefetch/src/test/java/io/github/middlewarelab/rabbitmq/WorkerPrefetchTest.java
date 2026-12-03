package io.github.middlewarelab.rabbitmq;

import com.rabbitmq.client.Channel;
import com.rabbitmq.client.Connection;
import com.rabbitmq.client.ConnectionFactory;
import com.rabbitmq.client.Delivery;
import java.io.IOException;
import java.time.Duration;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

class WorkerPrefetchTest {
    private static final String VHOST = "prefetch_lab";
    private static final List<String> SMALL_JOBS = List.of("label-201", "label-202", "label-203");

    @Test
    @Timeout(65)
    void slowConsumerDoesNotHoldTheRemainingQueueWithPrefetchOne() throws Exception {
        String broker = requiredEnv("RABBITMQ_PREFETCH_BROKER");
        assertTrue(broker.matches("mcl-rabbitmq-prefetch-[a-f0-9]{16}"), "expected a disposable broker");
        ConnectionFactory factory = new ConnectionFactory();
        factory.setHost("127.0.0.1");
        factory.setPort(Integer.parseInt(requiredEnv("RABBITMQ_PREFETCH_PORT")));
        factory.setUsername("prefetch_lab");
        factory.setPassword(requiredEnv("RABBITMQ_PREFETCH_PASSWORD"));
        factory.setVirtualHost(VHOST);
        factory.setAutomaticRecoveryEnabled(false);
        factory.setConnectionTimeout(4000);
        String queue = "shipment-prefetch-" + UUID.randomUUID();

        try (Connection publisher = factory.newConnection("prefetch-lab-publisher");
             Connection slowConn = factory.newConnection("prefetch-lab-slow");
             Connection fastConn = factory.newConnection("prefetch-lab-fast");
             Channel send = publisher.createChannel();
             Channel slow = slowConn.createChannel();
             Channel fast = fastConn.createChannel()) {
            System.out.println("RabbitMQ " + publisher.getServerProperties().get("version"));
            send.queueDeclare(queue, true, false, false, null);
            send.confirmSelect();
            var slowInbox = new LinkedBlockingQueue<Delivery>();
            var fastInbox = new LinkedBlockingQueue<Delivery>();
            subscribe(slow, queue, slowInbox);
            publish(send, queue, List.of("oversize-100"));
            Delivery held = receive(slowInbox, "first slow job");
            assertEquals("oversize-100", body(held));

            // Only the slow consumer is subscribed. Its unacked delivery must leave all new jobs ready.
            publish(send, queue, SMALL_JOBS);
            assertEquals(SMALL_JOBS.size(), send.queueDeclarePassive(queue).getMessageCount());
            expectCounts(broker, queue, new Counts(3, 1));
            System.out.println("Slow worker holds oversize-100 without ack: broker ready=3, unacknowledged=1.");

            String fastTag = subscribe(fast, queue, fastInbox);
            Set<String> remaining = new HashSet<>(SMALL_JOBS);
            for (int i = 0; i < SMALL_JOBS.size(); i++) {
                Delivery job = receive(fastInbox, "fast job");
                assertTrue(remaining.remove(body(job)), "unexpected or repeated fast job: " + body(job));
                ack(fast, job);
            }
            assertTrue(remaining.isEmpty());
            assertTrue(slowInbox.isEmpty(), "slow worker should have no extra delivery");
            expectCounts(broker, queue, new Counts(0, 1));
            System.out.println("Fast worker acked label-201/202/203 while slow still held oversize-100: ready=0, unacknowledged=1.");

            fast.basicCancel(fastTag);
            ack(slow, held);
            expectCounts(broker, queue, new Counts(0, 0));
            System.out.println("Slow worker acked oversize-100: ready=0, unacknowledged=0.");

            // Leave only the slow subscriber active so the next assignment is independent of dispatch order.
            publish(send, queue, List.of("follow-up-204"));
            Delivery followUp = receive(slowInbox, "new slow job after ack");
            assertEquals("follow-up-204", body(followUp));
            ack(slow, followUp);
            expectCounts(broker, queue, new Counts(0, 0));
            System.out.println("Slow worker received and acked follow-up-204 after its first ack; the queue is empty.");
        }
    }

    private static String subscribe(Channel channel, String queue, BlockingQueue<Delivery> inbox) throws IOException {
        channel.basicQos(1, false);
        return channel.basicConsume(queue, false, (tag, delivery) -> inbox.add(delivery), tag -> { });
    }

    private static void publish(Channel channel, String queue, List<String> jobs) throws Exception {
        for (String job : jobs) {
            channel.basicPublish("", queue, null, job.getBytes(UTF_8));
        }
        channel.waitForConfirmsOrDie(5000);
    }

    private static Delivery receive(BlockingQueue<Delivery> inbox, String what) throws InterruptedException {
        Delivery delivery = inbox.poll(6, SECONDS);
        assertNotNull(delivery, "did not receive " + what);
        assertFalse(delivery.getEnvelope().isRedeliver(), "unexpected redelivery of " + what);
        return delivery;
    }

    private static String body(Delivery delivery) {
        return new String(delivery.getBody(), UTF_8);
    }

    private static void ack(Channel channel, Delivery delivery) throws IOException {
        channel.basicAck(delivery.getEnvelope().getDeliveryTag(), false);
    }

    private static void expectCounts(String broker, String queue, Counts expected) throws Exception {
        long deadline = System.nanoTime() + Duration.ofSeconds(8).toNanos();
        Counts last;
        do {
            last = readCounts(broker, queue);
            if (expected.equals(last)) {
                return;
            }
            Thread.sleep(100);
        } while (System.nanoTime() < deadline);
        fail("expected broker counts " + expected + ", last reported " + last);
    }

    private static Counts readCounts(String broker, String queue) throws Exception {
        Process command = new ProcessBuilder("docker", "exec", "--user", "rabbitmq", broker,
                "rabbitmqctl", "-q", "-t", "4", "list_queues", "-p", VHOST, "name",
                "messages_ready", "messages_unacknowledged").redirectErrorStream(true).start();
        try {
            assertTrue(command.waitFor(6, SECONDS), "rabbitmqctl list_queues timed out");
            String output = new String(command.getInputStream().readAllBytes(), UTF_8);
            assertEquals(0, command.exitValue(), output);
            for (String line : output.lines().toList()) {
                String[] columns = line.strip().split("\\s+");
                if (columns.length == 3 && queue.equals(columns[0])) {
                    return new Counts(Integer.parseInt(columns[1]), Integer.parseInt(columns[2]));
                }
            }
            return fail("queue missing in rabbitmqctl response: " + output);
        } finally {
            if (command.isAlive()) {
                command.destroyForcibly();
            }
        }
    }

    private static String requiredEnv(String key) {
        String value = System.getenv(key);
        assertNotNull(value, "run verify.sh to configure " + key);
        return value;
    }

    private record Counts(int ready, int unacknowledged) { }
}
