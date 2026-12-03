package invoicediscount

import (
	"cmp"
	"fmt"
	"regexp"
	"slices"
	"strings"

	"github.com/shopspring/decimal"
)

var amountText = regexp.MustCompile(`^[0-9]+(\.[0-9]{1,2})?$`)

type Line struct {
	ID     string
	Amount string
}

type Allocation struct {
	ID       string
	Gross    decimal.Decimal
	Discount decimal.Decimal
}

type rankedLine struct {
	Allocation
	remainder decimal.Decimal
}

// AllocateDiscount distributes one order discount in cents and returns lines sorted by ID.
func AllocateDiscount(lines []Line, discountText string) ([]Allocation, error) {
	if len(lines) == 0 {
		return nil, fmt.Errorf("invoice must contain at least one line")
	}
	discount, err := parseAmount(discountText)
	if err != nil {
		return nil, fmt.Errorf("discount: %w", err)
	}

	total := decimal.Zero
	seen := make(map[string]bool, len(lines))
	ranked := make([]rankedLine, 0, len(lines))
	for _, line := range lines {
		if strings.TrimSpace(line.ID) == "" || seen[line.ID] {
			return nil, fmt.Errorf("line ID must be nonempty and unique: %q", line.ID)
		}
		seen[line.ID] = true

		amount, err := parseAmount(line.Amount)
		if err != nil {
			return nil, fmt.Errorf("line %q: %w", line.ID, err)
		}
		total = total.Add(amount)
		ranked = append(ranked, rankedLine{Allocation: Allocation{
			ID: line.ID, Gross: amount, Discount: decimal.Zero,
		}})
	}

	if discount.GreaterThan(total) {
		return nil, fmt.Errorf("discount exceeds invoice subtotal")
	}
	if !discount.IsZero() {
		assignDiscount(ranked, discount, total)
	}

	slices.SortFunc(ranked, func(a, b rankedLine) int {
		return cmp.Compare(a.ID, b.ID)
	})
	result := make([]Allocation, len(ranked))
	for i, line := range ranked {
		result[i] = line.Allocation
	}
	return result, nil
}

func parseAmount(text string) (decimal.Decimal, error) {
	if !amountText.MatchString(text) {
		return decimal.Zero, fmt.Errorf("invalid nonnegative amount with at most two decimals: %q", text)
	}
	return decimal.NewFromString(text)
}

func assignDiscount(lines []rankedLine, discount, total decimal.Decimal) {
	distributed := decimal.Zero
	for i := range lines {
		line := &lines[i]
		line.Discount, line.remainder = line.Gross.Mul(discount).QuoRem(total, 2)
		distributed = distributed.Add(line.Discount)
	}

	slices.SortFunc(lines, func(a, b rankedLine) int {
		if order := b.remainder.Cmp(a.remainder); order != 0 {
			return order
		}
		return cmp.Compare(a.ID, b.ID)
	})

	// Each truncated share loses less than one cent, so fewer than len(lines) cents remain.
	centsLeft := discount.Sub(distributed).Shift(2).IntPart()
	oneCent := decimal.New(1, -2)
	for i := int64(0); i < centsLeft; i++ {
		lines[i].Discount = lines[i].Discount.Add(oneCent)
	}
}
