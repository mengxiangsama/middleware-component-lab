package main

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"time"
	"unicode/utf8"

	"github.com/nats-io/nats.go/jetstream"
)

const maxArchive = 12 << 20 // 8 MiB of original bodies, base64 and metadata

var errArchiveMismatch = errors.New("reward archive does not match external receipt")

type archiveScope struct {
	Version                int
	Stream, Batch, Created string
	First, Last            uint64
	Plan                   [32]byte
}

type archivedBody struct {
	Sequence uint64
	Subject  string
	Data     []byte
	Batch    string `json:",omitempty"` // omitted to preserve the original V1 bytes
}

type rewardArchive struct {
	Scope   archiveScope
	Entries []archivedBody
}

// Bind the independently closed plan, including positions, to the exact
// stream incarnation and range. Neither the plan nor the receipt comes from
// the file under investigation.
func archivePlan(ctx context.Context, payments *sql.DB, m rewardManifest) ([]award, archiveScope, error) {
	if !utf8.ValidString(m.ID) {
		return nil, archiveScope{}, errors.New("invalid batch encoding")
	}
	if err := validRewardWindow(m.Window); err != nil {
		return nil, archiveScope{}, err
	}
	plan, err := plannedAwards(ctx, payments, m)
	if err != nil {
		return nil, archiveScope{}, err
	}
	data, err := json.Marshal(plan)
	if err != nil {
		return nil, archiveScope{}, err
	}
	return plan, archiveScope{
		Version: 1, Stream: streamName, Batch: m.ID, Plan: sha256.Sum256(data),
		Created: m.Window.Created.UTC().Format(time.RFC3339Nano),
		First:   m.Window.First, Last: m.Window.Last,
	}, nil
}

// Run before retention evicts any publications. Persist a successful receipt
// separately in the trusted close record, never alongside an editable copy.
func sealManifest(ctx context.Context, payments *sql.DB, js jetstream.JetStream, m rewardManifest, path string) ([32]byte, error) {
	return bodyOnly.sealManifest(ctx, payments, js, m, path)
}

func (mode rewardEvidence) sealManifest(ctx context.Context, payments *sql.DB, js jetstream.JetStream, m rewardManifest, path string) ([32]byte, error) {
	var zero [32]byte
	_, scope, err := archivePlan(ctx, payments, m)
	if err != nil {
		return zero, err
	}
	batch, err := mode.read(ctx, js, m)
	if err != nil {
		return zero, err
	}
	scope.Version = int(mode)
	file := rewardArchive{Scope: scope}
	for _, p := range batch {
		if p.reason != "" {
			return zero, fmt.Errorf("unidentified reward at %d: inspect quarantine first", p.raw.Sequence)
		}
		e := archivedBody{Sequence: p.raw.Sequence, Subject: p.raw.Subject, Data: p.raw.Data}
		if mode == requireBatch {
			e.Batch = p.raw.Header.Get(rewardBatchHeader) // already checked for uniqueness
		}
		file.Entries = append(file.Entries, e)
	}
	body, err := json.Marshal(file)
	if err != nil {
		return zero, err
	}
	if len(body) > maxArchive {
		return zero, errors.New("reward archive too large")
	}
	if err := ctx.Err(); err != nil {
		return zero, err
	}
	// A private directory on one local filesystem. A racing writer may
	// install the same bytes first. Never truncate or replace its file.
	tmp, err := os.CreateTemp(filepath.Dir(path), ".reward-*")
	if err != nil {
		return zero, err
	}
	defer os.Remove(tmp.Name())
	if _, err = tmp.Write(body); err == nil {
		err = tmp.Sync()
	}
	closeErr := tmp.Close()
	if err := errors.Join(err, closeErr); err != nil {
		return zero, err
	}
	if err := os.Link(tmp.Name(), path); err != nil && !errors.Is(err, os.ErrExist) {
		return zero, err
	}
	receipt := sha256.Sum256(body)
	if _, err := verifiedBytes(path, receipt); err != nil {
		return zero, err
	}
	return receipt, nil
}

func verifiedBytes(path string, receipt [32]byte) ([]byte, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || info.Size() > maxArchive {
		return nil, errors.New("invalid reward archive file")
	}
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, maxArchive+1))
	if err != nil {
		return nil, err
	}
	if len(data) > maxArchive || sha256.Sum256(data) != receipt {
		return nil, errArchiveMismatch
	}
	return data, nil
}

// No broker argument: an unavailable archive must not silently switch to a
// recreated stream or to a different range. The ledger is read as of now.
func auditArchivedManifest(ctx context.Context, payments, ledger *sql.DB, m rewardManifest, path string, receipt [32]byte) (*coverageReport, error) {
	return bodyOnly.auditArchivedManifest(ctx, payments, ledger, m, path, receipt)
}

func (mode rewardEvidence) auditArchivedManifest(ctx context.Context, payments, ledger *sql.DB, m rewardManifest, path string, receipt [32]byte) (*coverageReport, error) {
	plan, scope, err := archivePlan(ctx, payments, m)
	if err != nil {
		return nil, err
	}
	if err := mode.validate(m.ID); err != nil {
		return nil, err
	}
	scope.Version = int(mode)
	data, err := verifiedBytes(path, receipt)
	if err != nil {
		return nil, err
	}
	var file rewardArchive
	if err := json.Unmarshal(data, &file); err != nil {
		return nil, err
	}
	if file.Scope != scope || uint64(len(file.Entries)) != scope.Last-scope.First+1 {
		return nil, errors.New("reward archive scope or length mismatch")
	}
	batch, err := collectRewards(m.Window, func(seq uint64) (*jetstream.RawStreamMsg, error) {
		e := file.Entries[seq-scope.First]
		if (mode == requireBatch && e.Batch != m.ID) || (mode == bodyOnly && e.Batch != "") {
			return nil, errBatchEvidence
		}
		return &jetstream.RawStreamMsg{Sequence: e.Sequence, Subject: e.Subject, Data: e.Data}, nil
	})
	if err != nil {
		return nil, err
	}
	return compareRewards(ctx, ledger, plan, batch)
}

const receiptSchema = `
 CREATE TABLE archive_receipts (
   batch_id TEXT PRIMARY KEY,
   digest BLOB NOT NULL CHECK(length(digest)=32)
 ) STRICT;`

// One immutable close ID per merchant and ledger. Keep this database under
// separate control. Only the trusted exporter may register the first receipt.
func registerReceipt(ctx context.Context, book *sql.DB, batch string, digest [32]byte) error {
	if digest == ([32]byte{}) {
		return errors.New("missing archive receipt")
	}
	_, err := book.ExecContext(ctx, `INSERT INTO archive_receipts(batch_id,digest)
		VALUES(?,?) ON CONFLICT(batch_id) DO NOTHING`, batch, digest[:])
	if err != nil {
		return err
	}
	saved, err := lookupReceipt(ctx, book, batch)
	if err != nil {
		return err
	}
	if saved != digest {
		return errors.New("another archive already registered for batch")
	}
	return nil
}

func lookupReceipt(ctx context.Context, book *sql.DB, batch string) ([32]byte, error) {
	var b []byte
	if err := book.QueryRowContext(ctx, "SELECT digest FROM archive_receipts WHERE batch_id=?", batch).Scan(&b); err != nil {
		return [32]byte{}, err
	}
	if len(b) != sha256.Size || [32]byte(b) == ([32]byte{}) {
		return [32]byte{}, errors.New("invalid archive receipt")
	}
	return [32]byte(b), nil
}
