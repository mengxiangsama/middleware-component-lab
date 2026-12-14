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

func TestFeedFieldConflicts(t *testing.T) {
	// All rows and status codes are synthetic. Keep the original wire keys intact.
	const sale = `{"ID":"first","Price":"1.2345","Status":100,"EffectiveDate":"2026-12-12 00:00:00"}`
	const listing = `"ID":"second","Price":"500.00","Status":200,"EffectiveDate":"2026-12-12 00:00:00"`
	second := func(extra string) string {
		return `{"Items":[` + sale + `,{` + listing + `,` + extra + `}]}`
	}
	cases := []struct{ name, field, body string }{
		{"listing-to-sale", "Status", second(`"status":100`)},
		{"sale-to-listing", "Status", `{"Items":[{"Status":100,` + listing + `}]}`},
		{"same-value", "Status", second(`"Status":200`)},
		{"escaped", "Status", second(`"\u0053tatus":100`)},
		{"unicode-fold", "Status", second(`"\u017ftatus":100`)},
		{"new-price", "Price", `{"Items":[{"Price":"500.00","Price":"1.00","ID":"sale","Status":100,"EffectiveDate":"2026-12-12 00:00:00"}]}`},
		{"new-id", "ID", second(`"id":"replacement"`)},
		{"null-to-zero", "USD_Price", second(`"USD_Price":null,"usd_price":"0"`)},
		{"new-date", "EffectiveDate", second(`"effectivedate":"2026-12-13 00:00:00"`)},
		{"new-clock", "LastOnTime", second(`"LastOnTime":null,"LastOnTime":0`)},
		{"empty-replacement", "Items", `{"Items":[` + sale + `],"items":[]}`},
		{"second-array", "Items", `{"Items":[],"Items":[` + sale + `]}`},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				_, _ = fmt.Fprint(w, tc.body)
			}))
			defer server.Close()
			client := server.Client()
			client.Timeout = 3 * time.Second
			rows, err := Fetch(context.Background(), client, server.URL, Contract{
				Zone: time.UTC, SaleTime: true, SoldCodes: map[int]bool{100: true},
				ListingCode: 200, HasListing: true,
			})
			if rows != nil || err == nil || !strings.Contains(err.Error(), "duplicate "+tc.field) {
				t.Fatalf("wanted whole-page rejection for %s, got rows=%+v err=%v", tc.field, rows, err)
			}
		})
	}
}

func TestCorrectedFeedReplay(t *testing.T) {
	const body = `{"items":[
		{"id":"first","price":"1.2345","status":100,"effectiveDate":"2026-12-12 00:00:00",
		 "usd_price":null,"extra":{"Status":200,"status":100,"Price":0}},
		{"ID":"second","Price":"500.00","Status":200,"EffectiveDate":"2026-12-12 00:00:00",
		 "USD_Price":"0","USDPrice":"2"}
	],"metadata":{"Items":[]}}`
	c := Contract{Zone: time.UTC, SaleTime: true, SoldCodes: map[int]bool{100: true},
		ListingCode: 200, HasListing: true}
	const second = `"ID":"second"`
	conflict := strings.Replace(body, second, second+`,"status":100`, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/conflict" {
			_, _ = fmt.Fprint(w, conflict)
			return
		}
		_, _ = fmt.Fprint(w, body)
	}))
	defer server.Close()
	client := server.Client()
	client.Timeout = 3 * time.Second
	fetch := func(path string) ([]Row, error) {
		return Fetch(context.Background(), client, server.URL+path, c)
	}
	for range 2 {
		if bad, err := fetch("/conflict"); bad != nil || err == nil || err.Error() != "row 1: duplicate Status in feed JSON" {
			t.Fatalf("conflicting page leaked data or lost field context: %+v %v", bad, err)
		}
	}
	rows, err := fetch("/corrected")
	if err != nil || len(rows) != 2 || rows[0].Disposition != "SALE" || rows[1].Disposition != "LISTING" ||
		rows[0].ID != "first" || rows[1].ID != "second" ||
		rows[0].Price.Units4 != 12345 || rows[1].Price.Units4 != 5000000 ||
		rows[0].USD != (Amount{Present: true}) || rows[1].USD != (Amount{Present: true, Valid: true}) {
		t.Fatalf("valid page: %+v %v", rows, err)
	}
	if replay, err := fetch("/corrected"); err != nil || !reflect.DeepEqual(replay, rows) {
		t.Fatalf("corrected page changed on replay: %+v %v", replay, err)
	}
	t.Log("two rejected pages: no rows; corrected replay: SALE=12345 LISTING=5000000, null and zero USD distinct")
}

func TestEmptyPageIsNotAnInvalidPage(t *testing.T) {
	rows, err := Decode([]byte(`{"Items":[]}`), Contract{})
	if err != nil || rows == nil || len(rows) != 0 {
		t.Fatalf("valid empty page: %#v %v", rows, err)
	}
	for _, body := range []string{
		`null`, `[]`, `{}`, `{"Items":null}`, `{"Items":{}}`, `{"Items":[null]}`,
		`{"Items":[{}]}`, `{"Items":[],"metadata":[1,]}`, `{"Items":[]} true`, `{"Items":[]}!`,
	} {
		if bad, err := Decode([]byte(body), Contract{}); bad != nil || err == nil {
			t.Fatalf("invalid page returned data: %s %#v %v", body, bad, err)
		}
	}
}
