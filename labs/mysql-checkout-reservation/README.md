# Java + MySQL：两个人结算最后一件库存

**解决什么问题？** 两个用户看到同一商品还有 1 件，同时点结算；只有一个能创建持有库存的订单。若购物车中第一项已经扣减、第二项不足，前者也必须回滚；同一个结算请求因超时重发时不能再扣一次。

**怎么使用？** 服务端先取真实的选中 SKU 和数量，把同 SKU 的数量归并，按 SKU ID 升序在一个 InnoDB 事务里创建订单、条件扣减并写预留。购物车读出的余量不当作承诺。提交成功后的同买家、同请求键、同内容直接返回原订单号；同键改内容是冲突，不改原单。

## 代码怎么接

1. 用 [schema.sql](schema.sql) 的三个表确定业务边界：`purchase_order` 保存买家与请求键唯一约束，`sku_stock` 保存可售与上下架状态，`reservation` 保存每单每 SKU 实际预留。基本模式只运行待支付结算；下面的生命周期模式在同一表中继续走到期释放。
2. Java 结算服务在事务中先尝试插入订单。遇到 1062，只用相同买家和请求键对原单做锁定读，比较规范化请求摘要；相同返回原单，内容不同返回冲突。[JDBC 参考代码](StockCheckout.java)。
3. 用 [reserve.sql](reserve.sql) 做 `available >= 本次数量 AND sellable` 的条件扣减，数量必须正数，真正扣减返回 1 行才写预留；返回 0 则整个事务回滚，不产生半单。按固定 SKU 顺序更新可以减少一类冲突；生产仍需针对死锁和锁超时做完整回滚、有限重试。
4. 真实 Spring 服务可在事务入口分离有效请求、拒绝和系统错误，异常必须使事务回滚。请求摘要应包含不可变购买条件，例如 SKU、数量、报价版本和优惠规则版本；本示例只验证 SKU 和数量。不能信任客户端价格。若提交结果不确定，应复用原请求键查询或重试；若已知不足并回滚，示例不记失败结果，补货后同键可再试。支付和跨库不应依赖这个单库原子性。

## 运行和验收

非 root Linux x86_64，Java 21（有 `java` 和 `keytool`）、Python 3（含 pip）、curl、dpkg-deb 和 sha256sum。脚本下载校验 MySQL 8.0.46 与 Connector/J 8.4.0，启动独立回环 MySQL，并给客户端装入该实例的临时 CA。退出清理驱动 JAR、信任库和临时库。

```sh
sh labs/mysql-checkout-reservation/verify.sh
```

| 校验点 | 真实业务结果 |
| --- | --- |
| 两个账号的预览都看见最后 1 件 | 并行事务实际等待库存行锁。一单成功、库存归零，一单失败且不留订单与预留。 |
| 同账号同请求键并发，原库存 2 | 第二个连接实际等待唯一索引，拿到同一个订单号，最终仅扣 1 件。改数量再用同键被拒绝。 |
| SKU 301 有 4 件、SKU 302 无货 | 302 失败后 301 仍是 4、没有半张订单；302 补货后用原键重试，两项分别扣减至 2、0。 |
| 已下架 SKU 仍有 9 件；一个 SKU 被提交两行各 1 件 | 下架货不扣不建单；两条同品行归并一条 2 件预留。 |

2026-12-08 在 OpenAI Linux x86_64 / OpenJDK 21.0.13.1 / Connector/J 8.4.0 / MySQL Community 8.0.46 下真实测试，REPEATABLE READ、TCP/TLS、多连接；用 `performance_schema` 观察库存竞争和唯一索引等待。未验证实际 Spring 容器、报价支付、跨库扣减、完整业务状态机、1213/1205 重试或线上容量。原 [MySQL 未付款关单](../mysql-order-timeout/README.md) 仍是独立实验；这里另有同表生命周期模式。

官方资料：[MySQL UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [InnoDB 死锁处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-deadlocks-handling.html) · [Connector/J JDBC URL](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-jdbc-url-format.html)。


## 下单和到期还库存用同一套表

```sh
sh labs/mysql-checkout-reservation/verify.sh --lifecycle
```

1. 结算服务用可信服务器时间生成 `expires_at`，在扣库存、写订单和预留时一起保存。实验用可控整数时间输入，不需要真的等 30 分钟。
2. 在关单服务中用已创建的 `order_id` 启动短事务。条件更新只接收待支付且已到期的订单；取这笔订单实际预留，以同样的 SKU 顺序归还，写回释放标识，最后一起提交。第二次调用返回不命中。异步触发器只传 ID，不传可被改写的 SKU 数量。库存和订单跨库时不能照用此事务。
3. 已创建的请求晚到重试时保留原订单和到期时间。API 返回原 ID 时也应让调用方获取已保存的 `CLOSED` 状态，不应把回放当成重开订单或付款许可。用户真要重新购买，生成新的结算尝试 ID。

| 同表核对点 | 业务结果 |
| --- | --- |
| 两 SKU 的可用量从 10/15 开始，三笔实际订单预留交叉的 SKU | 过期单占 3/4，已付单占第一项 2，未到期单占第二项 1；可用量是 5/10。 |
| 第一项写回后注入失败 | 整个事务回滚，可用量保持 5/10，预留未释放，仍有一笔当期候选。 |
| 两次关同一单 | 另一 JDBC 连接在 InnoDB 实际等待，随后不命中；正确归还到 8/14，其他订单的预留不动。 |
| 原结算请求再次到达；下一笔到期 | 重放仍为原订单，未重新扣减或延长到期；后一个时间点只还下一笔的 1 件，最终 8/15，已付单留着 2 件。 |

2026-12-08，托管 Linux x86_64、OpenJDK 21.0.13.1、Connector/J 8.4.0、MySQL Community 8.0.46/InnoDB，真实 JDBC TCP/TLS、REPEATABLE READ，源码在 [StockCheckout.java](StockCheckout.java)。仅验证同一数据实例中的结算与关单；支付只是本地状态夹具，不验证真实支付、线上定时调度、跨库或不同订单的关单吞吐。锁顺序参考 [MySQL 官方锁说明](https://dev.mysql.com/doc/refman/8.0/en/internal-locking.html)。
