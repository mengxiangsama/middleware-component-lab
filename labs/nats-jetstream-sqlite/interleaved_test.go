package main

import (
	"context"
	"maps"
	"reflect"
	"testing"
	"time"
)

func TestInterleavedRewards(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	q := newQueue(t, 2)
	db, reader := auditDB(t)
	a, b, c := award{"E1", "A", 42, 100}, award{"E2", "B", 43, 50}, award{"E3", "C", 42, 25}
	missing := award{"E4", "D", 44, 50}
	plan := paymentPlan(t, a, c, missing)
	m := rewardManifest{"close-1", 3, rewardWindow{provisioned(t, q), 1, 3}}
	list := map[uint64]releaseEntry{1: {"close-1", "p1", a}, 2: {"close-2", "p1", b}, 3: {"close-1", "p2", c}}
	for n := uint64(1); n <= 3; n++ {
		e := list[n]
		ack, err := publishClosedReward(ctx, q.js, e.Batch, e.Number, e.Award)
		must(t, err)
		if ack.Sequence != n || ack.Duplicate {
			t.Fatal(ack)
		}
	}
	if _, err := requireBatch.auditManifest(ctx, plan, reader, q.js, m); err == nil {
		t.Fatal("single-batch mode accepted mixed range")
	}
	check := func(status string) {
		t.Helper()
		report, err := auditInterleaved(ctx, plan, reader, q.js, m, list)
		must(t, err)
		want := []orderCoverage{{"A", exactPublication, status, []uint64{1}}, {"C", exactPublication, status, []uint64{3}}, {"D", absentPublication, missingReward, nil}}
		if !reflect.DeepEqual(report.Orders, want) || len(report.Unexpected) != 0 || len(report.Publications) != 2 {
			t.Fatal(report)
		}
	}
	reject := func(entries map[uint64]releaseEntry) {
		t.Helper()
		if result, err := auditInterleaved(ctx, plan, reader, q.js, m, entries); err == nil || result != nil {
			t.Fatal("untrusted coverage", result, err)
		}
	}
	check(missingReward)
	for _, edit := range []releaseEntry{{"close-1", "p3", b}, {"close-2", "p9", b}, {"close-2", "p1", missing}} {
		bad := maps.Clone(list)
		bad[2] = edit
		reject(bad)
	}
	bad := maps.Clone(list)
	delete(bad, 2)
	reject(bad)
	q.check(t, 0, 3)
	expect(t, reader, 0, "SELECT count(*) FROM awards")
	t.Log("before: A=1 C=3 D=NOT_IN_RANGE pending=3 awards=0")
	for seq := uint64(1); seq <= 3; seq++ {
		q.apply(t, db, seq, 1, credited)
	}
	check(matchedReward)
	check(matchedReward)
	expect(t, reader, 125, "SELECT points FROM balances WHERE member_id=42")
	expect(t, reader, 3, "SELECT count(*) FROM awards")
	t.Log("after: A+C=125 D=NO_POSTING global awards=3")
	ack, err := publishClosedReward(ctx, q.js, "close-2", "p2", missing)
	must(t, err)
	if ack.Sequence != 4 {
		t.Fatal(ack)
	}
	m.Window.Last = 4
	list[4] = releaseEntry{"close-2", "p2", missing}
	reject(list)
	q.check(t, 0, 1)
	t.Log("foreign D rejected, pending=1")
}
