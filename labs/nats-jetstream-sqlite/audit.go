package main

import (
	"bytes"
	"context"
	"database/sql"
	"errors"
	"fmt"
	"math"
	"time"

	"github.com/nats-io/nats.go/jetstream"
)

// Supplied from a trusted provisioning record and a closed publisher range.
// Never derive First from the oldest remaining message or from the ACK floor.
type rewardWindow struct {
	Created time.Time
	First   uint64
	Last    uint64
}

type rewardFinding struct {
	Sequence       uint64
	EventID        string
	OrderID        string
	Status         string
	ReviewRecorded bool // an exact conflict record exists, not an approval
	Disputed       bool // this order is involved in contradictory claims in this window
}

const (
	matchedReward = "MATCHED"
	unboundReplay = "ORDER_ONLY"
	missingReward = "NO_POSTING"
	missingReject = "NO_QUARANTINE"
	checkLedger   = "CHECK_LEDGER"
)

type publication struct {
	raw      *jetstream.RawStreamMsg
	a        award
	reason   string
	disputed bool
}

// Audit publications, not delivery attempts. No pull, ACK, republish or grant.
// Fetch first so that a network stall cannot hold the SQLite snapshot open.
func auditRewards(ctx context.Context, db *sql.DB, js jetstream.JetStream, w rewardWindow) ([]rewardFinding, error) {
	batch, err := readRewardWindow(ctx, js, w)
	if err != nil {
		return nil, err
	}
	tx, err := db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	findings, err := inspectWindow(ctx, tx, batch)
	if err != nil {
		return nil, err
	}
	if err := tx.Commit(); err != nil {
		return nil, err
	}
	return findings, nil
}

func inspectWindow(ctx context.Context, tx *sql.Tx, batch []publication) ([]rewardFinding, error) {
	var findings []rewardFinding
	for _, entry := range batch {
		f, err := inspectReward(ctx, tx, entry.raw, entry.a, entry.reason)
		if err != nil {
			return nil, fmt.Errorf("inspect reward %d: %w", entry.raw.Sequence, err)
		}
		f.Disputed = entry.disputed
		findings = append(findings, f)
	}
	return findings, nil
}

func readRewardWindow(ctx context.Context, js jetstream.JetStream, w rewardWindow) ([]publication, error) {
	if err := validRewardWindow(w); err != nil {
		return nil, err
	}
	stream, err := js.Stream(ctx, streamName)
	if err != nil {
		return nil, err
	}
	checkSource := func() error {
		info, err := stream.Info(ctx)
		if err != nil {
			return err
		}
		if info.Config.Name != streamName || !info.Created.Equal(w.Created) ||
			info.Config.Retention != jetstream.LimitsPolicy {
			return errors.New("reward source changed")
		}
		return nil
	}
	if err := checkSource(); err != nil {
		return nil, err
	}
	batch, err := collectRewards(w, func(seq uint64) (*jetstream.RawStreamMsg, error) {
		return stream.GetMsg(ctx, seq)
	})
	if err != nil {
		return nil, err
	}
	if err := checkSource(); err != nil {
		return nil, err
	}

	return batch, nil
}

func validRewardWindow(w rewardWindow) error {
	if w.Created.IsZero() || w.First == 0 || w.Last < w.First || w.Last > math.MaxInt64 || w.Last-w.First >= 100 {
		return errors.New("invalid reward range")
	}
	return nil
}

// Both the live and archived readers require a complete, validated window.
// Recompute disputes from the original bodies, never from a saved verdict.
func collectRewards(w rewardWindow, load func(uint64) (*jetstream.RawStreamMsg, error)) ([]publication, error) {
	var batch []publication
	// The ledger alone cannot expose two conflicting publications that
	// both failed before the receipt was written. Flag their orders,
	// including aliases. Two IDs with the same order and terms are fine.
	byEvent := make(map[string]award)
	byOrder := make(map[string]award)
	disputed := make(map[string]bool)
	remaining := 8 << 20
	for seq := w.First; seq <= w.Last; seq++ {
		raw, err := load(seq)
		if err != nil {
			return nil, fmt.Errorf("reward sequence %d: %w", seq, err)
		}
		if raw.Subject != subject || raw.Sequence != seq || len(raw.Data) > remaining {
			return nil, fmt.Errorf("unexpected or oversized reward at %d", seq)
		}
		remaining -= len(raw.Data)
		a, reason := decodeReward(raw.Data)
		if reason == "" {
			if prior, ok := byEvent[a.Event]; ok && prior != a {
				disputed[prior.Order], disputed[a.Order] = true, true
			}
			if prior, ok := byOrder[a.Order]; ok && (prior.Member != a.Member || prior.Points != a.Points) {
				disputed[a.Order] = true
			}
			byEvent[a.Event], byOrder[a.Order] = a, a
		}
		batch = append(batch, publication{raw: raw, a: a, reason: reason})
	}
	for i := range batch {
		batch[i].disputed = disputed[batch[i].a.Order]
	}
	return batch, nil
}

func inspectReward(ctx context.Context, tx *sql.Tx, raw *jetstream.RawStreamMsg, a award, reason string) (rewardFinding, error) {
	f := rewardFinding{Sequence: raw.Sequence}
	var body []byte
	var savedReason string
	err := tx.QueryRowContext(ctx, `SELECT body,reason FROM reward_quarantine
		WHERE stream=? AND stream_seq=?`, streamName, raw.Sequence).Scan(&body, &savedReason)
	switch {
	case err == nil:
		if reason == "" || reason != savedReason || !bytes.Equal(body, raw.Data) {
			return f, errors.New("quarantine evidence mismatch")
		}
		f.Status = quarantined
		return f, nil
	case !errors.Is(err, sql.ErrNoRows):
		return f, err
	case reason != "":
		f.Status = missingReject
		return f, nil
	}

	return inspectAward(ctx, tx, a, f)
}

// Expected orders can have a ledger entry even when the selected stream
// window contains no corresponding publication. No sequence is invented.
func inspectAward(ctx context.Context, tx *sql.Tx, a award, f rewardFinding) (rewardFinding, error) {
	// Three identities matter: this event, this order and the first event
	// that actually funded the order. A later event can be a valid alias.
	f.EventID, f.OrderID = a.Event, a.Order
	var seen, sameEvent, paid, sameOrder, linked, orphan, hasReview bool
	var review string
	err := tx.QueryRowContext(ctx, `
		SELECT e.event_id IS NOT NULL,
		       COALESCE((e.order_id,e.member_id,e.points)=(?2,?3,?4),0),
		       a.order_id IS NOT NULL,
		       COALESCE((a.member_id,a.points)=(?3,?4),0),
		       orig.event_id IS NOT NULL,
		       owner.event_id IS NOT NULL AND (e.event_id IS NULL OR
		           (e.order_id,e.member_id,e.points)<>(owner.order_id,owner.member_id,owner.points)),
		       r.event_id IS NOT NULL, COALESCE(r.reason,'')
		  FROM (SELECT 1)
		  LEFT JOIN received e ON e.event_id=?1
		  LEFT JOIN awards a ON a.order_id=?2
		  LEFT JOIN awards owner ON owner.event_id=?1
		  LEFT JOIN received orig ON (orig.event_id,orig.order_id,orig.member_id,orig.points)
		                           =(a.event_id,a.order_id,a.member_id,a.points)
		  LEFT JOIN review r ON (r.event_id,r.order_id,r.member_id,r.points)=(?1,?2,?3,?4)`,
		a.Event, a.Order, a.Member, a.Points).Scan(&seen, &sameEvent, &paid, &sameOrder, &linked, &orphan, &hasReview, &review)
	if err != nil {
		return f, err
	}
	switch {
	case orphan, paid && !linked:
		f.Status = checkLedger
	case seen && !sameEvent:
		f.Status = eventConflict
	case seen && !paid:
		f.Status = checkLedger
	case paid && !sameOrder:
		f.Status = orderConflict
	case paid && !seen:
		f.Status = unboundReplay
	case paid:
		f.Status = matchedReward
	default:
		// An unbound alias can still point to a damaged order. Look
		// for earlier receipts and disputes before calling it unseen.
		var traces bool
		err := tx.QueryRowContext(ctx, `SELECT
			EXISTS(SELECT 1 FROM received WHERE order_id=?1)
			OR EXISTS(SELECT 1 FROM review WHERE order_id=?1 OR event_id=?2)`,
			a.Order, a.Event).Scan(&traces)
		if err != nil {
			return f, err
		}
		if traces {
			f.Status = checkLedger
		} else {
			f.Status = missingReward
		}
	}
	if hasReview {
		if (f.Status == eventConflict || f.Status == orderConflict) && review == f.Status && seen {
			f.ReviewRecorded = true
		} else {
			f.Status = checkLedger
		}
	}
	return f, nil
}
