package price

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"golang.org/x/sync/singleflight"
)

// This endpoint returns a single small quote, including optional metadata.
const maxQuoteBytes = 64 << 10

var errQuoteTooLarge = errors.New("price response exceeds 64 KiB")

type PriceLoader struct {
	requireSKU      bool
	calls           singleflight.Group
	client          *http.Client
	endpoint        url.URL
	upstreamTimeout time.Duration
}

func NewPriceLoader(client *http.Client, endpoint url.URL, upstreamTimeout time.Duration) *PriceLoader {
	return &PriceLoader{client: client, endpoint: endpoint, upstreamTimeout: upstreamTimeout}
}

// NewSKUPriceLoader requires the upstream to echo the requested SKU.
// Its singleflight group is independent of loaders accepting older responses.
func NewSKUPriceLoader(client *http.Client, endpoint url.URL, upstreamTimeout time.Duration) *PriceLoader {
	loader := NewPriceLoader(client, endpoint, upstreamTimeout)
	loader.requireSKU = true
	return loader
}

// Load is for legacy price services with no segment dimension. Use LoadScoped for tiered prices.
func (loader *PriceLoader) Load(ctx context.Context, sku string) (int64, error) {
	return loader.load(ctx, sku, "")
}

// LoadScoped shares quotes only within an already authorized pricing segment.
// It does not authenticate a caller or grant access to the member segment.
func (loader *PriceLoader) LoadScoped(ctx context.Context, sku, segment string) (int64, error) {
	if segment != "public" && segment != "member" {
		return 0, fmt.Errorf("unknown pricing segment")
	}
	return loader.load(ctx, sku, segment)
}

func (loader *PriceLoader) load(ctx context.Context, sku, segment string) (int64, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}

	if strings.TrimSpace(sku) == "" || strings.ContainsRune(sku, '\uFFFD') {
		return 0, fmt.Errorf("invalid SKU")
	}
	key := url.Values{"sku": {sku}, "segment": {segment}}.Encode()
	result := loader.calls.DoChan(key, func() (any, error) {
		return loader.fetchPrice(sku, segment)
	})
	select {
	case <-ctx.Done():
		return 0, ctx.Err()
	case quote := <-result:
		if quote.Err != nil {
			return 0, quote.Err
		}
		return quote.Val.(int64), nil
	}
}

func (loader *PriceLoader) fetchPrice(sku, segment string) (int64, error) {
	// The shared request has its own deadline and can outlive an individual caller.
	ctx, cancel := context.WithTimeout(context.Background(), loader.upstreamTimeout)
	defer cancel()

	endpoint := loader.endpoint
	query, err := url.ParseQuery(endpoint.RawQuery)
	if err != nil || (segment == "" && query.Has("segment")) {
		return 0, fmt.Errorf("invalid price endpoint query for this pricing mode")
	}
	query.Set("sku", sku)
	if segment != "" {
		query.Set("segment", segment)
	}
	endpoint.RawQuery = query.Encode()
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint.String(), nil)
	if err != nil {
		return 0, err
	}
	response, err := loader.client.Do(request)
	if err != nil {
		return 0, err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return 0, fmt.Errorf("price service returned HTTP %d", response.StatusCode)
	}

	// The extra byte distinguishes a real EOF at the limit from truncation.
	body := &io.LimitedReader{R: response.Body, N: maxQuoteBytes + 1}
	cents, err := decodePrice(body, segment, sku, loader.requireSKU)
	if body.N == 0 {
		return 0, errQuoteTooLarge
	}
	return cents, err
}

// Check decoded names before binding. Struct decoding alone lets a later key
// replace an earlier price or segment, including case variants.
func decodePrice(body io.Reader, segment, sku string, requireSKU bool) (int64, error) {
	dec := json.NewDecoder(body)
	first, err := dec.Token()
	if err != nil || first != json.Delim('{') {
		return 0, fmt.Errorf("expected a price object")
	}
	var cents *int64
	var scope json.RawMessage
	var echoed *string
	seen := make(map[string]bool)
	for dec.More() {
		token, err := dec.Token()
		if err != nil {
			return 0, err
		}
		name, ok := token.(string)
		if !ok || seen[name] {
			return 0, fmt.Errorf("invalid or repeated quote field")
		}
		seen[name] = true
		switch name {
		case "sku":
			err = dec.Decode(&echoed)
		case "priceCents":
			err = dec.Decode(&cents)
		case "segment":
			err = dec.Decode(&scope)
		default:
			if strings.EqualFold(name, "sku") || strings.EqualFold(name, "priceCents") || strings.EqualFold(name, "segment") {
				return 0, fmt.Errorf("noncanonical quote field")
			}
			var ignored json.RawMessage
			err = dec.Decode(&ignored)
		}
		if err != nil {
			return 0, err
		}
	}
	if last, err := dec.Token(); err != nil || last != json.Delim('}') {
		return 0, fmt.Errorf("incomplete quote")
	}
	if _, err := dec.Token(); err != io.EOF {
		return 0, fmt.Errorf("trailing quote data")
	}
	if segment == "" && scope != nil {
		return 0, fmt.Errorf("tiered response requires LoadScoped")
	}
	var returned string
	if segment != "" && (json.Unmarshal(scope, &returned) != nil || returned != segment) {
		return 0, fmt.Errorf("price service returned a mismatched segment")
	}
	if (requireSKU || seen["sku"]) && (echoed == nil || *echoed != sku) {
		return 0, fmt.Errorf("missing or mismatched quote SKU")
	}
	if cents == nil || *cents < 0 {
		return 0, fmt.Errorf("price service returned an invalid price")
	}
	return *cents, nil
}
