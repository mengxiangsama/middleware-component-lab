package io.github.middlewarelab.redisson;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.redisson.api.RateType;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

public class SharedRateTest extends ValkeyFixture {
    private static final String LIMITER = "quote-api:global";
    private static final Duration WINDOW = Duration.ofHours(1);

    @Test
    @Timeout(60)
    void twoJvmProcessesShareTwoPermits() throws Exception {
        var client = connect(address);
        try {
            var limiter = client.getRateLimiter(LIMITER);
            assertTrue(limiter.trySetRate(RateType.OVERALL, 2, WINDOW));
            assertTrue(limiter.tryAcquire(), "A should take the first permit");
            assertEquals(1, limiter.availablePermits());

            var output = workspace.resolve("client-b.log");
            var java = Path.of(System.getProperty("java.home"), "bin", "java").toString();
            var classpath = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
            var secondClient = new ProcessBuilder(java, "-XX:ActiveProcessorCount=2",
                    "-cp", classpath, ClientB.class.getName(), address)
                    .redirectErrorStream(true)
                    .redirectOutput(output.toFile())
                    .start();
            try {
                assertTrue(secondClient.waitFor(20, SECONDS), "second JVM did not finish");
                String childOutput = Files.readString(output);
                assertEquals(0, secondClient.exitValue(), childOutput);
                assertTrue(childOutput.contains("B acquired one permit from the same limiter"), childOutput);
            } finally {
                stop(secondClient);
            }

            assertFalse(limiter.tryAcquire(), "third attempt must fail across both clients");
            assertEquals(0, limiter.availablePermits());
            System.out.println("A acquired, B acquired, A denied; 0 shared permits remain");
        } finally {
            client.shutdown();
        }
    }

    public static class ClientB {
        public static void main(String[] args) {
            var client = connect(args[0]);
            try {
                var limiter = client.getRateLimiter(LIMITER);
                if (limiter.trySetRate(RateType.OVERALL, 99, WINDOW)) {
                    throw new IllegalStateException("B unexpectedly changed the existing rate");
                }
                if (!limiter.tryAcquire()) {
                    throw new IllegalStateException("B could not take the second permit");
                }
                System.out.println("B acquired one permit from the same limiter");
            } finally {
                client.shutdown();
            }
        }
    }
}
