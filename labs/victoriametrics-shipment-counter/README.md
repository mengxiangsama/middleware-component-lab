# VictoriaMetrics 用 MetricsQL 统计多实例发货量

发货服务用 Counter 记录每次发货完成。服务实例重启后计数器归零，同一时间窗口里可能既有重启实例的回落，也有其他实例的增长。VictoriaMetrics 按时间序列保存各实例的样本，用 MetricsQL 先算每个实例的增量，再汇总成生产总量或按仓库查看。

## 接入步骤

1. 用 Micrometer 在发货成功后递增 `shipment.completed`，由 Spring Boot Actuator 的 `/actuator/prometheus` 暴露 `shipment_completed_total`。Prometheus 抓取各实例，自带 `job`、`instance` 标签。用稳定的 `environment` 区分生产和预发，按实际仓库给指标加有限取值的 `warehouse` 标签。发货单号放在业务日志里。[Micrometer 与 Actuator 接入示例](../micrometer-actuator-timer/README.md)
2. 在 Prometheus 的 `remote_write` 中配置 VictoriaMetrics 单节点的写入地址，例如 `http://victoriametrics:8428/api/v1/write`。实验通过 `/api/v1/import/prometheus` 导入带时间戳的固定样本，便于重现相同的重启和统计窗口。[VictoriaMetrics 写入协议](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/#how-to-import-time-series-data)
3. 看板可以用 VictoriaMetrics 自带的 VMUI 或 Grafana 的 Prometheus 数据源查询。分别运行两条表达式获取最近 3 分钟的生产发货总量和分仓数据。两个表达式都保留实例区分直到 `increase` 算完。[VictoriaMetrics 查询 API](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/#prometheus-querying-api-usage)

Prometheus 配置中的写入地址示例。

```yaml
remote_write:
  - url: http://victoriametrics:8428/api/v1/write
```

```promql
sum(increase(shipment_completed_total{job="shipment-worker",environment="production"}[3m]))

sum by (warehouse) (increase(shipment_completed_total{job="shipment-worker",environment="production"}[3m]))
```

## 运行与验证

需要 Python 3.8+ 和 VictoriaMetrics 单节点二进制 `victoria-metrics-prod`。从官方发行页下载对应系统的 v1.157.0 发布包。下面的命令适用于 macOS ARM64，在存放工具的目录执行。[VictoriaMetrics v1.157.0 官方发行版](https://github.com/VictoriaMetrics/VictoriaMetrics/releases/tag/v1.157.0)

```sh
release=https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/v1.157.0
package=victoria-metrics-darwin-arm64-v1.157.0
curl -fLO "$release/$package.tar.gz"
curl -fLO "$release/${package}_checksums.txt"
grep 'tar.gz$' "${package}_checksums.txt" | shasum -a 256 -c -
tar -xzf "$package.tar.gz"
shasum -a 256 -c "${package}_checksums.txt"
```

从仓库根目录运行。已将二进制加入 `PATH` 时可以省略 `--victoriametrics` 参数。

```sh
python3 labs/victoriametrics-shipment-counter/verify.py --victoriametrics /path/to/victoria-metrics-prod
```

脚本用回环地址和临时数据目录启动 VictoriaMetrics，导入后只在这个本地进程调用 `/internal/force_flush`，用 `/api/v1/export` 核对 3 条序列的全部 12 个样本，再调用 `/api/v1/query` 在固定时间 `2026-01-01T00:03:00Z` 求值。临时实例延长保留期以重放固定日期的样本。脚本结束时停止进程并删除临时目录。[Prometheus 格式样本](shipments.prom)

| 环境 / 仓库 / 实例 | 00:00 UTC | 00:01 | 00:02 | 00:03 | 窗口增量 |
| --- | ---: | ---: | ---: | ---: | ---: |
| production / east / worker-a | 100 | 110 | 3 | 10 | 20 |
| production / west / worker-b | 1000 | 1020 | 1040 | 1060 | 60 |
| staging / east / worker-a | 500 | 550 | 600 | 650 | 150 |

2026-12-03 用 macOS ARM64 上的 VictoriaMetrics v1.157.0 实测。生产 `worker-a` 检测到 1 次重置，`worker-b` 检测到 0 次。重启的实例按发货量 `(110 - 100) + 3 + (10 - 3) = 20` 计入窗口。

| 查询方式 | 实测结果 |
| --- | ---: |
| 先按实例算 `increase`，再汇总生产发货量 | 80 |
| 先按实例算 `increase`，再按 `warehouse` 分组 | east 20，west 60 |
| 生产总计数器的期末减期初 | -30 |
| 先对生产实例求和，再对合并序列使用 `increase(sum(...)[3m:1m])` | 57 |
| 去掉 `environment="production"`，把预发也算入 | 230 |

先求和会把重启实例的回落和正常实例的增长合成 `1100 → 1130 → 1043 → 1070`，合并后的序列已丢失各实例的重置信息。生产和预发可以使用相同的实例名，所以看板需要明确选择环境。MetricsQL 的 `increase` 使用窗口前最后一个原始样本作为基线。这里的值描述采样到的计数变化，财务和库存精确对账应查询业务记录。[MetricsQL increase](https://docs.victoriametrics.com/victoriametrics/metricsql/#increase)

## 官方资料

- [VictoriaMetrics 单节点部署](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/)
- [Prometheus exposition format 批量导入](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/#how-to-import-data-in-prometheus-exposition-format)
- [MetricsQL resets](https://docs.victoriametrics.com/victoriametrics/metricsql/#resets)
