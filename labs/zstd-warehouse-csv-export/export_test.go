package warehousecsv

import (
	"crypto/sha256"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestStreamingWarehouseExport(t *testing.T) {
	const orders = 512
	temporary := t.TempDir()
	plain := createFile(t, filepath.Join(temporary, "shipments.csv"))
	archive := createFile(t, filepath.Join(temporary, "shipments.csv.zst"))
	writeFixture(t, plain, orders)

	if _, err := plain.Seek(0, io.SeekStart); err != nil {
		t.Fatal(err)
	}
	digest, err := CompressCSV(archive, plain)
	if err != nil {
		t.Fatal(err)
	}

	plainSize := sizeOf(t, plain)
	archiveSize := sizeOf(t, archive)
	rawSHA := sha256.New()
	if _, err := io.Copy(rawSHA, io.NewSectionReader(plain, 0, plainSize)); err != nil {
		t.Fatal(err)
	}
	if want := [sha256.Size]byte(rawSHA.Sum(nil)); digest != want {
		t.Fatalf("export digest %x does not match original file %x", digest, want)
	}
	if archiveSize >= plainSize {
		t.Fatalf("fixture compressed to %d bytes from %d bytes", archiveSize, plainSize)
	}

	t.Run("archive round-trip", func(t *testing.T) {
		if err := VerifyCSV(io.NewSectionReader(archive, 0, archiveSize), orders, digest); err != nil {
			t.Fatal(err)
		}
		t.Logf("%d records, %d -> %d bytes, SHA-256 %x", orders, plainSize, archiveSize, digest)
	})

	t.Run("truncated frame checksum", func(t *testing.T) {
		err := VerifyCSV(io.NewSectionReader(archive, 0, archiveSize-2), orders, digest)
		if !errors.Is(err, io.ErrUnexpectedEOF) {
			t.Fatalf("truncated archive returned %v, want unexpected EOF", err)
		}
		t.Logf("truncated archive rejected: %v", err)
	})

	t.Run("incorrect manifest", func(t *testing.T) {
		wrongSHA := digest
		wrongSHA[0] ^= 1
		err := VerifyCSV(io.NewSectionReader(archive, 0, archiveSize), orders, wrongSHA)
		if err == nil || !strings.Contains(err.Error(), "SHA-256") {
			t.Fatalf("modified digest returned %v, want SHA-256 mismatch", err)
		}
		err = VerifyCSV(io.NewSectionReader(archive, 0, archiveSize), orders+1, digest)
		if err == nil || !strings.Contains(err.Error(), "rows: got 512, want 513") {
			t.Fatalf("wrong row count returned %v, want row count mismatch", err)
		}
		t.Log("complete archive rejected against wrong digest and wrong record count")
	})
}

func createFile(t *testing.T, path string) *os.File {
	t.Helper()
	file, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := file.Close(); err != nil {
			t.Error(err)
		}
	})
	return file
}

func sizeOf(t *testing.T, file *os.File) int64 {
	t.Helper()
	info, err := file.Stat()
	if err != nil {
		t.Fatal(err)
	}
	return info.Size()
}

func writeFixture(t *testing.T, destination io.Writer, rows int) {
	t.Helper()
	writer := csv.NewWriter(destination)
	if err := writer.Write([]string{"shipment_id", "warehouse", "status", "note"}); err != nil {
		t.Fatal(err)
	}
	for index := 1; index <= rows; index++ {
		note := "carrier scan accepted"
		if index == rows {
			note = "carrier scan,\nwarehouse confirmed"
		}
		row := []string{fmt.Sprintf("shipment-%04d", index), "warehouse-east", "dispatched", note}
		if err := writer.Write(row); err != nil {
			t.Fatal(err)
		}
	}
	writer.Flush()
	if err := writer.Error(); err != nil {
		t.Fatal(err)
	}
}
