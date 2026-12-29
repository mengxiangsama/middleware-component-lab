package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"

	"github.com/nats-io/nats.go/jetstream"
)

// One independently sealed entry per stored sequence, not per publish attempt.
type releaseEntry struct {
	Batch, Number string
	Award         award
}

// Read the entire closed interval once. Only disjoint orders and events
// may be attributed to separate batches under this contract.
func auditInterleaved(ctx context.Context, payments, ledger *sql.DB, js jetstream.JetStream,
	m rewardManifest, releases map[uint64]releaseEntry) (*coverageReport, error) {
	if err := requireBatch.validate(m.ID); err != nil {
		return nil, err
	}
	if err := validRewardWindow(m.Window); err != nil {
		return nil, err
	}
	if uint64(len(releases)) != m.Window.Last-m.Window.First+1 {
		return nil, fmt.Errorf("incomplete release list")
	}
	plan, err := plannedAwards(ctx, payments, m)
	if err != nil {
		return nil, err
	}
	events, orders := map[string]string{}, map[string]string{}
	for _, a := range plan {
		events[a.Event] = m.ID
		orders[a.Order] = m.ID
	}
	all, err := readRewardWindow(ctx, js, m.Window)
	if err != nil {
		return nil, err
	}
	numbers := map[string]bool{}
	var selected []publication
	for _, p := range all {
		seq := p.raw.Sequence
		e, ok := releases[seq]
		id := e.Batch + ":" + e.Number
		if !ok || !closeToken.MatchString(e.Batch) || !closeToken.MatchString(e.Number) ||
			numbers[id] || !validAward(e.Award) || p.reason != "" ||
			checkBatchHeader(p.raw.Header, e.Batch) != nil ||
			checkSingleHeader(p.raw.Header, jetstream.MsgIDHeader, id) != nil {
			return nil, fmt.Errorf("invalid release at sequence %d", seq)
		}
		data, err := json.Marshal(e.Award)
		if err != nil || !bytes.Equal(p.raw.Data, data) {
			return nil, fmt.Errorf("release body mismatch at sequence %d", seq)
		}
		numbers[id] = true
		if owner := orders[p.a.Order]; owner != "" && owner != e.Batch {
			return nil, fmt.Errorf("cross-batch order at sequence %d", seq)
		}
		if owner := events[p.a.Event]; owner != "" && owner != e.Batch {
			return nil, fmt.Errorf("cross-batch event at sequence %d", seq)
		}
		orders[p.a.Order], events[p.a.Event] = e.Batch, e.Batch
		if e.Batch == m.ID {
			selected = append(selected, p)
		}
	}
	return compareRewards(ctx, ledger, plan, selected)
}
