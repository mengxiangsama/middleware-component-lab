# NATS JetStream + SQLite 防止订单积分重复入账

先看[订单奖励选型](../../docs/scenarios/paid-order-reward.md)。如果生产者可能换事件号，直接看[按订单入账与冲突核查](#order-reward)。收到重复会员号或积分重试耗尽时，见[隔离和找回](#reward-quarantine)。下方原例只覆盖事件号和内容都不变的重投。

## 适用场景

订单支付后，积分服务消费支付事件，为会员加积分。Worker 可能在提交积分事务后、发送 ACK 前断开连接。JetStream 会重投未确认的消息。积分服务用事件 ID 去重，同一支付事件重投后仍只加一次积分。

| 组件 | 分工 |
| --- | --- |
| [NATS JetStream](../../docs/components/messaging.md#nats-jetstream) | 持久保存 `orders.paid` 消息，为 durable pull consumer 保存消费状态，并在等待 ACK 超时后重新投递。 |
| SQLite | 保存已处理的事件和会员余额。同一数据库事务内登记事件和更新积分，使这两步一起提交或回滚。 |

## 接入步骤

1. 启用 JetStream，创建订阅 `orders.paid` 的 Stream，发布 JSON 事件，检查发布确认。每条事件携带生产方生成的稳定事件 ID。实验使用 `ep-1001`，给会员 42 加 100 积分。
2. 创建名为 `rewards` 的 durable pull consumer，启用逐条显式确认（`AckExplicitPolicy`），设置 `AckWait`。两个 Worker 分别连入 JetStream，按需从同一个 durable consumer 拉取消息。
3. Worker 打开 SQLite 事务，向 `processed_events` 插入事件 ID。以 `event_id` 为主键，使用 `ON CONFLICT(event_id) DO NOTHING`。插入一行时才更新 `balances`。若插入零行，表示该事件已经处理，余额保持原值。
4. 确认数据库事务成功后调用 `DoubleAck(ctx)`，等待服务端确认收到并处理 ACK。数据库提交与消息确认是两个操作，夹在两者之间的断连仍可能触发重投，因此重复投递也走同一事务逻辑。

## 本地验证

准备 Go 1.24+、支持 CGO 的 C 编译器和可下载 Go 依赖的网络。实验使用 NATS Server 2.12.2、nats.go 1.47.0 和 go-sqlite3 1.14.33。从仓库根目录运行下面的命令。

```sh
(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go run .)
```

程序在本机回环地址启动内嵌 NATS Server，并使用临时目录存放 JetStream 数据和 SQLite 数据库。预期结果如下。

| 阶段 | 验证结果 |
| --- | --- |
| Worker A 首次拉取 | `NumDelivered=1`。提交积分事务后断开 NATS 连接，待确认消息由 JetStream 保留。 |
| Worker B 拉取同一 durable consumer | `AckWait` 超时后收到相同 Stream 序号，`NumDelivered=2`。SQLite 检测到相同事件 ID，余额仍为 100。 |
| Worker B 确认完成 | `DoubleAck` 成功后，`NumAckPending=0`，库中只有一条事件处理记录。 |

实验把 `AckWait` 设为 1 秒以便观察。接入真实服务时，根据处理耗时设置确认窗口和重投策略。本实验覆盖单节点上的 Worker 断连与重投。Broker 重启、集群故障转移和跨服务副作用需要在各自的部署环境验证。

## 实测记录

2026-11-24 在 macOS 26.5 ARM64 上，使用 Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0 和 SQLite 3.51.1 运行上述命令。第一次和第二次投递的 Stream 序号均为 `1`，投递次数分别为 `1` 和 `2`。第二个 Worker 成功确认消息，最终会员 42 的余额为 100 积分，事件登记为 1 条，待确认消息为 0 条。

## 官方资料

- [NATS Server 2.12.2](https://github.com/nats-io/nats-server/releases/tag/v2.12.2) · [nats.go 1.47.0](https://github.com/nats-io/nats.go/releases/tag/v1.47.0)
- [Go durable pull consumer 示例](https://examples.nats.io/examples/jetstream/pull-consumer/go/) · [AckWait 与重投](https://docs.nats.io/learn/jetstream/acknowledgment) · [Go DoubleAck 示例](https://examples.nats.io/examples/jetstream/ack-ack/go/)
- [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html) · [go-sqlite3 编译说明](https://github.com/mattn/go-sqlite3/tree/v1.14.33#compilation)

<a id="order-reward"></a>
## 同一笔订单换了消息号，还会再送一次积分吗？

**业务目标**　会员 42 的订单只应送 100 分。生产者先发 A，再发 B，两次事件号不同。用上面的 `credit` 试算会入账 200 分。反过来，复用 A 却把会员改为 43，原逻辑会当作已处理，查不到差异。[对照测试](reward_test.go)直接调用原函数，原消息格式没有订单号。

**建议**　按订单确定奖励份数，按事件号追溯消息。示例只处理单商户、每单一次的 `ORDER_PAID`，由可信上游提供已核准的正整数积分和规范化标识。撤单、退款和规则追补需要独立的冲正或补差流水。跨商户或允许多种奖励时，先明确商户、订单、奖励类型及实际发放次数的唯一范围。

### 接入积分消费者

1. 发布方传入不可变快照，例如 `{"event_id":"A","order_id":"order-1","member_id":42,"points":100}`。实验让每次发布都进入流，验证数据库能否识别重复。向指定的持久消费者投递，使用逐条确认。测试的 `AckWait=1s`、`MaxDeliver=6` 只为复现重投。
2. 按 [openLedger](reward_test.go) 在同机共享一个 SQLite 文件，连接参数用 `_txlock=immediate&_busy_timeout=3000&_foreign_keys=on`。在空库运行 [rewardSchema](reward.go)，从积分消费循环把每条消息交给 `handleReward`。这套表独立于原示例，旧的事件 ID 表没有订单映射，迁移前必须先从可信历史补齐并对账。
3. 先检查原文是否符合[四字段约定](#reward-quarantine)。合法数据由 `postReward` 在同一事务写入 `received`，再比对该事件首次收到的订单、会员和分值。事件号不同也要检查 `awards.order_id`。新订单写一份奖励流水、累加 `balances`，并要求两次写入各影响一行。两个写者由 SQLite 串行处理。遇到锁超时、写入失败或提交失败，不确认消息。
4. 核查记录按收到的四个字段去重，写完读回原因。提交成功才调用 `DoubleAck`。若确认结果未知，保留原身份应对重投。不要在返回错误时再手工加分。

| 结果 | 数据库变化 | 处理方式 |
| --- | --- | --- |
| `CREDITED` | 首笔奖励及余额一起提交 | 正常确认 |
| `REPLAY` | 同单同人同分，换号时保留新的事件映射 | 只确认，不再累加 |
| `EVENT_CONFLICT` | 已知事件号换单、换人或改分，保留原映射 | 写入 `review` 后确认 |
| `ORDER_CONFLICT` | 新号对应旧单，会员或分值不同 | 保留新号映射和 `review`，原奖励不变 |

在测试库执行[核查查询](review.sql)，同时看本次请求、该事件首次绑定的内容、请求订单实际入账的流水。C 首次绑定会员 43，但原单入账事件是 A、获赠会员是 42。B 先绑定订单 1，再请求订单 2，后者无奖励也要显示。按原单与本次订单回查会员余额。保留首次入账记录，回查支付事实和奖励规则后另行审批。确认只代表本次差异已留存，无法证明先到的内容正确。相同冲突反复投递只留一份，示例不统计投递次数。

### 运行与核对

与原示例共用 [go.mod](go.mod) 和 Go 1.24+、CGO、C 编译器。无需预装 NATS 或 SQLite。仓库根执行下列命令，测试在回环地址随机端口启动真实 JetStream，在临时文件库中逐项查表，结束后自动清理。

```sh
(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go test -count=1 -v .)
```

**2026-12-19 实测**　macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。[测试断言与故障注入](reward_test.go)核对结果如下。

- 序号 1 提交后不确认，关闭再打开 SQLite，同一序号第 2 次投递。另发 B 后共 2 个事件号、1 笔奖励、100 分。
- 换会员时先让核查写入失败，消息仍待确认，重投后留证。重复同一冲突、换号改分、原号改分、把 B 用于另一单，最终 4 条核查记录。会员 42 仍为 100 分，43 无余额行。
- 另一单应送 30 分。第一次让余额写入报错，第二次用延迟外键让 `COMMIT` 失败，两次都没有该单映射、流水或余额增量。解除故障后第 3 次投递入账，余额 130 分。
- 再为 `order-4` 分别发送 E 和 F，用两个独立数据库连接并发加 20 分。一次入账、一次重放。共 10 条流消息，7 个事件号、3 笔奖励、150 分，`ackPending=0`，`floor=10`。
- SQLite 单独验证整数余额溢出回滚，以及触发器静默跳过流水、余额或核查写入时事务失败。原例 `go run .` 也复跑通过。`go vet ./...` 通过，`go test -race -count=3 .` 通过，链接器有 `LC_DYSYMTAB` 警告。

上述原验证使用合成的合法消息。现已补充[坏消息隔离和重投耗尽恢复](#reward-quarantine)。缺订单号、非法会员或非正积分不进入业务冲突表。账本和事件映射应覆盖整个重放期，不能按 ACK 进度删业务凭证。未验证生产者漏发、集群故障、确认回包丢失、历史账本缺失、异库钱包或核查后的自动冲正。

[场景与同应用替代方案](../../docs/scenarios/paid-order-reward.md) · [JetStream 消费者](https://docs.nats.io/nats-concepts/jetstream/consumers) · [nats.go 消息确认源码](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/message.go) · [SQLite 延迟外键](https://www.sqlite.org/foreignkeys.html#fk_deferred) · [严格类型表](https://www.sqlite.org/stricttables.html) · [触发器处理](https://www.sqlite.org/lang_createtrigger.html)

<a id="reward-quarantine"></a>
## 送积分时遇到两个会员号，隔离后如何让正确的人只收到一次？

**解决什么业务问题？** 一条已支付事件把会员写了两次。直接解到 Go 结构体时，第二个值可能覆盖第一个，数据库会把错发也当成成功。全部报错等重试则可能耗尽投递次数。目标是让异常原文可追查，别的订单能继续，核实后的订单只入账一次。

**建议怎么使用？** 对固定格式的 `orders.paid`，从原始消息开始校验。确定坏报文才持久隔离。合法消息仍走[按订单入账与核查](#order-reward)。数据库故障不应变成坏报文。先看[适用范围和替代方案](../../docs/scenarios/paid-order-reward.md#reward-quarantine)。

### 复现与核对

Go 1.24+、CGO、C 编译器，依赖版本见 [go.mod](go.mod)。仓库根执行，测试启动真实单节点 JetStream，监听回环随机端口，使用临时文件流和 SQLite 文件。每组测试从独立空库开始，退出后自动清理。

```sh
(
  cd labs/nats-jetstream-sqlite || exit 1
  export CGO_ENABLED=1
  go test -count=1 -v -run 'AmbiguousReward|InvalidReward|Quarantine' .
)
```

[测试与核对 SQL](quarantine_test.go)使用如下合成消息。保留原始字节，不经过会折叠重名字段的字典。

```text
{"event_id":"E","order_id":"paid-1","member_id":42,"member_id":43,"points":100}
```

2026-12-19，macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。核对退出码 0、`PASS` 及以下业务结果。

| 测试 | 关键结果 |
| --- | --- |
| TestAmbiguousRewardControl | 旧解码路径给 43 加了 100 分并确认。更正为 42 后得到 EVENT_CONFLICT，42 没有余额行。 |
| TestRewardQuarantine | 序号 1 隔离提交后故意不确认。重开库，同序号第 2 次投递只留 1 份原文，四张业务表仍空。排队的下一单给 55 加 20 分。同样坏内容以序号 3 再发，另留 1 份。 |
| 同一测试中的更正 | 复用发布号得到 `duplicate=true seq=1`，没有新投递。新发布号得到 `duplicate=false seq=4`。保留 E 和 paid-1，再投一次同内容后，42 得 100 分，43 无余额行，两单合计 120 分，`pending=0 floor=5`。 |
| TestInvalidRewardBodies | 15 份坏输入逐条比对原因及原文字节，余额写入 0。合法大整数会员号 9007199254740993 和订单号 007 完整保留。 |
| TestQuarantineWriteFailure | 触发器跳过写入和延迟外键使提交失败，均未确认、未留记录。第 3 次投递成功隔离，余额表仍空。 |
| TestQuarantineAfterMaxDeliver | 两次写入报错。继续拉取时下一单入账 20 分，在线收到原序号的上限告警。此时 `pending=0 quarantine=0`。按告警序号补读两次只留 1 行。合法消息及同位置异文拒绝隔离。另一组在首次补读前删掉原消息，得到 `ErrMsgNotFound`，隔离仍为 0。 |

### 接入和恢复

1. **先核对格式。** [decodeReward](quarantine.go) 只收单个 UTF-8 JSON 对象。解码后的键必须精确为 `event_id`、`order_id`、`member_id`、`points`，各出现一次。拒绝大小写别名、重复转义键和额外字段。标识为非空、首尾无空白的文本，拒绝 NUL 和替换字符。会员号和积分为正 int64。比直接解结构体更严格，上游若允许扩展，先按版本约定白名单并升级消费者。先核对已订阅主题，旧三字段实验和四字段奖励消息不可混发。
2. **分开留证。** 空库使用 [rewardSchema](reward.go)。已有四表账本先备份并按迁移流程增加 [quarantineSchema](quarantine.go)，不要重建业务表。使用 `ORDERS` 文件流、`LimitsPolicy` 和 `rewards` 持久拉取消费者，逐条确认。测试用 `AckWait=1s`、`MaxAckPending=1`，上限演练用 `MaxDeliver=2`。线上按处理耗时和排障周期设置超时、保留量与重试预算。
3. **提交再确认。** 消费循环调用 [handleReward](reward.go)。语法或字段错误写 `reward_quarantine`，用流名和流序号定位，读回字节与原因一致再提交并 `DoubleAck`。返回 `QUARANTINED` 仅表示隔离已提交，仍需处理确认错误。隔离不登记业务事件号。合法事件发生同号异文或同单换人仍写 `review`。写入、读回、提交失败均不确认。ACK 结果未知时允许同一发布重投。
4. **找回耗尽的坏消息。** 在线监听 `$JS.EVENT.ADVISORY.CONSUMER.MAX_DELIVERIES.ORDERS.rewards`，核实来源、事件类型、流和消费者，取 `stream_seq`。测试继续发起拉取，不假定停止拉取也能按时收到通知。修复隔离库后用 [recoverRejected](quarantine.go) 从同代流按序号 `GetMsg`，核对主题、序号并重新校验。只对确认无效的报文补隔离。合法事件转账本核对，缺原文转上游归档调查，不根据告警发分。
5. **更正前先查账。** 由授权人员核对支付底单、会员、奖励规则和原流水。仅对确认未发且未绑定冲突的订单发送核准版本。业务事件号和订单号保持不变，改过正文的版本单独分配 `Nats-Msg-Id`。同版本重试复用它。查发布回执的重复标志和序号，再读奖励流水及余额。若已经错发，转人工冲正，不直接重发或清表。

仅适用于一个可信来源、一个商户和同一代流共享的本机账本，流序号须在 SQLite 正整数范围内。重建流之前先停止旧消费者并隔离旧告警，切换时区分来源代次且保留订单判重历史。同名同序号无法证明是原消息，不能把旧告警直接用于新流。旁例[关单告警归档换代](../../docs/scenarios/order-unpaid-timeout.md#archive-generation)有独立验证。这里不含跨代自动识别、告警离线补收、服务端收到 ACK 后丢回复、集群切换、真实支付和审批冲正。原文可能包含个人资料，应限制访问、控制保留期限，避免打印。隔离成功也需要跟踪处理积压。

官方资料见 [Go JSON 解码](https://pkg.go.dev/encoding/json@go1.24.2)、[消费者投递限制](https://docs.nats.io/nats-concepts/jetstream/consumers)、[NATS 上限通知](https://github.com/nats-io/nats-server/blob/v2.12.2/server/consumer.go)、[发布去重号](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/message.go)、[按序号取原文](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/stream.go)和 [SQLite 3.51.1 冲突处理测试](https://github.com/sqlite/sqlite/blob/version-3.51.1/test/upsert1.test)。
