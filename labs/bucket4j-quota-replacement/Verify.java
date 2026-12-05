import io.github.bucket4j.*;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicLong;

class Verify {
    static final class Clock implements TimeMeter {
        final AtomicLong t=new AtomicLong();
        public long currentTimeNanos(){return t.get();}
        public boolean isWallClockBased(){return false;}
        void advance(Duration delta){t.addAndGet(delta.toNanos());}
    }
    static Bandwidth perMinute(long burst) {
        return Bandwidth.builder().capacity(burst).refillGreedy(burst,Duration.ofMinutes(1)).id("quotes-minute").build();
    }
    static BucketConfiguration settings(long capacity) {
        return BucketConfiguration.builder().addLimit(perMinute(capacity)).build();
    }
    static void eq(long got,long want) {
        if(got!=want) throw new AssertionError("wanted "+want+", got "+got);
    }
    static void check(boolean pass){if(!pass) throw new AssertionError("quota state mismatch");}
    static void replace(TokensInheritanceStrategy strategy,long oldSpend,long budget) {
        Clock clock=new Clock();
        Bucket b=Bucket.builder().withCustomTimePrecision(clock).addLimit(perMinute(100)).build();
        check(b.tryConsume(oldSpend));
        eq(b.getAvailableTokens(),100-oldSpend);
        b.replaceConfiguration(settings(20),strategy);
        eq(b.getAvailableTokens(),budget);
        check(b.tryConsume(budget));
        check(!b.tryConsume(1));
        clock.advance(Duration.ofSeconds(2).plusMillis(999));
        check(!b.tryConsume(1));
        clock.advance(Duration.ofMillis(1));
        check(b.tryConsume(1));
        check(!b.tryConsume(1));
    }
    public static void main(String[] args) {
        replace(TokensInheritanceStrategy.RESET,95,20);
        replace(TokensInheritanceStrategy.AS_IS,95,5);
        replace(TokensInheritanceStrategy.PROPORTIONALLY,95,1);
        replace(TokensInheritanceStrategy.AS_IS,50,20); // clamp leftover above new capacity
        replace(TokensInheritanceStrategy.PROPORTIONALLY,50,10);
        System.out.println("capacity 100→20, five tokens left: RESET=20, AS_IS=5, PROPORTIONALLY=1");
        System.out.println("50 left clamps to 20 (AS_IS) or scales to 10; empty new bucket refills at 3s");
    }
}
