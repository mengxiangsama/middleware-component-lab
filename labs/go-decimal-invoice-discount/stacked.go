package invoicediscount

import (
	"fmt"
	"strconv"

	"github.com/shopspring/decimal"
)

// OrderLine is an already priced line. ID is canonical positive signed BIGINT
// text so it can also pass through JSON without losing precision.
type OrderLine struct {
	ID       string
	Gross    int64 // cents, including the entire quantity
	Eligible bool
}

type Share struct {
	ID     string
	Gross  int64
	Coupon int64
	Promo  int64
	Due    int64 // cents due, not a payment receipt
}

const maxGross int64 = 1_000_000_000

// AllocateStacked follows the MySQL quote contract: coupon on eligible lines,
// then an order-wide reduction on remaining balances. Both budgets are cents.
func AllocateStacked(lines []OrderLine, coupon, promo int64) ([]Share, error) {
	byKey := make(map[string]OrderLine, len(lines))
	bases := make([]Line, 0, len(lines))
	var gross, eligible int64
	for _, line := range lines {
		id, err := strconv.ParseInt(line.ID, 10, 64)
		if err != nil || id <= 0 || strconv.FormatInt(id, 10) != line.ID {
			return nil, fmt.Errorf("expected a canonical positive BIGINT line ID")
		}
		// Fixed width makes byte order match numeric order, even for 2 and 10.
		// The key is internal only. Preserve the original ID in the result.
		key := fmt.Sprintf("%019d", id)
		if _, exists := byKey[key]; exists {
			return nil, fmt.Errorf("duplicate line ID")
		}
		if line.Gross < 0 || line.Gross > maxGross-gross {
			return nil, fmt.Errorf("invalid line or order amount")
		}
		byKey[key] = line
		gross += line.Gross
		var base int64
		if line.Eligible {
			base = line.Gross
			eligible += base
		}
		bases = append(bases, Line{key, money(base)})
	}
	if len(lines) == 0 || coupon < 0 || coupon > eligible || promo < 0 || promo > gross-coupon {
		return nil, fmt.Errorf("invalid allocation budget")
	}

	first, err := AllocateDiscount(bases, money(coupon))
	if err != nil {
		return nil, err
	}
	result := make([]Share, len(first))
	for i, part := range first {
		line := byKey[part.ID]
		cents := part.Discount.Shift(2).IntPart()
		result[i] = Share{ID: line.ID, Gross: line.Gross, Coupon: cents}
		bases[i] = Line{part.ID, money(line.Gross - cents)}
	}

	second, err := AllocateDiscount(bases, money(promo))
	if err != nil {
		return nil, err
	}
	for i, part := range second {
		// Both calls return the same key set in sorted order.
		if part.ID != first[i].ID {
			return nil, fmt.Errorf("mismatched line between allocation stages")
		}
		row := &result[i]
		row.Promo = part.Discount.Shift(2).IntPart()
		row.Due = row.Gross - row.Coupon - row.Promo
	}
	return result, nil
}

// The existing single-discount API takes two-decimal currency text.
func money(cents int64) string {
	return decimal.New(cents, -2).StringFixed(2)
}
