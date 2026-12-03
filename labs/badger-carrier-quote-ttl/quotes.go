package quotecache

import (
	"fmt"
	"strconv"
	"time"

	"github.com/dgraph-io/badger/v4"
)

type Quote struct {
	FeeCents  int64
	ExpiresAt time.Time
}

// StoreQuote writes a carrier quote with a per-entry TTL.
func StoreQuote(db *badger.DB, id string, feeCents int64, ttl time.Duration) error {
	if id == "" || feeCents < 0 || ttl < time.Second {
		return fmt.Errorf("quote requires an ID, a nonnegative fee and a TTL of at least one second")
	}
	value := strconv.AppendInt(nil, feeCents, 10)
	return db.Update(func(txn *badger.Txn) error {
		entry := badger.NewEntry(quoteKey(id), value).WithTTL(ttl)
		return txn.SetEntry(entry)
	})
}

// LookupQuote returns badger.ErrKeyNotFound when the quote is absent or expired.
func LookupQuote(db *badger.DB, id string) (Quote, error) {
	var quote Quote
	err := db.View(func(txn *badger.Txn) error {
		item, err := txn.Get(quoteKey(id))
		if err != nil {
			return err
		}
		expiresAt := time.Unix(int64(item.ExpiresAt()), 0)
		return item.Value(func(value []byte) error {
			feeCents, err := strconv.ParseInt(string(value), 10, 64)
			if err != nil {
				return fmt.Errorf("read cached quote fee: %w", err)
			}
			quote = Quote{FeeCents: feeCents, ExpiresAt: expiresAt}
			return nil
		})
	})
	return quote, err
}

func quoteKey(id string) []byte {
	return []byte("carrier-quote:" + id)
}
