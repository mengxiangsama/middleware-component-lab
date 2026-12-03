package carrierquota

import (
	"time"

	"golang.org/x/time/rate"
)

// ReserveQuote returns a permit whose scheduled time fits the quote deadline.
func ReserveQuote(limiter *rate.Limiter, now, deadline time.Time) *rate.Reservation {
	if deadline.Before(now) {
		return nil
	}
	reservation := limiter.ReserveN(now, 1)
	if !reservation.OK() || reservation.DelayFrom(now) > deadline.Sub(now) {
		reservation.CancelAt(now)
		return nil
	}
	return reservation
}
