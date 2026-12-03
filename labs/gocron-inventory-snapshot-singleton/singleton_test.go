package inventorysnapshot_test

import (
	"context"
	"sync/atomic"
	"testing"
	"time"

	"github.com/go-co-op/gocron/v2"
	"github.com/google/uuid"
)

type jobMonitor struct {
	ctx      context.Context
	statuses chan gocron.JobStatus
}

func (m jobMonitor) IncrementJob(_ uuid.UUID, _ string, _ []string, status gocron.JobStatus) {
	select {
	case m.statuses <- status:
	case <-m.ctx.Done():
	}
}

func (jobMonitor) RecordJobTiming(time.Time, time.Time, uuid.UUID, string, []string) {}

func TestBusyInventorySnapshotSkipsOverlappingRuns(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	monitor := jobMonitor{ctx: ctx, statuses: make(chan gocron.JobStatus, 16)}
	scheduler, err := gocron.NewScheduler(gocron.WithMonitor(monitor))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := scheduler.Shutdown(); err != nil {
			t.Error(err)
		}
	})

	firstStarted := make(chan struct{})
	releaseFirst := make(chan struct{})
	var calls atomic.Int32
	saved := make(chan int, 2)
	stock := []int{10, 7}
	_, err = scheduler.NewJob(
		gocron.DurationJob(100*time.Millisecond),
		gocron.NewTask(func(jobCtx context.Context) {
			if calls.Add(1) == 1 {
				close(firstStarted)
				select {
				case <-releaseFirst:
				case <-jobCtx.Done():
					return
				}
			}
			available := 0
			for _, quantity := range stock {
				available += quantity
			}
			select {
			case saved <- available:
			case <-jobCtx.Done():
			}
		}),
		gocron.WithName("warehouse-east-stock-snapshot"),
		gocron.WithSingletonMode(gocron.LimitModeReschedule),
		gocron.WithLimitedRuns(2),
	)
	if err != nil {
		t.Fatal(err)
	}
	scheduler.Start()

	receive(t, ctx, firstStarted, "first snapshot start")
	for range 2 {
		if status := receive(t, ctx, monitor.statuses, "skip status"); status != gocron.SingletonRescheduled {
			t.Fatalf("busy snapshot status %q, want %q", status, gocron.SingletonRescheduled)
		}
	}
	if got := calls.Load(); got != 1 || len(saved) != 0 {
		t.Fatalf("while first snapshot was blocked, task started %d times and stored %d results", got, len(saved))
	}
	t.Log("two overlapping ticks recorded singleton_rescheduled; task starts still 1")

	close(releaseFirst)
	completed := 0
	for completed < 2 {
		switch status := receive(t, ctx, monitor.statuses, "completed snapshot"); status {
		case gocron.Success:
			completed++
		case gocron.SingletonRescheduled:
			// A tick may arrive while the first run finishes.
		default:
			t.Fatalf("snapshot ended with status %q", status)
		}
	}

	first := receive(t, ctx, saved, "first stored snapshot")
	second := receive(t, ctx, saved, "second stored snapshot")
	if first != 17 || second != 17 || calls.Load() != 2 {
		t.Fatalf("stored %+v and %+v units, task starts %d", first, second, calls.Load())
	}
	t.Log("first snapshot finished and a later scheduled tick ran; stored totals 17 and 17")
}

func receive[T any](t *testing.T, ctx context.Context, events <-chan T, label string) T {
	t.Helper()
	select {
	case event := <-events:
		return event
	case <-ctx.Done():
		t.Fatalf("timed out waiting for %s", label)
		var zero T
		return zero
	}
}
