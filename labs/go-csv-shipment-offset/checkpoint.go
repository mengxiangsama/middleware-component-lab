package shipment

import (
	"crypto/sha256"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"strconv"
)

const contract = "shipment-v1-crlf-utf8"

type Checkpoint struct {
	Digest   [32]byte
	Contract string
	Offset   int64
}

type Shipment struct {
	Waybill, Note string
	Pieces        int
}

type Reader struct {
	file  *os.File
	csv   *csv.Reader
	point Checkpoint
}

// Open only an already sealed, immutable artifact. The saved checkpoint is trusted
// state created after registration succeeded, never an offset supplied by a client.
func Open(path string, last *Checkpoint) (*Reader, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	fail := func(err error) (*Reader, error) { f.Close(); return nil, err }

	h := sha256.New()
	size, err := io.Copy(h, f)
	if err != nil {
		return fail(err)
	}
	point := Checkpoint{Digest: [32]byte(h.Sum(nil)), Contract: contract}
	if last != nil {
		if last.Digest != point.Digest || last.Contract != contract || last.Offset <= 0 || last.Offset > size {
			return fail(errors.New("checkpoint does not match immutable CSV or format"))
		}
		point.Offset = last.Offset
	}
	if _, err := f.Seek(point.Offset, io.SeekStart); err != nil {
		return fail(err)
	}

	parse := csv.NewReader(f)
	parse.FieldsPerRecord = 3
	if last == nil {
		header, err := parse.Read()
		if err != nil || !slices.Equal(header, []string{"waybill", "note", "pieces"}) {
			return fail(errors.New("unexpected shipment header"))
		}
	}
	return &Reader{file: f, csv: parse, point: point}, nil
}

func (r *Reader) Close() error { return r.file.Close() }

// The caller may persist proposed only after the business effect is committed.
// InputOffset is relative to the start of this parser, not the whole artifact.
func (r *Reader) Next() (Shipment, Checkpoint, error) {
	row, err := r.csv.Read()
	if err != nil {
		return Shipment{}, Checkpoint{}, err
	}
	n, err := strconv.Atoi(row[2])
	if err != nil || n < 1 || row[0] == "" {
		return Shipment{}, Checkpoint{}, fmt.Errorf("invalid shipment row")
	}
	proposed := r.point
	proposed.Offset += r.csv.InputOffset()
	return Shipment{Waybill: row[0], Note: row[1], Pieces: n}, proposed, nil
}
