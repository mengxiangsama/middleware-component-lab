package stockworker

import (
	"context"
	"strings"
	"testing"
	"time"

	"go.uber.org/goleak"
)

func TestMain(m *testing.M) {
	goleak.VerifyTestMain(m)
}

func TestWorkerCancellationClearsLeak(t *testing.T) {
	baseline := goleak.IgnoreCurrent()
	testCtx, finish := context.WithTimeout(t.Context(), 4*time.Second)
	defer finish()
	workerCtx, cancelWorker := context.WithCancel(testCtx)
	defer cancelWorker()

	updates := make(chan Update)
	applied := make(chan Update, 1)
	done := make(chan struct{})
	go func() {
		defer close(done)
		RunStockWorker(workerCtx, updates, func(_ context.Context, update Update) {
			applied <- update
		})
	}()

	expected := Update{SKU: "warehouse-sku-101", OnHand: 17}
	select {
	case updates <- expected:
	case <-testCtx.Done():
		t.Fatal("worker did not accept the stock update")
	}
	select {
	case actual := <-applied:
		if actual != expected {
			t.Fatalf("worker applied %+v, want %+v", actual, expected)
		}
	case <-testCtx.Done():
		t.Fatal("worker did not apply the stock update")
	}

	// Simulate returning from the owning handler without shutting down the worker.
	leak := goleak.Find(baseline)
	if leak == nil || !strings.Contains(leak.Error(), ".RunStockWorker(") {
		t.Fatalf("goleak did not find the blocked stock worker: %v", leak)
	}
	t.Logf("stock update applied: %+v; goleak located the still-blocked RunStockWorker", expected)

	cancelWorker()
	select {
	case <-done:
	case <-testCtx.Done():
		t.Fatal("stock worker did not finish after cancellation")
	}
	if err := goleak.Find(baseline); err != nil {
		t.Fatalf("worker should be gone after cancellation and join: %v", err)
	}
	t.Log("worker exited after cancellation; no new goroutines detected")
}
