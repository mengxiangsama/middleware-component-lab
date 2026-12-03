package warehousecsv

import (
	"crypto/sha256"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"slices"

	"github.com/klauspost/compress/zstd"
)

var columns = []string{"shipment_id", "warehouse", "status", "note"}

// CompressCSV copies an existing CSV stream into Zstandard and returns the
// SHA-256 of the original bytes after the compression frame is closed.
func CompressCSV(dst io.Writer, src io.Reader) ([sha256.Size]byte, error) {
	encoder, err := zstd.NewWriter(dst, zstd.WithEncoderConcurrency(1), zstd.WithEncoderCRC(true))
	if err != nil {
		return [sha256.Size]byte{}, fmt.Errorf("open zstd encoder: %w", err)
	}
	digest := sha256.New()
	_, copyErr := io.Copy(encoder, io.TeeReader(src, digest))
	if err := errors.Join(copyErr, encoder.Close()); err != nil {
		return [sha256.Size]byte{}, fmt.Errorf("write zstd export: %w", err)
	}
	return [sha256.Size]byte(digest.Sum(nil)), nil
}

// VerifyCSV reads the decoded CSV through EOF so the Zstandard decoder can
// validate the frame trailer, then checks the sender's record count and digest.
func VerifyCSV(src io.Reader, expectedRows int, expectedSHA [sha256.Size]byte) error {
	decoder, err := zstd.NewReader(src, zstd.WithDecoderConcurrency(1), zstd.WithDecodeBuffersBelow(0))
	if err != nil {
		return fmt.Errorf("open zstd export: %w", err)
	}
	defer decoder.Close()

	digest := sha256.New()
	reader := csv.NewReader(io.TeeReader(decoder, digest))
	reader.ReuseRecord = true
	header, err := reader.Read()
	if err != nil {
		return fmt.Errorf("read CSV header: %w", err)
	}
	if !slices.Equal(header, columns) {
		return fmt.Errorf("unexpected CSV header: %q", header)
	}

	rows := 0
	for {
		_, err := reader.Read()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return fmt.Errorf("read warehouse CSV after %d records: %w", rows, err)
		}
		rows++
	}

	if rows != expectedRows {
		return fmt.Errorf("warehouse CSV rows: got %d, want %d", rows, expectedRows)
	}
	if actualSHA := [sha256.Size]byte(digest.Sum(nil)); actualSHA != expectedSHA {
		return fmt.Errorf("warehouse CSV SHA-256: got %x, want %x", actualSHA, expectedSHA)
	}
	return nil
}
