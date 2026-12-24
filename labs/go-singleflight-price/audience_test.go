package price

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestPriceOverlapKeepsGuestAndMemberSeparate(t *testing.T) {
	const sku = "SKU-101"
	prices := map[string]int64{"public": 1050, "member": 0}
	for _, leader := range []string{"member", "public"} {
		t.Run(leader+"-first", func(t *testing.T) {
			other := "member"
			if leader == other {
				other = "public"
			}
			starts, hold := make(chan struct{}), make(chan struct{})
			release := sync.OnceFunc(func() { close(hold) })
			var firstReads, otherReads atomic.Int32
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				audience := r.URL.Query().Get("segment")
				value, valid := prices[audience]
				if r.URL.Query().Get("sku") != sku || !valid {
					http.Error(w, "unexpected quote request", http.StatusBadRequest)
					return
				}
				if audience == leader {
					if firstReads.Add(1) == 1 {
						close(starts)
					}
					select {
					case <-hold:
					case <-r.Context().Done():
						return
					}
				} else {
					otherReads.Add(1)
				}
				fmt.Fprintf(w, "{\"segment\":%q,\"priceCents\":%d}", audience, value)
			}))
			defer server.Close()
			defer release()
			endpoint, err := url.Parse(server.URL + "/quotes")
			if err != nil {
				t.Fatal(err)
			}
			loader := NewPriceLoader(server.Client(), *endpoint, 5*time.Second)
			ctx, cancel := context.WithTimeout(t.Context(), 4*time.Second)
			defer cancel()
			async := func(ctx context.Context, segment string) <-chan priceResult {
				ch := make(chan priceResult, 1)
				go func() {
					cents, err := loader.LoadScoped(ctx, sku, segment)
					ch <- priceResult{cents, err}
				}()
				return ch
			}
			first := async(ctx, leader)
			await(t, ctx, starts)
			joined := make(chan struct{}, 1)
			same := async(waitingContext{ctx, joined}, leader)
			await(t, ctx, joined)
			// The other segment must complete before the original HTTP response is released.
			if got := await(t, ctx, async(ctx, other)); got.err != nil || got.cents != prices[other] {
				t.Fatalf("other price segment %s: %+v", other, got)
			}
			release()
			for _, out := range []<-chan priceResult{first, same} {
				if got := await(t, ctx, out); got.err != nil || got.cents != prices[leader] {
					t.Fatalf("same segment %s: %+v", leader, got)
				}
			}
			if firstReads.Load() != 1 || otherReads.Load() != 1 {
				t.Fatalf("want one HTTP request per segment, got %d and %d", firstReads.Load(), otherReads.Load())
			}
			t.Log("3 simultaneous queries, 2 upstream requests; public=1050, member=0")
		})
	}
}

func TestPriceRejectsAbsentOrMismatchedQuoteScope(t *testing.T) {
	for _, payload := range []string{
		`{"segment":"member","priceCents":0}`,
		`{"priceCents":0}`,
	} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			fmt.Fprint(w, payload)
		}))
		endpoint, err := url.Parse(server.URL)
		if err != nil {
			server.Close()
			t.Fatal(err)
		}
		loader := NewPriceLoader(server.Client(), *endpoint, time.Second)
		_, err = loader.LoadScoped(t.Context(), "SKU-101", "public")
		server.Close()
		if err == nil {
			t.Fatalf("unexpected successful public quote: %s", payload)
		}
	}
}

func TestLegacyPriceRequiresUnsegmentedContract(t *testing.T) {
	for _, tc := range []struct {
		name, query, body string
		reads             int32
		ok                bool
	}{
		{"member-default", "segment=member", `{"priceCents":0}`, 0, false},
		{"duplicate-default", "segment=&segment=member", `{"priceCents":0}`, 0, false},
		{"member-response", "", `{"segment":"member","priceCents":0}`, 1, false},
		{"null-response", "", `{"segment":null,"priceCents":0}`, 1, false},
		{"public-response", "", `{"segment":"public","priceCents":1050}`, 1, false},
		{"legacy", "", `{"priceCents":1050}`, 1, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var reads atomic.Int32
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				reads.Add(1)
				fmt.Fprint(w, tc.body)
			}))
			defer server.Close()
			endpoint, err := url.Parse(server.URL)
			if err != nil {
				t.Fatal(err)
			}
			endpoint.RawQuery = tc.query
			loader := NewPriceLoader(server.Client(), *endpoint, 2*time.Second)
			cents, err := loader.Load(t.Context(), "SKU-101")
			if (err == nil) != tc.ok || (tc.ok && cents != 1050) || reads.Load() != tc.reads {
				t.Fatalf("legacy cents=%d err=%v HTTP=%d", cents, err, reads.Load())
			}
			t.Logf("accepted=%t HTTP=%d", err == nil, reads.Load())
		})
	}
}

func TestScopedPriceReplacesPresetSegments(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		q := r.URL.Query()
		if len(q["segment"]) != 1 || q.Get("segment") != "public" || q.Get("sku") != "SKU-101" || q.Get("currency") != "CNY" {
			http.Error(w, "wrong quote scope", http.StatusBadRequest)
			return
		}
		fmt.Fprint(w, `{"segment":"public","priceCents":1050}`)
	}))
	defer server.Close()
	endpoint, err := url.Parse(server.URL + "?segment=member&segment=&currency=CNY")
	if err != nil {
		t.Fatal(err)
	}
	loader := NewPriceLoader(server.Client(), *endpoint, 2*time.Second)
	cents, err := loader.LoadScoped(t.Context(), "SKU-101", "public")
	if err != nil || cents != 1050 {
		t.Fatalf("public cents=%d err=%v", cents, err)
	}
	t.Log("one public segment, currency=CNY, cents=1050")
}
