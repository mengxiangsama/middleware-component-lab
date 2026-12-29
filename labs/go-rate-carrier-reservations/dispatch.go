package carrierquota

import (
	"context"
	"errors"
	"time"

	"golang.org/x/time/rate"
)

var ErrBudget = errors.New("quote needs a deadline, a positive response budget and an available slot")

// DispatchQuote gates a single attempt. send must respect the original context.
func DispatchQuote(ctx context.Context, limiter *rate.Limiter, budget time.Duration, send func(context.Context) error) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	deadline, ok := ctx.Deadline()
	if !ok || budget <= 0 {
		return ErrBudget
	}
	latest := deadline.Add(-budget)
	now := time.Now()
	if !now.Before(latest) {
		return ErrBudget
	}
	permit := ReserveQuote(limiter, now, latest)
	if permit == nil {
		return ErrBudget
	}
	if wait := permit.DelayFrom(time.Now()); wait > 0 {
		timer := time.NewTimer(wait)
		defer timer.Stop()
		select {
		case <-ctx.Done():
			permit.CancelAt(time.Now())
			return ctx.Err()
		case <-timer.C:
		}
	}
	// Scheduler delay can consume the response budget even for a valid slot.
	if err := ctx.Err(); err != nil {
		return err
	}
	if time.Now().After(latest) {
		return ErrBudget
	}
	return send(ctx)
}
