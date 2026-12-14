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

非 root Linux x86_64、Python 3（含 pip）、curl、tar、dpkg-deb、sha256sum；无需 Docker。脚本下载并校验固定版本服务端，临时启动回环监听的 MySQL 和 JetStream，用完清理。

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
