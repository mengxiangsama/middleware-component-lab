package multipart

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"math"
	"os"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

// Export is frozen by the exporting service before upload, never inferred from S3.
// Use a private, unique key per attempt. Persist the upload ID and part receipts separately.
type Export struct {
	Bucket, Key  string
	Job, Attempt string
	Size         int64
	Digest       [sha256.Size]byte
}

// ErrConflict means the observed object conflicts with the frozen manifest.
var ErrConflict = errors.New("stored object does not match frozen export")

func (e Export) validate() error {
	if e.Bucket == "" || e.Key == "" || e.Job == "" || e.Attempt == "" || e.Size <= 0 || e.Size == math.MaxInt64 {
		return errors.New("expected a non-empty export with a job, attempt and destination")
	}
	return nil
}

// Begin is for a new attempt only. Never use it to probe a pending completion.
func (e Export) Begin(ctx context.Context, sdk *s3.Client) (string, error) {
	if err := e.validate(); err != nil {
		return "", err
	}
	out, err := sdk.CreateMultipartUpload(ctx, &s3.CreateMultipartUploadInput{
		Bucket: aws.String(e.Bucket), Key: aws.String(e.Key), ContentType: aws.String("text/csv"),
		Metadata: map[string]string{"export-job": e.Job, "export-attempt": e.Attempt},
	})
	if err != nil {
		return "", err
	}
	if aws.ToString(out.UploadId) == "" {
		return "", errors.New("missing upload ID")
	}
	return *out.UploadId, nil
}

// OpenVerified returns only the bytes checked by this call. The caller closes the
// handle. The private staging directory must allow unlinking an open file (Unix).
// A GET error, including 404, leaves the outcome undecided. This method never
// retries completion, overwrites an object, or changes the publication record.
func (e Export) OpenVerified(ctx context.Context, sdk *s3.Client, dir string) (io.ReadCloser, error) {
	if err := e.validate(); err != nil {
		return nil, err
	}
	if dir == "" {
		return nil, errors.New("private staging directory required")
	}
	obj, err := sdk.GetObject(ctx, &s3.GetObjectInput{Bucket: aws.String(e.Bucket), Key: aws.String(e.Key)})
	if err != nil {
		return nil, err
	}
	defer obj.Body.Close()
	if obj.Metadata["export-job"] != e.Job || obj.Metadata["export-attempt"] != e.Attempt {
		return nil, fmt.Errorf("%w: job or attempt", ErrConflict)
	}
	if obj.ContentLength == nil || *obj.ContentLength < 0 {
		return nil, errors.New("object length unavailable")
	}
	if *obj.ContentLength != e.Size {
		return nil, fmt.Errorf("%w: length", ErrConflict)
	}

	file, err := os.CreateTemp(dir, "shipment-*")
	if err != nil {
		return nil, err
	}
	keep := false
	defer func() {
		if !keep {
			_ = file.Close()
		}
	}()
	// No readable partial file left by a short read or a failed digest check.
	if err := os.Remove(file.Name()); err != nil {
		return nil, err
	}
	hash := sha256.New()
	n, err := io.Copy(io.MultiWriter(file, hash), io.LimitReader(obj.Body, e.Size+1))
	if err != nil {
		return nil, err
	}
	if n < e.Size {
		return nil, io.ErrUnexpectedEOF
	}
	if n != e.Size || [sha256.Size]byte(hash.Sum(nil)) != e.Digest {
		return nil, fmt.Errorf("%w: content", ErrConflict)
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if _, err := file.Seek(0, io.SeekStart); err != nil {
		return nil, err
	}
	keep = true
	return file, nil
}
