package quotemetrics

import "github.com/prometheus/client_golang/prometheus"

const QuoteDurationMetric = "warehouse_quote_duration_seconds"

// RegisterQuoteLatency instruments carrier quote duration in seconds.
func RegisterQuoteLatency(registry prometheus.Registerer) (prometheus.Histogram, error) {
	histogram := prometheus.NewHistogram(prometheus.HistogramOpts{
		Name:                           QuoteDurationMetric,
		Help:                           "Time spent requesting a carrier quote.",
		Buckets:                        []float64{0.01, 0.05, 0.1, 0.25},
		NativeHistogramBucketFactor:    1.1,
		NativeHistogramMaxBucketNumber: 100,
	})
	if err := registry.Register(histogram); err != nil {
		return nil, err
	}
	return histogram, nil
}
