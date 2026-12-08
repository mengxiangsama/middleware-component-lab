# Prometheus 车队 P95：先汇总经典直方图分桶，再算百分位

## 这个组件在项目中解决什么问题

发货大盘需要展示全体请求的 P95。西仓每分钟约 1000 次请求且很快，东仓每分钟只有 10 次但很慢；把两个仓的 P95 取平均，让两仓各占一半权重，并不能代表所有请求。需要同时保留车队总体指标和能够看见东仓异常的分仓指标。

## 怎么使用

1. 让各实例记录边界一致、单位都是秒的经典 histogram。查询时先对每条累积 bucket counter 用 `rate(...[5m])`，再按相同 `le` 汇总；[规则](rules.yml) 聚合全队仅保留 `le`，分仓则保留 `warehouse, le`，最后才调用 histogram_quantile。不要对分仓的 P95 二次求平均或当作可直接合并的样本。
2. 对照分仓指标和请求量，不以全队结果达标掩盖低流量仓异常。应用发布桶边界变化时，应部署明确的指标版本或先统一边界，不能混算；百分位还是由桶边界插值得到的估计，并非单次请求原值。
3. 取官方 Prometheus 3.16.0 的 promtool，从仓库根运行如下测试。

```sh
promtool test rules labs/prometheus-shipment-p95-bucket-merge/tests.yml
```

Debian 13 x86_64 / promtool 3.16.0 实测，使用合成累积计数。结果四舍五入为毫秒：全队约 96，东仓 1900，西仓 95；分仓 P95 的错误平均约 998。以 250ms 为示例阈值，前者不过线而错误平均过线；东仓问题仍由分仓看见。仅验证经典 histogram PromQL 与样本，不测 native histogram、重置混合或真实指标。

[Prometheus histogram_quantile](https://prometheus.io/docs/prometheus/latest/querying/functions/#histogram_quantile) · [官方规则测试](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [Prometheus 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)
