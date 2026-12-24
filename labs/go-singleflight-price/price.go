package price

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"time"

	"golang.org/x/sync/singleflight"
)

type PriceLoader struct {
	calls           singleflight.Group
	client          *http.Client
	endpoint        url.URL
	upstreamTimeout time.Duration
}

func NewPriceLoader(client *http.Client, endpoint url.URL, upstreamTimeout time.Duration) *PriceLoader {
	return &PriceLoader{client: client, endpoint: endpoint, upstreamTimeout: upstreamTimeout}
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

	var quote struct {
		PriceCents *int64          `json:"priceCents"`
		Segment    json.RawMessage `json:"segment"`
	}
	if err := json.NewDecoder(response.Body).Decode(&quote); err != nil {
		return 0, err
	}
	if segment == "" && quote.Segment != nil {
		return 0, fmt.Errorf("tiered response requires LoadScoped")
	}
	var returned string
	if segment != "" && (json.Unmarshal(quote.Segment, &returned) != nil || returned != segment) {
		return 0, fmt.Errorf("price service returned a mismatched segment")
	}
	if quote.PriceCents == nil || *quote.PriceCents < 0 {
		return 0, fmt.Errorf("price service returned an invalid price")
	}
	return *quote.PriceCents, nil
}
