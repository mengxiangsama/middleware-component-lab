package quotes

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"testing"
	"time"
)

// buyer --h2--> forwarding proxy --h2--> checkout --h2--> warehouse gateway
// Each hop must keep one TLS connection across old, live and retry.
func TestHTTP2QuoteProxy(t *testing.T) {
	for _, cause := range []string{"buyer-cancel", "proxy-deadline", "parent-deadline", "checkout-deadline", "west-missing", "response-aborted"} {
		t.Run(cause, func(t *testing.T) {
			started, stopped := make(chan string, 8), make(chan string, 8)
			failWest, release := make(chan struct{}), make(chan struct{})
			gateway := warehouseH2(t, started, stopped, failWest, release)
			events := make(chan ProxyEvent, 8)
			oldDone := make(chan error, 1)
			paths := []string{"/old", "/live", "/retry"}
			const quick, normal = 800 * time.Millisecond, 15 * time.Second

			mux := http.NewServeMux()
			for _, path := range paths {
				budget := normal
				if path == "/old" && cause == "checkout-deadline" {
					budget = quick
				}
				route := []Warehouse{{"east", gateway.URL + path + "/east"}, {"west", gateway.URL + path + "/west"}}
				checkout := CheckoutHandler(gateway.Client(), route, budget)
				mux.HandleFunc("GET "+path, func(w http.ResponseWriter, r *http.Request) {
					if path == "/old" && cause == "response-aborted" {
						// Drop the checkout response before the proxy gets headers.
						lost := httptest.NewRecorder()
						checkout.ServeHTTP(lost, r)
						if lost.Code != 502 || lost.Body.String() != "incomplete shipping quote\n" {
							t.Errorf("unexpected dropped response: %d %s", lost.Code, lost.Body)
						}
						oldDone <- r.Context().Err()
						panic(http.ErrAbortHandler)
					}
					checkout.ServeHTTP(w, r)
					if path == "/old" {
						oldDone <- r.Context().Err()
					}
				})
			}
			entry := singleH2(t, mux, 3)
			origin, err := url.Parse(entry.URL)
			if err != nil {
				t.Fatal(err)
			}
			front := http.NewServeMux()
			for _, path := range paths {
				budget := normal
				if path == "/old" && cause == "proxy-deadline" {
					budget = quick
				}
				handler := QuoteProxy(origin, entry.Client().Transport, budget, func(e ProxyEvent) {
					events <- e
				})
				front.HandleFunc("GET "+path, func(w http.ResponseWriter, r *http.Request) {
					if path == "/old" && cause == "parent-deadline" {
						ctx, cancel := context.WithTimeout(r.Context(), quick)
						defer cancel()
						r = r.WithContext(ctx)
					}
					handler.ServeHTTP(w, r)
				})
			}
			proxy := singleH2(t, front, 3)
			oldCtx, cancelOld := context.WithCancel(t.Context())
			defer cancelOld()
			old := askH2(t, oldCtx, proxy, "/old")
			expectPair(t, started, "/old")
			live := askH2(t, t.Context(), proxy, "/live")
			expectPair(t, started, "/live")
			select {
			case e := <-events:
				t.Fatalf("proxy decided too early: %+v", e)
			case path := <-stopped:
				t.Fatalf("canceled before both checkouts were pending: %s", path)
			default:
			}

			var want h2Result
			var decision ProxyEvent
			var checkoutErr error
			switch cause {
			case "buyer-cancel":
				cancelOld()
				decision = ProxyEvent{"/old", "request-canceled", 0}
				checkoutErr = context.Canceled
			case "proxy-deadline":
				want = h2Result{504, "quote proxy deadline exceeded", "no-store", nil}
				decision = ProxyEvent{"/old", "proxy-deadline", 504}
				checkoutErr = context.Canceled
			case "parent-deadline":
				want = h2Result{504, "request deadline exceeded", "no-store", nil}
				decision = ProxyEvent{"/old", "parent-deadline", 504}
				checkoutErr = context.Canceled
			case "checkout-deadline":
				want = h2Result{504, "quote deadline exceeded", "no-store", nil}
				decision = ProxyEvent{"/old", "checkout-headers", 504}
			case "west-missing":
				close(failWest)
				want = h2Result{502, "incomplete shipping quote", "no-store", nil}
				decision = ProxyEvent{"/old", "checkout-headers", 502}
			case "response-aborted":
				close(failWest)
				want = h2Result{502, "quote forwarding failed", "no-store", nil}
				decision = ProxyEvent{"/old", "forward-error", 502}
			}
			got := awaitH2(t, old, "old response")
			if cause == "buyer-cancel" {
				if !errors.Is(got.err, context.Canceled) || got.status != 0 {
					t.Fatalf("buyer did not observe cancellation: %+v", got)
				}
			} else if got != want {
				t.Fatalf("old response: got %+v, want %+v", got, want)
			}
			if e := awaitH2(t, events, "decision"); e != decision {
				t.Fatalf("proxy decision: got %+v, want %+v", e, decision)
			}
			if err := awaitH2(t, oldDone, "checkout context"); !errors.Is(err, checkoutErr) {
				t.Fatalf("checkout context: got %v, want %v", err, checkoutErr)
			}
			stoppedCount := 2
			if decision.Status == 502 {
				if path := awaitH2(t, stopped, "incomplete sibling"); path != "/old/east" {
					t.Fatalf("expected old east to stop, got %s", path)
				}
				stoppedCount = 1
			} else {
				expectPair(t, stopped, "/old")
			}
			select {
			case path := <-stopped:
				t.Fatalf("unexpected cancellation: %s", path)
			case result := <-live:
				t.Fatalf("other checkout ended before release: %+v", result)
			default:
			}
			close(release)
			check := func(path string, result h2Result, body string) {
				t.Helper()
				if result != (h2Result{200, body, "no-store", nil}) {
					t.Fatalf("%s wrong price: %+v", path, result)
				}
				if e := awaitH2(t, events, path); e != (ProxyEvent{path, "checkout-headers", 200}) {
					t.Fatalf("%s wrong decision: %+v", path, e)
				}
			}
			check("/live", awaitH2(t, live, "live"), `{"cents":10100}`)
			check("/retry", awaitH2(t, askH2(t, t.Context(), proxy, "/retry"), "new price"), `{"cents":5300}`)
			t.Logf("%s: status=%d source=%s checkoutCanceled=%t stopped=%d live=10100 retry=5300",
				cause, got.status, decision.Source, checkoutErr != nil, stoppedCount)
		})
	}
}

func TestHTTP2QuoteProxyBodyCutoff(t *testing.T) {
	// The upstream sends valid JSON but does not finish the old HTTP/2 stream.
	gateway := singleH2(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/old/east":
			io.WriteString(w, `{"cents":4900}`)
		case "/old/west":
			io.WriteString(w, `{"cents":5200}`)
		case "/retry/east":
			io.WriteString(w, `{"cents":5300}`)
		case "/retry/west":
			io.WriteString(w, `{"cents":0}`)
		default:
			t.Errorf("unexpected route %s", r.URL.Path)
			http.NotFound(w, r)
		}
	}), 4)
	aborted := make(chan error, 1)
	mux := http.NewServeMux()
	for _, path := range []string{"/old", "/retry"} {
		route := []Warehouse{{"east", gateway.URL + path + "/east"}, {"west", gateway.URL + path + "/west"}}
		checkout := CheckoutHandler(gateway.Client(), route, 10*time.Second)
		mux.HandleFunc("GET "+path, func(w http.ResponseWriter, r *http.Request) {
			checkout.ServeHTTP(w, r)
			if path == "/old" {
				if err := http.NewResponseController(w).Flush(); err != nil {
					t.Error(err)
					return
				}
				select {
				case <-r.Context().Done():
					aborted <- r.Context().Err()
				case <-t.Context().Done():
				}
			}
		})
	}
	entry := singleH2(t, mux, 2)
	origin, err := url.Parse(entry.URL)
	if err != nil {
		t.Fatal(err)
	}
	events := make(chan ProxyEvent, 4)
	proxy := singleH2(t, QuoteProxy(origin, entry.Client().Transport, 800*time.Millisecond,
		func(e ProxyEvent) { events <- e }), 2)
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "GET", proxy.URL+"/old", nil)
	if err != nil {
		t.Fatal(err)
	}
	res, err := proxy.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	var received bytes.Buffer
	quote, err := readQuote(io.TeeReader(res.Body, &received))
	if res.StatusCode != 200 || res.Header.Get("Cache-Control") != "no-store" ||
		received.String() != "{\"cents\":10100}\n" || err == nil || quote != (Quote{}) || ctx.Err() != nil {
		t.Fatalf("expected rejected 200 before buyer deadline: %d %q %+v %v %v", res.StatusCode, received.String(), quote, err, ctx.Err())
	}
	if got := awaitH2(t, events, "old headers"); got != (ProxyEvent{"/old", "checkout-headers", 200}) {
		t.Fatalf("old headers: %+v", got)
	}
	if !errors.Is(awaitH2(t, aborted, "upstream stream cancellation"), context.Canceled) {
		t.Fatal("checkout did not observe the cutoff")
	}
	fresh := awaitH2(t, askH2(t, ctx, proxy, "/retry"), "new price")
	if fresh != (h2Result{200, `{"cents":5300}`, "no-store", nil}) {
		t.Fatalf("new quote: %+v", fresh)
	}
	if got := awaitH2(t, events, "retry headers"); got != (ProxyEvent{"/retry", "checkout-headers", 200}) {
		t.Fatalf("retry headers: %+v", got)
	}
	t.Log("body cutoff: status=200 JSON=10100 rejected on read error; checkout canceled; retry=5300")
}
