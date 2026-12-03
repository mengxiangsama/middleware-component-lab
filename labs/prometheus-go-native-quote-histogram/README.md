# Prometheus Go 客户端：承运商报价延迟的原生直方图

发货系统需要看承运商报价请求的延迟分布，排查大多数请求正常但少数明显变慢的情况。Go 的 Prometheus 客户端能记录原生直方图，实际出现的延迟区间用稀疏桶表示。迁移时，同一指标也可以继续导出现有固定边界的经典桶。

## 接入项目

1. 调用 [`RegisterQuoteLatency`](metrics.go) 将直方图注册到业务使用的 Registry。报价调用结束时，用 `Observe(elapsed.Seconds())` 记录秒数。显式配置 `Buckets` 以保留经典桶，并用 `NativeHistogramBucketFactor` 开启原生桶。
2. 用 `promhttp.HandlerFor(registry, ...)` 暴露 `/metrics`。采集方可以在 `Accept` 中选择文本或 Protobuf 度量格式。配置 Prometheus 3.x 接收原生直方图时，在相应的抓取配置中启用 `scrape_native_histograms`，并让抓取协商优先使用 `PrometheusProto`。需要采集两种直方图时可配置 `always_scrape_classic_histograms`。
3. 通过 [测试代码](metrics_test.go) 分别抓取两种响应，核对已收到的度量格式以及计数和总时长。

## 本地验证

实测使用 Go 1.26.11、`client_golang` v1.25.0。测试运行一个回环 `/metrics` 服务，输入 20、40、70 和 150 毫秒四次观测，再解码实际 HTTP 响应。

```bash
go -C labs/prometheus-go-native-quote-histogram test -count=1 -v
```

| HTTP 格式 | 实测结果 |
| --- | --- |
| Prometheus 文本 | 在 0.01、0.05、0.10、0.25 秒和正无穷的经典桶上，累计计数分别为 0、2、3、4、4 |
| Prometheus Protobuf | 原生直方图 schema 为 3，4 个正向稀疏桶合计 4 次观测 |
| 两种格式的共同统计 | 样本总数 4，总时长 0.28 秒 |

## 官方参考

- [client_golang HistogramOpts](https://pkg.go.dev/github.com/prometheus/client_golang/prometheus#HistogramOpts)
- [promhttp HandlerFor](https://pkg.go.dev/github.com/prometheus/client_golang/prometheus/promhttp#HandlerFor)
- [原生直方图与 Prometheus 抓取设置](https://prometheus.io/docs/specs/native_histograms/#scrape-configuration)
