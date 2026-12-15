# JetStream 到点检查 + MySQL 扫描补漏

**解决什么问题？** 订单到期想尽快检查，但发布漏掉、Broker 临时停机、数据库回滚或消费确认丢失都不能漏关或重复归还。待付款订单最终以 MySQL 的到期时间和本地状态为准。

**怎么使用？** 已有 NATS 的项目用 JetStream 一次性 `@at` 到期发一条唤醒，保留 MySQL 周期扫描。消息消费者和扫描器调用同一个 [InnoDB 条件关单](../mysql-order-timeout/README.md)，数据库提交后才 ACK；扫描永远重新检查到期及订单状态。只有这条真实 NATS 路径经过联调，不能把结果套到 RocketMQ 的接口或确认语义。

| 部件 | 职责和接入点 |
| --- | --- |
| 下单服务 | 持久化预留、PENDING、到期时间后再安排消息；本例直接装入这些记录，模拟未发消息由扫描补偿。可靠发布和 Outbox 是可独立验证的后续步骤。 |
| JetStream | Stream 覆盖 `orders.schedule.*.*` 和 `orders.expiry.*`，开启 `allow_msg_schedules`。把订单 ID 发给排程 subject（如 `orders.schedule.11.original`），头 `Nats-Schedule: @at <RFC3339时间>` 和 `Nats-Schedule-Target: orders.expiry.11`，两者不能相同。生产为同一排程身份保留稳定的排程 subject；示例刻意发两个独立排程来测试重复。 |
| 消费与扫描 | 持久订阅只收目标 subject，显式 ACK。收到后用当前可信时间重新做状态迁移；已支付、已关单或未到期都不改库存。事务失败回滚并 NAK；确定已提交或安全无变化才 ACK。周期扫描每轮重置游标，独立于 Broker 可用性。 |

用 [MySQL schema.sql](../mysql-order-timeout/schema.sql)、[scan.sql](../mysql-order-timeout/scan.sql)、[close.sql](../mysql-order-timeout/close.sql) 和 [联调程序](integration.py)查看完整调用顺序。Python 客户端 2.13.0 的 StreamConfig 不暴露排程字段，例程用原生 JetStream create API 显式传配置；其他 SDK 可以检查等价配置，不能照搬 API 名称。Broker 的发布确认只表示保存了排程，不能证明订单已关闭。延迟触发与数据库不在同一事务里，必须保留补扫。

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
4. **确认时机。** 示例只核对内存中的查询结果并逐条 `ack_sync`。若要产生持久工单，应先保存复核结果、处理重复再确认。告警只能辅助排查，未实现自动死信重投，也未证明告警必达。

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

本次在 Mac 也回归了无参数和 `--max-deliver` 两条路径。未测真实支付渠道、生产调度、持久工单、同名流重建、自动过期、异常掉电或集群故障。

[官方告警主题](https://docs.nats.io/learn/monitoring/advisories-and-events) · [流保留限制](https://docs.nats.io/nats-concepts/jetstream/streams) · [消费上限](https://docs.nats.io/nats-concepts/jetstream/consumers) · [Python 客户端示例](https://github.com/nats-io/nats.py/blob/v2.13.0/README.md) · [业务选型](../../docs/scenarios/order-unpaid-timeout.md#advisory-store)
