package carrierquota

import (
	"testing"
	"time"

	"golang.org/x/time/rate"
)

var start = time.Date(2026, time.December, 1, 2, 0, 0, 0, time.UTC)

func TestDeadlineRejectionReturnsQuotaToNextQuote(t *testing.T) {
	refunded := limiterWithFirstPermitUsed(t)
	kept := limiterWithFirstPermitUsed(t)

	if permit := ReserveQuote(refunded, start, start.Add(500*time.Millisecond)); permit != nil {
		t.Fatal("a quote that requires a 1s wait should not fit a 500ms deadline")
	}
	firstKept := kept.ReserveN(start, 1)
	assertDelay(t, firstKept, start, time.Second)

	nextRefunded := refunded.ReserveN(start, 1)
	nextKept := kept.ReserveN(start, 1)
	assertDelay(t, nextRefunded, start, time.Second)
	assertDelay(t, nextKept, start, 2*time.Second)
	t.Logf("next quote after deadline rejection: refunded=%s, kept=%s",
		nextRefunded.DelayFrom(start), nextKept.DelayFrom(start))
}

func TestAcceptedQuoteCanceledBeforeExecutionReturnsItsPermit(t *testing.T) {
	limiter := limiterWithFirstPermitUsed(t)
	permit := ReserveQuote(limiter, start, start.Add(time.Second))
	assertDelay(t, permit, start, time.Second)

	canceledAt := start.Add(250 * time.Millisecond)
	permit.CancelAt(canceledAt)
	next := ReserveQuote(limiter, canceledAt, start.Add(time.Second))
	assertDelay(t, next, canceledAt, 750*time.Millisecond)
	t.Logf("next quote after cancellation at +250ms: wait=%s", next.DelayFrom(canceledAt))
}

func limiterWithFirstPermitUsed(t *testing.T) *rate.Limiter {
	t.Helper()
	limiter := rate.NewLimiter(1, 1)
	if !limiter.AllowN(start, 1) {
		t.Fatal("a new limiter should have one immediately available permit")
	}
	return limiter
}

func assertDelay(t *testing.T, permit *rate.Reservation, now time.Time, want time.Duration) {
	t.Helper()
	if permit == nil || !permit.OK() {
		t.Fatal("expected an available reservation")
	}
	if delay := permit.DelayFrom(now); delay != want {
		t.Fatalf("wait time = %s, want %s", delay, want)
	}
}
