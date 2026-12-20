package io.github.middlewarelab.threadbulkhead;

import io.github.bucket4j.Bucket;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Deadline;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Quote;
import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;

import java.io.IOException;
import java.net.URI;
import java.time.Duration;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeoutException;
import java.util.function.BooleanSupplier;

import static java.util.concurrent.TimeUnit.NANOSECONDS;

/** One account in one JVM. Only for read-only suppliers that permit a second attempt. */
public final class BudgetedQuoteRetry implements CarrierQuoteClient.Transport {
    private final ApacheQuoteTransport transport;
    private final Bucket account;
    private final ScheduledThreadPoolExecutor timer;
    private final Semaphore retrySlots;
    private final long minimumNanos;

    /** The application owns the transport, timer and pools. Reuse the same gate for this account. */
    public BudgetedQuoteRetry(ApacheQuoteTransport transport, Bucket account,
                              ScheduledThreadPoolExecutor timer, int maxPending, Duration minimum) {
        this.transport = Objects.requireNonNull(transport);
        this.account = Objects.requireNonNull(account);
        this.timer = Objects.requireNonNull(timer);
        minimumNanos = minimum.toNanos();
        if (maxPending < 1 || minimumNanos <= 0 || !timer.getRemoveOnCancelPolicy()) {
            throw new IllegalArgumentException("Require positive limits and a timer that removes cancelled tasks");
        }
        retrySlots = new Semaphore(maxPending);
    }

    public CarrierQuoteClient carrier(ThreadPoolBulkhead workers, URI endpoint) {
        return new CarrierQuoteClient(workers, this, endpoint);
    }

    @Override
    public String get(URI uri, Deadline deadline, BooleanSupplier done) throws IOException, TimeoutException {
        // Check again on the worker. Timers can run late and a queued retry may never get its turn.
        if (done.getAsBoolean() || deadline.remaining() < minimumNanos) {
            throw new TimeoutException("Insufficient time for a quote attempt");
        }
        // Debit at the final request interceptor, after leasing. Never refund on an unknown outcome.
        return transport.get(uri, deadline, done, minimumNanos, () -> account.tryConsume(1));
    }

    @Override
    public boolean reschedule(Throwable failure, Deadline deadline, CompletableFuture<Quote> reply,
                              Runnable retry) {
        if (!(failure instanceof ApacheQuoteTransport.RetryAfter unavailable)) {
            return false;
        }
        long wait = unavailable.delayNanos;
        long left = deadline.remaining();
        if (left < minimumNanos || left - minimumNanos < wait || !retrySlots.tryAcquire()) {
            return false;
        }
        ScheduledFuture<?> pending;
        try {
            pending = timer.schedule(() -> {
                if (reply.isDone()) {
                    return;
                }
                if (deadline.remaining() < minimumNanos) {
                    reply.completeExceptionally(new TimeoutException("Expired during backoff"));
                    return;
                }
                retry.run();
            }, wait, NANOSECONDS);
        } catch (RuntimeException rejected) {
            retrySlots.release();
            throw rejected;
        }
        // Bound outstanding retries across both the delay and the second attempt.
        reply.whenComplete((quote, error) -> {
            pending.cancel(false);
            retrySlots.release();
        });
        return true;
    }
}
