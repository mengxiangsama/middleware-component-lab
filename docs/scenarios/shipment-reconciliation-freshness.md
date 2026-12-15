# 发货对账任务今天没跑，为什么看板还显示未匹配 0 单？

**解决什么问题？** 对账批任务退出后，Pushgateway 仍能暴露上次的零差异。即使抓取正常、刚刚重推了旧数据，也无法据此判断这次对账是否成功。运营需要区分刚核对过的零、过期结果、某仓缺报和整个监控入口不可用。

**建议怎么使用？** 对按仓结束后即退出的任务，在结果落账成功后，把未匹配单数和该次业务成功时间一起推送。用独立的预期仓库名单核对。看板只显示通过完整性和时效检查的单数，其他仓保留“未知”或“过期”，暂停使用该结果做放行判断。

## 方案和取舍

| 需求 | 方案 | 验证边界 |
| --- | --- | --- |
| 任务已退出，仍要知道哪些仓最近成功 | [Pushgateway 和 Prometheus 联调](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness) | 需要维护仓库名单、分组与时效。实测两个仓的抓取、告警和恢复 |
| 只想保留最近一次写入的指标 | [按仓整组更新](../../labs/prometheus-pushgateway-warehouse-batch/README.md) | 适合查看历史结果。原样重推也会刷新推送时间，不能单独证明结果有效 |
| 常驻发货 Worker 要区分空队列和停止上报 | [预期 Worker 对照规则](../../labs/prometheus-warehouse-missing-metric/README.md) | 可以直接抓取时按仓和 Worker 检查。仅做过规则求值，无法识别仍在暴露的旧批次结果 |
| 需要核对每个班次有没有已提交结果 | [按计划逐班次核对回执](#shift-coverage) | MySQL 已测，缺回执不是已核对的零，不推断任务没启动 |

## 接入和验收

1. 在批任务确认对账结果落账后调用[上报示例](../../labs/prometheus-pushgateway-warehouse-batch/verify.py)。固定任务名与仓库号，完整 `PUT`。重试读原结果及原成功时间，失败不更新成功时间。
2. Prometheus 按[配置](../../labs/prometheus-pushgateway-warehouse-batch/prometheus.yml)抓取网关，[规则](../../labs/prometheus-pushgateway-warehouse-batch/freshness.yml)单独声明预期的上海、北京两仓。示例允许最近 3600 秒的结果，告警等待 2 秒，实际按调度周期、运行时长和容错要求设定。
3. 看板以 `shipment_reconcile:expected` 为仓库名单，按 `warehouse` 左连接 `shipment_reconcile:current_unmatched`。缺值保留为空。查[告警和核对方法](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness)定位原因。

在 macOS ARM64 上准备 Python 3、curl、tar、shasum 和下载网络。从仓库根目录运行[脚本](../../labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh)。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh
```

**2026-12-15 实测**　Pushgateway 1.11.4 与 Prometheus 3.16.0 真实回环联调。上海 0 单有效，北京缺报。旧结果过期后即使重推，上海仍不显示，已恢复的北京为 3 单。网关停止后只触发网关告警。无持久化重启后两仓缺报，逐仓补回已确认结果后恢复 0 和 3。[运行断言](../../labs/prometheus-pushgateway-warehouse-batch/verify_freshness.py)覆盖抓取、规则求值和告警触发、解除。另用 promtool 3.16.0 回归常驻 Worker 缺报规则。

仅限单网关、每仓单写者和可信成功时钟。旧任务晚到仍可覆盖新结果，需要在发布端按业务顺序串行。监控异常时先查业务回执，避免直接重做发货。涉及发货执行权与旧回执时查[发货任务超时重领](shipment-task-lease-recovery.md)。未接生产调度、实际对账账本、看板或 Alertmanager。


<a id="shift-coverage"></a>

## 最近一班成功，怎样查出之前哪一班缺结果？

按仓生成独立排班清单，固定每班输入版本和宽限截止。实际任务成功后把原班次与结果写进同一 MySQL 回执；查询以计划为左表，空回执保留未知，宽限结束后才计作缺回执。补跑使用原班次键，后来的另一个班次结果不能帮助填旧班次；同一班次重试不能改结果。这个方案和最近结果时效互补，不用监控的推送时间假装每班都已执行。

[MySQL 实测与运行命令](../../labs/mysql-shipment-shift-coverage/README.md) · [班次覆盖 SQL](../../labs/mysql-shipment-shift-coverage/coverage.sql)。东仓旧班次缺回执、后班为真零、提交前不可见、回滚和补回原班次已验证；不包含实际调度和通知。
