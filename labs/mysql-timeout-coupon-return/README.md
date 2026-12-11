# MySQL 未付款关单：库存与原券一起归还

**解决什么问题？** 同一位买家用 501 号券下 A 单，未付超时，关单后又用同一张券下 B 单。如果旧关单消息重投，只按「券号 + 被占用」退券，就会把 B 正在用的券退出来，甚至被 C 再占用。

**怎么使用？** 订单、库存和会员券都在同一个 MySQL 库时，下单一起扣减可售库存、占券并保存占用代次；确定符合关单条件时，把库存、原券和订单状态在一个短事务里一起改。只允许退给这个订单的那一次占用。券已过期可以解除占用，但不能因此续期。

## 接到现有下单和关单服务

1. **下单服务**：用服务端的报价与登录身份确定具体会员券，不能用模板号代替券实例 ID。例如已有发券记录时，可用 `qmmx_coupon_history.id` 表示实例、`qmmx_coupon.id` 表示模板；本文不假定现网字段或状态值。报价仍要核对[适用行和规则版本](../../docs/scenarios/coupon-scoped-threshold.md)，不要从客户端直接接收券归属、库存数量或到期时间。
2. **下单事务**：先锁订单，再锁会员券，最后改库存。用可信时钟在拿到券锁后核对 `now < expires_at`。券从 FREE → HELD，写 `held_order` 并增加 `generation`，把实例 ID、代次、SKU 和实占数量记到订单；扣库存和置 PENDING 一起提交。示例用预置 DRAFT 表示已核对报价的一次结算，库存预留量保存在订单中，不实现多行订单。
3. **关单服务**：扫描或消息只交订单 ID，不能直接解券。事务内用主键 `SELECT … FOR UPDATE` 重读状态和截止时间。重复看到 CLOSED 直接回放「已关闭」；PAID 不关闭，支付结果未知进入对账。确定可以关单、仍是 PENDING 且到了截止时间，才做以下条件写入：
   ```sql
   UPDATE user_coupon SET state='FREE', held_order=NULL
   WHERE id=? AND member_id=? AND state='HELD'
     AND held_order=? AND generation=?;
   ```
   必须恰好改一行，再归还订单保存的库存数量并关闭订单。更新 0 行说明原占用不匹配，整体回滚并交对账，不强制解券。整条链路保留原 `expires_at`，新的预约仍检查时间。
4. **其他写路径**：支付确认、退款和人工处理也要遵循订单→券→库存的锁顺序和状态迁移。支付确认应竞争同一订单锁，不能直接覆盖已关单；已经支付后的退券应另定规则，不走本例。线上碰到数据库死锁或暂时失败时，从同一个订单 ID 重跑整笔事务，不能让某个 SQL 单独重试。这一轮没验证支付确认争锁或死锁重试。

同库事务不需要增加 MQ。若已经有延时消息，可作为到期唤醒，同时由扫描补漏，两条都调用同一入口；现有 [JetStream/RocketMQ 示例](../../docs/scenarios/order-unpaid-timeout.md)没有与本退券示例联调。优惠券跨服务或跨库时不能套这段同库 SQL，应另做有稳定操作号、所有权校验和对账的持久化补偿；库内暂无这一组合的实测。渠道状态未明，不能把「本地仍待付」当作没扣钱，先走[支付对账](../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)。

## 最小运行

Linux x86_64、普通用户、Python 3 + pip、curl、dpkg-deb、sha256sum，允许 loopback 与官方下载。无需 Docker/JDK/已有库或账号。脚本复用仓库的临时实例启动脚本：按固定 SHA-256 校验 MySQL 官方 Debian 包和 libaio，隔离安装 PyMySQL，临时数据目录、随机端口、TLS；不改共享依赖缓存。

```sh
sh labs/mysql-timeout-coupon-return/verify.sh
```

[建表](schema.sql) · [占券和关单代码](lifecycle.py) · [实际数据库断言](verify_lifecycle.py)

| 核对场景 | 观察到的业务结果 |
| --- | --- |
| A 占券、未到期/到期关单、B 同时下单 | 初始可售 10，A 占 1 后 9，149 不关；150 解券和归还 1；B 等 501 的主键行锁再占券、扣 3，最终可售 7、A CLOSED、B PENDING、501 HELD/B/第 2 次。关单未提交时另一连接仍读到 9 和 A/第 1 次。 |
| 错误写法与 A 的重试 | 只按券号和状态会错放 B（测试事务已回滚）；真正的 A 重试读取已关闭，不改 B 的券或库存。同模板的 502 不受影响，其他买家不能用它。 |
| 关单最后一步后注入异常 | C 三处改动都回滚，仍 PENDING / HELD / 可售 5；重试才到 CLOSED / FREE / 可售 7。缺库存时下单扣券也回滚。 |
| 到期、付款与数据错误 | 退券后仍保留截止值；FREE 券在恰好 200 与过期后均不得新占。已付和状态未知均不退券、不还库存；模拟代次污染时，库存和订单保持不变。 |

**验证范围：** 2026-12-11，北京时间 22:00 轮，在 OpenAI 托管隔离 Linux（Debian 13 x86_64，Python 3.12.16）、真实 MySQL Community 8.0.46/InnoDB、PyMySQL 1.1.2、REPEATABLE READ 和 TLS 回环运行。用 `performance_schema.data_lock_waits` 核对 B 是等 A 持有的券主键记录锁，而不是按休眠推测并发。时点、已付/未知状态、异常为合成输入；不是实际支付、调度或消息联调。未验证生产券规则、Java 框架、已付后退款、多 SKU、跨库或负载。

官方资料：[MySQL 8.0 锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 按语句加锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html) · [8.0.46 官方 InnoDB 锁测试源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/innodb-lock.test)。
