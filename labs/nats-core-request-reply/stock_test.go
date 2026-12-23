package main

import (
	"context"
	"crypto/rand"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/nats-io/nats.go"
)

func TestStockOverNATS(t *testing.T) {
	endpoint := os.Getenv("STOCK_TEST_URL")
	if endpoint == "" {
		t.Skip("set STOCK_TEST_URL to the isolated local broker")
	}
	if !strings.HasPrefix(endpoint, "nats://127.0.0.1:") || strings.ContainsAny(endpoint, ",@") {
		t.Fatal("use a local test broker")
	}
	client, err := connect(endpoint, "inventory-page")
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	worker, err := connect(endpoint, "inventory-provider")
	if err != nil {
		t.Fatal(err)
	}
	defer worker.Close()
	subject := "lab.inventory.read." + rand.Text()

	type result struct {
		stock *stockReply
		err   error
	}
	ask := func(budget time.Duration) <-chan result {
		ch := make(chan result, 1)
		go func() {
			ctx, cancel := context.WithTimeout(context.Background(), budget)
			defer cancel()
			s, e := lookup(ctx, client, subject, sku)
			ch <- result{s, e}
		}()
		return ch
	}
	expect := func(r result, want int, fault error) {
		t.Helper()
		if !errors.Is(r.err, fault) || (fault != nil && r.stock != nil) ||
			(fault == nil && (r.stock == nil || r.stock.Available != want)) {
			t.Fatalf("stock=%+v err=%v, want quantity=%d fault=%v", r.stock, r.err, want, fault)
		}
	}
	expect(<-ask(syncTimeout), 0, nats.ErrNoResponders)
	sub, err := worker.SubscribeSync(subject)
	if err != nil {
		t.Fatal(err)
	}
	defer sub.Unsubscribe()
	if err := worker.FlushTimeout(syncTimeout); err != nil {
		t.Fatal(err)
	}
	receive := func() *nats.Msg {
		t.Helper()
		msg, err := sub.NextMsg(syncTimeout)
		if err != nil {
			t.Fatal(err)
		}
		if string(msg.Data) != sku || msg.Reply == "" {
			t.Fatal("unexpected request")
		}
		return msg
	}
	respond := func(msg *nats.Msg, body string) {
		t.Helper()
		if err := msg.Respond([]byte(body)); err != nil {
			t.Fatal(err)
		}
	}

	const prefix = `{"sku":"SKU-42","worker":"east"`
	zero := prefix + `,"available":0}`
	query := func(body string, want int, fault error) {
		t.Helper()
		ch := ask(syncTimeout)
		respond(receive(), body)
		expect(<-ch, want, fault)
	}
	query(zero, 0, nil)
	query(prefix+`,"missing":true}`, 0, errMissingSKU)
	invalid := []string{
		prefix + `}`, prefix + `,"available":null}`, prefix + `,"available":-1}`,
		prefix + `,"available":1.5}`, prefix + `,"available":"0"}`,
		prefix + `,"missing":true,"available":0}`, prefix + `,"missing":false}`,
		prefix + `,"available":7,"available":0}`, zero + `{}`,
		strings.Replace(zero, sku, "SKU-43", 1),
		`{"sku":"SKU-42","available":0}`,
	}
	for _, body := range invalid {
		query(body, 0, errBadReply)
	}
	t.Logf("no responders, zero and missing distinguished; %d malformed replies withheld", len(invalid))

	// The first provider sends its zero only after the next request has arrived.
	first := ask(requestTimeout)
	late := receive()
	expect(<-first, 0, context.DeadlineExceeded)
	next := ask(syncTimeout)
	current := receive()
	if late.Reply == current.Reply {
		t.Fatal("reused reply address")
	}
	respond(late, zero)
	if err := worker.FlushTimeout(syncTimeout); err != nil {
		t.Fatal(err)
	}
	respond(current, prefix+`,"available":7}`)
	expect(<-next, 7, nil)
	t.Log("expired read returned no stock; late zero did not replace fresh seven")
}
