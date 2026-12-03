package shipmentscan

import (
	"bytes"
	"fmt"
	"strings"

	"go.etcd.io/bbolt"
)

type Shipment struct {
	ID     string
	Status string
}

type Page struct {
	Shipments []Shipment
	Next      string
}

// ReadPage reads shipment keys from the caller's transaction snapshot in byte order.
func ReadPage(tx *bbolt.Tx, tenant, after string, limit int) (Page, error) {
	if tenant == "" || strings.ContainsRune(tenant, '\x00') || limit < 1 {
		return Page{}, fmt.Errorf("tenant and positive page size are required")
	}
	prefix := tenant + "\x00"
	prefixBytes := []byte(prefix)
	if after != "" && (!strings.HasPrefix(after, prefix) || after == prefix) {
		return Page{}, fmt.Errorf("resume key must identify a shipment in tenant %q", tenant)
	}

	bucket := tx.Bucket([]byte("shipments"))
	if bucket == nil {
		return Page{}, fmt.Errorf("shipments bucket is missing")
	}

	start := prefixBytes
	if after != "" {
		start = []byte(after)
	}
	cursor := bucket.Cursor()
	key, value := cursor.Seek(start)
	if after != "" && bytes.Equal(key, start) {
		key, value = cursor.Next()
	}

	var page Page
	var last string
	for bytes.HasPrefix(key, prefixBytes) && len(page.Shipments) < limit {
		// Strings leave the transaction without retaining references to bbolt's mmap.
		page.Shipments = append(page.Shipments, Shipment{
			ID:     string(key[len(prefix):]),
			Status: string(value),
		})
		last = string(key)
		key, value = cursor.Next()
	}
	if bytes.HasPrefix(key, prefixBytes) {
		page.Next = last
	}
	return page, nil
}
