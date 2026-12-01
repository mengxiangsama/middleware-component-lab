package price

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestSharesOnePriceReadAndLetsAWaiterCancel(t *testing.T) {
	const sku = "SKU-101"
	firstStarted := make(chan struct{})
	releaseFirst := make(chan struct{})
	release := sync.OnceFunc(func() { close(releaseFirst) })
	var upstreamReads atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodGet || request.URL.Path != "/price" || request.URL.Query().Get("sku") != sku {
			http.Error(writer, "unexpected request", http.StatusBadRequest)
			return
		}

		price := 1290
		if upstreamReads.Add(1) == 1 {
			price = 1280
			close(firstStarted)
			select {
			case <-releaseFirst:
			case <-request.Context().Done():
				return
			}
		}
		writer.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(writer, "{\"priceCents\":%d}", price)
	}))
	defer server.Close()
	defer release()

	endpoint, err := url.Parse(server.URL + "/price")
	if err != nil {
		t.Fatal(err)
	}
	loader := NewPriceLoader(server.Client(), *endpoint, 5*time.Second)
	testContext, cancelTest := context.WithTimeout(t.Context(), 4*time.Second)
	defer cancelTest()

	firstContext, cancelFirst := context.WithCancel(testContext)
	defer cancelFirst()
	first := loadAsync(firstContext, loader, sku)
	await(t, testContext, firstStarted)

	secondWaiting := make(chan struct{}, 1)
	second := loadAsync(waitingContext{testContext, secondWaiting}, loader, sku)
	await(t, testContext, secondWaiting)

	thirdWaiting := make(chan struct{}, 1)
	third := loadAsync(waitingContext{testContext, thirdWaiting}, loader, sku)
	await(t, testContext, thirdWaiting)
	cancelFirst()
	if result := await(t, testContext, first); !errors.Is(result.err, context.Canceled) {
		t.Fatalf("canceled wait: want context.Canceled, got %v", result.err)
	}
	if reads := upstreamReads.Load(); reads != 1 {
		t.Fatalf("upstream reads before releasing the first response: want 1, got %d", reads)
	}

	release()
	secondResult := await(t, testContext, second)
	thirdResult := await(t, testContext, third)
	if secondResult.err != nil || thirdResult.err != nil || secondResult.cents != 1280 || thirdResult.cents != 1280 {
		t.Fatalf("shared quote: want 1280 cents for both callers, got %+v and %+v", secondResult, thirdResult)
	}
	if reads := upstreamReads.Load(); reads != 1 {
		t.Fatalf("upstream reads for the overlapping callers: want 1, got %d", reads)
	}

	price, err := loader.Load(testContext, sku)
	if err != nil || price != 1290 || upstreamReads.Load() != 2 {
		t.Fatalf("fresh read: want 1290 cents and 2 total reads, got %d cents, %d reads, error %v",
			price, upstreamReads.Load(), err)
	}
	t.Log("first caller canceled, two waiters got 1280 cents with 1 upstream read, later read got 1290 cents")
}

// Done signals the test once Load has registered with singleflight and is preparing to wait.
type waitingContext struct {
	context.Context
	waiting chan<- struct{}
}

func (ctx waitingContext) Done() <-chan struct{} {
	select {
	case ctx.waiting <- struct{}{}:
	default:
	}
	return ctx.Context.Done()
}

type priceResult struct {
	cents int64
	err   error
}

func loadAsync(ctx context.Context, loader *PriceLoader, sku string) <-chan priceResult {
	result := make(chan priceResult, 1)
	go func() {
		cents, err := loader.Load(ctx, sku)
		result <- priceResult{cents, err}
	}()
	return result
}

func await[T any](t *testing.T, ctx context.Context, ready <-chan T) T {
	t.Helper()
	select {
	case value := <-ready:
		return value
	case <-ctx.Done():
		t.Fatalf("waiting for test event: %v", ctx.Err())
		var zero T
		return zero
	}
}
