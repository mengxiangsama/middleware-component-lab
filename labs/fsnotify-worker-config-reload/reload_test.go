package workerconfig

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestAtomicConfigReloadKeepsLastValidSettings(t *testing.T) {
	path := filepath.Join(t.TempDir(), "worker.json")
	replaceConfig(t, path, `{"batch_size":16}`)

	ctx, cancel := context.WithTimeout(t.Context(), 6*time.Second)
	updates := make(chan Update, 16)
	finished := make(chan error, 1)
	go func() {
		defer close(finished)
		finished <- WatchConfig(ctx, path, updates)
	}()
	t.Cleanup(func() {
		cancel()
		select {
		case err := <-finished:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(time.Second):
			t.Error("config watcher did not stop")
		}
	})

	initial := awaitUpdate(t, ctx, updates, finished, func(update Update) bool {
		return update.Op == 0
	})
	if initial.Active.BatchSize != 16 || initial.Err != nil {
		t.Fatalf("expected initial batch_size=16, got %+v", initial)
	}
	t.Log("initial batch_size=16")

	replaceConfig(t, path, `{"batch_size":32}`)
	updated := awaitUpdate(t, ctx, updates, finished, func(update Update) bool {
		return update.Op != 0 && update.Err == nil && update.Active.BatchSize == 32
	})
	t.Logf("valid atomic replacement: %s event, active batch_size=%d", updated.Op, updated.Active.BatchSize)

	replaceConfig(t, path, `{"batch_size":`)
	rejected := awaitUpdate(t, ctx, updates, finished, func(update Update) bool {
		var syntaxError *json.SyntaxError
		return errors.As(update.Err, &syntaxError)
	})
	if rejected.Op == 0 || rejected.Active.BatchSize != 32 {
		t.Fatalf("invalid JSON changed active batch_size: %+v", rejected)
	}
	t.Logf("invalid atomic replacement: %s event, active batch_size=%d, %v",
		rejected.Op, rejected.Active.BatchSize, rejected.Err)

	replaceConfig(t, path, `{"batch_size":64}`)
	recovered := awaitUpdate(t, ctx, updates, finished, func(update Update) bool {
		return update.Op != 0 && update.Err == nil && update.Active.BatchSize == 64
	})
	t.Logf("next valid atomic replacement: %s event, active batch_size=%d",
		recovered.Op, recovered.Active.BatchSize)
}

func replaceConfig(t *testing.T, path, contents string) {
	t.Helper()
	staging, err := os.CreateTemp(filepath.Dir(path), "worker-stage-*")
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(staging.Name())
	_, writeErr := staging.WriteString(contents)
	closeErr := staging.Close()
	if writeErr != nil || closeErr != nil {
		t.Fatalf("stage config: write=%v close=%v", writeErr, closeErr)
	}
	if err := os.Rename(staging.Name(), path); err != nil {
		t.Fatal(err)
	}
}

func awaitUpdate(t *testing.T, ctx context.Context, updates <-chan Update,
	finished <-chan error, matches func(Update) bool) Update {
	t.Helper()
	for {
		select {
		case update := <-updates:
			if matches(update) {
				return update
			}
		case err := <-finished:
			t.Fatalf("watcher stopped before expected event: %v", err)
		case <-ctx.Done():
			t.Fatalf("expected config event did not arrive: %v", ctx.Err())
		}
	}
}
