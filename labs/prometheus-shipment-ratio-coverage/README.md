# Prometheus：采集只剩一半时，不把发货成功率显示成 100%

**解决什么问题：** 东仓两个发货 Worker 分别成功 98/98、1/2，整体成功率 99%。后一个 Worker 失去采集后，剩下样本仍能算出 100%，但这不代表业务好转。另一个仓采集正常、请求数为零，应该显示「暂无请求」，不能和采集异常混在一起。

**怎么使用：** 由独立配置或控制面提供 `shipment_expected_worker{warehouse,instance}=1` 作为应采集名单，不能从当前可达目标反推。比率仅纳入该名单中的实例。以覆盖率作为另一项指标，再用 `covered_success_ratio2m` 展示数据完整且有请求的比例：

1. 规则按仓和实例匹配 `up`，要求当前抓取成功、最近两分钟的抓取样本够两份且没有失败，同时请求计数器能被计算速率。这里假定每分钟抓取一次，所有业务结果计数器启动时初始化（无成功也应导出 0），实际接入要对齐间隔和标签。
2. 计算合格实例数 / 期望实例数。覆盖不全显示「采集不全」并抑制正式比例；覆盖完整且没有请求显示「暂无请求」。对名单数据源本身断流、部分业务指标漏报和多集群标签冲突另做监测，这条规则不能单独证明数据完整。
3. 聚合先加成功数和总请求数，再相除；原始比例可用于诊断，不当完整达标证据。

```sh
promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
```

依赖真实 Prometheus `promtool` 3.16.0。测试覆盖 2 分钟东仓 99% 和西仓健康无请求；4 分钟东仓仅 1/2 可用，原始比率 100% 但正式比例不显示；5 分钟目标离开发现仍为 1/2。已退役、无名单匹配的高流量样本不干扰统计。实测仅是 PromQL 和合成 `up`/计数器时间序列，没有部署抓取、看板或报警，不改变用户实际监控。

[Prometheus 抓取目标及 up](https://prometheus.io/docs/concepts/jobs_instances/) · [记录规则测试](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [PromQL 集合运算](https://prometheus.io/docs/prometheus/latest/querying/operators/#logical-set-binary-operators) · [上游规则测试范例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml)
