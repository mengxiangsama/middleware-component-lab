package io.github.middlewarelab.aeronipc;

import io.aeron.Aeron;
import io.aeron.Publication;
import io.aeron.Subscription;
import io.aeron.driver.MediaDriver;
import io.aeron.driver.ThreadingMode;
import io.aeron.logbuffer.FragmentHandler;
import org.agrona.concurrent.SleepingMillisIdleStrategy;
import org.agrona.concurrent.UnsafeBuffer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.function.BooleanSupplier;

import static java.nio.ByteOrder.LITTLE_ENDIAN;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

@Timeout(30)
class IpcBackPressureTest {
    private static final String CHANNEL = "aeron:ipc";
    private static final int STREAM_ID = 101;
    private static final int TERM_BYTES = 64 * 1024;
    private static final int WINDOW_BYTES = 8 * 1024;
    private static final int RECORD_BYTES = 256;
    private static final int MAX_OFFERS_WITH_PAUSED_SUBSCRIBER = 128;

    @TempDir
    Path temporaryDirectory;

    @Test
    void slowSubscriberPushesBackAndDrainingLetsTheSameRecordThrough() throws Exception {
        Path driverDirectory = temporaryDirectory.resolve("aeron-media");
        var driverContext = new MediaDriver.Context()
                .aeronDirectoryName(driverDirectory.toString())
                .dirDeleteOnShutdown(true)
                .threadingMode(ThreadingMode.SHARED)
                .sharedIdleStrategy(new SleepingMillisIdleStrategy(1))
                .ipcTermBufferLength(TERM_BYTES)
                .ipcPublicationTermWindowLength(WINDOW_BYTES);

        try (var driver = MediaDriver.launchEmbedded(driverContext);
             var aeron = Aeron.connect(new Aeron.Context().aeronDirectoryName(driver.aeronDirectoryName()));
             var subscription = aeron.addSubscription(CHANNEL, STREAM_ID);
             var publication = aeron.addPublication(CHANNEL, STREAM_ID)) {
            await("IPC subscription and initial publication window", () ->
                    publication.isConnected() && subscription.isConnected()
                            && publication.positionLimit() > publication.position());
            assertEquals(TERM_BYTES, publication.termBufferLength());
            assertEquals(WINDOW_BYTES, publication.positionLimit() - publication.position());
            assertTrue(RECORD_BYTES <= publication.maxPayloadLength(), "each record must fit one fragment");

            var record = new UnsafeBuffer(ByteBuffer.allocateDirect(RECORD_BYTES));
            var accepted = fillWithoutPolling(publication, record);
            int pendingId = accepted.size() + 1;

            var received = new ArrayList<Integer>();
            FragmentHandler receiver = (buffer, offset, length, header) -> {
                assertEquals(RECORD_BYTES, length);
                received.add(buffer.getInt(offset, LITTLE_ENDIAN));
            };
            drain(subscription, receiver, received, accepted.size());
            assertEquals(accepted, received, "the back-pressured record must not be in the drained stream");

            await("retry of record " + pendingId + " after draining", () -> {
                long result = publication.offer(record, 0, RECORD_BYTES);
                if (result == Publication.BACK_PRESSURED || result == Publication.ADMIN_ACTION) {
                    return false;
                }
                assertTrue(result > 0, "retry returned an unexpected Aeron offer result: " + result);
                return true;
            });
            accepted.add(pendingId);
            drain(subscription, receiver, received, accepted.size());
            assertEquals(accepted, received, "every accepted record must arrive once in order");
            assertEquals(0, subscription.poll(receiver, 16), "no unpublished records should appear");

            System.out.printf("IPC term=%d, window=%d, payload=%d bytes%n", TERM_BYTES, WINDOW_BYTES, RECORD_BYTES);
            System.out.printf("BACK_PRESSURED (%d) for id=%d with subscriber paused, after %d accepted records%n",
                    Publication.BACK_PRESSURED, pendingId, pendingId - 1);
            System.out.printf("After draining, retry id=%d succeeded. Ordered received IDs: %s%n", pendingId, received);
        }
        assertFalse(Files.exists(driverDirectory), "embedded MediaDriver should delete its own IPC directory");
    }

    private static List<Integer> fillWithoutPolling(Publication publication, UnsafeBuffer record) {
        var accepted = new ArrayList<Integer>();
        for (int id = 1; id <= MAX_OFFERS_WITH_PAUSED_SUBSCRIBER; id++) {
            record.putInt(0, id, LITTLE_ENDIAN);
            long previousPosition = publication.position();
            long result = publication.offer(record, 0, RECORD_BYTES);
            if (result == Publication.BACK_PRESSURED) {
                assertFalse(accepted.isEmpty(), "IPC should accept records before the window fills");
                assertEquals(previousPosition, publication.position(), "a rejected offer must not append");
                return accepted;
            }
            assertTrue(result > 0, "initial offer returned an unexpected Aeron result: " + result);
            accepted.add(id);
        }
        return fail("expected back pressure within " + MAX_OFFERS_WITH_PAUSED_SUBSCRIBER + " offers");
    }

    private static void drain(
            Subscription subscription, FragmentHandler receiver, List<Integer> received, int expected)
            throws InterruptedException {
        await("subscriber to receive " + expected + " records", () -> {
            subscription.poll(receiver, 16);
            return received.size() >= expected;
        });
    }

    private static void await(String description, BooleanSupplier ready) throws InterruptedException {
        long deadline = System.nanoTime() + SECONDS.toNanos(5);
        do {
            if (ready.getAsBoolean()) {
                return;
            }
            Thread.sleep(1);
        } while (System.nanoTime() < deadline);
        fail("timed out waiting for " + description);
    }
}
