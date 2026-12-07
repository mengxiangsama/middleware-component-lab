# Grafana Loki：混入旧日志时，别让 JSON 解析失败拖垮发货指标

**解决什么问题：**发货服务的新实例输出 JSON，旧实例偶尔仍输出纯文本。Loki 日志查询可以把失败行保留并附上 `__error__`，但同一管道直接用于指标查询时，这类行会让查询失败。预期按仓统计有效事件，同时让坏行仍然可查。

**怎么使用：**LogQL 先限定业务日志流，再 `| json | __error__=""`，随后才把结果交给区间计数。另配一个日志诊断查询 `| json | __error__!=""`，不要把失败行消失当作采集恢复。示例每仓只出一条，生产再约束标签值范围，不建议用单号当索引标签。

```logql
sum by (warehouse) (
  count_over_time({app="shipment-lab"} | json | __error__="" [5m])
)
```

1. 准备 Python 3.12 及可执行的 [Loki 3.7.10](https://github.com/grafana/loki/releases/tag/v3.7.10)，核对发布页本平台压缩包 SHA-256。
2. 仓库根执行 `python3 -B labs/loki-shipment-json-errors/verify.py /absolute/path/to/loki`。脚本用 [配置](loki.yaml)启动隔离回环 Loki，送入两条 JSON 和一条纯文本，不使用现有 Loki/Grafana。
3. 未过滤的指标 HTTP 400，标明 JSONParserErr；修正后东仓 1、西仓 1，独立日志查询仍看到一条旧格式。若预期全量事件均为 JSON，再独立设数据质量告警。

Debian 13 / CPython 3.12.16 / Loki 3.7.10（c792f585），真实本机推送与查询，样本、标签均合成；未连接 Grafana、集群、正式存储或业务日志。无鉴权配置只为隔离回环实验。

[LogQL 管道错误](https://grafana.com/docs/loki/latest/query/#pipeline-errors) · [Loki HTTP 接口](https://grafana.com/docs/loki/latest/reference/loki-http-api/) · [v3.7.10 上游配置](https://github.com/grafana/loki/blob/v3.7.10/cmd/loki/loki-docker-config.yaml)
