package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

// Choose the evidence contract from the close record, never from the file.
// V1 needs an independently verified single-batch range. V2 also requires
// the publisher to declare that batch on every stored message.
type rewardEvidence int

const (
	bodyOnly          rewardEvidence = 1
	requireBatch      rewardEvidence = 2
	rewardBatchHeader                = "Reward-Batch"
)

var (
	closeToken       = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`)
	errBatchEvidence = errors.New("missing, ambiguous or mismatched reward batch")
)

// A publication number is stable across retries of the same immutable
// payload. A PubAck (especially a duplicate) still needs range reconciliation.
func publishClosedReward(ctx context.Context, js jetstream.JetStream, batch, number string, a award) (*jetstream.PubAck, error) {
	if !closeToken.MatchString(batch) || !closeToken.MatchString(number) || !validAward(a) {
		return nil, errors.New("invalid closed reward")
	}
	data, err := json.Marshal(a)
	if err != nil {
		return nil, err
	}
	msg := &nats.Msg{Subject: subject, Header: nats.Header{rewardBatchHeader: {batch}}, Data: data}
	ack, err := js.PublishMsg(ctx, msg, jetstream.WithMsgID(batch+":"+number))
	if err != nil {
		return nil, err
	}
	if ack.Stream != streamName || ack.Sequence == 0 {
		return nil, errors.New("unexpected reward publication receipt")
	}
	return ack, nil
}

// nats.Header is case-sensitive and Get returns just the first value.
// Refuse lookalike names and repeated keys, even if the values agree.
func checkBatchHeader(h nats.Header, want string) error {
	for key := range h {
		if key != rewardBatchHeader && strings.EqualFold(strings.TrimSpace(key), rewardBatchHeader) {
			return errBatchEvidence
		}
	}
	values := h[rewardBatchHeader]
	if len(values) != 1 || values[0] != want {
		return errBatchEvidence
	}
	return nil
}

func (mode rewardEvidence) validate(id string) error {
	switch mode {
	case bodyOnly:
		return nil
	case requireBatch:
		if closeToken.MatchString(id) {
			return nil
		}
	}
	return errBatchEvidence
}

// Check the exact records used for comparison or sealing, with no second
// fetch. A single foreign row invalidates the entire close, including rows
// that match neither an order nor an event in the payment plan.
func (mode rewardEvidence) read(ctx context.Context, js jetstream.JetStream, m rewardManifest) ([]publication, error) {
	if err := mode.validate(m.ID); err != nil {
		return nil, err
	}
	batch, err := readRewardWindow(ctx, js, m.Window)
	if err != nil || mode == bodyOnly {
		return batch, err
	}
	for _, p := range batch {
		if err := checkBatchHeader(p.raw.Header, m.ID); err != nil {
			return nil, fmt.Errorf("sequence %d: %w", p.raw.Sequence, err)
		}
	}
	return batch, nil
}
