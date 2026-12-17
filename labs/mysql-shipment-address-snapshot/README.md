# MySQL：默认收货地址修改，不重定向已经确认的发货单

**解决什么业务问题？** 这单已确认寄到 A，会员后来把默认改成 B。重试或换 Worker 不能寄 B。如果确实要改这张单，旧队列消息不能在改址成功后仍提交 A；也不能在旧请求结果未知时再对 B 新建一张。

**建议怎么使用？** 默认是给以后选地址的值，不是已有发货单的地址。接单时保存完整可履约快照或可辨认的不可变版本引用，发货 Worker 只读确认版本。确实允许改某张单时，改址与建立承运意图都锁同一发货行；只允许在 QUEUED 且版本匹配时改。

```sh
sh labs/mysql-shipment-address-snapshot/verify.sh
```

Linux x86_64 非 root、Python 3、pip、curl、dpkg-deb、sha256sum。脚本复用[隔离 MySQL 依赖](../mysql-commission-settlement/mysql-env.sh)，只起回环 TLS 实例。例程仅使用 A/B/C 代号，[建表](schema.sql)与[流程代码](check.py)可直接跑。

1. 发货服务确认时按会员和渠道校验地址，原子保存发货单和版本 1。生产不要用指向可变地址本的主键冒充快照；若渠道地址 ID 有作用域，需随渠道和商户保存，不能跨平台复用。实际地址必须最小化保存、读取和日志暴露。
2. 订单专属改址需要重新鉴权、审核窗口及确认地址。请求携带预计版本，事务内锁发货行：若仍可改，追加新版本后更新当前版本，重新安排使用新版本的任务；仅修改会员默认地址不走这条路径。任务派发需有事务内待发量或补扫，本例未实现 Broker/Outbox。
3. Worker 收到发货号、版本和稳定操作 ID，先短事务锁发货行、校验版本、保存唯一承运意图才交接。旧版本拒绝。新版本只有在旧意图没建立且已确认新地址的情况下建立；不长时间持锁等网络。已存在的同号同版本只读状态，不重新下单；同号改版本／改发货单拒绝。
4. 如 Worker 先占到，后续改址返回待核对；超时或崩溃不能靠新地址重建。查原引用，是否能补发/改址必须用真实渠道规则核实。该示例的 HANDOFF 是**本地意图已保存**，不证明实际已发送；UNKNOWN 也不等于未下单。

2026-12-12，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB／TLS：

| 对照 | 实际结果 |
| --- | --- |
| 先接单 A，再改默认 B/C | 原单与原键重放仍取 A，新接单按确认时的 B；无默认记录不安排发货 |
| 订单专属改址先拿锁 | 观测到旧任务等行锁；发布 B 为版本 2 后，旧版本建意图为 0，新授权操作才绑定 B |
| Worker 先拿锁 | 观测到改址等同一行锁，先建的意图保留 A；进入 UNKNOWN 仍只能读原引用，换号和改址都被拦 |
| 身份碰撞 | 非本会员不能编辑；旧 ID 改版本或跨发货单复用拒绝，最终只有四条意图 |

未接真实地址、渠道、用户账号、队列投递、补扫、并发主从切换、承运商调用或标签更改。设计参考：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [订单自己的收件地址](https://help.shopify.com/en/manual/fulfillment/managing-orders/editing-orders/customer-details)（仅概念对照）。

<a id="destination-sweep"></a>

## 改址已经提交，但新版本任务没送到

**解决什么问题？** 旧 Worker 带 A 的版本 1，用户已把该单改到 B 的版本 2。如果新提醒漏了，正确拒绝旧消息会保护地址，却可能让订单一直没人处理。

**建议怎么使用？** 当同库允许少量调度延迟，用 MySQL 的当前待发货状态做独立补扫；消息只是加速。只回收 `QUEUED`，扫描读到的版本仍要到原意图事务锁行复核。已有消息系统且要求及时唤醒时，可另加事务内 Outbox；结果未知的承运请求不在扫描范围，继续用原引用对账。

1. 在发货服务加 `(state, shipment_id, revision)` 索引和 [候选扫描](sweep.sql)，按发货号有界分段。调度要给后续页预算，推进扫描位置直到本轮扫到末尾，再回到起点；临时位置不是完成凭证，不跨轮永久跳过更早的待发单。
2. Worker 对每个发货号和版本生成稳定操作 ID，复用 [原意图事务](check.py)。版本改了则不建旧意图；并发或重复调用只读现有结果。这里成功仅指写本地承运意图，后续真正发送或查原引用需独立可靠机制。
3. `sh labs/mysql-shipment-address-snapshot/verify.sh --sweep`。需要 x86_64 Linux、Python 3/PyMySQL 1.1.2，运行隔离 MySQL 8.0.46/InnoDB/TLS。

2026-12-15 实测：改址写了一半时另一连接仍见版本 1，回滚后无草稿。正式改 B 后故意不发新提醒，旧任务不能建 A 意图；独立扫描为该单只建一条版本 2/B 意图，另两单仍取 A；下一次扫描为空，重复调用返回原结果。未运行持续调度、真实 Broker、外部接口或寄件；不是 Outbox 联调。参照 [MySQL 当前读与事务隔离](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html)。

<a id="destination-jetstream-wakeup"></a>

## 改址已提交，怎样用 JetStream 提醒发货，又不让旧任务寄回 A？

**消息只传发货号和地址版本，不传实际地址，也不代替发货授权。** 改址、写新地址快照和待发提醒在同一事务；Worker 收到通知仍回 MySQL 核对当前版本。能接受扫表延迟时，[纯 MySQL 补扫](#destination-sweep)更简单。用了 Broker 也建议保留补扫，因为 PubAck 不证明业务意图已入库。

1. 新建[待发提醒表](destination-wakeup.sql)，API 做完改单权限校验后调用 [edit_and_queue](destination_wakeup.py)。只有原单仍可编辑、版本匹配才一起提交快照与待发提醒，回滚不能漏出新提醒。线上实现将两个写入显式放进同一服务事务；示例复用原改址入口的事务内挂点。
2. 串行发送者按原发货号和版本投递，收到 JetStream PubAck 后标记本地已发。两步之间失败会再次投递同键；不能把这个标记当作消费完成。并行发送者要另外加领取代次、退避与对账，本例未验。真实保留期或消息被淘汰仍用待发单补扫。
3. Worker 调用 [consume](destination_wakeup.py) 复用原 `prepare`。旧版本不创建意图，新版本由 MySQL 短事务生成唯一操作号，并绑定地址快照；事务提交才 ACK。失败按原版本重试。收到同号是读回原意图，即使状态 UNKNOWN 也只能按原引用核对，不能重新寄件。坏消息或未在本例覆盖的结果需另外隔离并检查，不能全部直接 ACK。
4. 核对 `shipment_destination` 中旧 A 和新 B 快照均留档、`handoff_intent` 只含一个版本 2 的 B 意图。意图只是确保接下来只能用原操作号，不等于承运商已接单。

Linux x86_64 非 root、Python 3.12/pip、curl、dpkg-deb、tar、sha256sum。从仓库根运行：

```sh
sh labs/mysql-shipment-address-snapshot/verify.sh --wakeup
sh labs/mysql-shipment-address-snapshot/verify.sh
sh labs/mysql-shipment-address-snapshot/verify.sh --sweep
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、MySQL 8.0.46、NATS/JetStream 2.15.3、PyMySQL 1.1.2、nats-py 2.13.0。[业务断言](verify_wakeup.py)验证新地址回滚没有提醒、真实 PubAck 后标记失败又投一条、旧 A 无意图、B 消费中回滚后 JetStream 真正重投，最终唯一 B 意图。随后同版重复只读回 UNKNOWN；不能再改成 C。仅代号及本地真组件，没有真实寄件、承运商、线上权限、队列淘汰与多进程调度验证。

官方资料：[JetStream ACK 与重投](https://docs.nats.io/learn/jetstream/ack-responses-and-redelivery) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
