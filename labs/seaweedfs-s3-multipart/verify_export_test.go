package multipart

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
)

// Inject a lost reply only after a real Complete request returned HTTP 200.
// The SDK has retries disabled in the fixture. The subsequent GET decides whether
// we can serve the frozen export, even if the response to Complete is unavailable.
type loseReply struct {
	next  s3.HTTPClient
	drops int
}

var errReplyLost = errors.New("test lost the completion reply")

func (d *loseReply) Do(req *http.Request) (*http.Response, error) {
	resp, err := d.next.Do(req)
	if err != nil || req.Method != http.MethodPost || req.URL.Query().Get("uploadId") == "" || resp.StatusCode != http.StatusOK {
		return resp, err
	}
	defer resp.Body.Close()
	if _, err = io.Copy(io.Discard, resp.Body); err != nil {
		return nil, err
	}
	d.drops++
	return nil, errReplyLost
}

// Inject a transport fault into a real GET response.
type incompleteGet struct {
	next       s3.HTTPClient
	hideLength bool
	hits       int
}

func (s *incompleteGet) Do(req *http.Request) (*http.Response, error) {
	resp, err := s.next.Do(req)
	if err == nil && req.Method == http.MethodGet && resp.StatusCode == http.StatusOK {
		s.hits++
		if s.hideLength {
			resp.ContentLength = -1
			resp.Header.Del("Content-Length")
		} else {
			resp.Body = struct {
				io.Reader
				io.Closer
			}{io.LimitReader(resp.Body, 1024), resp.Body}
		}
	}
	return resp, err
}

func TestExportCompletionUnknown(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 45*time.Second)
	defer cancel()
	sdk := startSeaweed(t, ctx)
	dir := t.TempDir()

	// Two dispatches have different tracking IDs. Swapping the amounts leaves
	// the length, row count and grand total unchanged.
	data := append(make([]byte, 0, 5500015), "tracking,cents\n000001,120\n000002,090\n"...)
	for i := 3; i <= 500000; i++ {
		data = fmt.Appendf(data, "%06d,001\n", i)
	}
	if len(data) != 5500015 {
		t.Fatalf("unexpected CSV size: %d", len(data))
	}
	job := Export{Bucket: bucketName, Key: "exports/day-7/attempt-3.csv", Job: "day-7", Attempt: "3",
		Size: int64(len(data)), Digest: sha256.Sum256(data)}
	stage := func(e Export) *s3.CompleteMultipartUploadInput {
		t.Helper()
		id, err := e.Begin(ctx, sdk)
		if err != nil {
			t.Fatal(err)
		}
		parts := []types.CompletedPart{
			uploadPart(t, ctx, sdk, e.Key, id, 1, data[:partSize]),
			uploadPart(t, ctx, sdk, e.Key, id, 2, data[partSize:]),
		}
		return &s3.CompleteMultipartUploadInput{Bucket: aws.String(e.Bucket), Key: aws.String(e.Key),
			UploadId: aws.String(id), MultipartUpload: &types.CompletedMultipartUpload{Parts: parts}}
	}
	reject := func(e Export, cause error) {
		t.Helper()
		f, err := e.OpenVerified(ctx, sdk, dir)
		if f != nil {
			_ = f.Close()
			t.Fatal("unexpected delivery")
		}
		if !errors.Is(err, cause) {
			t.Fatalf("want %v, got %v", cause, err)
		}
	}
	pending := stage(job)
	f, err := job.OpenVerified(ctx, sdk, dir)
	if f != nil {
		_ = f.Close()
		t.Fatal("staged parts became visible early")
	}
	requireNotFound(t, err, "GET before completion")
	parts, err := sdk.ListParts(ctx, &s3.ListPartsInput{Bucket: pending.Bucket, Key: pending.Key, UploadId: pending.UploadId})
	if err != nil || len(parts.Parts) != 2 {
		t.Fatalf("staged parts missing: %v", err)
	}
	t.Log("before Complete: GET 404, both parts still staged, no delivery")

	lost := &loseReply{}
	_, err = sdk.CompleteMultipartUpload(ctx, pending, func(o *s3.Options) {
		lost.next = o.HTTPClient
		o.HTTPClient = lost
	})
	if !errors.Is(err, errReplyLost) || lost.drops != 1 {
		t.Fatalf("lost replies=%d err=%v", lost.drops, err)
	}
	uploads, err := sdk.ListMultipartUploads(ctx, &s3.ListMultipartUploadsInput{Bucket: pending.Bucket})
	if err != nil || len(uploads.Uploads) != 0 {
		t.Fatalf("unexpected outstanding upload: %v", err)
	}

	_, err = sdk.ListParts(ctx, &s3.ListPartsInput{Bucket: pending.Bucket, Key: pending.Key, UploadId: pending.UploadId})
	requireNotFound(t, err, "ListParts after completion")
	var missing interface{ ErrorCode() string }
	if !errors.As(err, &missing) || missing.ErrorCode() != "NoSuchUpload" {
		t.Fatalf("unexpected ListParts error: %v", err)
	}
	t.Log("after Complete: ListParts returned NoSuchUpload even though the object exists")

	for _, hideLength := range []bool{false, true} {
		opts := sdk.Options()
		fault := &incompleteGet{next: opts.HTTPClient, hideLength: hideLength}
		opts.HTTPClient = fault
		f, err = job.OpenVerified(ctx, s3.New(opts), dir)
		if f != nil {
			_ = f.Close()
			t.Fatal("served incomplete GET")
		}
		if fault.hits != 1 || err == nil || errors.Is(err, ErrConflict) {
			t.Fatalf("expected unresolved GET, hide length=%t hits=%d err=%v", hideLength, fault.hits, err)
		}
	}
	t.Log("GET cut at 1024 bytes or missing length: no handle, retry by reading the same key")

	wrong := job
	wrong.Job = "day-8"
	reject(wrong, ErrConflict)
	wrong = job
	wrong.Attempt = "4"
	reject(wrong, ErrConflict)
	wrong = job
	wrong.Digest[0] ^= 1
	reject(wrong, ErrConflict)
	wrong = job
	wrong.Size++
	reject(wrong, ErrConflict)
	t.Log("same bytes, wrong job or attempt rejected; wrong length rejected")

	// Concurrent recovery reads never initiate a second upload or mark the job published.
	var wg sync.WaitGroup
	for range 2 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			stream, err := job.OpenVerified(ctx, sdk, dir)
			if err != nil {
				t.Error(err)
				return
			}
			defer stream.Close()
			verifyDelivery(t, stream, data)
		}()
	}
	wg.Wait()
	t.Logf("lost one real Complete response, verified twice: 500000 rows, %d bytes, %x", job.Size, job.Digest)

	ready, err := job.OpenVerified(ctx, sdk, dir)
	if err != nil {
		t.Fatal(err)
	}
	defer ready.Close()
	// Negative control: an out-of-contract writer replaces the key AFTER
	// verification, preserving even the task metadata.
	swapped := bytes.Replace(data, []byte("000001,120\n000002,090"), []byte("000001,090\n000002,120"), 1)
	if len(data) != len(swapped) || bytes.Equal(data, swapped) {
		t.Fatal("invalid control")
	}
	_, err = sdk.PutObject(ctx, &s3.PutObjectInput{
		Bucket: pending.Bucket, Key: pending.Key, Body: bytes.NewReader(swapped),
		Metadata:    map[string]string{"export-job": job.Job, "export-attempt": job.Attempt},
		ContentType: aws.String("text/csv"),
	})
	if err != nil {
		t.Fatal(err)
	}
	head, err := sdk.HeadObject(ctx, &s3.HeadObjectInput{Bucket: pending.Bucket, Key: pending.Key})
	if err != nil || aws.ToInt64(head.ContentLength) != job.Size ||
		head.Metadata["export-job"] != job.Job || head.Metadata["export-attempt"] != job.Attempt {
		t.Fatalf("expected same job, attempt and length after replacement: %v", err)
	}
	reject(job, ErrConflict)
	verifyDelivery(t, ready, data)
	t.Log("same job, attempt, length and total 500208 cents: swapped 120 and 90 rejected; open handle still served original")
	entries, err := os.ReadDir(dir)
	if err != nil || len(entries) != 0 {
		t.Fatalf("unexpected staging files: %v", err)
	}
}

func verifyDelivery(t *testing.T, stream io.Reader, want []byte) {
	t.Helper()
	got, err := io.ReadAll(stream)
	if err != nil || !bytes.Equal(got, want) {
		t.Errorf("wrong delivery: %d bytes err=%v", len(got), err)
	}
}
