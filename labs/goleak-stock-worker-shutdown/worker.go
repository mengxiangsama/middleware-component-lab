package stockworker

import "context"

// Update is a local warehouse stock count sent to the background worker.
type Update struct {
	SKU    string
	OnHand int
}

// RunStockWorker processes updates until its owner cancels the context or
// closes the input. The apply callback uses the same context for its own work.
func RunStockWorker(ctx context.Context, updates <-chan Update, apply func(context.Context, Update)) {
	for {
		select {
		case <-ctx.Done():
			return
		case update, open := <-updates:
			if !open {
				return
			}
			apply(ctx, update)
		}
	}
}
