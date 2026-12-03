package sampling

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"reflect"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
)

func TestSamplesRepeatedCarrierTimeoutsByLevelAndMessage(t *testing.T) {
	var logs bytes.Buffer
	clock := &testClock{now: time.Unix(2_000_000, 0)}
	var emitted, dropped int
	encoderConfig := zap.NewProductionEncoderConfig()
	encoderConfig.TimeKey = ""
	jsonCore := zapcore.NewCore(zapcore.NewJSONEncoder(encoderConfig), zapcore.AddSync(&logs), zap.WarnLevel)
	sampled := zapcore.NewSamplerWithOptions(jsonCore, time.Second, 2, 3,
		zapcore.SamplerHook(func(_ zapcore.Entry, decision zapcore.SamplingDecision) {
			if decision&zapcore.LogDropped != 0 {
				dropped++
			}
			if decision&zapcore.LogSampled != 0 {
				emitted++
			}
		}),
	)
	logger := zap.New(sampled, zap.WithClock(clock))

	for attempt := 1; attempt <= 8; attempt++ {
		warehouse := "east"
		if attempt%2 == 0 {
			warehouse = "west"
		}
		logger.Warn("carrier timeout", zap.Int("attempt", attempt), zap.String("warehouse", warehouse))
	}
	logger.Error("carrier timeout", zap.Int("attempt", 9), zap.String("warehouse", "west"))
	logger.Warn("carrier refused quote", zap.Int("attempt", 10), zap.String("warehouse", "east"))
	clock.now = clock.now.Add(1100 * time.Millisecond)
	logger.Warn("carrier timeout", zap.Int("attempt", 11), zap.String("warehouse", "west"))

	got := decodeEntries(t, &logs)
	want := []entry{
		{"warn", "carrier timeout", 1, "east"},
		{"warn", "carrier timeout", 2, "west"},
		{"warn", "carrier timeout", 5, "east"},
		{"warn", "carrier timeout", 8, "west"},
		{"error", "carrier timeout", 9, "west"},
		{"warn", "carrier refused quote", 10, "east"},
		{"warn", "carrier timeout", 11, "west"},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("sampled JSON entries = %+v, want %+v", got, want)
	}
	if emitted != 7 || dropped != 4 {
		t.Fatalf("sampling hook saw %d emitted and %d dropped, want 7 and 4", emitted, dropped)
	}
	t.Logf("written entries: %+v; dropped: %d", got, dropped)
}

type entry struct {
	Level     string `json:"level"`
	Message   string `json:"msg"`
	Attempt   int    `json:"attempt"`
	Warehouse string `json:"warehouse"`
}

func decodeEntries(t *testing.T, source io.Reader) []entry {
	t.Helper()
	decoder := json.NewDecoder(source)
	var entries []entry
	for {
		var next entry
		err := decoder.Decode(&next)
		if errors.Is(err, io.EOF) {
			return entries
		}
		if err != nil {
			t.Fatal(err)
		}
		entries = append(entries, next)
	}
}

type testClock struct {
	now time.Time
}

func (clock *testClock) Now() time.Time {
	return clock.now
}

func (clock *testClock) NewTicker(period time.Duration) *time.Ticker {
	return time.NewTicker(period)
}
