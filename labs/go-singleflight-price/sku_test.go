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

func TestQuoteSKU(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		strict     bool
	}{
		{"legacyWrong", `{"sku":"12","priceCents":0}`, false},
		{"scopedWrong", `{"sku":"12","segment":"public","priceCents":0}`, false},
		{"alias", `{"SKU":"12","segment":"public","priceCents":0}`, false},
		{"null", `{"sku":null,"segment":"public","priceCents":0}`, false},
		{"numeric", `{"sku":12,"segment":"public","priceCents":0}`, false},
		{"duplicate", `{"sku":"12","s\u006bu":"0012","segment":"public","priceCents":0}`, true},
		{"missing", `{"segment":"public","priceCents":0}`, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var calls atomic.Int32
			legacy := tc.name == "legacyWrong"
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Query().Get("sku") != "0012" {
					t.Error("wrong request SKU")
				}
				if calls.Add(1) == 1 {
					fmt.Fprint(w, tc.body)
					return
				}
				if legacy {
					fmt.Fprint(w, `{"sku":"0012","priceCents":1050}`)
					return
				}
				fmt.Fprint(w, `{"sku":"0012","segment":"public","priceCents":1050}`)
			}))
			defer server.Close()
			endpoint, err := url.Parse(server.URL)
			if err != nil {
				t.Fatal(err)
			}
			loader := NewPriceLoader(server.Client(), *endpoint, 3*time.Second)
			if tc.strict {
				loader = NewSKUPriceLoader(server.Client(), *endpoint, 3*time.Second)
			}
			load := func() (int64, error) {
				if legacy {
					return loader.Load(context.Background(), "0012")
				}
				return loader.LoadScoped(context.Background(), "0012", "public")
			}
			if cents, err := load(); err == nil {
				t.Fatalf("accepted unverified quote cents=%d", cents)
			}
			if cents, err := load(); err != nil || cents != 1050 || calls.Load() != 2 {
				t.Fatalf("retry cents=%d err=%v HTTP=%d", cents, err, calls.Load())
			}
			t.Log("rejected then recovered SKU=0012 cents=1050 HTTP=2")
		})
	}
}

func TestStrictQuoteKeepsZero(t *testing.T) {
	var calls atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) == 1 {
			fmt.Fprint(w, `{"priceCents":0}`)
			return
		}
		fmt.Fprint(w, `{"sku":"0012","priceCents":0}`)
	}))
	defer server.Close()
	endpoint, err := url.Parse(server.URL)
	if err != nil {
		t.Fatal(err)
	}
	loader := NewSKUPriceLoader(server.Client(), *endpoint, 3*time.Second)
	for _, sku := range []string{"", "  ", "\uFFFD"} {
		if _, err := loader.Load(context.Background(), sku); err == nil {
			t.Error("invalid SKU accepted")
		}
	}
	if calls.Load() != 0 {
		t.Fatal("invalid SKU reached upstream")
	}
	if _, err := loader.Load(context.Background(), "0012"); err == nil {
		t.Fatal("missing echo accepted")
	}
	if cents, err := loader.Load(context.Background(), "0012"); err != nil || cents != 0 {
		t.Fatalf("valid zero cents=%d err=%v", cents, err)
	}
}
