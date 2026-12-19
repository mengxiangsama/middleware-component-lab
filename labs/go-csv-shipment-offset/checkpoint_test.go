package shipment

import (
	"encoding/csv"
	"errors"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

const wire = "waybill,note,pieces\r\n000042,\"东仓\r\n三楼\",2\r\n000043,west,4\r\n000044,待核收,1\r\n"

func write(t *testing.T, value string) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "shipment.csv")
	if err := os.WriteFile(p, []byte(value), 0o600); err != nil {
		t.Fatal(err)
	}
	return p
}

func open(t *testing.T, p string, cp *Checkpoint) *Reader {
	t.Helper()
	r, err := Open(p, cp)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close() })
	return r
}

func TestRestartAtCSVRecordBoundary(t *testing.T) {
	p := write(t, wire)
	f, err := os.Open(p)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	raw := csv.NewReader(f)
	if _, err = raw.Read(); err != nil {
		t.Fatal(err)
	}
	if _, err = raw.Read(); err != nil {
		t.Fatal(err)
	}
	readAhead, err := f.Seek(0, io.SeekCurrent)
	if err != nil || readAhead != int64(len(wire)) || readAhead <= raw.InputOffset() {
		t.Fatalf("raw file position=%d, record end=%d, err=%v", readAhead, raw.InputOffset(), err)
	}

	var actual []string
	total := 0
	var cp *Checkpoint
	for i, want := range []string{"000042", "000043", "000044"} {
		r := open(t, p, cp)
		row, next, err := r.Next()
		if err != nil || row.Waybill != want {
			t.Fatalf("step %d: got %+v, %v, want %s", i, row, err, want)
		}
		if i == 0 && (row.Note != "东仓\n三楼" || next.Offset != raw.InputOffset()) {
			t.Fatalf("multiline note/offset mismatch: %+v %+v", row, next)
		}
		actual, total = append(actual, row.Waybill), total+row.Pieces
		cp = &next // Here the intentionally in-memory side effect already succeeded.
		r.Close()
	}
	if !slices.Equal(actual, []string{"000042", "000043", "000044"}) || total != 7 {
		t.Fatalf("wrong business result: %v/%d", actual, total)
	}
	r := open(t, p, cp)
	if _, _, err := r.Next(); !errors.Is(err, io.EOF) {
		t.Fatalf("expected EOF, got %v", err)
	}
	replaced := write(t, strings.Replace(wire, "west", "east", 1))
	if wrong, err := Open(replaced, cp); err == nil {
		wrong.Close()
		t.Fatal("resumed a different same-size file")
	}
	t.Logf("raw cursor=%d; first record end=%d; reopened %v / %d pieces", readAhead, raw.InputOffset(), actual, total)
}

func TestBadRowDoesNotProduceCheckpoint(t *testing.T) {
	for _, broken := range []string{
		strings.Replace(wire, "west,4", "west,no", 1),
		strings.Replace(wire, "west,4", "\"west,4", 1),
	} {
		p := write(t, broken)
		r := open(t, p, nil)
		_, cp, err := r.Next()
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ {
			restarted := open(t, p, &cp)
			_, proposed, err := restarted.Next()
			if err == nil || proposed != (Checkpoint{}) {
				t.Fatalf("bad row advanced checkpoint: %+v; error=%v", proposed, err)
			}
			restarted.Close()
		}
	}
}
