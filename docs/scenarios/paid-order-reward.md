# 订单已付款，重发消息怎样只送一次积分？

**解决什么业务问题？** 会员 42 支付一单，应得 100 分。第一次消费已入账，确认前断开，随后生产者又给同一订单换了事件号。需要防止再加一次，也要把换会员或改分的消息交给人核查。

**建议怎么使用？** 先明确一笔奖励的身份。每单只送一次支付积分时，用订单号和奖励类型约束入账份数，另存事件号及其原始内容。同一应用的两个模块可以在本库登记投递。已有消息服务的独立消费者要先提交本地流水、余额或核查记录，再确认消息。待确认已清空又没收到上限通知时，先[只读核对发布与入账](#reward-audit)。若要查该发的订单是否真的进过流，改从[支付侧应奖清单](#reward-manifest)核对。若消息保留期更短，先判断能否[封存原文并独立登记回执](#reward-archive)。逐单匹配却可能用错批次时，查[原消息的批号](#reward-batch)。

| 已有条件 | 推荐方案与取舍 |
| --- | --- |
| 订单和积分在同一 Spring Boot 应用、同一数据源 | [Spring Modulith](../../labs/spring-modulith/README.md) 在支付事务中登记投递，失败后可按登记 UUID 重投，无需另起 Broker。示例固定送 10 分，只验证同一会员，重复键直接返回，未实现同单换人的核查。 |
| 已用 JetStream，积分消费者能共享同一台机器上的 SQLite 文件 | [订单奖励流水与冲突核查](../../labs/nats-jetstream-sqlite/README.md#order-reward) 同时处理消费重投和生产者换号。要保留原始映射和流水，SQLite 写入串行，不能让多台机器各自拿本地库判重。 |
| 上游保证每笔奖励只有一个永不改值的事件号 | [原来的事件号去重](../../labs/nats-jetstream-sqlite/main.go) 可以挡住同一消息重投，表更小。若允许换号，示例中同一单会入账 200 分。同号换会员也无法留证。 |

## 在哪里接入、如何恢复

- **同应用**　在支付事务发布 `OrderPaid`，JDBC 登记投递目标。提交后 [OrderPaidListener](../../labs/spring-modulith/src/main/java/io/github/modulithlab/loyalty/OrderPaidListener.java) 在新事务写流水和余额。按 [集成测试](../../labs/spring-modulith/src/test/java/io/github/modulithlab/OrderPaidDeliveryTest.java) 重投未完成的原记录。只按完成时间清理已完成投递，保留业务流水。
- **独立消费**　从 `orders.paid` 拉取，按 [reward.go](../../labs/nats-jetstream-sqlite/reward.go) 调用 `handleReward`。同单同人同分只认一次，换号也保存映射。同号内容不同或同单奖励不符时，写入 `review`，用[只读查询](../../labs/nats-jetstream-sqlite/review.sql)区分事件首次绑定的会员和订单实际入账的会员。余额写入、核查写入或提交失败都不确认，修复后按原消息重试。确认结果未知时也沿用原身份。
- **选型边界**　先确认支付已由可信上游核实、订单号在商户范围内唯一，每单能领几次、是否分期和退款。若上游可能给出两份互相矛盾的奖励，先入账者未必正确。示例保留差异供调查，不自动改历史或补扣。

## 运行与验证

从仓库根按实际架构选择。两种方案分别测试。

```sh
# Go 1.24+ 和 C 编译器，内嵌单节点 JetStream 和临时 SQLite
(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go test -count=1 -v .)

# JDK 17+，Maven Wrapper，Spring Boot 与内存 H2
./mvnw -f labs/spring-modulith/pom.xml clean verify
```

- **2026-12-19，macOS arm64**　[Go 联调断言](../../labs/nats-jetstream-sqlite/reward_test.go)与[实测结果](../../labs/nats-jetstream-sqlite/README.md#order-reward)。Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1。首单重投和换号后仍为 100 分。另两单在故障恢复和双连接并发后分别增加 30 和 20 分，合计 150 分、3 笔奖励、4 条核查记录、待确认 0。原事件号示例在 2026-11-24 验证过断连重投，本次复跑通过。
- **2026-12-19，macOS arm64**　[同应用回归](../../labs/spring-modulith/README.md#paid-order-check)。JDK 21.0.5、Maven 3.9.11、Spring Boot 3.5.16、Spring Modulith 1.4.14、H2 2.3.232。支付先完成，积分失败后按原号恢复，重发后仍为 10 分和 1 条流水。内存库、同步执行器，未验证异步并发。
- 均为合成业务数据，未接真实支付、跨库钱包或退款追缴。若问题发生在支付渠道通知，先看[支付回调](payment-notify-idempotency.md)。审批补发看[手工补发积分](loyalty-grant-reconciliation.md)，按进度多轮领取看[循环任务领奖](repeatable-reward-claim.md)。

<a id="reward-quarantine"></a>
## 同一条送积分消息有两个会员号，或重试完了还没到账

**解决什么业务问题？** 消息里先写会员 42 又写 43。Go 直接解到结构体时本例会给 43 加分。再发正确的 42，原事件已经绑定，留下冲突却无法自动挽回错账。另一种故障是消息根本读不出来，达到投递上限后待确认数为零，账本仍没有任何记录。

**建议怎么使用？** 接收原始字节时就检查，不在两个收款人中挑一个。在 [JetStream 消费入口](../../labs/nats-jetstream-sqlite/reward.go)区分三种情况。

| 收到的内容或故障 | 动作与取舍 |
| --- | --- |
| 缺字段、重复键、未知字段、坏 JSON 或非正积分 | 使用[独立隔离表](../../labs/nats-jetstream-sqlite/quarantine.go)，按同一代流的发布位置保存原文和原因。提交后才确认，不占用业务事件号。代价是存储敏感原文并需有人处理。 |
| 合法消息与已登记会员、订单或积分不符 | 保持原来的 [review 核查](../../labs/nats-jetstream-sqlite/review.sql)。已经错发时冻结争议、核实支付事实并走审批冲正，禁止自动换号补第二笔。 |
| 锁等待、余额溢出、隔离写入或提交失败 | 保留重投机会。达到上限后查告警和原流，不能把待确认数归零当作到账。合法消息单独核账，不经坏消息路径补分。 |

修复输入后先核对权威订单与账本。坏消息未入账且身份已核准时，保留订单号和业务事件号。若原发布用了 `Nats-Msg-Id`，更正版本用独立的发布号，检查发布确认的 `Duplicate` 和流序号。同一版本传输重试仍用原发布号。仅限单商户、同一代流、共享同机账本。已有同应用登记且无需消息服务时，仍可选上面的 Spring Modulith。

[运行与证据](../../labs/nats-jetstream-sqlite/README.md#reward-quarantine) · [联调断言](../../labs/nats-jetstream-sqlite/quarantine_test.go)。2026-12-19，macOS arm64，NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1 实测。会员 42 最终 100 分，43 无余额行。隔离写失败两次后，按在线告警序号取回原文两遍只留一行。首次恢复前已删原文则明确失败。未验证跨代自动关联、真实支付或自动扣回。

<a id="reward-audit"></a>

## 送积分的重试耗尽通知没收到，待确认已经为零，该补哪笔？

**解决什么业务问题？** 同一批支付消息，有的根本没有入账，有的已发分但没确认，还有的换号重发。值班程序离线错过通知后，单看待确认数无法区分这几种情况。

**建议怎么使用？** 在线已知一条坏消息的序号，沿用[单条隔离恢复](#reward-quarantine)。若错过通知，且有事先保存的建流时间、连续发布范围和同代原文，用 [JetStream 按序号读取与 SQLite 快照核对](../../labs/nats-jetstream-sqlite/audit.go)。按订单合并调查，不自动重投或加分。原文缺失或同名流已重建时停止在线核对，改查[事前封存的发布区间](#reward-archive)和支付底单。

1. 在核账任务中把已确认发布的起止序号及预先登记的 `Created` 传给 `auditRewards`，一次最多 100 条。按原始字节核对隔离记录，按事件、订单和首笔奖励核对合法消息。核查不会拉走待处理消息。
2. 先确认整段核查成功。若 `Disputed=true`，暂停重发，按订单核对矛盾报文。即使两条都未入账，同号换单或同单换人仍可能冲突。`ORDER_ONLY` 表示同单已按其他事件号发分，当前号尚未绑定。`NO_POSTING` 只说明该快照未见，消息仍可能在途。付款和账本复核通过后，单独审批处置。
3. 见[配置、命令与结果表](../../labs/nats-jetstream-sqlite/README.md#reward-audit)和[断言与核账 SQL](../../labs/nats-jetstream-sqlite/audit_test.go)。在仓库根运行 `(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go test -count=1 -v -run '^TestRewardAudit' .)`。

2026-12-20，macOS arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1 真实联调。未订阅告警时四条发布对应一条缺隔离、一条未见入账和两条匹配，同一笔 20 分只发一次。另行修复后两笔共 120 分。还验证了并发写入时的快照与同名重建复用序号时拒绝旧区间。使用合成支付数据，未验证保留创建时间的克隆或线上审批。

<a id="reward-manifest"></a>

## 支付应奖和实际入账都是 3 笔 300 分，为什么还有两人没收到？

**解决什么业务问题？** 支付侧应奖 A、B、C。B 误用了 A 的发布号，C 没有发送，流里却多了 X、Y。A、X、Y 各入账 100 分，待确认归零，按原流核对三行都是 `MATCHED`。流内核对无法列出没进入流的 B、C。

**建议怎么使用？** 要查「该发的是否都发对了」，从支付侧独立封存的应奖订单出发，按单比对发布内容和账本。另列清单外的发布。代价是保留一份可追溯的订单明细及对应流区间。只核对已发消息时用[区间核账](#reward-audit)。若没有可信清单或区间，先查支付底单和发布回执，不能从消费成功数推算应奖人数。

接在批次核账任务中，传入批号、独立应奖笔数、建流时间和首尾序号。按事件、订单、会员及分值核对。旧区间缺发布和当前已经到账可以同时成立。缺失也可能来自未发送、去重或区间选错。确认在途、其他区间及原流水后再按授权处置。发现错人、错分或占用他单事件号要冻结核查，不能直接补分或扣回。

[清单核对](../../labs/nats-jetstream-sqlite/manifest.go) · [原流与账本查询](../../labs/nats-jetstream-sqlite/audit.go) · [独立清单、故障与恢复断言](../../labs/nats-jetstream-sqlite/manifest_test.go) · [命令、结果和边界](../../labs/nats-jetstream-sqlite/README.md#reward-manifest)。2026-12-20，macOS arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1。实测找到缺席的 B、C 和额外的 X、Y。单独修复 B 后重投仍只加 100 分，C 无余额行。仅合成支付清单和同机单节点，未验证真实封账、自动补发或冲正。

<a id="reward-archive"></a>
## 支付送积分的消息过期了，怎么知道没发还是发了没到账？

**建议先查是否在过期前封存过发布原文，并独立登记了回执。** 如果消息保留期覆盖对账周期，直接[在线核对清单](#reward-manifest)。如果对账要跨保留期，额外保存完整区间、支付侧清单和独立回执，能在原流清空后复核。三份证据缺一时先找独立备份和支付底单。待处理为零无法证明已发齐，也不能批准补发。

- 发布方在批次关闭后、首条过期前调用 [sealManifest 和 registerReceipt](../../labs/nats-jetstream-sqlite/archive.go)，把原文文件和回执分开存。核账任务只读原清单、归档、回执和当前积分账本，无需重放消息。相同输入允许重试，竞争写入不得覆盖既有归档。文件、批次或清单冲突时停止，恢复原件后用原回执复查。
- 有 Go 1.24+ 和 C 编译器时，从仓库根运行 `(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go test -count=1 -v -run '^TestRewardArchive' .)`。按[三组联调断言](../../labs/nats-jetstream-sqlite/archive_test.go)和[配置及输出](../../labs/nats-jetstream-sqlite/README.md#reward-archive)核对 B 和 C。B 的 `NOT_IN_RANGE/NO_POSTING` 要查发布回执及其他批次。C 的 `EXACT/NO_POSTING` 要查消费和账本。两者都要排除在途与后续入账。
- 2026-12-21，macOS arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1。实际等到消息过期，查回执后仅对 C 模拟单独授权，真实重发两条，累计只入账 100 分。原区间仍指向序号 2，当前 C 已匹配。验证了同机单商户、小批次。未验真实支付授权、混批识别、跨机存储和断电恢复。

<a id="reward-batch"></a>

## 支付积分逐单都匹配，怎么发现用的是上批的消息？

**先查原序号上的批号。** 只有单笔回执时先[核对发布号和正文](#publication-receipt)。 上批已给 A 加了 100 分。本批用相同发布号重发同一笔奖励，JetStream 返回旧序号。原文的事件、订单、会员和积分全对，当前账本也能匹配，但无法据此确认本批有过新发布。

- 只问一单是否已入账，查[奖励流水](../../labs/nats-jetstream-sqlite/reward.go)。有可信的单批独占区间，只核对业务字段，可沿用[应奖清单](#reward-manifest)。必须核实每条发布的批号时，用[带批号的发布与校验](../../labs/nats-jetstream-sqlite/batch.go)，代价是约束发布头和批次范围。多批合法交错时查[独立发布明细](#interleaved)。
- 发布端把批号和批内发布号组合去重，重试保持不变。核账端从完整区间读回每条 `Reward-Batch`，缺失、重复或混批就停止。要跨保留期复核，用 [V2 归档与独立回执](../../labs/nats-jetstream-sqlite/archive.go)逐条保留批号，旧 V1 无法补证。先查支付底单和原回执，不能靠缩小范围、自动补发或冲正消除差异。
- [命令与实测](../../labs/nats-jetstream-sqlite/README.md#reward-batch) · [混批、重试和删流断言](../../labs/nats-jetstream-sqlite/batch_test.go)。2026-12-22，macOS arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1。混合区间被拒绝，另行纠正并重放后仍只有 100 分。删除临时流后仍能区分本批未见与已发未入账。只验证发布者声明，未验证其身份、真实封账或跨机恢复。

<a id="rocketmq-first-offset"></a>

## 新 RocketMQ 组配了 LAST，为什么还是收到旧的支付单？

在本机 RocketMQ 5.3.4 Remoting 下，新组可能拿到 Broker 返回的 0，LAST 也读到队列中的旧支付单。在线发放先核对服务允许的开始范围，补历史用隔离的对账组；已有组改 FIRST 不会覆盖已存位点。[实测、接入和可用边界](../../labs/rocketmq-consumer-start/README.md) · [客户端与 Broker 位点核对](../../labs/rocketmq-consumer-start/StartOffsets.java)。未连接真实支付、积分落库或云版 RocketMQ。

<a id="rocketmq-tag-widen"></a>

## RocketMQ 原消费组加了 Tag，为什么旧补录支付还是没有发积分？

**扩大订阅不是补读历史。** 若在线组已经提交了某队列的进度，新增 Tag 只改变接下来哪些消息能被这一组看到。先查缺的是历史还是新消息；历史用独立只读组或支付账本对账，按原业务事件号核实漏发项，不把对账直接变成发奖。消除旧订阅与新订阅混跑后，核对每条队列的新事件。

[配置、运行和边界](../../labs/rocketmq-consumer-start/README.md#same-group-tag-widen) · [真实 Broker 核对代码](../../labs/rocketmq-consumer-start/StartOffsets.java) · [运行脚本](../../labs/rocketmq-consumer-start/verify.py)。RocketMQ 5.3.4 Remoting 实测：原组位点越过 B1 后，扩大 Tag 只收到新 B2、A3；独立核账组仍读到 B1、B2。未连接云实例、生产账本或重置任何位点。

<a id="publication-receipt"></a>
## 订单积分同号重发改了分值，怎样判断实际发出哪一版？

用[单笔发布回执核对](../../labs/nats-jetstream-sqlite/batch.go)比对可信建流时间、原序号、批号、发布号和冻结正文。冲突或原文缺失先暂停确认，查账本和发布记录，不自动补发。整批完整性另查[应奖清单](#reward-manifest)。2026-12-30 NATS Server 2.12.2 与 SQLite 3.51.1 [本机联调](../../labs/nats-jetstream-sqlite/batch_test.go)，改发 900 分仍指向 100 分原文，消费后余额 100。见[命令和证据](../../labs/nats-jetstream-sqlite/README.md#publication-receipt)。未验跨集群恢复。

<a id="interleaved"></a>
## 订单积分多批交错发布，怎么发现漏发？

有可信连续范围和独立逐条发布记录时，用[交错核账](../../labs/nats-jetstream-sqlite/interleaved.go)先核对全部序号，再取本批对照支付方应奖清单和积分账本。其他批次占用本批订单或事件时先停报复核。缺少封账证据不能靠过滤批号推断漏发。2026-12-30 NATS Server 2.12.2 与 SQLite 3.51.1 [实测](../../labs/nats-jetstream-sqlite/interleaved_test.go)，总条数和总积分一致仍查出 D 未发，重查没有补发。见[接入和输出](../../labs/nats-jetstream-sqlite/README.md#interleaved)。未验真实封账服务。
