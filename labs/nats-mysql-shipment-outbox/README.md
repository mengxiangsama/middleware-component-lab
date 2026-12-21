# MySQL Outbox + JetStream：发货消息重发，件数仍只入账一次

**解决什么问题？** 发货时业务状态和消息不能只成功一边。即使消息已经存进 Broker，投递器也可能在把 Outbox 标为已发前退出；下游也可能已保存 12 件，却没来得及 ACK。

**怎么使用？** 在同一笔 InnoDB 事务提交发货状态和带稳定事件号的 Outbox。投递器用短事务领取，提交后再调用 JetStream，收到 PubAck 才用当前领取代数标为已发。下游在另一个数据库事务里同时写入 Inbox 与业务结果，提交后再 ACK。

| 部件 | 在项目里放哪里 |
| --- | --- |
| 发货服务 | [建表与事务](schema-writer.sql)，在同一连接读取最终发货件数并写 Outbox。实例中 `3 包 × 4 件 = 12`，事件 ID 为 `shipment-dispatched:201`；实际系统若一单能多次发运，应以稳定的发运批次或业务操作 ID 为键。 |
| 投递器 | 用 [claim.sql](claim.sql) 执行 `FOR UPDATE SKIP LOCKED`，更新负责人、租约和代数后先提交；出事务才发布，不持有行锁等网络。PubAck 到后用 [confirm.sql](confirm.sql) 检查代数；旧 Worker 即便迟到收到 ACK，也不能确认已被接管的记录。 |
| JetStream | 发布设置 `Nats-Msg-Id=event_id`，窗口内重发可返同一 Stream 序号。过窗口可能另存一条，因此 Broker 去重不能替代业务判重。 |
| 投影服务 | [Inbox 与投影](schema-reader.sql)在同一事务落库，先尝试登记唯一事件号。重放读原登记对比身份与数量：内容一致跳过；同键变更写冲突表，保留原业务结果，再确认消息。 |

[联调代码](outbox.py)展示全部写入和重试顺序。租约时间本例按受控的数字推进；生产应使用同一可信时间源，配置可恢复的失败退避、最大重试、告警和冲突处理。原样保留待发送事件的业务状态与内容，不在重试时重读并改写原事件。两个 schema 在一个测试 MySQL 实例中，通过独立连接和事务工作，不假设跨库原子提交。

## 运行和核对

非 root 用户，Python 3（含 pip，保留断言，`--ordered-delta` 用到 Python 3.9 起提供的 `asyncio.to_thread`）、curl、tar。Linux x86_64 另需 dpkg-deb、sha256sum，macOS arm64 另需 shasum。脚本下载并校验固定版本服务端，临时启动回环监听的 MySQL 和 JetStream，用完清理。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh
```

| 操作 | 实测业务结果 |
| --- | --- |
| 发货记录 201 正常提交；202 写过 Outbox 后注入故障 | 201 状态 DISPATCHED 且恰有 1 条待发事件；202 仍 PACKED、没有事件。 |
| 首次发布后，连接关闭且没有标记已发 | 窗口内接手重复发布返回原序号；过窗口再发有新序号。只有当前代数能更新 SENT。 |
| Inbox 登记后失败；后来消费提交却不 ACK | 失败时独立连接读到 Inbox 和件数表都为空；真实重投后只保存 12 件，确认丢失期间又投递一次，也不再加件数。 |
| 过期后 Broker 接受新序号的同一事件；再送同 ID 但 99 件 | 新序号的原内容被识别为重复；99 件进入冲突表，原件数仍为 12，最终待确认数为 0。 |

2026-12-08：OpenAI Linux x86_64，CPython 3.12.16、PyMySQL 1.1.2、nats-py 2.13.0；真实 MySQL 8.0.46 / InnoDB（TCP/TLS）、真实 NATS 2.15.3 JetStream。投递端采用 READ COMMITTED，实测第二个连接跳过第一连接持有的 Outbox 行锁。注入边界、持久消费及事务实测，不含 CDC、生产集群、外部不可回滚副作用、全局排序、真实发货平台、线上性能或跨主机时钟漂移。不能描述为跨系统原子提交或严格一次投递。

参考：[场景方案](../../docs/scenarios/shipment-outbox-event.md) · [MySQL 锁定读 / SKIP LOCKED](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [JetStream 发布去重](https://docs.nats.io/learn/jetstream/publishing) · [消费确认](https://docs.nats.io/learn/jetstream/delivery-and-acknowledgment)。

<a id="late-commit-outbox"></a>

## Outbox 按自增 ID 记进度，晚提交的发货事件丢了吗？

**解决什么问题？** 发货 A 先往 Outbox 写入并分到较小 ID，但尚未提交；发货 B 分到较大 ID 却先提交并投递。如果发布器把 B 的自增 ID 当作永久进度，A 真正提交后也不会再被扫到。

**怎么用？** 按未发且可领取的**持久状态**轮询，不把见过的最大 ID 当作安全水位。自增号可以用于候选内的稳定排序，但不能作为「之前都发了」的证明。[领取 SQL](claim.sql)从可见的待发集合找一条，短事务写领取代数和租期；提交后再调用 JetStream。收到 PubAck，按原代数[标记已发](confirm.sql)；业务消费方用事件原 ID 和 Inbox 事务判重。

- **接入位置**：发货提交端继续把业务状态和 Outbox 同事务写入，消费者只处理已发布消息。投递端的候选查询保留 `sent=FALSE AND lease_until <= ...`，由到期租约决定可重做；索引以状态、到期和稳定 ID 为起点。先核对积压未发行，不把 HTTP 成功、Broker 确认或空页等同于已处理完所有事务。
- **边界**：本方案不保证按编号严格发出。若下游要求同一发货单的多类事件严格顺序，要另设计并验证按业务键的版本或顺序协议。已经准备使用 CDC 时，可比较[按已提交 binlog 读](../../docs/scenarios/shipment-outbox-event.md)；不要把 Outbox 表自增主键当作 binlog 位点。传输与标记、消费与 ACK 中间失败仍按原消息 ID 恢复，不应用更大扫描边界掩盖失败。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --late-commit
```

2026-12-14，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TLS、JetStream 2.15.3。测试专门加一列自增号复现错误，生产接入不要求加该列。[验证代码](verify_late_commit.py)实际核对：

1. A 的发货 201（7 件）先分到 1；B 的 202（12 件）取得 2、先提交，先在 Broker 保存并写入消费投影。
2. A 提交后，独立连接确认 201 已发货且 Outbox 未标记。以 2 为进度续扫却仍返回空。
3. 待发状态扫描找到 201，JetStream 先后序号为 1、2；下游只各留一条 201/7 与 202/12，可领取项和待 ACK 均清零。

只覆盖这些独立连接、真实单节点 Broker 与合成发货；未验证集群、长队列吞吐、线上迁移或同单多事件严格顺序。参见 [InnoDB 自增处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-auto-increment-handling.html) 与 [JetStream](https://docs.nats.io/nats-concepts/jetstream)。

<a id="status-snapshot-revision"></a>

## 已签收后才收到旧发货通知，物流状态不能倒退

**解决什么？** 同一发货单的第 2 版签收快照先送到，随后才到第 1 版发货快照。按实际收到顺序写表会把已签收改回已发货。Broker 序号不能当业务版本。

**怎么用？** 如果消费者维护的是**当前状态**，让权威发货源按每单维护单调修订号，发送能独立覆盖当前视图的完整快照。JetStream 负责投递，不决定哪个版本较新。MySQL 按发货单锁定一行，在同一事务里比较修订号、更新投影或保存同版冲突。完成数据库事务后才确认消息。

- 新版本写状态，旧版本不改；当前同版同内容返回重放，同版异内容写一条待核对记录，不覆盖现状。业务字段允许补正时必须走权威来源、显式新版本。生产端需确定谁可发快照以及合法状态变化；本例不判断现实世界里是否真实签收。
- 已提交但 ACK 未成功，重投同版本走原规则；冲突仅在待核对记录提交后才能 ACK。消费 SQL 示例假定目标发货行已初始化；未初始化和非法消息的重试/隔离策略需另设计。
- **不是所有事件都能跳旧版。** 库存或件数增减、每步副作用与历史重放不能只取最大号；需要按每单连续版本按序应用，缺版暂存、补查或对账。此例只验证完整状态快照，也不核对比当前版更早的历史版冲突。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --status-snapshot
```

[真实联合验证](verify_status.py)：发货 201 的 v2 签收先到，MySQL 确认 v2 后故意不 ACK，JetStream 真重投后结果为重放。随后 Broker 序号更大的 v1 不能把签收改回发货；v2 异内容来两次只入一条冲突。另一发货 202 的 v1 独立生效，最终无待 ACK。2026-12-15（北京时间），托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、nats-py 2.13.0、MySQL 8.0.46 和 JetStream 2.15.3。快照来自合成发布端，未联调真实承运商、真实源端事务、严格有序增量或集群。参见 [JetStream 消费者](https://docs.nats.io/nats-concepts/jetstream/consumers)。

<a id="ordered-delta-gap"></a>

## 装箱增量缺了第 2 条，不能跳到第 3 条

**解决什么？** 同一发货单的装箱消息各代表新增件数，并不是累计快照。收到第 3 条不能直接设置总数、跳过旧号，也不能因第 2 条未收到就丢掉第 3 条。

**怎么用？** JetStream 投递，MySQL 按发货单维护连续确认位置。在短事务锁住该单的计数行；收件箱以 `(发货单, 连续序号)` 保存原件数。先存，再从上次已应用位置的下一条逐条加到遇见缺口为止。提交后才 ACK。这里 ACK 表示已可靠接收，不能把它当作增量已经应用。

- [联调脚本](verify_delta.py)中发货单预先初始化，[收件逻辑](delta_inbox.py)按单锁行。为每单独立分配从 1 开始的连续业务序号，不能用 Broker 序号或全表自增号代替。未来序号按原内容持久保存。数据库接受并 ACK 一条未来增量时，队列可能显示无待确认，业务仍有缺口。
- 同号同量不重加，异量保留冲突并待核查，不覆盖原件数。投影和收件箱写失败时全部回滚，不 ACK 成功。下游必须监控缺口与滞留，长期缺失按原序号向权威源补查，不能凭超时自动跳过。补缺前已出现的同号异量见[暂停累计与审核](#delta-review)。仍未实现自动补查或大批积压分段。
- 若业务只读最新完整状态而不维护逐条累计，使用[完整快照](#status-snapshot-revision)更简单。这里不模拟实际装箱操作、不进行真实发货。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --ordered-delta
```

2026-12-15（北京时间），托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / nats-py 2.13.0，真实 MySQL 8.0.46 InnoDB 回环 TLS、JetStream 2.15.3：

| 收到的消息或动作 | 业务累计与核对 |
| --- | --- |
| 201 的第 3 条先到（+3） | 已落收件箱，换一个数据库连接仍读得到；累计为 0 |
| 201 的第 1 条（+4） | 累计 4；第 3 条继续等，另一发货单的第 1 条正常结算 |
| 201 的第 2 条（+5）到达但这次事务注入异常 | 累计仍 4；本次收件行不留；JetStream 真重投 |
| 重新处理第 2 条 | 依次应用第 2、3 条，累计 12；第 3 条重投及异量重投不多加 |

最终无待 ACK，两单分别累计 12/2。仅测试此回环合成消费与数据库事务；非生产、集群、真实装箱、进程重启或外部副作用。参见 [JetStream Pull 消费者](https://docs.nats.io/learn/jetstream/pull-consumers) 和 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="delta-review"></a>

## 已收件的两份数量不一致，补齐前序后怎样继续？

**问题。** 同一发货单的第 3 条先报 3 件，后报 30 件。此时还缺第 2 条。即使所有消息都已确认，直接选先到的值也可能算错。复现时用[原版代码](https://github.com/mengxiangsama/middleware-component-lab/blob/ebbf23d26890a85fbd1e08846c13711e1c5b42dc/labs/nats-mysql-shipment-outbox/verify_delta.py)处理发货单 201。在第 2 条前加送 30 件，旧逻辑虽然已登记冲突，补齐后仍把 4 + 5 + 3 算成 12 件。下方用发货单 203 演练修复。

**建议。** [只加连续且无争议的增量](../../docs/scenarios/shipment-outbox-event.md#delta-review)。收件和审核都以发货单为单位串行。保留每种数量，核实时根据原始装箱凭据选择一份。没有可信依据时保持暂停。

### 接入与复核

1. [建表与投递](verify_delta.py)使用每单从 1 开始的业务序号。`received` 存首次件数，`delta_conflict` 按单、序号、件数去重保存其他值。`delta_review` 以单和序号为主键，保存当时看到的完整候选集合及选定量。`tally` 保存连续已入账位置与合计。
2. 让每次消费或审核用自己的连接，由[消费与审核代码](delta_inbox.py)管理事务。`accept` 先锁 `tally`，收件并调用 `advance`，遇到缺号或尚未确认的冲突就停。事务成功再 `ack_sync`，丢确认后按原键重投。冲突已落库即可 ACK，后续由业务待办处理。不要在持锁期间等待人工答复或调用 Broker。
3. [待核对 SQL](delta_attention.sql)的 `%s` 绑定发货单 ID。每个未处理的其他数量占一行。按同一序号收集首次件数与所有其他数量，去重后交给审核人。查询只列已知冲突，空结果不能证明所有序号到齐。

| 查询结果 | 处理方法 |
| --- | --- |
| `WAIT_TURN` | 还有前序缺口或争议。补缺或确认前序，再重查 |
| `REVIEW` | 正在阻塞下一笔。调用 `resolve(db, 203, 3, (3, 30, 300), 30)`，参数依次为连接、发货单、序号、看过的候选和选定量 |
| `LATE` | 已经入账才收到新数量。查看 `applied_units` 对照实物，另走差异核查，不能覆写历史 |

4. `resolve` 在新事务中锁同一张单，重新核对候选。不是下一条时返回 `NOT_NEXT`，候选变化返回 `STALE`，都需要重查。选定量必须在候选中。决定和连续累加同事务提交，失败时一起回滚。响应不明可用相同候选及选择重试，已成功返回 `REPLAY`。另一选择返回 `DECIDED`，可按单号和序号读 `delta_review.chosen`。已入账且没有历史裁决的记录返回 `ALREADY_APPLIED`。
5. 重投选中量返回 `REPLAY`，落选量返回 `DISMISSED`，都不重复加件。未见过的异量另记冲突。仅在锁内推进之前已提交的争议才会拦截入账。若补缺先取得锁并提交，后来的冲突按已入账处理。若已入账件数必须更正，需要独立补偿流程。

### 运行与业务验收

工具要求见上方运行说明。使用隔离实例，在仓库根执行。脚本在清理前执行待核对 SQL，断言各次查询结果。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --ordered-delta
```

**2026-12-17 实测**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TLS、NATS Server 2.15.3 JetStream。两次独立运行分别观察到以下两种并发结果，单次只出现其中一种。

```text
PASS conflict redelivered once, pending ACK=0, shipment=203 last=2 total=9
PASS stale review and unknown units rejected, rollback last=2 total=9 decisions=0
PASS chose 30, applied 3+4, held 5+6, late 31 recorded, last=4 total=45
PASS review queue: seq=5 WAIT_TURN -> REVIEW -> cleared, seq=3 LATE applied=30 new=31
```

- 第 3 条的 30 件落库后故意不 ACK，换数据库连接，实际重投同一个流序号，冲突只留一条。第 1、2 条共 9 件。多出 300 后旧审核被拒，选择 99 被拒，确认 30 后提交前注入异常，换连接仍为 9 件且无裁决。
- 重试确认 30 后，连同第 4 条的 6 件共 45 件。再来 31 列为迟到冲突。第 5 条由两个独立连接同时选择 7 或 70，只有一个决定生效。第 6 条再加 8。实测分别为 `winner=7 last=6 total=60` 和 `winner=70 last=6 total=123`，两次待 ACK 均为零，201、202 仍为 12、2 件。

这里验证的是消息消费与同库累计。未接实际装箱系统或审批权限，未测试集群、长期积压和历史裁决归档。样例假定收件与裁决记录都保留，未处理的迟到差异持续列出。原有的正常补缺、投影失败和真实重投也在同一命令内回归。

[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL JSON 查询](https://dev.mysql.com/doc/refman/8.0/en/json-search-functions.html) · [JetStream 消费确认](https://github.com/nats-io/nats.docs/blob/master/nats-concepts/jetstream/consumers.md) · [nats.py 2.13.0 示例](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/examples/jetstream.py)

<a id="receipt-retirement"></a>

## 发货事件收到 PubAck，也不能只凭已发送归档

**解决什么问题？** JetStream 已确认接收，但保留上限先淘汰消息，下游从来没入账。如果此时把已发送的记录挪出可重发区，就很难找回原事件。

**建议怎么使用？** 将「Broker 已接收」和「所需业务投影已提交」分开。对单一必达下游、源和下游凭证同一 MySQL 实例的场景，先保留发送行和原始正文。在下游同一事务提交 Inbox 和业务投影，然后才 ACK。归档任务锁原发送行、查下游不可变收件凭证，核对事件身份与业务内容；一致才同一事务转入历史。任何未入账或不符的记录留在可恢复区。不要求 Broker ack floor 作为业务入账证明。

1. 缺凭证时先核对下游与流水状态，再从保留的 SQL 正文按原业务事件号补发。例程没有启用 `Nats-Msg-Id`；生产若启用 Broker 去重，修复投递须考虑去重窗，不把重复 PubAck 当重发交付证明。
2. 按[事务例程](retire_outbox.py)将一致凭证作为归档门槛。失败整笔回滚，重复归档按原事件号返回原结论。生产需保持 Inbox 不可变，按审核和重投窗口留存原文与证据；如果有多个必达下游，须逐个确认。跨库不能把两次读取视为同一个事务，本例不覆盖。
3. 如果只移动历史且重发工具可用历史重建，可以另设计基于保留期和复核的方案；不要在没有恢复验证时物理删除。例程不是自动修复或清理定时器。

从仓库根在独立环境运行 `sh labs/nats-mysql-shipment-outbox/verify.sh --retire`，使用非 root Linux x86_64、Python/pip、curl、tar、dpkg-deb、sha256sum 和下载网络。

**2026-12-17 实测**：OpenAI 托管 Linux x86_64，MySQL 8.0.46、JetStream 2.15.3、PyMySQL 1.1.2、nats-py 2.13.0。[断言](verify_retire.py)用真实保留上限 1：A 收到 PubAck 后被 B 挤掉，A 无 Inbox 被保留；B 入账 5 件并归档。补发 A 两次，A 只入账 6 件；核对不符不能归档；回滚不移原文，随后成功归档，两条历史、两条 Inbox。未验集群、自动补扫、跨库、实际承运商或多投影。

[JetStream 保留限制](https://docs.nats.io/nats-concepts/jetstream/streams) · [MySQL 事务](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

<a id="retire-all-projections"></a>

## 发货看板显示了，计费没收到：何时回收原事件？

**建议：在发货事务里冻结必达下游名单，以每个下游的事务回执决定回收，不以第一条 ACK 决定。** 看板和计费用两个不同的 JetStream durable。一个下游可用多个实例共享自己的 durable，但两个独立业务不能共享同一个 durable 去抢任务。此例使用默认 LimitsPolicy；不采用只让一组消费者取走每条消息的 WorkQueuePolicy。两路都提交后，才把原事件从热补发区移入历史。只有一路必达时，[单下游版](#receipt-retirement)更简单；看到 PubAck 即移档只适用于允许丢失该结果且不承诺修复的通知，不适合必达计费。

1. 按[原发送路径](../../docs/scenarios/shipment-outbox-event.md)建表，引入 [多下游表](projection-retirement.sql)。在更新发货状态的同一事务调用 [`stage_with_roster`](projection_retirement.py)，保存每个必达投影的稳定身份，例如 `display-v1` 和 `billing-v1`。以后配置变动只影响新事件；不能把旧事件的名单改小以便快速回收。
2. 发布原内容。每个 durable 的服务端配置绑定自己的投影身份，不接受消息指定身份。在回调里用同库事务核对原件、写业务投影及本投影的回执，提交后 ACK。例中的两张业务投影用一张带 `projection` 的测试表模拟。冲突返回单独结果；生产应先留原件并登记异常再 ACK，避免毒消息反复投递。试验里的错误报文是断言完才显式 ACK。
3. 归档任务调用 `retire_all`，按原事件和冻结名单核对回执身份与内容，在一个事务完成移档。缺回执续留原事件并可同号补发；原件不符不能当成功。归档后仍需保留名单与回执，重投据此判重，不能随热表一并删除。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --retire-all
sh labs/nats-mysql-shipment-outbox/verify.sh --retire
```

**2026-12-17 云端实测**（Debian 13.7 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46、nats-py 2.13.0、NATS 2.15.3）：JetStream 保留上限为 1 时，A 的看板已记 6 件，但消息被 B 挤掉，计费没入账；A 留在补发区，只有看板必达的 B 则可正常归档。A 的错误 60 件消息无法写入待计费投影；原件补发时计费第一次回滚，真实重投后看板及计费各为 6 件，再补发不加数。同投影错误回执、旧写端没名单均挡住归档；注入归档失败后可重试。[断言源码](verify_retire_all.py)。

适用于同一 InnoDB 实例中可用单事务证明的投影、单节点 Broker、合成发货件数。不同服务的数据库不能用此 SQL 直接实现原子证明；跨库回执身份、持久重试、自动调度、回执保留期、索引吞吐、真实计费和生产鉴权均未验证。例程不删除回执，也不发送外部动作。

官方资料：[JetStream Consumers](https://docs.nats.io/learn/jetstream/pull-consumers) · [保留策略](https://docs.nats.io/learn/jetstream/retention-policies) · [NATS 发行包](https://github.com/nats-io/nats-server/releases/tag/v2.15.3) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="retire-split-billing"></a>

## 看板、计费各用一套库，后者入账没回执怎么办？

**解决什么业务问题？** 发货源在 MySQL，计费有独立交易库。计费已经入账，原端在镜像回执前停了这一处理路径；随后 JetStream 又因保留上限淘汰该消息。不能把「消息发过」或「看板已显示」当成计费完成，也不能换事件号重计。

**建议怎么使用？** 计费业务和接收回执放在同一笔计费库事务；源库归档只认该库的可重查持久回执。继续保留原事件及其必达下游名单。下游本来就同库时，用[同库方案](#retire-all-projections)更简单；不同库不要假设有一笔共享事务。

- **MySQL 源库**：沿用发货与 Outbox 同事务及冻结名单。只登记匹配该事件、原始票号、数量以及预期计费库身份的计费回执镜像，再运行现有归档检查。
- **JetStream**：消息供处理器领取，不作归档凭据。计费在自己库提交后才具有可查回执；ACK 应与业务决定分开，重复消费查原事件。Broker 已无原消息时，仍可按源端未归档清单查询计费侧原回执，未提交才考虑原号重投。
- **SQLite 计费库**：`BEGIN IMMEDIATE`，在同一事务写明细和唯一事件回执。检查相同事件内容，不凭票号或接收到的消息选择库。生产服务需要从可信注册配置选计费端，通过有认证授权的查询取回执；本例是同机隔离文件的只读连接，不是远端服务认证。归档后发现本地回执缺失，保留证据并转对账，不能自动重新记账。
- **补扫任务**：源端按出库时的必达名单找缺项；账已入但镜像未写时重读原回执。不同库的提交不原子，镜像前始终保留源正文。未知、冲突、对端不可达都不视作已完成；不得随意改写既有镜像。真有数据库回退时，需要对投递、业务账和回执的共同保留策略做单独恢复验收。

```sh
sh labs/nats-mysql-shipment-outbox/verify.sh --retire-split
sh labs/nats-mysql-shipment-outbox/verify.sh --retire-all
```

2026-12-21，OpenAI 托管 Linux x86_64；Python 3.12.16、MySQL 8.0.46（PyMySQL 1.1.2）、NATS Server 2.15.3（nats-py 2.13.0）、SQLite 3.55.0。[独立库演练](verify_retire_split.py)实测：计费事务在写回执前失败，账为 0；JetStream 重投后只记原票 6 件。故意略过 ACK 和回执镜像，发下一票使原消息被淘汰，源仍保留原件。即使错库提供原字节、或同身份测试库提供 60 件回执，都拒绝归档。重开正确计费库取得原回执后归档，迟到的重复消息仍只计 6 件；已归档但计费库缺凭据时不重新计费。仅证明两套隔离数据库与真实 Broker 的流程；未测进程强停、真实跨机鉴权、灾备回滚、保留期或调度。

官方参考：[SQLite 事务](https://www.sqlite.org/lang_transaction.html)、[JetStream Stream 保留规则](https://docs.nats.io/nats-concepts/jetstream/streams)。

## 发货发布失败后按票退避，不挡住其他仓

**解决什么问题？** A 仓已经落库，但 JetStream 没有接收 A 仓主题的流；继续立刻重发只会让健康的 B 仓排队。让 A 仓这票单独退避，B 仓照常入账；反复失败的票保留原正文，修好路由后按原号补发。

**怎么用？** 在现有待发表加 [重试字段和索引](retry-schedule.sql)，从 `未发送、未挂起、到达重试时间且未被有效租用` 的集合短事务领取。MySQL 保存原事件、租约代数和重试时间，JetStream 保证入流确认，消费侧 MySQL 用原事件号和事务 Inbox 去重。不把网络 I/O 放进领取事务。收到真实发布结果后，用票据里的事件号、发送者及租约代数更新；旧 Worker 不得推迟新一代或清掉新租约。延迟、租约和任何重试上限根据业务调整，不把挂起当成功。

```bash
# Linux x86_64 / macOS arm64，普通用户；需要 Python 3、curl 和依赖下载权限。
bash labs/nats-mysql-shipment-outbox/verify.sh --retry-schedule
```

脚本启动独立 MySQL 8.0.46/InnoDB 和 NATS Server 2.15.3，依赖 PyMySQL 1.1.2、nats-py 2.13.0；用两个仓主题和各自的流，MySQL 写入库与投影库为同一实例内的两个 schema。代码见 [领取、记失败和原号补发](verify_retry_schedule.py)。

1. A 仓发货 201（3×4 件）原事件入待发表；首次发布因无流返回 `NoStreamResponseError`。接手后旧一代的迟到失败更新 0 行。新一代确认同类失败，单独把 201 推迟至逻辑时刻 115。
2. 115 之前补扫不会重领 201，B 仓 202 独立发布、消费并入账 12 件。到 115 时 201 再失败，挂起但不标已发送。
3. 修复 A 仓流后，带原事件号和当前代数解挂；旧代数与重复解挂都不生效。发回原正文，最终 201、202 各入账 12 件；窗口内重发 201 返回原流序号。长窗口外的防重见本实验原入口。

这里的“失败次数”只计当前租约成功记下的此类失败，不计进程崩溃或未收到确认的次数。生产要同时监控未发最老时间、已挂起票和长期只换代不结案的票。用统一数据库时钟给租期和重试定点；例子用逻辑钟只验证状态和边界，未验证真实调度、集群切主、生产流配置、流程审批或 MySQL 在线改表。网络超时或断线并不证明未入流，重发仍须使用原事件号和原正文，不能拿失败分类代替查账。

官方资料：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[nats.py JetStream 示例](https://github.com/nats-io/nats.py/tree/main/examples)、[nats.py 缺失流的发布行为](https://github.com/nats-io/nats.py/issues/678)。
