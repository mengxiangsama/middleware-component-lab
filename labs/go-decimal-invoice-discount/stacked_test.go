package invoicediscount

import (
	"math"
	"slices"
	"testing"
)

func TestTextAndNumericTies(t *testing.T) {
	lines := []OrderLine{{"10", 51, true}, {"11", 98, false}, {"2", 51, true}}
	for _, promo := range []int64{1, 2} {
		// Negative control: use unpadded strings at both stages of the existing API.
		c, err := AllocateDiscount([]Line{{"2", "0.51"}, {"10", "0.51"}, {"11", "0.00"}}, "0.01")
		if err != nil {
			t.Fatal(err)
		}
		gross := map[string]int64{"2": 51, "10": 51, "11": 98}
		var bases []Line
		for _, row := range c {
			bases = append(bases, Line{row.ID, money(gross[row.ID] - row.Discount.Shift(2).IntPart())})
		}
		p, err := AllocateDiscount(bases, money(promo))
		if err != nil {
			t.Fatal(err)
		}
		var text []Share
		for _, i := range []int{2, 0, 1} { // text order 10,11,2 -> report in numeric order
			id := c[i].ID
			x, y := c[i].Discount.Shift(2).IntPart(), p[i].Discount.Shift(2).IntPart()
			text = append(text, Share{id, gross[id], x, y, gross[id] - x - y})
		}
		got, err := AllocateStacked(lines, 1, promo)
		if err != nil {
			t.Fatal(err)
		}
		wantText := []Share{{"2", 51, 0, promo - 1, 52 - promo}, {"10", 51, 1, 0, 50}, {"11", 98, 0, 1, 97}}
		want := []Share{{"2", 51, 1, 0, 50}, {"10", 51, 0, promo - 1, 52 - promo}, {"11", 98, 0, 1, 97}}
		if !slices.Equal(got, want) || !slices.Equal(text, wantText) {
			t.Fatalf("text=%v numeric=%v", text, got)
		}
		t.Logf("promo=%d text=%v numeric=%v", promo, text, got)
	}
}

func TestStacked(t *testing.T) {
	for _, tc := range []struct {
		lines         []OrderLine
		coupon, promo int64
		want          []Share
	}{
		{[]OrderLine{{"10", 50, false}, {"2", 51, true}}, 1, 1,
			[]Share{{"2", 51, 1, 1, 49}, {"10", 50, 0, 0, 50}}},
		{[]OrderLine{{"2", 0, true}, {"1", 0, false}}, 0, 0,
			[]Share{{"1", 0, 0, 0, 0}, {"2", 0, 0, 0, 0}}},
		{[]OrderLine{{"2", 10, false}, {"1", 5, true}}, 5, 10,
			[]Share{{"1", 5, 5, 0, 0}, {"2", 10, 0, 10, 0}}},
		{[]OrderLine{{"9223372036854775807", 1, false}, {"9007199254740993", 1, true}, {"9007199254740992", 1, true}}, 1, 1,
			[]Share{{"9007199254740992", 1, 1, 0, 0}, {"9007199254740993", 1, 0, 1, 0}, {"9223372036854775807", 1, 0, 0, 1}}},
		{[]OrderLine{{"2", 999999999, true}, {"10", 1, true}}, 999999999, 1,
			[]Share{{"2", 999999999, 999999998, 1, 0}, {"10", 1, 1, 0, 0}}},
	} {
		for range 2 {
			before := slices.Clone(tc.lines)
			got, err := AllocateStacked(tc.lines, tc.coupon, tc.promo)
			if err != nil || !slices.Equal(got, tc.want) || !slices.Equal(before, tc.lines) {
				t.Fatalf("case=%+v got=%v err=%v", tc, got, err)
			}
			slices.Reverse(tc.lines)
		}
	}
}

func TestRejectStacked(t *testing.T) {
	reject := func(lines []OrderLine, coupon, promo int64) {
		t.Helper()
		if got, err := AllocateStacked(lines, coupon, promo); err == nil || got != nil {
			t.Fatalf("accepted %v coupon=%d promo=%d", lines, coupon, promo)
		}
	}
	for _, id := range []string{"", "0", "02", "+2", "-2", " 2", "2.0", "2e1", "9223372036854775808"} {
		reject([]OrderLine{{id, 1, true}}, 0, 0)
	}
	reject(nil, 0, 0)
	reject([]OrderLine{{"2", 1, true}, {"2", 2, false}}, 0, 0)
	reject([]OrderLine{{"1", -1, true}}, 0, 0)
	reject([]OrderLine{{"1", 1, true}, {"2", math.MaxInt64, true}}, 0, 0)
	reject([]OrderLine{{"1", 1, true}, {"2", 1000000000, true}}, 0, 0)
	lines := []OrderLine{{"2", 1, true}, {"10", 5, false}}
	for _, pair := range [][2]int64{{-1, 0}, {0, -1}, {2, 0}, {1, 6}, {math.MaxInt64, 0}} {
		reject(lines, pair[0], pair[1])
	}
}
