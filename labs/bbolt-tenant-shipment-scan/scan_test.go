package shipmentscan

import (
	"fmt"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"go.etcd.io/bbolt"
)

const (
	tenant      = "warehouse-east"
	otherTenant = "warehouse-east-extra"
)

func openFixture(t *testing.T) *bbolt.DB {
	t.Helper()
	database, err := bbolt.Open(filepath.Join(t.TempDir(), "shipments.db"), 0600, &bbolt.Options{
		Timeout:         time.Second,
		InitialMmapSize: 1 << 20,
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := database.Close(); err != nil {
			t.Error(err)
		}
	})
	err = database.Update(func(tx *bbolt.Tx) error {
		bucket, err := tx.CreateBucket([]byte("shipments"))
		if err != nil {
			return err
		}
		for _, id := range []string{"shipment-010", "shipment-030", "shipment-040"} {
			if err := bucket.Put([]byte(tenant+"\x00"+id), []byte("packed")); err != nil {
				return err
			}
		}
		return bucket.Put([]byte(otherTenant+"\x00shipment-020"), []byte("shipped"))
	})
	if err != nil {
		t.Fatal(err)
	}
	return database
}

func TestReadSnapshotDuringInsert(t *testing.T) {
	database := openFixture(t)
	var checkpoint string
	err := database.View(func(snapshot *bbolt.Tx) error {
		first, err := ReadPage(snapshot, tenant, "", 1)
		if err != nil {
			return err
		}
		if err := checkShipments(first, Shipment{"shipment-010", "packed"}); err != nil {
			return err
		}
		checkpoint = first.Next
		if checkpoint == "" {
			return fmt.Errorf("first page returned no continuation")
		}
		t.Log("initial snapshot first page: shipment-010")

		committed := make(chan error, 1)
		go func() {
			committed <- database.Update(func(write *bbolt.Tx) error {
				return write.Bucket([]byte("shipments")).Put(
					[]byte(tenant+"\x00shipment-020"), []byte("queued"))
			})
		}()
		select {
		case err := <-committed:
			if err != nil {
				return err
			}
			t.Log("independent writer committed shipment-020")
		case <-time.After(5 * time.Second):
			return fmt.Errorf("writer did not commit while the read snapshot was open")
		}

		next, err := ReadPage(snapshot, tenant, checkpoint, 2)
		if err != nil {
			return err
		}
		if err := checkShipments(next, Shipment{"shipment-030", "packed"}, Shipment{"shipment-040", "packed"}); err != nil {
			return err
		}
		if next.Next != "" {
			return fmt.Errorf("snapshot unexpectedly continued beyond tenant keys")
		}
		t.Log("same snapshot continued: shipment-030, shipment-040")
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}

	err = database.View(func(view *bbolt.Tx) error {
		next, err := ReadPage(view, tenant, checkpoint, 2)
		if err != nil {
			return err
		}
		if err := checkShipments(next, Shipment{"shipment-020", "queued"}, Shipment{"shipment-030", "packed"}); err != nil {
			return err
		}
		last, err := ReadPage(view, tenant, next.Next, 2)
		if err != nil {
			return err
		}
		if err := checkShipments(last, Shipment{"shipment-040", "packed"}); err != nil {
			return err
		}
		if last.Next != "" {
			return fmt.Errorf("new view unexpectedly continued beyond tenant keys")
		}
		t.Log("new read transaction continued: shipment-020, shipment-030, then shipment-040")
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestRejectOtherTenantCursor(t *testing.T) {
	database := openFixture(t)
	err := database.View(func(view *bbolt.Tx) error {
		foreignKey := otherTenant + "\x00shipment-020"
		page, err := ReadPage(view, tenant, foreignKey, 1)
		if err == nil || !strings.Contains(err.Error(), "resume key must identify") ||
			len(page.Shipments) != 0 || page.Next != "" {
			return fmt.Errorf("expected another tenant's cursor to fail: page=%+v error=%v", page, err)
		}
		t.Log("another tenant's resume key rejected")
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestResumeAfterDeletedKey(t *testing.T) {
	database := openFixture(t)
	var checkpoint string
	if err := database.View(func(view *bbolt.Tx) error {
		page, err := ReadPage(view, tenant, "", 1)
		checkpoint = page.Next
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if checkpoint == "" {
		t.Fatal("expected a continuation key")
	}
	if err := database.Update(func(write *bbolt.Tx) error {
		return write.Bucket([]byte("shipments")).Delete([]byte(checkpoint))
	}); err != nil {
		t.Fatal(err)
	}
	if err := database.View(func(view *bbolt.Tx) error {
		page, err := ReadPage(view, tenant, checkpoint, 1)
		if err != nil {
			return err
		}
		return checkShipments(page, Shipment{"shipment-030", "packed"})
	}); err != nil {
		t.Fatal(err)
	}
	t.Log("after deletion of shipment-010, resume found shipment-030 without skipping it")
}

func checkShipments(page Page, expected ...Shipment) error {
	if !slices.Equal(page.Shipments, expected) {
		return fmt.Errorf("page has %+v, want %+v", page.Shipments, expected)
	}
	return nil
}
