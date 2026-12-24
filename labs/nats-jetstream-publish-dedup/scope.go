package main

import (
	"context"
	"fmt"

	"github.com/nats-io/nats.go/jetstream"
)

// Use separate subjects in one stream. A PubAck alone cannot prove which event was stored.
func verifyScope(ctx context.Context, js jetstream.JetStream) error {
	const name = "LIFECYCLE"
	const sent = "lifecycle.dispatched"
	const revoked = "lifecycle.cancelled"
	const shipment = "SHP-1044"
	const cancelID = "cancel:outbox-817"
	const dispatchBody = `{"shipment":"SHP-1044","action":"dispatch"}`
	const cancelBody = `{"shipment":"SHP-1044","action":"cancel"}`
	stream, err := js.CreateStream(ctx, jetstream.StreamConfig{
		Name: name, Subjects: []string{sent, revoked}, Storage: jetstream.FileStorage, Duplicates: window,
	})
	if err != nil {
		return err
	}
	for _, step := range []struct {
		topic, id, body string
		seq             uint64
		duplicate       bool
	}{
		{sent, shipment, dispatchBody, 1, false},
		{revoked, shipment, cancelBody, 1, true},  // Bug: reused the shipment number.
		{revoked, cancelID, cancelBody, 2, false}, // Reconciled against the original outbox row.
		{revoked, cancelID, cancelBody, 2, true},
	} {
		ack, err := js.Publish(ctx, step.topic, []byte(step.body), jetstream.WithMsgID(step.id))
		if err != nil {
			return err
		}
		if ack.Stream != name || ack.Sequence != step.seq || ack.Duplicate != step.duplicate {
			return fmt.Errorf("%s id=%s unexpected ack %+v", step.topic, step.id, ack)
		}
		info, err := stream.Info(ctx)
		if err != nil {
			return err
		}
		msg, err := stream.GetMsg(ctx, ack.Sequence)
		if err != nil {
			return err
		}
		topic, id, body := sent, shipment, dispatchBody
		if step.seq == 2 {
			topic, id, body = revoked, cancelID, cancelBody
		}
		if info.State.Msgs != step.seq || msg.Subject != topic || msg.Header.Get(jetstream.MsgIDHeader) != id || string(msg.Data) != body {
			return fmt.Errorf("unexpected stream count=%d or stored event at %d: %s %s", info.State.Msgs, ack.Sequence, msg.Subject, msg.Data)
		}
		fmt.Printf("publish=%s id=%s duplicate=%t seq=%d stored=%s count=%d\n", step.topic, step.id, ack.Duplicate, ack.Sequence, msg.Subject, info.State.Msgs)
	}
	return nil
}
