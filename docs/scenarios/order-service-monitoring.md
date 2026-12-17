# 订单服务少了一台，为什么监控还全绿？

**解决什么业务问题？** 订单服务应有 A、B 两台。A 从服务发现中消失后，查询只剩 B 的 `up=1`。此时查不到任何 `up == 0` 的实例，值班人员仍需知道 A 的指标是否恢复采集。

**建议怎么使用？** 先问清楚两件事。哪些实例必须在场，恢复指的是抓取成功还是能接单？固定双实例且要求持续覆盖时，保留一份独立于服务发现的预期名单，逐台扣除抓取成功者。连续两分钟未确认的实例各报一条。A 重新登记却返回 503 时，延续同一次告警，直到抓取成功。

| 需求 | 选法和取舍 | 验证依据 |
| --- | --- | --- |
| 固定的实例不能静默消失 | [按预期名单核对](#orders-coverage)，缺失和失败共用计时。换名或缩容要同步维护预期 | Prometheus 3.16.0，2026-12-17 [回环实测](../../labs/prometheus-rules/README.md#orders-coverage) |
| 经常扩缩容且需要指出缺哪一台 | [独立动态名单](#dynamic-roster)，多一个可信名单端点；端点不可用时覆盖未知 | Prometheus 3.16.0，2026-12-17 [真实抓取联调](../../labs/prometheus-rules/README.md#dynamic-roster) |
| 接口正常但名单可能过期或少传成员 | [核对快照时间、应有数和成员](#roster-snapshot)，要求发布方提供完整性凭据 | Prometheus 3.16.0，2026-12-17 [空表过期和补齐后的联调](../../labs/prometheus-rules/README.md#roster-snapshot) |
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

<a id="dynamic-roster"></a>
## 扩容名单和服务发现不同时更新，怎样判断缺谁？

**推荐：** 分开记录“当前应该在场”和“实际抓取成功”。由伸缩控制面在新实例过了业务允许的预热期、应当提供服务时，将它加入预期名单。批准退役后，从名单移除，再等发现收敛。不要从同一服务发现或已有的 `up` 反推预期名单，否则漏登记的实例无法被发现。固定双实例用前面的规则更简单；只关心总容量时可以比较期望副本与成功抓取数，但数量相同不保证成员正确。

1. 接一个独立的名单指标端点，一次 200 返回完整名单。每个应在场的实例发布 `orders_expected_instance{order_instance="orders-a"} 1`；参照[抓取与重标配置](../../labs/prometheus-rules/verify_roster.py)，将其映射为与业务 `up` 对应的稳定 `instance`。不能确认名单完整时返回失败，不返回伪造的 200 空名单。只有确知缩到零才发布空名单。能连通但一直返回旧名单时，改用[核对快照的规则](#roster-snapshot)，另由发布端防止回退。
2. 配置 `orders` 抓业务目标、`orders-roster` 抓预期名单，加载[动态规则](../../labs/prometheus-rules/roster.yml)；不要再用固定规则对同一批目标重复告警。连续两分钟未确认才 firing，实际延迟还要加上名单传播、抓取和评估间隔。
3. 实例未确认时查发现与该实例的指标 HTTP 状态。名单端点失联时单独报覆盖未知，依赖它的实例告警会退出，**不等于实例已恢复**。如果要发恢复通知，接收端应同时核对名单有效与抓取成功；本轮未联调通知。

把[官方 Prometheus 和 promtool 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 放入 PATH，在仓库根运行，预留约三分钟：

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_roster.py
```

查阅[真实抓取联调与环境](../../labs/prometheus-rules/README.md#dynamic-roster)及[固定时钟回归](../../labs/prometheus-rules/roster.test.yml)。本轮使用真实 Prometheus 与回环 HTTP，名单和订单目标为合成数据。未接 Kubernetes、Nacos、生产名单、多集群、通知链路，也未验证实例 ID 复用。[官方集合运算](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [抓取与指标重标](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/configuration.md)。

<a id="roster-snapshot"></a>
## 名单接口一直返回 200，空表代表真的缩到零吗？

**解决什么业务问题？** 订单服务扩了 B，名单服务却一直重放上次缩容的空表。现有实例 A 抓取成功，名单接口也通，普通动态规则看不到 B。[对照样本](../../labs/prometheus-rules/roster.test.yml)中，旧空表已六分钟，仍没有告警。

**建议怎么使用？** 如果名单可能经过缓存，先核对最后一次成功核验的时间和应有条数，再判断缺谁。伸缩控制面必须能提供权威的完整快照。实例固定时可直接用[固定名单](#orders-coverage)。若上游已能保证旧表必报错、每次成功响应都完整，[普通动态规则](#dynamic-roster)的接入成本更低。

1. 伸缩流程在预热结束或批准缩容后核对全量成员。一次发布核验时间、独立取得的应有数和实例 ID。读取时取同一版，重复读取沿用原核验时间。只有重新核验成功才推进时间，即使成员没有变化。禁止在抓取时用当前时间给旧表续期。
2. 在同一环境用一个稳定的 `orders-roster` 目标，保留成员的 `order_instance` 标签。用[快照规则](../../labs/prometheus-rules/roster-snapshot.yml)替换普通动态规则，移除上节的标签改写。业务 `up{job="orders"}` 继续用稳定的 `instance`。见[指标格式、配置和运行结果](../../labs/prometheus-rules/README.md#roster-snapshot)。
3. 查 `orders:roster_snapshot_valid`。值为 1 才能按成员核对，声明 0 且无成员表示已确认缩到零。值为 0 表示覆盖未知，此时实例告警退出也不能报恢复。先查时间、完整性和端点，再从权威源重取整版。指标本身查不到时另查规则加载和监控健康。
4. 名单持续无效两分钟报 `OrdersRosterSnapshotUnknown`。恢复有效后仍缺 B，`OrdersRosterTargetUnconfirmed` 从头等两分钟。B 留在有效名单中时，重回发现却返回 503 仍延续同一次告警，抓取成功后解除。名单和发现可先后更新，短暂交错由等待期吸收。两种告警都可能停在 pending，值班看板应直接显示有效性。

把同一份 [Prometheus 3.16.0 原生发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)的两个命令放进 PATH，准备 Python 3.11+，在仓库根运行，预留六分钟。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_snapshot.py
```

2026-12-17，[真实回环抓取](../../labs/prometheus-rules/verify_snapshot.py)使用 Prometheus 3.16.0 和合成 HTTP 目标。[固定时钟用例](../../labs/prometheus-rules/roster-snapshot.test.yml)单独核对 180 秒边界、重复 ID 和计时重置。示例假设时钟同步、单一发布者，不能识别同数换错人、上游伪造新时间或有效期内的旧版回放。未接真实伸缩平台、接单探测或消息通知。监控只读，不自动补建实例或重试订单。
