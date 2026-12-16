# 订单服务少了一台，为什么监控还全绿？

**解决什么业务问题？** 订单服务应有 A、B 两台。A 从服务发现中消失后，查询只剩 B 的 `up=1`。此时查不到任何 `up == 0` 的实例，值班人员仍需知道 A 的指标是否恢复采集。

**建议怎么使用？** 先问清楚两件事。哪些实例必须在场，恢复指的是抓取成功还是能接单？固定双实例且要求持续覆盖时，保留一份独立于服务发现的预期名单，逐台扣除抓取成功者。连续两分钟未确认的实例各报一条。A 重新登记却返回 503 时，延续同一次告警，直到抓取成功。

| 需求 | 选法和取舍 | 验证依据 |
| --- | --- | --- |
| 固定的实例不能静默消失 | [按预期名单核对](#orders-coverage)，缺失和失败共用计时。换名或缩容要同步维护预期 | Prometheus 3.16.0，2026-12-17 [回环实测](../../labs/prometheus-rules/README.md#orders-coverage) |
| 只追踪仍在抓取的目标，实例允许随时退出 | [已有失败规则](../../labs/prometheus-rules/alerts.yml)只看 `up == 0`，免维护名单，目标消失后可能解除 | promtool 3.16.0，2026-12-17 [样本回归](../../labs/prometheus-rules/alerts.test.yml)，含短故障与等待重置 |
| 指标能抓到，但发布后订单接口能否接流量 | [Blackbox Exporter 探测就绪地址](../../labs/prometheus-blackbox-http/README.md)，额外部署探测器。用 `probe_success` 判断该端点 | 2026-11-24，Prometheus 3.16.0 + Blackbox Exporter 0.29.1，[模拟就绪端点](../../labs/prometheus-blackbox-http/verify.py)返回 503 时抓取仍成功 |
| 两台同时报错只想收一条通知 | [Alertmanager 分组](../../labs/alertmanager-webhook/README.md)会增加等待，需保留每条实例标签 | 2026-11-24，Prometheus 3.16.0 + Alertmanager 0.35.0，[本地 Webhook](../../labs/alertmanager-webhook/verify.py)收到合并触发与恢复。使用的是该实验自己的规则 |

<a id="orders-coverage"></a>
## 固定双实例怎样接入和核对

1. 在 Prometheus 的 `orders` 抓取任务中给两个目标分别设置稳定的 `instance`，例如 `orders-a`、`orders-b`。在独立的[规则文件](../../labs/prometheus-rules/coverage.yml)中维护预期 ID，并在 `rule_files` 加载它。若重叠部署原有的抓取失败规则，同一故障可能收到两份告警。
2. [运行脚本](../../labs/prometheus-rules/verify_coverage.py)用 Python 3.11+ 模拟两个指标端，原子替换发现文件，让真实 Prometheus 抓取、求值。安装同一份 [3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)的 `prometheus` 和 `promtool` 到命令搜索路径后，在仓库根运行，预留约三分钟。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 labs/prometheus-rules/verify_coverage.py
```

3. 对照 `up{job="orders"}` 和 `ALERTS{alertname="OrdersScrapeUnconfirmed"}`。A 消失后只剩 B 为 1，A 从 pending 进入 firing。A 回来但抓取失败时为 0，告警的 `activeAt` 不变。两台都为 1 后告警清空。见[关键输出与排查](../../labs/prometheus-rules/README.md#orders-coverage)和[双实例同时消失的样本](../../labs/prometheus-rules/coverage.test.yml)。
4. 发现配置重复发布同一名单时，预期 ID 不变。缺目标先核对发布配置和标签，再恢复发现。抓取失败则排查指标端，交给下一次抓取重试。告警不执行订单补偿，无法据此判断[订单是否应关闭](order-unpaid-timeout.md)。

仅覆盖一个环境，每个 ID 对应一台。两个目标并发复用同一 ID 时，任一个成功就可能掩盖故障。弹性扩缩容、多集群同名实例、监控自身停机以及新规则到值班平台的投递均未验证，见[待办](backlog.md)。判断能否实际下单还需要业务请求证据。
