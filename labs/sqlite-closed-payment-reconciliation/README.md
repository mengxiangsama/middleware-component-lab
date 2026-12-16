# SQLite：关闭通知先落对账任务，不直接关单

## 这个组件在项目中解决什么问题？

支付渠道的一笔 `TRADE_CLOSED` 可能表示未付超时，也可能表示已付后全退。在有迟到通知与重放的系统里，一条相同状态不能决定要不要释放库存、发货或发起退款。

本例将经过上游归一化的证据写入 SQLite 对账分类表；一个订单只有一条当前分类。仅收到关闭状态时留待查账；交易、金额或币种对不上时转人工或拒绝串单。示例不执行任何资金或库存动作。

## 怎么使用？

在本机小工具或对账服务的「收到通知之后、执行补偿之前」接入。服务端验签并核对应用、商户与本地订单，按签约渠道的查单、查退款及账单规则独立核实匹配的交易身份、币种、原支付和已完成退款总额；通知缺字段不能推导未付款。退款编号与对账凭证的持久化须在生产另做，本例只接收[归一化测试夹具](verify.py)，不接受原始回调，也没有验签代码。

| 输入证据 | 当前分类（均非执行指令） |
| --- | --- |
| 仅有 `TRADE_CLOSED` 或查询不足 | `NEED_EVIDENCE`，继续核查，不改变订单 |
| 权威证据确认未付款已关闭，且本地待付 | `CHECK_UNPAID_CLOSE`，交由关单侧重新核对到期、支付竞争及当前库存预留 |
| 权威证据确认已付后全退，且本地已付 | `CHECK_FULL_REFUND`，对账核验已发生的退款；不是再次退款 |
| 可信证据或本地状态冲突 | `CONFLICT`，人工处理；其他交易的证据拒绝挂到本单 |

`BEGIN IMMEDIATE` 内读取订单，再使用订单主键和 UPSERT 更新一条对账记录。同一订单核查依据未变时，弱信息不会覆盖已核实的分类。若[订单后来确认付款或更换交易](#order-review-change)，旧结论转人工复核。冲突需人工解决，不因重试消失。写入只读订单、不改预留。实际执行方须重新读取可信证据和业务状态，不可按分类表直接执行。此处 SQLite 单写事务适合本机验证，不等同于多节点订单库中的并发和故障策略。

```sh
python3 -B labs/sqlite-closed-payment-reconciliation/verify.py
```

Python 3.12.16 / SQLite 3.53.1、Debian 13 x86_64、2026-12-08：分别核对未付、全退和仅状态；异额、异币转冲突，交易号错配拒绝。两条并发调用各用独立连接，同一订单只保留一条对账记录；强制回滚后另一连接看到零条，重试一条；独立重读订单及预留与种子数据相同。没有运行渠道 SDK、真实签名、对账单、退款、回库或消息；对账执行方未实现。临时目录自动删除。

[支付宝 App 支付文档（交易状态）](https://developer.alibaba.com/docs/doc.htm?articleId=106448&docType=1&treeId=204) · [SQLite 事务](https://sqlite.org/lang_transaction.html) · [SQLite UPSERT](https://sqlite.org/lang_upsert.html) · [支付场景方案](../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)

<a id="order-review-change"></a>

## 未付核查入队后才确认付款，旧分类怎么办？

**解决什么问题？** 对账表每单一行。旧版只在新通知到达时合并分类。实测订单 `old` 改成已付，另一单 `rebound` 改绑到新交易，两单仍显示 `CHECK_UNPAID_CLOSE`。按各自当前的交易号重放只有状态的通知，结果也没有改变。

**建议怎么用？** 如果订单和核查表在同一个 SQLite 文件，订单号固定，并且订单变更走普通 `UPDATE`，用[订单触发器与队列](verify.py)把旧结论转为 `CONFLICT`。无需等下一条通知。代价是订单写入依赖核查表可写，正常的更正也可能增加人工复核量。仅看今天的值无法判断交易号是否曾被换走再换回。已有其他订单库时优先在权威库复核，见[支付回调方案比较](../../docs/scenarios/payment-notify-idempotency.md)。

### 从哪里接入

1. 新建实验库使用 `SCHEMA`。通知入口把已核实的证据交给 `queue`，它在 `BEGIN IMMEDIATE` 后重读订单，按单号合并核查结果。只知道状态时传入默认的 `Fact(order_id, trade)`。旧交易号与当前订单不符会被拒绝。
2. 订单服务按原流程记账。持久触发器 `review_changed_order` 比较每行变更前后的交易号、币种、分币金额和支付状态。任一项改变，只把该单已有的未付核查或全退核查转为人工复核。同值更新、仅改预留、证据不足或尚无记录的订单不会凭空产生冲突。触发器不写订单、不释放预留。
3. 如果订单事务回滚，分类一起回滚。示例注入核查写入失败时，付款更新语句也失败。业务方应回滚整笔本地事务，保留上游凭证并重查再试，不能据此认定渠道未收款。争写遇到 `SQLITE_BUSY` 时，退出本次事务，限次退避后从读订单开始重试。示例用零等待制造争用，放锁后重试一次。
4. 旧库只有单号和分类，没有当时的证据快照。对本例旧表先暂停消费，保留原始凭据，再调用 `install_guard(db)`。它在同一写事务建触发器，把两类旧结论全部送人工复核，即使当前值看起来吻合。中途失败则两步都撤销，排障后整体重试。重复调用返回 0，不重扫新记录。升级必须由该函数建触发器。手工预装相同定义会被误认作已完成升级，跳过存量清查。同名定义不符时停止，不能直接覆盖。只适用于本例两张表，未验证线上迁移。
5. 已开启的 WAL 读事务可能仍见旧记录。结束旧事务后用新事务重新核对，付款、退款与预留操作还须在执行点以当前权威状态做条件校验。冲突不能靠重发通知解除，应核查商户、原支付、退款流水和本地变更记录，人工裁决流程未实现。

### 复现和核对

用 Python 3.12 或 3.13 自带的 `sqlite3`，库需支持 STRICT 表（SQLite 3.37 起）与 WAL。无需额外包。仓库根目录运行，保留断言。

```sh
python3 -B labs/sqlite-closed-payment-reconciliation/verify_changes.py
```

[验证脚本](verify_changes.py)用独立连接和临时文件重现旧行为，再核对当前库与升级路径。观察连接可用下面的查询核对订单与分类，左连接能保留还没有核查记录的订单。库随脚本退出清除。

```sql
SELECT id, trade, state, route, reserved
FROM orders LEFT JOIN reconciliation ON order_id = id
ORDER BY id;
```

**2026-12-16 北京时间，macOS 26.5 arm64，CPython 3.13.7，SQLite 3.50.4。** 原分类脚本也已回归。以下为新增脚本实测输出。

```text
late: rollback+abort=PENDING/close old_snapshot=PENDING/close fresh=PAID/conflict replay=conflict reserved=3
writer first: SQLITE_BUSY no row; retry=PAID/conflict
trade/amount/currency=conflict old_trade=rejected restored_link=conflict steady=close weak=need_evidence empty=none rows=7
upgrade: stale=PAID/close+rebound/close failed_sweep=rolled_back wrong_trigger=rejected quarantined=3 repeat=0 new_payment=conflict
PASS SQLite 3.50.4 order review
```

- `late` 原为待付、核查未付、预留 3。订单连接确认付款后，新的读事务得到已付、冲突、预留仍为 3。只有状态的重放和新的全退证据都未清除冲突。另一单交易号改绑后，旧交易通知被拒绝，即使交易号改回去再重放，仍需人工复核。
- `first` 的订单写锁先到，首次入队失败且无记录。付款提交后重试旧未付证据，仅得一条冲突记录。测试库 8 单共 7 条核查记录，未入队的订单仍无记录。
- 旧库实验同时含未付和全退两类结论。首次升级注入失败，独立连接看到旧分类仍在且未留下触发器。修复后两条未付核查和一条全退核查共 3 条转人工，重复升级 0 条。另一张新单在升级后收到付款时也会转人工。

仅验证同一文件的订单更新和分类事务。无法撤回已取走的任务。未测删后重建、`REPLACE`、跨库同步、实际支付平台或资金与库存变更。

[SQLite 触发器与示例](https://sqlite.org/lang_createtrigger.html) · [3.50.4 官方测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/trigger1.test) · [隔离与 WAL 快照](https://sqlite.org/isolation.html) · [SQLite 3.50.4 版本记录](https://sqlite.org/releaselog/3_50_4.html) · [Python sqlite3 事务](https://docs.python.org/3.13/library/sqlite3.html#transaction-control)
