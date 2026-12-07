import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Flow;
import java.util.concurrent.SubmissionPublisher;

class Verify {
    record StockChanged(String eventId, int units) {}
    static class View implements Flow.Subscriber<StockChanged> {
        final String name;
        final boolean fast;
        final List<String> seen = new ArrayList<>();
        Flow.Subscription subscription;
        View(String name, boolean fast) { this.name = name; this.fast = fast; }
        public void onSubscribe(Flow.Subscription value) {
            subscription = value;
            if (fast) value.request(Long.MAX_VALUE);
        }
        public void onNext(StockChanged event) { seen.add(event.eventId()); }
        public void onComplete() {}
        public void onError(Throwable failure) { throw new AssertionError(failure); }
    }

    static void expect(boolean ok, String detail) {
        if (!ok) throw new AssertionError(detail);
    }

    public static void main(String[] args) {
        var fast = new View("current-stock-view", true);
        var slow = new View("audit-view", false);
        var dropped = new ArrayList<String>();
        try (var publisher = new SubmissionPublisher<StockChanged>(Runnable::run, 1)) {
            publisher.subscribe(fast);
            publisher.subscribe(slow);
            java.util.function.BiPredicate<Flow.Subscriber<? super StockChanged>, StockChanged> onDrop =
                (view, event) -> {
                    dropped.add(((View) view).name + ":" + event.eventId());
                    return false;
                };
            var first = new StockChanged("rev-1", 7);
            var second = new StockChanged("rev-2", 5);
            expect(publisher.offer(first, onDrop) >= 0, "first event accepted");
            int partial = publisher.offer(second, onDrop);
            expect(partial == -1, "exactly one receiver drops");
            expect(fast.seen.equals(List.of("rev-1", "rev-2")) && slow.seen.isEmpty(),
                   "other subscriber already handled the second event");
            expect(dropped.equals(List.of("audit-view:rev-2")), "which receiver dropped");
            // Demonstrate why retrying the entire broadcast is not a repair.
            expect(publisher.offer(second, onDrop) == -1, "slow view still has no demand");
            slow.subscription.request(1);
            expect(fast.seen.equals(List.of("rev-1", "rev-2", "rev-2")), "blind retry duplicated delivery");
            expect(slow.seen.equals(List.of("rev-1")), "slow view never got rev-2");
            System.out.println("offer=" + partial + " dropped=" + dropped);
            System.out.println("fast=" + fast.seen + " slow=" + slow.seen);
        }
    }
}
