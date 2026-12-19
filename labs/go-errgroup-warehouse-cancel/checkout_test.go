package quotes

import (
	"context"
	"fmt"
	"io"
	"math"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func checkCheckout(t *testing.T, server *httptest.Server, status int, want string) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, server.URL+"/quote", nil)
	if err != nil {
		t.Fatal(err)
	}
	res, err := server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	body, err := io.ReadAll(res.Body)
	if err != nil || res.StatusCode != status || strings.TrimSpace(string(body)) != want || res.Header.Get("Cache-Control") != "no-store" {
		t.Fatalf("checkout: status=%d body=%.90q err=%v", res.StatusCode, body, err)
	}
}

func TestRequiredAmounts(t *testing.T) {
	east := quoteEndpoint(4900)
	defer east.Close()
	invalid := []string{
		`{}`, `null`, `{"cents":null}`, `{"Cents":21}`, `{"cents":-1}`,
		`{"cents":"0"}`, `{"cents":0.1}`, `{"cents":1e3}`, `{"cents":9223372036854775808}`,
		`{"cents":23,"cents":0}`, `{"cents":7,"currency":"USD"}`, `{"cents":0}{}`,
		`{"cents":0}garbage`, `{"cents":0`, `{"cents":0}` + strings.Repeat(" ", maxQuoteBytes),
	}
	for _, body := range invalid {
		west := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { io.WriteString(w, body) }))
		quotes, err := FetchQuotes(t.Context(), east.Client(), []Warehouse{{"east", east.URL}, {"west", west.URL}})
		west.Close()
		if err == nil || quotes != nil {
			t.Fatalf("accepted %.64q: %v", body, quotes)
		}
	}
	for _, route := range [][]Warehouse{nil, {{" ", east.URL}}, {{"east", east.URL}, {"east ", east.URL}}} {
		if prices, err := FetchQuotes(t.Context(), east.Client(), route); err == nil || prices != nil {
			t.Fatal("invalid route accepted")
		}
	}
	zero := quoteEndpoint(0)
	defer zero.Close()
	huge := quoteEndpoint(math.MaxInt)
	defer huge.Close()
	for _, tc := range []struct {
		url    string
		status int
		want   string
	}{
		{zero.URL, 200, `{"cents":4900}`},
		{huge.URL, 502, "shipping total out of range"},
	} {
		checkout := httptest.NewServer(CheckoutHandler(east.Client(), []Warehouse{{"east", east.URL}, {"west", tc.url}}, 3*time.Second))
		defer checkout.Close()
		checkCheckout(t, checkout, tc.status, tc.want)
	}
	t.Logf("rejected %d invalid 200 bodies, 3 invalid routes and sum overflow; 4900 + explicit 0 = 4900", len(invalid))
}

func observe(t *testing.T, ch <-chan struct{}, event string) {
	t.Helper()
	select {
	case <-ch:
	case <-time.After(2 * time.Second):
		t.Fatalf("missing %s", event)
	}
}

// On its first call a warehouse either waits before headers or flushes a
// complete JSON value but keeps the HTTP body open. Subsequent calls succeed.
func stalledWarehouse(t *testing.T, cents int, flush bool) (*httptest.Server, <-chan struct{}, <-chan struct{}) {
	started, canceled := make(chan struct{}), make(chan struct{})
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) > 1 {
			fmt.Fprintf(w, `{"cents":%d}`, cents)
			return
		}
		if flush {
			fmt.Fprintf(w, `{"cents":%d}`, cents)
			if err := http.NewResponseController(w).Flush(); err != nil {
				t.Error(err)
				return
			}
		}
		close(started)
		select {
		case <-r.Context().Done():
			close(canceled)
		case <-time.After(10 * time.Second):
			t.Error("warehouse watchdog expired")
		}
	}))
	t.Cleanup(server.Close)
	return server, started, canceled
}

func TestMissingAmountCancelsSibling(t *testing.T) {
	east, started, canceled := stalledWarehouse(t, 4900, false)
	west := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-started:
			io.WriteString(w, `{}`)
		case <-r.Context().Done():
		}
	}))
	defer west.Close()
	checkout := httptest.NewServer(CheckoutHandler(east.Client(), []Warehouse{{"east", east.URL}, {"west", west.URL}}, 5*time.Second))
	defer checkout.Close()
	checkCheckout(t, checkout, 502, "incomplete shipping quote")
	observe(t, canceled, "east cancellation")
	t.Log("west 200 {} -> 502, no partial quote, east canceled")
}

func TestCallerDisconnect(t *testing.T) {
	east, eastStarted, eastCanceled := stalledWarehouse(t, 4900, true)
	west, westStarted, westCanceled := stalledWarehouse(t, 5200, false)
	checkout := httptest.NewServer(CheckoutHandler(east.Client(), []Warehouse{{"east", east.URL}, {"west", west.URL}}, 15*time.Second))
	defer checkout.Close()
	addr := checkout.Listener.Addr().String()
	conn, err := net.DialTimeout("tcp", addr, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if _, err := fmt.Fprintf(conn, "GET /quote HTTP/1.1\r\nHost: %s\r\n\r\n", addr); err != nil {
		t.Fatal(err)
	}
	observe(t, eastStarted, "east flushed body")
	observe(t, westStarted, "west awaiting headers")
	// Reuse the handler while the first customer's two requests are still in flight.
	checkCheckout(t, checkout, 200, `{"cents":10100}`)
	select {
	case <-eastCanceled:
		t.Fatal("east ended before caller disconnect")
	case <-westCanceled:
		t.Fatal("west ended before caller disconnect")
	default:
	}
	if err := conn.Close(); err != nil {
		t.Fatal(err)
	}
	observe(t, eastCanceled, "east cancellation")
	observe(t, westCanceled, "west cancellation")
	checkCheckout(t, checkout, 200, `{"cents":10100}`)
	t.Log("parallel request 10100; caller TCP closed -> east body and west headers canceled; next request 10100")
}

func TestIncompleteBodyDeadline(t *testing.T) {
	east, started, canceled := stalledWarehouse(t, 4900, true)
	west := quoteEndpoint(5200)
	defer west.Close()
	checkout := httptest.NewServer(CheckoutHandler(east.Client(), []Warehouse{{"east", east.URL}, {"west", west.URL}}, 800*time.Millisecond))
	defer checkout.Close()
	checkCheckout(t, checkout, 504, "quote deadline exceeded")
	observe(t, started, "east flushed body")
	observe(t, canceled, "east cancellation")
	checkCheckout(t, checkout, 200, `{"cents":10100}`)
	t.Log("valid JSON without HTTP body end -> 504, east canceled; next request 10100")
}
