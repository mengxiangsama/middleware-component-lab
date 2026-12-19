package quotes

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"

	"golang.org/x/sync/errgroup"
)

type Warehouse struct {
	Name     string
	QuoteURL string
}

type Quote struct {
	Cents int `json:"cents"`
}

// FetchQuotes returns one price per required warehouse in route order.
// Callers must set a deadline and provide a trusted, bounded route.
func FetchQuotes(ctx context.Context, client *http.Client, warehouses []Warehouse) ([]Quote, error) {
	if len(warehouses) == 0 {
		return nil, errors.New("no warehouses for shipment")
	}
	seen := make(map[string]bool, len(warehouses))
	for _, w := range warehouses {
		name := strings.TrimSpace(w.Name)
		if name == "" || seen[name] {
			return nil, errors.New("warehouse names must be nonempty and unique")
		}
		seen[name] = true
	}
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
			quote, err := readQuote(response.Body)
			if err != nil {
				return fmt.Errorf("%s quote JSON: %w", warehouse.Name, err)
			}
			quotes[index] = quote
			return nil
		})
	}
	if err := group.Wait(); err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return quotes, nil
}

const maxQuoteBytes = 4096

// The warehouse contract is one bounded JSON object with exactly one field.
// Read the complete body: even a valid prefix is not a finished quote.
func readQuote(body io.Reader) (Quote, error) {
	data, err := io.ReadAll(io.LimitReader(body, maxQuoteBytes+1))
	if err != nil {
		return Quote{}, fmt.Errorf("read body: %w", err)
	}
	if len(data) > maxQuoteBytes {
		return Quote{}, errors.New("body too large")
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	open, err := dec.Token()
	if err != nil || open != json.Delim('{') {
		return Quote{}, errors.New("expected quote object")
	}
	key, err := dec.Token()
	if err != nil || key != "cents" {
		return Quote{}, errors.New("expected cents")
	}
	var cents *int
	if err := dec.Decode(&cents); err != nil || cents == nil || *cents < 0 {
		return Quote{}, errors.New("expected nonnegative integer cents")
	}
	closeToken, err := dec.Token()
	if err != nil || closeToken != json.Delim('}') {
		return Quote{}, errors.New("expected end of quote after cents")
	}
	if _, err := dec.Token(); err != io.EOF {
		return Quote{}, errors.New("unexpected data after quote")
	}
	return Quote{Cents: *cents}, nil
}
