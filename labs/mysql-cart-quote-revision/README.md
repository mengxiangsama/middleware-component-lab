# MySQL：购物车从 1 件改成 3 件，旧报价还能提交吗？

**解决什么业务问题？** 一个窗口看着 1 件、¥10 的结算页，另一个窗口把数量改到 3 件。提交旧页面时既不能悄悄变成扣 3 件、付 ¥30，也不能误用过期的 1 件订单。

**建议怎么使用？** 如果按钮含义是“按当前购物车确认下单”，服务端给报价绑定购物车版本。改数量与提交都先锁同一条购物车根行。没受理的旧报价要重新确认；已经受理只是响应丢失的同键重试，优先返回旧订单数量和金额。

1. 在购物车 MySQL 上增加 `revision`，购物车增删、改数量及勾选等影响报价的写操作都走同一个根行锁并更新版本。例程简化为一条商品行，只实测改数量。
2. 服务端生成报价，绑定买家、购物车版本和参与结算的明细价格；客户端提交报价 ID、请求键，不自行传权威金额。下单事务锁根行，先查同买家和同键已受理订单并对比报价 ID，未受理才校验报价归属与版本；校验成功后在同一事务扣库存、写订单。例程额外约束一个报价不能换键再次成交。
3. 返回“旧报价”时不要自动下单，重新报价给客户确认；发生重试且已经提交，返回原单。数据库写路径要统一锁顺序；未采用该锁的购物车写入口会绕过这道保护。

```sh
sh labs/mysql-cart-quote-revision/verify.sh
```

需要 Linux x86_64、非 root 用户、Python 3/pip、curl、dpkg-deb、SHA 校验工具。[最小表结构](schema.sql)和[事务及断言](verify_quote.py)在真实隔离的 MySQL 8.0.46/InnoDB 回环 TCP/TLS 上运行，下载的临时依赖退出即清理。

| 并发顺序 | 实测结果 |
| --- | --- |
| 改 3 件先锁住，旧 1 件提交真实等待 | 改动提交后旧单失效，库存 10 不变、订单 0；新确认报价才扣 3 件，¥30 |
| 提交 1 件先锁住，改 3 件真实等待 | 已受理旧单仍为 1 件 ¥10；改数量后同键返回同订单，复用该键配另一报价被拒绝 |
| 两个买家核对 | 两单共 ¥40，库存余 6；同一个未过时的报价换键不能再成交，不能用别人的报价 |

2026-12-10，托管 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2；通过 `performance_schema.data_lock_waits` 观察两种先后，非依赖固定延时。本例不含 Redis 购物车、界面对话、券/促销/商品调价、多商品、真实支付或网络断线。本库的[提交断线](../mysql-checkout-reservation/README.md#commit-gap)有独立的 Java 证据，不等同于本例的网络联调。

另一种产品规则是“下单独立快照，后续编辑购物车不影响它”。可考虑独立报价的有效期、重新核库存、规则变更和幂等，但不要复用本例的“购物车变动一律使报价失效”规则。该替代未在本例实测。报价等锁后的截止校验见[下节](#quote-deadline-locks)。

参考：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [MySQL 8.0.46 源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。

<a id="quote-deadline-locks"></a>

## 报价等购物车或库存锁，拿到锁时过期了怎么办？

**解决什么问题？** 买家在报价到期前点下单，但购物车或 SKU 库存正在被另一事务修改。等锁期间报价过期。新订单应被拒绝，已受理订单若只是返回丢失，仍要能查回原结果。

**怎么使用？** 若产品定义是“拿到业务所需的锁后、开始扣库存前还有效”，在报价表增加 `expires_utc DATETIME(6)`，签发时用数据库 UTC 时间。提交时先锁购物车并查同买家同键原订单；没有原订单再核对报价归属、版本和是否已使用。按固定顺序锁 SKU 后，**再用一条独立 SQL** 取当前时间。MySQL 的 `UTC_TIMESTAMP(6)` 在一条语句内使用该语句开始时的时间；写进可能等待的锁定读里，拿到的是等锁前的时间。

```sql
SELECT available FROM inventory WHERE sku = 1 FOR UPDATE;
SELECT UTC_TIMESTAMP(6) < ?; -- ? 是服务器读取的报价截止时间
```

到期（含刚好等于截止）返回 `quote_expired`，不扣库存、不落订单，让买家重新确认；同键已受理则返回原单，不复查报价期限，也不用锁 SKU。锁顺序必须与其他库存入口一致。本例检查的是扣减前的受理时刻，不保证 COMMIT 在截止前；若产品要的是通道支付期限或提交时刻，不能套用这条规则。

```sh
sh labs/mysql-cart-quote-revision/verify.sh
```

[同库事务和真实等待断言](verify_quote.py)用 MySQL 8.0.46 的 `performance_schema.data_lock_waits` 观察两个独立连接：报价未到期时已在等购物车或库存，观察到数据库截止后释放锁，两个新请求均拒绝，库存仍 5、累计订单仍 3。一个已受理的报价到期后即使库存仍锁着也能查回原订单。新确认才扣 1 件，库存变 4。一次下单只演示一件 SKU；未验证多 SKU 锁序、促销调价、支付或实际网络断线。

参考 [MySQL 日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
