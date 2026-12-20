package reportdownload

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// ServeReport sends a stable CSV representation and its strong ETag.
func ServeReport(w http.ResponseWriter, r *http.Request, openedReport io.ReadSeeker, etag string) {
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("ETag", etag)
	http.ServeContent(w, r, "warehouse-report.csv", time.Time{}, openedReport)
}

// RangeStatusError reports an unexpected HTTP status and its Content-Range.
type RangeStatusError struct {
	Code         int
	ContentRange string
}

func (e *RangeStatusError) Error() string {
	return fmt.Sprintf("report download returned HTTP %d", e.Code)
}

// FetchTail checks HTTP range headers, not the saved prefix or the body.
// The caller reads and closes a successful response. A 200 can be a new
// version. Use DownloadPinned for delivery of a specific frozen report.
func FetchTail(ctx context.Context, client *http.Client, url, savedETag string, savedBytes int64) (*http.Response, error) {
	if savedBytes <= 0 || len(savedETag) < 2 || !strings.HasPrefix(savedETag, `"`) || !strings.HasSuffix(savedETag, `"`) {
		return nil, fmt.Errorf("resume requires a positive byte offset and strong ETag")
	}
	return fetch(ctx, client, url, savedETag, savedBytes)
}

func fetch(ctx context.Context, client *http.Client, url, savedETag string, savedBytes int64) (*http.Response, error) {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	if savedBytes > 0 {
		request.Header.Set("Range", fmt.Sprintf("bytes=%d-", savedBytes))
		request.Header.Set("If-Range", savedETag)
	}
	request.Header.Set("Accept-Encoding", "identity")

	response, err := client.Do(request)
	if err != nil {
		return nil, err
	}

	switch response.StatusCode {
	case http.StatusOK:
		if len(response.Header.Values("Content-Range")) != 0 {
			err = fmt.Errorf("unexpected Content-Range on full report")
		}
	case http.StatusPartialContent:
		total := savedBytes + response.ContentLength
		wantRange := fmt.Sprintf("bytes %d-%d/%d", savedBytes, total-1, total)
		if response.ContentLength <= 0 || total <= savedBytes ||
			len(response.Header.Values("Content-Range")) != 1 || response.Header.Get("Content-Range") != wantRange {
			err = fmt.Errorf("unexpected Content-Range for report at byte %d", savedBytes)
		} else if len(response.Header.Values("ETag")) != 1 || response.Header.Get("ETag") != savedETag {
			err = fmt.Errorf("partial report ETag does not match the saved ETag")
		}
	default:
		err = &RangeStatusError{Code: response.StatusCode, ContentRange: response.Header.Get("Content-Range")}
	}
	if err == nil {
		encoding := response.Header.Get("Content-Encoding")
		if len(response.Header.Values("Content-Encoding")) > 1 || (encoding != "" && !strings.EqualFold(encoding, "identity")) {
			err = fmt.Errorf("unexpected report content encoding %q", encoding)
		}
	}
	if err != nil {
		response.Body.Close()
		return nil, err
	}
	return response, nil
}
