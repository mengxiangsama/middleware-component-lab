package invoicediscount

import (
	"fmt"
	"strings"
)

// All amounts are cents. The server supplies the approved order and eligible line IDs.
type ScopedCoupon struct {
	ID              string
	Minimum, Amount int64
	Lines           []string
}

type BasketLine struct {
	ID    string
	Gross int64
}

type CouponStep struct {
	CouponID        string
	EligibleBalance int64
	Shares          []Share // Gross is the opening balance for THIS step, Due is its closing balance.
}

// AllocateCoupons rejects the entire selection if any requested coupon cannot be used in full.
func AllocateCoupons(basket []BasketLine, coupons []ScopedCoupon) ([]CouponStep, error) {
	if len(coupons) == 0 {
		return nil, fmt.Errorf("empty coupon selection")
	}
	balance := make(map[string]int64, len(basket))
	var total int64
	for _, line := range basket {
		if _, found := balance[line.ID]; found {
			return nil, fmt.Errorf("duplicate basket line")
		}
		if line.Gross < 0 || line.Gross > maxGross-total {
			return nil, fmt.Errorf("invalid basket amount")
		}
		balance[line.ID] = line.Gross
		total += line.Gross
	}
	used := make(map[string]bool)
	var steps []CouponStep
	for _, c := range coupons {
		if strings.TrimSpace(c.ID) != c.ID || c.ID == "" || used[c.ID] || c.Minimum < 0 || c.Amount <= 0 {
			return nil, fmt.Errorf("invalid or repeated coupon")
		}
		used[c.ID] = true
		scope := make(map[string]bool)
		var eligible int64
		for _, id := range c.Lines {
			amount, ok := balance[id]
			if !ok || scope[id] {
				return nil, fmt.Errorf("unknown or duplicate scope line")
			}
			scope[id] = true
			eligible += amount
		}
		if eligible < c.Minimum || eligible < c.Amount {
			return nil, fmt.Errorf("coupon %s: insufficient eligible balance", c.ID)
		}
		lines := make([]OrderLine, 0, len(basket))
		for _, line := range basket {
			lines = append(lines, OrderLine{line.ID, balance[line.ID], scope[line.ID]})
		}
		shares, err := AllocateStacked(lines, c.Amount, 0)
		if err != nil {
			return nil, err
		}
		steps = append(steps, CouponStep{c.ID, eligible, shares})
		for _, row := range shares {
			balance[row.ID] = row.Due
		}
	}
	return steps, nil
}
