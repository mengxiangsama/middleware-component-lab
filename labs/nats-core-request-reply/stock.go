package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"

	"github.com/nats-io/nats.go"
)

var (
	errMissingSKU = errors.New("SKU not found")
	errBadReply   = errors.New("invalid inventory response")
)

// lookup returns a quantity only for a confirmed stock response.
// The caller owns the deadline. A timeout does not cancel the worker.
func lookup(ctx context.Context, conn *nats.Conn, subject, item string) (*stockReply, error) {
	if _, ok := ctx.Deadline(); !ok || item == "" {
		return nil, errors.New("stock lookup needs a deadline and SKU")
	}
	msg, err := conn.RequestWithContext(ctx, subject, []byte(item))
	if err != nil {
		return nil, fmt.Errorf("inventory request: %w", err)
	}
	return decodeStock(msg.Data, item)
}

// Strict flat contract: sku, worker and exactly one of available or missing=true.
// Decode keys individually so duplicate fields cannot silently replace a value.
func decodeStock(data []byte, item string) (*stockReply, error) {
	d := json.NewDecoder(bytes.NewReader(data))
	if start, err := d.Token(); err != nil || start != json.Delim('{') {
		return nil, errBadReply
	}
	var reply stockReply
	var quantity *int
	var missing bool
	seen := make(map[string]bool)
	for d.More() {
		token, err := d.Token()
		key, ok := token.(string)
		if err != nil || !ok || seen[key] {
			return nil, errBadReply
		}
		seen[key] = true
		switch key {
		case "sku":
			err = d.Decode(&reply.SKU)
		case "worker":
			err = d.Decode(&reply.Worker)
		case "available":
			err = d.Decode(&quantity)
		case "missing":
			err = d.Decode(&missing)
		default:
			return nil, errBadReply
		}
		if err != nil {
			return nil, errBadReply
		}
	}
	if end, err := d.Token(); err != nil || end != json.Delim('}') {
		return nil, errBadReply
	}
	if _, err := d.Token(); err != io.EOF || reply.SKU != item || reply.Worker == "" ||
		seen["missing"] == seen["available"] {
		return nil, errBadReply
	}
	if missing {
		return nil, errMissingSKU
	}
	if quantity == nil || *quantity < 0 {
		return nil, errBadReply
	}
	reply.Available = *quantity
	return &reply, nil
}
