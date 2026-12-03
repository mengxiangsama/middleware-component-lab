package quotes

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"

	"golang.org/x/sync/errgroup"
)

type Warehouse struct {
	Name     string
	QuoteURL string
}

type Quote struct {
	Cents int `json:"cents"`
}

func FetchQuotes(ctx context.Context, client *http.Client, warehouses []Warehouse) ([]Quote, error) {
	group, requestContext := errgroup.WithContext(ctx)
	quotes := make([]Quote, len(warehouses))
	for index, warehouse := range warehouses {
		group.Go(func() error {
			request, err := http.NewRequestWithContext(requestContext, http.MethodGet, warehouse.QuoteURL, nil)
			if err != nil {
				return fmt.Errorf("%s quote request: %w", warehouse.Name, err)
			}
			response, err := client.Do(request)
			if err != nil {
				return fmt.Errorf("%s quote request: %w", warehouse.Name, err)
			}
			defer response.Body.Close()
			if response.StatusCode != http.StatusOK {
				return fmt.Errorf("%s quote returned HTTP %d", warehouse.Name, response.StatusCode)
			}
			if err := json.NewDecoder(response.Body).Decode(&quotes[index]); err != nil {
				return fmt.Errorf("%s quote JSON: %w", warehouse.Name, err)
			}
			return nil
		})
	}
	if err := group.Wait(); err != nil {
		return nil, err
	}
	return quotes, nil
}
