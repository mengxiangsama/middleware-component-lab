// Package feed demonstrates an HTTP intake contract, not a marketplace adapter.
package feed

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"
)

type Amount struct {
	Present, Valid bool
	Units4         int64
}

var money = regexp.MustCompile(`^[0-9]+(\.[0-9]{1,4})?$`)

func amount(raw json.RawMessage) (Amount, error) {
	if len(raw) == 0 {
		return Amount{}, nil
	}
	if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
		return Amount{Present: true}, nil
	}
	var text string
	if json.Unmarshal(raw, &text) != nil || !money.MatchString(text) {
		return Amount{}, fmt.Errorf("expected quoted nonnegative decimal with at most four places")
	}
	whole, frac, _ := strings.Cut(text, ".")
	units, err := strconv.ParseInt(whole+frac+strings.Repeat("0", 4-len(frac)), 10, 64)
	if err != nil {
		return Amount{}, fmt.Errorf("price outside scale-4 range")
	}
	return Amount{Present: true, Valid: true, Units4: units}, nil
}

type Raw struct {
	ID         string          `json:"ID"`
	Price      json.RawMessage `json:"Price"`
	USD        json.RawMessage `json:"USD_Price"`
	Status     *int            `json:"Status"`
	Effective  string          `json:"EffectiveDate"`
	LastOn     json.RawMessage `json:"LastOnTime"`
	Postage    json.RawMessage `json:"PostageMoney"`
	NewPostage json.RawMessage `json:"NewPostageMoney"`
}

type Contract struct {
	// These two URL/producer semantics are configuration, not inferred from the payload.
	Zone        *time.Location
	SaleTime    bool // EffectiveDate documentation says it is the actual sale time.
	SoldCodes   map[int]bool
	ListingCode int
	HasListing  bool
}

type Row struct {
	ID, Disposition string
	Price, USD      Amount
	SaleUTC         time.Time
	// Wire values are observation only: empty means missing and "null" stays explicit.
	PostageRaw, NewPostageRaw string
}

const MaxBody = 64 * 1024
const wallTime = "2006-01-02 15:04:05"

func Fetch(ctx context.Context, client *http.Client, trustedURL string, contract Contract) ([]Row, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, trustedURL, nil)
	if err != nil {
		return nil, fmt.Errorf("request construction failed")
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("feed transport failed")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("feed status %d", resp.StatusCode)
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, MaxBody+1))
	if err != nil {
		return nil, fmt.Errorf("incomplete feed body")
	}
	if len(body) > MaxBody {
		return nil, fmt.Errorf("feed body too large")
	}
	return Decode(body, contract)
}

// decodeObject consumes a fresh set of field destinations for one JSON object.
// Read wire keys before binding: an ordinary struct or map can lose the first value.
func decodeObject(data []byte, fields map[string]any) error {
	dec := json.NewDecoder(bytes.NewReader(data))
	start, err := dec.Token()
	if err != nil || start != json.Delim('{') {
		return fmt.Errorf("expected feed JSON object")
	}
	var ignored json.RawMessage
	for dec.More() {
		token, err := dec.Token()
		key, ok := token.(string)
		if err != nil || !ok {
			return fmt.Errorf("invalid feed JSON key")
		}
		var dst any = &ignored
		for name, target := range fields {
			if !strings.EqualFold(name, key) {
				continue
			}
			if target == nil {
				return fmt.Errorf("duplicate %s in feed JSON", name)
			}
			dst = target
			fields[name] = nil // consumed even when the value is null
			break
		}
		if err := dec.Decode(dst); err != nil {
			return fmt.Errorf("invalid feed JSON value")
		}
	}
	if end, err := dec.Token(); err != nil || end != json.Delim('}') {
		return fmt.Errorf("incomplete feed JSON object")
	}
	if _, err := dec.Token(); err != io.EOF {
		return fmt.Errorf("trailing data after feed JSON")
	}
	return nil
}

func Decode(body []byte, contract Contract) ([]Row, error) {
	var items []json.RawMessage
	if err := decodeObject(body, map[string]any{"Items": &items}); err != nil {
		return nil, err
	}
	if items == nil {
		return nil, fmt.Errorf("expected Items array")
	}
	rows := make([]Row, 0, len(items))
	seen := make(map[string]bool, len(items))
	for i, item := range items {
		var obj Raw
		if err := decodeObject(item, map[string]any{
			"ID": &obj.ID, "Price": &obj.Price, "USD_Price": &obj.USD,
			"Status": &obj.Status, "EffectiveDate": &obj.Effective, "LastOnTime": &obj.LastOn,
			"PostageMoney": &obj.Postage, "NewPostageMoney": &obj.NewPostage,
		}); err != nil {
			return nil, fmt.Errorf("row %d: %w", i, err)
		}
		if obj.ID == "" || seen[obj.ID] {
			return nil, fmt.Errorf("row %d missing or duplicated ID", i)
		}
		seen[obj.ID] = true
		price, err := amount(obj.Price)
		if err != nil || !price.Valid {
			return nil, fmt.Errorf("row %d invalid primary price", i)
		}
		usd, err := amount(obj.USD)
		if err != nil {
			return nil, fmt.Errorf("row %d invalid USD price", i)
		}
		row := Row{ID: obj.ID, Price: price, USD: usd, Disposition: "UNVERIFIED_STATUS",
			PostageRaw: string(obj.Postage), NewPostageRaw: string(obj.NewPostage)}
		switch {
		case obj.Status != nil && contract.HasListing && *obj.Status == contract.ListingCode:
			row.Disposition = "LISTING"
		case obj.Status != nil && contract.SoldCodes[*obj.Status]:
			switch {
			case price.Units4 == 0:
				row.Disposition = "NONPOSITIVE_SALE_PRICE"
			case !contract.SaleTime || contract.Zone == nil:
				row.Disposition = "UNVERIFIED_SALE_TIME"
			default:
				t, err := time.ParseInLocation(wallTime, obj.Effective, contract.Zone)
				if err != nil {
					row.Disposition = "BAD_SALE_TIME"
				} else {
					row.SaleUTC, row.Disposition = t.UTC(), "SALE"
				}
			}
		}
		rows = append(rows, row)
	}
	return rows, nil
}
