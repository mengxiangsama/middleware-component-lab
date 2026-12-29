package main

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

func publishBatch(t *testing.T, q rewardQueue, id string, a award, h nats.Header) *jetstream.PubAck {
	t.Helper()
	data, err := json.Marshal(a)
	must(t, err)
	msg := &nats.Msg{Subject: subject, Data: data, Header: h}
	ack, err := q.js.PublishMsg(t.Context(), msg, jetstream.WithMsgID(id))
	must(t, err)
	if ack.Stream != streamName || ack.Sequence == 0 {
		t.Fatal("missing receipt")
	}
	return ack
}

func refuseBatch(t *testing.T, payments, reader *sql.DB, q rewardQueue, m rewardManifest, seq uint64) {
	t.Helper()
	ctx := t.Context()
	report, err := requireBatch.auditManifest(ctx, payments, reader, q.js, m)
	if !errors.Is(err, errBatchEvidence) || report != nil || !strings.Contains(err.Error(), fmt.Sprintf("sequence %d:", seq)) {
		t.Fatal("unexpected audit result", report, err)
	}
	path := filepath.Join(t.TempDir(), "refused.json")
	receipt, err := requireBatch.sealManifest(ctx, payments, q.js, m, path)
	if !errors.Is(err, errBatchEvidence) || receipt != ([32]byte{}) {
		t.Fatal("unexpected receipt", receipt, err)
	}
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("published a partial archive", err)
	}
}

func TestRewardBatchDuplicate(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	a := award{"E1", "A", 42, 100}
	plan := paymentPlan(t, a)
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 1, rewardWindow{provisioned(t, q), 1, 1}}
	publish := func(id, batch string) *jetstream.PubAck {
		return publishBatch(t, q, id, a, nats.Header{rewardBatchHeader: {batch}})
	}

	first := publish("pub-1", "close-0")
	q.apply(t, db, 1, 1, credited)
	dup := publish("pub-1", m.ID)
	if first.Duplicate || first.Sequence != 1 || !dup.Duplicate || dup.Sequence != 1 {
		t.Fatal(first, dup)
	}
	stream, err := q.js.Stream(ctx, streamName)
	must(t, err)
	original, err := stream.GetMsg(ctx, dup.Sequence)
	must(t, err)
	if !reflect.DeepEqual(original.Header[rewardBatchHeader], []string{"close-0"}) {
		t.Fatal("original declaration was not preserved")
	}
	// Even a perfect four-field match can refer to a different close.
	old := checkPlan(t, plan, reader, q, m, orderCoverage{"A", exactPublication, matchedReward, []uint64{1}})
	refuseBatch(t, plan, reader, q, m, 1)
	q.check(t, 0, 0)
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=42")
	t.Log("duplicate=true seq=1 stored=close-0 requested=close-1 body=EXACT/MATCHED strict=refused balance=100")

	// A V1 file remains readable as body-only evidence. Never migrate it
	// by copying the requested batch name into its entries.
	dir := t.TempDir()
	v1 := filepath.Join(dir, "original.json")
	oldPin, err := sealManifest(ctx, plan, q.js, m, v1)
	must(t, err)
	v1Bytes, err := verifiedBytes(v1, oldPin)
	must(t, err)
	var v1Shape struct {
		Scope   archiveScope
		Entries []map[string]json.RawMessage
	}
	must(t, json.Unmarshal(v1Bytes, &v1Shape))
	if v1Shape.Scope.Version != 1 || len(v1Shape.Entries) != 1 || len(v1Shape.Entries[0]) != 3 || v1Shape.Entries[0]["Batch"] != nil {
		t.Fatal("changed V1 format")
	}
	legacy, err := auditArchivedManifest(ctx, plan, reader, m, v1, oldPin)
	must(t, err)
	if !reflect.DeepEqual(legacy, old) {
		t.Fatal(legacy)
	}
	if got, err := requireBatch.auditArchivedManifest(ctx, plan, reader, m, v1, oldPin); err == nil || got != nil {
		t.Fatal("V1 accepted as batch evidence")
	}

	// This follow-up publication represents a separately approved decision,
	// not an automatic reaction to the audit. Keep the business event intact.
	fix, err := publishClosedReward(ctx, q.js, m.ID, "pub-1", a)
	must(t, err)
	again, err := publishClosedReward(ctx, q.js, m.ID, "pub-1", a)
	must(t, err)
	if fix.Duplicate || fix.Sequence != 2 || !again.Duplicate || again.Sequence != 2 {
		t.Fatal(fix, again)
	}
	corrected, err := stream.GetMsg(ctx, fix.Sequence)
	must(t, err)
	if corrected.Header.Get("Nats-Msg-Id") != "close-1:pub-1" || string(corrected.Data) != string(original.Data) {
		t.Fatal("incorrect repair identity")
	}
	m.Window.Last = 2
	refuseBatch(t, plan, reader, q, m, 1)
	m.Window.First = 2
	before, err := requireBatch.auditManifest(ctx, plan, reader, q.js, m)
	must(t, err)
	if !reflect.DeepEqual(before.Orders, []orderCoverage{{"A", exactPublication, matchedReward, []uint64{2}}}) {
		t.Fatal(before)
	}
	q.check(t, 0, 1)
	q.apply(t, db, 2, 1, replay)
	q.check(t, 0, 0)
	expect(t, reader, 1, "SELECT count(*) FROM awards")
	expect(t, reader, 100, "SELECT sum(points) FROM balances")
	t.Log("mixed=1..2 refused; separate close range=2 EXACT/MATCHED before delivery; REPLAY awards=1 balance=100")
}

func TestRewardBatchHeaders(t *testing.T) {
	a, x := award{"E1", "A", 42, 100}, award{"EX", "X", 43, 100}
	plan := paymentPlan(t, a)
	_, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 1, rewardWindow{provisioned(t, q), 1, 1}}
	for i, h := range []nats.Header{
		nil, {rewardBatchHeader: {""}}, {rewardBatchHeader: {"close-2"}},
		{rewardBatchHeader: {m.ID, m.ID}}, {rewardBatchHeader: {m.ID, "close-2"}},
		{"reward-batch": {m.ID}}, {rewardBatchHeader: {m.ID}, "reward-batch": {"close-2"}},
		{rewardBatchHeader: {"CLOSE-1"}},
	} {
		good := publishBatch(t, q, fmt.Sprintf("a-%d", i), a, nats.Header{rewardBatchHeader: {m.ID}})
		bad := publishBatch(t, q, fmt.Sprintf("x-%d", i), x, h)
		if good.Duplicate || bad.Duplicate || bad.Sequence != good.Sequence+1 {
			t.Fatal(i)
		}
		m.Window.First, m.Window.Last = good.Sequence, bad.Sequence
		refuseBatch(t, plan, reader, q, m, bad.Sequence)
	}
	for _, id := range []string{"", "close 1", "close-1\n", strings.Repeat("x", 65)} {
		if ack, err := publishClosedReward(t.Context(), q.js, id, "pub-1", a); ack != nil || err == nil {
			t.Fatal("published bad batch")
		}
		if requireBatch.validate(id) == nil {
			t.Fatal("invalid close ID")
		}
	}
	if ack, err := publishClosedReward(t.Context(), q.js, m.ID, "bad:id", a); ack != nil || err == nil {
		t.Fatal("ambiguous publication ID")
	}
	if ack, err := publishClosedReward(t.Context(), q.js, m.ID, "pub-1", award{}); ack != nil || err == nil {
		t.Fatal("invalid reward")
	}
	if rewardEvidence(0).validate(m.ID) == nil {
		t.Fatal("unspecified policy")
	}
	q.check(t, 0, 16)
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	t.Log("8 invalid second headers: no partial report or archive; not_fetched=16 ack_pending=0 awards=0")
}

func TestRewardBatchArchive(t *testing.T) {
	ctx := t.Context()
	a, b, c := award{"E1", "A", 42, 100}, award{"E2", "B", 43, 100}, award{"E3", "C", 44, 100}
	plan := paymentPlan(t, a, b, c)
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 3, rewardWindow{provisioned(t, q), 1, 2}}
	for _, v := range []award{a, c} {
		ack, err := publishClosedReward(ctx, q.js, m.ID, v.Event, v)
		must(t, err)
		if ack.Duplicate {
			t.Fatal("duplicate in new batch")
		}
	}
	q.apply(t, db, 1, 1, credited)
	before, err := requireBatch.auditManifest(ctx, plan, reader, q.js, m)
	must(t, err)
	want := []orderCoverage{{"A", exactPublication, matchedReward, []uint64{1}}, {"B", absentPublication, missingReward, nil}, {"C", exactPublication, missingReward, []uint64{2}}}
	if !reflect.DeepEqual(before.Orders, want) {
		t.Fatal(before)
	}
	dir := t.TempDir()
	path := filepath.Join(dir, "batch.json")
	pin, err := requireBatch.sealManifest(ctx, plan, q.js, m, path)
	must(t, err)
	retry, err := requireBatch.sealManifest(ctx, plan, q.js, m, path)
	must(t, err)
	if retry != pin {
		t.Fatal("changed receipt")
	}
	bookPath := filepath.Join(t.TempDir(), "book.db")
	writer, err := sql.Open("sqlite3", bookPath)
	must(t, err)
	t.Cleanup(func() { must(t, writer.Close()) })
	execSQL(t, writer, receiptSchema)
	must(t, registerReceipt(ctx, writer, m.ID, pin))
	must(t, writer.Close())
	q.check(t, 0, 1)
	must(t, q.js.DeleteStream(ctx, streamName))
	uri := url.URL{Scheme: "file", Path: bookPath, RawQuery: "mode=ro&_query_only=1"}
	closed, err := sql.Open("sqlite3", uri.String())
	must(t, err)
	t.Cleanup(func() { must(t, closed.Close()) })
	expect(t, closed, 1, "PRAGMA query_only")
	saved, err := lookupReceipt(ctx, closed, m.ID)
	must(t, err)
	if saved != pin {
		t.Fatal("lost V2 receipt")
	}
	if got, err := requireBatch.auditManifest(ctx, plan, reader, q.js, m); err == nil || got != nil {
		t.Fatal("missing stream")
	}
	report, err := requireBatch.auditArchivedManifest(ctx, plan, reader, m, path, saved)
	must(t, err)
	if !reflect.DeepEqual(before, report) {
		t.Fatal(report)
	}
	if got, err := auditArchivedManifest(ctx, plan, reader, m, path, saved); err == nil || got != nil {
		t.Fatal("unexpected V1 read")
	}
	t.Log("stream removed; receipt reopened read-only; V2 A=EXACT/MATCHED B=NOT_IN_RANGE/NO_POSTING C=EXACT/NO_POSTING")

	data, err := os.ReadFile(path)
	must(t, err)
	var archive rewardArchive
	must(t, json.Unmarshal(data, &archive))
	if archive.Scope.Version != 2 || len(archive.Entries) != 2 || archive.Entries[0].Batch != m.ID || archive.Entries[1].Batch != m.ID {
		t.Fatal("missing batch evidence")
	}
	book := openLedger(t, bookPath)
	other := filepath.Join(dir, "wrong.json")
	for _, id := range []string{"close-2", ""} {
		archive.Entries[1].Batch = id
		changed, err := json.Marshal(archive)
		must(t, err)
		must(t, os.WriteFile(other, changed, 0600))
		if got, err := requireBatch.auditArchivedManifest(ctx, plan, reader, m, other, saved); !errors.Is(err, errArchiveMismatch) || got != nil {
			t.Fatal("changed bytes", err)
		}
		// Test structural validation separately, even with matching file bytes.
		testPin := sha256.Sum256(changed)
		if got, err := requireBatch.auditArchivedManifest(ctx, plan, reader, m, other, testPin); !errors.Is(err, errBatchEvidence) || got != nil {
			t.Fatal("wrong stored batch", err)
		}
		if registerReceipt(ctx, book, m.ID, testPin) == nil {
			t.Fatal("changed receipt accepted")
		}
	}
	original, err := lookupReceipt(ctx, closed, m.ID)
	must(t, err)
	if original != pin {
		t.Fatal("receipt overwritten")
	}
	expect(t, reader, 100, "SELECT sum(points) FROM balances")
	t.Log("archive missing/foreign second batch refused; receipt unchanged; balance=100")
}

func TestRewardPublicationReceipt(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	q := newQueue(t, 2)
	db, reader := auditDB(t)
	var version string
	must(t, reader.QueryRow("select sqlite_version()").Scan(&version))
	created := provisioned(t, q)
	a := award{"E1", "A", 42, 100}
	changed := award{"E1", "A", 42, 900}
	first, err := publishClosedReward(ctx, q.js, "batch1", "p1", a)
	must(t, err)
	must(t, verifyRewardReceipt(ctx, q.js, created, "batch1", "p1", a, first))
	dup, err := publishClosedReward(ctx, q.js, "batch1", "p1", changed)
	must(t, err)
	if !dup.Duplicate || dup.Sequence != first.Sequence || first.Sequence != 1 {
		t.Fatal(first, dup)
	}
	check := func(number string, want award) error {
		return verifyRewardReceipt(ctx, q.js, created, "batch1", number, want, dup)
	}
	if check("p1", changed) == nil || check("p2", a) == nil ||
		verifyRewardReceipt(ctx, q.js, created.Add(time.Second), "batch1", "p1", a, dup) == nil {
		t.Fatal("changed body, publication number or stream accepted")
	}
	must(t, check("p1", a))
	q.check(t, 0, 1)
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	t.Log("duplicate seq=1: requested 900 refused, original 100 verified, pending=1 awards=0")
	q.apply(t, db, 1, 1, credited)
	q.check(t, 0, 0)
	stream, err := q.js.Stream(ctx, streamName)
	must(t, err)
	must(t, stream.DeleteMsg(ctx, first.Sequence))
	if check("p1", a) == nil {
		t.Fatal("missing original accepted")
	}
	expect(t, reader, 1, "SELECT count(*) FROM awards")
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=42")
	t.Log("removed original: verification blocked, awards=1 balance=100", "SQLite", version)
}
