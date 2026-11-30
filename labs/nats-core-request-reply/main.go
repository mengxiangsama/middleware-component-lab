package main

import (
	"crypto/rand"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"sync"
	"time"

	"github.com/nats-io/nats.go"
)

const (
	sku            = "SKU-42"
	queueName      = "inventory-workers"
	requestTimeout = 600 * time.Millisecond
	syncTimeout    = 2 * time.Second
)

type stockReply struct {
	SKU       string `json:"sku"`
	Available int    `json:"available"`
	Worker    string `json:"worker"`
}

type worker struct {
	name string
	conn *nats.Conn
	sub  *nats.Subscription
}

func main() {
	url := flag.String("url", "nats://127.0.0.1:14222", "NATS server URL")
	flag.Parse()
	if err := verify(*url); err != nil {
		log.Fatal(err)
	}
}

func verify(url string) error {
	requester, err := connect(url, "checkout")
	if err != nil {
		return err
	}
	defer requester.Close()

	subject := "lab.inventory.lookup." + rand.Text()
	workers := []worker{{name: "inventory-a"}, {name: "inventory-b"}}
	deliveries := make(map[string]int)
	var lock sync.Mutex
	for i := range workers {
		w := &workers[i]
		w.conn, err = connect(url, w.name)
		if err != nil {
			return err
		}
		defer w.conn.Close()
		w.sub, err = w.conn.QueueSubscribe(subject, queueName, func(msg *nats.Msg) {
			lock.Lock()
			deliveries[w.name]++
			lock.Unlock()
			if string(msg.Data) != sku {
				return
			}

			payload, err := json.Marshal(stockReply{SKU: sku, Available: 7, Worker: w.name})
			if err != nil {
				log.Printf("encode reply from %s: %v", w.name, err)
				return
			}
			if err := msg.Respond(payload); err != nil {
				log.Printf("reply from %s: %v", w.name, err)
			}
		})
		if err != nil {
			return fmt.Errorf("register %s: %w", w.name, err)
		}
		if err := w.conn.FlushTimeout(syncTimeout); err != nil {
			return fmt.Errorf("confirm %s subscription: %w", w.name, err)
		}
	}

	first, err := requestStock(requester, subject)
	if err != nil {
		return err
	}
	if err := syncDeliveries(requester, workers); err != nil {
		return err
	}
	lock.Lock()
	firstExactlyOnce := len(deliveries) == 1 && deliveries[first.Worker] == 1
	lock.Unlock()
	if !firstExactlyOnce {
		return errors.New("the first request did not reach exactly one queue worker")
	}
	fmt.Printf("two queue workers: %s returned %s stock=%d; 1 handler received the request\n", first.Worker, first.SKU, first.Available)

	firstIndex := 0
	if first.Worker == workers[1].name {
		firstIndex = 1
	}
	survivor := &workers[1-firstIndex]
	if err := workers[firstIndex].unsubscribe(); err != nil {
		return err
	}
	second, err := requestStock(requester, subject)
	if err != nil {
		return err
	}
	if err := syncDeliveries(requester, workers); err != nil {
		return err
	}
	lock.Lock()
	secondExactlyOnce := deliveries[first.Worker] == 1 && deliveries[survivor.name] == 1
	lock.Unlock()
	if second.Worker != survivor.name || !secondExactlyOnce {
		return errors.New("only the remaining queue worker should receive the second request")
	}
	fmt.Printf("%s unsubscribed: %s returned %s stock=%d\n", first.Worker, second.Worker, second.SKU, second.Available)

	if err := survivor.unsubscribe(); err != nil {
		return err
	}
	_, err = requester.Request(subject, []byte(sku), requestTimeout)
	if !errors.Is(err, nats.ErrNoResponders) {
		return fmt.Errorf("empty subject: expected ErrNoResponders, got %v", err)
	}
	fmt.Println("no matching subscriptions: ErrNoResponders")

	silent, err := survivor.conn.SubscribeSync(subject)
	if err != nil {
		return fmt.Errorf("register silent subscriber: %w", err)
	}
	defer silent.Unsubscribe()
	if err := survivor.conn.FlushTimeout(syncTimeout); err != nil {
		return fmt.Errorf("confirm silent subscription: %w", err)
	}
	_, err = requester.Request(subject, []byte(sku), requestTimeout)
	if !errors.Is(err, nats.ErrTimeout) {
		return fmt.Errorf("silent subscriber: expected ErrTimeout, got %v", err)
	}
	delivered, err := silent.NextMsg(syncTimeout)
	if err != nil {
		return fmt.Errorf("read silent subscriber delivery: %w", err)
	}
	if string(delivered.Data) != sku || delivered.Reply == "" {
		return errors.New("silent subscriber did not receive the expected request and reply subject")
	}
	fmt.Printf("silent subscriber received %s and a reply subject: ErrTimeout after the %s request budget\n", sku, requestTimeout)
	return nil
}

func connect(url, name string) (*nats.Conn, error) {
	conn, err := nats.Connect(url, nats.Name(name), nats.Timeout(syncTimeout), nats.NoReconnect())
	if err != nil {
		return nil, fmt.Errorf("connect %s: %w", name, err)
	}
	return conn, nil
}

func requestStock(conn *nats.Conn, subject string) (stockReply, error) {
	msg, err := conn.Request(subject, []byte(sku), requestTimeout)
	if err != nil {
		return stockReply{}, fmt.Errorf("look up %s: %w", sku, err)
	}
	var reply stockReply
	if err := json.Unmarshal(msg.Data, &reply); err != nil {
		return stockReply{}, fmt.Errorf("decode stock reply: %w", err)
	}
	if reply.SKU != sku || reply.Available != 7 || (reply.Worker != "inventory-a" && reply.Worker != "inventory-b") {
		return stockReply{}, fmt.Errorf("unexpected stock reply: %+v", reply)
	}
	return reply, nil
}

func (w *worker) unsubscribe() error {
	if err := w.sub.Unsubscribe(); err != nil {
		return fmt.Errorf("unsubscribe %s: %w", w.name, err)
	}
	if err := w.conn.FlushTimeout(syncTimeout); err != nil {
		return fmt.Errorf("confirm %s unsubscription: %w", w.name, err)
	}
	return nil
}

func syncDeliveries(requester *nats.Conn, workers []worker) error {
	// Order the original publication before checking both worker connections.
	if err := requester.FlushTimeout(syncTimeout); err != nil {
		return fmt.Errorf("confirm request publication: %w", err)
	}
	for _, w := range workers {
		if err := w.conn.FlushTimeout(syncTimeout); err != nil {
			return fmt.Errorf("flush %s: %w", w.name, err)
		}
		done := make(chan struct{})
		if err := w.conn.Barrier(func() { close(done) }); err != nil {
			return fmt.Errorf("wait for %s callbacks: %w", w.name, err)
		}
		select {
		case <-done:
		case <-time.After(syncTimeout):
			return fmt.Errorf("timed out waiting for %s callbacks", w.name)
		}
	}
	return nil
}
