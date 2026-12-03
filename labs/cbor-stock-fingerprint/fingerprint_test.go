package stockfingerprint

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"testing"

	"github.com/fxamacker/cbor/v2"
)

func TestDeterministicEncodingNormalizesKeyOrder(t *testing.T) {
	f := fingerprinter(t)
	first := wire(t, "a363736b756141637265760765756e69747303")
	second := wire(t, "a365756e69747303637265760763736b756141")
	expected := wire(t, "a3637265760763736b75614165756e69747303")

	if bytes.Equal(first, second) {
		t.Fatal("fixtures should use different key orders")
	}
	for _, input := range [][]byte{first, second} {
		canonical, err := f.canonicalize(input)
		if err != nil || !bytes.Equal(canonical, expected) {
			t.Fatalf("deterministic payload = %x, err = %v; want %x", canonical, err, expected)
		}
	}
	firstDigest := fingerprint(t, f, first)
	secondDigest := fingerprint(t, f, second)
	if firstDigest != secondDigest || firstDigest != sha256.Sum256(expected) {
		t.Fatalf("equivalent snapshots hashed differently: %x and %x", firstDigest, secondDigest)
	}
	for _, changed := range []string{
		"a363736b756141637265760765756e69747304", // units 4
		"a363736b756141637265760865756e69747303", // revision 8
	} {
		if fingerprint(t, f, wire(t, changed)) == firstDigest {
			t.Fatalf("changed snapshot retained its previous fingerprint: %s", changed)
		}
	}
	t.Logf("deterministic CBOR=%x sha256=%x", expected, firstDigest)
}

func TestRejectsAmbiguousIncompleteOrMalformedSnapshots(t *testing.T) {
	f := fingerprinter(t)
	duplicate := wire(t, "a463736b756141637265760765756e6974730363736b756142")
	unknown := wire(t, "a463736b756141637265760765756e69747303656578747261f5")
	incomplete := wire(t, "a263736b7561416372657607")

	var duplicateKey *cbor.DupMapKeyError
	if _, err := f.Fingerprint(duplicate); !errors.As(err, &duplicateKey) {
		t.Fatalf("duplicate SKU key error = %v, want DupMapKeyError", err)
	}
	var unknownField *cbor.UnknownFieldError
	if _, err := f.Fingerprint(unknown); !errors.As(err, &unknownField) {
		t.Fatalf("undeclared field error = %v, want UnknownFieldError", err)
	}
	if _, err := f.Fingerprint(incomplete); !errors.Is(err, errIncompleteStock) {
		t.Fatalf("missing units error = %v, want errIncompleteStock", err)
	}
	if _, err := f.Fingerprint(wire(t, "a363736b756141637265760765756e697473")); err == nil {
		t.Fatal("truncated CBOR should be rejected")
	}
}

func fingerprinter(t *testing.T) Fingerprinter {
	t.Helper()
	f, err := NewFingerprinter()
	if err != nil {
		t.Fatal(err)
	}
	return f
}

func wire(t *testing.T, encoding string) []byte {
	t.Helper()
	payload, err := hex.DecodeString(encoding)
	if err != nil {
		t.Fatal(err)
	}
	return payload
}

func fingerprint(t *testing.T, f Fingerprinter, payload []byte) [sha256.Size]byte {
	t.Helper()
	digest, err := f.Fingerprint(payload)
	if err != nil {
		t.Fatal(err)
	}
	return digest
}
