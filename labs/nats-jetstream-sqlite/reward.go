package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"

	"github.com/nats-io/nats.go/jetstream"
)

// One merchant, one ORDER_PAID award per order. The producer supplies
// canonical identifiers and an immutable, authoritative award snapshot.
type award struct {
	Event  string `json:"event_id"`
	Order  string `json:"order_id"`
	Member int64  `json:"member_id"`
	Points int64  `json:"points"`
}

const rewardSchema = quarantineSchema + `
 CREATE TABLE received (
   event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL,
   member_id INTEGER NOT NULL, points INTEGER NOT NULL
 ) STRICT;
 CREATE TABLE awards (
   order_id TEXT PRIMARY KEY, event_id TEXT NOT NULL UNIQUE,
   member_id INTEGER NOT NULL, points INTEGER NOT NULL
 ) STRICT;
 CREATE TABLE balances (
   member_id INTEGER PRIMARY KEY, points INTEGER NOT NULL CHECK(points >= 0)
 ) STRICT;
 CREATE TABLE review (
   event_id TEXT NOT NULL, order_id TEXT NOT NULL,
   member_id INTEGER NOT NULL, points INTEGER NOT NULL, reason TEXT NOT NULL,
   PRIMARY KEY(event_id, order_id, member_id, points)
 ) STRICT;`

const (
	credited      = "CREDITED"
	replay        = "REPLAY"
	eventConflict = "EVENT_CONFLICT"
	orderConflict = "ORDER_CONFLICT"
)

// A conflict can be acknowledged only after a durable handoff to review.
// An error (including an uncertain ACK) must never trigger a new award ID.
func handleReward(ctx context.Context, db *sql.DB, msg jetstream.Msg) (string, error) {
	result, err := storeReward(ctx, db, msg)
	if err != nil {
		return "", err
	}
	return result, msg.DoubleAck(ctx)
}

func storeReward(ctx context.Context, db *sql.DB, msg jetstream.Msg) (string, error) {
	meta, err := msg.Metadata()
	if err != nil {
		return "", err
	}
	if meta.Stream != streamName || msg.Subject() != subject {
		return "", fmt.Errorf("unexpected reward source")
	}
	a, reason := decodeReward(msg.Data())
	if reason != "" {
		if err := keepRejected(ctx, db, meta.Sequence.Stream, msg.Data(), reason); err != nil {
			return "", err
		}
		return quarantined, nil
	}
	return postReward(ctx, db, a)
}

func postReward(ctx context.Context, db *sql.DB, a award) (string, error) {
	if !validAward(a) {
		return "", fmt.Errorf("invalid paid order reward")
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return "", err
	}
	defer tx.Rollback()
	result, err := recordReward(ctx, tx, a)
	if err != nil {
		return "", err
	}
	if err = tx.Commit(); err != nil {
		return "", fmt.Errorf("commit reward: %w", err)
	}
	return result, nil
}

func recordReward(ctx context.Context, tx *sql.Tx, a award) (string, error) {
	// Bind every event ID, including a new ID carrying an old order.
	_, err := tx.ExecContext(ctx, `INSERT INTO received(event_id,order_id,member_id,points)
  VALUES(?,?,?,?) ON CONFLICT(event_id) DO NOTHING`, a.Event, a.Order, a.Member, a.Points)
	if err != nil {
		return "", err
	}
	var original award
	err = tx.QueryRowContext(ctx, `SELECT event_id,order_id,member_id,points FROM received
  WHERE event_id=?`, a.Event).Scan(&original.Event, &original.Order, &original.Member, &original.Points)
	if err != nil {
		return "", err
	}
	if original != a {
		return holdForReview(ctx, tx, a, eventConflict)
	}

	var member, points int64
	err = tx.QueryRowContext(ctx, `SELECT member_id,points FROM awards WHERE order_id=?`, a.Order).Scan(&member, &points)
	switch {
	case err == nil:
		if member != a.Member || points != a.Points {
			return holdForReview(ctx, tx, a, orderConflict)
		}
		return replay, nil
	case !errors.Is(err, sql.ErrNoRows):
		return "", err
	}

	written, err := tx.ExecContext(ctx, `INSERT INTO awards(order_id,event_id,member_id,points)
  VALUES(?,?,?,?)`, a.Order, a.Event, a.Member, a.Points)
	if err := requireOne(written, err); err != nil {
		return "", err
	}
	written, err = tx.ExecContext(ctx, `INSERT INTO balances(member_id,points) VALUES(?,?)
  ON CONFLICT(member_id) DO UPDATE SET points=balances.points+excluded.points`, a.Member, a.Points)
	return credited, requireOne(written, err)
}

func requireOne(written sql.Result, err error) error {
	if err != nil {
		return err
	}
	n, err := written.RowsAffected()
	if err != nil {
		return err
	}
	if n != 1 {
		return fmt.Errorf("expected one reward write, got %d", n)
	}
	return nil
}

func holdForReview(ctx context.Context, tx *sql.Tx, a award, reason string) (string, error) {
	_, err := tx.ExecContext(ctx, `INSERT INTO review(event_id,order_id,member_id,points,reason)
  VALUES(?,?,?,?,?) ON CONFLICT(event_id,order_id,member_id,points) DO NOTHING`,
		a.Event, a.Order, a.Member, a.Points, reason)
	if err != nil {
		return "", err
	}
	// Zero affected rows can mean either a replay or a silently skipped write.
	var recorded string
	err = tx.QueryRowContext(ctx, `SELECT reason FROM review
  WHERE event_id=? AND order_id=? AND member_id=? AND points=?`,
		a.Event, a.Order, a.Member, a.Points).Scan(&recorded)
	if err != nil {
		return "", err
	}
	if recorded != reason {
		return "", fmt.Errorf("review reason changed")
	}
	return reason, nil
}
