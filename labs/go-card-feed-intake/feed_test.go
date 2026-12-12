package feed

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestIntake(t *testing.T) {
	fixture, err := os.ReadFile("testdata/page.json")
	if err != nil {
		t.Fatal(err)
	}
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/page":
			_, _ = w.Write(fixture)
		case "/tail":
			_, _ = w.Write(append(append([]byte{}, fixture...), []byte("{}")...))
		case "/short":
			_, _ = w.Write(fixture[:len(fixture)/2])
		case "/truncated-http":
			w.Header().Set("Content-Length", "1000")
			_, _ = w.Write([]byte(`{"Items":[]}`))
		case "/large":
			_, _ = fmt.Fprint(w, strings.Repeat(" ", MaxBody+1))
		default:
			w.WriteHeader(503)
			_, _ = w.Write(fixture)
		}
	}))
	defer s.Close()
	client := s.Client()
	client.Timeout = 3 * time.Second
	ctx := context.Background()
	// Synthetic, explicitly configured meanings. Not observations about any provider.
	c := Contract{Zone: time.FixedZone("fixture UTC+08", 8*3600), SaleTime: true,
		SoldCodes: map[int]bool{100: true}, ListingCode: 200, HasListing: true}
	rows, err := Fetch(ctx, client, s.URL+"/page", c)
	if err != nil || len(rows) != 4 {
		t.Fatalf("rows=%#v err=%v", rows, err)
	}
	got := []string{rows[0].Disposition, rows[1].Disposition, rows[2].Disposition, rows[3].Disposition}
	want := []string{"SALE", "LISTING", "UNVERIFIED_STATUS", "BAD_SALE_TIME"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("classification: %v", got)
	}
	if rows[0].Price.Units4 != 12345 || rows[0].USD != (Amount{Present: true}) ||
		rows[1].USD != (Amount{Present: true, Valid: true}) || rows[2].USD != (Amount{}) ||
		rows[3].USD.Units4 != 1 || rows[0].SaleUTC.Format(time.RFC3339) != "2026-12-11T16:00:00Z" {
		t.Fatalf("wrong values: %#v", rows)
	}
	c.Zone = nil
	noZone, err := Fetch(ctx, client, s.URL+"/page", c)
	if err != nil || noZone[0].Disposition != "UNVERIFIED_SALE_TIME" || !noZone[0].SaleUTC.IsZero() {
		t.Fatalf("unverified zone: %#v %v", noZone, err)
	}
	c.Zone, c.SaleTime = time.UTC, false
	noMeaning, err := Fetch(ctx, client, s.URL+"/page", c)
	if err != nil || noMeaning[0].Disposition != "UNVERIFIED_SALE_TIME" {
		t.Fatalf("unverified meaning: %#v %v", noMeaning, err)
	}
	for path, why := range map[string]string{"/tail": "JSON", "/short": "JSON",
		"/truncated-http": "incomplete", "/large": "too large", "/status": "503"} {
		bad, err := Fetch(ctx, client, s.URL+path, c)
		if bad != nil || err == nil || !strings.Contains(err.Error(), why) {
			t.Fatalf("%s admitted %#v (%v)", path, bad, err)
		}
	}
	t.Log("1.2345=12345; null, zero and absent USD distinct; only 1/4 sale; timezone/status not guessed")
	t.Log("HTTP 503, short transport, truncated JSON, extra document and oversized body produced no rows")
}

func TestAtomicDecode(t *testing.T) {
	good := `{"ID":"one","Price":"1.00"}`
	for _, bad := range []string{
		`{"ID":"two","Price":0.01}`, `{"ID":"two","Price":null}`,
		`{"ID":"two","Price":"1.00001"}`, `{"ID":"two","Price":"922337203685477.5808"}`,
		`{"ID":"two","Price":"1","USD_Price":"unknown"}`, good,
	} {
		rows, err := Decode([]byte(`{"Items":[`+good+","+bad+`]}`), Contract{})
		if rows != nil || err == nil {
			t.Fatalf("bad second row should publish nothing: %#v %v", rows, err)
		}
	}
	rows, err := Decode([]byte(`{"Items":[{"ID":"zero","Price":"0","Status":100}]}`),
		Contract{SoldCodes: map[int]bool{100: true}})
	if err != nil || rows[0].Disposition != "NONPOSITIVE_SALE_PRICE" {
		t.Fatalf("zero price misclassified: %#v %v", rows, err)
	}
	t.Log("bad second row or duplicate ID rejects whole batch; genuine zero price not ranked")
}
