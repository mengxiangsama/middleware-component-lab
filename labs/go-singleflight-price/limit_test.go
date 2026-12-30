package price

import (
	"compress/gzip"
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestQuoteBodyBudget(t *testing.T) {
	const limit = 64 * 1024
	const zero = `{"sku":"0012","segment":"public","priceCents":0}`
	exact := zero + strings.Repeat(" ", limit-len(zero))
	for _, mode := range []string{"boundary", "chunked", "gzip"} {
		t.Run(mode, func(t *testing.T) {
			var calls atomic.Int32
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if calls.Add(1) > 1 {
					fmt.Fprint(w, `{"sku":"0012","segment":"public","priceCents":1050}`)
					return
				}
				switch mode {
				case "boundary":
					fmt.Fprint(w, exact)
				case "chunked":
					w.(http.Flusher).Flush()
					fmt.Fprint(w, exact+" ")
				case "gzip":
					w.Header().Set("Content-Encoding", "gzip")
					z := gzip.NewWriter(w)
					fmt.Fprint(z, strings.TrimSuffix(zero, "}")+`,"extra":"`+strings.Repeat("x", limit)+`"}`)
					if err := z.Close(); err != nil {
						t.Error(err)
					}
				}
			}))
			defer srv.Close()
			endpoint, err := url.Parse(srv.URL)
			if err != nil {
				t.Fatal(err)
			}
			loader := NewSKUPriceLoader(srv.Client(), *endpoint, 3*time.Second)
			load := func() (int64, error) { return loader.LoadScoped(context.Background(), "0012", "public") }
			cents, err := load()
			if mode == "boundary" {
				if err != nil || cents != 0 {
					t.Fatalf("exact limit: %d %v", cents, err)
				}
				t.Log("65536 bytes accepted: 0 cents")
				return
			}
			if err != errQuoteTooLarge {
				t.Fatalf("oversized %s: %d cents, %v", mode, cents, err)
			}
			cents, err = load()
			if err != nil || cents != 1050 || calls.Load() != 2 {
				t.Fatalf("retry: %d %v calls=%d", cents, err, calls.Load())
			}
			t.Logf("%s rejected then recovered: 1050 cents, HTTP=2", mode)
		})
	}
}
