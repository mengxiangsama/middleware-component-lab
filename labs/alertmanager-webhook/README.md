# Prometheus + Alertmanager 合并订单服务告警

[订单覆盖告警已写入工单却返回 500，怎样处理重试和复发？](#ticket-retry) · [名单故障时怎样防止误关工单？](#roster-ticket)

## 适用场景

两个订单实例的指标同时抓取失败时，值班人员需要收到一条包含两个实例的通知，方便定位影响范围。实例恢复后，再用恢复通知结束这次告警。

| 组件 | 分工 |
| --- | --- |
| [Prometheus](../../docs/components/service-tools.md#prometheus) | 抓取指标、求值告警规则，并把触发和恢复状态发送给 Alertmanager。 |
| [Alertmanager](../../docs/components/observability-tools.md#alertmanager) | 按告警名和任务名分组，向 Webhook 投递通知。 |
| Webhook 接收端 | 解析 HTTP POST 的 JSON 正文，读取故障或恢复的实例列表。 |

## 接入步骤

1. 将订单实例的指标地址加入 Prometheus 的 `orders` job。[prometheus.yml](prometheus.yml) 每秒抓取两个本地测试实例的 `/metrics`，也每秒求值一次。配置通过 `rule_files` 加载 [alerts.yml](alerts.yml)。同一实例持续满足 `up{job="orders"} == 0` 满 3 秒后，规则触发 `OrdersMetricsUnreachable`。
2. 在 `alerting.alertmanagers` 中填写 Alertmanager 地址。本实验使用 `127.0.0.1:19093`，Prometheus 将每个实例的告警连同 `alertname`、`job`、`instance` 标签发送过去。
3. 在 [alertmanager.yml](alertmanager.yml) 中将路由指向 `orders-webhook`。用 `group_by: [alertname, job]` 让同一 job 的同名告警归入一组，保留每条告警的 `instance` 标签。新组等待 `group_wait: 6s`，等待期间进入同一组的告警可以合并到首条通知。发出首条通知后，按 `group_interval: 4s` 检查组内变更。持续故障的重复提醒间隔为 1 小时。[官方路由配置](https://prometheus.io/docs/alerting/latest/configuration/#route)
4. 在接收方的 `webhook_configs` 中配置 `http://127.0.0.1:18083/webhook` 和 `send_resolved: true`。接收端处理 Alertmanager 的 JSON POST，通过 `status` 区分触发和恢复，通过 `alerts[].labels.instance` 获取实例地址。[官方 Webhook 格式](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config)

## 验证方法

准备 Python 3.9+，将对应系统和架构的 Prometheus 3.16.0 与 Alertmanager 0.35.0 原生程序加入 `PATH`。从仓库根目录运行命令。实验使用本机回环端口 `18081`、`18082`、`18083`、`19090` 和 `19093`。

```sh
python3 labs/alertmanager-webhook/verify.py
```

脚本启动两个模拟订单指标端和一个本地 Webhook，再启动真实的 Prometheus 和 Alertmanager。两个指标端先返回 HTTP 200，随后一起切到 HTTP 503。收到触发通知后，脚本将两个指标端切回 HTTP 200。

| 阶段 | Webhook 端应收到 |
| --- | --- |
| 两个实例抓取失败并持续到触发 | 一条 `firing`，`alerts` 数组包含 `127.0.0.1:18081` 与 `127.0.0.1:18082` |
| 两个实例恢复抓取 | 一条 `resolved`，`alerts` 数组包含同样两个实例 |

脚本还核对两条通知的 `groupKey` 相同，并再观察 5 秒，覆盖下一次分组检查。

秒级抓取、规则等待和通知分组间隔用于缩短演练。接入实际服务时，按可接受的通知延迟和需要合并的时间范围设置参数。实验覆盖单个 Alertmanager 向本地 HTTP Webhook 投递，指标和通知接收端由 Python 模拟。值班平台接收、静默和高可用可按实际部署另行验证。

## 实测记录

2026-11-24 在 macOS 26.5 ARM64、Python 3.13.7 上，使用官方原生发行版 Prometheus 3.16.0 和 Alertmanager 0.35.0 运行实验。接收端各收到一条 `firing` 和 `resolved`，两条通知的 `groupKey` 相同，且都包含两个实例。下一次分组检查期间未收到额外通知。

从仓库根目录检查两份配置时，`promtool check config labs/alertmanager-webhook/prometheus.yml` 和 `amtool check-config labs/alertmanager-webhook/alertmanager.yml` 均通过。

## 官方资料

- [Prometheus 3.16.0 发布](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) · [告警规则](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) · [配置 Alertmanager 接收地址](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#alertmanager_config)
- [Alertmanager 0.35.0 发布](https://github.com/prometheus/alertmanager/releases/tag/v0.35.0) · [官方路由示例](https://github.com/prometheus/alertmanager/blob/v0.35.0/doc/examples/simple.yml) · [分组机制](https://prometheus.io/docs/alerting/latest/alertmanager/#grouping)

<a id="ticket-retry"></a>
## 订单告警写入工单后返回 500，重投怎么办？

**解决什么业务问题？** 订单实例 A 从服务发现中消失，B 仍正常。接收端开单成功，Alertmanager 却收到 HTTP 500。重试要复用这张单。A 恢复后再次消失，值班人员又需要一张新单。

**建议怎么使用？** 只想合并提醒时，沿用上面的分组配置。通知会改变本地工单状态时，在 Webhook 事务里逐条识别故障。分组能合并通知，单靠 `groupKey` 会把组内不同实例或同一实例的新故障合在一起。

### 接入和复现

1. Prometheus 使用[固定名单规则](../prometheus-rules/coverage.yml)及[发现文件与指标端](../prometheus-rules/verify_coverage.py)。A、B 都必须在场。独立名单扣除抓取成功者，持续两分钟未确认才触发。前一个示例只看 `up == 0`，目标完全消失时检测不到。按[场景页](../../docs/scenarios/order-service-monitoring.md#ticket-retry)选择。
2. [联调脚本](verify_tickets.py)将 Prometheus 的 `alerting.alertmanagers` 指向本次 Alertmanager，复用 [alertmanager.yml](alertmanager.yml) 并替换 Webhook 端口。按告警名和 job 分组，首等 6 秒，组变更间隔 4 秒，重复提醒间隔 1 小时，开启 `send_resolved`。所有监听都在回环地址上使用动态端口，关闭集群监听。
3. 在接收端解析 JSON，调用 [record(path, source, message)](tickets.py)。`source` 由受信接入点固定，标签按键排序，使用原始 `startsAt`。三者组成唯一键。对同一事件，来源、完整标签及时间格式必须稳定。标签含可变量、上游重启改变起点或多副本标签不同都可能拆单。
4. SQLite 以 `BEGIN IMMEDIATE` 串行写入，同一请求整批提交后再应答。按每条 `alerts[].status` 处理，`firing` 仅在键不存在时写入 `open`，`resolved` 仅把同键的 `open` 改为 `closed`。先到的恢复写 `resolved_first` 占位。旧触发无法重开，旧恢复不会关闭另一次故障。拒收截断消息，坏状态使本批回滚。

准备 Python 3.11+（含 sqlite3）、上列官方版本的 `prometheus`、`promtool`、`alertmanager` 和 `amtool`，四个程序放在 PATH。使用这两个固定版本复现，联调还会核对 Alertmanager 默认日志中的重试记录。在仓库根执行，联调约五分钟，会生成并自动移除临时数据库和进程目录。

```sh
python3 -B labs/alertmanager-webhook/test_tickets.py
python3 -B labs/alertmanager-webhook/verify_tickets.py
```

### 怎样核对

[接收端测试](test_tickets.py)用构造的消息操作真实 SQLite。四项覆盖八路并发仅一次新增、跨来源与组内混合状态、先恢复后触发与复发、截断和整批回滚。看最后的 `OK`。联调则先确认两台都能抓取，再移走 A，保留 B。第一次提交后故意回 500，使用新连接读取已提交状态，再由 Alertmanager 实际重试。A 回来先返回 503，成功抓取后才恢复。第二次移走同一台，核对标签和分组未变、起点不同。此时直接把第一次的两份通知重放给接收函数，最后恢复 A。

2026-12-18，macOS 26.5 arm64，Python 3.13.7，SQLite 3.50.4，Prometheus 3.16.0，Alertmanager 0.35.0。按顺序核对联调输出和进程退出码 0。

```text
PASS firing HTTP=500 opened=1 closed=0 states=['open']
PASS firing HTTP=204 opened=0 closed=0 states=['open']
PASS resolved HTTP=204 opened=0 closed=1 states=['closed']
PASS firing HTTP=204 opened=1 closed=0 states=['closed', 'open']
PASS same group and labels, new startsAt, old firing/resolved replay unchanged
PASS resolved HTTP=204 opened=0 closed=1 states=['closed', 'closed']
PASS two closed, no extra delivery within 5s
PASS Alertmanager serverError attempts=1 then success attempts=2
```

**失败与边界。** 这里的工单就是本地状态行，指标端和接收服务由 Python 提供。只验证上述 500 后重试与短观察窗口。未覆盖长期不可达、永久丢失、真实工单平台或短信送达。恢复只代表这条告警退出，排障还要查名单和抓取，无法推断订单已能成交。不要因一条恢复通知自动修改订单。

接入实际系统还需验证来源和权限，区分临时写入失败与永久坏数据。失败持续时监控通知错误并对照当前告警、投递历史和未结工单人工核实，禁止仅凭告警消失批量关单。保留已关记录和恢复占位至少覆盖可能的重放窗口。若还要调外部开单 API，可把待发送事件与状态同事务持久化，使用下游幂等键并核对回执。该外部步骤尚未联调。

[Webhook 格式](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config) · [0.35.0 HTTP 结果处理](https://github.com/prometheus/alertmanager/blob/v0.35.0/notify/webhook/webhook.go) · [重试判定](https://github.com/prometheus/alertmanager/blob/v0.35.0/notify/util.go) · [SQLite 唯一键冲突处理](https://www.sqlite.org/lang_UPSERT.html)

<a id="roster-ticket"></a>

## 实例告警退出，怎样证明订单指标真的恢复了？

**解决什么业务问题？** B 从发现文件消失，值班人员已经开单。此后批准名单接口返回 503，Prometheus 暂停按实例判断，B 的告警随之退出。即使 B 从未恢复，Webhook 也会收到 `resolved`。名单未知告警需要独立等待两分钟，不能靠第二条通知赶在第一条之前拦截关单。

**建议怎么使用？** 动态名单和批准名单来自两个可信端点时，收到实例恢复先保留工单，复核通过再关。每个来源固定对应一个单环境 Prometheus，实例名唯一、稳定且不复用。只跟踪固定名单的通知周期可用[原接收端](#ticket-retry)。参见[按业务目标选型](../../docs/scenarios/order-service-monitoring.md#roster-ticket)。

### 接入位置与恢复条件

1. Prometheus 加载[双源名单规则](../prometheus-rules/roster-authority.yml)。`orders-roster` 和 `orders-authority` 各一个端点，分别给出核验时间、版本、应有人数及成员，格式见[指标约定](../prometheus-rules/README.md#roster-authority)。业务目标通过 `orders` 任务发现，`instance` 对应名单的 `order_instance`。加载当前规则前还须[保留抓取地址](../prometheus-rules/README.md#approved-handover)，否则成功的目标也无法生成复核凭据。
2. [本地联调程序](verify_roster_tickets.py)每秒抓取和求值，实例缺失和名单未知均保持原有两分钟等待。复用 [Alertmanager 配置](alertmanager.yml)，首等 6 秒、组间隔 4 秒、发送恢复。按每条告警的状态处理。动态规则按实例聚合，标签不要求含 `job`。
3. 在受信 Webhook 内调用 [record(path, source, message)](roster_tickets.py)，以来源、完整标签和 `startsAt` 为主键。SQLite 在 `BEGIN IMMEDIATE` 下整批提交，提交后才给 204。实例由 `open` 转 `review`，先收到恢复也保留待核对记录。重复通知不推迟首次复核起点。名单未知的 `unknown → ended` 单独记账，不影响实例状态。
4. 在应用已有的工单复核流程调用 `reconcile(path, source, url)`。使用与来源绑定的 Prometheus API 根地址，形如 `http://127.0.0.1:<动态端口>/api/v1/`。查询 `orders:approved_target_success_seconds` 时，取 `value[1]` 中的原始抓取时间。先在写锁外查询，再在锁内核对年龄。需样本晚于收到恢复的时间，且年龄在 0 至 5 秒内。示例的 5 秒只适用于本机一秒周期，跨机需另评估时钟偏差和延迟。
5. 查询超时、返回警告、同实例多份证据或时间不合格时不关单。调用方应捕获失败、退避重试、告警长期积压并人工核对。仅凭名单缺项无法确认批准下线。核准缩容走单独变更核实。若先前待复核的多次故障都早于同一有效成功样本，可以一起结案，仍在 `open` 的新故障不动。保留结束记录以防迟到消息重开。

### 复现和核查

安装到隔离目录的四个程序需在 PATH。Python 3.11+ 含 SQLite。从仓库根目录执行，最后一条约五分钟。测试使用回环动态端口，临时数据在退出前清理。

```sh
PROMTOOL=promtool sh labs/prometheus-rules/verify.sh
python3 -B labs/alertmanager-webhook/test_roster_tickets.py
python3 -B labs/alertmanager-webhook/verify_roster_tickets.py
```

[规则测试](../prometheus-rules/roster-authority.test.yml)覆盖重复目标、名单差异和原始采样时间。第 4 分钟查到上一分钟成功的 B，应该返回 180 而非 240。先求 `timestamp(up{job="orders"})` 再按成功序列筛选。若先计算 `up == 1` 再取时间，Prometheus 3.16.0 会给出本次求值时刻，旧数据就会被当成新证据。

[接收端测试](test_roster_tickets.py)使用构造的通知、查询结果和时钟，操作真实 SQLite。7 项覆盖查询失败、先恢复后触发、来源和故障隔离、过期或未来样本、整批回滚、名单退出及八路并发只关闭一次。实际联调另用新连接查询以下字段，并将结单依据与 `up{job="orders",instance="orders-b"}[20s]` 的原始成功样本比对。

```sql
SELECT instance,state,review_after,successful_scrape
FROM roster_incident ORDER BY instance;
```

预期从 B 一条 `open` 开始，收到实例退出通知后为 `review`，名单失效期间没有 `successful_scrape`。最终名单行为 `ended`，B 为 `closed`，且 `successful_scrape > review_after`。

2026-12-18，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4、Prometheus/promtool 3.16.0、Alertmanager/amtool 0.35.0。联调输出如下。

```text
PASS B absent, A healthy, B pending
PASS B firing via Alertmanager, one open ticket
PASS approval HTTP 503, B still absent, B resolved, unknown pending, review held
PASS B up=1 but approval unavailable, no closure
PASS unknown firing tracked separately, B still in review
PASS approved C observed in place of B, both lists size 2, review held
PASS approved removal: B still scraped but no longer required, no auto-close
PASS wrong member rejected; roster recovered but B HTTP 503, review held
PASS ticket evidence matched a raw up=1 scrape timestamp
PASS approved B with a newer successful scrape closed once; replay unchanged
```

**边界。** 合成的 HTTP 名单与实例由 Python 提供，Prometheus 实际抓取，Alertmanager 实际投递，工单只写本机 SQLite。最后的旧消息重放为直接调用接收函数。这里只证明采集曾在复核窗口内成功，不能推断仍在持续成功或订单可成交。未验外部工单、短信送达、真实伸缩控制面、来源鉴权、永久丢报、身份复用或长期自动调度。名单源同时回退仍可能误判。

[同组记录规则](https://prometheus.io/docs/prometheus/latest/configuration/recording_rules/) · [时间戳函数](https://prometheus.io/docs/prometheus/latest/querying/functions/#timestamp) · [即时查询响应](https://prometheus.io/docs/prometheus/latest/querying/api/#instant-queries) · [Webhook](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config) · [告警退出逻辑](https://github.com/prometheus/prometheus/blob/v3.16.0/rules/alerting.go)

<a id="approved-handover"></a>
## 同一订单实例同时有两个抓取地址，能撤销告警吗？

**解决什么业务问题？** 批准名单中的 B 缺报已开单。换址过程中先看到一好一坏，随后两边都能抓到。如果此时退出告警，接收端却拿不到唯一目标的采集时间，值班人员很难判断应该等哪个地址。

**建议怎么使用？** 单集群且每个实例只应有一个目标时，按[配置顺序](../prometheus-rules/README.md#approved-handover)保留抓取地址并更新规则。原有[工单接收和复核逻辑](#roster-ticket)不变。名单可核实时，重叠本身不解除实例告警。名单失效时仍可能收到恢复，照常保留待复核单。其他场景见[选型与限制](../../docs/scenarios/order-service-monitoring.md#approved-handover)。

**2026-12-21 联调**　macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4，使用官方 [Prometheus 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 和 [Alertmanager 0.35.0](https://github.com/prometheus/alertmanager/releases/tag/v0.35.0) 的 Darwin arm64 发行包。按上节运行 [verify_roster_tickets.py](verify_roster_tickets.py)。两次等待均保留两分钟，实际抓取两个名单源和业务目标，实际发送 Webhook。可核对以下关键输出。

```text
PASS B up=0/1, same firing, no B proof, ticket open
PASS B up=1/1, same firing, no B proof, ticket open
PASS B up=0/0, same firing, no B proof, ticket open
PASS B up=0/1, same pending, no B proof, ticket review
PASS B up=1/1, same pending, no B proof, ticket review
PASS ticket evidence matched a raw up=1 scrape timestamp
PASS approved B with a newer successful scrape closed once; replay unchanged
```

- 第一次重叠前先等旧址的 503 被看见。核对两个地址各自的 `up`、原告警的 `activeAt` 与 SQLite 开单行。地址变化没有重置告警。移除两址后，批准源失效才收到 B 的恢复通知并转入复核。
- 名单恢复并重新要求 B 后，新一段等待中再次换址。旧单持续待复核。仅余新址且成功后，凭据时间与新址的原始成功样本匹配，旧消息重放不重复结单。
- 这里验证的是同号应有一个目标、两个地址均已实际抓取的阶段。不同地址首次抓取可能错开，规则无法识别尚无样本的目标。允许并行多副本或要求核准某个具体地址时，另需可信的副本或地址清单。

<a id="watchdog-outage"></a>

## Prometheus 停了却收到订单告警恢复，怎样知道监控链路掉线？

**解决什么？** 订单指标仍返回 503，Prometheus 进程停止。之前发送给 Alertmanager 的告警到了结束时间，值班端可能收到 `resolved`。这说明旧告警退出，不代表订单实例变健康。

**怎么用？** 额外设置一个常开告警作为传输心跳。把它送过同一条求值、Alertmanager 和 Webhook 路径，在独立于这条链路的接收端记录最后一次有效 `firing` 的到达时间。超过预算没收到，标记“监控链路不明”，不把业务 `resolved` 当作恢复证明；也不要要求接收端通过故障链路发送失联告警。需要定位单点时再分别探测 Prometheus 和 Alertmanager；这些探测不能替代经过真实 Webhook 的心跳。

1. 加载 [watchdog-rules.yml](watchdog-rules.yml)，每个监控范围带稳定身份，例如 `monitor: orders-lab`。心跳不是业务指标，不纳入正常订单告警工单，也不应该被业务静默或抑制。
2. 在相同链路单独分组要求重复投递。演练每 1 秒求值，重发配置 2 秒，分组检查 1 秒；接收端以 7 秒未更新为过期。生产预算按实测的抓取/求值及投递抖动、分组、重试和恢复时间定；未收到首条心跳前显示未知，不默认健康。
3. 接收端只用对应范围的 `firing` 刷新时钟，不用 `resolved` 刷新。生产前验证受信来源、迟到/重放、独立持久化与接收端重启，避免回放旧包掩盖新故障。若要关单，另外核对该业务实例的最新抓取或业务证据；心跳正常也不是所有目标都健康。

使用同上固定版本的 `prometheus`、`promtool`、`alertmanager` 和 `amtool` 加入 PATH。脚本生成动态回环端口的隔离配置，先用两个校验程序检查，再开始真链路测试。

```sh
python3 -B labs/alertmanager-webhook/verify_watchdog.py
```

| 2026-12-21 OpenAI 托管 Linux x86_64，Prometheus 3.16.0／Alertmanager 0.35.0／CPython 3.12.16 | 实测 |
| --- | --- |
| 订单指标返回 503，监控运行 | 收到订单 firing，至少两次独立心跳投递 |
| 实际 SIGKILL Prometheus，Alertmanager 继续运行 | 收到该订单告警 resolved，但直接探测仍是 HTTP 503；心跳过期 |
| 新进程启动，指标仍 503 | 心跳刷新、同类订单故障重新触发 |
| 指标切回 200 | 再收到真实恢复对应的 resolved，心跳仍有效 |

[完整联调](verify_watchdog.py) · [Prometheus 元监控建议](https://prometheus.io/docs/practices/alerting/#meta-monitoring) · [Alertmanager 分组与 Webhook](https://prometheus.io/docs/alerting/latest/configuration/)。只覆盖同一云主机的真实进程与合成订单指标、接收端；未验整机故障、独立外部值班平台、跨区域、HA、重放或实际关工单。

<a id="watchdog-closure-grace"></a>

### 心跳尚未超时，先来的 resolved 也不能关闭工单

**问题。** 监控停机后，上一次心跳可能还在有效期内，但 Alertmanager 已因旧告警过期发出 `resolved`。如果用“心跳新鲜＋收到 resolved”直接关单，目标仍是 503 也会被误关。

**接入。** 将告警通知作为待核查信号，不作为关单凭证。对同一受信监控范围和固定目标，在 SQLite 保留一张未关闭工单，关联本次工单 ID。用单独的只读探测核查这个目标，探测开始必须晚于本次工单打开；结果按工单 ID、实际目标、成功状态和最大年龄核对。关单更新带未关闭条件，重试不会重复变更。心跳只显示链路可用性，不能当探测结果。

- [联合演练](verify_watchdog.py) 给该模式设置 12 秒宽限并记录真实 Webhook 到达时的心跳年龄，用实际 HTTP 503/200 交叉核对。[本地工单](watchdog_tickets.py) 仅用受信固定范围，一张开放工单，不把 Prometheus 重启拆成业务恢复和新故障。没有验证生产通知认证、探测调度、值班平台事务、跨主机时间可比性、地址被重新分配/多副本同号；不把本机单调时间带过接收端重启。
- 要让“恢复”表示可下单，应改为网关到业务端口的无副作用业务检查；本实验只有固定指标端点，不证明实际下单。Alertmanager 的 [repeat_interval 与 group_interval](https://prometheus.io/docs/alerting/latest/configuration/#route) 应按有效分组节奏核算超时预算，不直接照搬这里的 12 秒。

```sh
python3 -B labs/alertmanager-webhook/verify_watchdog.py --closure
python3 -B labs/alertmanager-webhook/verify_watchdog.py
```

2026-12-21，OpenAI 托管 Linux x86_64，Prometheus 3.16.0／Alertmanager 0.35.0／SQLite 3.55.0／CPython 3.12.16。真实停止进程后，旧 resolved 在心跳宽限内先到，端点仍 503，工单保持打开。心跳过期和重启后的新心跳都未关单，错目标成功也不关。目标真正切回 HTTP 200 后，属于原工单的新探测只关闭一次；后来再次 503 开新单，旧通知和旧探测都没关新单。默认心跳回归另跑通过。

<a id="watchdog-receiver-boot"></a>

### 接收端重启后，保留工单，不继承旧探测

**解决什么问题？** 订单目标短暂返回 200，探测结果尚未写入，接收端便重启，目标又返回 503。复用进程前的成功结果，即便只过了不到 4 秒，也会误关同一张工单。反过来，重启时清空回执又可能让同一条旧 `firing` 重复开单。

**怎么用？** Prometheus 抓取订单指标，Alertmanager 的 Webhook 唤起复核，SQLite 保存开放工单和已接收通知，不把运行中的探测也当成持久化状态。启动时重新打开同一个数据库。探测员先取仍开放的工单，绑定当前工单 ID、固定目标和本次启动标识，再发无副作用的请求。接收结果时先校验启动标识和实际探测目标，再用当次进程的单调时钟检查年龄；只对仍开放的同一张工单做条件更新。重启或换目标后重新发探测，不把持久化的时间值拿到新进程计算。Webhook 的 `resolved` 不走关单路径。

```sh
# Linux x86_64；把同版本发布包的四个工具放到 PATH
# prometheus 与 promtool 3.16.0，alertmanager 与 amtool 0.35.0
python3 -B labs/alertmanager-webhook/verify_watchdog.py --receiver-restart
```

[探测与保留回执](watchdog_tickets.py) · [演练配置/流程](verify_watchdog.py) · [Alertmanager Webhook 配置](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config) · [SQLite 建表](https://sqlite.org/lang_createtable.html)。生产接入要保留数据库及其回执，并确保只有当前负责的接收端能结单；本例不处理两个进程同时写、旧实例继续运行或多台机器时钟，启动标识也不是对外认证凭证。

2026-12-23，托管 Debian 13 x86_64、CPython 3.12.16／SQLite 3.55.0、Prometheus 3.16.0、Alertmanager 0.35.0。真实抓取和 Webhook；在同一 HTTP 服务内替换工单处理器、重新打开 SQLite 来模拟接收端重启。重开后未过期的旧 200 与旧 `resolved` 都不能关单；新探测 200 只关一次；重放已记账的 `firing` 不再开单，后续真实故障仍开新单。未验证接收进程硬停、持久卷、生产接入或实际下单。

<a id="watchdog-worker-hard-stop"></a>

### 工单 Worker 强停，必须重新探测还是可以继续关单？

**如果关单记录没提交，就重新探测。** 有效期未过也不能让已退出进程的 200 决定新进程里的工单。若关闭状态已经提交到 SQLite，新进程直接读到关闭，不需要重关、不因已记账的触发通知重开。

沿用上节的规则与工单表。测试把 [Tickets](watchdog_tickets.py) 放在独立 Python 进程，回环 Webhook 保持运行，收到 Prometheus → Alertmanager 通知时等 Worker 写入回执后才返回。关单探测只走内部 Worker 接口，不允许在 Webhook 正文里提供。进程退出后重开原库、用新的启动标识发探测，只处理仍开放且目标匹配的工单。不要把进程重启与数据库恢复旧备份混为一谈；后者需要另行对账。

```sh
python3 -B labs/alertmanager-webhook/verify_watchdog.py --worker-hard-stop
```

2026-12-23，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16／SQLite 3.55.0、Prometheus 3.16.0、Alertmanager 0.35.0。第一次 SIGKILL 发生在真实回环 HTTP 200 已收到但尚未调用关单写入时；目标重新变成 503，工单 1 仍开着，旧 200 与旧 resolved 均不能关闭。新探测返回 200 后关单一次；提交后第二次 SIGKILL，重开库仍是已关闭。重放已记账的 firing 不重开；真实复发产生工单 2，旧 resolved 和旧探测不能关闭它。

只强停工单 Worker，不强停 HTTP Webhook、不在 SQLite 写事务中途注入掉电，也没有打开两个写 Worker。未验真实工单平台、存储损毁、跨机时钟、主备重叠或故障期间外部通知送达。[SQLite 事务提交](https://www.sqlite.org/atomiccommit.html) · [Alertmanager Webhook](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config) · [Python 独立进程启动](https://docs.python.org/3/library/multiprocessing.html#the-spawn-and-forkserver-start-methods)。

<a id="watchdog-instance-identity"></a>

## 同地址换实例：按原工单绑定的实例验恢复

**解决什么问题？** 同一地址原先指向故障实例 A，之后改指 B。Prometheus 抓取恢复、Webhook 收到 `resolved`，但原工单针对的是 A。

**建议怎么使用？** 给实例工单保存不可由探测结果修改的身份。监控通知只负责开单或记录；恢复 Worker 发起探测并比对本次工单保存的身份，匹配才提交关单。配置从 A 改为 B 不会把 A 工单改成 B。若 A 确认下线，走独立的核准退役流程；不要用 B 的 200 代替证据。

准备 Python 3.11+（含 SQLite）和官方 [Prometheus](https://github.com/prometheus/prometheus/releases)、[Alertmanager](https://github.com/prometheus/alertmanager/releases) 发行包，四个可执行文件 `prometheus`、`promtool`、`alertmanager`、`amtool` 放到 PATH。从仓库根运行：

```sh
python3 -B labs/alertmanager-webhook/verify_watchdog.py --instance-identity
```

1. 开单时和 SQLite 工单同事务写入 `ticket_identity`；示例从接收端已批准的固定单目标配置取值，不从报来恢复的通知取值。
2. Worker 新取工单绑定，直连本次受信目标核对 200 和身份，再按工单 ID 与存储身份更新 `closed`；同一工单只改一次。已启用身份门槛但旧工单没有绑定时，不为它发可关单的探测。
3. 示例的回环进程模拟同一个地址先报 503，再返回 B 的 200。核对真实 Alertmanager 发来 `resolved` 但工单仍开。重开同一 SQLite 库并把新工单配置改成 B 后，缺身份和 B 的 200 都不能关闭已绑定 A 的旧单；只有返回 A 的 200 才关闭一次。再次报 503 时，新工单绑定 B。

2026-12-23，OpenAI 托管 Linux x86_64，Python 3.12.16、SQLite 3.55.0、Prometheus 3.16.0、Alertmanager 0.35.0。只有合成目标和单实例闭环。示例头 `X-Lab-Instance-UID` 只用于模拟，不是身份验证，生产不能信任任意上游或代理注入的响应头。生产需从可信的实例管理系统提前绑定生命周期标识，确保按受信通道观测并处理迟到告警、同址切换、真实退役、多 Worker 与无绑定旧单；这些不在本轮实测范围。参考 [Prometheus 实例与 up](https://prometheus.io/docs/concepts/jobs_instances/) 和 [Alertmanager Webhook](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config)。

<a id="probe-lock"></a>

## 订单监控工单写入排队，怎样防止过期的 200 被采信？

[订单监控场景](../../docs/scenarios/order-service-monitoring.md#probe-lock)用原工单上的实例身份和近期探测决定是否关单。示例有效期为四秒，SQLite 连接默认最多等锁五秒。旧逻辑在 UPDATE 之前计时，实际取写锁时可能已经过期。

[处理器](watchdog_tickets.py)先拒绝明显无效的结果，再执行 BEGIN IMMEDIATE。取得写入资格后，按同一进程的单调时钟从探测开始重新计时。超过四秒直接退出事务，通过时才按工单号、开放状态和绑定身份更新。取锁本身超时会抛出数据库异常，调用方应退出事务后重新检查并在需要时发起新探测。

从仓库根运行，仅需 Python 3.13 标准库。使用临时 SQLite 文件与回环随机端口，不需要运行监控服务。

~~~sh
python3 -B labs/alertmanager-webhook/verify_probe.py
python3 -B -m unittest discover -s labs/alertmanager-webhook -p 'test*.py'
~~~

[验证脚本](verify_probe.py)构造告警回执并实际发起 HTTP 请求。取得 200 后另一连接占住写事务，目标改回 503 并再次请求核实。等待 4.15 秒确认关单仍未完成，再释放写锁。旧版 closed=True。2026-12-27，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4，最终两轮均得到

    SQLite 3.50.4 first=200 now=503 age>4 closed=False
    retry503=open wrongUID=open fresh200=closed repeat=ignored

重新创建处理器后旧探测无效，错误身份不关单，新 200 关闭一次，重复回执不重开。另有 11 项本地回归通过。本次仅覆盖写锁等待后的更新判定，未验证提交阶段阻塞、长时间锁超时、并发新故障裁决、外部平台或监控全链路。四秒内目标也可能再次变化。

[SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [SQLite 实现](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/src/btree.c) · [Python 等锁参数](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/sqlite3.rst) · [官方事务测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_sqlite3/test_transactions.py)

<a id="probe-order"></a>

## 同一工单两个探测结果乱序，怎样避免旧成功覆盖新失败？

[订单监控工单](../../docs/scenarios/order-service-monitoring.md#probe-order)可能在四秒内先恢复再失败。只有最近登记的探测才能提供关单证据。顺序以 SQLite 写事务提交为准，网络返回和处理器时钟都不能决定先后。

1. 在内部 Worker 发 HTTP 请求前调用 [Tickets.begin_probe](watchdog_tickets.py)。它用 BEGIN IMMEDIATE 确认工单开放，再以工单号为键 [UPSERT](https://www.sqlite.org/lang_upsert.html) 到 latest_probe。返回 None 就停止。仅需 Python 3.13 标准库和支持 UPSERT 的 SQLite（3.24.0 起），初始化时自动建表。
2. 提交登记后再请求目标，保留原 Probe 和本次响应，一起交给 accept_probe。它在原有进程、目标、实例、状态和时效检查之外，按编号和开放状态条件更新。每个请求只提交自己的结果，重试须重新登记。不要先取响应再补登记。
3. 新登记先提交时，旧结果更新零行。新请求超时就退避重探。登记取锁失败时没有新编号，先复查工单再重试。若关单事务先完成，后续登记不会重开工单。新故障需走告警流程。升级时先停止旧版处理器，旧代码不会核对编号。

从仓库根运行[验证脚本](verify_probe.py)，临时数据库与随机回环端口自动释放。

~~~sh
python3 -B labs/alertmanager-webhook/verify_probe.py ClosureTest.test_new_failure_supersedes_recent_success
~~~

2026-12-27，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。构造告警回执，真实请求同一实例，暂存第一次的 200，先处理第二次的 503，再交回第一次的结果。旧版在四秒内误关（closed=True）。修复后完整脚本运行两次都输出

    new=503 delayed=200 age<4 closed=False
    other_pending=open latest200=closed

第二行验证同进程另一处理器成功登记后，先前的成功结果失效，最新成功才关闭工单。另通过写锁过期用例及 11 项本地回归。未覆盖跨库协调、真实网络乱序、Prometheus 到 Alertmanager 全链路或外部值班平台。
