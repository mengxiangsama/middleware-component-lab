package poll

import (
	"context"
	"time"
)

// Run starts no overlapping checks. check must honor ctx, including in I/O.
func Run(ctx context.Context, interval time.Duration, check func(context.Context) error) error {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-ticker.C:
			// Both channels can be ready. Do not launch known-canceled work.
			if err := ctx.Err(); err != nil {
				return err
			}
			if err := check(ctx); err != nil {
				return err
			}
		}
	}
}
