// grade-page fetches one synthetic loopback page. Contract codes are fixture-only.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"strconv"
	"time"

	feed "example.test/cardfeed"
)

func fetch() ([]feed.Row, error) {
	if len(os.Args) != 2 {
		return nil, fmt.Errorf("expected a loopback port")
	}
	port, err := strconv.ParseUint(os.Args[1], 10, 16)
	if err != nil || port == 0 {
		return nil, fmt.Errorf("invalid port")
	}
	client := &http.Client{
		Timeout:       3 * time.Second,
		Transport:     &http.Transport{Proxy: nil},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	contract := feed.Contract{
		Zone: time.FixedZone("fixture UTC+08", 8*3600), SaleTime: true,
		SoldCodes: map[int]bool{100: true}, HasListing: true, ListingCode: 200,
	}
	rows, err := feed.Fetch(context.Background(), client, fmt.Sprintf("http://127.0.0.1:%d/page", port), contract)
	if err != nil {
		return nil, err
	}
	for _, row := range rows {
		if row.Disposition != "SALE" && row.Disposition != "LISTING" {
			return nil, fmt.Errorf("unresolved event in grade page")
		}
		if row.Price.Units4 >= 100_000_000_000_000 || row.SaleUTC.Nanosecond()%1_000_000 != 0 {
			return nil, fmt.Errorf("not representable in DECIMAL(14,4) or DATETIME(3)")
		}
	}
	return rows, nil
}

func main() {
	rows, err := fetch()
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	if err := json.NewEncoder(os.Stdout).Encode(rows); err != nil {
		os.Exit(1)
	}
}
