// Command verifyshares runs synthetic fixtures for the MySQL comparison lab.
package main

import (
	"encoding/json"
	"log"
	"os"

	discount "github.com/mengxiangsama/middleware-component-lab/decimal-invoice-discount"
)

type quote struct {
	Lines         []discount.OrderLine
	Coupon, Promo int64
}

func main() {
	var batch []quote
	d := json.NewDecoder(os.Stdin)
	d.DisallowUnknownFields()
	if err := d.Decode(&batch); err != nil {
		log.Fatal(err)
	}
	out := make([][]discount.Share, len(batch))
	for i, q := range batch {
		parts, err := discount.AllocateStacked(q.Lines, q.Coupon, q.Promo)
		if err == nil {
			out[i] = parts // null marks a rejected fixture
		}
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		log.Fatal(err)
	}
}
