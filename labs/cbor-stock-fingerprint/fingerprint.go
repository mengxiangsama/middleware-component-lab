package stockfingerprint

import (
	"crypto/sha256"
	"errors"
	"fmt"

	"github.com/fxamacker/cbor/v2"
)

var errIncompleteStock = errors.New("stock snapshot requires a SKU, positive revision, and nonnegative units")

type stockSnapshot struct {
	SKU      string `cbor:"sku"`
	Revision uint64 `cbor:"rev"`
	Units    *int64 `cbor:"units"`
}

// Fingerprinter validates one stock snapshot schema before encoding it deterministically.
type Fingerprinter struct {
	decode cbor.DecMode
	encode cbor.EncMode
}

// NewFingerprinter prepares reusable decoder and deterministic encoder modes.
func NewFingerprinter() (Fingerprinter, error) {
	decode, err := (cbor.DecOptions{
		DupMapKey:         cbor.DupMapKeyEnforcedAPF,
		ExtraReturnErrors: cbor.ExtraDecErrorUnknownField,
		FieldNameMatching: cbor.FieldNameMatchingCaseSensitive,
	}).DecMode()
	if err != nil {
		return Fingerprinter{}, err
	}

	encode, err := cbor.CoreDetEncOptions().EncMode()
	if err != nil {
		return Fingerprinter{}, err
	}
	return Fingerprinter{decode: decode, encode: encode}, nil
}

// Fingerprint computes the hash of the normalized stock snapshot.
func (f Fingerprinter) Fingerprint(payload []byte) ([sha256.Size]byte, error) {
	canonical, err := f.canonicalize(payload)
	if err != nil {
		return [sha256.Size]byte{}, err
	}
	return sha256.Sum256(canonical), nil
}

func (f Fingerprinter) canonicalize(payload []byte) ([]byte, error) {
	var snapshot stockSnapshot
	if err := f.decode.Unmarshal(payload, &snapshot); err != nil {
		return nil, fmt.Errorf("decode stock snapshot: %w", err)
	}
	if snapshot.SKU == "" || snapshot.Revision == 0 || snapshot.Units == nil || *snapshot.Units < 0 {
		return nil, errIncompleteStock
	}
	return f.encode.Marshal(snapshot)
}
