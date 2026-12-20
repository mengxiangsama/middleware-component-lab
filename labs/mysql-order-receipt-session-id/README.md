# MySQL 下单重试：按原请求查单，不用连接上的上一次自增号

**解决什么问题？** 同一个数据库连接先替顾客 A 建单，后来处理顾客 B 的重试。B 已有订单，`INSERT IGNORE` 插入 0 行，这时再读 `LAST_INSERT_ID()` 仍可能拿到 A 的订单号。结果是返回错单，不只是自增号中间跳号。预期是只返回 B 原有的编号；同一请求号改价要拒绝。

**怎么使用？** 新单可在确认本语句确实插入后取其生成键。重复请求在 MySQL 按「登录会员＋原请求键」查原单，核对已保存的请求内容，不拿连接的自增号当业务回执。示例在同一个 InnoDB 事务内做限定唯一约束的插入或原地不变更新，再锁读原键；提交成功才答复。

1. 将 [schema.sql](schema.sql) 等价迁到 MySQL 8.0：主键由服务器自增，唯一业务键是 `(member_id, request_key)`，请求键是区分字节的稳定标识。会员来自登录态，不信客户端传入的会员号。
2. 服务收到下单或重试请求后，使用 [submit](check.py) 中的参数化写入和键查找。示例只核对金额；真实项目还需核对订单明细、币种等不可变业务入参。回执未查到或内容不同都不应返回成功编号。
3. 示例表没有更新触发器，且写入不能撞其它业务唯一键。真实表若还有别的约束或 UPDATE 触发器，不应盲用这个空更新；可让独立请求回执表承担争用和重试。不要靠空更新的 affected rows 判断是否要扣库存或发消息；真下单的订单、扣库及外发意图仍按各自业务事务保存。请求回执核对本身不等于业务副作用已幂等。
4. 若第一次提交后断线，重新接主库按原键核对，而不是换号建单。[提交结果未知与扣库存方案](../../docs/scenarios/checkout-stock-reservation.md)是独立实验。

Linux x86_64 非 root，Python 3/pip、curl、dpkg-deb、sha256sum。从仓库根运行：

```bash
sh labs/mysql-order-receipt-session-id/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-order-receipt-session-id/verify.sh
```

2026-12-20，在真实 MySQL 8.0.46 / InnoDB 和 PyMySQL 的两条回环连接上运行。复用连接先插 A，B 由另一连接提交。复用连接重试 B，反例插入 0 行却读出 A 的编号；按业务键查回 B，B 同键改价被拒，同一文本请求键在 A 名下则是独立订单。最终核对三笔原始金额和归属。本轮用连接复用模拟，不含 Hikari/JDBC、并发争锁、库存扣减、支付、生产回执或故障注入。

参考：[MySQL 8.0 LAST_INSERT_ID()](https://dev.mysql.com/doc/refman/8.0/en/information-functions.html#function_last-insert-id) · [INSERT … ON DUPLICATE KEY UPDATE](https://dev.mysql.com/doc/refman/8.0/en/insert-on-duplicate.html) · [MySQL Server 实现](https://github.com/mysql/mysql-server/blob/8.0/sql/item_func.cc)。
