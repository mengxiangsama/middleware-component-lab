package shipmentquery

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"regexp"
	"strings"
	"testing"
	"time"
)

var labelPattern = regexp.MustCompile(`^LAB\+[0-9]{6}$`)

func getOne(values url.Values, name string) (string, bool) {
	all, found := values[name]
	if !found {
		return "", true // in this API absence means no filter
	}
	if len(all) != 1 || all[0] == "" {
		return "", false
	}
	return all[0], true
}

func report(strict bool) http.HandlerFunc {
	rows := []struct {
		warehouse, ref string
		units          int
	}{{"north", "LAB+000021", 3}, {"south", "LAB+000042", 7}}
	return func(w http.ResponseWriter, r *http.Request) {
		var values url.Values
		if strict {
			var err error
			values, err = url.ParseQuery(r.URL.RawQuery)
			if err != nil {
				http.Error(w, "invalid query", http.StatusBadRequest)
				return
			}
		} else {
			values = r.URL.Query() // baseline: decode failures are discarded
		}
		warehouse, oneWarehouse := getOne(values, "warehouse")
		ref, oneRef := getOne(values, "ref")
		if !oneWarehouse || !oneRef || (warehouse != "" && warehouse != "north" && warehouse != "south") ||
			(ref != "" && !labelPattern.MatchString(ref)) {
			http.Error(w, "invalid filter", http.StatusBadRequest)
			return
		}
		units := 0
		for _, row := range rows {
			if (warehouse == "" || warehouse == row.warehouse) && (ref == "" || ref == row.ref) {
				units += row.units
			}
		}
		fmt.Fprintln(w, units)
	}
}

func TestShipmentFilters(t *testing.T) {
	old := httptest.NewServer(report(false))
	defer old.Close()
	correct := httptest.NewServer(report(true))
	defer correct.Close()

	params := url.Values{"ref": {"LAB+000021"}}
	if params.Encode() != "ref=LAB%2B000021" {
		t.Fatal(params.Encode())
	}
	client := &http.Client{Timeout: 2 * time.Second}
	defer client.CloseIdleConnections()

	for _, c := range []struct {
		name, base, query string
		code              int
		body              string
	}{
		{"all, intentional absence", correct.URL, "", 200, "10"},
		{"north only", correct.URL, "warehouse=north", 200, "3"},
		{"old decoding silently lost a malformed filter", old.URL, "warehouse=%ZZ", 200, "10"},
		{"strict decoding rejects malformed filter", correct.URL, "warehouse=%ZZ", 400, "invalid query"},
		{"strict decoding does not accept a partial map", correct.URL, "warehouse=north&ref=%ZZ", 400, "invalid query"},
		{"explicit empty is not absence", correct.URL, "warehouse=", 400, "invalid filter"},
		{"repeated filter is not a scalar", correct.URL, "warehouse=north&warehouse=south", 400, "invalid filter"},
		{"encoded plus stays in the warehouse reference", correct.URL, params.Encode(), 200, "3"},
		{"bare plus turns into a space", correct.URL, "ref=LAB+000021", 400, "invalid filter"},
	} {
		t.Run(c.name, func(t *testing.T) {
			res, err := client.Get(c.base + "/shipments?" + c.query)
			if err != nil {
				t.Fatal(err)
			}
			defer res.Body.Close()
			body, err := io.ReadAll(res.Body)
			if err != nil || res.StatusCode != c.code || strings.TrimSpace(string(body)) != c.body {
				t.Fatalf("http=%d body=%q err=%v; want %d %q", res.StatusCode, body, err, c.code, c.body)
			}
			t.Logf("http=%d business result=%q", res.StatusCode, strings.TrimSpace(string(body)))
		})
	}
}
