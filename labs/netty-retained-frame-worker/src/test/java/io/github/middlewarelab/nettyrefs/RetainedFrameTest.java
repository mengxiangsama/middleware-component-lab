package io.github.middlewarelab.nettyrefs;

import io.netty.buffer.ByteBuf;
import io.netty.buffer.PooledByteBufAllocator;
import io.netty.channel.ChannelHandlerContext;
import io.netty.channel.SimpleChannelInboundHandler;
import io.netty.channel.embedded.EmbeddedChannel;
import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class RetainedFrameTest {
    @Test
    void transfersOneReadableReferenceToTheWorkerAfterTheHandlerReturns() throws Exception {
        var entered = new CountDownLatch(1);
        var releaseWorker = new CountDownLatch(1);
        var result = new CompletableFuture<String>();
        var worker = newWorker();
        var channel = new EmbeddedChannel(new FrameWorker(worker,
                bytes -> result.complete(bytes.toString(StandardCharsets.UTF_8))));
        try {
            worker.execute(() -> {
                entered.countDown();
                await(releaseWorker);
            });
            assertTrue(entered.await(5, TimeUnit.SECONDS));
            ByteBuf input = frame();
            assertFalse(channel.writeInbound(input));
            assertFalse(result.isDone());
            assertEquals(1, input.refCnt());

            releaseWorker.countDown();
            assertEquals("PCK-101", result.get(5, TimeUnit.SECONDS));
            worker.shutdown();
            assertTrue(worker.awaitTermination(5, TimeUnit.SECONDS));
            assertEquals(0, input.refCnt());
            System.out.println("Handler returned with one queued reference; worker decoded PCK-101 and released it");
        } finally {
            releaseWorker.countDown();
            worker.shutdown();
            channel.finishAndReleaseAll();
        }
    }

    @Test
    void releasesTheRetainedSliceImmediatelyWhenTheQueueRejectsTheFrame() {
        var worker = newWorker();
        worker.shutdown();
        var channel = new EmbeddedChannel(new FrameWorker(worker,
                bytes -> { throw new AssertionError("rejected parcel must not be processed"); }));
        try {
            ByteBuf input = frame();
            assertThrows(RejectedExecutionException.class, () -> channel.writeInbound(input));
            assertEquals(0, input.refCnt());
            System.out.println("Rejected before scheduling: retained slice and original frame both released");
        } finally {
            channel.finishAndReleaseAll();
        }
    }

    private static ThreadPoolExecutor newWorker() {
        return new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
                new ArrayBlockingQueue<>(1), new ThreadPoolExecutor.AbortPolicy());
    }

    private static ByteBuf frame() {
        return PooledByteBufAllocator.DEFAULT.buffer().writeBytes("PCK-101".getBytes(StandardCharsets.UTF_8));
    }

    private static void await(CountDownLatch latch) {
        try {
            assertTrue(latch.await(5, TimeUnit.SECONDS));
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("worker fixture was interrupted", interrupted);
        }
    }

    private static final class FrameWorker extends SimpleChannelInboundHandler<ByteBuf> {
        private final ThreadPoolExecutor worker;
        private final Consumer<ByteBuf> consume;

        FrameWorker(ThreadPoolExecutor worker, Consumer<ByteBuf> consume) {
            this.worker = worker;
            this.consume = consume;
        }

        @Override
        protected void channelRead0(ChannelHandlerContext context, ByteBuf message) {
            ByteBuf retained = message.retainedSlice();
            try {
                worker.execute(() -> {
                    try {
                        consume.accept(retained);
                    } finally {
                        retained.release();
                    }
                });
            } catch (RejectedExecutionException rejected) {
                retained.release();
                throw rejected;
            }
        }
    }
}
