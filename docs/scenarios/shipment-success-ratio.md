# 发货成功率突然升到 100%，能相信吗？

**解决什么业务问题？** 两个发货进程分别成功 98/98、1/2。看板显示 75% 说明把进程等权平均了。昨天显示 99%，今天跳到 100%，还得确认报错的那个进程和它的失败计数都在。即使抓取一直返回 200，也可能只剩成功计数。

**建议怎么使用？** 先确认要算的是发货请求成功率还是最终发货成功的订单占比。下表两种方案都按尝试次数统计。看板要用于值班决策且能提供可信实例名单时，优先用第二种。名单来源不可靠时只作趋势参考，单独核对发货流水。

| 条件 | 推荐与取舍 | 验收信号 |
| --- | --- | --- |
| 已有其他机制核实采集完整，只需修复大小实例等权问题 | [按仓加权，5 分钟](../../labs/prometheus-shipment-success-recording/README.md)只需业务计数器，漏采也可能有结果 | 东仓 99%，全失败 0%，无请求无比例 |
| 需要识别整台掉线、单个分类漏报或刚补报 | [核对名单和两类计数，2 分钟](../../labs/prometheus-shipment-ratio-coverage/README.md)需要独立名单和固定标签。异常期主动留空 | 失败计数缺失时即使原始值 100%，正式比例也消失。其他仓独立计算 |

## 接入与核对

1. 在每次调用承运商的结果出口只计一次，启动时把成功和失败都初始化为零。Prometheus 的 `shipment` 抓取任务添加仓和实例标签。基础示例的失败标签是 `failure`，覆盖检查要求 `error`，切换前统一导出契约。避免把同一失败同时记到两类。
2. 将选定的[加权规则](../../labs/prometheus-shipment-success-recording/rules.yml)或[带覆盖检查的规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)加入 `rule_files`。前者查询 `warehouse:shipment_requests_success:ratio5m`。后者还要抓取独立的 `shipment_expected_worker`，把 `warehouse:shipping:coverage` 和 `warehouse:shipping:covered_success_ratio2m` 放在一起读。窗口不同，不直接比较数值。
3. 先核实名单、采集和规则评估正常。覆盖小于 1 显示「采集不全」，覆盖缺失显示「未知」。覆盖为 1 时，确认总请求速率为零才显示「暂无请求」。有请求且成功数为零才显示 0%。关闭跨空值连线和沿用上一值，原始比例只用于排障。
4. 故障时逐个检查应在名单的实例、`up` 和两种结果的样本数，再修复导出或发现配置。让缺失的抓取点移出窗口后重新核对。同一规则重复求值无需重发业务请求。计数器重置交给每条序列的 `rate` 处理。并发重试会增加尝试数，超时后承运商实际受理、订单去重、撤销与补偿应按业务流水核对，监控无法还原缺失的单笔结果。

从仓库根目录运行，准备官方 Prometheus 和 promtool 3.16.0、Python 3 标准库。前两条命令核对[加权样本](../../labs/prometheus-shipment-success-recording/rules.test.yml)和[异常样本](../../labs/prometheus-shipment-ratio-coverage/rules.test.yml)。最后一条启动[本地抓取与查询](../../labs/prometheus-shipment-ratio-coverage/verify_live.py)，约两分半，输出依次为 `missing`、`warming`、`recovered`、`lost-again`，仅第三阶段允许显示东仓 90%。

```sh
promtool test rules labs/prometheus-shipment-success-recording/rules.test.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_live.py
```

## 证据与范围

- 5 分钟加权使用 promtool 3.16.0。保留 [2026-12-07 Debian 13 原始记录](https://github.com/mengxiangsama/middleware-component-lab/commit/c1584c9c6b189a539e4fbcfb720619017711a228)，2026-12-19 在 macOS 26.5 arm64 复跑，均为合成序列求值。
- 2 分钟覆盖检查使用 Prometheus 和 promtool 3.16.0。2026-12-19 同台 Mac 实测[规则与本地 HTTP 抓取](../../labs/prometheus-shipment-ratio-coverage/README.md)。输入为合成计数和固定名单，未接真实承运商、动态控制面、看板或通知。参考[官方记录规则实践](https://prometheus.io/docs/practices/rules/)和[维护记录](../maintenance-log.md)。

如果要查每天的对账任务有没有漏跑，看[发货对账结果时效](shipment-reconciliation-freshness.md)。订单服务少一台却没告警，看[订单服务监控](order-service-monitoring.md)。
