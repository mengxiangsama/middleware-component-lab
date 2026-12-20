package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	"github.com/nats-io/nats.go/jetstream"
)

func TestRewardArchiveExpiry(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
	defer cancel()
	a, b, c := award{"E1", "A", 41, 100}, award{"E2", "B", 42, 100}, award{"E3", "C", 43, 100}
	payments := paymentPlan(t, a, b, c)
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 3, rewardWindow{provisioned(t, q), 1, 2}}
	sendPlanned(t, q, "pub-a", a)
	q.apply(t, db, 1, 1, credited)
	// B never published in this window. C did enter, but was never pulled.
	sendPlanned(t, q, "pub-c", c)
	path := filepath.Join(t.TempDir(), "original.json")
	receipt, err := sealManifest(ctx, payments, q.js, m, path)
	must(t, err)
	again, err := sealManifest(ctx, payments, q.js, m, path)
	must(t, err)
	if again != receipt {
		t.Fatal("same close changed")
	}
	good := orderCoverage{"A", exactPublication, matchedReward, []uint64{1}}
	missing := orderCoverage{"B", absentPublication, missingReward, nil}
	waiting := orderCoverage{"C", exactPublication, missingReward, []uint64{2}}
	before := checkPlan(t, payments, reader, q, m, good, missing, waiting)
	q.check(t, 0, 1)

	// Persist the receipt outside the archive directory and close the writer.
	bookPath := filepath.Join(t.TempDir(), "closed-receipts.db")
	book, err := sql.Open("sqlite3", bookPath)
	must(t, err)
	execSQL(t, book, receiptSchema)
	must(t, registerReceipt(ctx, book, m.ID, receipt))
	must(t, registerReceipt(ctx, book, m.ID, again))
	if err := registerReceipt(ctx, book, m.ID, sha256.Sum256([]byte("changed"))); err == nil {
		t.Fatal("overwrote close receipt")
	}
	must(t, book.Close())

	// Shorten retention ONLY on this disposable broker and wait for real expiry.
	s, err := q.js.Stream(ctx, streamName)
	must(t, err)
	info, err := s.Info(ctx)
	must(t, err)
	cfg := info.Config
	cfg.MaxAge, cfg.Duplicates = time.Second, time.Second
	s, err = q.js.UpdateStream(ctx, cfg)
	must(t, err)
	for {
		state, err := s.Info(ctx)
		must(t, err)
		if state.Config.MaxAge != time.Second {
			t.Fatal("retention not applied")
		}
		if state.State.Msgs == 0 {
			break
		}
		time.Sleep(40 * time.Millisecond)
	}
	for _, seq := range []uint64{1, 2} {
		if _, err := s.GetMsg(ctx, seq); !errors.Is(err, jetstream.ErrMsgNotFound) {
			t.Fatalf("sequence %d: %v", seq, err)
		}
	}
	q.check(t, 0, 0)
	if partial, err := auditManifest(ctx, payments, reader, q.js, m); !errors.Is(err, jetstream.ErrMsgNotFound) || partial != nil {
		t.Fatal(partial, err)
	}
	late := filepath.Join(t.TempDir(), "too-late.json")
	if zero, err := sealManifest(ctx, payments, q.js, m, late); !errors.Is(err, jetstream.ErrMsgNotFound) || zero != ([32]byte{}) {
		t.Fatal("late seal", err)
	}
	if _, err := os.Stat(late); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("partial file", err)
	}
	uri := url.URL{Scheme: "file", Path: bookPath, RawQuery: "mode=ro&_query_only=1"}
	closed, err := sql.Open("sqlite3", uri.String())
	must(t, err)
	t.Cleanup(func() { must(t, closed.Close()) })
	expect(t, closed, 1, "PRAGMA query_only")
	expect(t, closed, 1, "SELECT count(*) FROM archive_receipts")
	if _, err := lookupReceipt(ctx, closed, "missing"); !errors.Is(err, sql.ErrNoRows) {
		t.Fatal("missing receipt", err)
	}
	pin, err := lookupReceipt(ctx, closed, m.ID)
	must(t, err)
	if pin != receipt {
		t.Fatal("receipt changed after reopen")
	}
	audit := func() *coverageReport {
		t.Helper()
		got, err := auditArchivedManifest(ctx, payments, reader, m, path, pin)
		must(t, err)
		return got
	}
	if !reflect.DeepEqual(audit(), before) {
		t.Fatal("changed evidence after expiry")
	}
	expect(t, reader, 100, "SELECT sum(points) FROM balances")
	expect(t, reader, 1, "SELECT count(*) FROM awards")
	t.Log("receipt reopened read-only; conflicting receipt refused")
	t.Log("MaxAge=1s messages=0 pending=0 live=missing archive=A EXACT/MATCHED, B NOT_IN_RANGE/NO_POSTING, C EXACT/NO_POSTING")

	// A separately authorized correction for C. The audit has no publish handle.
	_, err = q.js.UpdateStream(ctx, info.Config)
	must(t, err)
	for i, step := range []struct{ id, result string }{{"fix-c", credited}, {"retry-c", replay}} {
		ack := sendPlanned(t, q, step.id, c)
		if ack.Sequence != uint64(i+3) || ack.Duplicate {
			t.Fatal(ack)
		}
		if i == 0 {
			if !reflect.DeepEqual(audit(), before) {
				t.Fatal("in-flight repair counted as paid")
			}
			q.check(t, 0, 1)
		}
		q.apply(t, db, ack.Sequence, 1, step.result)
	}
	waiting.Ledger = matchedReward
	after := audit()
	if !reflect.DeepEqual(after.Orders, []orderCoverage{good, missing, waiting}) || !reflect.DeepEqual(after, audit()) ||
		after.Publications[1].Status != matchedReward {
		t.Fatal(after)
	}
	expect(t, reader, 0, "SELECT count(*) FROM awards WHERE order_id='B'")
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=43")
	expect(t, reader, 200, "SELECT sum(points) FROM balances")
	q.check(t, 0, 0)
	t.Log("C repair seq=3,4 applied once; old sequence=2 now EXACT/MATCHED C=100 B=0 rows total=200")
}

func TestRewardArchiveEvidence(t *testing.T) {
	ctx := t.Context()
	a, b := award{"E1", "A", 41, 100}, award{"E2", "B", 42, 100}
	plan := paymentPlan(t, a, b)
	_, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 2, rewardWindow{provisioned(t, q), 2, 4}}
	sendPlanned(t, q, "outside", b)
	sendPlanned(t, q, "first", a)
	sendPlanned(t, q, "dispute", award{"E1", "A", 99, 100})
	sendPlanned(t, q, "extra", award{"EX", "X", 55, 100})
	dir := t.TempDir()
	file := filepath.Join(dir, "original.json")
	receipt, err := sealManifest(ctx, plan, q.js, m, file)
	must(t, err)
	original, err := os.ReadFile(file)
	must(t, err)
	check := func() {
		t.Helper()
		got, err := auditArchivedManifest(ctx, plan, reader, m, file, receipt)
		must(t, err)
		if !reflect.DeepEqual(got.Orders, []orderCoverage{
			{"A", wrongPublication, missingReward, []uint64{2, 3}},
			{"B", absentPublication, missingReward, nil},
		}) || !got.Publications[0].Disputed || !reflect.DeepEqual(got.Unexpected, []uint64{4}) {
			t.Fatal(got)
		}
	}
	check()
	reject := func(in rewardManifest, path string, pin [32]byte) {
		t.Helper()
		if report, err := auditArchivedManifest(ctx, plan, reader, in, path, pin); err == nil || report != nil {
			t.Fatal("partial result", report, err)
		}
	}
	reject(m, file, [32]byte{})
	badBatch := m
	badBatch.ID = "close-\xff"
	if _, _, err := archivePlan(ctx, plan, badBatch); err == nil || err.Error() != "invalid batch encoding" {
		t.Fatal("invalid batch encoding")
	}

	reject(m, filepath.Join(dir, "missing"), receipt)
	other := m
	other.Window.Created = other.Window.Created.Add(time.Nanosecond)
	reject(other, file, receipt)
	other = m
	other.Window.First, other.Window.Last = 1, 3
	reject(other, file, receipt)
	changed := paymentPlan(t, a, award{"E2", "B", 99, 100})
	if got, err := auditArchivedManifest(ctx, changed, reader, m, file, receipt); err == nil || got != nil {
		t.Fatal("plan changed")
	}
	if _, err := sealManifest(ctx, changed, q.js, m, file); err == nil {
		t.Fatal("replaced archive")
	}
	check()
	copyPath := filepath.Join(dir, "copy.json")
	var rewrite rewardArchive
	must(t, json.Unmarshal(original, &rewrite))
	// Replace the conflicting publication with a valid same-size copy of A.
	rewrite.Entries[1].Data = rewrite.Entries[0].Data
	swapped, err := json.Marshal(rewrite)
	must(t, err)
	if len(swapped) != len(original) || bytes.Equal(swapped, original) {
		t.Fatal("bad control")
	}
	for _, bad := range [][]byte{original[:len(original)-1], swapped} {
		must(t, os.WriteFile(copyPath, bad, 0600))
		reject(m, copyPath, receipt)
	}
	// Even an independently registered export from a broken writer must be complete.
	repeated := bytes.Replace(original, []byte(`"Sequence":3`), []byte(`"Sequence":2`), 1)
	must(t, os.WriteFile(copyPath, repeated, 0600))
	reject(m, copyPath, sha256.Sum256(repeated))
	must(t, os.WriteFile(copyPath, original, 0600))
	restored, err := auditArchivedManifest(ctx, plan, reader, m, copyPath, receipt)
	must(t, err)
	if !restored.Publications[0].Disputed {
		t.Fatal("lost dispute on restore")
	}
	q.check(t, 0, 4)
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	t.Log("2..4 disputes=A unexpected=4; missing/truncated/substituted, repeated sequence, changed plan/range/generation refused; pending=4")
}

func TestRewardArchiveConcurrent(t *testing.T) {
	ctx := t.Context()
	a := award{"E1", "A", 41, 100}
	plan := paymentPlan(t, a)
	_, reader := auditDB(t)
	q := newQueue(t, 2)
	created := provisioned(t, q)
	sendPlanned(t, q, "first", a)
	sendPlanned(t, q, "second", a)
	dir := t.TempDir()
	path := filepath.Join(dir, "one.json")
	type result struct {
		m   rewardManifest
		pin [32]byte
		err error
	}
	start := make(chan struct{})
	results := make(chan result, 2)
	for seq := uint64(1); seq <= 2; seq++ {
		m := rewardManifest{"close-1", 1, rewardWindow{created, seq, seq}}
		go func() {
			<-start
			pin, err := sealManifest(ctx, plan, q.js, m, path)
			results <- result{m, pin, err}
		}()
	}
	close(start)
	win, lose := <-results, <-results
	if win.err != nil {
		win, lose = lose, win
	}
	if win.err != nil || !errors.Is(lose.err, errArchiveMismatch) || lose.pin != ([32]byte{}) {
		t.Fatal(win, lose)
	}
	got, err := auditArchivedManifest(ctx, plan, reader, win.m, path, win.pin)
	must(t, err)
	if len(got.Orders) != 1 || !reflect.DeepEqual(got.Orders[0].Sequences, []uint64{win.m.Window.First}) {
		t.Fatal(got)
	}
	if again, err := sealManifest(ctx, plan, q.js, win.m, path); err != nil || again != win.pin {
		t.Fatal("retry", err)
	}
	files, err := os.ReadDir(dir)
	must(t, err)
	if len(files) != 1 || files[0].Name() != "one.json" {
		t.Fatal(files)
	}
	q.check(t, 0, 2)
	t.Log("two ranges one path: one winner, same-range retry stable, no temporary file")
}
