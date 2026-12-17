# PostgreSQL 订单到期关单与库存释放

## 解决什么业务问题？

商城的未付款订单保留库存 30 分钟。扫描器可能看见旧状态，付款确认也可能恰好在扫描后提交；扫描器重跑时还可能再次选中同一个 ID。目标是已经付款的订单不关，未到期不关，同一关单成功只归还一次预留库存。

## 建议怎么使用？

1. 下单时写进明确的 `expires_at`（带时区），并记录已经预留的 SKU 和件数。给待支付订单建立 `(expires_at, id)` 的条件索引，扫描器按 [scan.sql](scan.sql) 取最早 100 个到期候选 ID。这个查询只读首页，不负责决定最后状态。遇到整页阻塞，用[按时间和订单号翻页](#shared-stock-page)。
2. 对每个订单执行 [close.sql](close.sql)：在 PostgreSQL 的 READ COMMITTED 下用同一个条件更新核对 ID、PENDING 和到期时间；同一事务只对 UPDATE RETURNING 真正输出的行释放库存。另有支付确认的条件更新与之竞争。只在事务提交后对外宣告成功；影响零行表示本轮没有关单，不能照样释放库存。
3. 示例每笔一个 SKU、订单库存同一 PostgreSQL。生产有多商品时需先汇总同一 SKU、设计推荐的锁顺序与完整事务；库存跨库或有外部消息时，不能照搬本地事务承诺。来自支付渠道的扣款与退款需走权威查询、对账和补偿流程；本例没有模拟渠道的真实扣款和退款。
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
