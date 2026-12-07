package report

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
)

type Shipment struct {
	Tracking string `json:"tracking"`
	Units    int64  `json:"units"`
}

type Report struct {
	IDs   []string
	Units int64
}

// Read has bounded per-line bytes; a failed scan never returns a partial report.
func Read(source io.Reader, maxLineBytes int) (Report, error) {
	if maxLineBytes <= 0 {
		return Report{}, errors.New("positive line limit required")
	}
	scanner := bufio.NewScanner(source)
	scanner.Buffer(make([]byte, 0, min(4096, maxLineBytes)), maxLineBytes)
	var result Report
	for scanner.Scan() {
		var row Shipment
		line := len(result.IDs) + 1
		if err := json.Unmarshal(scanner.Bytes(), &row); err != nil {
			return Report{}, fmt.Errorf("shipment line %d: %w", line, err)
		}
		if row.Tracking == "" || row.Units <= 0 || row.Units > 1_000_000 {
			return Report{}, fmt.Errorf("shipment line %d: invalid tracking or quantity", line)
		}
		result.IDs = append(result.IDs, row.Tracking)
		result.Units += row.Units
	}
	if err := scanner.Err(); err != nil {
		return Report{}, fmt.Errorf("shipment line %d: %w", len(result.IDs)+1, err)
	}
	return result, nil
}
