package report

import (
	"bufio"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func shipment(units int64, id string, noteBytes int) string {
	line, err := json.Marshal(struct {
		Shipment
		Note string `json:"note"`
	}{Shipment{id, units}, strings.Repeat("x", noteBytes)})
	if err != nil {
		panic(err)
	}
	return string(line) + "\n"
}

func TestPartialReportVersusCheckedScan(t *testing.T) {
	file := filepath.Join(t.TempDir(), "shipment.ndjson")
	data := shipment(2, "000021", 0) + shipment(5, "000038", 80*1024) + shipment(7, "000052", 0)
	if err := os.WriteFile(file, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
	f, err := os.Open(file)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	s := bufio.NewScanner(f)
	var count int
	var units int64
	for s.Scan() {
		var row Shipment
		if err := json.Unmarshal(s.Bytes(), &row); err != nil {
			t.Fatal(err)
		}
		count++
		units += row.Units
	}
	if count != 1 || units != 2 || s.Err() == nil {
		t.Fatalf("unchecked path: %d rows, %d units, scan error=%v", count, units, s.Err())
	}
	t.Logf("default capacity, if Err is ignored: %d row, %d units; actual error=%v", count, units, s.Err())

	for _, test := range []struct {
		budget  int
		wantErr bool
	}{{64 * 1024, true}, {128 * 1024, false}} {
		if _, err := f.Seek(0, 0); err != nil {
			t.Fatal(err)
		}
		report, err := Read(f, test.budget)
		if test.wantErr {
			if err == nil || !strings.Contains(err.Error(), "line 2") || !reflect.DeepEqual(report, Report{}) {
				t.Fatalf("budget %d: got %+v, %v", test.budget, report, err)
			}
			t.Logf("checked 64 KiB: no partial result; %v", err)
			continue
		}
		if err != nil || report.Units != 14 || !reflect.DeepEqual(report.IDs, []string{"000021", "000038", "000052"}) {
			t.Fatalf("checked 128 KiB: %+v, %v", report, err)
		}
		t.Logf("checked 128 KiB: %+v", report)
	}
}

func TestOverContractAndMalformedRows(t *testing.T) {
	for _, row := range []string{shipment(1, "000100", 130*1024), "{bad}\n", shipment(0, "000100", 0)} {
		result, err := Read(strings.NewReader(shipment(2, "000021", 0)+row), 128*1024)
		if err == nil || !strings.Contains(err.Error(), "line 2") || !reflect.DeepEqual(result, Report{}) {
			t.Fatalf("second row must reject the complete report: %+v, %v", result, err)
		}
	}
}
