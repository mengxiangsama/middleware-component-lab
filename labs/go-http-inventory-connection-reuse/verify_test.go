package inventory

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/http/httptrace"
	"sync/atomic"
	"testing"
	"time"
)

const budget = 128 * 1024

func TestInventoryConnectionReuse(t *testing.T) {
	var accepted atomic.Int32
	var requests atomic.Int32
	body := bytes.Repeat([]byte("x"), 64*1024)
	origin := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		w.Header().Set("X-Inventory-Status", "ready")
		w.Header().Set("Content-Length", fmt.Sprint(len(body)))
		if r.Method != "HEAD" {
			_, _ = w.Write(body)
		}
	}))
	origin.Config.ConnState = func(_ net.Conn, state http.ConnState) {
		if state == http.StateNew {
			accepted.Add(1)
		}
	}
	origin.Start()
	defer origin.Close()

	trip := func(client *http.Client, method string, read bool) bool {
		t.Helper()
		reused := make(chan bool, 1)
		ctx := httptrace.WithClientTrace(context.Background(), &httptrace.ClientTrace{
			GotConn: func(info httptrace.GotConnInfo) { reused <- info.Reused },
		})
		req, err := http.NewRequestWithContext(ctx, method, origin.URL, nil)
		if err != nil {
			t.Fatal(err)
		}
		res, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		if res.Proto != "HTTP/1.1" || res.StatusCode != 200 || res.Header.Get("X-Inventory-Status") != "ready" {
			t.Fatalf("unexpected response: %s %d", res.Proto, res.StatusCode)
		}
		if read {
			n, err := io.Copy(io.Discard, io.LimitReader(res.Body, budget+1))
			expect := int64(len(body))
			if method == "HEAD" {
				expect = 0
			}
			if err != nil || n != expect || n > budget {
				t.Fatalf("bounded read: %d/%d %v", n, expect, err)
			}
		}
		select {
		case v := <-reused:
			return v
		default:
			t.Fatal("no GotConn event")
			return false
		}
	}
	for _, tc := range []struct {
		method string
		read   bool
		reuse  bool
	}{{"GET", false, false}, {"GET", true, true}, {"HEAD", true, true}} {
		tr := &http.Transport{MaxIdleConnsPerHost: 1}
		client := &http.Client{Transport: tr, Timeout: 3 * time.Second}
		if trip(client, tc.method, tc.read) {
			t.Fatal("fresh transport unexpectedly reused a connection")
		}
		if actual := trip(client, tc.method, tc.read); actual != tc.reuse {
			t.Fatalf("%+v: connection reuse observed=%v", tc, actual)
		}
		tr.CloseIdleConnections()
	}
	if accepted.Load() != 4 || requests.Load() != 6 {
		t.Fatalf("expected four connections for six requests, got %d/%d", accepted.Load(), requests.Load())
	}
	t.Log("GET close before reading: two connections; bounded GET through EOF and HEAD: one each")
}
