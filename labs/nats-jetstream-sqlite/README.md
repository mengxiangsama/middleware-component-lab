# NATS JetStream + SQLite 防止订单积分重复入账

先看[订单奖励选型](../../docs/scenarios/paid-order-reward.md)。如果生产者可能换事件号，直接看[按订单入账与冲突核查](#order-reward)。收到重复会员号或积分重试耗尽时，见[隔离和找回](#reward-quarantine)。漏收通知且不知道具体序号时，见[按发布范围只读核查](#reward-audit)。若所有已发记录都匹配却仍有人没到账，见[按独立应奖订单清单查漏](#reward-manifest)。若本批重复确认指向上批，查[逐条批号与混批拒绝](#reward-batch)。下方原例只覆盖事件号和内容都不变的重投。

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

<a id="reward-audit"></a>

## 值班程序离线，重投耗尽却没有收到通知，怎么找出要核查的积分？

**解决什么业务问题？** 订单奖励消息不再投递，积分可能已提交却没确认，也可能中途回滚，甚至坏报文都没存下来。待确认数归零无法区分这些情况。只看一张事件号表，还会把同一订单换号重发当作一笔新奖励。

**建议怎么使用？** 已知一小段已确认发布的流序号、同一代原流仍完整保留消息时，用 [auditRewards](audit.go) 对照发布原文和账本。它只返回核查线索，不消费、不确认、不修账。已在线收到单条上限告警时，直接用[按原序号找回](#reward-quarantine)更省。若原流已过期或连发布都没有成功，改查支付底单和独立发布记录。相关选型见[订单送积分](../../docs/scenarios/paid-order-reward.md#reward-audit)。

### 接入

1. 单商户、每个已付订单只送一次。沿用 [rewardSchema](reward.go) 和 [quarantineSchema](quarantine.go)，不变更已有表。只读连接和消费端须指向同一台机器上的同一份账本。示例启用 WAL，另开 `mode=ro&_query_only=1&_txlock=deferred&_busy_timeout=3000` 的文件连接。需要读到配套 WAL 和共享内存文件，不要单独拷贝主库。服务端和客户端版本见 [go.mod](go.mod)。
2. 专用 `ORDERS` 文件流使用 `LimitsPolicy`，只收 `orders.paid`。建流时在受控配置中留存 `StreamInfo.Created` 的完整精度，和账户、商户、账本绑定。在生产者侧保存发布确认的流序号，独立确定连续闭区间。重复发布回执可能指向旧位置，不得按请求数推算尾号。禁止从故障后的现存首条、当前流创建时间或消费确认位置反推。测试通过 [provisioned](audit_test.go) 和 [publish](quarantine_test.go) 在内存中保留这些输入，实际跨进程恢复须提前持久化。
3. 在后台核账任务调用下列代码。参数来自上一步，`reader` 为只读连接，`js` 为同账户 JetStream 客户端。给 `ctx` 限时。每次最多 100 条，正文合计最多 8 MiB，序号在正 int64 范围。区间很大时分段记录结果并跨段对账，不能仅凭分段检查排除跨段冲突。

```go
window := rewardWindow{Created: registeredAt, First: firstAck, Last: lastAck}
rows, err := auditRewards(ctx, reader, js, window)
```

先检查 `err`。读取前后都核对创建时间，逐条 `GetMsg`，检查序号、主题并复用原始字节校验。全段读完才打开 SQLite 事务，以同一快照查事件绑定、订单首笔奖励、原事件、冲突记录和隔离证据。读取消息时不占用数据库事务。缺原文、隔离字节或原因不符、来源换代、数据库错误均整段返回错误，不交付部分结果。临时错误可按原范围重跑，缺原文或来源改变应停止并调独立留档。禁止直接换成当前流的时间重试。

### 怎样读核查结果

**先看 `Disputed`。** 同一段合法报文中，事件号相同却内容不同，或同一订单换了会员、分值，会标记涉及订单的所有有效记录，包括别名。即使都没写进数据库也要合并调查。按订单复核，不能按行数补发。无效报文中的身份不可采信。

| Status | 观察到的事实和处理 |
| --- | --- |
| `NO_QUARANTINE` / `QUARANTINED` | 报文无效。前者缺隔离记录，确认来源与原文仍一致后另行补隔离。后者已逐字节核对原文和原因。都不发分。 |
| `NO_POSTING` | 在这次快照中未见对应入账或相关记录。先查消息在途、支付凭据、其他发布和新快照。即使是真缺账，也须经独立授权并沿用原业务身份。 |
| `ORDER_ONLY` | 当前事件号未绑定，但同单同人同分已有完整首笔奖励。正常消费者可以登记别名，禁止再发一笔。 |
| `MATCHED` | 事件和订单奖励一致，且可回查首笔绑定。无法据此认定具体哪次投递完成、ACK 成功或余额正确。 |
| `EVENT_CONFLICT` / `ORDER_CONFLICT` | 事件绑定冲突或同单会员、分值不符。`ReviewRecorded` 仅表示精确核查行已经写入，不表示审批完成。 |
| `CHECK_LEDGER` | 首笔绑定缺失、存在其他残留记录或核查原因异常。冻结处置，查原流水与备份。 |

### 复现和核对

使用 Go 1.24+、C 编译器和模块下载网络。仓库根目录运行，测试启动内嵌的真实单节点 NATS Server，监听 `127.0.0.1` 随机端口，使用临时文件流和 SQLite 文件，退出清理。无需已有 NATS 或数据库。

```sh
(
  set -e
  cd labs/nats-jetstream-sqlite || exit 1
  export CGO_ENABLED=1
  go test -count=1 -v -run '^TestRewardAudit' .
  go test -count=1 -v .
)
```

2026-12-20，macOS 26.5 arm64、Go 1.24.2、Apple clang 21.0.0、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。核对 [audit_test.go](audit_test.go) 的输出和 SQL 断言。五个测试连续运行两遍、单独加 `-race`、整个包的 14 个顶层测试和 `go vet .` 均通过。

- **Offline**　不订阅通知。持久消费者 `rewards` 的 `AckWait=1s`、`MaxDeliver=2`、`MaxAckPending=1`。持续拉取，前三条分别为坏消息隔离失败、合法消息余额写入失败、已入账但两次均未确认。第四条是第三条的换号重发。此时待确认和排队都为零。
- **Conflicts**　四条尚未消费的发布有同号换单和同单换人，四行均标出争议。按正常路径消费后留两条核查记录，余额 100 分。移除首笔绑定后四行均转为 `CHECK_LEDGER`。
- **Incomplete**　分别测试范围超长、尾号未到、中间或首条删除、隔离原文不符或原因不符、同名流重建后复用相同序号与正文，均不返回部分结果。
- **Snapshot**　核查后原消息仍待确认。只读事务期间另一连接成功写入 100 分并确认，原快照仍为 `NO_POSTING`，新快照才变为 `MATCHED`。
- **MissingAward**　原事件绑定和余额仍在，订单流水被删。新旧两个号均需查账，余额仍为 100。

第一组应见以下输出。修复是测试中单独执行的操作。确认同一代来源后，按序号补存坏消息。再以合成的已核准支付数据重发第二条两次，只增加一笔 100 分。会员 43 没有余额行，55 原有的 20 分未重复发放。

```text
no advisory listener, pending=0 queued=0: NO_QUARANTINE NO_POSTING MATCHED MATCHED; awards=1 total=20
queued alias: ORDER_ONLY queued=1; normal consumer bound it as MATCHED without new credit
same window after separate repair: QUARANTINED MATCHED MATCHED MATCHED; awards=2 total=120, 42=100
```

**验证边界**　输入为合成订单与测试中事先保存的范围。核查没有重放告警，也无法判断究竟哪次达到上限。流读取和账本快照不构成跨系统事务，重查时结论可能改变。创建时间只能发现时间改变的重建，无法识别保留原时间的克隆、错误配置或双端一起回退。该检查只保护本次读取，旧消费和补隔离入口仍要求同一代流。未验证生产发布清单的完整性、告警持久归档、跨机账本、余额总账、真实支付或自动追补。

参考 [JetStream 消费者与投递上限](https://docs.nats.io/nats-concepts/jetstream/consumers) · [流信息](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/stream_config.go) · [GetMsg 用例](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/test/stream_test.go) · [SQLite 读事务](https://www.sqlite.org/lang_transaction.html) · [只读 URI](https://www.sqlite.org/uri.html)。

<a id="reward-manifest"></a>

## 支付订单和积分账本总数相同，哪两单还是漏了？

**解决什么业务问题？** [按发布范围只读核查](#reward-audit)能说明每条已发布消息是否入账。但如果生产者根本没发最后一单，或两笔订单误用同一个 `Nats-Msg-Id`，从流里看不到缺席的订单。多发给另外两个人后，连总笔数和总分都可能相同。

**建议怎么使用？** 支付侧能独立列出本批每笔应奖订单时，使用 [auditManifest](manifest.go) 做只读核对。不需要让消费者重放消息。没有这份清单，先查权威订单来源，不能宣称流内全部匹配就已发齐。只需要挽回一条已知序号的坏消息时，见[隔离恢复](#reward-quarantine)。

### 在支付批次核账处接入

1. 支付侧按本批有效的奖励规则封存明细。每单一次奖励，包含预期业务事件号、订单号、会员和分值。[paymentPlan 与 exportPlan](manifest_test.go) 在发送前创建独立 SQLite 文件，表为 `expected_rewards(batch_id, position, event_id, order_id, member_id, points)`。另从封账记录取批号和应奖笔数。不要从收到的文件行数、消息数或成功回执反推。每批 1 至 100 单，行号从 1 连续递增，订单号、事件号分别唯一。
2. 在可信的单商户环境预先记录流 `ORDERS` 的创建时间。发布方另行提供该批的闭合序号区间，要求这一段只处理这批 `orders.paid`，使用 `LimitsPolicy` 保留原文。支付明细和区间**按外部记录配对**，消息本身没有批号。沿用[原区间读取](audit.go)的 1 至 100 条、正文累计不超过 8 MiB 限制。允许同一订单有多条发布。
3. 以 `mode=ro&_query_only=1` 分别打开清单和积分账本。按 [TestRewardManifestHiddenGap](manifest_test.go) 调用 `auditManifest(ctx, payments, reader, q.js, m)`。先读清单，再用 `GetMsg` 取同代流的原文，最后在**同一账本读事务**内分别核对观察到的消息和预期奖励。清单无效、消息无法识别、序号缺失或查询出错时不返回部分报告。先排除范围和数据问题再重跑。
4. 先读 `Orders`，再按 `Sequences` 查 `Publications` 的实发记录，同时检查 `Unexpected` 列出的清单外序号。不能只看后一份流水的 `Disputed`，它只检查流内矛盾。核查只按序号读取，不通过消费者拉取或确认消息，也不写核查表或改余额。

| 预期订单的 Publication | 怎样核对 |
| --- | --- |
| `EXACT` | 同事件、同订单、同会员、同分值。对照 `Ledger`，若为 `NO_POSTING`，消息可能仍在途。 |
| `ALIAS_ONLY` | 窗口里只有同单同人同分的其他事件号。若 `Ledger=ORDER_ONLY`，已有奖励，预期事件号未绑定，不能再加一次。 |
| `NOT_IN_RANGE` | 区间内未见这一订单或事件。若 `Ledger=MATCHED`，即使旧区间没有这条消息，预期奖励也已入账。 |
| `DISPUTED` | 发现换人、改分、同号换单或流内冲突。占用另一应奖订单的事件号会同时标记两单。后续正确版本不能消掉旧争议。 |

`Ledger` 使用[原状态表](#reward-audit)，依据预期业务事件查询当前账本快照。发布状态与账本状态要分开判断。碰到冲突、残缺账本或清单外的单，先冻结相关处置，查支付底单和原流水。若两处都缺，仍需核对其他批次、发布回执、在途消息和最新账本，不能自动补发。

### 复现与证据

需要 Go 1.24+、C 编译器、[模块依赖](go.mod)。从仓库根目录运行。测试用真实嵌入式 NATS Server，随机回环端口，JetStream 文件流和两份临时 SQLite 文件随测试清理。

```sh
(
  set -e
  cd labs/nats-jetstream-sqlite
  export CGO_ENABLED=1
  go test -count=1 -v -run '^TestRewardManifest' .
  go test -race -count=1 -v -run '^TestReward(Manifest|Audit)' .
  go test -count=1 -v .
  go vet .
)
```

2026-12-20，macOS 26.5 arm64、Go 1.24.2、Apple clang 21.0.0、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。3 项新测试另以 `-count=3` 复跑，竞态检测 8 项、全包 17 项顶层测试和 `go vet` 通过。关键输出如下。

```text
expected=3/300 actual=3/300 MATCHED=3 pending=0 B duplicate=true seq=1; absent=B,C unexpected=X,Y
B seq=4 in flight EXACT/NO_POSTING; after separate repair old=NOT_IN_RANGE/MATCHED new=EXACT/MATCHED B=100 C=0 rows
alias=A disputed=B,C,D,E; expected event borrowed by D marks both orders; later exact copy cannot clear it
bad counts, gap 1/3, repeated event/order, invalid points, wrong batch, ambiguous input and stream deletion: no partial report
```

- **原批次**。应奖 A、B、C 各 100 分。B 和 A 是不同业务事件，误用同一发布号，B 的发布确认返回 `Duplicate=true` 和 A 的序号 1。C 完全没发送。实际投递 A、X、Y，三笔共 300 分且全都与对应流水相符。核对发现 B、C 缺席，额外的序号 2、3 对应 X、Y。两类漏发原因只有结合发布端证据才能区分。
- **单独修复 B**。模拟已获授权，保留 B 原订单和业务事件号，用独立发布号得到序号 4。同版本用这个发布号重试仍是 4。消费前查到 `EXACT/NO_POSTING`，队列仍有一条。消费后再换发布号投递同一事件得到 5，账本仅加一次。复查原区间 1 至 3，B 为 `NOT_IN_RANGE/MATCHED`。扩大到 1 至 5 后为 `EXACT/MATCHED`。C 没有余额行，X、Y 仍在账上，余额合计 400 分，整批尚未修正。
- **冲突与拒绝**。另一组 A 仅换号，B 换人、C 改分、D 占用 E 的事件号。即使流内四条都匹配，清单核对仍标出四单争议。测试还检查条数不符、行号 1 跳到 3、重复事件或订单、零分、清单查错批号、坏报文和原流删消息时均不给部分结果。

**边界**　这三份数据没有跨系统原子快照。只测同机单商户、小批次和非空发布区间。没有验证生产清单的完整性、封账后同数量替换、混批、保留创建时间的克隆、真实支付或自动冲正。完整性无法确认时保留证据并人工核查。上面的在线版本要求原文仍可用，后续的[独立归档与过期核对](#reward-archive)单独验证了原文过期和封存后等量换人。

官方资料：[消息去重头](https://github.com/nats-io/nats.docs/blob/master/nats-concepts/jetstream/headers.md) · [PubAck 字段](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/publish.go) · [重复发布用例](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/test/publish_test.go) · [按序号读取](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/stream.go) · [SQLite 读事务](https://www.sqlite.org/lang_transaction.html) · [只读连接](https://www.sqlite.org/uri.html)。

<a id="reward-archive"></a>
## 支付积分消息已经过期，怎么区分没进过这批流和发了却没到账？

**解决什么业务问题？** 支付侧批准 A、B、C 各得 100 分。A 已到账，B 在本批发布范围里没有记录，C 发到 JetStream 却一直没被拉取。保留期一过，流里零条，消费者待处理也归零。此时 B 和 C 都没入账，调查方向却不同。

**建议怎么使用？** 对账周期长于消息保留期，且能独立保存支付清单、原文和封账回执时，在发布批次关闭后、最早一条消息过期前[封存完整区间](archive.go)。对账时从原文重算发布情况，再查当前积分账本。如果原流一直可读，优先[在线核对](#reward-manifest)，少一份原文和保管成本。等原文丢失后才来做首次封存，无法补出证据。不要从剩余最小序号重新划范围。

### 在哪里接入

1. **支付封账**　沿用[应奖明细](manifest.go)与独立发布区间。批号在本商户的回执库中只对应一次封账。固定 `ORDERS`、`orders.paid`、建流时间及首尾序号，采用 `LimitsPolicy`。清单 1 至 100 单，连续发布 1 至 100 条，原始正文合计不超过 8 MiB。两者条数可以不同。V1 需要在外部核实该区间只属于本批。需要逐条核对发布声明时用 [V2 批号检查](#reward-batch)。处理不了的坏消息先查[隔离记录](#reward-quarantine)。
2. **发布方归档**　调用 `sealManifest(ctx, payments, js, m, path)`。按序号读取同代原文，绑定批号、版本、范围、按位置排序的应奖明细摘要。保存主题、序号、正文，不复制发布头、ACK 或账本结论。JSON 文件上限 12 MiB。使用有权限限制的私有目录，要求同一文件系统支持硬链接。临时文件写完同步并关闭，随后以硬链接创建目标并读回比对。相同字节重试成功，不同内容不能覆盖原文件。
3. **独立登记**　用 `receiptSchema` 在单独管理的 SQLite 库建表。将上一步成功返回的 SHA-256 交给 `registerReceipt(ctx, book, m.ID, digest)`。同批同值重试复用原记录，异值报错。把回执放在与原文不同的信任边界。收到登记超时先用原批号查询，发现冲突就暂停处理。若只剩文件且无可信回执，原流可读时重新核实，不能事后对可疑文件现算摘要充当批准依据。
4. **核账任务**　以 `mode=ro&_query_only=1` 读取原支付清单、回执库和当前积分账本。用 `lookupReceipt` 查独立回执，交给 `auditArchivedManifest`。它不连接 Broker。先核对文件、批次、清单和连续序号，复用[原文检查](audit.go)和[清单比对](manifest.go)，在同一个账本快照内核对。错误时不输出部分结论。损坏时可以从可信备份恢复原字节并用旧回执再验。

[可运行接入顺序](archive_test.go)的核心调用如下，调用方须在每步报错时停止。前两步只允许可信发布方执行。

```go
digest, err := sealManifest(ctx, payments, js, m, path)
if err != nil { return err }
if err := registerReceipt(ctx, book, m.ID, digest); err != nil { return err }

// 之后由核账任务独立打开只读连接。
pin, err := lookupReceipt(ctx, closed, m.ID)
if err != nil { return err }
report, err := auditArchivedManifest(ctx, payments, reader, m, path, pin)
if err != nil { return err }
// 核对 report.Orders、report.Publications 和 report.Unexpected。
```

### 运行与业务核对

Go 1.24+、CGO、C 编译器及[模块依赖](go.mod)。在仓库根执行。测试启动回环随机端口上的内嵌单节点 JetStream 和临时文件库。**只在测试实例**把 `MaxAge` 和 `Duplicates` 同时设为一秒来触发到期。保持默认去重窗口再单独缩短保留期会收到服务端错误 10052。不要在业务流上做这个操作。

```sh
(
  set -e
  cd labs/nats-jetstream-sqlite
  export CGO_ENABLED=1
  go test -count=3 -v -run '^TestRewardArchive' .
  go test -count=1 -v .
  go test -race -count=1 -v .
  go vet .
)
```

2026-12-21，macOS 26.5 arm64、Go 1.24.2、Apple clang 21.0.0、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。下面是实测输出节选。

```text
receipt reopened read-only; conflicting receipt refused
MaxAge=1s messages=0 pending=0 live=missing archive=A EXACT/MATCHED, B NOT_IN_RANGE/NO_POSTING, C EXACT/NO_POSTING
C repair seq=3,4 applied once; old sequence=2 now EXACT/MATCHED C=100 B=0 rows total=200
2..4 disputes=A unexpected=4; missing/truncated/substituted, repeated sequence, changed plan/range/generation refused; pending=4
two ranges one path: one winner, same-range retry stable, no temporary file
```

| 时间点 | 应核对的证据 | 处理方式 |
| --- | --- | --- |
| 封存时 | 流序号 1 是 A，2 是 C，剩一条待拉取。账本合计 100 分 | 保留批次清单、独立回执及归档 |
| 到期后 | 两条 `GetMsg` 均返回 `ErrMsgNotFound`，在线核查和迟到封存均失败。归档与到期前报告相同 | B 查发布回执、去重和其他区间。C 查投递、消费及当前流水。两单都不能直接补分 |
| 单独授权修复 C | 测试恢复原保留配置。C 沿用原事件和订单，换发布号产生 3、4。第一条在途时余额未变，消费两次只增加 100 分 | 旧归档仍指向 2，当前 C 已匹配，B 无流水。匹配只说明当前已入账，不能反推序号 2 曾被消费 |

另一组只封存 2 至 4，识别 A 换人争议和清单外序号 4。归档核对不动四条待拉取消息。同批同额更换一名会员、正文等长替换、截断、错代、错区间和重复序号均拒绝。恢复原字节后争议还在。两组区间并发抢同一路径只允许一份落地。

**边界**　这是合成订单和同机文件联调。支付清单、原文和账本没有跨库原子快照。回执只能比对已登记的内容，不能证明首次登记可信、来源没混批或两份存储没被同时替换。示例分库验证回执重开，没有验证回执并发登记、生产权限隔离、断电持久性、异地灾备、大批量、真实支付或自动审批。原文含会员标识，须控制访问和保存期限。原流清除后丢了文件或回执，保留缺口并查支付侧底单。

官方资料：[保留与去重窗口](https://github.com/nats-io/nats-server/blob/v2.12.2/server/stream.go) · [JetStream 流配置](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/stream_config.go) · [按序号读取示例](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/test/stream_test.go) · [SQLite 快照](https://www.sqlite.org/lang_transaction.html) · [Go 硬链接](https://github.com/golang/go/blob/go1.24.2/src/os/file_unix.go)。

<a id="reward-batch"></a>

## 每笔积分和账本都对得上，为什么还不能确认是这一批发的？

**解决什么业务问题？** 上批 `close-0` 给会员 42 的订单 A 发了 100 分。这批 `close-1` 再提交相同的事件、订单、会员和分值，却误用上批的发布号。JetStream 在去重窗口内返回上批的序号 1，`Duplicate=true`。按正文核对得到 `EXACT/MATCHED`，也确实有 100 分。前一批的发布就这样被算成了本批的证据。

**建议怎么使用？** 问题若是「这单是否已经到账」，先查[按订单入账的流水](#order-reward)。若要证明**这批**有哪些订单进入了流，先确认支付方有独立的应奖清单、可信的发布范围，并约定一个连续区间只属于一批。要核对每条消息声明的批号时用下面的 V2。它增加了发布头和封存成本，换来错批时可定位的原始序号。

| 已有证据 | 选择与限制 |
| --- | --- |
| 单批范围已有独立保证，只查业务字段 | [原在线清单](#reward-manifest)或 [V1 归档](#reward-archive)可复用。V1 的批号来自调用者提供的清单，没有保留每条消息的批次声明。 |
| 单批区间需要逐条核实，原文仍在 | 选 `requireBatch.auditManifest`。先检查整段发布声明，再用同一个 SQLite 只读快照核账。 |
| 原流可能先于核账被清理 | 预先选定 V2，封存每条声明，另库登记回执。之后可离线核对。不能用清单批号给旧文件补填来源。 |
| 多批次合法交错 | 有可信首尾序号和独立发布明细时，使用[交错批次核对](#interleaved)。缺证据时不能任意过滤外批或缩小范围。 |

### 发布、核账与恢复

1. **支付侧**固定商户、批号和[独立应奖清单](manifest.go)。另在可信记录中固定证据版本、建流时间和封闭区间。沿用 `ORDERS`、`orders.paid`、文件存储和 `LimitsPolicy`，清单和发布范围分别为 1 至 100 条，原文合计最多 8 MiB。多个发布者要先协调独占区间，示例只检测混入，不负责分配区间。
2. **投递器**调用 [publishClosedReward](batch.go)。批号和批内发布号分别用 1 至 64 个 ASCII 字母、数字、点、下划线或连字符，首字符为字母或数字。业务事件号和订单号保留在原正文中。消息头 `Reward-Batch` 填批号，`Nats-Msg-Id` 为 `批号:批内发布号`。同一发布超时重试时必须复用原号、批号和正文。保存 PubAck，遇到重复确认要查原序号，见[核实单笔发布](#publication-receipt)。新发布号不能作为重复加分的理由。
3. **核账任务**用 [GetMsg 逐条读回](audit.go)。同一次读取中的消息头和正文一起检查。每条都要有唯一、拼写准确、值与清单完全一致的 `Reward-Batch`。即使清单外的订单也不能跳过。缺头、空值、重复值、大小写变体或外批会返回带序号的 `errBatchEvidence`，不给部分报告，也不生成新归档。检查的是 nats.go 解码后的声明，不验证发布者身份、发布号前缀或上游是否把整批都标错。
4. **封存和复核**在淘汰前调用 [V2 封存](archive.go)，最多 12 MiB。每条记录保留已核实的批号、序号、主题和正文。沿用[独立回执流程](#reward-archive)，仅在封存成功后登记。相同内容重试复用，冲突时不覆盖。核账按事先选定的版本读取，V1 和 V2 不互相替代。回执、清单、范围或任一行不符都中止。只剩 V1 或缺少可信回执时，保留缺口并找独立原件。
5. **纠正时**先保留原区间和错误序号，查原发布记录、在途状态和账本。只在另有授权及独立确认的纠正范围时再投。保持业务事件和订单身份，由[消费事务](reward.go)判重并在提交后 ACK。核账本身不拉取消费、不确认、不补发、不撤销已入账的积分。若两次发布是不同奖励，此处的一单一次约束不适用。

[可运行的调用与错误处理](batch_test.go)中，`requireBatch` 同时约束在线检查、封存和归档读取。下面是同包核账步骤，`reader` 是只读积分账本，`closed` 是独立只读回执库。在线检查与离线复核可分次执行。

```go
live, err := requireBatch.auditManifest(ctx, payments, reader, js, m)
if err != nil { return err }
// 在流淘汰前由可信封存任务执行
pin, err := requireBatch.sealManifest(ctx, payments, js, m, path)
if err != nil { return err }
if err := registerReceipt(ctx, book, m.ID, pin); err != nil { return err }
// 稍后从登记库取回执，离线复核
saved, err := lookupReceipt(ctx, closed, m.ID)
if err != nil { return err }
report, err := requireBatch.auditArchivedManifest(ctx, payments, reader, m, path, saved)
if err != nil { return err }
// 分别查看 live 和 report 的 Orders、Publications、Unexpected。
// 账本快照时间可能不同，不能要求前后到账状态永远一致。
```

### 本机复现和判断标准

需要 Go 1.24+、CGO 和 C 编译器。[go.mod](go.mod) 固定依赖。仓库根目录执行以下命令。测试只启动本机回环随机端口的独立 JetStream，使用临时 SQLite 文件和合成订单，删除流仅发生在测试实例。

```sh
(
  set -e
  cd labs/nats-jetstream-sqlite
  export CGO_ENABLED=1
  go test -count=3 -v -run '^TestRewardBatch' .
  go test -count=1 -v .
  go test -race -count=1 -v .
  go vet .
)
```

2026-12-22 在 macOS 26.5 arm64、Go 1.24.2、Apple clang 21.0.0、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1 实测。完整测试、竞态检测和 vet 通过。竞态检测链接时出现 Apple ld 的 `LC_DYSYMTAB` 警告，测试进程正常结束。以下是三组独立用例的输出节选。

```text
duplicate=true seq=1 stored=close-0 requested=close-1 body=EXACT/MATCHED strict=refused balance=100
mixed=1..2 refused; separate close range=2 EXACT/MATCHED before delivery; REPLAY awards=1 balance=100
8 invalid second headers: no partial report or archive; not_fetched=16 ack_pending=0 awards=0
stream removed; receipt reopened read-only; V2 A=EXACT/MATCHED B=NOT_IN_RANGE/NO_POSTING C=EXACT/NO_POSTING
archive missing/foreign second batch refused; receipt unchanged; balance=100
```

- **重复发布**。错误重试返回 1。用批内稳定发布号另行纠正后得到 2，再重试仍为 2。混合区间 1 至 2 被拒绝。单独核对已确认的纠正范围 2 时，消息还没拉取，账本已经匹配。实际消费后为 `REPLAY`，仍只有一条 100 分奖励。
- **清单外消息**。8 组均为首条正确、第二条批号异常，全部被拒绝。16 条仍待拉取，已投未确认 0 条，账本 0 笔。
- **原流已删除**。关闭回执写连接，删除临时流，再以 `mode=ro&_query_only=1` 重开回执库。A 已入账，B 本区间未见，C 已发布却未见入账。另验第二条声明被移除或换批都失败，原回执和 100 分余额不变。V2 测的是主动删流，[V1 的自然到期实验](#reward-archive)另列。

本例限同机单节点、单商户、小批次。它没有验证真实支付封账、跨机接管、生产权限、断电恢复或自动追缴。业务接入与其他选型见[订单送积分](../../docs/scenarios/paid-order-reward.md#reward-batch)。

官方资料见 [JetStream 消息头与去重](https://docs.nats.io/nats-concepts/jetstream/headers)、[服务端按消息号查重](https://github.com/nats-io/nats-server/blob/v2.12.2/server/stream.go)、[nats.go 消息头](https://github.com/nats-io/nats.go/blob/v1.47.0/nats.go)、[GetMsg 示例](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/test/stream_test.go)和 [SQLite 读事务](https://www.sqlite.org/lang_transaction.html)。

<a id="publication-receipt"></a>
## 同一发布号把 100 分改成 900 分，重复确认算改成功吗？

不能据此认定 900 分已发出。需要逐笔证明发布内容时，在投递端收到 PubAck 后、将发布任务标记为已核实前，调用 [verifyRewardReceipt](batch.go)。只关心积分是否到账时查 SQLite 奖励流水，整批查漏仍需[独立应奖清单](#reward-manifest)。

```go
ack, err := publishClosedReward(ctx, js, batch, number, frozen)
if err != nil {
    return err
}
return verifyRewardReceipt(ctx, js, created, batch, number, frozen, ack)
```

- created 取自可信建流记录。批号、批内发布号和 frozen 来自冻结的业务决定。保留原回执和请求关联。需允许读取流信息和原消息，采用本例 LimitsPolicy。复用[区间读取](audit.go)按回执序号查单条，核对流代次、主题、唯一批号头、唯一消息号及完整正文。增加读请求，发布者必须沿用同一序列化方式，字节不同即暂停。
- 查证失败保留待核状态。网络错误可按原回执有限重查。原文已删、流已换代或内容不符则查独立发布证据和账本，不能直接改号补发。并发消费者可能已入账，核查不执行消费、确认、撤销或加分。
- 成功只说明读取时该序号内容与请求相符，不证明本次创建了新记录。不能识别保留创建时间的克隆，也不覆盖真实审批、跨集群容灾和退款。

仓库根运行[单笔与账本联调](batch_test.go)。需要 Go 1.24、开启 CGO 和 C 编译器，依赖见 [go.mod](go.mod)。服务在测试进程内仅监听回环地址。

```sh
go -C labs/nats-jetstream-sqlite test -mod=readonly -count=1 -v -run '^TestRewardPublicationReceipt$' ./...
```

2026-12-30，macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。去重窗口内改分重试得到序号 1，900 分核对失败，原 100 分核对通过。错发布号和不符的建流时间均拒绝。消费前仍待投 1 条，消费后删除测试原文，查证受阻，账本仍为一笔。

```text
duplicate seq=1: requested 900 refused, original 100 verified, pending=1 awards=0
removed original: verification blocked, awards=1 balance=100 SQLite 3.51.1
```

[服务端去重](https://github.com/nats-io/nats-server/blob/v2.12.2/server/stream.go) · [消息头定义](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/message.go) · [按序号取消息](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/test/stream_test.go)

<a id="interleaved"></a>
## 两批积分交错发布，总数对了，怎么查出本批漏发的订单？

本批应发 A、C、D，流中却是本批 A、外批 B、本批 C。即使 B 和 D 都是 50 分，条数与合计也不能证明 D 发过。只有一笔回执时用[原文核对](#publication-receipt)。区间确实由一批独占时继续用[单批检查](#reward-batch)。以下方案要求各批订单和事件互不重叠，且能独立证明整个区间的归属。

在封账后的核对任务中调用 [auditInterleaved](interleaved.go)，沿用[支付方清单与账本比较](manifest.go)。传入支付方只读库、积分只读库、JetStream 客户端、目标清单描述和发布方封存的明细：

```go
report, err := auditInterleaved(ctx, payments, reader, js, manifest, releases)
```

1. 支付方冻结应奖名单和数量。发布方提供可信建流时间、连续首尾序号及每个存储序号对应的批号、批内发布号、冻结奖励。重试返回相同序号时仍是一项。导入 map 之前先拒绝重复序号，不能从待核消息反推清单。
2. 沿用[区间读取](audit.go)一次读取全部原文，最多 100 条、正文合计 8 MiB。核对每条批号、消息号和序列化字节，包括其他批次。缺失、错配或跨批共用订单或事件都不出报告。合法时仅把目标批次交给账本比较，保留原序号。
3. 检查 Orders 的 Publication 和 Ledger，并检查 Unexpected。未在区间找到和未入账分开处理。只读重查不会消费或补发。遇到冲突查冻结记录和原文，账本尚未入账时查在途与隔离记录，不按数量差直接补分。每次重查使用新的账本快照。

仓库根执行[联调用例](interleaved_test.go)，需 Go 1.24、CGO 和 C 编译器。测试使用本机回环 JetStream、临时 SQLite 支付清单和积分库。

```sh
go -C labs/nats-jetstream-sqlite test -mod=readonly -count=1 -v -run '^TestInterleavedRewards$' ./...
```

2026-12-30，macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。旧独占模式拒绝混批。新模式识别序号 1、3，发现 D 漏发，外批明细缺失、错批、错号、错正文均拒绝。消费三条后重查两次，本批会员仍为 125 分。外批随后发布 D 原文，扩展核对范围后触发归属冲突，第四条仍待消费。

```text
before: A=1 C=3 D=NOT_IN_RANGE pending=3 awards=0
after: A+C=125 D=NO_POSTING global awards=3
foreign D rejected, pending=1
```

发布明细由测试独立构造，未验证真实封账、在线并发换代、跨流或离线归档。参考 [GetMsg 用例](https://github.com/nats-io/nats.go/blob/v1.47.0/jetstream/test/stream_test.go) 与 [SQLite 事务](https://www.sqlite.org/lang_transaction.html)。
