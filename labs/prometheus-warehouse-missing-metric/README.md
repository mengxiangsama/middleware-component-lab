# Prometheus：把仓库空队列与指标缺失分开

## 解决什么问题，怎么使用

运营看到某发货 Worker 的积压单量为 0，应该表示它确实报告了空队列；某 Worker 不再上报则是未知，不能自动填 0。这里用一份独立的「预期存在的仓库 Worker」清单来对照实际样本。持续缺失两分钟才提示；同仓其他 Worker 正常并不能盖住它。

需要真实 Prometheus `promtool` 3.16.0。安装官方发布中对应平台的二进制并按官方校验和校验；无需 Docker 或辅助服务。从仓库根目录运行：

```sh
promtool check rules labs/prometheus-warehouse-missing-metric/rules.yml
promtool test rules labs/prometheus-warehouse-missing-metric/rules.test.yml
```

## 接入步骤

1. 从独立配置或控制面导出 `warehouse_expected_worker{warehouse,worker}=1`，不要与被监控 Worker 共用唯一的采集生存来源。退役 Worker 从预期清单移除，对预期清单本身另做告警。
2. Worker 应持续导出 `warehouse_pending_orders{warehouse,worker}`，队列空时明确导出 0。两侧需有一致的稳定标识；给测试数据添加 namespace/tenant 后，分组和匹配标签都要覆盖这些作用域。
3. 规则用 `unless on(warehouse,worker)` 保留预期存在但实测找不到的行；判断的是是否有样本而非数值真假。确认 dashboard 也保留未知状态，不无条件补 0。
4. 用 `for: 2m` 阻止瞬时缺失报警；窗口按业务调整。测试在 2 分钟处显式输入 `stale`，所以规则立即看不到该序列。真实抓取与服务发现的失效标记、回看窗口和求值间隔会影响多久被观察到。

## 如何核对

| 时间 | A 的指标/规则 | B |
| --- | --- | --- |
| 1m | 明确为 0，不算缺失 | 5 |
| 2m | A 标记 stale，缺失规则返回 A | 5 |
| 3m | A 告警等待中 | 5 |
| 4m | 仅 A 触发告警 | 5 |
| 5m | A 重新上报 0，告警解除 | 5 |

2026-12-04 原版用真实 `promtool` 求值器验证合成时间序列，未联调采集器、Alertmanager、通知送达或生产数据。

[Prometheus 规则测试](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [集合运算](https://prometheus.io/docs/prometheus/latest/querying/operators/#logical-set-binary-operators) · [官方测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml) · [3.16.0 官方发布](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)

<a id="queue-depth"></a>
## 两路都报零，能判定没有待发订单吗？

不能只查指标是否存在。[常驻进程积压看板](../../docs/scenarios/shipment-reconciliation-freshness.md#queue-depth)约定每个仓的每个 Worker 只有一个当前数量。将 [rules.yml](rules.yml) 加载到 Prometheus，保持组内规则顺序。看板以独立预期名单为底表，按 `warehouse,worker` 匹配以下结果。

| 查询 | 处理 |
| --- | --- |
| `warehouse_worker:pending_orders_checked` | 仅显示唯一且为非负有限整数的深度，明确为 0 才显示空队列 |
| `warehouse_worker:pending_metric_invalid` | 值为 1 表示有样本但不可用，查采集端占位值、重复目标及标签变更 |
| `warehouse_worker:pending_metric_missing` | 值为 1 时查是否停止暴露，原两分钟缺失告警继续适用 |

先在原始序列上计数，再筛选可显示值。即使两个来源都是零也不能折叠成一条正常记录。修复采集后下一次成功求值自动恢复，不需要手工补零。异常值没有新增告警。名单缺失、持续暴露旧整数或相同标签在采集前已合并都不能靠本规则识别。真实分片需把分片纳入预期身份再汇总，不能直接套用。

### 本机抓取与恢复

在 PATH 准备同版 prometheus 和 promtool，使用 Python 3.13 标准库。从仓库根运行前面的规则检查，再运行 [verify_live.py](verify_live.py)。

```sh
python3 -B labs/prometheus-warehouse-missing-metric/verify_live.py
```

2026-12-25，macOS 26.5 arm64、Python 3.13.7、Prometheus 3.16.0。规则检查 4 条通过，原 promtool 告警时间线回归通过。脚本复用[本地启动器](../prometheus-rules/verify_coverage.py)，仅回环动态端口和临时 TSDB，测试副本把规则间隔从一分钟改为一秒。两个目标抓取均正常，按查询 API 核对 A 的原始值、规则结果和 B 的数量，最后八行如下。

```text
empty orders_checked b=5
negative metric_invalid b=5
fraction metric_invalid b=5
nan metric_invalid b=5
infinite metric_invalid b=5
duplicate metric_invalid b=5
absent metric_missing b=5
recovered orders_checked b=5
```

A 依次上报 0、−1、1.5、NaN、+Inf、不同来源的两个 0、无此序列、单个 0。B 始终为 5。该实验未等待两分钟通知，也没有接入真实队列或仪表盘。[比较和集合运算](https://prometheus.io/docs/prometheus/latest/querying/operators/) · [floor 函数](https://prometheus.io/docs/prometheus/latest/querying/functions/) · [上游测试原文](https://raw.githubusercontent.com/prometheus/prometheus/v3.16.0/cmd/promtool/testdata/unittest.yml)

<a id="roster-switch"></a>
## 清单发布时换了实例，积压缺报告警还能按时触发吗？

[发货对账监控](../../docs/scenarios/shipment-reconciliation-freshness.md#roster-switch)里，原规则的 unless 会保留左侧清单的 instance 等来源标签。旧版[时间线测试](rules.test.yml)在第 1 分钟得到新旧两条缺报记录，第 2 分钟没有触发告警。新来源的等待计时开始得更晚。

在[记录规则](rules.yml)中只对值为 1 的预期清单按 warehouse、worker 做 group，然后再判断是否缺报。任一副本声明存在就纳入预期。真实积压仍要求唯一有效样本，不能把两条业务数据合并成正常值。若来源观点冲突，陈旧副本可能延长缺报告警。退役时应让所有副本撤销预期。部署前核对下游按 instance 分派的路由，切换规则本身可能改变既有告警身份。

在 PATH 放置同版 Prometheus 和 promtool，从仓库根运行文首两条命令和[本机抓取脚本](verify_live.py)：

~~~sh
python3 -B labs/prometheus-warehouse-missing-metric/verify_live.py
~~~

2026-12-28，macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0。4 条规则语法通过，原有及新增时间线连续三次通过。第 1 分钟只有一条缺报记录，第 2 分钟触发，第 3 分钟恢复上报 0 后解除。

真实回环服务每秒抓取和求值，保留完整两分钟等待。合成清单通过 replica 标签依次模拟旧副本、双副本、新副本，API 核对三阶段及触发时 activeAt 一致。恢复上报后活动告警清空。原八种样本检查也通过。

~~~text
handover old -> both -> new: same activeAt, firing=1, recovered=0
~~~

未验证真实队列、服务发现切换、Alertmanager 分组或通知送达。

[告警身份与计时](https://raw.githubusercontent.com/prometheus/prometheus/v3.16.0/rules/alerting.go) · [集合运算](https://raw.githubusercontent.com/prometheus/prometheus/v3.16.0/docs/querying/operators.md) · [上游用例](https://raw.githubusercontent.com/prometheus/prometheus/v3.16.0/cmd/promtool/testdata/unittest.yml)
