# JetStream 到点检查 + MySQL 扫描补漏

**解决什么问题？** 订单到期想尽快检查，但发布漏掉、Broker 临时停机、数据库回滚或消费确认丢失都不能漏关或重复归还。待付款订单最终以 MySQL 的到期时间和本地状态为准。

**怎么使用？** 已有 NATS 的项目用 JetStream 一次性 `@at` 到期发一条唤醒，保留 MySQL 周期扫描。消息消费者和扫描器调用同一个 [InnoDB 条件关单](../mysql-order-timeout/README.md)，数据库提交后才 ACK；扫描永远重新检查到期及订单状态。目标和正文不一致时，见[到期提醒错单](#wakeup-identity)。NATS 验证范围仅限对应的接口和确认语义。

| 部件 | 职责和接入点 |
| --- | --- |
| 下单服务 | 持久化预留、PENDING、到期时间后再安排消息；本例直接装入这些记录，模拟未发消息由扫描补偿。可靠发布和 Outbox 是可独立验证的后续步骤。 |
| JetStream | Stream 覆盖 `orders.schedule.*.*` 和 `orders.expiry.*`，开启 `allow_msg_schedules`。把订单 ID 发给排程 subject（如 `orders.schedule.11.original`），头 `Nats-Schedule: @at <RFC3339时间>` 和 `Nats-Schedule-Target: orders.expiry.11`，两者不能相同。生产为同一排程身份保留稳定的排程 subject；示例刻意发两个独立排程来测试重复。 |
| 消费与扫描 | 持久订阅只收目标 subject，显式 ACK。收到后用当前可信时间重新做状态迁移；已支付、已关单或未到期都不改库存。事务失败回滚并 NAK；确定已提交或安全无变化才 ACK。周期扫描每轮重置游标，独立于 Broker 可用性。 |

用 [MySQL schema.sql](../mysql-order-timeout/schema.sql)、[scan.sql](../mysql-order-timeout/scan.sql)、[close.sql](../mysql-order-timeout/close.sql) 和 [联调程序](integration.py)查看完整调用顺序。nats-py 2.13.0 已提供 [`StreamConfig(allow_msg_schedules=True)`](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/api.py)。在 `setup` 里调用 [`js.add_stream`](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/manager.py) 后，检查服务端返回的排程开关、文件存储和保留策略。Broker 的发布确认只表示保存了排程，不能证明订单已关闭。延迟触发与数据库不在同一事务里，必须保留补扫。

## 运行与验收

使用非 root 用户、Python 3.11+（保持断言开启）、pip、curl 和 tar。Linux x86_64 还需 dpkg-deb、sha256sum，macOS arm64 还需 shasum。脚本下载固定并校验的 NATS Server 2.15.3 和 MySQL 8.0.46 发行包，临时安装 nats-py 2.13.0 和 PyMySQL 1.1.2，只监听回环端口，不访问现网。

```sh
sh labs/nats-mysql-order-timeout/verify.sh
```

| 实验路径 | 独立读库结果 |
| --- | --- |
| 未到期提前唤醒，随后另有真正的排程消息 | 提前检查不关；JetStream 发布确认不等于投递，排程在目标 subject 到点后才可见。 |
| 同单两个独立排程；另一个订单提前付过 | 重复唤醒分别受理、跳过；已支付保留 7/11，已关订单两 SKU 仅恢复到 10/15 一次。 |
| 关单提交后故意不 ACK | 真实 JetStream 第 2 次投递，关单返回无需处理，库存不再增加，最后同步 ACK。 |
| 恢复首 SKU 后故障、完整回滚，返回 NAK | 旁观者确认 PENDING 与 7/11；Broker 再投时才关单到 10/15。 |
| 完全没有发布过排程 | 扫描第一轮收掉，第二轮无任何重复归还。 |
| Broker 到期前停止，到期后才用同一文件存储重启 | 停机期间扫描已完成关单；重启收到原来的迟到唤醒，库存保持 10/15。 |

2026-12-08 在 OpenAI 托管 Linux x86_64、CPython 3.12.16、真实单节点 JetStream 2.15.3（文件存储）和真实 MySQL 8.0.46 / InnoDB（TCP/TLS）联调。扫描循环在实验中以短间隔分批跑两轮，停机案例在 Broker 不可用时显式触发扫描；未验证外部调度平台集群、Broker 非正常断电或多副本、生产 ACL/TLS 与重试限额、真实支付回调/退款、订单写入+可靠发事件、RocketMQ 或生产延迟指标。

参考：[JetStream 排程消息头](https://docs.nats.io/reference/jetstream/api/headers/) · [NATS 2.15.3 官方发布](https://github.com/nats-io/nats-server/releases/tag/v2.15.3) · [消费确认](https://docs.nats.io/learn/jetstream/delivery-and-acknowledgment) · [业务场景](../../docs/scenarios/order-unpaid-timeout.md)。

<a id="wakeup-identity"></a>

## 到期提醒写的是 11 号单，正文却是 13，应该关哪一笔？

**解决什么业务问题？** 两笔订单都到期，库存各自独立。收到 `orders.expiry.11`，正文却是 `13`，按任一字段直接关单都会把歧义提醒当成正常业务触发。另一种错写是正文 `011`，直接转整数会把它归到 11。

**建议怎么使用？** 这条消息不选单。已有 JetStream 时，在消费者进入事务之前按约定校验编号，异常消息有限重投并报警。独立按 MySQL 的到期时间和付款状态补扫，扫描不读取可疑消息里的任何订单号。能接受扫描延迟时，可以只用[定时扫描](../mysql-order-timeout/README.md)，无需为这个问题引入消息系统。

### 接入与恢复

1. 本例只接受 1 至 9223372036854775807 的正整数主键，正文是无前导零的 ASCII 十进制字节。[wakeup_order 与 apply_wakeup](integration.py) 比对整个目标 subject 和正文。合法值形如 `orders.expiry.11` 与 `b"11"`。文本主键、前导零有业务含义或多租户共用编号时，先重新定义身份协议。两处相等仍需核实来源和发布权限。
2. 合法提醒在[同库事务](../mysql-order-timeout/run_lab.py)中执行[到期且仍待付的条件更新](../mysql-order-timeout/close.sql)。只有抢到状态迁移的一方归还库存，提交成功或确认无需变更后再 `ack_sync`。事务失败回滚，提交结果不明时丢弃连接，等待重投或补扫重查状态。若外部扣款未明，先[核对支付](../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)。
3. [拒绝路径](verify_wakeup.py)捕获 `InvalidWakeup` 后执行延迟 NAK，实验配置显式确认、`MaxDeliver=2`。错误字节不会随重投自愈。用流、消费者和投递消息序号核查[耗尽告警](#max-deliver-scan)，排查和修正发布方。告警只用于定位。若需断线后保留证据，事先配置[告警存储](#advisory-store)。[分页扫描](../mysql-order-timeout/scan.sql)按订单表独立推进，坏消息不会成为选单依据。

### 运行和核对

从仓库根运行。准备 Python 3.11+、本机 Unix socket 的 Docker、已有 `mysql:8.4` 镜像和 PATH 中的 [NATS Server 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)。在独立 Python 环境中准备 `nats-py==2.13.0` 和 `PyMySQL==1.1.2`。本次通过临时目录加载这两个 wheel，并把已校验的 ARM64 可执行文件路径传给 `LAB_NATS_SERVER`。

```sh
LAB_NATS_SERVER="$(command -v nats-server)" python3 -B labs/nats-mysql-order-timeout/verify_docker.py
```

[运行器](verify_docker.py)用正常模式启动，由它再启动优化子进程。两次使用不同的 [MySQL 临时容器](../../scripts/lab_mysql_docker.py)，仅绑定回环地址，MySQL 数据盘为 tmpfs，单节点 JetStream 使用临时文件存储。要求退出码为 0，在 `mode=0` 和 `mode=1` 下各核对以下结果。序号以实际流为准。

```text
IDENTITY target=11 body=13 seq=2 deliveries=2 advisory=1 pending_acks=0 orders=11,13:PENDING/7/11
IDENTITY target=11 body=011 seq=3 deliveries=2 advisory=1 pending_acks=0 orders=11,13:PENDING/7/11
IDENTITY valid=14 scans=[11,13],[] late=11,13:no-op closed=10/15 paid=12 future=15,16 untouched=7/11
```

**2026-12-19 实测**　macOS 26.5 arm64、CPython 3.13.7、JetStream 2.15.3、nats-py 2.13.0、Docker Desktop Linux arm64 的 MySQL 8.4.13 InnoDB/TLS、PyMySQL 1.1.2。第一条由真实 `@at` 排程产生，第二条直投目标 subject。每条两次投递的流序号相同，均收到对应告警，未见第三次投递。独立连接查到两笔仍待付，后续合法单 14 正常关闭。每页一单补扫关闭 11、13，二扫为空，迟到合法提醒不再释放。三笔已关单的两项预留都标记已归还，可售量各为 10/15。已付 12 和未到期 15、16 保持 7/11。符号、下划线、换行、空正文、非 ASCII 和越界等另做函数级检查。

**回归与范围**　原 `verify.sh` 已禁止优化模式。绕过该入口直接在 `-O` 下复用旧主联调函数，付款准备和漏发补扫曾被 [Python 跳过](https://docs.python.org/3.13/reference/simple_stmts.html#the-assert-statement)，输出成功却读到 12 已关、13 仍待付。现已显式执行，并在两种模式复测重复排程、已付款、漏发、提交后未 ACK、首个 SKU 后回滚重投、正常停机期间补扫、同存储重启与[重投上限](verify_max_deliver.py)。只覆盖上述路径。未测试生产发布鉴权、恶意同号伪造、真实支付、Broker 集群、自动死信处理或其他告警工单脚本的优化运行。原 8.0.46 记录保留原日期。

参考 [排程头](https://docs.nats.io/reference/jetstream/api/headers)、[消费者与重投上限](https://docs.nats.io/nats-concepts/jetstream/consumers)、[Python 客户端示例](https://github.com/nats-io/nats.py/tree/v2.13.0) 和[场景选型](../../docs/scenarios/order-unpaid-timeout.md#wakeup-identity)。

<a id="max-deliver-scan"></a>

## 关单提醒重投已到上限，订单还没关怎么办？

**解决什么问题？** 到期消息确实送到，消费者两次执行却都回滚，JetStream 达到这条消息对该消费者的投递上限。此时待确认数可以为零，但并不能据此判断订单已关、库存已归还。

**怎么使用？** JetStream 负责到期唤醒和有限重投，MySQL 是业务事实。Broker 发来的耗尽 advisory 用来报警和定位，不当关单命令。保留独立按订单表扫描的路径；消费者和扫描器调用同一个同库条件关单事务，只有订单仍未付、已到期且确实完成状态迁移时才归还该订单的库存。扫描的是到期订单而不是 Broker 待确认列表。

1. **配置消费者。** 为该 durable 设置显式 ACK、合理的 `AckWait` 与 `MaxDeliver`；失败回滚后按策略重试，完成或已确认本地结果后才 ACK。例程使用上限 2 和较短间隔，只为方便观察，不作生产推荐值。
2. **定位。** 用 `$JS.EVENT.ADVISORY.CONSUMER.MAX_DELIVERIES.<stream>.<consumer>` 收到真实告警，`stream_seq` 用于定位原消息（若尚保留）。示例的 Limits 保留策略下耗尽后正文还在，消息没有继续自动投递；告警不等于自动 DLQ，也不保证有持久化订阅。本节使用在线订阅，另见[告警处理器离线时的文件流验证](#advisory-store)。
3. **恢复。** 短暂失败恢复后由补扫重验原订单。若状态或预留持续不一致，转[有界退避及人工核查](../../docs/scenarios/order-unpaid-timeout.md#close-backoff)，不要让全批卡住；发现真实扣款或支付结果未知也不能直接按本实验关单。对旧消息重放或迟到唤醒继续走条件关单，已经关闭不重复释库。只有 MySQL 且能接受检测间隔时，直接用扫描方案，不必为这件事新加 JetStream。

```sh
sh labs/nats-mysql-order-timeout/verify.sh --max-deliver
```

**2026-12-14 实测**（OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、JetStream 2.15.3 / nats-py 2.13.0、MySQL 8.0.46 InnoDB / PyMySQL 1.1.2，两个隔离回环组件）：[上限和恢复断言](verify_max_deliver.py)。入队一次排程，实际到期后同原 Stream 序号投递 2 次；两次都在第一个 SKU 写入后注入故障，独立读核对未付与库存 7/11 没改。真实耗尽通知含原序号和 2 次；消费者无第 3 次、待确认归零但仍能查到正文。之后独立扫描修复 11 号订单，库存到 10/15，第二扫为空，人工构造的旧提醒再送一次也不重复归还。支付和未到期对照不动。故障为进程内注入、下一阶段恢复，不是支付平台或持续重试验证；未验证真实 DLQ、告警保留、云版或集群。

[NATS 消费者配置](https://docs.nats.io/nats-concepts/jetstream/consumers) · [JetStream 监控及 advisories](https://docs.nats.io/learn/monitoring/advisories-and-events) · [NATS Server 2.15.3 源码](https://github.com/nats-io/nats-server/blob/v2.15.3/server/consumer.go)。

<a id="advisory-store"></a>

## 告警处理器离线时，怎样追查没关掉的订单？

**解决什么问题？** 到期消息耗尽重投时，值班程序可能离线。恢复后想查到哪条提醒失败，还要保证就算找不到原消息，订单也能按期补处理。

**建议怎么使用？** 先保留独立的 MySQL 扫描。只需要清掉逾期预留且能接受扫描间隔时，这条路径就能工作。已有 JetStream 且需要事后排查时，在启用关单消费者前建一个单独的文件流，收取指定消费者的耗尽事件。与仅在线订阅相比，多了存储和保留期管理，但值班程序离线时已写入的事件仍可供以后核查。

### 接入点与边界

1. **预先配置告警流。** 在 [collect](verify_advisory_store.py) 中，`EXPIRY_INCIDENTS` 只接收 `$JS.EVENT.ADVISORY.CONSUMER.MAX_DELIVERIES.ORDERS_LAB.expiry_worker`。本例使用文件存储、上限 100 条和 3600 秒，按实际峰值和允许的离线时间调整。建流前发出的告警不会自动补录，超出容量或保留期也可能丢失。`no_ack=True` 控制告警流的发布确认，复核消费者仍显式确认。
2. **按订单表恢复。** 订单服务的 [exhaust 测试](verify_max_deliver.py) 对同一到期消息的两次投递都在写完第一种库存后注入故障，回滚后 NAK。独立任务调用 [scan_once](integration.py) 按到期时间和订单号翻页，复用 [条件关单与预留归还](../mysql-order-timeout/run_lab.py)。只有仍为待付且已到期的订单能在同一事务里关单并归还自己的预留。业务持续失败走[退避与人工核对](../../docs/scenarios/order-unpaid-timeout.md#close-backoff)。渠道扣款状态不清时先对账。
3. **离线后复核。** [review 和 locate](verify_advisory_store.py) 从告警流拉取事件，校验原流和消费者，取事件中的 `stream_seq` 调用 `get_msg`，再比对原消息的序号、主题和订单号。排程发布序号、到期消息序号、告警流序号含义不同。此处假设原流未被同名重建。若无法确认这一点，暂停按序号关联。错误码 `10037` 表示对应正文已找不到，此时保留待核查状态，不能猜订单号。其他查询错误向上传递。核查程序不写订单或库存。
4. **确认时机。** 示例只核对内存中的查询结果并逐条 `ack_sync`。若要产生持久工单，见[写工单后再确认](#incident-ticket)。告警只能辅助排查，未实现自动死信重投，也未证明告警必达。

### 运行与核对

沿用上方依赖和[启动脚本](verify.sh)。从仓库根执行以下命令。脚本只使用临时实例，测试中专门删除一条临时流里的到期消息来制造缺失，切勿把删除动作接到业务代码。

```sh
sh labs/nats-mysql-order-timeout/verify.sh --advisory-store
```

**2026-12-15 实测**，macOS 26.5 arm64、CPython 3.13.7、单节点 NATS Server 2.15.3 文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB TCP/TLS、PyMySQL 1.1.2。预取和全新下载两种方式均通过。关键输出如下。

```text
PASS before archive: live advisory for 14, new stream starts empty
PASS reader offline: 11 and 13 each rolled back twice, pending ACKs=0, archived=2
PASS broker stopped: scan=[14, 11, 13], each 7/11 -> 10/15, next scan=[]
PASS same-store restart: read 2 advisories, located order 11, other body missing (10037)
PASS review did not change orders or stock, paid and future untouched
```

- 14 先到期，在线订阅确实收到告警。取消订阅后建流，初始为零条。11、13 随后到期，无复核消费者时存下两条。三单在各自两次回滚后仍为 `PENDING`，库存均为 7、11。
- 主动删除 13 的到期正文，正常停止 Broker。此时扫描不依赖任何告警，按每页一单关掉 14、11、13。独立连接核对每单两笔预留都只释放一次，库存为 10、15，第二扫为空。
- 复用原目录正常重启，再创建复核消费者。两条事件的投递次数均为 2。只查得 11 的正文。测试端事先知道另一个序号对应 13，复核程序只能报告缺失。确认后无积压，已付 12 和未到期 15、16 保持原样。

离线复核实验在 Mac 也回归了无参数和 `--max-deliver` 两条路径。该实验未测真实支付渠道、生产调度、持久工单、同名流重建、自动过期、异常掉电或集群故障。

[官方告警主题](https://docs.nats.io/learn/monitoring/advisories-and-events) · [流保留限制](https://docs.nats.io/nats-concepts/jetstream/streams) · [消费上限](https://docs.nats.io/nats-concepts/jetstream/consumers) · [Python 客户端示例](https://github.com/nats-io/nats.py/blob/v2.13.0/README.md) · [业务选型](../../docs/scenarios/order-unpaid-timeout.md#advisory-store)

<a id="incident-ticket"></a>

## 关单告警处理到一半退出，怎样保住值班工单？

**解决什么业务问题？** 关单消费者连续失败，JetStream 已发出投递耗尽告警。若值班程序先确认、后写库，进程退出可能丢掉工单。若先写库、后确认，消息又可能重投。还有一种更隐蔽的错误是按旧序号给新订单建单。

**建议怎么使用？** 仅需日后查证时可用[文件流留存](#advisory-store)。要保存处理进度时，在告警流后增加 MySQL 收件表，按**每个来源的每条告警**建一次待核工单。该表不负责自动分派、关联订单或重投关单消息。只有扫描补漏需求时见[关单选型](../../docs/scenarios/order-unpaid-timeout.md#incident-ticket)。

### 接入方式

1. 在业务消费者启动前，按上一节建立独立的告警文件流。只有成功写入、仍在保留期且可重投的事件才有这条恢复路径。到期消费者本例最多投递 2 次。另一条链路由 `expiry_tickets` 持久拉取消费者读取告警，显式确认。为便于观察设置 `ack_wait=1` 秒、`max_ack_pending=1`、`max_deliver=-1`。生产按写库耗时和积压调整，避免把慢写当作失败。
2. 用 [incident.sql](incident.sql) 建表。在告警处理器调用 [handle](incident.py)，参数依次为空闲专用连接、由配置给出的稳定来源标识和收到的消息。标识须能区分账户、域和环境，重启后保持相同。来源和事件 `id` 均限制为 1 至 64 个允许的 ASCII 字符，使用区分大小写的二进制复合主键。确认消息来自可信的告警发布方，示例只检查主题、事件类型、流、消费者、序号和投递次数，未配置生产权限。
3. 事务内插入原始字节与原流序号，`order_id` 留空。遇到重复键 1062，在同一事务锁定读取既有内容。逐字节相同可重放，不改处理状态。即使只是重新编码 JSON，字节变了也拒绝覆盖。提交成功后才 `ack_sync`。数据库提交结果不明则丢弃连接，交给同一持久消费者重试。确认应答不明时允许再次收到。不同告警 ID 仍可能来自同一故障。
4. 默认将冲突、格式错误、死锁等异常向上传递，不确认。临时故障退避后重试。持续冲突应保留原文并转人工，单条在途配置会阻塞后续事件。允许异文留证后继续消费时，可选[工单冲突隔离](#ticket-conflict)。另需监控待核记录，控制原文的读取权限与保留期限。样例为单条同步写入，未测并发吞吐。
5. 订单业务独立调用 [scan_once](integration.py)。耗尽事件中的 `stream_seq` 在原流生命周期内才有定位意义。即使当前主题、正文和序号彼此一致，也不能证明这是原流。未保留可信历史映射时保持待核，不拿工单里的序号当订单号。

### 运行与核对

沿用本页开头的依赖。从仓库根运行下列命令。[测试程序](verify_incident.py)只重建本次临时实例中的源流，保留告警流，并使两个专用子进程直接退出。不要在业务环境执行故障注入。

```sh
sh labs/nats-mysql-order-timeout/verify.sh --incident
```

2026-12-15，北京时间，macOS 26.5 arm64、Python 3.13.7、NATS Server 2.15.3 单节点文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TCP/TLS、PyMySQL 1.1.2。使用校验过的隔离发行包跑两次，再从头下载跑一次，以下六行均一致。

```text
PASS same-name recreation: old order 11 now resolves to 13 by sequence alone, two distinct event IDs
PASS exit before commit: 0 tickets, delivery 2 created one OPEN ticket and ACKed
PASS exit after commit before ACK: delivery 2 preserved REVIEWING, 2 tickets, 0 pending
PASS caller transaction refused without committing or rolling it back
PASS conflicting payload rejected, both order IDs NULL, both orders PENDING with stock 7/11
PASS broker stopped: scan=[11, 13], stock 10/15 once, next=[], paid and future untouched
```

| 故障或对照 | 核对结果 |
| --- | --- |
| 11 号两次关单回滚后，删除原流，同名重建并令 13 号也两次回滚 | 两个不同事件 ID 的原流序号相同。故意违反[旧查询](verify_advisory_store.py)的前提，两个查询均返回 13。两张工单都未填订单号。 |
| 插入后、提交前退出 | 写连接能读到该行，独立连接不可见。退出后表仍为空。换连接从同一持久消费者取得第 2 次投递，建成一张 OPEN 工单。 |
| 第二条告警提交后、确认前退出 | 独立连接能读到第二张工单，把它改为 REVIEWING。重投核对原文后确认，仍只有两张工单，状态保留，待投递和待确认均为 0。 |
| 同 ID 异文和调用方事务 | 直接构造修改过的字节测试冲突，未向 Broker 伪造告警。另在已有事务内尝试写工单，确认调用方未提交的修改仍在且未被提前提交。 |
| 关闭 Broker，按订单扫描 | 两张工单写完时订单均仍为 PENDING，库存各为 7/11。扫描 11、13 后每单恢复到 10/15，第二轮为空。已付 12 和未来到期的 14 至 16 未动，工单不变。 |

这是进程在明确的提交边界直接退出。未注入 COMMIT 或 ACK 应答丢失、数据库宕机、源流自动恢复、工单系统外部调用、自动死信重投或真实支付。测试数据为合成订单。

[JetStream 告警](https://docs.nats.io/learn/monitoring/advisories-and-events) · [消费者配置](https://docs.nats.io/nats-concepts/jetstream/consumers) · [2.15.3 事件字段](https://raw.githubusercontent.com/nats-io/nats-server/v2.15.3/server/jetstream_events.go) · [事件 ID 生成](https://raw.githubusercontent.com/nats-io/nats-server/v2.15.3/server/consumer.go) · [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [事务提交](https://dev.mysql.com/doc/refman/8.0/en/commit.html) · [PyMySQL 示例](https://raw.githubusercontent.com/PyMySQL/PyMySQL/v1.1.2/docs/source/user/examples.rst)

<a id="ticket-conflict"></a>

## 同一告警号来了不同原文，怎样让后面的关单工单继续处理？

**解决什么业务问题？** 值班程序发现同一来源、同一事件 ID 已有工单，但这次收到的字节不同。原工单可能已经有人在处理。覆盖它会丢失历史，直接确认会丢掉本次差异。单条在途且无限重投时，一直拒绝又会让下一条告警无法交付。

**建议怎么使用？** 后续告警相互独立、允许人工稍后裁决、已有可靠的隔离存储和复核流程时，选择先存证再确认。需要严格按顺序裁决、没有隔离保留能力或来源不可信时，仍用[默认工单路径](#incident-ticket)暂停确认。增大在途上限只能留出更多并行位置，无法替值班人员保留这次冲突。

### 在告警处理器接入

1. 先建 [expiry_ticket](incident.sql)，再在同一 InnoDB 库建 [expiry_conflict](quarantine.sql)。复用原持久拉取消费者和显式 ACK。调用 [handle](incident.py) 时传 `await handle(db, source, msg, quarantine_conflicts=True)`。默认关闭。沿用上节的可信账户和域标识、受限的事件 ID 和空闲专用连接。原文上限 65535 字节。
2. 工单主键冲突时，在同一事务里用 `FOR SHARE` 读原行。字节相同仍按普通重投处理。只有确认同号异文才保存一对原文。原工单不改写，隔离行初始为 OPEN，交给复核流程。新消息的 SHA-256 只用于与来源、事件 ID 一起定位记录。重复键时须核实 `ticket_raw` 和 `incoming_raw` 都逐字节一致，保留已有隔离进度。重新编码 JSON 也可能产生新的字节版本。
3. 事务提交成功后再调用 `ack_sync`。若已提交但未确认，下一次投递可复核已有证据。死锁、隔离表不可用、查无原工单、证据不一致时不确认。暂时故障退避后重试。提交结果不明时丢弃连接再用新连接复核。证据损坏则停下来查可信备份，不凭摘要猜内容。
4. 人工核查要能查到来源、事件 ID、两份原文和处理状态。限制原文访问，统一制定工单与隔离记录的保留期限，外键会阻止删除仍被引用的工单。此方案增加原文存储和人工复核成本。此入口遇到缺少 ID 或格式错误仍会阻塞。满足归档条件时，部分坏消息可另走[按归档位置留证](#unidentified-alert)。
5. 确认表示告警已保存，工单与订单状态各自独立。即使没有告警，仍由 [scan_once](integration.py) 重新核对订单到期时间、付款状态和预留。业务选型与扣款不明的处理见[超时关单](../../docs/scenarios/order-unpaid-timeout.md#ticket-conflict)。

### 运行与证据

沿用本页开头的依赖。在仓库根运行下列命令，退出码应为 0。脚本仅在临时实例中安装故障触发器、制造和还原副本损坏，结束后清理临时库。故障注入语句只供测试。

```sh
sh labs/nats-mysql-order-timeout/verify.sh --quarantine
```

2026-12-15，北京时间，macOS 26.5 arm64、Python 3.13.7、单节点 NATS Server 2.15.3 文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TCP/TLS、PyMySQL 1.1.2。[验证程序](verify_quarantine.py)使用合成订单。11、13 两单各两次执行关单事务并在第一种库存写入后回滚，JetStream 实际生成两条耗尽告警。按告警到达顺序测试，在 MySQL 为第一条预置原文不同的工单，两条 Broker 消息均未修改。

```text
PASS strict policy: first alert unacked, second waiting, pull timed out
PASS failed insert: MySQL 1644, 0 conflicts, first still unacked, second waiting
PASS committed without ACK: one OPEN conflict with both original byte strings
PASS reconnect: same incoming digest but damaged ticket copy, no ACK
PASS delivery 5: both payloads verified, REVIEWING preserved, one conflict, ACKed
PASS second alert: first delivery created its own OPEN ticket, 0 pending, 0 unacked
PASS broker stopped: scan=[11, 13], each stock 7/11 -> 10/15 once, next=[]
```

| 第一个告警的投递 | 独立连接和消费者观察到的结果 |
| --- | --- |
| 1 · 默认暂停 | `max_ack_pending=1`、`max_deliver=-1`，第一条待确认，第二条待投递。当前确认窗口内再次拉取超时。 |
| 2 · 隔离写失败 | 开启隔离，用 MySQL AFTER INSERT 触发器注入错误 1644。隔离行数为 0，原工单仍是 REVIEWING，第二条仍等待。 |
| 3 · 提交后断开 | 移除测试触发器，保存一条 OPEN 记录，核对两份原文。故意不发 ACK，关闭客户端。 |
| 4 · 隔离证据不全 | 新连接将隔离进度置为 REVIEWING，故意损坏隔离表中的原工单副本。即使收到的告警和摘要一致，仍拒绝确认，第二条继续等待。 |
| 5 · 恢复后重投 | 仅还原测试损坏的副本。两份原文相符，保留一条 REVIEWING 隔离记录，原工单仍为 REVIEWING。确认后第二条首次投递即建 OPEN 工单，最终待确认和待投递均为 0。 |

两条告警处理完时，两单均仍为 PENDING，库存各为 7/11。停止 Broker 后订单扫描各归还一次到 10/15，二扫为空，已付和未到期订单未动。上述五次是**告警消费者**的投递次数，包含故障注入。到期消息消费者的上限仍是两次。

未验证多写者竞争、真实提交或 ACK 回包丢失、集群故障、人工裁决、无标识报文隔离、自动死信重投或真实支付渠道。

[MaxAckPending 与 MaxDeliver](https://raw.githubusercontent.com/nats-io/nats.docs/master/nats-concepts/jetstream/consumers.md) · [投递耗尽告警](https://docs.nats.io/learn/monitoring/advisories-and-events) · [2.15.3 消费者源码](https://raw.githubusercontent.com/nats-io/nats-server/v2.15.3/server/consumer.go) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [错误回滚范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [触发器中的错误](https://dev.mysql.com/doc/refman/8.0/en/trigger-syntax.html) · [SIGNAL](https://dev.mysql.com/doc/refman/8.0/en/signal.html)

<a id="unidentified-alert"></a>

## 关单告警缺少事件 ID 或正文损坏，如何留证并继续建单？

**解决什么业务问题？** 告警消费者一次只允许一条未确认。第一条连 JSON 都解析不了，后续真实工单就会积压。直接丢弃会失去追查依据，用正文去重又会把两个位置上的相同告警合并。

**建议怎么使用？** 只有来源受控、每次新建归档流都能分配从未使用过的名字、且允许事后复核时，才启用下述隔离。需要复用流名时见[归档换代](#archive-generation)。不能证明归档身份时，暂停确认并通知值班人员。已有相同事件 ID 但原文不同，走[冲突隔离](#ticket-conflict)。仅需保障关单，可直接做[订单补扫](../../docs/scenarios/order-unpaid-timeout.md)，无需为此引入工单。

### 接入

1. 提前归档指定订单消费者的 `MAX_DELIVERIES` 主题。实验用文件流、`no_ack=True`、最多 100 条、保留 1 小时。[工单读取器](verify_incident.py)用持久拉取、显式 ACK、`MaxAckPending=1`、`AckWait=1s`、不限重投次数。订单消费者另设最多投递 2 次。生产按停机窗口和流量扩容，监控积压和最老待核记录，按写入耗时调整确认期限。流保留期限和容量仍会限制恢复。
2. 依次执行 [incident.sql](incident.sql) 和 [unidentified.sql](unidentified.sql)。在告警拉取循环传入独占的空闲 PyMySQL 连接（示例为 autocommit、元组游标）、可信账户与域对应的稳定来源键、归档流名和消费名。来源键和流名均限制在 64 个 ASCII 字符内，见 [identity_part](incident.py)。从受控连接和部署配置确定来源，限制主题发布权限，不能从正文取来源。调用 [handle_delivery](unidentified.py) 后无需再次确认。

   ```python
   from unidentified import handle_delivery

   msg, = await sub.fetch(1, timeout=5)
   result = await handle_delivery(db, source, archive, consumer, msg)
   ```

3. 入口先核对主题、实际流、消费者和归档流序号。[解析器](incident.py)只将 1 至 65535 字节内的 UTF-8 或 JSON 解码错误，以及通过指定事件类型、原流、原消费者、序号和投递次数字段校验但缺 `id` 键的报文送入隔离。重复字段、非法 ID、意外结构、越界长度等继续报错，停止确认。可识别告警仍写工单，同号异文在此入口默认停止确认。
4. 主键用 `(source_key, archive_name, msg.metadata.sequence.stream)`。不要取正文里的订单流序号、投递次数或正文摘要。主键冲突时在事务中用 `FOR SHARE` 核对主题、原因和逐字节原文。内容一致保留处理进度，提交后才调用 `ack_sync`。证据不符须暂停，核实归档和数据库后再决定如何修复。严禁依据新消息直接覆盖旧证据。写入失败回滚，提交结果未知时废弃连接，确认超时等重投再核对，临时故障退避重试。
5. 将隔离表纳入值班复核，限制读取，协调原文和归档保留期限。原文仅含正文，不含消息头。正常工单和隔离记录均不授权改订单。仍由 [scan_once](integration.py) 核对付款、到期和库存，支付结果不明先对账。

### 复现与核对

按本页运行前提，以非 root 用户在仓库根目录运行。脚本校验发行包、启用回环实例、用独立连接核对提交结果，退出时移除临时实例。

```sh
sh labs/nats-mysql-order-timeout/verify.sh --unidentified
```

2026-12-15，macOS 26.5 arm64、Python 3.13.7、NATS Server 2.15.3 单节点 JetStream、nats-py 2.13.0、MySQL 8.0.46 InnoDB、PyMySQL 1.1.2。[故障注入与逐步断言](verify_unidentified.py)先向私有实例写入四条人工样本（截断 JSON、缺 ID、重复的截断 JSON、含 NUL 的非 UTF-8 正文）。第五条由 JetStream 在订单 11 关单事务连续两次回滚后真实生成。核对下列输出及脚本退出码 0。

```text
PASS boundaries: empty/oversize, duplicate fields, invalid scope or shape stay outside isolation
PASS strict: invalid JSON, wrong stream/consumer rejected; 4 waiting, 1 unacked
PASS storage failure: 1644, zero evidence, no ACK, next deliveries blocked
PASS commit before disconnect: one OPEN entry by archive position, no ACK
PASS delivery 5: subject, reason and bytes verified; REVIEWING retained, one entry
PASS evidence: missing ID, equal bytes at distinct positions, non-UTF8 with NUL; four rows
PASS genuine alert: first delivery, one OPEN ticket with no order binding, 0 pending, 0 unacked
PASS new archive: same bytes at sequence 1, separate fifth row; original review unchanged
PASS broker stopped: scan=[11], stock 7/11 -> 10/15 once, next=[], paid and future untouched
```

首条第 2 次投递触发 MySQL 错误，第 3 次提交后刻意断开且未 ACK。第 4 次分别改坏三项证据，均拒绝确认，再从已知样本恢复。第 5 次确认后，后续工单与四份证据并存。只在实验中移除已消费完的旧流，换新名再投同文验证序号 1 的独立性。停止 Broker 后，补扫才将订单 11 从待付改为已关。未实测数据库提交回包丢失、并发隔离、权限配置、人工裁决或同名重建识别。若旧名复用且序号与内容相同，这套键无法辨别两代报文。

官方资料与示例见 [消费配置](https://github.com/nats-io/nats.docs/blob/master/nats-concepts/jetstream/consumers.md) · [投递元数据与同步确认](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/aio/msg.py) · [客户端联调示例](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/tests/test_js.py) · [耗尽告警](https://docs.nats.io/learn/monitoring/advisories-and-events) · [二进制原文](https://dev.mysql.com/doc/refman/8.0/en/blob.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [注入写入失败](https://dev.mysql.com/doc/refman/8.0/en/signal.html)。

<a id="archive-generation"></a>

## 关单告警归档沿用原名，旧消费者还能确认新流的消息吗？

**解决什么业务问题？** 值班系统刚把一条坏告警保存到 MySQL，JetStream 归档就被删除并沿用原名重建。若序号和原文也相同，新报文可能继承旧记录的 RESOLVED。即使修复了证据主键，复用同名持久消费者时，旧请求的迟到确认仍可能让新消息从待确认列表消失。

**建议怎么使用？** 能换流名就用[原有不复用流名的方案](#unidentified-alert)。必须沿用原名时，把归档身份同时用于存证和选择消费者。前提是归档来源可信，能在启用消费前登记每一代，能阻止旧消费者名被重新分配。没有这些条件应暂停消费并人工核对。只求订单最终关掉时，直接采用[独立补扫](../../docs/scenarios/order-unpaid-timeout.md)。归档工单用于追查失败。

### 归档和消费接入

1. **部署端**在受控账户和默认 JetStream 域预建文件流，单一主题为 [ADVISORY](verify_max_deliver.py)，`no_ack=True` 控制归档接收时的发布回执。流元数据设 `expiry.archive` 业务标签。将稳定的来源键、流名、标签和原始 `created` 随部署审批独立保存。用 [describe](archive_generation.py) 读取服务端原值。保留小数秒精度，不转换成秒级时间。在本例中来源、标签和时间串须通过 [identity_part](incident.py)，流名只用 1 到 64 位 ASCII 字母、数字、下划线或短横线。
2. **每代单独建消费者**。按 [ApprovedArchive.durable](archive_generation.py) 从四个字段派生消费者名。预建 `DeliverPolicy.ALL`、显式确认、每次最多一条待确认、无限重投的持久拉取消费者，不过滤子主题，读取完整正文。见[实验里的 provision](verify_archive_generation.py)。这里确认的是消费结果，独立于发布回执。样例的确认等待为 1 秒，仅用于加速重投。
3. **MySQL** 使用 [incident.sql](incident.sql) 和 [archive_generation.sql](archive_generation.sql)。新表保留来源、流名、标签、创建时间及归档序号五个键字段。[旧表](unidentified.sql) 只供原路径及对照实验。切换前停旧入口，核对存量并处置尚未确认的投递。两张表互不迁移，重读旧归档可能把已在复核的记录重新列为 OPEN。不能按当前流的创建时间补填历史证据。
4. **值班服务**从已批准记录读四个字段，使用同一来源的 nats-py 连接 `nc` 和独占空闲 PyMySQL 连接 `db`（autocommit，元组游标）。以下是异步消费一条的步骤。正常循环复用绑定，退出时取消订阅，超时和退避由调用方处理。

```python
from archive_generation import ApprovedArchive

plan = ApprovedArchive(source, archive, label, created)
sub = await plan.bind(nc)
msg, = await sub.fetch(1, timeout=5)
outcome = await plan.handle(nc, db, msg)
```

[读取器](archive_generation.py)只绑定已存在的消费者，绑定前、写库前、提交后确认前均核对标签和创建时间。消息还须符合预期流名、消费者、主题和有效序号。最后一次核对和 ACK 之间仍可能换流，因此旧消费者名必须永不复用。禁止从备份导回旧消费者名。消费者配置只在绑定时校验，运行期间不要改动配置、标签或重建同名消费者。拉取和处理使用同一条受控连接。不能用每次重试时读到的最新流信息自动替换旧审批。

### 失败和恢复

- **换流或身份不明**　停止确认，保留已提交的旧证据。核对旧归档剩余消息与新流来源，经批准后再切换。旧投递不能传给新消费者补确认。删除归档前未保存的内容无法靠新流还原。
- **写入失败或回包不明**　[存证事务](unidentified.py)仅隔离指定格式的缺 ID 或损坏报文。写入失败回滚。提交结果不明时弃用连接，换连接等待重投。相同主键需核对主题、原因和原始字节，不符则停止确认并从可信留档复核。已提交但 ACK 超时也按同一套逻辑恢复。
- **有效告警跨代重放**　[工单](incident.py)继续用来源和事件 ID 去重，原文一致保留人工进度，同号异文在此入口暂停。工单不填订单号。若重建的是原到期提醒流，另看[为什么不能按序号找原订单](#incident-ticket)。

### 运行和核对

在仓库根用非 root 用户运行。需要 Python 3.11+ 且开启断言，另需 pip、curl、tar，macOS arm64 上需 shasum。[脚本](verify.sh)使用独立回环端口和临时数据，下载并校验 [MySQL](../mysql-commission-settlement/mysql-macos-env.sh) 与 [NATS](nats-env.sh) 的固定发行包。实验会删除并重建自己的临时归档，不对外部实例执行。

```sh
sh labs/nats-mysql-order-timeout/verify.sh --archive-generation
```

[实验](verify_archive_generation.py)复用[投递耗尽流程](verify_quarantine.py)。订单 11、13 各两次关单回滚，收集服务器产生的两条耗尽告警。再用独立测试归档按指定位置回放，坏报文由实验注入。提交后的异常在客户端显式注入，换流、确认、重投和读写均使用真实组件。

| 对照 | 实际观察 |
| --- | --- |
| 两代都只投一条坏消息，复用流名及消费者名 | 旧请求迟到确认后，新消费者确认位置从 0 变 1，待确认从 1 变 0，此时新请求未处理完 |
| 只改为每代独立消费者 | 旧确认未送达时位置仍是 0，待确认 1，只有新消费者确认后才到 1 |
| 两代的第 2 条均为相同坏报文，连标签也相同 | 旧表只剩一条 RESOLVED。新表分别保留旧 REVIEWING 与新 OPEN。换流发生在旧代证据提交后、确认前，旧处理器停止确认 |
| 新证据提交后中断，再故意改坏新行 | 即使旧行原文相同也拒绝确认。仅从已知测试样本修复，再次重投未多写，后续有效事件正常建单 |
| 同一有效事件跨代出现，另一个事件随后送达 | 一张 REVIEWING、一张 OPEN，均未绑定订单。最终确认到序号 3，待投递和待确认为零 |
| Broker 停机 | 由 [scan_once](integration.py) 补关 11、13 号，各自两项库存从 7/11 回到 10/15，复扫为空，已付款和未来到期订单未动 |

脚本自动断言并清理。要在[独立观察连接](verify_archive_generation.py)核账，可在清理前、最后一次补扫前执行以下 SQL。预期两条证据的创建时间不同，原文十六进制都是 `7B2274797065223A`。两种工单状态各一张，关联订单数均为 0。

```sql
SELECT source_key, archive_name, archive_label, stream_created, archive_seq, status,
       HEX(raw_payload) AS payload_hex
FROM expiry_archive_evidence
WHERE source_key='lab.account.default' AND archive_name='EXPIRY_INCIDENTS'
ORDER BY stream_created, archive_seq;

SELECT status, COUNT(*) AS tickets, COUNT(order_id) AS bound_orders
FROM expiry_ticket GROUP BY status ORDER BY status;
```

2026-12-18，macOS 26.5 arm64，CPython 3.13.7、NATS Server 2.15.3 单节点文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TCP/TLS、PyMySQL 1.1.2。隔离发行包和重新下载两种运行均通过，独立副本运行接入片段与核账 SQL。分别忽略创建时间、复用消费者名、取消提交后核对、从主键去掉创建时间、放过原文不符，五个改动都让实验失败。关键输出如下。

```text
PASS fixed durable: late completion advanced the new floor 0 -> 1, unacked 1 -> 0
PASS distinct durable: late completion left new floor=0, unacked=1 until current ACK
PASS damaged new evidence: matching old bytes did not authorize ACK; floor=1
PASS redelivery: two evidence rows, one REVIEWING ticket plus one OPEN, floor=3, pending=0
```

旧归档与新归档若连标签和创建时间都一致，这套方法不能分辨。未验证同身份灾备克隆、集群故障、跨机部署、生产权限与审批、数据库提交回包真实丢失、历史迁移或自动死信重投。不能凭告警直接关单、重复还库存或判断支付渠道结果。

官方资料见 [流元数据](https://docs.nats.io/nats-concepts/jetstream/streams)、[消费者确认](https://docs.nats.io/nats-concepts/jetstream/consumers)、[服务端创建时间与 ACK 主题](https://github.com/nats-io/nats-server/blob/v2.15.3/server/jetstream_api.go)、[绑定已有消费者的测试](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/tests/test_js.py)、[客户端确认实现](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/aio/msg.py)和 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
