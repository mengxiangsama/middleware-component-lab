package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"

	"github.com/nats-io/nats.go/jetstream"
)

// ID and Count come from the payment-side close record. The separately
// closed stream range must cover this batch, not just its successful orders.
type rewardManifest struct {
	ID     string
	Count  int
	Window rewardWindow
}

type orderCoverage struct {
	OrderID     string
	Publication string   // comparison with the expected grant, independent of accounting
	Ledger      string   // status for the expected event at one SQLite snapshot
	Sequences   []uint64 // same order or same event, including contradictions
}

type coverageReport struct {
	Orders       []orderCoverage
	Publications []rewardFinding
	Unexpected   []uint64 // valid publications for orders absent from the plan
}

const (
	exactPublication  = "EXACT"
	aliasPublication  = "ALIAS_ONLY"
	absentPublication = "NOT_IN_RANGE"
	wrongPublication  = "DISPUTED"
)

// Read an immutable export, never infer the expected count from the stream
// or from the rows that happened to arrive. One reward per order per merchant.
func plannedAwards(ctx context.Context, payments *sql.DB, m rewardManifest) ([]award, error) {
	if m.ID == "" || strings.TrimSpace(m.ID) != m.ID || m.Count < 1 || m.Count > 100 {
		return nil, errors.New("invalid reward manifest")
	}
	rows, err := payments.QueryContext(ctx, `SELECT position,event_id,order_id,member_id,points
        FROM expected_rewards WHERE batch_id=? ORDER BY position LIMIT 101`, m.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	events, orders := map[string]bool{}, map[string]bool{}
	var plan []award
	for rows.Next() {
		var pos int
		var a award
		if err := rows.Scan(&pos, &a.Event, &a.Order, &a.Member, &a.Points); err != nil {
			return nil, err
		}
		if pos != len(plan)+1 || pos > m.Count || !validAward(a) || events[a.Event] || orders[a.Order] {
			return nil, fmt.Errorf("invalid reward manifest row %d", pos)
		}
		events[a.Event], orders[a.Order] = true, true
		plan = append(plan, a)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(plan) != m.Count {
		return nil, errors.New("incomplete reward manifest")
	}
	return plan, nil
}

// Read-only. A publication gap is a reason to investigate, never permission to issue points.
func auditManifest(ctx context.Context, payments, ledger *sql.DB, js jetstream.JetStream, m rewardManifest) (*coverageReport, error) {
	return bodyOnly.auditManifest(ctx, payments, ledger, js, m)
}

func (mode rewardEvidence) auditManifest(ctx context.Context, payments, ledger *sql.DB, js jetstream.JetStream, m rewardManifest) (*coverageReport, error) {
	plan, err := plannedAwards(ctx, payments, m)
	if err != nil {
		return nil, err
	}
	batch, err := mode.read(ctx, js, m)
	if err != nil {
		return nil, err
	}
	return compareRewards(ctx, ledger, plan, batch)
}

func compareRewards(ctx context.Context, ledger *sql.DB, plan []award, batch []publication) (*coverageReport, error) {
	orders := make(map[string]bool)
	eventOwner := make(map[string]string)
	for _, a := range plan {
		orders[a.Order] = true
		eventOwner[a.Event] = a.Order
	}
	var report coverageReport
	for _, p := range batch {
		if p.reason != "" {
			return nil, fmt.Errorf("unidentified reward at %d: inspect quarantine first", p.raw.Sequence)
		}
		if !orders[p.a.Order] {
			report.Unexpected = append(report.Unexpected, p.raw.Sequence)
		}
	}
	tx, err := ledger.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	report.Publications, err = inspectWindow(ctx, tx, batch)
	if err != nil {
		return nil, err
	}
	for _, want := range plan {
		f, err := inspectAward(ctx, tx, want, rewardFinding{})
		if err != nil {
			return nil, err
		}
		row := orderCoverage{OrderID: want.Order, Publication: absentPublication, Ledger: f.Status}
		for _, p := range batch {
			got := p.a
			if got.Order != want.Order && got.Event != want.Event {
				continue
			}
			row.Sequences = append(row.Sequences, p.raw.Sequence)
			// Even if member and points match, an event reserved for
			// another planned order is not an independent alias.
			owner, reserved := eventOwner[got.Event]
			// Never let a later exact match hide conflicting evidence.
			switch {
			case p.disputed || (reserved && owner != got.Order) || got.Order != want.Order ||
				got.Member != want.Member || got.Points != want.Points:
				row.Publication = wrongPublication
			case row.Publication == wrongPublication:
				continue
			case got.Event == want.Event:
				row.Publication = exactPublication
			case row.Publication == absentPublication:
				row.Publication = aliasPublication
			}
		}
		report.Orders = append(report.Orders, row)
	}
	if err := tx.Commit(); err != nil {
		return nil, err
	}
	return &report, nil
}
