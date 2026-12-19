package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nats-io/nats-server/v2/server"
	"github.com/nats-io/nats.go/jetstream"
)

const ambiguous = `{"event_id":"E","order_id":"paid-1","member_id":42,"member_id":43,"points":100}`
const corrected = `{"event_id":"E","order_id":"paid-1","member_id":42,"points":100}`

type rewardQueue struct {
	js  jetstream.JetStream
	sub jetstream.Consumer
}

func newQueue(t *testing.T, attempts int) rewardQueue {
	t.Helper()
	js := brokerForRewards(t)
	stream, err := js.CreateStream(t.Context(), jetstream.StreamConfig{
		Name: streamName, Subjects: []string{subject}, Storage: jetstream.FileStorage,
		Retention: jetstream.LimitsPolicy,
	})
	must(t, err)
	sub, err := stream.CreateOrUpdateConsumer(t.Context(), jetstream.ConsumerConfig{
		Durable: consumerName, FilterSubject: subject, AckPolicy: jetstream.AckExplicitPolicy,
		AckWait: time.Second, MaxDeliver: attempts, MaxAckPending: 1,
	})
	must(t, err)
	return rewardQueue{js, sub}
}

func (q rewardQueue) publish(t *testing.T, body string) uint64 {
	t.Helper()
	a, err := q.js.Publish(t.Context(), subject, []byte(body))
	must(t, err)
	if a.Duplicate {
		t.Fatal("publisher suppressed a test input")
	}
	return a.Sequence
}

func (q rewardQueue) next(t *testing.T, seq, attempt uint64) jetstream.Msg {
	t.Helper()
	m, err := q.sub.Next(jetstream.FetchMaxWait(6 * time.Second))
	must(t, err)
	meta, err := m.Metadata()
	must(t, err)
	if meta.Sequence.Stream != seq || meta.NumDelivered != attempt {
		t.Fatalf("got seq=%d delivery=%d, want %d/%d", meta.Sequence.Stream, meta.NumDelivered, seq, attempt)
	}
	return m
}

func (q rewardQueue) check(t *testing.T, pending int, queued uint64) {
	t.Helper()
	info, err := q.sub.Info(t.Context())
	must(t, err)
	if info.NumAckPending != pending || info.NumPending != queued {
		t.Fatalf("pending=%d queued=%d, want %d/%d", info.NumAckPending, info.NumPending, pending, queued)
	}
}

func (q rewardQueue) apply(t *testing.T, db *sql.DB, seq, attempt uint64, want string) {
	t.Helper()
	msg := q.next(t, seq, attempt)
	ctx, cancel := context.WithTimeout(t.Context(), 4*time.Second)
	defer cancel()
	got, err := handleReward(ctx, db, msg)
	must(t, err)
	if got != want {
		t.Fatalf("seq=%d got %s want %s", seq, got, want)
	}
}

func (q rewardQueue) watchLimit(t *testing.T) func(uint64) uint64 {
	t.Helper()
	nc := q.js.Conn()
	events, err := nc.SubscribeSync(server.JSAdvisoryConsumerMaxDeliveryExceedPre + "." + streamName + "." + consumerName)
	must(t, err)
	must(t, nc.FlushTimeout(3*time.Second))
	return func(seq uint64) uint64 {
		t.Helper()
		notice, err := events.NextMsg(6 * time.Second)
		must(t, err)
		var a server.JSConsumerDeliveryExceededAdvisory
		must(t, json.Unmarshal(notice.Data, &a))
		if a.Type != server.JSConsumerDeliveryExceededAdvisoryType || a.Stream != streamName ||
			a.Consumer != consumerName || a.StreamSeq != seq || a.Deliveries != 2 {
			t.Fatal("unexpected advisory", a)
		}
		return a.StreamSeq
	}
}

// Reproduce the former struct binding on a disposable, independent ledger.
func TestAmbiguousRewardControl(t *testing.T) {
	db := openLedger(t, filepath.Join(t.TempDir(), "control.db"))
	execSQL(t, db, rewardSchema)
	q := newQueue(t, 2)
	for i, body := range []string{ambiguous, corrected} {
		msg := q.next(t, q.publish(t, body), 1)
		var a award
		must(t, json.Unmarshal(msg.Data(), &a))
		got, err := postReward(t.Context(), db, a)
		must(t, err)
		if got != []string{credited, eventConflict}[i] {
			t.Fatal(got)
		}
		must(t, msg.DoubleAck(t.Context()))
		q.check(t, 0, 0)
	}
	expect(t, db, 100, "SELECT points FROM balances WHERE member_id=43")
	expect(t, db, 0, "SELECT count(*) FROM balances WHERE member_id=42")
	expect(t, db, 1, "SELECT count(*) FROM review WHERE reason='EVENT_CONFLICT'")
	t.Log("control: duplicate member_id 42,43 credited 43=100 and ACK; correction 42=0 EVENT_CONFLICT")
}

const laterOrder = `{"event_id":"F","order_id":"paid-2","member_id":55,"points":20}`

func TestRewardQuarantine(t *testing.T) {
	path := filepath.Join(t.TempDir(), "ledger.db")
	db := openLedger(t, path)
	execSQL(t, db, rewardSchema)
	q := newQueue(t, 4)
	first, err := q.js.Publish(t.Context(), subject, []byte(ambiguous), jetstream.WithMsgID("submission-1"))
	must(t, err)
	if first.Duplicate || first.Sequence != 1 {
		t.Fatal(first)
	}
	seq := first.Sequence
	next := q.publish(t, laterOrder)
	got, err := storeReward(t.Context(), db, q.next(t, seq, 1))
	must(t, err)
	if got != quarantined {
		t.Fatal(got)
	}
	q.check(t, 1, 1)
	must(t, db.Close()) // leave the delivery unacknowledged after commit
	db = openLedger(t, path)
	q.apply(t, db, seq, 2, quarantined)
	q.check(t, 0, 1)
	for _, table := range []string{"received", "awards", "balances", "review"} {
		expect(t, db, 0, "SELECT count(*) FROM "+table)
	}
	expect(t, db, 1, "SELECT count(*) FROM reward_quarantine")
	var raw []byte
	must(t, db.QueryRow(`SELECT body FROM reward_quarantine WHERE stream='ORDERS'
        AND stream_seq=1 AND reason='DUPLICATE_FIELD'`).Scan(&raw))
	if string(raw) != ambiguous {
		t.Fatal("lost original bytes")
	}
	q.apply(t, db, next, 1, credited)
	expect(t, db, 20, "SELECT points FROM balances WHERE member_id=55")
	q.apply(t, db, q.publish(t, ambiguous), 1, quarantined)
	expect(t, db, 2, "SELECT count(*) FROM reward_quarantine")
	t.Log("seq=1 commit without ACK, reopen, delivery=2: quarantine=1 no awards; next order=20; new bad seq=3 quarantine=2")

	// The broker deduplicates the publication ID even if the body has changed.
	hidden, err := q.js.Publish(t.Context(), subject, []byte(corrected), jetstream.WithMsgID("submission-1"))
	must(t, err)
	if !hidden.Duplicate || hidden.Sequence != seq {
		t.Fatal(hidden)
	}
	q.check(t, 0, 0)
	expect(t, db, 0, "SELECT count(*) FROM received WHERE event_id='E'")
	// Preserve the verified business identity. Only the corrected publication gets a new ID.
	fixed, err := q.js.Publish(t.Context(), subject, []byte(corrected), jetstream.WithMsgID("submission-2"))
	must(t, err)
	if fixed.Duplicate || fixed.Sequence != 4 {
		t.Fatal(fixed)
	}
	t.Log("old Nats-Msg-Id: duplicate=true seq=1 no E; corrected publication: duplicate=false seq=4")
	q.apply(t, db, fixed.Sequence, 1, credited)
	q.apply(t, db, q.publish(t, corrected), 1, replay)
	expect(t, db, 100, "SELECT points FROM balances WHERE member_id=42")
	expect(t, db, 0, "SELECT count(*) FROM balances WHERE member_id=43")
	expect(t, db, 1, "SELECT count(*) FROM awards WHERE order_id='paid-1' AND member_id=42 AND points=100")
	expect(t, db, 2, "SELECT count(*) FROM received")
	expect(t, db, 0, "SELECT count(*) FROM review")
	q.check(t, 0, 0)
	info, err := q.sub.Info(t.Context())
	must(t, err)
	if info.AckFloor.Stream != 5 {
		t.Fatal(info.AckFloor)
	}
	t.Log("correction + replay: member 42=100 member 43 absent; orders=2 pending=0 floor=5")
}

func TestInvalidRewardBodies(t *testing.T) {
	db := openLedger(t, filepath.Join(t.TempDir(), "inputs.db"))
	execSQL(t, db, rewardSchema)
	q := newQueue(t, 2)
	// Send wire bytes, not a map which would have collapsed the duplicate.
	cases := []struct{ body, reason string }{
		{"", "BAD_JSON"},
		{`{"event_id":`, "BAD_JSON"},
		{corrected + " {}", "BAD_JSON"},
		{`[]`, "NOT_OBJECT"},
		{strings.Replace(corrected, `"points":100`, `"points":100,"points":999`, 1), "DUPLICATE_FIELD"},
		{strings.Replace(corrected, `"points":100`, `"points":100,"\u0070oints":100`, 1), "DUPLICATE_FIELD"},
		{strings.Replace(corrected, `"member_id":42`, `"member_id":42,"member_id":null`, 1), "DUPLICATE_FIELD"},
		{strings.Replace(corrected, `"member_id":42`, `"member_id":42,"MEMBER_ID":43`, 1), "UNKNOWN_FIELD"},
		{strings.Replace(corrected, `"points":100`, `"points":100,"merchant":1`, 1), "UNKNOWN_FIELD"},
		{strings.Replace(corrected, `"order_id":"paid-1",`, "", 1), "BAD_VALUE"},
		{strings.Replace(corrected, "paid-1", `\ud800`, 1), "BAD_VALUE"},
		{strings.Replace(corrected, "paid-1", "\xff", 1), "BAD_JSON"},
		{strings.Replace(corrected, "42", "null", 1), "BAD_VALUE"},
		{strings.Replace(corrected, "100", "0", 1), "BAD_VALUE"},
		{strings.Replace(corrected, "100", "9223372036854775808", 1), "BAD_VALUE"},
	}
	for i, c := range cases {
		seq := q.publish(t, c.body)
		q.apply(t, db, seq, 1, quarantined)
		var raw []byte
		var reason string
		must(t, db.QueryRow("SELECT body,reason FROM reward_quarantine WHERE stream_seq=?", seq).Scan(&raw, &reason))
		if string(raw) != c.body || reason != c.reason {
			t.Fatalf("case %d got %q", i, reason)
		}
	}
	q.check(t, 0, 0)
	expect(t, db, int64(len(cases)), "SELECT count(*) FROM reward_quarantine")
	expect(t, db, 0, "SELECT count(*) FROM received")
	expect(t, db, 0, "SELECT count(*) FROM awards")
	expect(t, db, 0, "SELECT count(*) FROM balances")
	expect(t, db, 0, "SELECT count(*) FROM review")
	q.apply(t, db, q.publish(t, `{"points":1,"member_id":9007199254740993,"event_id":"E","order_id":"007"}`), 1, credited)
	expect(t, db, 1, "SELECT count(*) FROM awards WHERE member_id=9007199254740993 AND order_id='007' AND points=1")
	t.Logf("invalid publications=%d exact bytes retained; zero balance writes; valid large integer and order 007 preserved", len(cases))
}

func (q rewardQueue) fail(t *testing.T, db *sql.DB, seq, attempt uint64, want string) {
	t.Helper()
	status, err := handleReward(t.Context(), db, q.next(t, seq, attempt))
	if err == nil || status != "" || !strings.Contains(err.Error(), want) {
		t.Fatalf("expected %q got %q err=%v", want, status, err)
	}
	q.check(t, 1, 0)
	expect(t, db, 0, "SELECT count(*) FROM reward_quarantine")
	expect(t, db, 0, "SELECT count(*) FROM received")
}

func TestQuarantineWriteFailure(t *testing.T) {
	db := openLedger(t, filepath.Join(t.TempDir(), "rollback.db"))
	execSQL(t, db, rewardSchema)
	q := newQueue(t, 4)
	seq := q.publish(t, ambiguous)
	execSQL(t, db, `CREATE TRIGGER skip BEFORE INSERT ON reward_quarantine BEGIN SELECT RAISE(IGNORE); END`)
	q.fail(t, db, seq, 1, "no rows")
	execSQL(t, db, `DROP TRIGGER skip;
        CREATE TABLE guard(k TEXT REFERENCES awards(order_id) DEFERRABLE INITIALLY DEFERRED);
        CREATE TRIGGER block AFTER INSERT ON reward_quarantine BEGIN INSERT INTO guard VALUES ('missing'); END`)
	q.fail(t, db, seq, 2, "commit quarantine: FOREIGN KEY constraint failed")
	expect(t, db, 0, "SELECT count(*) FROM guard")
	execSQL(t, db, "DROP TRIGGER block; DROP TABLE guard")
	q.apply(t, db, seq, 3, quarantined)
	q.check(t, 0, 0)
	expect(t, db, 1, "SELECT count(*) FROM reward_quarantine")
	expect(t, db, 0, "SELECT count(*) FROM balances")
	t.Log("skipped insert and failed COMMIT: no ACK or evidence; delivery=3 quarantine=1 pending=0")
}

func TestQuarantineAfterMaxDeliver(t *testing.T) {
	t.Run("retained", func(t *testing.T) { checkExhaustedReward(t, false) })
	t.Run("deleted_before_recovery", func(t *testing.T) { checkExhaustedReward(t, true) })
}

func checkExhaustedReward(t *testing.T, removeFirst bool) {
	db := openLedger(t, filepath.Join(t.TempDir(), "reconcile.db"))
	execSQL(t, db, rewardSchema)
	q := newQueue(t, 2)
	notice := q.watchLimit(t)
	seq := q.publish(t, ambiguous)
	execSQL(t, db, `CREATE TRIGGER block BEFORE INSERT ON reward_quarantine BEGIN SELECT RAISE(ABORT,'offline'); END`)
	q.fail(t, db, seq, 1, "offline")
	q.fail(t, db, seq, 2, "offline")
	execSQL(t, db, "DROP TRIGGER block")
	// Continue pulling to drive limit handling on the durable pull consumer.
	next := q.publish(t, laterOrder)
	q.apply(t, db, next, 1, credited)
	seq = notice(seq)
	q.check(t, 0, 0)
	expect(t, db, 0, "SELECT count(*) FROM reward_quarantine")
	expect(t, db, 20, "SELECT points FROM balances WHERE member_id=55")
	t.Log("MAX_DELIVERIES seq=1 attempts=2 pending=0 quarantine=0 next order=20")
	ctx, cancel := context.WithTimeout(t.Context(), 8*time.Second)
	defer cancel()
	stream, err := q.js.Stream(ctx, streamName)
	must(t, err)
	if removeFirst {
		must(t, stream.DeleteMsg(ctx, seq))
		if err := recoverRejected(ctx, db, q.js, seq); !errors.Is(err, jetstream.ErrMsgNotFound) {
			t.Fatal("missing original publication", err)
		}
		expect(t, db, 0, "SELECT count(*) FROM reward_quarantine")
		expect(t, db, 1, "SELECT count(*) FROM awards")
		expect(t, db, 20, "SELECT sum(points) FROM balances")
		t.Log("deleted before first GetMsg: ErrMsgNotFound, quarantine=0, only later order credited")
		return
	}
	for i := 0; i < 2; i++ {
		must(t, recoverRejected(ctx, db, q.js, seq))
	}
	expect(t, db, 1, "SELECT count(*) FROM reward_quarantine WHERE stream='ORDERS' AND stream_seq=1 AND reason='DUPLICATE_FIELD'")
	if err := recoverRejected(ctx, db, q.js, next); err == nil || !strings.Contains(err.Error(), "valid award") {
		t.Fatal("valid publication must not enter quarantine", err)
	}
	if err := keepRejected(ctx, db, seq, []byte("other"), "BAD_JSON"); err == nil || !strings.Contains(err.Error(), "mismatch") {
		t.Fatal("reused sequence", err)
	}
	must(t, stream.DeleteMsg(ctx, seq))
	if err := recoverRejected(ctx, db, q.js, seq); !errors.Is(err, jetstream.ErrMsgNotFound) {
		t.Fatal("missing publication", err)
	}
	expect(t, db, 1, "SELECT count(*) FROM reward_quarantine")
	expect(t, db, 1, "SELECT count(*) FROM awards")
	expect(t, db, 1, "SELECT count(*) FROM received")
	expect(t, db, 20, "SELECT sum(points) FROM balances")
	t.Log("GetMsg twice: quarantine=1; valid, mismatched or deleted source refused; credited total=20")
}
