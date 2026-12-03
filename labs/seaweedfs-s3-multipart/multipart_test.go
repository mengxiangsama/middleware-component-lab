package multipart

import (
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"io"
	"net/http"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
)

const partSize = 5 * 1024 * 1024

func TestShipmentBundleMultipartLifecycle(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 40*time.Second)
	defer cancel()
	sdk := startSeaweed(t, ctx)
	first := bytes.Repeat([]byte{'a'}, partSize)
	last := bytes.Repeat([]byte{'z'}, 1024)
	const finished = "shipment-reconciliation-complete.bin"
	const interrupted = "shipment-reconciliation-interrupted.bin"

	completeBundle(t, ctx, sdk, finished, first, last)
	abortBundle(t, ctx, sdk, interrupted, first)

	objects, err := sdk.ListObjectsV2(ctx, &s3.ListObjectsV2Input{Bucket: aws.String(bucketName)})
	if err != nil {
		t.Fatalf("list objects: %v", err)
	}
	if len(objects.Contents) != 1 || aws.ToString(objects.Contents[0].Key) != finished {
		t.Fatalf("expected only the completed object, got %v", objects.Contents)
	}
	open, err := sdk.ListMultipartUploads(ctx, &s3.ListMultipartUploadsInput{Bucket: aws.String(bucketName)})
	if err != nil || len(open.Uploads) != 0 {
		t.Fatalf("expected no incomplete uploads after complete and abort: result=%v err=%v", open, err)
	}
	t.Log("ListObjectsV2 returned only the completed bundle; ListMultipartUploads returned zero uploads")
}

func completeBundle(t *testing.T, ctx context.Context, sdk *s3.Client, key string, first, last []byte) {
	t.Helper()
	id := initiate(t, ctx, sdk, key)
	parts := []types.CompletedPart{
		uploadPart(t, ctx, sdk, key, id, 1, first),
		uploadPart(t, ctx, sdk, key, id, 2, last),
	}
	_, err := sdk.CompleteMultipartUpload(ctx, &s3.CompleteMultipartUploadInput{
		Bucket: aws.String(bucketName), Key: aws.String(key), UploadId: aws.String(id),
		MultipartUpload: &types.CompletedMultipartUpload{Parts: parts},
	})
	if err != nil {
		t.Fatalf("complete multipart upload: %v", err)
	}

	object, err := sdk.GetObject(ctx, &s3.GetObjectInput{Bucket: aws.String(bucketName), Key: aws.String(key)})
	if err != nil {
		t.Fatalf("download completed object: %v", err)
	}
	defer object.Body.Close()
	actual := sha256.New()
	length, err := io.Copy(actual, object.Body)
	if err != nil {
		t.Fatalf("hash downloaded object: %v", err)
	}
	expected := sha256.New()
	_, _ = expected.Write(first)
	_, _ = expected.Write(last)
	wantLength := int64(len(first) + len(last))
	if length != wantLength || length != aws.ToInt64(object.ContentLength) || !bytes.Equal(actual.Sum(nil), expected.Sum(nil)) {
		t.Fatalf("object verification failed: bytes=%d content-length=%d SHA-256=%x", length, aws.ToInt64(object.ContentLength), actual.Sum(nil))
	}
	t.Logf("Completed parts of %d and %d bytes; downloaded %d bytes with SHA-256 %x", len(first), len(last), length, actual.Sum(nil))
}

func abortBundle(t *testing.T, ctx context.Context, sdk *s3.Client, key string, first []byte) {
	t.Helper()
	id := initiate(t, ctx, sdk, key)
	_ = uploadPart(t, ctx, sdk, key, id, 1, first)
	partsRequest := &s3.ListPartsInput{Bucket: aws.String(bucketName), Key: aws.String(key), UploadId: aws.String(id)}
	parts, err := sdk.ListParts(ctx, partsRequest)
	if err != nil || len(parts.Parts) != 1 || aws.ToInt32(parts.Parts[0].PartNumber) != 1 ||
		aws.ToInt64(parts.Parts[0].Size) != int64(len(first)) {
		t.Fatalf("expected the uploaded first part: result=%v err=%v", parts, err)
	}

	head := &s3.HeadObjectInput{Bucket: aws.String(bucketName), Key: aws.String(key)}
	_, err = sdk.HeadObject(ctx, head)
	requireNotFound(t, err, "HEAD before abort")
	_, err = sdk.AbortMultipartUpload(ctx, &s3.AbortMultipartUploadInput{
		Bucket: aws.String(bucketName), Key: aws.String(key), UploadId: aws.String(id),
	})
	if err != nil {
		t.Fatalf("abort interrupted upload: %v", err)
	}
	_, err = sdk.HeadObject(ctx, head)
	requireNotFound(t, err, "HEAD after abort")
	_, err = sdk.ListParts(ctx, partsRequest)
	requireNotFound(t, err, "ListParts after abort")
	var apiError interface{ ErrorCode() string }
	if !errors.As(err, &apiError) || apiError.ErrorCode() != "NoSuchUpload" {
		t.Fatalf("expected NoSuchUpload after abort, got %v", err)
	}
	t.Log("Interrupted upload had one staged part; abort removed the upload and HEAD returned 404 both before and after")
}

func initiate(t *testing.T, ctx context.Context, sdk *s3.Client, key string) string {
	t.Helper()
	response, err := sdk.CreateMultipartUpload(ctx, &s3.CreateMultipartUploadInput{
		Bucket: aws.String(bucketName), Key: aws.String(key), ContentType: aws.String("application/octet-stream"),
	})
	if err != nil || aws.ToString(response.UploadId) == "" {
		t.Fatalf("initiate multipart upload: result=%v err=%v", response, err)
	}
	return aws.ToString(response.UploadId)
}

func uploadPart(t *testing.T, ctx context.Context, sdk *s3.Client, key, id string, part int32, body []byte) types.CompletedPart {
	t.Helper()
	response, err := sdk.UploadPart(ctx, &s3.UploadPartInput{
		Bucket: aws.String(bucketName), Key: aws.String(key), UploadId: aws.String(id),
		PartNumber: aws.Int32(part), Body: bytes.NewReader(body), ContentLength: aws.Int64(int64(len(body))),
	})
	if err != nil || aws.ToString(response.ETag) == "" {
		t.Fatalf("upload part %d: result=%v err=%v", part, response, err)
	}
	return types.CompletedPart{PartNumber: aws.Int32(part), ETag: response.ETag}
}

func requireNotFound(t *testing.T, err error, step string) {
	t.Helper()
	var response interface{ HTTPStatusCode() int }
	if !errors.As(err, &response) || response.HTTPStatusCode() != http.StatusNotFound {
		t.Fatalf("%s: expected HTTP 404, got %v", step, err)
	}
}
