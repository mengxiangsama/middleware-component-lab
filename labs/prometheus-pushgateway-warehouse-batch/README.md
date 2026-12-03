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

3. 查询 `shipment_reconcile_unmatched_shipments{job="shipment_reconciliation"}` 按仓库查看未匹配单数。Pushgateway 会继续暴露最近一次写入的指标。仓库永久下线时，通过同一分组 URL 发出 `DELETE` 清理其指标。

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
