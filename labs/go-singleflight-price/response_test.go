package price

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sync/atomic"
	"testing"
	"time"
)

func TestAmbiguousQuoteRecovery(t *testing.T) {
	for _, tc := range []struct{ name, segment, body string }{
		{"mixed", "public", `{"segment":"member","segment":"public","priceCents":0}`},
		{"duplicate", "public", `{"segment":"public","priceCents":1050,"priceCents":0}`},
		{"escaped", "public", `{"segment":"public","priceCents":1050,"price\u0043ents":0}`},
		{"case", "public", `{"segment":"member","Segment":"public","priceCents":0}`},
		{"extra", "public", `{"segment":"public","priceCents":0} {"segment":"member","priceCents":1050}`},
		{"legacy", "", "{\"priceCents\":0}trailing"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var calls atomic.Int32
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if calls.Add(1) == 1 {
					fmt.Fprint(w, tc.body)
					return
				}
				if tc.segment == "" {
					fmt.Fprint(w, `{"priceCents":1050}`)
					return
				}
				fmt.Fprintln(w, `{"extra":{"segment":"note"},"priceCents":1050,"segment":"public"}`)
			}))
			defer server.Close()
			endpoint, err := url.Parse(server.URL)
			if err != nil {
				t.Fatal(err)
			}
			loader := NewPriceLoader(server.Client(), *endpoint, 3*time.Second)
			load := func() (int64, error) {
				if tc.segment == "" {
					return loader.Load(context.Background(), "sku")
				}
				return loader.LoadScoped(context.Background(), "sku", tc.segment)
			}
			if cents, err := load(); err == nil {
				t.Fatalf("accepted ambiguous cents=%d", cents)
			}
			if cents, err := load(); err != nil || cents != 1050 || calls.Load() != 2 {
				t.Fatalf("retry cents=%d err=%v HTTP=%d", cents, err, calls.Load())
			}
			t.Log("rejected then recovered cents=1050 HTTP=2")
		})
	}
}
