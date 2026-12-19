package feed

import (
	"fmt"
	"math"
)

// PaidFreight is from a separately verified final per-sale receipt, not from listing quotes.
// The caller must verify the source and bind its seller/market namespace before calling.
type PaidFreight struct {
	SaleID, Currency string
	Units4           int64
}

// DeliveredTotal is defined here as item sale price plus the final freight paid by the buyer.
// A nil result is unknown or not applicable, never a zero. No taxes or FX are included.
func DeliveredTotal(row Row, saleCurrency string, receipt *PaidFreight) (*int64, error) {
	if row.Disposition != "SALE" || receipt == nil {
		return nil, nil
	}
	if row.ID == "" || !row.Price.Valid || row.Price.Units4 <= 0 || saleCurrency == "" ||
		receipt.SaleID != row.ID || receipt.Currency != saleCurrency || receipt.Units4 < 0 {
		return nil, fmt.Errorf("final freight does not match sale identity, currency or amount")
	}
	if receipt.Units4 > math.MaxInt64-row.Price.Units4 {
		return nil, fmt.Errorf("delivered total overflow")
	}
	result := row.Price.Units4 + receipt.Units4
	return &result, nil
}
