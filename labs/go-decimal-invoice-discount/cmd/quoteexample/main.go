// Emit two trusted, frozen checkout quotes competing for coupon B.
package main

import (
	"encoding/json"
	"os"

	discount "github.com/mengxiangsama/middleware-component-lab/decimal-invoice-discount"
)

func main() {
	basket := []discount.BasketLine{{ID: "2", Gross: 100}, {ID: "10", Gross: 100}, {ID: "11", Gross: 900}}
	quotes := map[string][]discount.CouponStep{}
	for _, id := range []string{"A", "C"} {
		steps, err := discount.AllocateCoupons(basket, []discount.ScopedCoupon{
			{ID: id, Minimum: 200, Amount: 51, Lines: []string{"2", "10"}},
			{ID: "B", Minimum: 75, Amount: 20, Lines: []string{"10"}},
		})
		if err != nil {
			panic(err)
		}
		quotes[id+"B"] = steps
	}
	if err := json.NewEncoder(os.Stdout).Encode(quotes); err != nil {
		panic(err)
	}
}
