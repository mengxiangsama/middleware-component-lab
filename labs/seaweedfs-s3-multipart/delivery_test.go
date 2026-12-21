//go:build exportgate

package multipart

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
	_ "github.com/mattn/go-sqlite3"
)

//go:embed delivery.sql
var deliverySchema string

// Keep the real request and body. Pause only the caller reading the first bytes.
type pausedGet struct {
	next    s3.HTTPClient
	arrived chan struct{}
	resume  chan struct{}
}
type pausedBody struct {
	io.ReadCloser
	once sync.Once
	wait func()
}

func (b *pausedBody) Read(p []byte) (int, error) {
	n, err := b.ReadCloser.Read(p)
	if n > 0 {
		b.once.Do(b.wait)
	}
	return n, err
}
func (p *pausedGet) Do(r *http.Request) (*http.Response, error) {
	resp, err := p.next.Do(r)
	if err == nil && r.Method == http.MethodGet && resp.StatusCode == http.StatusOK {
		resp.Body = &pausedBody{ReadCloser: resp.Body, wait: func() {
			select {
			case p.arrived <- struct{}{}:
			case <-r.Context().Done():
				return
			}
			select {
			case <-p.resume:
			case <-r.Context().Done():
			}
		}}
	}
	return resp, err
}

type outcome struct {
	won    bool
	stream io.ReadCloser
	err    error
}

// Every participant must reach a real GET before the other connection changes SQLite.
func interleave(t *testing.T, ctx context.Context, g Gate, n int, work func(Gate) outcome, during func()) []outcome {
	t.Helper()
	opts := g.S3.Options()
	p := &pausedGet{next: opts.HTTPClient, arrived: make(chan struct{}, n), resume: make(chan struct{})}
	opts.HTTPClient = p
	g.S3 = s3.New(opts)
	done := make(chan outcome, n)
	var release sync.Once
	resume := func() { release.Do(func() { close(p.resume) }) }
	defer resume()
	for range n {
		go func() { done <- work(g) }()
	}
	for range n {
		select {
		case <-p.arrived:
		case early := <-done:
			t.Fatalf("request ended before real GET: %v", early.err)
		case <-ctx.Done():
			t.Fatal(ctx.Err())
		}
	}
	during()
	resume()
	results := make([]outcome, 0, n)
	for range n {
		select {
		case result := <-done:
			results = append(results, result)
		case <-ctx.Done():
			t.Fatal(ctx.Err())
		}
	}
	return results
}

func TestPrivateExportGate(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 65*time.Second)
	defer cancel()
	sdk := startSeaweed(t, ctx)
	dir := t.TempDir()
	path := filepath.Join(t.TempDir(), "access.db")
	dsn := (&url.URL{Scheme: "file", Path: path, RawQuery: "_foreign_keys=on&_busy_timeout=3000"}).String()
	connect := func() *sql.DB {
		db, err := sql.Open("sqlite3", dsn)
		if err != nil {
			t.Fatal(err)
		}
		db.SetMaxOpenConns(2)
		t.Cleanup(func() { _ = db.Close() })
		return db
	}
	writer, admin := connect(), connect()
	if _, err := writer.ExecContext(ctx, deliverySchema); err != nil {
		t.Fatal(err)
	}
	var version string
	if err := admin.QueryRowContext(ctx, "SELECT sqlite_version()").Scan(&version); err != nil {
		t.Fatal(err)
	}
	t.Logf("SQLite %s, two pools on the same private file", version)

	g := Gate{DB: writer, S3: sdk, Dir: dir}
	owner := Scope{"tenant-1", "account-1", "store-1"}
	others := []Scope{{"tenant-2", owner.Actor, owner.Shop}, {owner.Tenant, "account-2", owner.Shop}, {owner.Tenant, owner.Actor, "store-2"}}
	for _, s := range append(others, owner) {
		if _, err := admin.ExecContext(ctx, "INSERT INTO shop_access VALUES(?,?,?,1,1)", s.Tenant, s.Actor, s.Shop); err != nil {
			t.Fatal(err)
		}
	}
	change := func(epoch int, enabled bool) {
		ok, err := (Gate{DB: admin}).SetActive(ctx, owner, int64(epoch), enabled)
		if err != nil || !ok {
			t.Fatalf("grant update epoch=%d: %v", epoch, err)
		}
	}
	csv := append(make([]byte, 0, 5500015), "tracking,cents\n"...)
	for i := 1; i <= 500000; i++ {
		csv = fmt.Appendf(csv, "%06d,105\n", i)
	}
	digest := sha256.Sum256(csv)
	register := func(job string, epoch int64) error {
		return g.Register(ctx, owner, epoch, job, bucketName, int64(len(csv)), digest)
	}
	upload := func(job string, attempt int64) Export {
		t.Helper()
		e, err := g.Pending(ctx, owner, job, attempt)
		if err != nil {
			t.Fatal(err)
		}
		id, err := e.Begin(ctx, sdk)
		if err != nil {
			t.Fatal(err)
		}
		parts := []types.CompletedPart{uploadPart(t, ctx, sdk, e.Key, id, 1, csv[:partSize]), uploadPart(t, ctx, sdk, e.Key, id, 2, csv[partSize:])}
		_, err = sdk.CompleteMultipartUpload(ctx, &s3.CompleteMultipartUploadInput{
			Bucket: aws.String(e.Bucket), Key: aws.String(e.Key), UploadId: aws.String(id),
			MultipartUpload: &types.CompletedMultipartUpload{Parts: parts}})
		if err != nil {
			t.Fatal(err)
		}
		return e
	}
	check := func(job string, attempt, epoch, published int) {
		t.Helper()
		var count int
		err := admin.QueryRowContext(ctx, `SELECT count(*) FROM export_task
            WHERE job=? AND attempt=? AND epoch=? AND published=?`, job, attempt, epoch, published).Scan(&count)
		if err != nil || count != 1 {
			t.Fatalf("wrong task state: %s %d %d %d %v", job, attempt, epoch, published, err)
		}
	}
	denied := func(s Scope, job string) {
		t.Helper()
		f, err := g.OpenForDelivery(ctx, s, job)
		if f != nil {
			_ = f.Close()
			t.Fatal("unexpected handle")
		}
		if !errors.Is(err, ErrUnavailable) {
			t.Fatalf("expected unavailable: %v", err)
		}
	}
	publish := func(job string, attempt int64) func(Gate) outcome {
		return func(copy Gate) outcome {
			won, err := copy.Publish(ctx, owner, job, attempt)
			return outcome{won: won, err: err}
		}
	}
	for _, job := range []string{"late", "report"} {
		if err := register(job, 1); err != nil {
			t.Fatal(err)
		}
		upload(job, 1)
		denied(owner, job)
	}
	late := interleave(t, ctx, g, 1, publish("report", 1), func() {
		if ok, err := g.Supersede(ctx, owner, "report", 1); err != nil || !ok {
			t.Fatalf("advance: %v", err)
		}
		if ok, err := g.Supersede(ctx, owner, "report", 1); err != nil || ok {
			t.Fatalf("duplicate advance: %v", err)
		}
	})[0]
	if late.won || !errors.Is(late.err, ErrUnavailable) {
		t.Fatalf("late attempt: %v", late.err)
	}
	check("report", 2, 1, 0)
	e := upload("report", 2)
	winners := 0
	for _, r := range interleave(t, ctx, g, 2, publish("report", 2), func() {}) {
		if r.err != nil {
			t.Fatal(r.err)
		}
		if r.won {
			winners++
		}
	}
	if winners != 1 {
		t.Fatalf("publish winners %d", winners)
	}
	check("report", 2, 1, 1)
	g.DB = connect()
	if won, err := g.Publish(ctx, owner, "report", 2); won || err != nil {
		t.Fatalf("replay: %v", err)
	}
	if ok, err := g.Supersede(ctx, owner, "report", 2); ok || err != nil {
		t.Fatalf("advanced published task: %v", err)
	}
	if err := register("report", 1); err != nil {
		t.Fatal(err)
	}
	check("report", 2, 1, 1)
	otherDigest := digest
	otherDigest[0] ^= 1
	if err := g.Register(ctx, owner, 1, "report", bucketName, int64(len(csv)), otherDigest); !errors.Is(err, ErrUnavailable) {
		t.Fatalf("digest conflict: %v", err)
	}
	for _, other := range others {
		if err := g.Register(ctx, other, 1, "report", bucketName, int64(len(csv)), digest); !errors.Is(err, ErrUnavailable) {
			t.Fatalf("scope conflict: %v", err)
		}
		denied(other, "report")
	}
	t.Log("old attempt lost, two publishers verified attempt 2, one state change, replay on fresh pool unchanged, 3 wrong scopes denied")

	// No presigned URL is issued. A direct unsigned read must also fail.
	hc := &http.Client{Transport: &http.Transport{}, Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	defer hc.CloseIdleConnections()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, *sdk.Options().BaseEndpoint+"/"+e.Bucket+"/"+e.Key, nil)
	if err != nil {
		t.Fatal(err)
	}
	resp, err := hc.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("anonymous status %d", resp.StatusCode)
	}
	opened, err := g.OpenForDelivery(ctx, owner, "report")
	if err != nil {
		t.Fatal(err)
	}
	defer opened.Close()

	// Both jobs started in epoch 1. Let a pending publisher and a reader be
	// inside their GETs when the admin commits revoke and regrant.
	delivery := func(copy Gate) outcome {
		f, err := copy.OpenForDelivery(ctx, owner, "report")
		return outcome{stream: f, err: err}
	}
	isolated := g
	isolated.DB = connect()
	fault := interleave(t, ctx, isolated, 1, delivery, func() {
		if err := isolated.DB.Close(); err != nil {
			t.Fatal(err)
		}
	})[0]
	if fault.stream != nil || fault.err == nil || errors.Is(fault.err, ErrUnavailable) || errors.Is(fault.err, ErrConflict) {
		t.Fatalf("expected database failure and no handle: %v", fault.err)
	}
	t.Log("duplicate registration preserved attempt 2, digest conflict denied, database closed during GET: no delivery")

	reader := interleave(t, ctx, g, 1, delivery, func() {
		pub := interleave(t, ctx, g, 1, publish("late", 1), func() {
			change(1, false)
			denied(owner, "report")
			change(2, true)
		})[0]
		if pub.won || !errors.Is(pub.err, ErrUnavailable) {
			t.Fatalf("stale publication: %v", pub.err)
		}
	})[0]
	if reader.stream != nil || !errors.Is(reader.err, ErrUnavailable) {
		t.Fatalf("stale download: %v", reader.err)
	}
	check("late", 1, 1, 0)
	check("report", 2, 1, 1)
	denied(owner, "report")
	if !errors.Is(register("delayed", 1), ErrUnavailable) {
		t.Fatal("accepted stale generation")
	}
	if ok, err := (Gate{DB: admin}).SetActive(ctx, owner, 1, false); err != nil || ok {
		t.Fatalf("stale revoke: %v", err)
	}
	if !errors.Is(register("report", 1), ErrUnavailable) || !errors.Is(register("report", 3), ErrUnavailable) {
		t.Fatal("overwrote old task")
	}
	verifyDelivery(t, opened, csv)
	t.Log("anonymous GET 403, revoke 1->2 and regrant 2->3 during GET blocked publication and delivery; old handle remains readable")

	if err = register("fresh", 3); err != nil {
		t.Fatal(err)
	}
	fresh := upload("fresh", 1)
	if won, err := g.Publish(ctx, owner, "fresh", 1); !won || err != nil {
		t.Fatalf("new publication: %v", err)
	}
	check("fresh", 1, 3, 1)
	f, err := g.OpenForDelivery(ctx, owner, "fresh")
	if err != nil {
		t.Fatal(err)
	}
	verifyDelivery(t, f, csv)
	_ = f.Close()
	// A durable publication is never used as a substitute for verifying the object.
	changedCSV := append([]byte(nil), csv...)
	changedCSV[len(changedCSV)-2] = '6'
	if _, err := sdk.PutObject(ctx, &s3.PutObjectInput{
		Bucket: aws.String(fresh.Bucket), Key: aws.String(fresh.Key), Body: bytes.NewReader(changedCSV),
		Metadata:    map[string]string{"export-job": fresh.Job, "export-attempt": fresh.Attempt},
		ContentType: aws.String("text/csv"),
	}); err != nil {
		t.Fatal(err)
	}
	again, err := g.OpenForDelivery(ctx, owner, "fresh")
	if again != nil || !errors.Is(err, ErrConflict) {
		t.Fatalf("expected content conflict: %v", err)
	}
	check("fresh", 1, 3, 1)
	t.Log("published key replaced with same-length wrong content: refused, original publication preserved")
	denied(owner, "report")
	entries, err := os.ReadDir(dir)
	if err != nil || len(entries) != 0 {
		t.Fatalf("unexpected staging files: %v", err)
	}
	t.Logf("fresh job at epoch 3 delivered %d bytes; original job still denied", len(csv))
}
