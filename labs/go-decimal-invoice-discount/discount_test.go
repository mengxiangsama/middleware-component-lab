package invoicediscount

import (
	"slices"
	"strings"
	"testing"

	"github.com/shopspring/decimal"
)

func TestAllocateDiscount(t *testing.T) {
	for _, tc := range []struct {
		name     string
		lines    []Line
		discount string
		want     []string
	}{
		{
			name:     "same remainder uses line ID",
			lines:    []Line{{"line-c", "10.00"}, {"line-a", "10.00"}, {"line-b", "10.00"}},
			discount: "1.00",
			want:     []string{"line-a=0.34", "line-b=0.33", "line-c=0.33"},
		},
		{
			name:     "largest remainder wins with different prices",
			lines:    []Line{{"line-b", "4.99"}, {"line-c", "0.00"}, {"line-a", "19.99"}},
			discount: "2.53",
			want:     []string{"line-a=2.02", "line-b=0.51", "line-c=0.00"},
		},
		{
			name:     "discount equals subtotal",
			lines:    []Line{{"line-x", "2.01"}, {"line-y", "9.98"}},
			discount: "11.99",
			want:     []string{"line-x=2.01", "line-y=9.98"},
		},
		{
			name:     "zero value invoice with zero discount",
			lines:    []Line{{"line-z", "0"}},
			discount: "0",
			want:     []string{"line-z=0.00"},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			checkDiscount(t, tc.lines, tc.discount, tc.want)
			reversed := slices.Clone(tc.lines)
			slices.Reverse(reversed)
			checkDiscount(t, reversed, tc.discount, tc.want)
			t.Logf("%s -> %s, same result with reversed input", tc.discount, strings.Join(tc.want, ", "))
		})
	}
}

func checkDiscount(t *testing.T, lines []Line, target string, want []string) {
	t.Helper()
	allocated, err := AllocateDiscount(lines, target)
	if err != nil {
		t.Fatal(err)
	}
	sum := decimal.Zero
	var got []string
	for _, line := range allocated {
		if line.Discount.IsNegative() || line.Discount.GreaterThan(line.Gross) {
			t.Fatalf("line %s discount exceeds available gross: %s / %s", line.ID, line.Discount, line.Gross)
		}
		sum = sum.Add(line.Discount)
		got = append(got, line.ID+"="+line.Discount.StringFixed(2))
	}
	if !sum.Equal(decimal.RequireFromString(target)) || !slices.Equal(got, want) {
		t.Fatalf("got %v, total %s; want %v, total %s", got, sum, want, target)
	}
}

func TestRejectInvalidDiscountInput(t *testing.T) {
	for _, tc := range []struct {
		name     string
		lines    []Line
		discount string
		message  string
	}{
		{"empty invoice", nil, "0", "contain at least one line"},
		{"over subtotal", []Line{{"line-a", "1.00"}}, "1.01", "exceeds invoice subtotal"},
		{"fractional cent", []Line{{"line-a", "1.00"}}, "0.001", "at most two decimals"},
		{"negative amount", []Line{{"line-a", "-2.00"}}, "1.00", "line \"line-a\""},
		{"duplicate ID", []Line{{"line-a", "1.00"}, {"line-a", "2.00"}}, "1.00", "must be nonempty and unique"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, err := AllocateDiscount(tc.lines, tc.discount)
			if err == nil || !strings.Contains(err.Error(), tc.message) || got != nil {
				t.Fatalf("expected %q with no allocation, got %v, %v", tc.message, got, err)
			}
			t.Log(err)
		})
	}
}

func TestIndependentRoundingLeavesOneCentUnallocated(t *testing.T) {
	discount := decimal.RequireFromString("1.00")
	lineCount := decimal.NewFromInt(3)
	perLine := discount.DivRound(lineCount, 2)
	roundedTotal := perLine.Mul(lineCount)
	if !roundedTotal.Equal(decimal.RequireFromString("0.99")) {
		t.Fatalf("independent rounding total = %s, want 0.99", roundedTotal)
	}
	t.Logf("three independently rounded shares of %s total %s", perLine.StringFixed(2),
		roundedTotal.StringFixed(2))
}
