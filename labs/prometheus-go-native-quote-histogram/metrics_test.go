package quotemetrics

import (
	"errors"
	"io"
	"math"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	dto "github.com/prometheus/client_model/go"
	"github.com/prometheus/common/expfmt"
)

func TestQuoteLatencyScrapeFormats(t *testing.T) {
	registry := prometheus.NewRegistry()
	observations, err := RegisterQuoteLatency(registry)
	if err != nil {
		t.Fatal(err)
	}
	latencies := []time.Duration{20 * time.Millisecond, 40 * time.Millisecond, 70 * time.Millisecond, 150 * time.Millisecond}
	for _, latency := range latencies {
		observations.Observe(latency.Seconds())
	}
	mux := http.NewServeMux()
	mux.Handle("GET /metrics", promhttp.HandlerFor(registry, promhttp.HandlerOpts{}))
	server := httptest.NewServer(mux)
	defer server.Close()

	t.Run("classic text scrape", func(t *testing.T) {
		histogram := scrape(t, server, expfmt.TypeTextPlain)
		if histogram.Schema != nil {
			t.Fatal("classic text contained native histogram schema")
		}
		wantBounds := []float64{0.01, 0.05, 0.1, 0.25, math.Inf(1)}
		wantCounts := []uint64{0, 2, 3, 4, 4}
		buckets := histogram.GetBucket()
		if len(buckets) != len(wantBounds) {
			t.Fatalf("got %d classic buckets, want %d", len(buckets), len(wantBounds))
		}
		for i, bucket := range buckets {
			if bucket.GetUpperBound() != wantBounds[i] || bucket.GetCumulativeCount() != wantCounts[i] {
				t.Fatalf("bucket %d: got %v, want bound %v count %d", i, bucket, wantBounds[i], wantCounts[i])
			}
		}
		t.Logf("classic text counts %v; count=%d, sum=%.2fs", wantCounts, histogram.GetSampleCount(), histogram.GetSampleSum())
	})

	t.Run("native protobuf scrape", func(t *testing.T) {
		histogram := scrape(t, server, expfmt.TypeProtoDelim)
		if histogram.Schema == nil || histogram.GetSchema() != 3 {
			t.Fatalf("got native schema %d (present=%v), want schema 3", histogram.GetSchema(), histogram.Schema != nil)
		}
		var spanSize uint32
		for _, span := range histogram.GetPositiveSpan() {
			spanSize += span.GetLength()
		}
		if spanSize == 0 || int(spanSize) != len(histogram.GetPositiveDelta()) {
			t.Fatalf("got %d span buckets and deltas %v", spanSize, histogram.GetPositiveDelta())
		}
		var bucketCount, positiveTotal int64
		for _, delta := range histogram.GetPositiveDelta() {
			bucketCount += delta
			positiveTotal += bucketCount
		}
		if positiveTotal != 4 || histogram.GetZeroCount() != 0 || len(histogram.GetNegativeSpan()) != 0 {
			t.Fatalf("native count in positive buckets: %d, zero bucket: %d, negative spans: %v",
				positiveTotal, histogram.GetZeroCount(), histogram.GetNegativeSpan())
		}
		t.Logf("protobuf native schema %d; %d sparse buckets encode %d observations, sum=%.2fs",
			histogram.GetSchema(), spanSize, positiveTotal, histogram.GetSampleSum())
	})
}

func scrape(t *testing.T, server *httptest.Server, wantFormat expfmt.FormatType) *dto.Histogram {
	t.Helper()
	request, err := http.NewRequestWithContext(t.Context(), http.MethodGet, server.URL+"/metrics", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Accept", string(expfmt.NewFormat(wantFormat)))
	response, err := server.Client().Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	format := expfmt.ResponseFormat(response.Header)
	if response.StatusCode != http.StatusOK || format.FormatType() != wantFormat {
		t.Fatalf("metric scrape returned HTTP %d, Content-Type %s", response.StatusCode, response.Header.Get("Content-Type"))
	}
	decoder := expfmt.NewDecoder(response.Body, format)
	var family dto.MetricFamily
	if err := decoder.Decode(&family); err != nil {
		t.Fatal(err)
	}
	if family.GetName() != QuoteDurationMetric || family.GetType() != dto.MetricType_HISTOGRAM || len(family.GetMetric()) != 1 {
		t.Fatalf("unexpected metric family: %v", &family)
	}
	var trailing dto.MetricFamily
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		t.Fatalf("unexpected trailing scrape result: %v, error %v", &trailing, err)
	}
	histogram := family.GetMetric()[0].GetHistogram()
	if histogram == nil || histogram.GetSampleCount() != 4 || math.Abs(histogram.GetSampleSum()-0.28) > 1e-12 {
		t.Fatalf("unexpected sample count or sum: %v", histogram)
	}
	return histogram
}
