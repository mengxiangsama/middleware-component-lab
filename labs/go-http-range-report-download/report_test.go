package reportdownload

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
)

type snapshot struct {
	path string
	etag string
}

func TestResumeWarehouseReport(t *testing.T) {
	oldCSV := "shipment_id,fee_cents\nshipment-101,120\nshipment-102,90\n"
	newCSV := "shipment_id,fee_cents\nshipment-101,125\nshipment-102,90\nshipment-103,80\n"
	old := writeSnapshot(t, oldCSV)
	newReport := writeSnapshot(t, newCSV)

	var active atomic.Pointer[snapshot]
	active.Store(old)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /reports/shipments.csv", func(w http.ResponseWriter, r *http.Request) {
		report := active.Load()
		file, err := os.Open(report.path)
		if err != nil {
			http.Error(w, "report unavailable", http.StatusInternalServerError)
			return
		}
		defer file.Close()
		ServeReport(w, r, file, report.etag)
	})
	server := httptest.NewServer(mux)
	defer server.Close()
	client := server.Client()
	url := server.URL + "/reports/shipments.csv"

	const savedBytes = 29
	initial, err := client.Get(url)
	if err != nil {
		t.Fatal(err)
	}
	savedETag := initial.Header.Get("ETag")
	if initial.StatusCode != http.StatusOK || savedETag != old.etag {
		initial.Body.Close()
		t.Fatalf("initial download: HTTP %d ETag %q", initial.StatusCode, savedETag)
	}
	prefix := make([]byte, savedBytes)
	_, readErr := io.ReadFull(initial.Body, prefix)
	closeErr := initial.Body.Close()
	if err := errors.Join(readErr, closeErr); err != nil {
		t.Fatal(err)
	}

	t.Run("same version returns the remaining bytes", func(t *testing.T) {
		response, err := FetchTail(t.Context(), client, url, savedETag, savedBytes)
		if err != nil {
			t.Fatal(err)
		}
		tail := readResponse(t, response)
		if response.StatusCode != http.StatusPartialContent || string(prefix)+tail != oldCSV {
			t.Fatalf("resume returned HTTP %d and data %q", response.StatusCode, tail)
		}
		t.Logf("HTTP %d, %s; preserved %d bytes, downloaded %d bytes",
			response.StatusCode, response.Header.Get("Content-Range"), savedBytes, len(tail))
	})

	active.Store(newReport)
	t.Run("changed version returns a full replacement", func(t *testing.T) {
		response, err := FetchTail(t.Context(), client, url, savedETag, savedBytes)
		if err != nil {
			t.Fatal(err)
		}
		replacement := readResponse(t, response)
		if response.StatusCode != http.StatusOK || response.Header.Get("ETag") != newReport.etag || replacement != newCSV {
			t.Fatalf("replacement returned HTTP %d, ETag %q, data %q", response.StatusCode, response.Header.Get("ETag"), replacement)
		}
		t.Logf("HTTP %d, full new report %d bytes; new strong ETag", response.StatusCode, len(replacement))
	})

	t.Run("offset beyond the report is rejected", func(t *testing.T) {
		response, err := FetchTail(t.Context(), client, url, newReport.etag, int64(len(newCSV)+1))
		if response != nil {
			response.Body.Close()
			t.Fatal("expected no usable body for an invalid offset")
		}
		var status *RangeStatusError
		wantRange := fmt.Sprintf("bytes */%d", len(newCSV))
		if !errors.As(err, &status) || status.Code != http.StatusRequestedRangeNotSatisfiable || status.ContentRange != wantRange {
			t.Fatalf("invalid offset returned %v", err)
		}
		t.Logf("HTTP %d, %s", status.Code, status.ContentRange)
	})

	t.Run("unexpected range cannot be appended", func(t *testing.T) {
		bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("ETag", old.etag)
			w.Header().Set("Content-Range", "bytes 28-54/55")
			w.WriteHeader(http.StatusPartialContent)
			io.WriteString(w, oldCSV[28:])
		}))
		defer bad.Close()
		response, err := FetchTail(t.Context(), bad.Client(), bad.URL, savedETag, savedBytes)
		if err == nil || response != nil {
			t.Fatalf("misaligned range returned response %v, error %v", response, err)
		}
		t.Logf("HTTP 206 with offset 28 rejected when local offset is 29: %v", err)
	})
}

func writeSnapshot(t *testing.T, csv string) *snapshot {
	t.Helper()
	path := filepath.Join(t.TempDir(), "report.csv")
	if err := os.WriteFile(path, []byte(csv), 0o600); err != nil {
		t.Fatal(err)
	}
	return &snapshot{path: path, etag: fmt.Sprintf(`"%x"`, sha256.Sum256([]byte(csv)))}
}

func readResponse(t *testing.T, response *http.Response) string {
	t.Helper()
	body, readErr := io.ReadAll(response.Body)
	if err := errors.Join(readErr, response.Body.Close()); err != nil {
		t.Fatal(err)
	}
	return string(body)
}
