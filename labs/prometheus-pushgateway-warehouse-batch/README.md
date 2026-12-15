# Prometheus Pushgateway 保存仓库对账批任务的指标

仓库对账任务运行结束后会退出，监控系统仍需要看到该仓库最近一次对账的未匹配发货单数和运行耗时。批任务可在结束时把指标推送到 Pushgateway，Prometheus 再从固定地址读取各仓库的结果。

| 组件 | 在项目里的用法 |
| --- | --- |
| 仓库对账批任务 | 结束时把未匹配发货单数、耗时等指标发送给 Pushgateway。 |
| Pushgateway | 以 `job` 和 `warehouse` 为键缓存最近一次提交的指标。 |
| Prometheus | 定期抓取 Pushgateway 的 `/metrics`，查询各仓库的对账结果。 |

## 接入步骤

1. 为整个对账任务设置稳定的任务名，为每个仓库使用独立的分组键。本例使用 `/metrics/job/shipment_reconciliation/warehouse/shanghai`。HTTP `PUT` 会用本次提交的全部指标替换这个分组。
2. 将 Prometheus 抓取地址指向 Pushgateway 的服务地址，通过 `honor_labels: true` 保留批任务的 `job` 标签。示例中两个服务运行在同一台机器。

   ```yaml
   scrape_configs:
     - job_name: batch_pushgateway
       honor_labels: true
       static_configs:
         - targets: ["127.0.0.1:9091"]
   ```

3. 查询 `shipment_reconcile_unmatched_shipments{job="shipment_reconciliation"}` 只能查看各仓最后推送的原始数值。判断是否仍可使用，请看[业务成功时间与缺报告警](#result-freshness)。Pushgateway 会继续暴露最近一次写入的指标。仓库永久下线时，通过同一分组 URL 发出 `DELETE` 清理其指标。

## 运行与验证

需要 Python 3。以下命令以 macOS ARM64 为例，校验 Pushgateway 1.11.4 的官方发行包并从仓库根目录运行测试。其他平台可以把对应的官方可执行文件路径传入脚本。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  dist=pushgateway-1.11.4.darwin-arm64
  asset="$dist.tar.gz"
  release=https://github.com/prometheus/pushgateway/releases/download/v1.11.4

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' ea2f59f76ba498268efb0b8d6fb0aa0bf428ee74e24301531b30e9eed5222041 "$asset" |
      shasum -a 256 -c
    tar -xzf "$asset" --strip-components 1 "$dist/pushgateway"
  )
  python3 labs/prometheus-pushgateway-warehouse-batch/verify.py "$runtime_dir/pushgateway"
)
```

脚本启动独立的 Pushgateway，只监听本机回环地址，并用 HTTP 提交、读取和删除合成批任务指标。实测上海、北京各有一组数据。上海第二次提交只带未匹配单数，因此同组旧耗时被移除，北京的两项指标保持原值。删除上海分组后，脚本轮询 `/metrics` 直到确认只剩北京分组的实验指标。

```text
Two groups: shanghai unmatched=3 duration=0.5; beijing unmatched=7 duration=0.75
Shanghai PUT: unmatched=1, old duration removed, Beijing unchanged
Shanghai DELETE: group removed, Beijing retained
```

## 官方资料

- [Prometheus Pushgateway v1.11.4 发行说明](https://github.com/prometheus/pushgateway/releases/tag/v1.11.4)
- [Pushgateway HTTP API](https://github.com/prometheus/pushgateway/tree/v1.11.4#api)
- [Prometheus 批任务适用场景](https://prometheus.io/docs/practices/pushing/)

<a id="result-freshness"></a>

## 旧的零差异仍在被抓取，如何判断各仓对账结果能否使用？

**解决什么问题？** 上海上次未匹配 0 单。批任务这次没完成时，原始查询仍会返回 0，甚至 `up` 仍是 1。重新推送旧值还能刷新网关接收时间。

**建议怎么使用？** 当对账结果已经在业务侧成功提交，用稳定的任务名和仓号一起提交该次完成时间及单数。Prometheus 以独立名单判断谁应上报。看板只使用当前有效值，保留缺失行，避免把过期或缺报补成 0。需要精确证明某个营业日、班次或任务实例时，应另查逐次执行记录。

### 在批任务和监控端接入

1. [上报函数](verify.py)使用完整 `PUT /metrics/job/shipment_reconciliation/warehouse/shanghai`。例如已确认结果为 `unmatched=0`、完成时间为 `finished_at`，调用 `push(port, "shanghai", 0, completed_at=finished_at)`。示例客户端限定回环地址。时间是 Unix 秒，作为 Gauge 的值，不能填抓取时间、重试时间或毫秒数。若还需要耗时指标，每次一并提交。单独提交单数会删除原时间指标。
2. [抓取配置](prometheus.yml)的 `honor_labels: true` 保留业务任务名。Prometheus 自动生成的 `up` 仍用抓取任务名 `batch_pushgateway`。示例每秒抓取、每秒求值。独立维护[规则文件](freshness.yml)里的两个预期仓，按需替换。新仓开始考核前先约定首报时限，永久退役先停考核再清理旧分组。
3. 每仓每个结果指标只允许一个样本，时间与单数标签必须一致。成功时间为正，未匹配单数为非负整数。以 `time() - shipment_reconcile_last_success_timestamp_seconds` 计算结果年龄。示例显示范围为 0 到 3600 秒，告警等待 2 秒，等待期也不显示无效结果。不要直接把这一小时窗口套到每日任务。
4. 一个仓库只允许一个按顺序发布的写入者。提交超时先核对业务结果，确认尚无更新批次才可按原时间和原内容重试。相同分组重试会替换整组，Pushgateway 无法拦截晚到的旧批次。不要用动态批号作标签来解决写入竞争。

### 查数与恢复

在 Prometheus 查询下列指标。看板用预期列表保留每个仓，按仓关联结果，不要对缺失行补零。

```promql
shipment_reconcile:expected
up{job="batch_pushgateway"}
shipment_reconcile:age_seconds
shipment_reconcile:current_unmatched
ALERTS{alertname=~"Reconciliation.*",alertstate="firing"}
```

| 观察到的状态 | 建议动作 |
| --- | --- |
| 当前值有 0 | 最近成功的业务结果确实为零。是否还漏了某一次计划，要查调度记录。 |
| `ReconciliationResultExpired` | 对比业务时间和 `push_time_seconds`。有新推送却仍过期时查原始回执，按业务规则补跑缺失批次。单纯重传旧结果不能解除。 |
| `ReconciliationClockAhead` | 检查秒和毫秒、业务时钟和监控时钟。核实原完成时间后重新上报。 |
| `ReconciliationReportMissingOrInvalid` | 查是否漏仓、不完整 PUT、分组重复或同组多样本。核实归属后只删除多余的确切组，再从已提交结果恢复完整的一组。 |
| `ReconciliationGatewayUnavailable` | 优先恢复采集入口。例程停止网关后没有当前数，只有网关告警。无持久化重启后原组消失，此时才逐仓核对缺报。 |

### 实际运行

[macOS ARM64 脚本](verify-macos.sh)校验两个官方包的 SHA-256，调用 promtool 检查配置、回归上方分组例程，再启动[双进程联调](verify_freshness.py)。需 Python 3、curl、tar、shasum 和下载网络。已下载并核验相同版本二进制的环境也可直接调用下方第二组命令。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh
```

```sh
lab=labs/prometheus-pushgateway-warehouse-batch
promtool check config "$lab/prometheus.yml"
python3 -B "$lab/verify_freshness.py" "$(command -v pushgateway)" "$(command -v prometheus)"
```

**2026-12-15 验证**　macOS 26.5 arm64、CPython 3.13.7、Pushgateway 1.11.4、Prometheus 和 promtool 3.16.0。仅在临时目录、随机回环端口运行。独立推送进程退出后，通过 Prometheus 的 `/api/v1/query` 查结果，`/api/v1/alerts` 核对实际触发及解除。把一条合成结果的业务完成时间设在约 3592 秒前，先确认有效，再让真实时钟越过 3600 秒，没有等待一整小时。重推后同一仓的网关接收时间变新，抓取样本时间比业务完成时间晚超过一小时，过期告警仍在。

```text
PASS fresh: Shanghai=0, Beijing missing -> 3, alert cleared
PASS stale: up=1, raw Shanghai=0, fresh scrape and retry, expired alert still firing
PASS invalid: future clock -> incomplete PUT -> full result, Shanghai=0 restored
PASS ambiguous: extra group and multi-sample PUT each hid Beijing, repair restored 3
PASS gateway down: no current counts, one gateway alert, no warehouse alerts
PASS empty restart: both missing -> only Shanghai missing -> 0 and 3, no alerts
```

只有单网关、单任务名和两个合成仓库。多租户或多网关需扩展匹配键并约束来源。未验证真实对账算法、计划班次、并发写入裁决、Prometheus 自身不可用、跨机时钟同步、持久化恢复、Alertmanager 或通知送达。

[Pushgateway API 与时间语义](https://github.com/prometheus/pushgateway/blob/v1.11.4/README.md) · [批任务推送边界](https://prometheus.io/docs/practices/pushing/) · [集合运算](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [告警规则](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md) · [Prometheus 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) · [返回业务场景](../../docs/scenarios/shipment-reconciliation-freshness.md)
