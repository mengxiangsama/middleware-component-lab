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

<a id="threshold"></a>

## 发布后分桶不同，发货仍能达到 95% 在 250 毫秒内结束吗？

**解决什么业务问题？** 西仓有 99/100 次调用达标，东仓只有 1/10。若东仓不再导出阈值桶，把它从计算中丢掉会让看板从约 90.91% 变成 99%。两个抓取端都可能一直返回 HTTP 200。

**建议怎么使用？** 如果两个版本仍导出共同的 `le="0.25"` 和 `le="+Inf"`，只用这两个累计桶计算目标比例。不要混合其余边界算全队 P95。若能统一全部边界，再用本页开头的五分钟规则看耗时分布。[场景与替代方案](../../docs/scenarios/shipment-latency-slo.md)

### 接入与查询

1. 在发货客户端每次尝试完成时，向经典直方图 `shipment_duration_seconds` 记录一次秒数，包含失败和超时。250 毫秒恰好计入达标桶，正无穷桶包含全部尝试。一次重试也是一次尝试。不要把同一请求在调用方和被调方各记一遍。
2. 示例只有一个环境、一个集群和两个固定目标。`job="shipment"` 的 `(warehouse, instance)` 分别为 `(west,a)` 和 `(east,b)`，均由抓取配置设置。每个进程从启动起每次导出一份标准经典直方图，无附加拆分标签或显式时间戳。实例变动需同步修改规则与测试，不能把两个任意可用目标当作固定名单。
3. 在 Prometheus 的 `rule_files` 加入 [threshold.yml](threshold.yml)，保留同组顺序。建议每 5 秒抓取一次，规则每 10 秒求值。完整配置生成、两端指标和 HTTP 查询见 [verify_threshold.py](verify_threshold.py) 中的 `configure`、`exporter` 和 `exercise`。规则与开头的 `rules.yml` 可独立运行，后者只用于桶边界一致且采集已核实的独立数据集。
4. 先看规则求值与抓取服务是否正常，再按顺序查表。面板禁止把空值补零或沿用上一次结果。

| 查询 | 读法 |
| --- | --- |
| `fleet:shipment_latency:complete1m` | 缺失为未知，0 为当前窗口未通过检查，1 才继续 |
| `fleet:shipment_latency:attempts_per_second1m` | 通过检查后为 0 表示没有观察到调用增长，比例留空 |
| `fleet:shipment_latency:within250ms_ratio1m` | 有流量才有比例。0 表示观测到的请求全部超时限。用原值和 0.95 比较，显示百分比时再舍入 |
| `worker:shipment_latency:bucket_rate1m` | 排查缺失时按仓、实例、`le` 检查两条速率。不要单独用剩余实例判全队达标 |

规则对每个桶先求 `rate(...[1m])`，再用全队达标速率之和除以全队总速率之和。每台要求一分钟内有至少六次抓取、首尾各十秒都有样本，窗口内抓取均成功。两条桶序列需当前可见，样本数各自与本机抓取数一致。阈值桶的当前累计数和窗口速率都不得大于总桶对应值。名单外实例、重复目标序列、重复必需桶、负数、非有限值或可见重置会使检查失败。

修复导出后继续抓取，等缺样或重置离开窗口。计数器来自同一进程的累计观测，无需重发发货请求。滚动升级前先在新旧版本同时保留共同阈值，若要改目标，双写两条边界到窗口稳定后再切查询。此处只实测异构桶并存、丢桶与恢复。

### 复现和结果

准备 [Prometheus 3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 的 `prometheus` 和 `promtool`，将二者所在目录加入本次终端的 PATH。使用 Python 3.9+ 标准库，从仓库根目录运行。最后一步约两分钟，复用[回环服务与清理逻辑](../prometheus-rules/verify_coverage.py)，使用临时数据目录和系统分配的回环端口。

```sh
prometheus --version
promtool --version
promtool check rules labs/prometheus-shipment-p95-bucket-merge/threshold.yml
promtool test rules labs/prometheus-shipment-p95-bucket-merge/threshold.test.yml
python3 -B labs/prometheus-shipment-p95-bucket-merge/verify_threshold.py
```

**规则求值**　2026-12-20，macOS 26.5 arm64、promtool 3.16.0。[合成序列](threshold.test.yml)按 10 秒间隔输入。单独缺少东仓总桶的对照中，直接汇总会报 101%，只保留西仓会报 100%，正式比例留空。补齐后为 101/110，约 91.82%。另查冷启动、抓取失败、单桶及双桶重置、重复序列、换错实例、当前累计数或速率倒挂、NaN、无流量和全部超过时限。

**真实 HTTP 抓取**　2026-12-20，macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。每秒抓取和求值，保留完整一分钟查询窗口。西仓每次新增 99 笔 100 毫秒和 1 笔 500 毫秒，东仓新增 1 笔 250 毫秒和 9 笔 750 毫秒。西仓额外边界为 0.1、0.5 秒，东仓为 0.2、1 秒。下表为实测阶段，速率和比例四舍五入。

| 阶段 | 两台 up | 东仓阈值桶 | complete1m | 每秒次数 | 达标比例 |
| --- | --- | --- | --- | --- | --- |
| different-layouts | 1、1 | 有 | 1 | 约 110 | 约 90.91% |
| bucket-lost | 1、1 | 无 | 0 | 空 | 空 |
| warming | 1、1 | 已恢复 | 0 | 空 | 空 |
| recovered | 1、1 | 有 | 1 | 约 110 | 约 90.91% |

**边界**　计数为合成输入，未接真实承运商。共同边界避免在 250 毫秒处插值，但 `rate` 仍会外推，尤其窗口起点为零、采集时刻错开或请求稀少时会偏离逐笔结果。样本门槛不能证明连续采满一分钟。仍需可信导出端，无法识别两个桶同时冻结、重启后快速追平、每个历史时刻的桶关系或采集器整体停机。未验证动态副本、原生直方图、告警投递或按订单去重。

参考 [Prometheus 直方图目标比例](https://prometheus.io/docs/practices/histograms/) · [3.16.0 查询函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [规则测试](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md)。
