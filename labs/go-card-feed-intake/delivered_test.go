package feed

import (
	"context"
	"fmt"
	"math"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestDeliveredFreightEvidence(t *testing.T) {
	const body = `{"Items":[
		{"ID":"sale-a","Price":"125.00","Status":100,"EffectiveDate":"2026-12-12 00:00:00","PostageMoney":"0.00","NewPostageMoney":"9.90"},
		{"ID":"sale-b","Price":"125.00","Status":100,"EffectiveDate":"2026-12-12 00:01:00","PostageMoney":null},
		{"ID":"listing-c","Price":"125.00","Status":200,"NewPostageMoney":"0.00"}
	]}`
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprint(w, body)
	}))
	defer srv.Close()
	contract := Contract{Zone: time.UTC, SaleTime: true, SoldCodes: map[int]bool{100: true}, HasListing: true, ListingCode: 200}
	rows, err := Fetch(context.Background(), srv.Client(), srv.URL, contract)
	if err != nil || len(rows) != 3 {
		t.Fatalf("fixture: %v %v", rows, err)
	}
	a, b, listing := rows[0], rows[1], rows[2]
	if a.PostageRaw != `"0.00"` || a.NewPostageRaw != `"9.90"` ||
		b.PostageRaw != "null" || b.NewPostageRaw != "" || listing.Disposition != "LISTING" {
		t.Fatalf("wire observations: %#v", rows)
	}
	for _, tt := range []struct {
		name    string
		row     Row
		receipt *PaidFreight
		want    int64 // negative means no landed total
		wantErr bool
	}{
		{"unverified conflicting candidates", a, nil, -1, false},
		{"confirmed actual freight", a, &PaidFreight{"sale-a", "CNY", 85000}, 1335000, false},
		{"confirmed free shipping", b, &PaidFreight{"sale-b", "CNY", 0}, 1250000, false},
		{"no available receipt", b, nil, -1, false},
		{"listing is not a sale", listing, &PaidFreight{"listing-c", "CNY", 0}, -1, false},
		{"another sale", a, &PaidFreight{"sale-b", "CNY", 85000}, -1, true},
		{"different currency", a, &PaidFreight{"sale-a", "USD", 85000}, -1, true},
		{"negative is not paid freight", a, &PaidFreight{"sale-a", "CNY", -1}, -1, true},
		{"overflow", a, &PaidFreight{"sale-a", "CNY", math.MaxInt64}, -1, true},
	} {
		t.Run(tt.name, func(t *testing.T) {
			got, err := DeliveredTotal(tt.row, "CNY", tt.receipt)
			if (err != nil) != tt.wantErr || (tt.want < 0 && got != nil) ||
				(tt.want >= 0 && (got == nil || *got != tt.want)) {
				t.Fatalf("total %v, err %v; want %d, err %v", got, err, tt.want, tt.wantErr)
			}
		})
	}
	t.Log("unverified nil; confirmed 8.50 → 133.50; confirmed free delivery → 125.00; listing nil")
}

func TestRepeatedPostageRejectsWholePage(t *testing.T) {
	raw := []byte(`{"Items":[{"ID":"fine","Price":"1"},{"ID":"ambiguous","Price":"2","NewPostageMoney":null,"newpostagemoney":"0"}]}`)
	if rows, err := Decode(raw, Contract{}); rows != nil || err == nil {
		t.Fatalf("wanted zero rows and a duplicate-field error, got %v %v", rows, err)
	}
}
