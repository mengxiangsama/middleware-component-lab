# SQLite：关闭通知先落对账任务，不直接关单

## 这个组件在项目中解决什么问题？

支付渠道的一笔 `TRADE_CLOSED` 可能表示未付超时，也可能表示已付后全退。在有迟到通知与重放的系统里，一条相同状态不能决定要不要释放库存、发货或发起退款。

本例将经过上游归一化的证据写入 SQLite 对账分类表；一个订单只有一条当前分类。仅收到关闭状态时留待查账；交易、金额或币种对不上时转人工或拒绝串单。示例不执行任何资金或库存动作。

## 怎么使用？

在本机小工具或对账服务的「收到通知之后、执行补偿之前」接入。服务端验签并核对应用、商户与本地订单，按签约渠道的查单、查退款及账单规则独立核实匹配的交易身份、币种、原支付和已完成退款总额；通知缺字段不能推导未付款。退款编号与对账凭证的持久化须在生产另做，本例只接收[归一化测试夹具](verify.py)，不接受原始回调，也没有验签代码。

| 输入证据 | 当前分类（均非执行指令） |
| --- | --- |
| 关闭原因未知且已提供的原单字段无矛盾 | `NEED_EVIDENCE`，继续核查，不改变订单 |
| 权威证据确认未付款已关闭，且本地待付 | `CHECK_UNPAID_CLOSE`，交由关单侧重新核对到期、支付竞争及当前库存预留 |
| 权威证据确认已付后全退，且本地已付 | `CHECK_FULL_REFUND`，对账核验已发生的退款；不是再次退款 |
| 可信证据或本地状态冲突 | `CONFLICT`，人工处理；其他交易的证据拒绝挂到本单 |

`BEGIN IMMEDIATE` 内读取订单，再使用订单主键和 UPSERT 更新一条对账记录。同一订单核查依据未变时，无矛盾的弱信息不会覆盖已核实的分类。若[订单后来确认付款或更换交易](#order-review-change)，旧结论转人工复核。冲突需人工解决，不因重试消失。写入只读订单、不改预留。实际执行方须重新读取可信证据和业务状态，不可按分类表直接执行。此处 SQLite 单写事务适合本机验证，不等同于多节点订单库中的并发和故障策略。

```sh
python3 -B labs/sqlite-closed-payment-reconciliation/verify.py
```

Python 3.12.16 / SQLite 3.53.1、Debian 13 x86_64、2026-12-08：分别核对未付、全退和仅状态；异额、异币转冲突，交易号错配拒绝。两条并发调用各用独立连接，同一订单只保留一条对账记录；强制回滚后另一连接看到零条，重试一条；独立重读订单及预留与种子数据相同。没有运行渠道 SDK、真实签名、对账单、退款、回库或消息；对账执行方未实现。临时目录自动删除。

[支付宝 App 支付文档（交易状态）](https://developer.alibaba.com/docs/doc.htm?articleId=106448&docType=1&treeId=204) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html) · [支付场景方案](../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)

<a id="order-review-change"></a>

## 未付核查入队后才确认付款，旧分类怎么办？

**解决什么问题？** 对账表每单一行。旧版只在新通知到达时合并分类。实测订单 `old` 改成已付，另一单 `rebound` 改绑到新交易，两单仍显示 `CHECK_UNPAID_CLOSE`。按各自当前的交易号重放只有状态的通知，结果也没有改变。

**建议怎么用？** 如果订单和核查表在同一个 SQLite 文件，订单号固定，并且订单变更走普通 `UPDATE`，用[订单触发器与队列](verify.py)把旧结论转为 `CONFLICT`。无需等下一条通知。代价是订单写入依赖核查表可写，正常的更正也可能增加人工复核量。仅看今天的值无法判断交易号是否曾被换走再换回。已有其他订单库时优先在权威库复核，见[支付回调方案比较](../../docs/scenarios/payment-notify-idempotency.md)。

### 从哪里接入

1. 新建实验库使用 `SCHEMA`。当前版本还限制重复插入、改号和删除，接入前先读[同步写入约束](#order-sync-replace)。通知入口把已核实的证据交给 `queue`，它在 `BEGIN IMMEDIATE` 后重读订单，按单号合并核查结果。只知道状态时传入默认的 `Fact(order_id, trade)`。旧交易号与当前订单不符会被拒绝。
2. 订单服务按原流程记账。持久触发器 `review_changed_order` 比较每行变更前后的交易号、币种、分币金额和支付状态。任一项改变，只把该单已有的未付核查或全退核查转为人工复核。同值更新、仅改预留、证据不足或尚无记录的订单不会凭空产生冲突。触发器不写订单、不释放预留。
3. 如果订单事务回滚，分类一起回滚。示例注入核查写入失败时，付款更新语句也失败。业务方应回滚整笔本地事务，保留上游凭证并重查再试，不能据此认定渠道未收款。争写遇到 `SQLITE_BUSY` 时，退出本次事务，限次退避后从读订单开始重试。示例用零等待制造争用，放锁后重试一次。
4. 旧库只有单号和分类，没有当时的证据快照。若怀疑丢单，先看[按独立清单核对旧库](#order-manifest-upgrade)。已独立核实原单完整时，暂停消费，保留原始凭据，再调用 `install_guard(db)`。它在同一写事务补齐触发器，把两类旧结论全部送人工复核，即使当前值看起来吻合。中途失败则两步都撤销，排障后整体重试。重复调用返回 0，不重扫新记录。两个升级入口复用相同的触发器安装和清查逻辑。手工预装全部相同定义会被误认作已完成升级，跳过存量清查。同名定义不符时停止，不能直接覆盖。只适用于本例两张表，未验证线上迁移。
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

仅验证同一文件的订单更新和分类事务。无法撤回已取走的任务。本次未测删后重建、`REPLACE`、跨库同步、实际支付平台或资金与库存变更。整行同步风险与现行升级步骤见[订单覆盖与交易号冲突](#order-sync-replace)。

[SQLite 触发器与示例](https://sqlite.org/lang_createtrigger.html) · [3.50.4 官方测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/trigger1.test) · [隔离与 WAL 快照](https://sqlite.org/isolation.html) · [SQLite 3.50.4 版本记录](https://sqlite.org/releaselog/3_50_4.html) · [Python sqlite3 事务](https://docs.python.org/3.13/library/sqlite3.html#transaction-control)

<a id="order-sync-replace"></a>

## 同步后订单已付，对账页为什么仍要核查未付？

**解决什么业务问题？** 对账小工具把订单快照整行写回同一 SQLite 文件。旧版已装更新触发器，关掉旧读事务重查仍能看到 `PAID / CHECK_UNPAID_CLOSE`。更隐蔽的是，新订单占用另一单的交易号时，没有核查记录的原单也可能消失。两个问题都能通过外键检查。

**建议怎么使用？** 在订单同步入口分开新增与更正。新单要求订单号和交易号都未被占用。付款更正用带条件的 `UPDATE`，只改状态，原未付核查随之转人工。仅适合能统一写入方式、保留订单且当前交易号全库唯一的本地库。原系统有权威订单库的，优先在原库做[通知、交易与履约判定](../../docs/scenarios/payment-notify-idempotency.md)，不另建第二个事实来源。

### 写入契约和失败处理

1. 新库执行 [SCHEMA](verify.py)。每个连接打开 `PRAGMA foreign_keys=ON`。导入器只写表中的六个业务列，禁止显式写 SQLite 隐藏行号。保留订单历史，不允许改订单号或物理删除。交易号改到未占用的新值会触发已有的分类复核，示例不保留历史交易号占用表。
2. SQLite 的 [REPLACE](https://sqlite.org/lang_conflict.html) 发生唯一冲突时会移除冲突行，旧的 `AFTER UPDATE` 管不到这条路径，隐式删除触发器还受递归触发器设置影响。现在 `require_new_order` 在插入前检查两个键，`preserve_order_identity` 拦截改号和更新时抢占其他订单的交易号，`retain_order` 拦截显式删除。即使重复插入带 `ON CONFLICT(id) DO NOTHING` 也会被拒绝。要保留原来的 UPSERT 或清档流程时，不可照搬这套触发器。
3. 先独立核实渠道、商户、订单、交易、币种与分币金额。本例把模拟上游已核实的付款数据传给 [sync_paid](verify_replace.py)，使用空闲的独立连接、`isolation_level=None` 和显式 `BEGIN IMMEDIATE`。订单号、交易号、币种、金额均匹配且待付才更新。影响零行时，在同一事务复查全部条件。已付且全匹配才返回 `replay`，否则保留凭证转核查。旧的未付结论转为 `CONFLICT` 后，即使只有关闭状态的通知再来，也不能消除冲突。这里不做真实入账、履约或释放预留。
4. [RAISE(ABORT)](https://sqlite.org/lang_createtrigger.html) 只撤销当前语句。批量导入第二行失败时，同条语句第一行已撤销，事务中更早的语句仍在，调用方要回滚整笔事务。遇到 `SQLITE_BUSY` 退出本次事务，限次退避后重新核对，示例放锁后重试一次。不要把拒绝覆盖误当成渠道付款失败，也不要原样重试冲突行。

### 旧库接续

停写并暂停消费，保留备份。原单可能丢失时先用[独立清单核对与升级](#order-manifest-upgrade)。已另行核实完整性时才直接调用 [install_guard](verify.py)。仅支持本实验的旧两表和仅装 `review_changed_order` 的版本。先查孤立核查记录和同名触发器定义，再在一笔写事务补齐触发器，把历史未付、全退两类强结论全部转人工。清查失败整体回滚。定义齐全时返回 0，不能手工预装整套定义，否则会误认为清查已完成。孤立记录须先核对权威原单。外键检查也查不到已消失且从未入队的原单，需对照上游清单或备份另行恢复。

### 运行和核对

仓库根运行，保留断言。沿用 Python 3.12 或 3.13 的标准库，SQLite 要支持 STRICT 表。脚本使用独立临时文件，不连接外部服务。

```sh
python3 -B labs/sqlite-closed-payment-reconciliation/verify_replace.py
```

在脚本的观察连接中，可用下列查询复核新库重试后的三单。以订单为左表才能看到尚无核查的 `other`。对比预期订单清单才能发现缺单。

```sql
SELECT id, trade, state, route, reserved
FROM orders LEFT JOIN reconciliation ON order_id = id
ORDER BY id;
PRAGMA foreign_key_check;
```

**2026-12-18 北京时间，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。** [实测脚本](verify_replace.py)独立运行三次结果一致，输出如下。

```text
old: one=PAID/CHECK_UNPAID_CLOSE/3 other=missing fk_errors=0
upgrade: failed=original_guard_only quarantined=2 missing=still_missing repeat=0 fresh_review=kept old_writer=blocked
orphan: upgrade=blocked original_review=kept
race: SQLITE_BUSY first_writer=committed retry=replay one=PAID/CONFLICT/3
recursive=0: id/trade/both/delete/rekey=blocked batch=rolled_back mismatched=rejected sync=applied+replay one=PAID/CONFLICT/3 other=PENDING/no-review/3 full=CHECK_FULL_REFUND
recursive=1: id/trade/both/delete/rekey=blocked batch=rolled_back mismatched=rejected sync=applied+replay one=PAID/CONFLICT/3 other=PENDING/no-review/3 full=CHECK_FULL_REFUND
PASS SQLite 3.50.4 order sync
```

新库中 `one` 从待付、未付核查、预留 3 变为已付、人工复核、预留 3。`other` 仍待付、未入队、预留 3。`full` 仍已付、全退核查、预留 0。外键检查无行。旧库升级时两条强结论转人工，重复升级保留新核查。原分类与订单变更脚本也已回归。未测直接写隐藏行号、改表、线上迁移、跨库撤回、真实渠道、资金、库存或人工结案。

[SQLite 3.50.4](https://sqlite.org/releaselog/3_50_4.html) · [冲突处理源码](https://github.com/sqlite/sqlite/blob/version-3.50.4/src/insert.c) · [冲突测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/conflict.test) · [触发器测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/trigger1.test) · [事务](https://sqlite.org/lang_transaction.html) · [外键](https://sqlite.org/foreignkeys.html) · [Python sqlite3](https://docs.python.org/3.13/library/sqlite3.html) · [返回场景](../../docs/scenarios/payment-notify-idempotency.md#order-sync-replace)

<a id="order-manifest-upgrade"></a>
## 订单数、总额和外键检查都正常，怎么查出被覆盖的原单？

**解决什么业务问题？** 旧导入用 `INSERT OR REPLACE` 写入 `extra`，占用了 `other` 的交易号。原单从未进入核查队列，删除它不会留下孤立的核查记录。替换前后都是 5 单、9950 分。即使[补装防覆盖触发器](#order-sync-replace)成功，也找不回消失的订单。

**建议怎么使用？** 单商户的小型 SQLite 核查库在停写升级前，先拿到同一截止批次的独立全量订单清单。在专用候选副本上按订单号双向比对，再在同一写事务安装保护、清查旧分类和复查订单。任何差异都停止切换。没有独立清单时，保留原库与备份，向上游逐项查证。缺少核查记录不能证明订单不存在。

### 选择路径

| 手头的证据 | 应做什么 | 边界 |
| --- | --- | --- |
| 只有外键检查和笔数、金额合计 | 先排查孤立记录及明显差额 | 无法排除等额换单、交易号互换 |
| 已独立核实原单完整，只需防止今后被覆盖 | 用[旧库升级与同步约束](#order-sync-replace) | `install_guard` 返回值是转人工的条数 |
| 有同期全量清单，仍需判断候选库是否完整 | 用[清单核对与受控升级](order_manifest.py) | 全表核对期间占用写入机会，需停写窗口 |
| 需要阻止在线回调重复履约 | 回到[支付通知与交易去重](../../docs/scenarios/payment-notify-idempotency.md#pg-trade) | 离线核对不能决定是否再次发货或退款 |

### 在升级入口接入

1. 暂停旧导入和核查消费，备份原文件。另选受信任的候选库，确认路径、商户和截止批次。旧表没有商户或批次字段，调用方必须从独立记录确认归属。只支持本实验[两表结构及升级逻辑](verify.py)，订单号按原文比较，每笔交易只归属一单。合并付款、跨商户同号或批次间仍有未入账写入时，不适合直接套用。不能手工预装全部保护触发器，否则无法判断存量分类是否已经清查。
2. 权威订单源按同一截止点提供全量文件。独立批准记录 `Approval(merchant, cutoff, count, sha256)` 给出商户、截止批次、订单数及完整文件字节的 SHA-256 十六进制摘要。不能从收到的文件或待核库现算一份批准记录。摘要用于比对文件，来源授权仍须独立验证。
3. 文件是 UTF-8 JSON Lines。首行如 `["orders-v1","demo-shop","batch-42"]`，随后每行如 `["001","tx-001","CNY",1990,"PENDING",3]`。依次为原文订单号、交易号、币种、正整数分、状态、非负整数预留量。只接受 `PENDING` 和 `PAID`，不把字符串金额和布尔值当整数。订单号与交易号各自唯一，`001` 和 `1` 是不同订单。示例限制文件至 8 MiB、1 至 20000 单，未做容量压测。
4. 将实验目录作为模块目录，在升级工具中调用下列函数。传入已存在的候选库路径、清单路径、独立批准记录及本次计划的商户与批次。失败时让调用方停止切换。它不会创建缺失的候选库。

```python
import sqlite3
from contextlib import closing
from pathlib import Path

from order_manifest import checked_upgrade


def check_candidate(candidate, export_file, approval, merchant, cutoff):
    uri = Path(candidate).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=2)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        return checked_upgrade(conn, export_file, approval, merchant=merchant, cutoff=cutoff)
```

### 如何判定能否继续

- [checked_upgrade](order_manifest.py) 对同一份字节核对摘要、表头与行数。取得 `BEGIN IMMEDIATE` 写锁后，把清单写入有两个唯一约束的临时表。分别找只在清单的 `missing`、只在本库的 `extra` 和同订单业务列不同的 `changed`。捕获 `OrderMismatch` 后可查看 `counts` 及每类至多五个示例 `examples`，只在受限核查界面展示标识。
- 对齐后检查外键和触发器定义，补装保护并把历史未付、全退核查转为 `CONFLICT`。首次清查后若还有旧强结论，或清查触发器改了订单，整笔回滚。再次执行时仍核对清单，已完成升级的库保留新核查。返回 0 不证明可以恢复外部处理。
- 争写遇到 `SQLITE_BUSY` 先确认停写，再有限重试整个入口。进程退出或提交结果未知时，重新打开候选库并完整复核。若后来已有新付款，先核对新的截止点，绝不把订单改回旧清单的状态。
- 比较不通过时保留损坏库。只在独立副本上按可信备份与后续变更重新构建候选，再重新核对。示例使用与截止批次一致的导入前备份，未自动回填、删除多出的订单或回放中间变更。通过仅说明订单当前六列一致，不证明核查历史完整、实际收款、库存占用或曾经的交易归属。

### 复现与证据

使用 CPython 3.13 标准库和支持 STRICT 表的 SQLite。在仓库根目录运行[隔离验证](verify_manifest.py)，不要加 `-O`。临时目录由脚本创建并在结束后清理。

```sh
python3 -B labs/sqlite-closed-payment-reconciliation/verify_manifest.py
```

若另有保留的测试候选库，可以执行以下只读查询，结合独立原件查看订单、预留及核查分类。演示在备份升级后、后续新付款前，`other` 仍在，`extra` 不存在，`one` 和 `full` 均为 `CONFLICT`。

```sql
SELECT o.id, o.trade, o.currency, o.amount_minor, o.state, o.reserved, r.route
FROM orders AS o LEFT JOIN reconciliation AS r ON r.order_id = o.id
ORDER BY o.id;
```

2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 上独立运行三次。退出码均为 0，输出一致。

```text
CHECK scope/header/count/reordered/truncation=blocked duplicates=blocked weakTypes=blocked
CHECK localOnly=1 sourceOnly=late swappedTrades=001/1
CHECK changed=trade,currency,amount_minor,state,reserved distinct=001/1
CHECK skipReview=rollback reservationChange=rollback
CHECK busy=retry orders=5 cents=9950 fkErrors=0 missing=other extra=extra upgrade=blocked
CHECK unchecked=2 stillMissing=other recheck=blocked
CHECK exit=73 recovered=old duringCompare=BUSY upgraded=2 repeat=0 freshReview=kept
CHECK laterPayment=preserved previousExport=stale order=1
PASS SQLite 3.50.4 order manifest
```

在损坏的测试副本上直接升级，两条旧分类转人工，缺单依旧存在。换用导入前的另一份备份，子进程在执行 COMMIT 前以 73 退出。重开看到旧触发器和旧分类，完整重试后才转人工。核对中另一连接尝试覆盖时遇忙，升级后同一写法被拒。后续付款使旧清单失效，新付款仍保留。

清单、批准记录和订单均为合成数据。真实运行了 SQLite 文件库、备份、并发连接及进程退出。未接上游封账系统、真实支付、履约、库存服务或跨库任务，未验证掉电恢复。

参考 [SQLite 3.50.4](https://sqlite.org/releaselog/3_50_4.html)、[事务与写入竞争](https://sqlite.org/lang_transaction.html)、[严格表](https://sqlite.org/stricttables.html)、[外键范围](https://sqlite.org/pragma.html)、[冲突测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/conflict.test)、[事务测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/lock.test)、[多列比较](https://sqlite.org/rowvalue.html)、[SQLite 在线备份](https://sqlite.org/backup.html)、[触发器中断](https://sqlite.org/lang_createtrigger.html)。

<a id="wal-handoff"></a>

## 交接前刚确认付款，只复制 SQLite 主文件会怎样？

**解决什么问题？** 本地对账库使用 WAL。迁移前一单刚确认付款，另一单刚入库；两笔已经提交但还没写回主文件。只拿主文件可以正常打开、`integrity_check` 也能通过，却少一笔并把已付显示成待付。

**建议怎么使用？** 使用 SQLite Online Backup 读取逻辑快照，不手工拼接正在使用的主库和日志。在批准的同一截止批次上，用独立权威清单核对候选原单，再受控升级。已有旧备份和同批旧清单都能互相对上，不能据此覆盖更新的业务状态。

1. 暂停导入和旧核查消费者，确认源库归属与权威截止批次。在可信私有目录使用不存在的候选路径。用独立连接打开既有源（生产使用只读模式、防止缺失源变成空库），通过 `source.backup(destination)` 制作副本，关闭连接后重新打开候选。可复用[拒绝覆盖与缺源检查入口](../sqlite-online-shipment-backup/backup_shipments.py)。在线备份允许写入不等于自动固定到业务截止；如果不能冻结写入，需要独立版本对齐和切换协议，不能直接把副本设为主库。
2. 对候选检查 `PRAGMA integrity_check`，调用[同一批次清单核对与升级](#order-manifest-upgrade)。先确认本次计划的商户及截止标识由外部交接记录指定，而不是从收到的文件反推。订单少、多、交易或付款状态等字段不同，都停止切换。旧截止文件不为新计划补位。
3. 备份超时、缺日志或候选不符时保留原库及原始记录，重新拍同批候选并核对。不要删除活库的 WAL 或强行改付款状态。生产停写、交付切换、保留期和恢复演练另做。

```sh
python3 -B labs/sqlite-closed-payment-reconciliation/verify_wal_handoff.py
```

2026-12-23 在 OpenAI 托管 Linux x86_64、Python 3.12.16、SQLite 3.55.0 实测。主文件反例结构检查通过，却漏 `late` 并把 `one` 显示为未付，本次批准批次拒绝。旧计划配旧清单能通过，仍漏后来付款；该旧清单不能用于当前计划。真实 Online Backup 保留 `late` 和 `one` 的已付状态，不包含另一连接未提交的订单。候选迁移一条历史核查，重跑零条；原库未改。不接真实支付、库存、网络源或实际发布。

参考 [SQLite WAL 与持久状态](https://sqlite.org/wal.html) · [Online Backup API](https://sqlite.org/backup.html) · [Python sqlite3 backup](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.backup)。

<a id="partial"></a>
## 关闭原因还没查清，已核实的原单金额却少一分

在[关闭通知对账](../../docs/scenarios/payment-notify-idempotency.md#partial-close)中，把“关闭原因未明”和“金额未提供”分开。仅将可信适配器已独立核实的原订单金额与币种传入 [Fact 和 queue](verify.py)。金额是原单的整数最小货币单位，不能拿单次退款、优惠后另一个口径的金额或未验签的回调直接比较。缺失用 None，零不是缺失。

~~~python
# 在实验目录中，db 指向已初始化且含订单的 SQLite 文件
from verify import Fact, queue

route = queue(db, Fact("a", "tx-a", amount_minor=1989))
~~~

先检查交易身份，错配拒绝挂单。UNKNOWN 下只要已提供的金额或币种有矛盾就返回 CONFLICT。已给字段相符只能维持既有核查或等待证据，不能证明未付款或全退。明确声明未付关闭或全退时仍需齐全的两个字段。

在仓库根运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify_partial.py`。[验证程序](verify_partial.py)在临时文件内建表并通过独立连接重读，2026-12-28 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 两次输出

~~~text
1990 vs 1989: rollback kept review; retry and replay CONFLICT
CNY vs USD: refund review blocked; wrong trade rejected; float blocked
concurrent close and mismatch: one review row per order; orders and holds unchanged
~~~

旧版先登记未付核查，再传 1989 分或 USD，仍返回 CHECK_UNPAID_CLOSE。新版写入回滚时保持之前结果，原证据重试才转人工，后续重放不会清除冲突。两个连接竞争时早提交的一方可能先看到待核查，最终库中仅留一条冲突分类。执行方需再次核对当前记录，不能凭先前返回值操作资金或库存。

旧表仅保存分类，升级代码无法反推出曾被忽略的证据。应暂停受影响任务，按原始可信凭据复核后重放，凭据缺失时保留人工核查。示例未实现历史证据存档、真实渠道查询或已执行动作的补偿。参考 [SQLite 3.50.4 UPSERT 测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/upsert1.test)。
