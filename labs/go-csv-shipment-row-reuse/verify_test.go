package shipment

import (
	"encoding/csv"
	"errors"
	"io"
	"reflect"
	"slices"
	"strings"
	"testing"
)

const sample = "000015,000042,2\n000016,000043,5\n000017,000044,1\n"

func batch(input io.Reader, reuse, snapshot bool) ([][]string, error) {
	r := csv.NewReader(input)
	r.FieldsPerRecord = 3
	r.ReuseRecord = reuse
	var result [][]string
	for {
		row, err := r.Read()
		switch {
		case errors.Is(err, io.EOF):
			return result, nil
		case err != nil:
			// Do not hand a partial batch to the downstream writer.
			return nil, err
		}
		if snapshot {
			row = slices.Clone(row)
		}
		result = append(result, row)
	}
}

func TestQueueRows(t *testing.T) {
	want := [][]string{{"000015", "000042", "2"}, {"000016", "000043", "5"},
		{"000017", "000044", "1"}}

	bad, err := batch(strings.NewReader(sample), true, false)
	wantBad := [][]string{want[2], want[2], want[2]}
	if err != nil || !reflect.DeepEqual(bad, wantBad) {
		t.Fatalf("reuse without snapshot: %v, %v", bad, err)
	}

	for _, mode := range []struct {
		reuse, snapshot bool
	}{{false, false}, {true, true}} {
		rows, err := batch(strings.NewReader(sample), mode.reuse, mode.snapshot)
		if err != nil || !reflect.DeepEqual(rows, want) {
			t.Fatalf("mode=%+v: %v, %v", mode, rows, err)
		}
		// Mutating one retained row must not touch the next one.
		rows[0][1] = "edited"
		if rows[1][1] != "000043" {
			t.Fatalf("mode=%+v: rows still alias", mode)
		}
	}

	rows, err := batch(strings.NewReader("000015,000042,2\n000016,000043\n"), true, true)
	if rows != nil || !errors.Is(err, csv.ErrFieldCount) {
		t.Fatalf("malformed input published a partial batch: %v, %v", rows, err)
	}
	t.Log("reuse without snapshots => 000017 repeated 3 times; both safe modes preserve all IDs, SKUs and quantities; malformed row yields no batch")
}
