package quotecache

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/dgraph-io/badger/v4"
)

func TestCarrierQuoteTTLIsPreservedAcrossReopen(t *testing.T) {
	options := badger.DefaultOptions(t.TempDir()).WithLogger(nil).WithSyncWrites(true)
	db := openDB(t, options)
	t.Cleanup(func() {
		if db != nil {
			if err := db.Close(); err != nil {
				t.Error(err)
			}
		}
	})

	const shortID = "warehouse-east-standard"
	const longID = "warehouse-east-express"
	if err := StoreQuote(db, shortID, 1299, 4*time.Second); err != nil {
		t.Fatal(err)
	}
	if err := StoreQuote(db, longID, 2499, time.Minute); err != nil {
		t.Fatal(err)
	}
	currencyKey := []byte("warehouse-config:currency")
	if err := db.Update(func(txn *badger.Txn) error {
		return txn.Set(currencyKey, []byte("CNY"))
	}); err != nil {
		t.Fatal(err)
	}
	before := requireQuote(t, db, shortID, 1299)
	if err := db.Close(); err != nil {
		t.Fatal(err)
	}
	db = nil
	db = openDB(t, options)

	after := requireQuote(t, db, shortID, 1299)
	if !after.ExpiresAt.Equal(before.ExpiresAt) {
		t.Fatalf("reopening changed expiration from %s to %s", before.ExpiresAt, after.ExpiresAt)
	}
	t.Log("database reopened with the original short quote and unchanged expiration")

	ctx, cancel := context.WithTimeout(t.Context(), 8*time.Second)
	defer cancel()
	timer := time.NewTimer(time.Until(before.ExpiresAt.Add(50 * time.Millisecond)))
	defer timer.Stop()
	select {
	case <-timer.C:
	case <-ctx.Done():
		t.Fatal("timed out waiting for the stored expiration")
	}
	if _, err := LookupQuote(db, shortID); !errors.Is(err, badger.ErrKeyNotFound) {
		t.Fatalf("expired quote returned %v, want missing key", err)
	}
	requireQuote(t, db, longID, 2499)
	if err := db.View(func(txn *badger.Txn) error {
		item, err := txn.Get(currencyKey)
		if err != nil {
			return err
		}
		if item.ExpiresAt() != 0 {
			t.Errorf("warehouse configuration has unexpected TTL: %d", item.ExpiresAt())
		}
		return item.Value(func(raw []byte) error {
			if string(raw) != "CNY" {
				t.Errorf("stored currency %q, want CNY", raw)
			}
			return nil
		})
	}); err != nil {
		t.Fatal(err)
	}
	t.Log("short quote expired; longer quote still 2499 cents and warehouse currency still CNY")
}

func openDB(t *testing.T, options badger.Options) *badger.DB {
	t.Helper()
	db, err := badger.Open(options)
	if err != nil {
		t.Fatal(err)
	}
	return db
}

func requireQuote(t *testing.T, db *badger.DB, id string, feeCents int64) Quote {
	t.Helper()
	quote, err := LookupQuote(db, id)
	if err != nil || quote.FeeCents != feeCents {
		t.Fatalf("quote %s: got %+v, error %v, want %d cents", id, quote, err, feeCents)
	}
	return quote
}
