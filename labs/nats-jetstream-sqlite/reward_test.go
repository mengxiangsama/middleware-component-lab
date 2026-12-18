package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"math"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/nats-io/nats-server/v2/server"
	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func openLedger(t *testing.T, path string) *sql.DB {
	t.Helper()
	dsn := url.URL{Scheme: "file", Path: path, RawQuery: "_foreign_keys=on&_txlock=immediate&_busy_timeout=3000"}
	db, err := sql.Open("sqlite3", dsn.String())
	must(t, err)
	db.SetMaxOpenConns(1)
	t.Cleanup(func() { must(t, db.Close()) })
	return db
}

func execSQL(t *testing.T, db *sql.DB, text string) {
	t.Helper()
	_, err := db.Exec(text)
	must(t, err)
}

func expect(t *testing.T, db *sql.DB, want int64, query string) {
	t.Helper()
	var got int64
	must(t, db.QueryRow(query).Scan(&got))
	if got != want {
		t.Fatalf("%s: got %d want %d", query, got, want)
	}
}

// The old contract has no business key. Two event IDs for one purchase are
// indistinguishable from two purchases. Reusing an ID hides payload changes.
func TestEventOnlyLimit(t *testing.T) {
	db := openLedger(t, filepath.Join(t.TempDir(), "legacy.db"))
	execSQL(t, db, `CREATE TABLE processed_events(event_id TEXT PRIMARY KEY NOT NULL);
 CREATE TABLE balances(member_id INTEGER PRIMARY KEY, points INTEGER NOT NULL);`)
	for i, a := range []paidEvent{{"A", 42, 100}, {"B", 42, 100}, {"A", 43, 100}} {
		applied, err := credit(t.Context(), db, a)
		must(t, err)
		if applied != (i < 2) {
			t.Fatal("unexpected control", i)
		}
	}
	expect(t, db, 200, "SELECT points FROM balances WHERE member_id=42")
	expect(t, db, 0, "SELECT count(*) FROM balances WHERE member_id=43")
	t.Log("control: two IDs for one order credited 200; changed member silently skipped")
}

func brokerForRewards(t *testing.T) jetstream.JetStream {
	t.Helper()
	s, err := server.NewServer(&server.Options{Host: "127.0.0.1", Port: -1, JetStream: true,
		StoreDir: t.TempDir(), NoSigs: true})
	must(t, err)
	go s.Start()
	t.Cleanup(func() { s.Shutdown(); s.WaitForShutdown() })
	if !s.ReadyForConnections(10 * time.Second) {
		t.Fatal("server not ready")
	}
	nc, err := nats.Connect(s.ClientURL())
	must(t, err)
	t.Cleanup(nc.Close)
	js, err := jetstream.New(nc)
	must(t, err)
	return js
}

func TestPaidOrderReward(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 35*time.Second)
	defer cancel()
	path := filepath.Join(t.TempDir(), "rewards.db")
	db := openLedger(t, path)
	execSQL(t, db, rewardSchema)
	js := brokerForRewards(t)
	stream, err := js.CreateStream(ctx, jetstream.StreamConfig{Name: streamName,
		Subjects: []string{subject}, Storage: jetstream.FileStorage})
	must(t, err)
	consumer, err := stream.CreateOrUpdateConsumer(ctx, jetstream.ConsumerConfig{
		Durable: consumerName, FilterSubject: subject, AckPolicy: jetstream.AckExplicitPolicy,
		AckWait: time.Second, MaxDeliver: 6})
	must(t, err)
	// No publish deduplication: even exact replays enter the stream.
	var seq uint64
	publish := func(a award) uint64 {
		t.Helper()
		body, err := json.Marshal(a)
		must(t, err)
		ack, err := js.Publish(ctx, subject, body)
		must(t, err)
		seq++
		if ack.Duplicate || ack.Sequence != seq {
			t.Fatal("publication missing", seq)
		}
		return seq
	}
	pull := func(id, attempt uint64) jetstream.Msg {
		t.Helper()
		msg, err := consumer.Next(jetstream.FetchMaxWait(6 * time.Second))
		must(t, err)
		meta, err := msg.Metadata()
		must(t, err)
		if meta.Sequence.Stream != id || meta.NumDelivered != attempt {
			t.Fatalf("seq=%d delivery=%d, want %d/%d", meta.Sequence.Stream, meta.NumDelivered, id, attempt)
		}
		return msg
	}
	pending := func(n int) {
		t.Helper()
		info, err := consumer.Info(ctx)
		must(t, err)
		if info.NumAckPending != n || info.NumPending != 0 || (n == 0 && info.AckFloor.Stream != seq) {
			t.Fatalf("ack pending=%d queued=%d floor=%d sent=%d", info.NumAckPending, info.NumPending, info.AckFloor.Stream, seq)
		}
	}
	apply := func(msg jetstream.Msg, want string) {
		t.Helper()
		got, err := handleReward(ctx, db, msg)
		must(t, err)
		if got != want {
			t.Fatalf("seq=%d got %s want %s", seq, got, want)
		}
		pending(0)
	}
	send := func(a award, want string) {
		t.Helper()
		apply(pull(publish(a), 1), want)
	}
	first := award{"A", "order-1", 42, 100}
	id := publish(first)
	msg := pull(id, 1)
	var a award
	must(t, json.Unmarshal(msg.Data(), &a))
	got, err := postReward(ctx, db, a)
	must(t, err)
	if got != credited {
		t.Fatal(got)
	}
	// Close and reopen the ledger between commit and redelivery. Deliberately omit ACK.
	must(t, db.Close())
	db = openLedger(t, path)
	pending(1)
	apply(pull(id, 2), replay)
	send(award{"B", "order-1", 42, 100}, replay)
	expect(t, db, 100, "SELECT points FROM balances WHERE member_id=42")
	expect(t, db, 2, "SELECT count(*) FROM received")
	expect(t, db, 1, "SELECT count(*) FROM awards")
	t.Log("seq=1 deliveries=2; A then B for order-1: receipts=2 awards=1 points=100")

	// A review write is part of processing. If it fails, retain the broker delivery.
	changed := award{"C", "order-1", 43, 100}
	failWrite := func(table string, a award) uint64 {
		t.Helper()
		execSQL(t, db, "CREATE TRIGGER inject BEFORE INSERT ON "+table+" BEGIN SELECT RAISE(ABORT,'write blocked'); END")
		id := publish(a)
		result, err := handleReward(ctx, db, pull(id, 1))
		if result != "" || err == nil || !strings.Contains(err.Error(), "write blocked") {
			t.Fatalf("fault not observed: %s %v", result, err)
		}
		pending(1)
		execSQL(t, db, "DROP TRIGGER inject")
		return id
	}
	id = failWrite("review", changed)
	expect(t, db, 0, "SELECT count(*) FROM received WHERE event_id='C'")
	expect(t, db, 0, "SELECT count(*) FROM review")
	apply(pull(id, 2), orderConflict)
	send(changed, orderConflict)
	send(award{"G", "order-1", 42, 120}, orderConflict)
	send(award{"A", "order-1", 42, 110}, eventConflict)
	send(award{"B", "order-2", 42, 100}, eventConflict)
	expect(t, db, 4, "SELECT count(*) FROM review")
	expect(t, db, 4, `SELECT count(*) FROM review WHERE (event_id, order_id, member_id, points, reason) IN (
   ('C', 'order-1', 43, 100, 'ORDER_CONFLICT'), ('G', 'order-1', 42, 120, 'ORDER_CONFLICT'),
   ('A', 'order-1', 42, 110, 'EVENT_CONFLICT'), ('B', 'order-2', 42, 100, 'EVENT_CONFLICT'))`)
	expect(t, db, 0, "SELECT count(*) FROM balances WHERE member_id=43")
	expect(t, db, 1, "SELECT count(*) FROM awards WHERE order_id='order-1' AND event_id='A' AND member_id=42 AND points=100")
	expect(t, db, 1, "SELECT count(*) FROM awards")
	expect(t, db, 100, "SELECT points FROM balances WHERE member_id=42")
	// The support query must keep a reused ID visible even when the
	// requested order has no award. For C, the initial binding is not the payee.
	report, err := os.ReadFile("review.sql")
	must(t, err)
	execSQL(t, db, "CREATE TEMP VIEW disputed AS "+string(report))
	expect(t, db, 4, "SELECT count(*) FROM disputed")
	expect(t, db, 1, `SELECT count(*) FROM disputed WHERE event_id='C' AND bound_member=43
   AND credited_event='A' AND credited_member=42 AND credited_points=100`)
	expect(t, db, 1, `SELECT count(*) FROM disputed WHERE event_id='B' AND bound_order='order-1'
   AND order_id='order-2' AND credited_event IS NULL`)
	expect(t, db, 1, `SELECT count(*) FROM disputed WHERE event_id='A'
   AND points=110 AND bound_points=100 AND credited_points=100`)
	expect(t, db, 1, `SELECT count(*) FROM disputed WHERE event_id='G'
   AND points=120 AND bound_points=120 AND credited_points=100`)
	t.Log("review query: C bound to 43, award A to 42; B bound to order-1, no award on order-2")
	t.Log("review write failed then redelivered; changed member twice, changed points (new + same ID), reused B: reviews=4 points=100")

	id = failWrite("balances", award{"D", "order-3", 42, 30})
	expect(t, db, 0, "SELECT count(*) FROM awards WHERE order_id='order-3'")
	expect(t, db, 0, "SELECT count(*) FROM received WHERE event_id='D'")
	expect(t, db, 100, "SELECT points FROM balances WHERE member_id=42")
	// A deferred foreign key allows all writes but fails COMMIT itself.
	expect(t, db, 1, "PRAGMA foreign_keys")
	execSQL(t, db, `CREATE TABLE commit_guard (
   missing TEXT REFERENCES awards(order_id) DEFERRABLE INITIALLY DEFERRED
 );
 CREATE TRIGGER inject AFTER INSERT ON awards BEGIN
   INSERT INTO commit_guard VALUES('absent-order');
 END;`)
	result, err := handleReward(ctx, db, pull(id, 2))
	if result != "" || err == nil || !strings.Contains(err.Error(), "commit reward: FOREIGN KEY constraint failed") {
		t.Fatalf("expected failed COMMIT, got %s %v", result, err)
	}
	pending(1)
	expect(t, db, 0, "SELECT count(*) FROM commit_guard")
	expect(t, db, 0, "SELECT count(*) FROM awards WHERE order_id='order-3'")
	expect(t, db, 0, "SELECT count(*) FROM received WHERE event_id='D'")
	expect(t, db, 100, "SELECT points FROM balances WHERE member_id=42")
	execSQL(t, db, "DROP TRIGGER inject; DROP TABLE commit_guard")
	apply(pull(id, 3), credited)
	expect(t, db, 130, "SELECT points FROM balances WHERE member_id=42")
	t.Log("balance write and then COMMIT failed: no receipt, no award; delivery 3 credited 30 once")

	// Two real deliveries race on two independent SQLite connections.
	db2 := openLedger(t, path)
	left := pull(publish(award{"E", "order-4", 42, 20}), 1)
	right := pull(publish(award{"F", "order-4", 42, 20}), 1)
	pending(2)
	type outcome struct {
		status string
		err    error
	}
	out := make(chan outcome, 2)
	start := make(chan struct{})
	worker := func(conn *sql.DB, m jetstream.Msg) {
		<-start
		result, err := handleReward(ctx, conn, m)
		out <- outcome{result, err}
	}
	go worker(db, left)
	go worker(db2, right)
	close(start)
	one, two := <-out, <-out
	must(t, one.err)
	must(t, two.err)
	if !(one.status == credited && two.status == replay || two.status == credited && one.status == replay) {
		t.Fatal(one, two)
	}
	pending(0)
	expect(t, db, 1, "SELECT count(*) FROM awards WHERE order_id='order-4'")
	expect(t, db, 3, "SELECT count(*) FROM awards")
	expect(t, db, 7, "SELECT count(*) FROM received")
	expect(t, db, 4, "SELECT count(*) FROM review")
	expect(t, db, 150, "SELECT sum(points) FROM awards")
	expect(t, db, 150, "SELECT points FROM balances WHERE member_id=42")
	t.Logf("race: CREDITED + REPLAY; awards=3 points=150 reviews=4 ackPending=0 floor=%d", seq)
}

func TestRewardOverflow(t *testing.T) {
	db := openLedger(t, filepath.Join(t.TempDir(), "full.db"))
	execSQL(t, db, rewardSchema)
	_, err := postReward(t.Context(), db, award{"A", "first", 42, math.MaxInt64})
	must(t, err)
	if _, err = postReward(t.Context(), db, award{"B", "next", 42, 1}); err == nil {
		t.Fatal("overflow accepted")
	}
	expect(t, db, math.MaxInt64, "SELECT points FROM balances WHERE member_id=42")
	expect(t, db, 1, "SELECT count(*) FROM awards")
	expect(t, db, 1, "SELECT count(*) FROM received")
}

// A trigger may skip a write without returning an SQL error. A consumer
// must not turn this into a successful posting or a completed handoff.
func TestRewardSkippedWrite(t *testing.T) {
	for _, table := range []string{"awards", "balances", "review"} {
		t.Run(table, func(t *testing.T) {
			db := openLedger(t, filepath.Join(t.TempDir(), "skip.db"))
			execSQL(t, db, rewardSchema)
			_, err := postReward(t.Context(), db, award{"first", "order-1", 42, 50})
			must(t, err)
			execSQL(t, db, "CREATE TRIGGER skip BEFORE INSERT ON "+table+" BEGIN SELECT RAISE(IGNORE); END")
			a := award{"next", "order-2", 42, 30}
			if table == "review" {
				a.Order = "order-1"
			}
			if result, err := postReward(t.Context(), db, a); err == nil || result != "" {
				t.Fatalf("%s write skipped but returned %s", table, result)
			}
			expect(t, db, 1, "SELECT count(*) FROM received")
			expect(t, db, 1, "SELECT count(*) FROM awards")
			expect(t, db, 50, "SELECT points FROM balances WHERE member_id=42")
			expect(t, db, 0, "SELECT count(*) FROM review")
		})
	}
}
