package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/url"
	"os"
	"time"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

const (
	streamName = "SHIPMENTS"
	subject    = "shipments.dispatched"
	window     = 5 * time.Second
)

type event struct {
	id      string
	payload string
}

func main() {
	if len(os.Args) != 2 {
		log.Fatal("run verify.sh to start the isolated NATS server")
	}
	address, err := readAddress(os.Args[1])
	if err != nil {
		log.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if err := run(ctx, address); err != nil {
		log.Fatal(err)
	}
}

func readAddress(portsFile string) (string, error) {
	content, err := os.ReadFile(portsFile)
	if err != nil {
		return "", err
	}
	var listeners struct {
		NATS []string `json:"nats"`
	}
	if err := json.Unmarshal(content, &listeners); err != nil {
		return "", err
	}
	if len(listeners.NATS) != 1 {
		return "", fmt.Errorf("expected one lab NATS listener: %v", listeners.NATS)
	}
	address, err := url.Parse(listeners.NATS[0])
	if err != nil || address.Scheme != "nats" || address.Hostname() != "127.0.0.1" || address.Port() == "" {
		return "", fmt.Errorf("expected a disposable loopback NATS address: %v", listeners.NATS)
	}
	return address.String(), nil
}

func run(ctx context.Context, address string) error {
	client, err := nats.Connect(address, nats.NoReconnect(), nats.Timeout(2*time.Second))
	if err != nil {
		return err
	}
	defer client.Close()
	js, err := jetstream.New(client)
	if err != nil {
		return err
	}
	stream, err := js.CreateStream(ctx, jetstream.StreamConfig{
		Name: streamName, Subjects: []string{subject}, Storage: jetstream.FileStorage, Duplicates: window,
	})
	if err != nil {
		return err
	}
	info := stream.CachedInfo()
	if info.Config.Duplicates != window || info.State.Msgs != 0 {
		return fmt.Errorf("unexpected initial stream config/state: %+v", info)
	}
	fmt.Printf("NATS Server %s, stream %s, duplicate window=%s\n", client.ConnectedServerVersion(), streamName, window)

	first := event{"shipment-dispatched:SHP-1042", `{"shipment_id":"SHP-1042","warehouse":"east"}`}
	second := event{"shipment-dispatched:SHP-1043", `{"shipment_id":"SHP-1043","warehouse":"east"}`}
	firstSent := time.Now()
	if err := publishWithoutReceivingAck(address, first); err != nil {
		return fmt.Errorf("first publish: %w", err)
	}
	stored, err := waitForFirstMessage(ctx, stream)
	if err != nil {
		return fmt.Errorf("read back first publish: %w", err)
	}
	if err := validateStored(stored, first); err != nil {
		return err
	}
	fmt.Printf("First publisher had no Ack subscription; stream stored sequence=%d body=%s\n", stored.Sequence, stored.Data)

	// Change the body deliberately to check which payload the broker kept after this retry.
	if time.Since(firstSent) >= window {
		return errors.New("initial verification took longer than the duplicate window")
	}
	if err := expectPublish(ctx, js, event{first.id, `{"shipment_id":"SHP-1042","warehouse":"west"}`}, 1, true); err != nil {
		return err
	}
	if err := verifyStream(ctx, stream, first); err != nil {
		return err
	}
	fmt.Println("Retry within window returned duplicate=true, sequence=1; original east body and one message remained.")

	if err := expectPublish(ctx, js, second, 2, false); err != nil {
		return err
	}
	fmt.Println("Different message ID returned duplicate=false, sequence=2.")

	// The original write happened before the duplicate Ack, so waiting here clears that window.
	if err := pause(ctx, window+750*time.Millisecond); err != nil {
		return err
	}
	if err := expectPublish(ctx, js, first, 3, false); err != nil {
		return err
	}
	if err := verifyStream(ctx, stream, first, second, first); err != nil {
		return err
	}
	fmt.Println("After window expiry, original message ID returned duplicate=false, sequence=3; actual stream contains 3 messages.")
	return verifyScope(ctx, js)
}

func publishWithoutReceivingAck(address string, message event) error {
	publisher, err := nats.Connect(address, nats.NoReconnect(), nats.Timeout(2*time.Second))
	if err != nil {
		return err
	}
	defer publisher.Close()

	wire := nats.NewMsg(subject)
	wire.Reply = nats.NewInbox()
	wire.Header.Set(jetstream.MsgIDHeader, message.id)
	wire.Data = []byte(message.payload)
	// No client subscribes to this reply inbox, simulating a PubAck that does not reach the publisher.
	if err := publisher.PublishMsg(wire); err != nil {
		return err
	}
	return publisher.FlushTimeout(2 * time.Second)
}

func expectPublish(ctx context.Context, js jetstream.JetStream, message event, sequence uint64, duplicate bool) error {
	ack, err := js.Publish(ctx, subject, []byte(message.payload), jetstream.WithMsgID(message.id))
	if err != nil {
		return err
	}
	if ack.Stream != streamName || ack.Sequence != sequence || ack.Duplicate != duplicate {
		return fmt.Errorf("publish %s: expected stream=%s sequence=%d duplicate=%v, got %+v",
			message.id, streamName, sequence, duplicate, ack)
	}
	return nil
}

func waitForFirstMessage(ctx context.Context, stream jetstream.Stream) (*jetstream.RawStreamMsg, error) {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	for {
		stored, err := stream.GetMsg(ctx, 1)
		if err == nil || !errors.Is(err, jetstream.ErrMsgNotFound) {
			return stored, err
		}
		if err := pause(ctx, 25*time.Millisecond); err != nil {
			return nil, err
		}
	}
}

func verifyStream(ctx context.Context, stream jetstream.Stream, expected ...event) error {
	info, err := stream.Info(ctx)
	if err != nil {
		return err
	}
	count := uint64(len(expected))
	if info.State.Msgs != count || info.State.FirstSeq != 1 || info.State.LastSeq != count {
		return fmt.Errorf("expected %d messages and sequential stream positions; got %+v", count, info.State)
	}
	for i, message := range expected {
		stored, err := stream.GetMsg(ctx, uint64(i+1))
		if err != nil {
			return err
		}
		if err := validateStored(stored, message); err != nil {
			return err
		}
	}
	return nil
}

func validateStored(stored *jetstream.RawStreamMsg, expected event) error {
	if stored.Subject != subject || stored.Header.Get(jetstream.MsgIDHeader) != expected.id ||
		string(stored.Data) != expected.payload {
		return fmt.Errorf("unexpected stored message at sequence %d: %s, %v, %s",
			stored.Sequence, stored.Subject, stored.Header, stored.Data)
	}
	return nil
}

func pause(ctx context.Context, duration time.Duration) error {
	timer := time.NewTimer(duration)
	defer timer.Stop()
	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}
