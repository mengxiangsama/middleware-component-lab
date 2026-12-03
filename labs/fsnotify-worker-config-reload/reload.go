package workerconfig

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"

	"github.com/fsnotify/fsnotify"
)

type Settings struct {
	BatchSize int `json:"batch_size"`
}

type Update struct {
	Active Settings
	Op     fsnotify.Op
	Err    error
}

// WatchConfig sends the initial settings and reload results until the context is canceled.
func WatchConfig(ctx context.Context, path string, updates chan<- Update) error {
	path, err := filepath.Abs(path)
	if err != nil {
		return err
	}
	watcher, err := fsnotify.NewWatcher()
	if err != nil {
		return err
	}
	defer watcher.Close()

	if err := watcher.Add(filepath.Dir(path)); err != nil {
		return err
	}
	active, err := loadSettings(path)
	if err != nil {
		return fmt.Errorf("initial config: %w", err)
	}
	if !report(ctx, updates, Update{Active: active}) {
		return nil
	}

	const reloadOps = fsnotify.Create | fsnotify.Write | fsnotify.Rename | fsnotify.Remove
	for {
		select {
		case <-ctx.Done():
			return nil
		case err, ok := <-watcher.Errors:
			if !ok {
				return nil
			}
			return fmt.Errorf("config directory watcher: %w", err)
		case event, ok := <-watcher.Events:
			if !ok {
				return nil
			}
			if filepath.Clean(event.Name) != path || event.Op&reloadOps == 0 {
				continue
			}
			next, err := loadSettings(path)
			if err == nil {
				active = next
			}
			if !report(ctx, updates, Update{Active: active, Op: event.Op, Err: err}) {
				return nil
			}
		}
	}
}

func loadSettings(path string) (Settings, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return Settings{}, err
	}
	var settings Settings
	if err := json.Unmarshal(data, &settings); err != nil {
		return Settings{}, fmt.Errorf("decode worker settings: %w", err)
	}
	if settings.BatchSize < 1 {
		return Settings{}, fmt.Errorf("batch_size must be positive")
	}
	return settings, nil
}

func report(ctx context.Context, updates chan<- Update, update Update) bool {
	select {
	case updates <- update:
		return true
	case <-ctx.Done():
		return false
	}
}
