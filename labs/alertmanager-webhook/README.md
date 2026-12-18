# Prometheus + Alertmanager 合并订单服务告警

[订单覆盖告警已写入工单却返回 500，怎样处理重试和复发？](#ticket-retry)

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
