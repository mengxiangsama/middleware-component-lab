package quotes

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// Count actual accepts. A replacement TCP connection or an HTTP/1.1 fallback
// must fail the experiment even if the totals happen to be right.
func singleH2(t *testing.T, handler http.Handler, want int32) *httptest.Server {
	t.Helper()
	var connections, requests atomic.Int32
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if r.ProtoMajor != 2 || r.TLS == nil || r.TLS.NegotiatedProtocol != "h2" {
			t.Errorf("expected TLS h2 on %s, got %s", r.URL.Path, r.Proto)
			http.Error(w, "expected h2", 500)
			return
		}
		handler.ServeHTTP(w, r)
	}))
	server.Config.ConnContext = func(ctx context.Context, _ net.Conn) context.Context {
		connections.Add(1)
		return ctx
	}
	server.EnableHTTP2 = true
	server.StartTLS()
	server.Client().Transport.(*http.Transport).MaxConnsPerHost = 1
	t.Cleanup(func() {
		server.Close()
		t.Logf("TLS h2: requests=%d, accepted connections=%d", requests.Load(), connections.Load())
		if connections.Load() != 1 || requests.Load() != want {
			t.Errorf("want %d requests on one connection, got %d on %d", want, requests.Load(), connections.Load())
		}
	})
	return server
}

type h2Result struct {
	status int
	body   string
	cache  string
	err    error
}

func askH2(t *testing.T, ctx context.Context, server *httptest.Server, path string) <-chan h2Result {
	t.Helper()
	req, err := http.NewRequestWithContext(ctx, "GET", server.URL+path, nil)
	if err != nil {
		t.Fatal(err)
	}
	answer := make(chan h2Result, 1)
	go func() {
		res, err := server.Client().Do(req)
		if err != nil {
			answer <- h2Result{err: err}
			return
		}
		defer res.Body.Close()
		body, err := io.ReadAll(res.Body)
		answer <- h2Result{res.StatusCode, strings.TrimSpace(string(body)), res.Header.Get("Cache-Control"), err}
	}()
	return answer
}

func awaitH2[T any](t *testing.T, events <-chan T, description string) T {
	t.Helper()
	select {
	case event := <-events:
		return event
	case <-time.After(3 * time.Second):
		t.Fatalf("did not observe %s", description)
		var zero T
		return zero
	}
}

// One trusted warehouse gateway serves both routes on one connection.
func warehouseH2(t *testing.T, started, stopped chan<- string, failWest, release <-chan struct{}) *httptest.Server {
	return singleH2(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path := r.URL.Path
		var ready <-chan struct{}
		var body string
		switch path {
		case "/old/east":
			io.WriteString(w, `{"cents":9800}`)
			if err := http.NewResponseController(w).Flush(); err != nil {
				t.Error(err)
				return
			}
			// Leave ready nil: no end of body until cancellation.
		case "/old/west":
			ready, body = failWest, `{}`
		case "/live/east":
			ready, body = release, `{"cents":4900}`
		case "/live/west":
			ready, body = release, `{"cents":5200}`
		case "/retry/east":
			io.WriteString(w, `{"cents":5300}`)
			return
		case "/retry/west":
			io.WriteString(w, `{"cents":0}`)
			return
		default:
			t.Errorf("unknown route %s", path)
			return
		}
		started <- path
		select {
		case <-r.Context().Done():
			stopped <- path // recorded before the handler returns
		case <-ready:
			io.WriteString(w, body)
		case <-t.Context().Done():
		}
	}), 6)
}

func TestHTTP2QuoteIsolation(t *testing.T) {
	for _, cause := range []string{"buyer-cancel", "west-missing"} {
		t.Run(cause, func(t *testing.T) {
			started, stopped := make(chan string, 8), make(chan string, 8)
			failWest, release := make(chan struct{}), make(chan struct{})
			gateway := warehouseH2(t, started, stopped, failWest, release)

			oldDone := make(chan error, 1)
			mux := http.NewServeMux()
			for _, path := range []string{"/old", "/live", "/retry"} {
				route := []Warehouse{{"east", gateway.URL + path + "/east"}, {"west", gateway.URL + path + "/west"}}
				checkout := CheckoutHandler(gateway.Client(), route, 15*time.Second)
				mux.HandleFunc("GET "+path, func(w http.ResponseWriter, r *http.Request) {
					checkout.ServeHTTP(w, r)
					if path == "/old" {
						oldDone <- r.Context().Err()
					}
				})
			}
			entry := singleH2(t, mux, 3)
			oldCtx, cancelOld := context.WithCancel(t.Context())
			defer cancelOld()
			old := askH2(t, oldCtx, entry, "/old")
			expectPair := func(events <-chan string, prefix string) {
				t.Helper()
				a := awaitH2(t, events, prefix)
				b := awaitH2(t, events, prefix)
				if a > b {
					a, b = b, a
				}
				if a != prefix+"/east" || b != prefix+"/west" {
					t.Fatalf("unexpected pair: %s, %s", a, b)
				}
			}
			expectPair(started, "/old")
			live := askH2(t, t.Context(), entry, "/live")
			expectPair(started, "/live")
			select {
			case path := <-stopped:
				t.Fatalf("early cancellation: %s", path)
			default:
			}
			if cause == "buyer-cancel" {
				cancelOld()
				result := awaitH2(t, old, "buyer cancellation")
				if !errors.Is(result.err, context.Canceled) || result.status != 0 {
					t.Fatalf("unexpected buyer response: %+v", result)
				}
				if !errors.Is(awaitH2(t, oldDone, "old request canceled"), context.Canceled) {
					t.Fatal("old checkout lost the cancellation")
				}
				expectPair(stopped, "/old")
				t.Log("buyer canceled old quote, checkout and both old warehouse requests canceled")
			} else {
				close(failWest)
				if result := awaitH2(t, old, "missing quote"); result != (h2Result{502, "incomplete shipping quote", "no-store", nil}) {
					t.Fatalf("missing quote: %+v", result)
				}
				if awaitH2(t, oldDone, "old request completed") != nil || awaitH2(t, stopped, "sibling canceled") != "/old/east" {
					t.Fatal("expected only the incomplete east response to be canceled")
				}
				t.Log("old west 200 {} -> checkout 502, only old east canceled")
			}
			select {
			case path := <-stopped:
				t.Fatalf("unexpected cancellation: %s", path)
			case result := <-live:
				t.Fatalf("other checkout ended before release: %+v", result)
			default:
			}
			close(release)
			check := func(result h2Result, cents int) {
				t.Helper()
				if result != (h2Result{200, fmt.Sprintf(`{"cents":%d}`, cents), "no-store", nil}) {
					t.Fatalf("expected %d cents, got %+v", cents, result)
				}
			}
			check(awaitH2(t, live, "other checkout"), 10100)
			check(awaitH2(t, askH2(t, t.Context(), entry, "/retry"), "fresh quote"), 5300)
			t.Log("live 4900+5200=10100; fresh 5300+0=5300")
		})
	}
}
