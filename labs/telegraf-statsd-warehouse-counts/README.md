# Telegraf + StatsD 按仓区采集发货计数

## 在项目中解决什么问题

已有发货 Worker 可以继续发送 StatsD 指标，由 Telegraf 按仓区聚合并发送到统一的指标存储。用同一个指标名和 `warehouse` 标签，监控可以分别查看各仓区从采集进程启动后的累计发货量。

## 怎么一起用

1. 在 [Telegraf 配置](telegraf.toml) 启用 `inputs.statsd`，接收 Worker 发送的 UDP 数据。打开 `datadog_extensions` 以读取 `|#warehouse:east` 一类标签。示例发送 `shipment_count:3|c|#warehouse:east`。
2. 设置 `delete_counters = false`，让 Telegraf 在每次采集后保留累计值，之后收到的新值继续加到相同标签的计数上。
3. 实验用 `outputs.file` 写出 Influx Line Protocol 供检查。接入部署环境时，可以根据目标配置 InfluxDB 输出，继续以 `warehouse` 分组查询。 [Telegraf InfluxDB v2 输出](https://docs.influxdata.com/telegraf/v1/output-plugins/influxdb_v2/)

## 运行与验证

准备 Python 3.10+ 和 Telegraf，从仓库根目录执行。使用 macOS ARM64、Python 3.13.7 和 Telegraf 1.40.4 实测。

```bash
python3 -B labs/telegraf-statsd-warehouse-counts/verify.py --telegraf /absolute/path/to/telegraf
```

[脚本](verify.py)启动监听回环地址的真实 Telegraf，按两批发送 UDP 指标。每次等待文件输出后读取仓区标签和计数。脚本退出时停止采集进程并删除临时文件。

| UDP 输入 | 实测输出 |
| --- | --- |
| 东仓 +3、西仓 +1 | 首次读到东仓 3、西仓 1 |
| 第一次输出后，再发东仓 +2 | 后续输出东仓 5、西仓仍为 1 |

[Telegraf 1.40.4](https://github.com/influxdata/telegraf/releases/tag/v1.40.4) · [StatsD 输入](https://docs.influxdata.com/telegraf/v1/input-plugins/statsd/) · [文件输出](https://docs.influxdata.com/telegraf/v1/output-plugins/file/)
