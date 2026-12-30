# PostgreSQL 订单到期关单与库存释放

## 解决什么业务问题？

商城的未付款订单保留库存 30 分钟。扫描器可能看见旧状态，付款确认也可能恰好在扫描后提交；扫描器重跑时还可能再次选中同一个 ID。目标是已经付款的订单不关，未到期不关，同一关单成功只归还一次预留库存。

## 建议怎么使用？

1. 下单时写进明确的 `expires_at`（带时区），并记录已经预留的 SKU 和件数。给待支付订单建立 `(expires_at, id)` 的条件索引，扫描器按 [scan.sql](scan.sql) 取最早 100 个到期候选 ID。这个查询只读首页，不负责决定最后状态。遇到整页阻塞，用[按时间和订单号翻页](#shared-stock-page)。
2. 对每个订单执行 [close.sql](close.sql)：在 PostgreSQL 的 READ COMMITTED 下用同一个条件更新核对 ID、PENDING 和到期时间；同一事务只对 UPDATE RETURNING 真正输出的行释放库存。另有支付确认的条件更新与之竞争。只在事务提交后对外宣告成功；影响零行表示本轮没有关单，不能照样释放库存。
3. 默认示例每笔一个 SKU。一个订单有多行商品时，看[多 SKU 同库归还](#multi-sku)的独立表结构和实测。库存跨库或有外部消息时，不能照搬本地事务承诺。来自支付渠道的扣款与退款需走权威查询、对账和补偿流程；本例没有模拟渠道的真实扣款和退款。
4. 运行验证需要非 root 用户、Python 3.12 或 3.13、pip、curl、unzip 和支持 xz 的 tar。脚本支持 Linux x86_64 与 macOS arm64。脚本下载固定摘要的 PostgreSQL 17.8 发行包和 psycopg 3.3.2，只在独立回环实例运行。

```sh
sh labs/postgres-order-timeout-close/verify.sh
```

## 结果与边界

Debian 13 x86_64 / CPython 3.12.16 / PostgreSQL 17.8 / psycopg 3.3.2，2026-12-08 实测：[verify.py](verify.py) 用第三连接观察两个竞争方向确实阻塞在锁上，再提交获胜事务。

| 场景 | 业务结果 |
| --- | --- |
| 创建后未满 30 分钟 / 刚满 30 分钟 | 前者不进候选，后者被实际扫描语句找出 |
| 支付更新先占锁并提交 | PAID，关单影响 0 行，库存仍为 7 |
| 关单更新先占锁并提交 | CLOSED，晚到本地支付更新影响 0 行；库存从 7 到 10，重关不重复释放 |
| 一次关单事务回滚后再扫描 | 对外始终先看到 PENDING/7，重试才关单并归还 3 件 |
| 更晚到期的订单 | 保持 PENDING/7 |

本例实际跑 SQL 扫描、单笔事务和竞争核对；没有启动定时平台或延迟消息 Broker，没有联调支付渠道、退款或跨库库存。按业务方案继续查 [未付款订单到期关单](../../docs/scenarios/order-unpaid-timeout.md)。

[PostgreSQL READ COMMITTED](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED) · [UPDATE RETURNING](https://www.postgresql.org/docs/17/sql-update.html) · [上游并发更新回归](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/isolation/specs/eval-plan-qual.spec)

<a id="shared-stock-page"></a>

## 前 100 个到期订单都在等同一行库存，第 101 单还能关吗？

**解决什么业务问题？** 101 笔订单同一时刻满 30 分钟。前 100 单各预留热门 SKU 一件，库存行暂时被占用。第 101 单预留的是另一种商品，原本可以关闭。只重读第一页会一直拿到前 100 单。若只用到期时间翻页，又会跳过同一时刻的第 101 单。

**建议怎么使用？** 已有 PostgreSQL 且订单和库存同库时，把一次补扫拆成多页，按到期时间和订单号向后读。每笔订单独立提交，锁超时后整笔回滚，下一轮从头重查。代价是每笔独立事务的开销和热点商品的累计等待。订单量很小、没有持续阻塞时可以保留[单页扫描](scan.sql)。已有 MySQL 且要分给多个工作进程时，另见[并行领取](../../docs/scenarios/order-unpaid-timeout.md#mysql-parallel-close)，跳过订单锁也不能消除库存行竞争。

### 把分页接到原关单事务

1. **下单与支付。** [表与索引](schema.sql)限定每笔订单一个 SKU，非空外键指向唯一库存行。在下单事务里先扣可用量，再写预留数和到期时间。本例从已预留状态开始。支付只有从 `PENDING` 改成 `PAID` 成功才算本地更新获胜。权威渠道若已扣款，按[支付核对边界](../../docs/scenarios/order-unpaid-timeout.md)处理。
2. **扫描入口。** 给 [scan_page](paged_close.py) 单独的 psycopg 空闲连接，`autocommit=True`、READ COMMITTED、默认元组行。一次扫描固定一个带时区的可信截止点。[候选 SQL](scan_page.sql) 按 `(expires_at, id)` 升序，只取严格排在上一页末项之后的记录。使用数据库返回的完整时间精度和原始 ID，不能只记成功关闭的末单。
3. **逐笔处理。** [close_one](paged_close.py) 在事务内设置本笔的 `lock_timeout`，调用同一条 [close.sql](close.sql)。它重查到期与状态，只有更新成功的订单才能把自己的预留量加回。依赖示例的外键约束和库存行可更新，不适用于库存行缺失、更新被触发器抑制或跨库扣减。提交后放入 `closed`。条件已不满足则放入 `unchanged`，不能据此认定已付款。
4. **补漏。** 收到 `55P03` 后先退出事务、回滚，再记入 `deferred`。即使整页都超时或没有成功关闭的订单，满页也要继续。短页返回 `resume=None` 只表示这次遍历到末尾。新一轮重取截止点并从头扫，才能覆盖超时订单、迟到补录及游标之前发生的改期。

在与 [paged_close.py](paged_close.py) 同目录的任务处理器内可这样调用。`conn` 是上述连接，`cutoff` 为带时区的时间，`report` 记录本页结果。此处每次最多执行两页，预算可按积压调整。

```python
from paged_close import Cursor, scan_page

def process_slice(conn, cutoff, report, resume=None):
    cursor = resume if resume is not None else Cursor(cutoff)
    for _ in range(2):
        page = scan_page(conn, cursor, page_size=100, lock_ms=50)
        report(page.closed, page.unchanged, page.deferred)
        cursor = page.resume
        if cursor is None:
            break
    return cursor
```

还有游标时保存它并在同一次遍历中续读，沿用游标中的原截止点。满页刚好耗尽时可能多读一页空结果。丢了游标可从头再扫，但若每次都被截在同一页，尾部依然会积压。应用要给续扫留预算，并定期重新从头核对。样例没有实现持久调度或游标存储。

- 锁等待阈值只限制单次取锁等待。示例里的 5 毫秒用来复现超时，不能推算整页耗时。实际应另外限制单条语句及任务的总耗时，记录最老未关单的等待时长。
- 其他异常向调用方抛出。已提交的单不会随下一单失败而撤销。检查事务和业务状态后，从上一处已知游标或头部重试。提交结果不明确时先用新连接回查，不能直接补加库存。持续失败需要告警和人工处理。
- 本地支付更新输给关单不能覆盖 `CLOSED`。渠道实际扣款晚到要另做查单、对账和补偿。这里没有联调支付渠道、定时平台或消息系统。

### 复现和核对

从仓库根运行，依赖同上。脚本用一次性回环实例，先复跑原例，再在独立的 `paging` schema 运行[分页与并发断言](verify_paging.py)。也可分别用 `LAB_POSTGRES_ROOT`、`LAB_PSYCOPG_DIR` 指向已核验的同版发行目录和驱动目录，不要传现有实例的数据路径。

```sh
sh labs/postgres-order-timeout-close/verify.sh --paging
```

2026-12-17，北京时间。macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。在线下载和本轮预取依赖均通过。退出码 0，原例输出后核对以下结果。

```text
PASS original LIMIT 100 repeats P001..P100, 100 lock timeouts left all pending, hot=7
PASS same expiry P101 closed, cold=14, earlier backfill and cutoff+1us pending
PASS rescan: P001 paid, 99 closed, hot=106, A000 closed, late=7, repeat empty
PASS advancing cutoff by 1us closes only P102, cold=16
PASS payment won during scan: U001 unchanged, cursor reached U002, stock=31
PASS two orders blocked on same SKU: 20 + 2 + 3 = 25, replay unchanged
temp_removed=True
```

- 先用另一连接锁住 `hot`。前 100 笔超时后订单仍待付，库存为 7，连接的锁超时设置恢复原值。此时原查询连读两次都没读到 P101。新分页在未解锁时关闭 P101，`cold` 从 11 增到 14。
- 解锁后 P001 先付款，重扫只归还其余 99 件，`hot` 为 106。迟到的 A000 在游标之前，重扫才把 `late` 从 5 增到 7。P102 晚 1 微秒到期，推进截止点后才归还 2 件。
- 另用观察连接查询 `pg_blocking_pids`。支付先占 U001 的锁，扫描取到旧候选后实际等待，付款提交后该页没有关单，下一页仍关掉 U002。另两单 X、Y 分别归还 2、3 件，等待同一库存行后均成功，重试没有再加。未验证高并发吞吐、长期锁冲突下的公平性、多 SKU 或跨库库存。

[锁等待超时](https://www.postgresql.org/docs/17/runtime-config-client.html) · [行值比较](https://www.postgresql.org/docs/17/functions-comparisons.html) · [分页排序](https://www.postgresql.org/docs/17/queries-limit.html) · [错误码](https://www.postgresql.org/docs/17/errcodes-appendix.html) · [psycopg 事务上下文](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)

<a id="multi-sku"></a>

## 一单多件，第二件库存被锁时，第一件会提前退回吗？

**解决什么业务问题？** 两笔未付款订单满 30 分钟，X 的预留明细为 B×4、A×2、A×1，Y 为 A×5、B×1。期望并发关单后 A 只增加 8、B 只增加 5。任何一单中途失败，其他会话都不应看到该单只退了一部分。

**建议怎么使用？** 订单和库存同在 PostgreSQL、整单付款或关闭、可接受扫描延迟时，用[独立多行表结构和关单函数](multi_schema.sql)。一单只取一次订单锁，每种商品只更新一次，代价是事务持锁时间随商品种类增加。单 SKU 用[原条件更新](close.sql)更简单。已有 MySQL 可比较[并行领取](../../docs/scenarios/order-unpaid-timeout.md#mysql-parallel-close)。跨库、分批释放或支付后退货需要独立的业务状态和补偿。

### 接入顺序

1. 下单服务在一个事务中扣减可售库存并写入订单、到期时间、预期明细行数和逐行预留。成功后冻结明细，订单状态决定是否还能归还。示例从预留完成后的快照开始，未实现扣库存。应用必须限制明细改写及订单重新打开，行数校验能发现少行，无法鉴别同样行数的错货、错量。有可信原始凭据时见[逐行核对和补缺](#hold-receipt)。
2. 扫描器沿用[候选分页](scan_page.sql)。每个候选独立事务，先按订单号、待付款及截止点更新订单，未命中就退出。支付也只能从待付款条件更新。对本单明细按 SKU 求和，再按列的 `C` 排序逐行累加。多条明细直接参与一次 `UPDATE ... FROM` 可能只取其中一条。其他同时修改这些对象的写入方也要遵守先订单、后库存及同一 SKU 顺序。
3. 在专用空 schema 中执行建表脚本，建表和运行连接的搜索路径都只指向该可信 schema。将[多商品语句](multi_close.sql)交给[原分页器](paged_close.py)。下面代码放在示例同目录，`conn` 为专用空闲的 autocommit 连接，隔离级别 READ COMMITTED，`cutoff` 带时区。只使用项目内固定 SQL。

```python
from pathlib import Path
from paged_close import Cursor, scan_page

multi = Path(__file__).with_name("multi_close.sql").read_text()
page = scan_page(conn, Cursor(cutoff), lock_ms=100, close_sql=multi)
print(page.closed, page.unchanged, page.deferred, page.resume)
```

有续页时传入 `page.resume`，保留同一语句和截止点。锁等待超时（55P03）整单回滚后才返回 `deferred`，继续处理其他订单，下轮从头补扫。100 毫秒只限制单次取锁。该顺序减少交叉等待，不能消除其他写入方引入的死锁。若出现 40P01，默认向上抛出。可由调用方处理，或在分页器[启用有限重试](#deadlock-retry)，不要在两层叠加重试。提交回执丢失时用新连接回查，不单独补加库存。

仅安装基础多行表结构时，明细缺行会抛错并中止本页，前面已提交的订单保留。告警后核对下单原始凭证，确认仍待付款并受控修复，再从头重扫。无法核实就转人工。示例未自动隔离坏单，反复撞上坏单可能阻塞后续处理。若渠道可能已扣款，先做[支付核查](../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)。

### 运行与证据

按本页顶部依赖从仓库根运行。默认下载时脚本会校验发行包摘要。脚本启动临时回环实例，先回归单 SKU，再用独立 schema 跑[并发和恢复断言](verify_multi.py)。

```sh
sh labs/postgres-order-timeout-close/verify.sh --multi
```

2026-12-18 北京时间，macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。默认在线下载和指定同版预取目录均通过。退出码 0，单 SKU 输出后核对以下结果。

```text
PASS X(B,A,A), Y(A,B): Y and duplicate wait for X, X waits for B; A=18 B=25, replay unchanged
PASS B timeout: PENDING A=18 B=25; rescan CLOSED A=20 B=28 once, later pending
PASS payment committed during scan: PAID A=20 B=28, no release
PASS missing line: rollback PENDING A=20 B=28; repaired CLOSED A=24 B=33 once
temp_removed=True
```

- 先锁 B。观察连接用 `pg_blocking_pids` 确认 X 正在等 B，用 `FOR UPDATE NOWAIT` 确认 A 已锁。Y 和重复的 X 都在等待第一个 X。此时外部仍读到两单待付、A=10、B=20。解锁后仅两次关单成功。
- 另用一笔 B×3、A×2 的订单让 B 超时，确认 A 可立即加锁且数量未变。重扫才归还，晚 1 微秒到期的订单不关。再用独立订单让付款在扫描后先提交，两种库存均不动。
- 最后故意删去 B 的预留行。函数已尝试归还 A，发现行数不符抛错，A 仍为 20。按已知夹具补回 B，重扫才得到 24、33。本组未实测死锁重试、真实支付、消息投递、生产调度、跨库和高负载。

[统一锁顺序](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-DEADLOCKS) · [多行连接更新](https://www.postgresql.org/docs/17/sql-update.html) · [上游隔离测试示例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/isolation/specs/deadlock-simple.spec) · [回到关单选型](../../docs/scenarios/order-unpaid-timeout.md#pg-multi-sku)

<a id="deadlock-retry"></a>

## 到期关单遇到死锁，重试前用户刚好付款怎么办？

**解决什么业务问题？** 关单服务已按 A、B 顺序归还两种商品，另一条库存写入路径却先锁 B 再取 A。若 PostgreSQL 中止关单，订单变更和已执行的 A 库存增加都要撤销。重试间隙，支付可能已经提交。连续冲突也不应让其他到期单一直等在同一页。

**建议怎么使用？** 首先让各写入方按相同顺序锁订单和库存。能等下一轮时可保留默认异常处理，回到上次安全游标重扫。若希望在本页再试一次，且关单和全部释放只涉及同一数据库事务，在[分页器](paged_close.py)显式启用 `DeadlockRetry`。它只处理数据库已明确中止的死锁事务。不要把发消息、调用支付或跨库写入放进这个重试范围。

### 接入到期扫描

沿用[多 SKU 表和事务函数](multi_schema.sql)、[候选 SQL](scan_page.sql)和[关单 SQL](multi_close.sql)。下单后预留明细不可改，订单不能重新打开。在示例同目录的扫描任务中使用专用的空闲 psycopg 连接，`autocommit=True`、READ COMMITTED、默认元组行，搜索路径只指向安装函数的可信 schema。一次遍历固定带时区的截止点。

```python
from pathlib import Path
from paged_close import Cursor, DeadlockRetry, scan_page

multi = Path(__file__).with_name("multi_close.sql").read_text()

def process_page(conn, cutoff, lock_ms, record, resume=None):
    cursor = resume if resume is not None else Cursor(cutoff)
    return scan_page(conn, cursor, page_size=100, lock_ms=lock_ms, close_sql=multi,
                     deadlock_retry=DeadlockRetry(max_retries=1, observe=record))
```

1. 每个候选调用一次 `close_one`，事务中先用订单号、`PENDING` 和原截止点做条件更新。成功才按 SKU 汇总归还，整笔提交后才记为 `closed`。直接调用 `close_one` 仍是单次尝试。
2. 收到 `40P01` 时，事务上下文先退出并回滚。确认连接空闲后才记录失败并退避。第一次等待随机 10 到 20 毫秒，再次等待区间翻倍。可选 1 到 3 次**额外**尝试，每次开新事务从条件关单开始。若付款已先提交，条件不再命中，返回 `unchanged`，库存不动。不能仅从 `unchanged` 推断已付款。
3. `record(order_id, sqlstate, failures, again)` 接收本单本次处理的死锁次数和是否计划重试。只做轻量观测，不能改用另一条路径补库存。回调可省略，回调抛错会中止本页。默认不传整个策略时，死锁仍向调用方抛出。
4. 耗尽后将订单记入 `deferred`，继续同页其他订单。保存 `page.resume` 续扫，回到头部的新一轮才能覆盖已越过的订单。监测反复延后的订单、死锁次数和最老到期时间。每轮还需独立限制总耗时，限制重试次数不会限制整页耗时。

| 信号 | 处理边界 |
| --- | --- |
| `55P03` 锁等待超时 | 原样回滚并延后，不消耗死锁重试次数。与耗尽的死锁同在 `deferred`，可用上述回调区分 |
| 预留缺行等数据异常 | 报错中止本页。先核实原预留，人工修复后重扫，不能把错误当作库存已还 |
| 提交结果未知 | 新连接回查订单和预留，不猜测提交结果，不单独重放库存加法 |
| 释放库存后收到扣款证据 | 另查[MySQL 待对账登记](../mysql-checkout-reservation/README.md#late-payment)。该例不重开旧单，未与本轮 PostgreSQL 联调 |

### 运行与业务核对

按本页顶部依赖，在仓库根运行。启动脚本先回归单 SKU 基础用例，再在独立 schema 运行[死锁、付款与翻页断言](verify_deadlock.py)。

```sh
sh labs/postgres-order-timeout-close/verify.sh --deadlock
```

[并发用例](verify_deadlock.py)先让对手锁 B，再让关单持有 A 等 B，随后对手反向请求 A。第三个连接用 `pg_blocking_pids` 分别看见两个等待方向。对手用保存点释放新取得的 A，同时保留 B，能在下一次尝试制造第二个环。测试的观测回调只在真实错误后同步执行顺序，未伪造 SQLSTATE。

| 场景 | 独立连接核对结果 |
| --- | --- |
| D1 未传策略，首次形成等待环 | 关单收到 `40P01`，D1 仍待付，A/B 为 10/20 |
| D1 启用一次额外尝试，再次遇到死锁 | 回滚后释放竞争锁，整单重试关闭。A/B 变成 12/23，重复扫描为空 |
| D2 回滚后付款提交 | 重试返回 `unchanged`，D2 为 `PAID`，A/B 仍为 12/23 |
| D3 连续两次死锁 | D3 待付且延后，B 仍锁住时同页 D4 已关闭，C 从 30 到 31。下一页 D5 关闭后 C 为 33。从头重扫才关 D3，最终 A/B/C 为 16/28/33，再扫为空 |
| D6 先等待超时，再移去一行预留重扫 | 先延后，后抛 `P0001`，无死锁重试事件。D6 仍待付，三项库存不动 |

2026-12-20，北京时间，macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。用以下关键行确认命中的是死锁分支，另单独回归无参数、`--paging` 和 `--multi`。

```text
PASS default: both wait edges observed; 40P01 propagated; D1 PENDING A=10 B=20
PASS payment between attempts: D2 PAID, retry unchanged A=12 B=23
PASS 40P01 twice: D3 deferred; D4 closed in same page; D5 next; restart closed D3 once A=16 B=28 C=33
temp_removed=True
```

为复现方向，只有隔离测试会话调整了 `deadlock_timeout`，关单方 500 毫秒，对手 5 秒。死锁用例的单次取锁上限为 6 秒，语句上限为 9 秒。业务上无法指定哪方被中止。分页器默认的 100 毫秒取锁上限可能先触发锁超时。不要为了触发重试而延长线上等待。未测真实扣款、跨库释放、生产调度和高并发容量。

[PostgreSQL 死锁与锁顺序](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-DEADLOCKS) · [完整事务重试](https://www.postgresql.org/docs/17/mvcc-serialization-failure-handling.html) · [死锁检测时机](https://www.postgresql.org/docs/17/runtime-config-locks.html) · [psycopg 事务上下文](https://www.psycopg.org/psycopg3/docs/basic/transactions.html) · [关单选型](../../docs/scenarios/order-unpaid-timeout.md#pg-deadlock)

<a id="hold-receipt"></a>
## 行数和总件数都对，超时关单为什么还会退错库存？

**解决什么业务问题？** 未付款订单实际占住 A 两件、B 三件，历史预留表却写着 A 四件、B 一件。两行五件都对，照表关单会让 A 多卖两件、B 少卖两件。缺行时直接补库存，下一次关单还可能再还一次。

**建议怎么使用？** 预留明细可信且冻结时，保留[按 SKU 合并归还](#multi-sku)即可。历史明细可能损坏，又有独立、完整、能证明实际占用的逐行凭据时，给同库关单加一道核对。代价是保存第二份证据，并在持有订单锁时多读该单的行。若手里只有商品购买清单、已经部分释放、凭据也可能损坏，或渠道有扣款疑点，停止自动补偿，先对账。

### 在哪里核对和补缺

1. 在专用可信 schema 内先装 [multi_schema.sql](multi_schema.sql)，再装 [receipt.sql](receipt.sql)。保持建表与运行连接只搜索该 schema。预留成功时按订单号、稳定行号、SKU 和实际件数写入独立的 `hold_receipt`，与可信的 `orders.expected_lines` 一起冻结。不能从待校验表反填凭据。扩展覆盖该表的所有待付转关闭操作，历史单没有凭据也会被拦，切换前清点存量并先接好复核入口。
2. 扫描仍用 [multi_close.sql](multi_close.sql) 和 [分页器](paged_close.py)。通过订单行锁竞争关单，状态更新触发逐单核对。两侧行号各自唯一，行数都等于预期，再用 `EXCEPT` 确认每条原记录都在，才能继续按 SKU 归还。所有写入都须先锁订单。禁止绕过关单函数直接改状态，触发器自身只核对明细。
3. 分页器仅把约定的 `P7501` 在事务回滚后放入 `page.review`。即使整页需要复核也要按 `page.resume` 继续。调用方按订单去重登记复核并告警，登记失败从安全游标重读。示例只返回名单，未实现持久工单。未装扩展的基础例缺行仍抛 `P0001`。锁超时仍为 `deferred`，死锁另按[整单重试策略](#deadlock-retry)处理。
4. 核准原占用完整、仍未释放且只缺行后，使用[独立修复入口](verify_receipt.py)的 `restore(conn, order_id)` 模式，将测试常量 `DUE` 换成业务截止点。专用空闲 autocommit 连接、READ COMMITTED。传给 `close_one` 的语句是 `SELECT 1 WHERE restore_and_close(%(order_id)s, %(as_of)s)`，未命中时要返回零行。订单锁后重查待付和到期，只插入缺失行，保留已有行，再走同一关单函数。修复入口遇到 `P7501` 直接抛错，整单回滚，禁止覆盖冲突或单独加库存。锁超时回滚后重新核准再试，提交结果未知先用新连接查订单、预留和库存流水。

函数按调用者权限运行，已撤销公共角色对修复函数的执行权。实际接入要分离扫描、凭据写入与人工修复权限，保护原始证据和状态迁移。示例用合成的独立明细模拟已完成预留，未验证原始扣库、证据来源、权限隔离、审批、跨库或外部支付。

### 复现与业务核对

在仓库根以非 root 用户运行。需 Python 3.12 或 3.13、pip、curl、unzip 和支持 xz 的 tar。[脚本](verify.sh)校验 PostgreSQL 发行包摘要，安装[驱动](requirements.txt)并用 [verify.py](verify.py) 启动一次性回环实例。不要启用 Python 优化模式。

```sh
sh labs/postgres-order-timeout-close/verify.sh --receipt
```

2026-12-20 北京时间，macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。[断言](verify_receipt.py)通过独立连接核对状态、逐行预留、库存和实际锁等待。两次复跑输出一致，退出码 0，关键行如下。

```text
CONTROL 2 lines / 5 units: wrong A=14 B=21 instead of 12/23; rolled back
PASS review=7, no deadlock retries, next page valid split CLOSED once A=13 B=21
PASS 6 refused repairs, including conflicting first line + missing second; no insert left
PASS timeout undid insert and release; repair vs scanner CLOSED once A=15 B=24
PASS timeout then payment won retry, future order untouched A=15 B=24
PASS wrong SKU committed while waiting: review late-edit, neighbor CLOSED A=15 B=25
temp_removed=True
```

对照在安装触发器前运行，强制回滚到 A/B 为 10/20。七单分别为错量、多行、缺行、错量兼缺行、无凭据、凭据缺行和行号错配。下一页正常拆行单归还 3/1。七单中只有纯缺行单可补，第一次等 B 超时后仍缺第二行，再次修复与扫描竞争只归还 2/3。另一笔缺行单第一次修复同样超时，重试时等到了付款提交，此后再次扫描也不补不还。还差一微秒到期的订单保持待付。最后一组在等锁时把 B 改成 A，错单仍待付，同页正常单归还 B 一件。

[锁后重查](https://www.postgresql.org/docs/17/transaction-iso.html) · [逐条语句的可见性](https://www.postgresql.org/docs/17/xfunc-volatility.html) · [集合差](https://www.postgresql.org/docs/17/queries-union.html) · [上游 EXCEPT 示例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/union.sql) · [自定义错误码](https://www.postgresql.org/docs/17/plpgsql-errors-and-messages.html)

<a id="prior-release"></a>
## 订单仍待付，仓库已归还一件，到期还能整单恢复库存吗？

先暂停该单自动关单。原始凭据只能证明最初占用了多少。若同库另有部分释放路径，在[占用凭据方案](#hold-receipt)上登记已释放记录。只要有一笔已提交，整单转复核，不用原件数或推算的差额更新库存。能保证只在整单关闭时释放的系统，可保留原来的整单方案。

1. 新建隔离库按上节安装 [multi_schema.sql](multi_schema.sql) 和 [receipt.sql](receipt.sql)。历史库先停受影响的扫描与修复，核对并补齐历史释放凭据后再启用。空表无法发现未登记的归还，证据不全的订单应单独冻结。
2. 所有释放入口在 READ COMMITTED 下先锁定仍待付的订单行，未命中就退出。按稳定释放号写 prior_release 并在同一事务更新库存，失败整笔回滚。重放先查释放号并核对原内容，不重复加库存。表只记录已释放事实，释放资格和可退数量由上游核准，禁止随意删改记录。
3. 关单触发器拿到订单锁后检查释放记录。发现记录抛 P7501，扫描器回滚本单并加入 review，继续处理邻单。补缺调用也要回滚。复核按订单号查 prior_release、hold_receipt 和实际库存流水，确认剩余占用与付款状态后再走审批。[付款入口也核对提前归还](#payment-release)。未实现人工裁决或差额释放。

在仓库根用上节依赖运行 [竞争测试](verify_receipt.py)：

```sh
sh labs/postgres-order-timeout-close/verify.sh --receipt
sh labs/postgres-order-timeout-close/verify.sh --multi
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。新 schema 初始 A/B 为 10/20。独立连接确认关单已等锁，先提交 A 一件，正常邻单再还 2/3。异常单仍待付，删去其第二行后补缺也被回滚。另一单的提前释放回滚，随后关单仅归还一次。

```text
PASS prior A=1 committed while waiting: early review, normal CLOSED A=13 B=23
PASS prior release: repair rolled back, rescan review, unchanged A=13 B=23
PASS prior release rolled back: undo CLOSED once A=15 B=26
```

仅验同库单实例，未接仓储或支付系统。[读已提交](https://www.postgresql.org/docs/17/transaction-iso.html) · [触发器](https://www.postgresql.org/docs/17/plpgsql-trigger.html) · [函数快照](https://www.postgresql.org/docs/17/xfunc-volatility.html)

<a id="payment-release"></a>
## 提前退库存后付款回调到达怎么办？

**解决什么业务问题？** 原关单保护只拦截 CLOSED。对照测试先归还 A 一件，再按待付状态更新，仍得到 PAID。希望两条路径在同一订单上串行，无论哪方等待，都依据已提交的结果重新决定。

**建议怎么使用？** 仅适用于同库、READ COMMITTED、稳定订单号和完整释放登记。按顺序在空的受信 schema 加载 [多行表](multi_schema.sql) 与 [凭据及触发器](receipt.sql)。在验签、核对交易和持久接收付款事件后，调用 [pay](verify_receipt.py) 所示的独立事务。

- 提前归还方先锁待付订单，再在同一事务写 prior_release 和增加可售量。付款先提交时，等待方重新检查待付条件，跳过已付款订单。
- 释放先提交时，付款触发器抛 P7501。回滚后返回 review，重复回调仍复核，关单也不能整单回补。释放事务回滚时允许付款。付款分支只检查已登记的释放，不证明原预留完整，也不能发现绕过登记的出库。
- 实际接入需在失败事务外保留渠道交易号和复核任务。核对渠道实收、库存流水和剩余占用，再决定补足库存履约或退款。不要盲目重试扣款。单独调用 pay 只返回复核结果。下节增加[本地持久记录](#payment-decision)，未实现外部工单、查单、补货或退款。

在仓库根运行，沿用本页隔离实例脚本和固定依赖。第二条回归原多 SKU 方案。

```sh
sh labs/postgres-order-timeout-close/verify.sh --receipt
sh labs/postgres-order-timeout-close/verify.sh --multi
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。接续前一节 A/B 为 15/26 的状态，用独立连接观察阻塞后才结束持锁事务。两次运行第一条命令的末段均为：

```text
PASS prior release committed: payment twice and close review, PENDING A=16 B=26
PASS prior release rolled back: PAID once, close unchanged A=16 B=26
PASS payment first: late release skipped, PAID A=16 B=26
```

核对 orders.status、prior_release.order_id 和 inventory.available。三笔新订单中只有第一笔留下释放记录，A 只增加 1，B 不变。未测跨库和真实渠道。参考 [PostgreSQL 读已提交](https://www.postgresql.org/docs/17/transaction-iso.html)与 [触发器函数](https://www.postgresql.org/docs/17/plpgsql-trigger.html)。

<a id="payment-decision"></a>
## 付款更新回滚，怎样留下复核记录？

**解决什么业务问题？** 部分库存已释放时，订单更新抛 P7501。需要保留实收事件，同时避免重复回调反复建立待办。

**建议怎么使用？** 在[上节](#payment-release)同一受信 schema 使用 [payment_decision 表](receipt.sql)。回调验签、核实实收金额和订单归属后，用独立空闲的 autocommit 连接调用 [record_payment](verify_receipt.py)。只处理已存在订单。使用稳定的渠道商户账户标识和原始文本交易号，保留前导零。金额用最小货币单位的正整数。

1. READ COMMITTED 外层事务先插入一条默认 review 的记录。并发同键等待后用下一条查询读已提交结果。订单、金额或币种不同则报冲突，保留原记录，调用方需保存冲突事件并告警。
2. 新交易在嵌套事务中执行 pay。命中 P7501 时只回滚到保存点，外层仍能提交 review。更新成功则订单和 paid 记录一起提交。已关单或已付款订单收到另一笔实收时另留 review，不能按订单号吞掉。
3. 外层失败则两者一起回滚，不能提前确认。提交响应未知时按原键原内容再投。返回的是首次处理决定，后续审批状态需另记。持续依赖可靠上游重投或持久收件箱，不能仅靠回调内存重试。

在测试事务提交后用独立连接查询。示例退出时自动清库，可在 [durable_review](verify_receipt.py) 中对照断言。

```sql
SELECT account, charge_id, order_id, amount_minor, currency
FROM payment_decision WHERE decision = 'review' ORDER BY account, charge_id;
```

沿用上节命令 `sh labs/postgres-order-timeout-close/verify.sh --receipt`。2026-12-30，macOS 26.5 arm64，Python 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。两次运行均得到：

```text
PASS concurrent callbacks and lost response: one review for 007, order PENDING
PASS 3 conflicts rejected, rollback then retry 008 paid once
PASS second charge 009 and closed order 010: review, stock A=16 B=26
```

复核查询应有 007、009、010 三条。008 成功后原样重送仍返回 paid。另验数字交易号拒绝、复核事务回滚后重送。用独立连接重放模拟回包丢失，未中断网络，未验真实渠道和跨库事务。参考 [INSERT 冲突处理](https://www.postgresql.org/docs/17/sql-insert.html)与 [psycopg 嵌套事务](https://github.com/psycopg/psycopg/blob/3.3.2/docs/basic/transactions.rst)。
