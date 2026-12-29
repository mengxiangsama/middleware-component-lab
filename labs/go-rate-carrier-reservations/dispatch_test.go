package carrierquota

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"golang.org/x/time/rate"
)

func TestQuoteDispatch(t *testing.T) {
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		io.WriteString(w, "1250")
	}))
	defer server.Close()
	client := server.Client()
	send := func(ctx context.Context) error {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, server.URL, nil)
		if err != nil {
			return err
		}
		resp, err := client.Do(req)
		if err != nil {
			return err
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(resp.Body)
		if err != nil || resp.StatusCode != 200 || string(body) != "1250" {
			return errors.New("bad quote")
		}
		return nil
	}

	// The next slot fits the whole 6s deadline, but leaves less than 3s.
	limiter := rate.NewLimiter(rate.Every(5*time.Second), 1)
	limiter.Allow()
	ctx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
	defer cancel()
	if err := DispatchQuote(ctx, limiter, 3*time.Second, send); !errors.Is(err, ErrBudget) || calls.Load() != 0 || limiter.Tokens() < 0 {
		t.Fatalf("budget gate: err=%v calls=%d tokens=%f", err, calls.Load(), limiter.Tokens())
	}
	t.Log("slot 5s, deadline 6s, response budget 3s: rejected, HTTP=0")

	waiting, stop := context.WithTimeout(context.Background(), 15*time.Second)
	defer stop()
	done := make(chan error, 1)
	go func() { done <- DispatchQuote(waiting, limiter, time.Second, send) }()
	until := time.Now().Add(2 * time.Second)
	for limiter.Tokens() >= 0 {
		if time.Now().After(until) {
			stop()
			<-done
			t.Fatal("no pending reservation")
		}
		time.Sleep(time.Millisecond)
	}
	stop()
	if err := <-done; !errors.Is(err, context.Canceled) || limiter.Tokens() < 0 || calls.Load() != 0 {
		t.Fatalf("cancel: err=%v calls=%d tokens=%f", err, calls.Load(), limiter.Tokens())
	}
	t.Log("pending quote canceled: reservation returned, HTTP=0")

	next, finish := context.WithTimeout(context.Background(), 9*time.Second)
	defer finish()
	if err := DispatchQuote(next, limiter, 2*time.Second, send); err != nil || calls.Load() != 1 {
		t.Fatalf("next quote: err=%v calls=%d", err, calls.Load())
	}
	t.Log("next quote: HTTP=1, cents=1250")
}
