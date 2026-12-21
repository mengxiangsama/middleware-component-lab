package multipart

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"errors"
	"io"
	"regexp"
	"strconv"

	"github.com/aws/aws-sdk-go-v2/service/s3"
)

// Scope comes from authenticated server context, never from the download URL.
type Scope struct{ Tenant, Actor, Shop string }

// Gate uses a private SQLite database on one host. No transaction spans an S3 call.
type Gate struct {
	DB  *sql.DB
	S3  *s3.Client
	Dir string
}

var ErrUnavailable = errors.New("export unavailable")
var jobID = regexp.MustCompile("^[A-Za-z0-9_-]{1,100}$")

func changed(result sql.Result, err error) (bool, error) {
	if err != nil {
		return false, err
	}
	n, err := result.RowsAffected()
	return n == 1, err
}

// SetActive is called by the authorized administrator on an existing grant.
// A stale change or an already-applied state has no effect.
func (g Gate) SetActive(ctx context.Context, s Scope, epoch int64, active bool) (bool, error) {
	return changed(g.DB.ExecContext(ctx, `
        UPDATE shop_access SET active=?,epoch=epoch+1
        WHERE tenant=? AND actor=? AND shop=? AND epoch=? AND active<>?`,
		active, s.Tenant, s.Actor, s.Shop, epoch, active))
}

// Register binds a globally unique job to the grant observed BEFORE generation.
// The trusted worker supplies the frozen CSV's size and digest. Never replace a job.
func (g Gate) Register(ctx context.Context, scope Scope, epoch int64, job, bucket string, size int64, digest [sha256.Size]byte) error {
	if !jobID.MatchString(job) || scope.Tenant == "" || scope.Actor == "" || scope.Shop == "" {
		return ErrUnavailable
	}
	ok, err := changed(g.DB.ExecContext(ctx, `
        INSERT INTO export_task(job, tenant, actor, shop, epoch, bucket, bytes, digest)
        SELECT ?,tenant,actor,shop,epoch,?,?,? FROM shop_access
        WHERE tenant=? AND actor=? AND shop=? AND epoch=? AND active=1
        ON CONFLICT(job) DO NOTHING`,
		job, bucket, size, digest[:], scope.Tenant, scope.Actor, scope.Shop, epoch))
	if err != nil {
		return err
	}
	if ok {
		return nil
	}
	// A retry never resets a published job or an advanced attempt.
	current, err := g.load(ctx, scope, job)
	if err != nil {
		return err
	}
	if current.epoch != epoch || current.Bucket != bucket || current.Size != size || current.Digest != digest {
		return ErrUnavailable
	}
	return nil
}

// Supersede advances exactly the specified unpublished attempt. The frozen bytes
// stay the same. New content or a new grant requires a new job ID.
func (g Gate) Supersede(ctx context.Context, s Scope, job string, attempt int64) (bool, error) {
	return changed(g.DB.ExecContext(ctx, `
        UPDATE export_task SET attempt=attempt+1
        WHERE job=? AND tenant=? AND actor=? AND shop=? AND attempt=? AND published=0
          AND EXISTS (SELECT 1 FROM live_export l WHERE l.job = export_task.job)`, job, s.Tenant, s.Actor, s.Shop, attempt))
}

type snapshot struct {
	Export
	epoch, number int64
	published     bool
}

func (g Gate) load(ctx context.Context, s Scope, job string) (snapshot, error) {
	var v snapshot
	var digest []byte
	err := g.DB.QueryRowContext(ctx, `
        SELECT bucket,bytes,digest,epoch,attempt,published FROM live_export
        WHERE job=? AND tenant=? AND actor=? AND shop=?`, job, s.Tenant, s.Actor, s.Shop).
		Scan(&v.Bucket, &v.Size, &digest, &v.epoch, &v.number, &v.published)
	if errors.Is(err, sql.ErrNoRows) {
		return snapshot{}, ErrUnavailable
	}
	if err != nil {
		return snapshot{}, err
	}
	if len(digest) != sha256.Size || !jobID.MatchString(job) {
		return snapshot{}, ErrUnavailable
	}
	copy(v.Digest[:], digest)
	v.Job = job
	v.Attempt = strconv.FormatInt(v.number, 10)
	v.Key = "exports/" + job + "/" + v.Attempt + ".csv"
	return v, nil
}

// Pending returns the private upload coordinates for the named attempt, not a public URL.
func (g Gate) Pending(ctx context.Context, s Scope, job string, attempt int64) (Export, error) {
	v, err := g.load(ctx, s, job)
	if err != nil {
		return Export{}, err
	}
	if v.published || v.number != attempt {
		return Export{}, ErrUnavailable
	}
	return v.Export, nil
}

// Publish returns true only to the writer that moved this attempt to published.
// (false, nil) acknowledges an existing record, not permission to download.
func (g Gate) Publish(ctx context.Context, s Scope, job string, attempt int64) (bool, error) {
	v, err := g.load(ctx, s, job)
	if err != nil {
		return false, err
	}
	if v.number != attempt {
		return false, ErrUnavailable
	}
	if v.published {
		return false, nil
	}
	f, err := v.OpenVerified(ctx, g.S3, g.Dir)
	if err != nil {
		return false, err
	}
	if err = f.Close(); err != nil {
		return false, err
	}
	// Authorization and the complete immutable manifest are checked in the write.
	won, err := changed(g.DB.ExecContext(ctx, `
        UPDATE export_task SET published=1
        WHERE job=? AND tenant=? AND actor=? AND shop=? AND epoch=? AND attempt=?
          AND bucket=? AND bytes=? AND digest=? AND published=0
          AND EXISTS (SELECT 1 FROM live_export l WHERE l.job = export_task.job)`,
		job, s.Tenant, s.Actor, s.Shop, v.epoch, v.number, v.Bucket, v.Size, v.Digest[:]))
	if err != nil || won {
		return won, err
	}
	current, err := g.load(ctx, s, job)
	if err != nil {
		return false, err
	}
	v.published = true
	if current != v {
		return false, ErrUnavailable
	}
	return false, nil
}

// OpenForDelivery rechecks on a fresh SQLite statement after staging. Only the
// verified handle escapes. A revocation AFTER the final read cannot recall it.
func (g Gate) OpenForDelivery(ctx context.Context, s Scope, job string) (io.ReadCloser, error) {
	v, err := g.load(ctx, s, job)
	if err != nil {
		return nil, err
	}
	if !v.published {
		return nil, ErrUnavailable
	}
	f, err := v.OpenVerified(ctx, g.S3, g.Dir)
	if err != nil {
		return nil, err
	}
	current, err := g.load(ctx, s, job)
	if err != nil || current != v {
		_ = f.Close()
		if err != nil {
			return nil, err
		}
		return nil, ErrUnavailable
	}
	return f, nil
}
