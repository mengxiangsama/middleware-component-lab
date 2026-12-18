# Prometheus 发货成功率的采集完整性检查

**解决什么业务问题？** 东仓两个进程分别成功 98/98 和 1/2，按请求量算是 99%。如果第二个进程还在运行，却漏报失败计数，抓取成功也可能算出 100%。需要让值班人员看到「采集不全」，同时保留其他仓的正常结果。

**建议怎么使用？** 有独立实例名单时，用 [rules.yml](rules.yml) 同时核对目标和业务分类，再展示成功率。只想纠正不同流量的实例等权平均，参阅[发货成功率方案比较](../../docs/scenarios/shipment-success-ratio.md)。

## 最小接入

- 单一环境、单一集群。独立配置源为每个预期实例提供唯一的 `shipment_expected_worker{warehouse="east",instance="a"} 1`。名单抓取要保留成员的 `instance`，示例在可信名单任务上使用 `honor_labels: true`。不能从当前可达的目标反推名单。
- 每个成员只有一条 `up{job="shipment",warehouse="east",instance="a"}`。在同一次抓取中，每次都暴露且只暴露以下两条标准浮点 Counter，无显式时间戳，无额外拆分维度。计数器从零开始，即使没有失败也要报零。仓和实例由抓取配置附加。

```text
# TYPE shipment_requests_total counter
shipment_requests_total{result="success"} 9
shipment_requests_total{result="error"} 1
```

- 在 Prometheus 的 `rule_files` 里加入本目录的 `rules.yml`，保留同组顺序。示例每分钟求值，抓取间隔建议短于一分钟，避免调度抖动使两分钟内样本不足。可运行的名单、抓取配置及查询见 [verify_live.py](verify_live.py) 的 `configure` 和 `exercise`。

## 按仓判断

| 顺序 | 查什么 | 判断依据 |
| --- | --- | --- |
| 1 | `warehouse_instance:shipping:scrapes2m` | 同一成员仅有一个抓取流，当前成功，最近两分钟至少抓到两次且没有失败。保留实际次数 |
| 2 | `warehouse_instance:shipping:paired2m` | 当前同时有成功和失败，窗口恰有两条计数序列，每条样本数都和抓取次数相等。只用此指标的存在性 |
| 3 | `warehouse:shipping:coverage` | 名单内合格数除以预期数。全不合格的仓保留零。无可信名单不能判定完整 |
| 4 | `warehouse:shipping:covered_success_ratio2m` | 逐序列先取速率，再按名单过滤、按仓汇总成功速率除以总速率。只在覆盖为 1 且有流量时展示 |

排障时对照 `warehouse:shipping:raw_success_ratio2m`。原始比例可能沿用窗口内的旧样本。检查失败序列是否仍在、窗口里少了几次，可以在本地 Prometheus 分别查以下表达式。

```promql
shipment_requests_total{job="shipment",warehouse="east",result="error"}
count_over_time(shipment_requests_total{job="shipment",warehouse="east"}[2m])
count_over_time(up{job="shipment",warehouse="east"}[2m])
```

修复导出后，先等缺报点离开左开右闭的两分钟窗口，再看下一次规则求值。冷启动两次完整抓取就可能有值。若 Prometheus 自身停采，`up` 和业务样本一起缺失，按次数比较无法发现所有空档。还要另查名单过期、实例被复用、错误归类、计数冻结和规则评估失败。该检查也无法证明每次发货都记对了。

## 复现和证据

从仓库根目录运行。把[官方 3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)中的 `promtool` 和 `prometheus` 放在本次命令的 PATH，另需 Python 3 标准库。脚本复用[回环服务与进程清理](../prometheus-rules/verify_coverage.py)，只绑定 127.0.0.1 随机端口，临时存储在退出后删除。

```sh
promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_live.py
```

[2026-12-07 旧版](https://github.com/mengxiangsama/middleware-component-lab/commit/d603811af0ebc5df18554e3904028e9bb50d2f90)只用合成序列验证整台漏采等情况。2026-12-19 在 macOS 26.5 arm64、promtool 和 Prometheus 3.16.0、Python 3.13.7 上分两步复验。

1. **规则求值**。旧规则通过原测试，但加入[分类缺失样本](rules.test.yml)后，第 3 分钟仍判东仓覆盖为 1、正式比例为 1。修正后 7 条规则校验通过。东仓从 99% 到覆盖 1/2、正式比例消失，第 6 分钟恢复 99%。另验整台掉线、退役实例、两条速率都能算但只收到 3/4 次失败样本、成功分类缺失、标签错误、重复序列、同一身份两个抓取地址、重置、全失败为 0 和无流量无比例。
2. **真实抓取**。脚本将临时副本的求值间隔调整为 1 秒，每秒抓取一个名单源和两个模拟业务端点，保留原两分钟窗口。通过 HTTP 查询，每阶段连续两次满足下表，两个实例的 `up` 都为 1，西仓正式比例始终为 0.8。

| 阶段 | 东仓失败计数 | 覆盖 | 原始比例 | 正式比例 |
| --- | --- | --- | --- | --- |
| `missing` | 未导出 | 0 | 1 | 无 |
| `warming` | 恢复，窗口内仍有缺口 | 0 | 已低于 1 | 无 |
| `recovered` | 抓取次数对齐 | 1 | 0.9 | 0.9 |
| `lost-again` | 再次漏报 | 0 | 仍有历史速率 | 无 |

本次从开始轮询算起，第 8、11、129、131 秒分别确认上述四个阶段。补报初期的原始比例为 0.948076，再次漏报时仍有 0.901441，两次正式查询都没有东仓样本。具体秒数和过渡值会随抓取时刻变化。

实测只涉及本地采集、规则和查询。没有部署看板、发送通知或自动修复业务数据。

[抓取目标与 up](https://prometheus.io/docs/concepts/jobs_instances/) · [窗口函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [向量匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [上游测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml)
