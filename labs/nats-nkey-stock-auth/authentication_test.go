package nkeyauth_test

import (
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"github.com/nats-io/nats-server/v2/server"
	"github.com/nats-io/nats.go"
	"github.com/nats-io/nkeys"
)

func TestWarehouseWorkerNKeyAuthentication(t *testing.T) {
	workerKey := newUserKey(t)
	publicKey, err := workerKey.PublicKey()
	if err != nil {
		t.Fatal(err)
	}
	broker := startBroker(t, publicKey)

	t.Run("registered key authenticates and publishes", func(t *testing.T) {
		var challenges atomic.Int32
		sign := func(nonce []byte) ([]byte, error) {
			if len(nonce) == 0 {
				return nil, errors.New("missing NATS authentication challenge")
			}
			challenges.Add(1)
			return workerKey.Sign(nonce)
		}
		connection, err := nats.Connect(broker.ClientURL(), nats.Nkey(publicKey, sign),
			nats.NoReconnect(), nats.Timeout(2*time.Second))
		if err != nil {
			t.Fatal(err)
		}
		defer connection.Close()
		if got := challenges.Load(); got != 1 {
			t.Fatalf("signing callback called %d times, want 1", got)
		}

		const subject = "warehouse.stock.updated"
		const payload = `{"sku":"warehouse-sku-101","available":17}`
		subscription, err := connection.SubscribeSync(subject)
		if err != nil {
			t.Fatal(err)
		}
		if err := connection.FlushTimeout(2 * time.Second); err != nil {
			t.Fatal(err)
		}
		if err := connection.Publish(subject, []byte(payload)); err != nil {
			t.Fatal(err)
		}
		message, err := subscription.NextMsg(2 * time.Second)
		if err != nil {
			t.Fatal(err)
		}
		if message.Subject != subject || string(message.Data) != payload {
			t.Fatalf("received %q on %q, want %q on %q", message.Data, message.Subject, payload, subject)
		}
		t.Logf("NATS %s: signed one broker challenge and received %s on %s",
			connection.ConnectedServerVersion(), message.Data, message.Subject)
	})

	t.Run("missing credentials are denied", func(t *testing.T) {
		confirmDenied(t, broker.ClientURL())
	})

	t.Run("a different signing key cannot authenticate as the worker", func(t *testing.T) {
		otherKey := newUserKey(t)
		confirmDenied(t, broker.ClientURL(), nats.Nkey(publicKey, otherKey.Sign))
	})
}

func startBroker(t *testing.T, workerPublicKey string) *server.Server {
	t.Helper()
	broker, err := server.NewServer(&server.Options{
		Host:  "127.0.0.1",
		Port:  -1,
		NoLog: true,
		Nkeys: []*server.NkeyUser{{Nkey: workerPublicKey}},
	})
	if err != nil {
		t.Fatal(err)
	}
	go broker.Start()
	t.Cleanup(func() {
		broker.Shutdown()
		broker.WaitForShutdown()
	})
	if !broker.ReadyForConnections(5 * time.Second) {
		t.Fatal("embedded NATS broker did not become ready")
	}
	return broker
}

func newUserKey(t *testing.T) nkeys.KeyPair {
	t.Helper()
	key, err := nkeys.CreateUser()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(key.Wipe)
	return key
}

func confirmDenied(t *testing.T, url string, options ...nats.Option) {
	t.Helper()
	connection, err := nats.Connect(url, append(options, nats.NoReconnect(), nats.Timeout(2*time.Second))...)
	if connection != nil {
		connection.Close()
	}
	if !errors.Is(err, nats.ErrAuthorization) {
		t.Fatalf("connect returned %v, want NATS authorization violation", err)
	}
	t.Log("broker refused authentication")
}
