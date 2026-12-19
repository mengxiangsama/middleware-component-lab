package quotes

import (
	"context"
	"encoding/json"
	"math"
	"net/http"
	"time"
)

// CheckoutHandler quotes all shipments on a fixed, trusted warehouse route.
func CheckoutHandler(client *http.Client, warehouses []Warehouse, budget time.Duration) http.Handler {
	route := append([]Warehouse(nil), warehouses...)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		ctx, cancel := context.WithTimeout(r.Context(), budget)
		defer cancel()
		quotes, err := FetchQuotes(ctx, client, route)
		if r.Context().Err() != nil {
			return
		}
		if ctx.Err() == context.DeadlineExceeded {
			http.Error(w, "quote deadline exceeded", http.StatusGatewayTimeout)
			return
		}
		if err != nil {
			http.Error(w, "incomplete shipping quote", http.StatusBadGateway)
			return
		}
		total := 0
		for _, q := range quotes {
			if q.Cents > math.MaxInt-total {
				http.Error(w, "shipping total out of range", http.StatusBadGateway)
				return
			}
			total += q.Cents
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(Quote{Cents: total})
	})
}
