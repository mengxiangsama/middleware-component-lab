package io.github.middlewarelab.rxprogress;

import io.reactivex.rxjava3.processors.PublishProcessor;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ExportProgressTest {
    @Test
    void slowViewSkipsIntermediateProgressWhileFastViewReceivesEveryUpdate() {
        var source = PublishProcessor.<Progress>create();
        var screenUpdates = source.onBackpressureLatest();
        var fast = screenUpdates.test();
        var slow = screenUpdates.test(1L);

        var started = progress(0);
        var reading = progress(10);
        var writing = progress(30);
        var flushing = progress(70);
        var done = progress(100);

        source.onNext(started);
        source.onNext(reading);
        source.onNext(writing);
        source.onNext(flushing);

        fast.assertValues(started, reading, writing, flushing);
        slow.assertValues(started).assertNotComplete();

        slow.request(1L);
        slow.assertValues(started, flushing).assertNotComplete();

        source.onNext(done);
        source.onComplete();
        fast.assertResult(started, reading, writing, flushing, done);
        slow.assertValues(started, flushing).assertNotComplete().assertNoErrors();

        slow.request(1L);
        slow.assertResult(started, flushing, done);

        System.out.println("Fast view: 0%, 10%, 30%, 70%, 100%, complete");
        System.out.println("Slow view: 0%, 70%, 100%, complete after final request");
    }

    @Test
    void cancellingTheViewRemovesTheSubscriptionAndItsPendingProgress() {
        var source = PublishProcessor.<Progress>create();
        var view = source.onBackpressureLatest().test(0L);
        assertTrue(source.hasSubscribers());

        source.onNext(progress(70));
        view.assertNoValues();
        view.cancel();

        assertFalse(source.hasSubscribers());
        view.request(1L);
        view.assertNoValues().assertNotComplete().assertNoErrors();
    }

    private static Progress progress(int percent) {
        return new Progress("EXPORT-42", percent);
    }

    private record Progress(String exportId, int percent) {
    }
}
