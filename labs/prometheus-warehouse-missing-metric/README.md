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
2. Worker 应持续导出 `warehouse_pending_orders{warehouse,worker}`，队列空时明确导出 0。两侧需有一致的稳定标识；给测试数据添加 namespace/tenant 后，匹配标签也要覆盖这些作用域。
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

用真实 `promtool` 求值器验证合成时间序列，未联调采集器、Alertmanager、通知送达或生产数据。

[Prometheus 规则测试](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [集合运算](https://prometheus.io/docs/prometheus/latest/querying/operators/#logical-set-binary-operators) · [官方测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml) · [3.16.0 官方发布](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)
