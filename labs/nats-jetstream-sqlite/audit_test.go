package main

import (
	"context"
	"database/sql"
	"errors"
	"net/url"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nats-io/nats.go/jetstream"
)

func auditDB(t *testing.T) (*sql.DB, *sql.DB) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "rewards.db")
	writer := openLedger(t, path)
	execSQL(t, writer, "PRAGMA journal_mode=WAL;"+rewardSchema)
	dsn := url.URL{Scheme: "file", Path: path, RawQuery: "mode=ro&_query_only=1&_txlock=deferred&_busy_timeout=3000"}
	reader, err := sql.Open("sqlite3", dsn.String())
	must(t, err)
	reader.SetMaxOpenConns(1)
	t.Cleanup(func() { must(t, reader.Close()) })
	expect(t, reader, 1, "PRAGMA query_only")
	var version, mode string
	must(t, reader.QueryRow("SELECT sqlite_version()").Scan(&version))
	must(t, reader.QueryRow("PRAGMA journal_mode").Scan(&mode))
	if mode != "wal" {
		t.Fatal(mode)
	}
	t.Log("SQLite", version, "WAL, query_only=1")
	return writer, reader
}

// Capture the creation time before publishing, independently of later lookup.
func provisioned(t *testing.T, q rewardQueue) time.Time {
	t.Helper()
	s, err := q.js.Stream(t.Context(), streamName)
	must(t, err)
	info, err := s.Info(t.Context())
	must(t, err)
	return info.Created
}

func auditStates(t *testing.T, db *sql.DB, q rewardQueue, w rewardWindow, want ...string) []rewardFinding {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	rows, err := auditRewards(ctx, db, q.js, w)
	must(t, err)
	if len(rows) != len(want) {
		t.Fatalf("returned %d rows, want %d", len(rows), len(want))
	}
	for i, row := range rows {
		if row.Sequence != w.First+uint64(i) || row.Status != want[i] {
			t.Fatalf("index %d got %+v, want %s", i, row, want[i])
		}
	}
	return rows
}

func TestRewardAuditOffline(t *testing.T) {
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	created := provisioned(t, q)
	// No advisory subscriber. Exhaust the same pull consumer in three
	// distinct ways. Further pulls drive the server's MaxDeliver handling.
	execSQL(t, db, `CREATE TRIGGER block BEFORE INSERT ON reward_quarantine
		BEGIN SELECT RAISE(ABORT,'offline'); END`)
	first := q.publish(t, ambiguous)
	q.fail(t, db, first, 1, "offline")
	q.fail(t, db, first, 2, "offline")
	execSQL(t, db, `DROP TRIGGER block;
		CREATE TRIGGER block BEFORE INSERT ON balances BEGIN SELECT RAISE(ABORT,'offline'); END`)
	second := q.publish(t, corrected)
	q.fail(t, db, second, 1, "offline")
	q.fail(t, db, second, 2, "offline")
	execSQL(t, db, "DROP TRIGGER block")
	third := q.publish(t, laterOrder)
	for i, want := range []string{credited, replay} {
		got, err := storeReward(t.Context(), db, q.next(t, third, uint64(i+1)))
		must(t, err)
		if got != want {
			t.Fatal(got)
		}
		// The transaction committed, but neither delivery is acknowledged.
	}
	alias := strings.Replace(laterOrder, `"F"`, `"alias"`, 1)
	last := q.publish(t, alias)
	q.apply(t, db, last, 1, replay)
	q.check(t, 0, 0)
	w := rewardWindow{Created: created, First: first, Last: last}
	before := auditStates(t, reader, q, w, missingReject, missingReward, matchedReward, matchedReward)
	for _, row := range before {
		if row.ReviewRecorded || row.Disputed {
			t.Fatal("consistent aliases should not trigger review")
		}
	}
	expect(t, reader, 1, "SELECT count(*) FROM awards")
	expect(t, reader, 20, "SELECT sum(points) FROM balances")
	expect(t, reader, 0, "SELECT count(*) FROM received WHERE event_id='E'")
	expect(t, reader, 0, "SELECT count(*) FROM reward_quarantine")
	q.check(t, 0, 0)
	t.Log("no advisory listener, pending=0 queued=0: NO_QUARANTINE NO_POSTING MATCHED MATCHED; awards=1 total=20")

	// An in-flight alias already has a funded order. Reading the window
	// does not advance the consumer or bind this new event.
	extra := q.publish(t, strings.Replace(alias, "alias", "other", 1))
	aliasWindow := rewardWindow{created, extra, extra}
	auditStates(t, reader, q, aliasWindow, unboundReplay)
	q.check(t, 0, 1)
	expect(t, db, 0, "SELECT count(*) FROM received WHERE event_id='other'")
	q.apply(t, db, extra, 1, replay)
	auditStates(t, reader, q, aliasWindow, matchedReward)
	t.Log("queued alias: ORDER_ONLY queued=1; normal consumer bound it as MATCHED without new credit")

	// Separate, explicit operator actions with a synthetic verified payment.
	// auditRewards itself is never allowed to perform either operation.
	must(t, recoverRejected(t.Context(), db, q.js, first))
	for _, want := range []string{credited, replay} {
		q.apply(t, db, q.publish(t, corrected), 1, want)
	}
	auditStates(t, reader, q, w, quarantined, matchedReward, matchedReward, matchedReward)
	q.check(t, 0, 0)
	expect(t, reader, 1, "SELECT count(*) FROM reward_quarantine")
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=42")
	expect(t, reader, 0, "SELECT count(*) FROM balances WHERE member_id=43")
	expect(t, reader, 2, "SELECT count(*) FROM awards")
	expect(t, reader, 120, "SELECT sum(points) FROM balances")
	t.Log("same window after separate repair: QUARANTINED MATCHED MATCHED MATCHED; awards=2 total=120, 42=100")
}

func TestRewardAuditConflicts(t *testing.T) {
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	created := provisioned(t, q)
	alias := strings.Replace(corrected, `"E"`, `"copy"`, 1)
	moved := strings.Replace(corrected, "paid-1", "paid-3", 1)
	changed := strings.Replace(strings.Replace(corrected, "42", "43", 1), `"E"`, `"G"`, 1)
	first := q.publish(t, corrected)
	q.publish(t, alias)
	q.publish(t, moved)
	last := q.publish(t, changed)
	w := rewardWindow{created, first, last}
	for _, row := range auditStates(t, reader, q, w, missingReward, missingReward, missingReward, missingReward) {
		if !row.Disputed || row.ReviewRecorded {
			t.Fatal("unposted contradictions must include the entire affected order", row)
		}
	}
	q.check(t, 0, 4)
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	q.apply(t, db, first, 1, credited)
	before := auditStates(t, reader, q, w, matchedReward, unboundReplay, eventConflict, orderConflict)
	if before[2].ReviewRecorded || before[3].ReviewRecorded {
		t.Fatal("review has not yet been saved")
	}
	for i, want := range []string{replay, eventConflict, orderConflict} {
		q.apply(t, db, first+uint64(i+1), 1, want)
	}
	after := auditStates(t, reader, q, w, matchedReward, matchedReward, eventConflict, orderConflict)
	if !after[2].ReviewRecorded || !after[3].ReviewRecorded {
		t.Fatal("missing review evidence")
	}
	expect(t, reader, 2, "SELECT count(*) FROM review")
	expect(t, reader, 100, "SELECT sum(points) FROM balances")
	execSQL(t, db, "DELETE FROM received WHERE event_id='E'")
	auditStates(t, reader, q, w, checkLedger, checkLedger, checkLedger, checkLedger)
	t.Log("four disputed publications before delivery; two reviews after delivery; missing original receipt -> CHECK_LEDGER x4")
}

func TestRewardAuditIncomplete(t *testing.T) {
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	ctx := t.Context()
	created := provisioned(t, q)
	first := q.publish(t, laterOrder)
	second := q.publish(t, ambiguous)
	last := q.publish(t, corrected)
	w := rewardWindow{created, first, last}
	reject := func(window rewardWindow, cause error, detail string) {
		t.Helper()
		rows, err := auditRewards(ctx, reader, q.js, window)
		if rows != nil || err == nil || (cause != nil && !errors.Is(err, cause)) || !strings.Contains(err.Error(), detail) {
			t.Fatalf("expected an atomic refusal, got rows=%d err=%v", len(rows), err)
		}
	}
	reject(rewardWindow{created, 1, 101}, nil, "invalid reward range")
	reject(rewardWindow{created, 1, last + 1}, jetstream.ErrMsgNotFound, "")
	must(t, keepRejected(ctx, db, second, []byte("other"), "DUPLICATE_FIELD"))
	reject(w, nil, "quarantine evidence mismatch")
	execSQL(t, db, "DELETE FROM reward_quarantine")
	must(t, keepRejected(ctx, db, second, []byte(ambiguous), "BAD_JSON"))
	reject(w, nil, "quarantine evidence mismatch")
	s, err := q.js.Stream(ctx, streamName)
	must(t, err)
	must(t, s.DeleteMsg(ctx, second))
	reject(w, jetstream.ErrMsgNotFound, "")
	must(t, s.DeleteMsg(ctx, first))
	reject(w, jetstream.ErrMsgNotFound, "")
	must(t, q.js.DeleteStream(ctx, streamName))
	_, err = q.js.CreateStream(ctx, jetstream.StreamConfig{
		Name: streamName, Subjects: []string{subject}, Storage: jetstream.FileStorage,
		Retention: jetstream.LimitsPolicy,
	})
	must(t, err)
	if q.publish(t, laterOrder) != first || q.publish(t, ambiguous) != second || q.publish(t, corrected) != last {
		t.Fatal("expected exact sequence reuse")
	}
	reject(w, nil, "reward source changed")
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	t.Log("range too large, missing tail/middle/start, wrong quarantine bytes or reason, recreated ORDERS with same sequences: no partial findings")
}

// Use the same snapshot reader as auditRewards with a controlled interleave.
// A live writer pays the order between two checks of the read transaction.
func TestRewardAuditSnapshot(t *testing.T) {
	ctx := t.Context()
	writer, reader := auditDB(t)
	q := newQueue(t, 2)
	created := provisioned(t, q)
	seq := q.publish(t, corrected)
	msg := q.next(t, seq, 1)
	w := rewardWindow{created, seq, seq}
	auditStates(t, reader, q, w, missingReward)
	q.check(t, 1, 0)

	stream, err := q.js.Stream(ctx, streamName)
	must(t, err)
	raw, err := stream.GetMsg(ctx, seq)
	must(t, err)
	a, reason := decodeReward(raw.Data)
	tx, err := reader.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	must(t, err)
	defer tx.Rollback()
	check := func() {
		t.Helper()
		row, err := inspectReward(ctx, tx, raw, a, reason)
		must(t, err)
		if row.Status != missingReward {
			t.Fatal("mixed two ledger snapshots", row)
		}
	}
	check()
	status, err := handleReward(ctx, writer, msg)
	must(t, err)
	if status != credited {
		t.Fatal(status)
	}
	q.check(t, 0, 0)
	expect(t, writer, 100, "SELECT points FROM balances WHERE member_id=42")
	check()
	must(t, tx.Commit())
	auditStates(t, reader, q, w, matchedReward)
	t.Log("audit left pending=1; writer credited 100 and ACKed; old snapshot NO_POSTING, fresh MATCHED")
}

func TestRewardAuditMissingAward(t *testing.T) {
	writer, reader := auditDB(t)
	q := newQueue(t, 2)
	created := provisioned(t, q)
	first := q.publish(t, corrected)
	q.apply(t, writer, first, 1, credited)
	// Simulate damage. The new event ID has no binding, but the older
	// receipt still names this order, so it is unsafe to call it unseen.
	execSQL(t, writer, "DELETE FROM awards WHERE order_id='paid-1'")
	alias := strings.Replace(corrected, `"E"`, `"alias"`, 1)
	last := q.publish(t, alias)
	auditStates(t, reader, q, rewardWindow{created, first, last}, checkLedger, checkLedger)
	q.check(t, 0, 1)
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=42")
	t.Log("missing award with original receipt: old event and unseen alias both CHECK_LEDGER; balance unchanged")
}
