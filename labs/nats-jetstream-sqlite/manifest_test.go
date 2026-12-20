package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"net/url"
	"path/filepath"
	"reflect"
	"slices"
	"testing"
	"time"

	"github.com/nats-io/nats.go/jetstream"
)

// The expected rows are prepared independently before sending anything.
// Only the test fixture writes this separate payment-side file.
func paymentPlan(t *testing.T, awards ...award) *sql.DB {
	t.Helper()
	return exportPlan(t, func(i int) int { return i + 1 }, awards...)
}

func exportPlan(t *testing.T, position func(int) int, awards ...award) *sql.DB {
	t.Helper()
	path := filepath.Join(t.TempDir(), "closed.db")
	db, err := sql.Open("sqlite3", path)
	must(t, err)
	defer func() { must(t, db.Close()) }()
	execSQL(t, db, `CREATE TABLE expected_rewards(
        batch_id TEXT NOT NULL,position INTEGER NOT NULL,
        event_id TEXT NOT NULL,order_id TEXT NOT NULL,
        member_id INTEGER NOT NULL,points INTEGER NOT NULL,
        PRIMARY KEY(batch_id,position)) STRICT`)
	for i, a := range awards {
		_, err := db.Exec("INSERT INTO expected_rewards VALUES('close-1',?,?,?,?,?)", position(i), a.Event, a.Order, a.Member, a.Points)
		must(t, err)
	}
	dsn := url.URL{Scheme: "file", Path: path, RawQuery: "mode=ro&_query_only=1"}
	reader, err := sql.Open("sqlite3", dsn.String())
	must(t, err)
	reader.SetMaxOpenConns(1)
	t.Cleanup(func() { must(t, reader.Close()) })
	expect(t, reader, 1, "PRAGMA query_only")
	return reader
}

func sendPlanned(t *testing.T, q rewardQueue, id string, a award) *jetstream.PubAck {
	t.Helper()
	data, err := json.Marshal(a)
	must(t, err)
	ack, err := q.js.Publish(t.Context(), subject, data, jetstream.WithMsgID(id))
	must(t, err)
	if ack.Stream != streamName || ack.Sequence == 0 {
		t.Fatal("missing stream receipt")
	}
	return ack
}

func checkPlan(t *testing.T, payments, reader *sql.DB, q rewardQueue, m rewardManifest, want ...orderCoverage) *coverageReport {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	report, err := auditManifest(ctx, payments, reader, q.js, m)
	must(t, err)
	if !reflect.DeepEqual(report.Orders, want) {
		t.Fatalf("got %+v, want %+v", report.Orders, want)
	}
	return report
}

func TestRewardManifestHiddenGap(t *testing.T) {
	a, b, c := award{"E1", "A", 41, 100}, award{"E2", "B", 42, 100}, award{"E3", "C", 43, 100}
	payments := paymentPlan(t, a, b, c)
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 3, rewardWindow{provisioned(t, q), 1, 3}}

	first := sendPlanned(t, q, "pub-1", a)
	collision := sendPlanned(t, q, "pub-1", b)
	if first.Duplicate || first.Sequence != 1 || !collision.Duplicate || collision.Sequence != first.Sequence {
		t.Fatal("expected B to receive A's original stream sequence")
	}
	// No attempt at all for C. Two out-of-plan orders hide both gaps in counts and totals.
	sendPlanned(t, q, "pub-x", award{"EX", "X", 51, 100})
	sendPlanned(t, q, "pub-y", award{"EY", "Y", 52, 100})
	for seq := uint64(1); seq <= 3; seq++ {
		q.apply(t, db, seq, 1, credited)
	}
	q.check(t, 0, 0)
	expect(t, payments, 300, "SELECT sum(points) FROM expected_rewards")
	expect(t, reader, 300, "SELECT sum(points) FROM awards")
	expect(t, reader, 3, "SELECT count(*) FROM awards")
	prior := auditStates(t, reader, q, m.Window, matchedReward, matchedReward, matchedReward)
	good := orderCoverage{"A", exactPublication, matchedReward, []uint64{1}}
	missingB := orderCoverage{"B", absentPublication, missingReward, nil}
	missingC := orderCoverage{"C", absentPublication, missingReward, nil}
	report := checkPlan(t, payments, reader, q, m, good, missingB, missingC)
	if !slices.Equal(report.Unexpected, []uint64{2, 3}) || !reflect.DeepEqual(report.Publications, prior) {
		t.Fatal(report)
	}
	expect(t, reader, 0, "SELECT count(*) FROM awards WHERE order_id IN ('B','C')")
	expect(t, reader, 2, "SELECT count(*) FROM awards WHERE order_id IN ('X','Y')")
	if report.Publications[1].OrderID != "X" || report.Publications[2].OrderID != "Y" {
		t.Fatal(report.Publications)
	}
	expect(t, reader, 300, "SELECT sum(points) FROM balances")
	q.check(t, 0, 0)
	t.Log("expected=3/300 actual=3/300 MATCHED=3 pending=0 B duplicate=true seq=1; absent=B,C unexpected=X,Y")

	// A separately authorized correction for B only. Retry the same publication
	// and then send a new publication of the same event. Neither adds credit twice.
	fix := sendPlanned(t, q, "pub-b-fix", b)
	again := sendPlanned(t, q, "pub-b-fix", b)
	if fix.Duplicate || fix.Sequence != 4 || !again.Duplicate || again.Sequence != fix.Sequence {
		t.Fatal(fix, again)
	}
	expanded := m
	expanded.Window.Last = 4
	checkPlan(t, payments, reader, q, expanded, good, orderCoverage{"B", exactPublication, missingReward, []uint64{4}}, missingC)
	q.check(t, 0, 1)
	q.apply(t, db, 4, 1, credited)
	replayed := sendPlanned(t, q, "another-pub", b)
	if replayed.Duplicate || replayed.Sequence != 5 {
		t.Fatal(replayed)
	}
	q.apply(t, db, 5, 1, replay)
	checkPlan(t, payments, reader, q, m, good, orderCoverage{"B", absentPublication, matchedReward, nil}, missingC)
	expanded.Window.Last = 5
	checkPlan(t, payments, reader, q, expanded, good, orderCoverage{"B", exactPublication, matchedReward, []uint64{4, 5}}, missingC)
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=42")
	expect(t, reader, 0, "SELECT count(*) FROM balances WHERE member_id=43")
	expect(t, reader, 400, "SELECT sum(points) FROM balances")
	q.check(t, 0, 0)
	expect(t, reader, 2, "SELECT count(*) FROM awards WHERE order_id IN ('X','Y')")
	t.Log("B seq=4 in flight EXACT/NO_POSTING; after separate repair old=NOT_IN_RANGE/MATCHED new=EXACT/MATCHED B=100 C=0 rows")
}

func TestRewardManifestTerms(t *testing.T) {
	payments := paymentPlan(t, award{"E1", "A", 41, 100}, award{"E2", "B", 42, 100}, award{"E3", "C", 43, 100},
		award{"E4", "D", 44, 100}, award{"E5", "E", 45, 100})
	db, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 5, rewardWindow{provisioned(t, q), 1, 4}}
	for i, a := range []award{
		{"other", "A", 41, 100}, // legitimate alias
		{"E2", "B", 99, 100},    // wrong recipient
		{"E3", "C", 43, 10},     // wrong amount
		{"E5", "D", 44, 100},    // ID reserved for E, even though D's terms match
	} {
		sendPlanned(t, q, a.Event, a)
		q.apply(t, db, uint64(i+1), 1, credited)
	}
	auditStates(t, reader, q, m.Window, matchedReward, matchedReward, matchedReward, matchedReward)
	want := []orderCoverage{
		{"A", aliasPublication, unboundReplay, []uint64{1}},
		{"B", wrongPublication, eventConflict, []uint64{2}},
		{"C", wrongPublication, eventConflict, []uint64{3}},
		{"D", wrongPublication, unboundReplay, []uint64{4}},
		{"E", wrongPublication, eventConflict, []uint64{4}},
	}
	report := checkPlan(t, payments, reader, q, m, want...)
	if len(report.Unexpected) != 0 {
		t.Fatal(report.Unexpected)
	}
	// A later correct-looking version cannot erase the previous conflicting one.
	sendPlanned(t, q, "correct-d", award{"E4", "D", 44, 100})
	m.Window.Last = 5
	want[3].Sequences = append(want[3].Sequences, 5)
	checkPlan(t, payments, reader, q, m, want...)
	q.check(t, 0, 1)
	expect(t, reader, 4, "SELECT count(*) FROM awards")
	expect(t, reader, 100, "SELECT points FROM balances WHERE member_id=99")
	expect(t, reader, 0, "SELECT count(*) FROM review")
	t.Log("alias=A disputed=B,C,D,E; expected event borrowed by D marks both orders; later exact copy cannot clear it")
}

func TestRewardManifestIncomplete(t *testing.T) {
	a, b := award{"E1", "A", 41, 100}, award{"E2", "B", 42, 100}
	payments := paymentPlan(t, a, b)
	_, reader := auditDB(t)
	q := newQueue(t, 2)
	m := rewardManifest{"close-1", 2, rewardWindow{provisioned(t, q), 1, 2}}
	sendPlanned(t, q, "pub-a", a)
	sendPlanned(t, q, "pub-b", b)
	reject := func(source *sql.DB, in rewardManifest) {
		t.Helper()
		if report, err := auditManifest(t.Context(), source, reader, q.js, in); err == nil || report != nil {
			t.Fatal("partial report", report, err)
		}
	}
	for _, count := range []int{0, 1, 3, 101} {
		bad := m
		bad.Count = count
		reject(payments, bad)
	}
	// Count is correct, but row two was lost and a third was substituted.
	reject(exportPlan(t, func(i int) int { return 1 + 2*i }, a, b), m)
	reject(paymentPlan(t, a, award{"E1", "B", 42, 100}), m)
	reject(paymentPlan(t, a, award{"E2", "A", 42, 100}), m)
	reject(paymentPlan(t, a, award{"E2", "B", 42, 0}), m)
	bad := m
	bad.ID = "other-close"
	reject(payments, bad)
	bad = m
	bad.Window.Last = q.publish(t, ambiguous)
	reject(payments, bad)
	stream, err := q.js.Stream(t.Context(), streamName)
	must(t, err)
	must(t, stream.DeleteMsg(t.Context(), 2))
	reject(payments, m)
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	t.Log("bad counts, gap 1/3, repeated event/order, invalid points, wrong batch, ambiguous input and stream deletion: no partial report")
}
