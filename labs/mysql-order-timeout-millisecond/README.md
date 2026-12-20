# MySQL：剩 1 毫秒的订单仍没到期，不用整数秒决定关单

## 这个组件在项目中解决什么问题

未支付商城订单在 05:00:00.500 到期。扫描在 05:00:00.499 执行，`TIMESTAMPDIFF(SECOND, pay_deadline, checked_at) >= 0` 把负 1 毫秒截成 0，导致未到期订单提前关闭。期望是到期前不改、恰到截止可关、已付和其他店不关。

## 怎么使用

1. 使用 MySQL 8.0/InnoDB，各入口统一以 UTC 的 `DATETIME(3)` 存截止。真实任务取可信时钟的同精度值（例如数据库 `UTC_TIMESTAMP(3)`），不要从客户端倒计时取时间。此例已提供精确毫秒，不用 CAST 来悄悄压缩更高精度；如果系统约定微秒，保持字段和参数同样的微秒精度。
2. 扫描时按租户、未付状态及 `pay_deadline <= :cutoff` 找候选，按 `pay_deadline, order_id` 稳定排序；可配合索引 `(tenant,state,pay_deadline,order_id)`。SQL 直接比较时间，不要先换算为整数秒。到期等于截止时可关闭是本例合同；若业务定义严格晚于，则用对应不等式。
3. 消费者或补扫写入时仍要重新用当前可信时刻检查，不能把扫描返回当作已关单。按键锁定后，按完整数据库规则重查付款、原状态、时间及库存归还。此处 [close.sql](close.sql) 只演示单订单条件，真实并发和库存归还参照[同库关单事务](../mysql-order-timeout/README.md)，不要把这条状态 UPDATE 单独用作生产关单。

```sh
sh labs/mysql-order-timeout-millisecond/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-order-timeout-millisecond/verify.sh
```

运行依赖 Linux x86_64（非 root）、Python 3 / pip、curl、dpkg-deb，脚本仅启动隔离的 MySQL。

**2026-12-20 实测**：Debian 13 x86_64、Python 3.12.16、MySQL 8.0.46、PyMySQL 1.1.2，两次通过。提前 1 毫秒与提前 500 毫秒做整数秒差均为 0，错误更新写入后回滚。正确读侧只选到期的两单，写侧到期前 0 行、到期时 1 行、原号重扫 0；已付款及另一店同号保持原状态。不验行锁竞争、支付接口、库存事务、生产时钟同步或调度延迟。

参考：[MySQL TIMESTAMPDIFF、UTC_TIMESTAMP](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_timestampdiff) · [MySQL 8.0.46 时间差实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_timefunc.cc)。
