# 订单服务少了一台，为什么监控还全绿？

**解决什么业务问题？** 订单服务应有 A、B 两台。A 从服务发现中消失后，查询只剩 B 的 `up=1`。此时查不到任何 `up == 0` 的实例，值班人员仍需知道 A 的指标是否恢复采集。

**建议怎么使用？** 先问清楚两件事。哪些实例必须在场，恢复指的是抓取成功还是能接单？固定双实例且要求持续覆盖时，保留一份独立于服务发现的预期名单，逐台扣除抓取成功者。连续两分钟未确认的实例各报一条。A 重新登记却返回 503 时，延续同一次告警，直到抓取成功。

| 需求 | 选法和取舍 | 验证依据 |
| --- | --- | --- |
| 固定的实例不能静默消失 | [按预期名单核对](#orders-coverage)，缺失和失败共用计时。换名或缩容要同步维护预期 | Prometheus 3.16.0，2026-12-17 [回环实测](../../labs/prometheus-rules/README.md#orders-coverage) |
| 经常扩缩容且需要指出缺哪一台 | [独立动态名单](#dynamic-roster)，多一个可信名单端点；端点不可用时覆盖未知 | Prometheus 3.16.0，2026-12-17 [真实抓取联调](../../labs/prometheus-rules/README.md#dynamic-roster) |
| 接口正常但名单可能过期或少传成员 | [核对快照时间、应有数和成员](#roster-snapshot)，要求发布方提供完整性凭据 | Prometheus 3.16.0，2026-12-17 [空表过期和补齐后的联调](../../labs/prometheus-rules/README.md#roster-snapshot) |
| 生产与预发有同名订单实例 | [按环境和实例核对](#roster-environment)，每个环境各需一个名单源和稳定的环境标签 | Prometheus 3.16.0，2026-12-18 [回环对照](../../labs/prometheus-rules/README.md#roster-environment) |
| 同一环境多集群重名，或同号换址短暂重叠 | [按集群和唯一抓取地址核对](#roster-cluster)，各集群独立维护名单，地址重叠期间保留未确认状态 | Prometheus 3.16.0，2026-12-18 [同名隔离与换址](../../labs/prometheus-rules/README.md#roster-cluster) |
| 只追踪仍在抓取的目标，实例允许随时退出 | [已有失败规则](../../labs/prometheus-rules/alerts.yml)只看 `up == 0`，免维护名单，目标消失后可能解除 | promtool 3.16.0，2026-12-17 [样本回归](../../labs/prometheus-rules/alerts.test.yml)，含短故障与等待重置 |
| 指标能抓到，但发布后订单接口能否接流量 | [Blackbox Exporter 探测就绪地址](../../labs/prometheus-blackbox-http/README.md)，额外部署探测器。用 `probe_success` 判断该端点 | 2026-11-24，Prometheus 3.16.0 + Blackbox Exporter 0.29.1，[模拟就绪端点](../../labs/prometheus-blackbox-http/verify.py)返回 503 时抓取仍成功 |
| 单集群内一个实例有两个抓取地址，批准名单仍然有效 | [按唯一目标核对告警与工单](#approved-handover)，要额外保留抓取地址标签 | 2026-12-21，[双址重叠和新址恢复](../../labs/alertmanager-webhook/README.md#approved-handover) |
| 实例仍缺失却收到恢复，或名单不可核实 | [动态名单工单复核](#roster-ticket)，增加一次抓取证据查询 | 2026-12-18，[Prometheus、Alertmanager 与本地工单](../../labs/alertmanager-webhook/README.md#roster-ticket) |
| 告警写工单后返回 500，恢复又复发 | [按每次故障记工单](#ticket-retry)，接收端需保存状态 | 2026-12-18，固定名单规则经 Prometheus 3.16.0、Alertmanager 0.35.0 [投递至本地 SQLite](../../labs/alertmanager-webhook/README.md#ticket-retry) |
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

固定名单示例仅覆盖一个环境，每个 ID 对应一台。两个目标并发复用同一 ID 时，任一个成功就可能掩盖故障。弹性伸缩见[动态名单](#dynamic-roster)，生产与预发同名见[分环境核对](#roster-environment)。同环境跨集群重名见[逐集群核对](#roster-cluster)。本机 Prometheus 停机见[监控链路心跳](#watchdog-outage)；整机故障和实际值班平台仍在[待办](backlog.md)。判断能否实际下单还需要业务请求证据。

<a id="ticket-retry"></a>
## 订单采集告警已开单却回了 500，怎样防止重复处置？

**推荐。** 固定两台实例且接收端负责记工单时，按来源、完整标签和 `startsAt` 记一次故障。只需合并提醒可用上表的分组示例，省去工单存储。只看分组键会漏掉同组的第二台或下一次故障。支付平台重投请查[支付回调](payment-notify-idempotency.md)，两种回调的业务键不同。

1. Prometheus 加载[固定名单规则](../../labs/prometheus-rules/coverage.yml)，识别 A 消失而 B 抓取正常的情况。[Alertmanager 路由](../../labs/alertmanager-webhook/alertmanager.yml)负责合并、投递和发送恢复。按[运行脚本](../../labs/alertmanager-webhook/verify_tickets.py)配置两端地址。
2. Webhook 逐条读取告警状态，在[接收函数](../../labs/alertmanager-webhook/tickets.py)中对整批执行 SQLite 事务。提交后应答，重复触发不新增，恢复只关闭同一事件。恢复先到时保留记录，防止迟到的触发又开单。来源和标签要稳定，不能把故障时间从接收时间反推。
3. Python 3.11+ 含 sqlite3，PATH 提供 Prometheus 与 promtool 3.16.0、Alertmanager 与 amtool 0.35.0。从仓库根运行 `python3 -B labs/alertmanager-webhook/verify_tickets.py`，核对 500 后 204 的新增数依次为 1、0，复发新增 1，最终两单都关闭。另运行 `python3 -B labs/alertmanager-webhook/test_tickets.py`，核对[四项接收端测试](../../labs/alertmanager-webhook/test_tickets.py)通过。
4. [2026-12-18 运行记录与恢复边界](../../labs/alertmanager-webhook/README.md#ticket-retry)使用真实 Prometheus、Alertmanager 和 SQLite 3.50.4，指标及本地工单接收端由 Python 提供。旧通知乱序是直接重放，八路并发与混合分组为构造输入。持续投递失败要核对投递记录和工单，不能仅凭无告警关单。动态名单见[独立工单复核](#roster-ticket)。真实值班平台、短信送达与人工确认未联调。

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

<a id="roster-environment"></a>
## 预发的 orders-a 在线，为什么生产同名实例消失却没有告警？

**解决什么业务问题？** 同一台 Prometheus 汇集生产和预发两套订单指标。仅按 `instance` 扣除抓取成功者，预发的 A 会替生产的 A 抵消告警。把两份名单交给单环境快照规则又会被判为多来源，无法指出缺哪台。

**建议怎么使用？** 两个环境各有一份可信名单、且环境内实例名唯一时，用 `(environment, instance)` 确认覆盖。名单是否可信也按环境分别判断。已有独立 Prometheus 且只在各自环境内求值时，继续用[单环境快照](#roster-snapshot)更简单。实例固定且不伸缩可选[固定名单](#orders-coverage)，前提仍是求值范围内 ID 唯一。

1. 在 Prometheus 的 `orders` 文件发现和 `orders-roster` 抓取配置中都设置目标标签 `environment`。示例预设 `prod` 和 `stage`，每个环境一个名单源。把[多环境规则](../../labs/prometheus-rules/roster-environment.yml)放入 `rule_files`，替换同范围的单环境规则。名单发布者沿用[快照字段](#roster-snapshot)，只在重验成功后刷新时间。预期环境集合单独维护，新增环境时也要修改规则。
2. 先看 `orders:env_roster_valid`。某环境为 0 时，只暂停该环境的逐台判断，持续两分钟报 `OrdersEnvRosterUnknown`。检查名单目标、时间、条数和成员，重取整版后再判断谁缺席。此时消失的实例告警不能当作恢复。有效空名单可确认缩到零。
3. 有效环境持续两分钟缺少成功抓取时，按环境和实例报 `OrdersEnvTargetUnconfirmed`。先核对发现标签，再恢复对应服务。重回发现却报 503 时原计时继续，同名预发实例成功也不能解除生产告警。下游分组与静默需要保留环境维度。

在仓库根运行下列命令，需要 Python 3.11+ 和 [Prometheus 3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)中的 `prometheus`、`promtool` 在 PATH。预计三分钟。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_environment.py
```

2026-12-18 在 macOS 26.5 arm64 上，[真实回环抓取](../../labs/prometheus-rules/verify_environment.py)复现按名称漏报，验证生产缺失、预发名单故障各自计时、生产 503 后恢复和单边缩到零。[固定时钟样本](../../labs/prometheus-rules/roster-environment.test.yml)另验两边同名同时缺失、整份名单源消失和重复来源。见[接入、输出和边界](../../labs/prometheus-rules/README.md#roster-environment)。

两个环境和业务端点均为合成输入。未接真实 Pod 控制面、接单接口或告警投递。同一环境内跨集群重名请改用[分集群名单与唯一地址核对](#roster-cluster)。身份来源不可靠、同数错人或名单在有效期内回退时，仅凭这些指标无法核实真实成员。

<a id="roster-cluster"></a>
## 生产东区和西区都有 orders-a，为什么少了一台还全绿？

**解决什么业务问题？** 生产东区的订单实例消失，西区同名实例仍能抓到。只按环境和实例名去掉成功目标，会把东区的缺口一起抹掉。滚动换址还可能在同一集群短时间内看到两个同号地址，其中一个成功就解除告警会过早。

**建议怎么使用？** 一台 Prometheus 监控多个集群，而且每个逻辑实例应当只有一个抓取地址时，按环境、集群分别验证名单，再按 `(environment, cluster, instance)` 确认唯一成功抓取。不同集群各自独立求值可继续用[单环境快照](#roster-snapshot)。若同号本来就有多个合法副本，先为每个成员分配稳定 ID，或另设副本数目标，直接套用本例会误报。

1. 在发现和名单两侧提供可信的环境与集群标签。用[分集群规则](../../labs/prometheus-rules/roster-cluster.yml)替换同范围的覆盖规则，单独维护应监控的集群清单。业务抓取额外保留地址标签 `scrape_target`，详见[抓取配置与排查查询](../../labs/prometheus-rules/README.md#roster-cluster)。
2. 先查 `orders:cluster_valid`。值为 0 时恢复该集群的名单发布和抓取，持续两分钟报 `OrdersClusterRosterUnknown`。名单失效会撤下该集群的逐台告警，此时不能据此关工单。名单修好后按新结果重新计时，别的集群继续独立判断。
3. 名单有效时，一台应到实例缺席、抓取失败或有多个地址都算未确认。持续两分钟报 `OrdersClusterTargetUnconfirmed`。逐个核对发现地址与发布计划，等旧地址确实退出、唯一地址抓取成功，再确认恢复。告警键保留集群和实例，地址留在原始指标上。监控不主动删目标、回滚发布或补订单。

Python 3.11+ 与 [Prometheus 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 中的两个命令在 PATH 时，在仓库根执行，预留三至四分钟。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/prometheus-rules/verify_cluster.py
```

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、Prometheus 3.16.0。[真实回环抓取](../../labs/prometheus-rules/verify_cluster.py)中生产东区实例消失，西区名单返回 503，各自等满两分钟触发，预发东区没有告警。生产东区先是一个地址返回 503，随后两个地址一好一坏，最后两者均成功，原告警起点不变。仅剩一个成功地址才恢复。[固定时钟回归](../../labs/prometheus-rules/roster-cluster.test.yml)另验同时缺员、名单故障和标签缺失。目标与名单均为合成输入，未接真实集群控制面、接单接口、Alertmanager 或外部工单，不能证明新地址仍是原 Pod。

<a id="roster-authority"></a>

## 名单两边都是两台，但 B 被换成 C，为什么不能当作有效？

**比较批准版号与精确实例集合，不只比数量和核验时间。** 独立批准源指定 A/B，发现层名单给 A/C 时，覆盖未知；版本回退但成员没变也不能通过。两边核实后才对未确认唯一抓取的 B 单独告警。当前规则需先给业务作业[保留抓取地址](#approved-handover)。固定名单更简单；多环境要按环境分别做同样核对。

[配置与运行](../../labs/prometheus-rules/README.md#roster-authority) · [PromQL](../../labs/prometheus-rules/roster-authority.yml) · [规则单测](../../labs/prometheus-rules/roster-authority.test.yml) · [真实抓取断言](../../labs/prometheus-rules/verify_authority.py)。Prometheus 3.16.0 实测等量错人、旧版、独立源掉线和真实空名单。原实验未接线上控制面或通知。通知投递与本地工单另见[复核流程](#roster-ticket)。

<a id="approved-handover"></a>
## 订单实例换址时一好一坏，批准名单没变，为什么告警消失却关不了工单？

**建议先确认同号能否同时有多个地址。** 如果两个独立名单都要求 B 在场，且 B 应只有一个地址，告警和工单都应核对唯一成功抓取。旧址 503 加新址 200，或者两个都返回 200，都要等地址歧义消除。若只是固定双机缺报，用[固定名单](#orders-coverage)更省事。跨集群重名用[分集群规则](#roster-cluster)，不能把该规则直接当作独立批准名单下的工单证据。

1. 给 `orders` 抓取作业[保留实际地址标签](../../labs/prometheus-rules/README.md#approved-handover)，再加载[双源规则](../../labs/prometheus-rules/roster-authority.yml)。确认审批、采集两份名单的版本和成员一致。只有一个可见且带地址的成功目标才能生成 B 的抓取凭据。
2. 地址重叠期间先查发现配置和发布记录，按批准结果撤去多余目标。保持告警按逻辑实例计时，避免两个地址生成两张单。名单故障另走[待复核流程](#roster-ticket)，即使收到恢复通知也要等足够新且晚于通知的样本。通知和复核可以重试。
3. 在下节相同环境运行 `python3 -B labs/alertmanager-webhook/verify_roster_tickets.py`。对照[抓取、告警和工单输出](../../labs/alertmanager-webhook/README.md#approved-handover)核查 `0/1`、`1/1` 均无 B 凭据，最后仅余新址且抓取成功才关闭待复核单。2026-12-21，Prometheus 3.16.0、Alertmanager 0.35.0、SQLite 3.50.4 本机联调。只覆盖已有样本的地址，不证明发现源完整、订单可下单或外部值班系统已收件。

<a id="roster-ticket"></a>

## 订单实例还没回来，名单接口一报错就收到恢复通知，能关工单吗？

**先保留待复核工单。** 原因是[双源名单](#roster-authority)失效后，实例告警的判断条件不再成立。Alertmanager 会投递这条告警的 `resolved`，而名单未知告警还可能在等待两分钟。此时即使没有触发中的告警，也可能根本没有采到 B。

- 固定两台且只需记录一次告警的开始和结束，可沿用[固定名单的工单](#ticket-retry)。只需合并提醒时用[分组通知](../../labs/alertmanager-webhook/README.md)，无需增加复核状态。
- 动态名单下要以实际采集成功结单，建议加一次独立查询。需要稳定且不可复用的实例 ID、两个可信名单源、可用的 Prometheus 查询接口和持久状态。确认业务接口可用还要查就绪探测或实际请求。
- [规则](../../labs/prometheus-rules/roster-authority.yml)只对名单一致、仍须在场且只有一条带地址的目标序列的实例保留最近成功抓取的原始时间。[接收端](../../labs/alertmanager-webhook/roster_tickets.py)按来源、完整标签和 `startsAt` 记录故障。实例告警退出时转 `review`，名单未知单独记录。复核任务向同一来源查询，仅在成功样本晚于收到恢复通知且足够新时关闭对应待复核项。
- 查询失败、名单不一致、实例仍报 503 时保留原单，限次退避再查。已批准移除的实例由值班人核对变更后另行处置。不要把缩容记成恢复。新故障有独立起点，旧消息重放不会关闭仍在告警的新单。

准备 Python 3.11+ 和以下两个项目的服务端及检查工具，放在 PATH。从仓库根运行 `python3 -B labs/alertmanager-webhook/verify_roster_tickets.py`，约五分钟。[真实联调](../../labs/alertmanager-webhook/verify_roster_tickets.py)核对 B 缺失时收到恢复仍留单，双源核准且 B 新抓取成功后只关一次。另查[规则样本](../../labs/prometheus-rules/roster-authority.test.yml)、[并发与乱序测试](../../labs/alertmanager-webhook/test_roster_tickets.py)和[配置、查账及输出](../../labs/alertmanager-webhook/README.md#roster-ticket)。

2026-12-18，macOS 26.5 arm64，Python 3.13.7、SQLite 3.50.4、Prometheus 3.16.0、Alertmanager 0.35.0 本机联调。名单与指标端为合成输入，工单为本地 SQLite 状态行。未验证真实控制面、跨环境重名、外部值班平台、短信送达或订单交易成功。

<a id="watchdog-outage"></a>

## Prometheus 停机后收到恢复，订单监控真的恢复了吗？

**解决什么？** 订单指标仍失败，旧告警因 Prometheus 停机不再续期，Alertmanager 也可能发 `resolved`。不能据此判断订单服务正常或自动关单。

**怎么用？** 用一直触发的心跳走完整的 Prometheus → Alertmanager → Webhook；在接收端独立计算上次收到指定范围的 `firing` 已过多久。心跳断了标记监控未知；心跳有效后，仍用目标的最新采集或业务证据确认恢复。单点探针用于定位，不代替整条链路的送达证据。

[部署与运行说明](../../labs/alertmanager-webhook/README.md#watchdog-outage) · [心跳规则](../../labs/alertmanager-webhook/watchdog-rules.yml) · [真实链路故障演练](../../labs/alertmanager-webhook/verify_watchdog.py)。Prometheus 3.16.0 与 Alertmanager 0.35.0 同机实测：强停时旧订单告警退出、HTTP 仍 503、心跳过期；重启后重新报故障，指标切到 200 才有真实恢复证据。不等于外部值班或自动关工单已经验证。

<a id="watchdog-closure-grace"></a>

### 上一次心跳还新鲜，提前收到恢复也不能关单

**解决什么？** 进程刚停，旧告警先过期，值班端收到 `resolved` 时心跳仍在宽限内，但目标仍是 503。

**怎么用？** 把 Webhook 通知和恢复凭证分开。按固定监控范围和受信目标保留待复核工单；只有本次工单打开后、同一目标的最近成功探测才允许幂等关单，接收旧通知或之前的探测都不行。心跳只负责链路健康，探测只证明被检查的端点。

[接入与运行](../../labs/alertmanager-webhook/README.md#watchdog-closure-grace) · [真实通知顺序](../../labs/alertmanager-webhook/verify_watchdog.py) · [SQLite 关单约束](../../labs/alertmanager-webhook/watchdog_tickets.py)。已验宽限内收到旧 resolved、心跳过期和重启、真实 200 只关一次及复发重放，未接生产或外部工单。

<a id="watchdog-receiver-boot"></a>

## 值班接收端重启，旧探测 200 能不能关单？

不能。数据库保留工单和告警回执，重启后的探测要重新发。启动标识不同就先拒绝旧结果，即使工单没变、看起来也没超时。新探测仍需同一工单、同一目标、最新成功，且只关一次。旧 `firing` 已记账则不重复开单，真正复发照常开新单。

[接入与运行](../../labs/alertmanager-webhook/README.md#watchdog-receiver-boot) · [探测与 SQLite 回执](../../labs/alertmanager-webhook/watchdog_tickets.py) · [演练](../../labs/alertmanager-webhook/verify_watchdog.py)。真实监控抓取及通知，替换工单处理器模拟重启；不等同于接收端硬停恢复或生产工单平台验证。

若 Webhook 与写工单的 Worker 分开部署，保持接收端在运行，也要验证只重启 Worker 的情况。[真正强停 Worker 后重开同一个 SQLite 库](../../labs/alertmanager-webhook/README.md#watchdog-worker-hard-stop)：探测返回后、结果写库前被强停，旧 200 不能关单；在新 Worker 完成关单后再强停，已提交的关闭状态保留。只验证同机进程故障，不是整条接收服务掉电或跨机容灾。

<a id="watchdog-instance-identity"></a>

## 原地址换了实例，新实例返回 200，能关掉原工单吗？

**解决什么问题？** 订单实例 A 下线后，同地址的 B 通过抓取，监控发出 `resolved`。如果工单是针对 A，新地址可用或同地址返回 200 都不能证明 A 恢复。

**建议怎么使用？** 工单打开时从已核定的目标配置绑定实例标识。恢复检查对受信目标重发探测，核对同一工单、地址、实例标识和响应新鲜度。更新核定配置只影响新工单；旧工单缺原身份时转人工。A 确认退役也应另记为退役处置，不写成探测恢复。如果工单的对象其实是入口服务整体，应另用服务级或有效副本覆盖检查，不套用逐实例关单策略。

从仓库根运行 `python3 -B labs/alertmanager-webhook/verify_watchdog.py --instance-identity`。[依赖、接入与核对](../../labs/alertmanager-webhook/README.md#watchdog-instance-identity) · [真实抓取、通知和恢复测试](../../labs/alertmanager-webhook/verify_watchdog.py) · [SQLite 工单绑定](../../labs/alertmanager-webhook/watchdog_tickets.py)。

<a id="probe-lock"></a>

## 订单服务又报 503，为什么值班工单却按之前的 200 关闭了？

**先看成功探测等了多久才写库。** 如果关单依赖近期成功，进入处理器时核验一次还不够。SQLite 的写入等待可能超过证据有效期。保留[实例身份检查](#watchdog-instance-identity)，由 [accept_probe](../../labs/alertmanager-webhook/watchdog_tickets.py) 先申请写事务，再检查这次探测是否仍有效。只需要告警通知的场景无需维护工单状态。

等待后过期则保留原工单，释放事务后重新探测。新结果为 503 时继续跟进，只有同一实例的新成功才能关单。不要持锁访问网络。若数据库一直忙，记录失败、退避后重查工单，不能反复使用同一份 200。

[回环 HTTP 与 SQLite 竞争用例](../../labs/alertmanager-webhook/verify_probe.py) · [复现、结果与边界](../../labs/alertmanager-webhook/README.md#probe-lock)。2026-12-27，Python 3.13.7、SQLite 3.50.4，旧版在等待超过四秒后误关，修正后保持开放。未接实际值班平台，本次未重跑 Prometheus 和 Alertmanager。

<a id="probe-order"></a>

## 订单监控新探测已经失败，四秒内的旧成功还能关工单吗？

不能。两个处理器可能在同一有效期内探测同一实例。按返回时间采信最后一个响应，会让较早取得的 200 覆盖新一轮的 503。能保证每张工单只有一个请求且结果按序处理时，串行探测更简单。存在重叠时，建议在发请求前给工单登记唯一探测编号，关单时只接受最近登记的编号。

[处理器](../../labs/alertmanager-webhook/watchdog_tickets.py)将编号写入工单所在 SQLite，代价是每次开始探测都要写库。后一次登记成功后，即使没有收到新响应也不回退到前一次结果。新探测丢失时保持开放，退避后重新登记。限制同一工单的发起频率，避免不断替换仍在途的探测。

[回环 HTTP 测试](../../labs/alertmanager-webhook/verify_probe.py) · [接入、命令与证据](../../labs/alertmanager-webhook/README.md#probe-order)。2026-12-27 在 Python 3.13.7 与 SQLite 3.50.4 上验证，范围为同一数据库内的探测结果裁决，未联调外部平台。
