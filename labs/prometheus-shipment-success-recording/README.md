# Prometheus 记录规则：按请求量计算各仓发货成功率

## 这个组件在项目中解决什么问题

东仓两个 Pod 分别处理 98 和 2 个请求。忙的全成功，少的只成功 1 个；平均两个 Pod 的成功率会给 75%，而真实合计为 99/100。成功率应由各仓成功量和请求量相除；无流量不应显示为 0% 失败。用记录规则把统一口径提供给看板和告警。

如果有进程掉线，或只漏报失败分类，先查[发货成功率方案比较](../../docs/scenarios/shipment-success-ratio.md)。本例的失败标签为 `failure`，带覆盖检查的示例约定为 `error`。

## 怎么使用

1. 每次请求只给 `shipment_requests_total{warehouse,result}` 的对应分类加一。实例标签由目标发现或采集添加；同一组里成功/失败两个分类宜预初始化为 0，使“有流量但全部失败”有清楚的分子 0。不要把运单号放进指标标签。
2. 在同一规则组里先按每条 Counter 算 `rate`，再按仓分别汇总总请求和成功请求。后置规则将两项相除，并过滤总请求速率为零的仓。以 0–1 的比例保存，显示侧转百分比。
3. 把 [rules.yml](rules.yml) 放进 Prometheus 配置的 `rule_files`，统一看板和告警查询 `warehouse:shipment_requests_success:ratio5m`。现行示例只用 `warehouse`；多租户或分环境的真实库还应保留相应标签，避免跨范围合并。规则从部署后开始产生，不会自动补历史。

从仓库根目录用真实 [promtool 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 校验和运行合成时序测试，不需要 Docker：

```sh
promtool check rules labs/prometheus-shipment-success-recording/rules.yml
promtool test rules labs/prometheus-shipment-success-recording/rules.test.yml
```

| 合成仓 | 真实 PromQL 求值 |
| --- | --- |
| 东仓，每分钟忙 Pod 98/98、静 Pod 1/2 | 请求加权结果 0.99；简单平均仅 0.75 |
| 北仓，有请求且全失败 | 比例为 0 |
| 西仓， 两个结果都明确报零 | 总速率为 0，比例不产出 |

实际用 Debian 13 x86_64 上的官方 promtool 3.16.0，三个记录规则通过校验，测试验证上述结果且西仓不生成比例。仅实测固定样本和规则求值，不涵盖真实抓取、监控标签缺失、规则历史回填或告警送达。

参考：[官方记录规则命名与比率](https://prometheus.io/docs/practices/rules/) · [规则测试文档](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [Prometheus 官方测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml)
