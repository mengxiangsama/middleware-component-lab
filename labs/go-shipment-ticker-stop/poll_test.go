package poll

import (
	"context"
	"errors"
	"reflect"
	"testing"
	"time"
)

func TestStopDoesNotClose(t *testing.T) {
	ticker := time.NewTicker(time.Hour)
	defer ticker.Stop()
	ticker.Stop()
	select {
	case _, ok := <-ticker.C:
		t.Fatalf("stopped ticker unexpectedly received; open=%t", ok)
	case <-time.After(25 * time.Millisecond):
		t.Log("waiting for ticker.C to close would leave the poller blocked")
	}
}

func TestCancelsInFlightBeforePublishingCandidate(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	inFlight := make(chan struct{})
	done := make(chan error, 1)
	published := []string{"shipment-report-v1"}
	attempts := 0
	go func() {
		done <- Run(ctx, 2*time.Millisecond, func(ctx context.Context) error {
			attempts++
			if attempts != 1 {
				return errors.New("unexpected second poll")
			}
			candidate := "shipment-report-v2"
			close(inFlight)
			// Simulated adapter finishing verification; this channel never arrives.
			ready := make(chan struct{})
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-ready:
				published = append(published, candidate)
				return nil
			}
		})
	}()
	select {
	case <-inFlight:
	case <-time.After(2 * time.Second):
		t.Fatal("poll never entered")
	}
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) || attempts != 1 {
			t.Fatalf("shutdown err=%v, attempts=%d", err, attempts)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("worker did not terminate after cancel")
	}
	if !reflect.DeepEqual(published, []string{"shipment-report-v1"}) {
		t.Fatalf("unexpected report versions: %v", published)
	}
	t.Log("worker joined; only existing report v1 is published")
}

func TestCancelBeforeFirstTick(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	got := Run(ctx, time.Hour, func(context.Context) error {
		t.Fatal("canceled poll should not call adapter")
		return nil
	})
	if !errors.Is(got, context.Canceled) {
		t.Fatalf("got %v", got)
	}
}
