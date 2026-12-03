package shipmentlogs

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/golang/snappy"
	"github.com/grafana/loki/pkg/push"
)

const labels = `{service="shipment-worker", warehouse="wh-shanghai"}`

func TestShipmentLogsReachLokiEndpoint(t *testing.T) {
	binary := os.Getenv("ALLOY_BIN")
	if binary == "" {
		t.Fatal("set ALLOY_BIN to the absolute path of a native Alloy executable")
	}

	ctx, cancel := context.WithTimeout(t.Context(), 25*time.Second)
	defer cancel()
	directory := t.TempDir()
	logPath := filepath.Join(directory, "shipment.log")
	if err := os.WriteFile(logPath, nil, 0600); err != nil {
		t.Fatal(err)
	}
	writes := make(chan push.PushRequest, 4)
	receiver := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		receivePush(w, r, writes)
	}))
	defer receiver.Close()

	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	address := listener.Addr().String()
	if err := listener.Close(); err != nil {
		t.Fatal(err)
	}

	agentLog, err := os.Create(filepath.Join(directory, "alloy.log"))
	if err != nil {
		t.Fatal(err)
	}
	defer agentLog.Close()
	alloy := exec.CommandContext(ctx, binary, "run",
		"--server.http.listen-addr="+address,
		"--storage.path="+filepath.Join(directory, "state"),
		"--disable-reporting", "shipment.alloy")
	alloy.Env = append(os.Environ(),
		"ALLOY_LAB_LOG_PATH="+logPath,
		"ALLOY_LAB_LOKI_URL="+receiver.URL+"/loki/api/v1/push")
	alloy.Stdout, alloy.Stderr = agentLog, agentLog
	if err := alloy.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		_ = alloy.Process.Signal(os.Interrupt)
		_ = alloy.Wait()
		if t.Failed() {
			contents, _ := os.ReadFile(agentLog.Name())
			t.Logf("Alloy output:\n%s", contents)
		}
	}()

	waitUntilReady(t, ctx, "http://"+address+"/-/ready")
	t.Log("Alloy ready with an empty temporary log and new positions directory")
	for _, line := range []string{
		"event=shipment_received shipment_id=S101",
		"event=shipment_dispatched shipment_id=S102",
	} {
		appendLine(t, logPath, line)
		select {
		case request := <-writes:
			if len(request.Streams) != 1 {
				t.Fatalf("expected one stream, got %d", len(request.Streams))
			}
			stream := request.Streams[0]
			if stream.Labels != labels {
				t.Fatalf("expected labels %s, got %s", labels, stream.Labels)
			}
			if len(stream.Entries) != 1 || stream.Entries[0].Line != line {
				t.Fatalf("expected one entry with line %q, got %+v", line, stream.Entries)
			}
			t.Logf("Loki push %s %s", stream.Labels, stream.Entries[0].Line)
		case <-ctx.Done():
			t.Fatalf("timed out waiting for %q: %v", line, ctx.Err())
		}
	}
}

func receivePush(w http.ResponseWriter, r *http.Request, writes chan<- push.PushRequest) {
	if r.Method != http.MethodPost || r.URL.Path != "/loki/api/v1/push" {
		http.NotFound(w, r)
		return
	}
	if r.Header.Get("Content-Type") != "application/x-protobuf" {
		http.Error(w, "expected application/x-protobuf", http.StatusUnsupportedMediaType)
		return
	}
	compressed, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	data, err := snappy.Decode(nil, compressed)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	var request push.PushRequest
	if err := request.Unmarshal(data); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	select {
	case writes <- request:
		w.WriteHeader(http.StatusNoContent)
	default:
		http.Error(w, "too many fixture writes", http.StatusServiceUnavailable)
	}
}

func waitUntilReady(t *testing.T, ctx context.Context, url string) {
	t.Helper()
	client := &http.Client{Timeout: 300 * time.Millisecond, Transport: &http.Transport{}}
	defer client.CloseIdleConnections()
	clock := time.NewTicker(75 * time.Millisecond)
	defer clock.Stop()
	for {
		request, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
		if err != nil {
			t.Fatal(err)
		}
		response, err := client.Do(request)
		if err == nil {
			response.Body.Close()
			if response.StatusCode == http.StatusOK {
				return
			}
		}
		select {
		case <-ctx.Done():
			t.Fatalf("Alloy was not ready: %v", ctx.Err())
		case <-clock.C:
		}
	}
}

func appendLine(t *testing.T, path string, line string) {
	t.Helper()
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_APPEND, 0)
	if err != nil {
		t.Fatal(err)
	}
	_, writeErr := fmt.Fprintln(file, line)
	closeErr := file.Close()
	if writeErr != nil || closeErr != nil {
		t.Fatalf("append log entry: write=%v, close=%v", writeErr, closeErr)
	}
}
