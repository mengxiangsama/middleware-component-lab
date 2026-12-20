package reportdownload

import (
	"context"
	"crypto/sha256"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

const prefix = "shipment_id,fee_cents\nshipment-101,120\n"
const report = prefix + "shipment-102,90\n"

func manifest(data string) Manifest {
	return Manifest{Size: int64(len(data)), SHA256: sha256.Sum256([]byte(data))}
}

func cents(t *testing.T, data string) int {
	t.Helper()
	rows, err := csv.NewReader(strings.NewReader(data)).ReadAll()
	if err != nil || len(rows) != 3 {
		t.Fatalf("CSV rows: %v %v", rows, err)
	}
	total := 0
	for _, row := range rows[1:] {
		n, err := strconv.Atoi(row[1])
		if err != nil {
			t.Fatal(err)
		}
		total += n
	}
	return total
}

func checkFile(t *testing.T, path, want string) {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil || string(data) != want {
		t.Fatalf("%s: got %q, %v, want %q", filepath.Base(path), data, err, want)
	}
}

func checkClean(t *testing.T, dir string) {
	t.Helper()
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range entries {
		if strings.HasPrefix(e.Name(), ".report-") {
			t.Fatal("unremoved candidate")
		}
	}
}

func absent(t *testing.T, path string) {
	t.Helper()
	if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expected no destination, got %v", err)
	}
}

func TestPinnedReport(t *testing.T) {
	dir := t.TempDir()
	part := filepath.Join(dir, "report.part")
	dest := filepath.Join(dir, "report.csv")
	changed := strings.Replace(report, "120", "125", 1)
	broken := strings.Replace(prefix, "120", "920", 1)
	want := manifest(report)
	var calls atomic.Int32
	service := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.URL.Path != "/fresh" {
			if r.Header.Get("If-Range") != want.etag() || r.Header.Get("Range") != fmt.Sprintf("bytes=%d-", len(prefix)) {
				t.Errorf("missing pinned validators")
				http.Error(w, "range", 400)
				return
			}
		} else if r.Header.Get("Range") != "" || r.Header.Get("If-Range") != "" {
			t.Error("unexpected partial request")
		}
		switch r.URL.Path {
		case "/changed":
			ServeReport(w, r, strings.NewReader(changed), manifest(changed).etag())
		case "/stale-header":
			w.Header().Set("ETag", want.etag())
			io.WriteString(w, changed) // right length, wrong bytes
		case "/gone":
			w.Header().Set("Content-Range", "bytes */20")
			w.WriteHeader(http.StatusRequestedRangeNotSatisfiable)
		case "/ignored":
			w.Header().Set("ETag", want.etag())
			io.WriteString(w, report)
		case "/bad-tail", "/short", "/duplicate":
			tail := report[len(prefix):]
			w.Header().Set("ETag", want.etag())
			w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", len(prefix), len(report)-1, len(report)))
			w.Header().Set("Content-Length", strconv.Itoa(len(tail)))
			switch r.URL.Path {
			case "/short":
				tail = tail[:4]
			case "/bad-tail":
				tail = strings.Replace(tail, "90", "99", 1)
			case "/duplicate":
				w.Header().Add("ETag", manifest(changed).etag())
			}
			w.WriteHeader(206)
			io.WriteString(w, tail)
		default:
			ServeReport(w, r, strings.NewReader(report), want.etag())
		}
	}))
	defer service.Close()
	fetchPart := func(route string) error {
		return DownloadPinned(t.Context(), service.Client(), service.URL+route, part, dest, want)
	}
	writePart := func(s string) {
		if err := os.WriteFile(part, []byte(s), 0600); err != nil {
			t.Fatal(err)
		}
	}

	// Same length as the saved prefix, but the first fee is no longer 120.
	writePart(broken)
	res, err := FetchTail(t.Context(), service.Client(), service.URL+"/resume", want.etag(), int64(len(broken)))
	if err != nil {
		t.Fatal(err)
	}
	combined := broken + readResponse(t, res)
	if res.StatusCode != 206 || len(combined) != len(report) || cents(t, combined) != 1010 {
		t.Fatal("control did not expose the wrong total")
	}
	t.Logf("CONTROL HTTP 206 header checks pass, %d bytes, wrong fee=%d instead of %d", len(combined), cents(t, combined), cents(t, report))

	for _, tc := range []struct {
		route, data string
		cause       error
	}{
		{"/resume", broken, ErrIntegrity},
		{"/bad-tail", prefix, ErrIntegrity},
		{"/short", prefix, io.ErrUnexpectedEOF},
		{"/changed", prefix, ErrVersion},
		{"/stale-header", prefix, ErrIntegrity},
		{"/duplicate", prefix, nil},
	} {
		writePart(tc.data)
		err := fetchPart(tc.route)
		if err == nil || (tc.cause != nil && !errors.Is(err, tc.cause)) {
			t.Fatalf("%s: %v", tc.route, err)
		}
		absent(t, dest)
		checkFile(t, part, tc.data)
		checkClean(t, dir)
	}
	var status *RangeStatusError
	if err := fetchPart("/gone"); !errors.As(err, &status) || status.Code != 416 || status.ContentRange != "bytes */20" {
		t.Fatalf("unexpected range status: %v", err)
	}
	absent(t, dest)
	checkFile(t, part, prefix)
	checkClean(t, dir)
	t.Log("rejected bad prefix, bad tail, short body, new version, stale header, duplicate ETag and 416; partial preserved")
	if err := fetchPart("/resume"); err != nil {
		t.Fatal(err)
	}
	checkFile(t, dest, report)
	checkFile(t, part, prefix)
	before := calls.Load()
	if err := fetchPart("/changed"); err != nil || calls.Load() != before {
		t.Fatal("replay fetched another version", err)
	}
	t.Logf("retry: HTTP 206 prefix=%d tail=%d, published %d cents; replay without request", len(prefix), len(report)-len(prefix), cents(t, report))

	writePart(broken)
	full := filepath.Join(dir, "full.csv")
	if err := DownloadPinned(t.Context(), service.Client(), service.URL+"/ignored", part, full, want); err != nil {
		t.Fatal(err)
	}
	checkFile(t, full, report)
	checkFile(t, part, broken)
	if err := DownloadPinned(t.Context(), service.Client(), service.URL+"/fresh", "", filepath.Join(dir, "fresh.csv"), want); err != nil {
		t.Fatal(err)
	}
	checkFile(t, filepath.Join(dir, "fresh.csv"), report)
	t.Log("same-version 200 uses only the full body; fresh GET bypasses a damaged prefix")

	before = calls.Load()
	local := filepath.Join(dir, "local.csv")
	writePart(changed)
	if err := DownloadPinned(t.Context(), service.Client(), service.URL, part, local, want); !errors.Is(err, ErrIntegrity) {
		t.Fatal(err)
	}
	absent(t, local)
	writePart(report)
	if err := DownloadPinned(t.Context(), service.Client(), service.URL, part, local, want); err != nil {
		t.Fatal(err)
	}
	checkFile(t, local, report)
	if err := DownloadPinned(t.Context(), service.Client(), service.URL, "", dest, manifest(changed)); !errors.Is(err, ErrConflict) {
		t.Fatal(err)
	}
	checkFile(t, dest, report)
	if calls.Load() != before {
		t.Fatal("unexpected network request")
	}
	checkClean(t, dir)
	t.Log("complete local copy verified, different destination version refused without overwrite")
}

func TestCompetingPublishers(t *testing.T) {
	for _, different := range []bool{false, true} {
		t.Run(fmt.Sprintf("different=%v", different), func(t *testing.T) {
			dir := t.TempDir()
			dst := filepath.Join(dir, "final.csv")
			versions := [2]string{report, report}
			if different {
				versions[1] = strings.Replace(report, "90", "98", 1)
			}
			ready := make(chan struct{}, 2)
			release := make(chan struct{})
			service := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				v := versions[0]
				if r.URL.Path == "/1" {
					v = versions[1]
				}
				ready <- struct{}{}
				select {
				case <-release:
				case <-r.Context().Done():
					return
				}
				ServeReport(w, r, strings.NewReader(v), manifest(v).etag())
			}))
			defer service.Close()
			ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
			defer cancel()
			result := [2]chan error{make(chan error, 1), make(chan error, 1)}
			for i, v := range versions {
				go func() {
					result[i] <- DownloadPinned(ctx, service.Client(), service.URL+"/"+strconv.Itoa(i), "", dst, manifest(v))
				}()
			}
			for range versions {
				select {
				case <-ready:
				case <-ctx.Done():
					t.Fatal("both publishers must enter before release")
				}
			}
			absent(t, dst)
			close(release)
			successes, conflicts := 0, 0
			for i, ch := range result {
				err := <-ch
				switch {
				case err == nil:
					successes++
					checkFile(t, dst, versions[i])
				case errors.Is(err, ErrConflict):
					conflicts++
				default:
					t.Fatal(err)
				}
			}
			if (different && (successes != 1 || conflicts != 1)) || (!different && successes != 2) {
				t.Fatal(successes, conflicts)
			}
			checkClean(t, dir)
			t.Logf("different=%v accepted=%d conflicts=%d, one verified file", different, successes, conflicts)
		})
	}
}
