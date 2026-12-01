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

// Load shares in-flight reads of the same SKU and lets each caller stop waiting independently.
func (loader *PriceLoader) Load(ctx context.Context, sku string) (int64, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}

	result := loader.calls.DoChan(sku, func() (any, error) {
		return loader.fetchPrice(sku)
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

func (loader *PriceLoader) fetchPrice(sku string) (int64, error) {
	// The shared request has its own deadline and can outlive an individual caller.
	ctx, cancel := context.WithTimeout(context.Background(), loader.upstreamTimeout)
	defer cancel()

	endpoint := loader.endpoint
	query := endpoint.Query()
	query.Set("sku", sku)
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
		PriceCents *int64 `json:"priceCents"`
	}
	if err := json.NewDecoder(response.Body).Decode(&quote); err != nil {
		return 0, err
	}
	if quote.PriceCents == nil || *quote.PriceCents < 0 {
		return 0, fmt.Errorf("price service returned an invalid price")
	}
	return *quote.PriceCents, nil
}
