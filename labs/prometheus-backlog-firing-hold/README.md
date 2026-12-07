# Prometheus：短暂恢复时，已触发的发货积压告警先别解除

**解决什么问题？** 出库重试积压在阈值附近抖动。告警已经触发，某次采样看到 0 或序列暂时消失后立刻解除，下一轮又重新计时。值班员可能收到反复恢复或以为积压已经处理。

**怎么使用？** `for` 控制首次触发前需连续满足多久；`keep_firing_for` 控制**已经触发**后暂时不再满足条件时多保留多久。它不会把未触发的 pending 推成告警，也不能把采集缺失当作真实恢复。设置收敛时间时权衡误恢复和真正恢复的滞后；监控缺失仍应有单独规则。

```yaml
- alert: WarehouseBacklogHold
  expr: warehouse_retry_backlog > 0
  for: 2m
  keep_firing_for: 2m
```

## 最小验证

将官方 Prometheus v3.16.0 中的 `promtool` 加入 PATH，从仓库根运行：

```sh
promtool test rules labs/prometheus-backlog-firing-hold/verify.yml
```

| 采样阶段（每分钟求值） | 观察 |
| --- | --- |
| 第 1 分钟积压，随后第 2 分钟回 0 | 曾 pending，但未触发，连续计时重置 |
| 第 5 分钟已触发，第 6 分钟回 0、第 7 分钟又积压 | 普通规则解除，保持规则持续触发 |
| 从第 8 分钟再次回 0 | 保持规则到第 10 分钟解除 |
| 第 13 分钟已触发，第 14 分钟收到 stale | 普通规则马上解除；保持规则到第 16 分钟才解除，这仍不是恢复的证据 |

这里只在 promtool 合成时间线上比较规则状态，没测试 Alertmanager、实际抓取、投递和告警策略。[Prometheus 告警规则](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) · [测试格式](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [v3.16.0 上游实现](https://github.com/prometheus/prometheus/blob/v3.16.0/rules/alerting.go)
