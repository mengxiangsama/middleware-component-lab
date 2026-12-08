# PostgreSQL 订单到期关单与库存释放

## 解决什么业务问题？

商城的未付款订单保留库存 30 分钟。扫描器可能看见旧状态，付款确认也可能恰好在扫描后提交；扫描器重跑时还可能再次选中同一个 ID。目标是已经付款的订单不关，未到期不关，同一关单成功只归还一次预留库存。

## 建议怎么使用？

1. 下单时写进明确的 `expires_at`（带时区），并记录已经预留的 SKU 和件数。给待支付订单建立 `(expires_at, id)` 的条件索引，扫描器按 [scan.sql](scan.sql) 有界取到期候选 ID。这个查询不负责决定最后状态。
2. 对每个订单执行 [close.sql](close.sql)：在 PostgreSQL 的 READ COMMITTED 下用同一个条件更新核对 ID、PENDING 和到期时间；同一事务只对 UPDATE RETURNING 真正输出的行释放库存。另有支付确认的条件更新与之竞争。只在事务提交后对外宣告成功；影响零行表示本轮没有关单，不能照样释放库存。
3. 示例每笔一个 SKU、订单库存同一 PostgreSQL。生产有多商品时需先汇总同一 SKU、设计推荐的锁顺序与完整事务；库存跨库或有外部消息时，不能照搬本地事务承诺。来自支付渠道的扣款与退款需走权威查询、对账和补偿流程；本例没有模拟渠道的真实扣款和退款。
4. 运行验证需要 Linux x86_64 非 root、Python 3.12、pip、curl、unzip、tar。脚本下载固定摘要的 PostgreSQL 17.8 发行包和 psycopg 3.3.2，只在独立回环实例运行。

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
