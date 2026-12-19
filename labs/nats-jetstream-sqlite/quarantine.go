package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strings"
	"unicode/utf8"

	"github.com/nats-io/nats.go/jetstream"
)

// One ledger per merchant and stream incarnation. An unreadable event cannot
// supply its own identity. Sequence identifies a publication, not an order.
const quarantineSchema = `
 CREATE TABLE reward_quarantine (
   stream TEXT NOT NULL, stream_seq INTEGER NOT NULL CHECK(stream_seq > 0),
   body BLOB NOT NULL, reason TEXT NOT NULL,
   PRIMARY KEY(stream, stream_seq)
 ) STRICT;`

const quarantined = "QUARANTINED"

func validAward(a award) bool {
	validID := func(id string) bool {
		return id != "" && strings.TrimSpace(id) == id && utf8.ValidString(id) &&
			!strings.ContainsAny(id, "\x00\uFFFD")
	}
	return validID(a.Event) && validID(a.Order) && a.Member > 0 && a.Points > 0
}

// This subject has a closed four-field contract. Inspect decoded names before
// assignment: unmarshalling directly into a struct can overwrite a payee.
// json.Valid also rejects a second object or trailing garbage.
func decodeReward(body []byte) (award, string) {
	if !utf8.Valid(body) || !json.Valid(body) {
		return award{}, "BAD_JSON"
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	if first, err := dec.Token(); err != nil || first != json.Delim('{') {
		return award{}, "NOT_OBJECT"
	}
	var a award
	fields := map[string]any{
		"event_id": &a.Event, "order_id": &a.Order, "member_id": &a.Member, "points": &a.Points,
	}
	for dec.More() {
		tok, err := dec.Token()
		name, ok := tok.(string)
		if err != nil || !ok {
			return award{}, "BAD_JSON"
		}
		dst, known := fields[name]
		if !known {
			return award{}, "UNKNOWN_FIELD"
		}
		if dst == nil {
			return award{}, "DUPLICATE_FIELD"
		}
		fields[name] = nil
		if err := dec.Decode(dst); err != nil {
			return award{}, "BAD_VALUE"
		}
	}
	// A missing or null field leaves its zero value, which is never valid.
	if !validAward(a) {
		return award{}, "BAD_VALUE"
	}
	return a, ""
}

func keepRejected(ctx context.Context, db *sql.DB, seq uint64, body []byte, reason string) error {
	if seq == 0 || seq > math.MaxInt64 || reason == "" {
		return errors.New("invalid quarantine identity or reason")
	}
	if body == nil {
		body = []byte{}
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	_, err = tx.ExecContext(ctx, `INSERT INTO reward_quarantine(stream,stream_seq,body,reason)
        VALUES(?,?,?,?) ON CONFLICT(stream,stream_seq) DO NOTHING`, streamName, seq, body, reason)
	if err != nil {
		return err
	}

	// Verify both replays and first writes. A trigger can silently skip an insert.
	var saved []byte
	var why string
	err = tx.QueryRowContext(ctx, `SELECT body,reason FROM reward_quarantine
        WHERE stream=? AND stream_seq=?`, streamName, seq).Scan(&saved, &why)
	if err != nil {
		return err
	}
	if !bytes.Equal(saved, body) || why != reason {
		return errors.New("quarantine record mismatch")
	}
	if err = tx.Commit(); err != nil {
		return fmt.Errorf("commit quarantine: %w", err)
	}
	return nil
}

// After MaxDeliver, recover the original invalid publication from the same
// retained stream. Never grant points or ACK a different delivery here.
func recoverRejected(ctx context.Context, db *sql.DB, js jetstream.JetStream, seq uint64) error {
	stream, err := js.Stream(ctx, streamName)
	if err != nil {
		return err
	}
	raw, err := stream.GetMsg(ctx, seq)
	if err != nil {
		return err
	}
	if raw.Subject != subject || raw.Sequence != seq {
		return errors.New("wrong reward publication")
	}
	_, reason := decodeReward(raw.Data)
	if reason == "" {
		return errors.New("valid award requires ledger reconciliation")
	}
	return keepRejected(ctx, db, seq, raw.Data, reason)
}
