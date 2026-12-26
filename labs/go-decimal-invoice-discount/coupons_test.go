package invoicediscount

import (
	"reflect"
	"slices"
	"testing"
)

func TestOverlappingCouponBalances(t *testing.T) {
	basket := []BasketLine{{"10", 100}, {"2", 100}, {"11", 900}}
	a := ScopedCoupon{"A", 200, 51, []string{"10", "2"}}
	b := ScopedCoupon{"B", 75, 20, []string{"10"}}
	got, err := AllocateCoupons(basket, []ScopedCoupon{a, b})
	want := []CouponStep{
		{"A", 200, []Share{{"2", 100, 26, 0, 74}, {"10", 100, 25, 0, 75}, {"11", 900, 0, 0, 900}}},
		{"B", 75, []Share{{"2", 74, 0, 0, 74}, {"10", 75, 20, 0, 55}, {"11", 900, 0, 0, 900}}},
	}
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v err %v", got, err)
	}
	slices.Reverse(basket)
	slices.Reverse(a.Lines)
	replay, err := AllocateCoupons(basket, []ScopedCoupon{a, b})
	if err != nil || !reflect.DeepEqual(replay, want) {
		t.Fatalf("replay %v err %v", replay, err)
	}
	for _, bad := range []ScopedCoupon{
		{"B", 76, 20, b.Lines}, {"B", 75, 76, b.Lines}, a, {"B", 0, 1, []string{"10", "10"}},
		{"B", 0, 1, []string{"10", "99"}}, {"B", 0, 0, b.Lines},
	} {
		if partial, err := AllocateCoupons(basket, []ScopedCoupon{a, bad}); err == nil || partial != nil {
			t.Fatalf("partial quote %v for %v", partial, bad)
		}
	}
	if partial, err := AllocateCoupons(basket, []ScopedCoupon{b, a}); err == nil || partial != nil {
		t.Fatal("reversed order should miss A threshold")
	}
	t.Log("A=26+25 B base=75 due=74/55/900; minimum 76 and reversed coupon order rejected")
}
