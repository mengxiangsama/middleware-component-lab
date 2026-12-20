package reportdownload

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
)

// Manifest comes from the authorized, frozen export job, not from the download.
type Manifest struct {
	Size   int64
	SHA256 [sha256.Size]byte
}

func (m Manifest) etag() string { return fmt.Sprintf(`"%x"`, m.SHA256) }

var (
	ErrVersion   = errors.New("response does not match the pinned report")
	ErrIntegrity = errors.New("assembled report does not match the manifest")
	ErrConflict  = errors.New("destination contains another report")
)

func matches(path string, want Manifest) (bool, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return false, err
	}
	if !info.Mode().IsRegular() || info.Size() != want.Size {
		return false, nil
	}
	f, err := os.Open(path)
	if err != nil {
		return false, err
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, f)
	if err != nil {
		return false, err
	}
	return n == want.Size && [sha256.Size]byte(h.Sum(nil)) == want.SHA256, nil
}

// existing returns true only for an identical, previously published file.
func existing(path string, want Manifest) (bool, error) {
	same, err := matches(path, want)
	if errors.Is(err, os.ErrNotExist) {
		return false, nil
	}
	if err == nil && !same {
		return false, ErrConflict
	}
	return same, err
}

// DownloadPinned publishes a nonempty report to a private, immutable local
// destination. Use a read-only partial file or "" for a fresh download.
// The caller checks authorization on every attempt, including local replays.
func DownloadPinned(ctx context.Context, client *http.Client, url, partial, dest string, want Manifest) (err error) {
	if want.Size <= 0 {
		return errors.New("expected a nonempty report")
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	if done, err := existing(dest, want); err != nil || done {
		return err
	}

	candidate, err := os.CreateTemp(filepath.Dir(dest), ".report-*")
	if err != nil {
		return err
	}
	name := candidate.Name()
	defer func() { err = errors.Join(err, os.Remove(name)) }()

	buildErr := assemble(ctx, client, url, partial, candidate, want)
	if err = errors.Join(buildErr, candidate.Close()); err != nil {
		return err
	}
	same, err := matches(name, want)
	if err != nil {
		return err
	}
	if !same {
		return ErrIntegrity
	}
	if err := ctx.Err(); err != nil {
		return err
	}

	// A competing publisher can win after the initial lookup. Do not
	// replace its file. Treat an identical winner as an idempotent retry.
	if err := os.Link(name, dest); err != nil {
		if errors.Is(err, os.ErrExist) {
			if done, checkErr := existing(dest, want); checkErr != nil || done {
				return checkErr
			}
		}
		return err
	}
	return nil
}

func assemble(ctx context.Context, client *http.Client, url, partial string, out *os.File, want Manifest) error {
	var offset int64
	var f *os.File
	if partial != "" {
		info, err := os.Lstat(partial)
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() || info.Size() > want.Size {
			return ErrIntegrity
		}
		f, err = os.Open(partial)
		if err != nil {
			return err
		}
		defer f.Close()
		offset = info.Size()
		if offset == want.Size {
			_, err := io.CopyN(out, f, offset)
			return err
		}
	}

	res, err := fetch(ctx, client, url, want.etag(), offset)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if len(res.Header.Values("ETag")) != 1 || res.Header.Get("ETag") != want.etag() {
		return ErrVersion
	}
	switch res.StatusCode {
	case http.StatusOK:
		// Server ignored Range. Start at byte zero, including on retry.
		offset = 0
	case http.StatusPartialContent:
		if offset == 0 {
			return ErrVersion
		}
	}
	if res.ContentLength != want.Size-offset {
		return ErrVersion
	}
	if offset > 0 {
		if _, err := io.CopyN(out, f, offset); err != nil {
			return err
		}
	}
	_, err = io.CopyN(out, res.Body, res.ContentLength)
	return err
}
