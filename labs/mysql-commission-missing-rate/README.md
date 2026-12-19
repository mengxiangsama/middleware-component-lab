# MySQL 佣金计提：费率查不到，不能沿用上一笔

## 这个组件在项目中解决什么问题

同一条 MySQL 连接先处理商家 A，批准费率 2%。接着处理商家 B，费率尚未配置。用 `SELECT bps INTO @rate` 查询 B 时，MySQL 只发 1329 警告，`@rate` 仍是 A 的 200 基点，导致 B 的 ¥100 误记 ¥2 待结算。目标是 B 不计提，商家 C **明确配置 0%** 时则留一条可核对的零决定。

## 怎么使用

1. 准备 MySQL 8.0 / InnoDB。费率查询用可信付款所属商家及业务需要的规则版本。此例费率表按商家唯一、`bps NOT NULL`，付款金额用分；实际按支付时点匹配费率见[佣金规则归属](../../docs/scenarios/commission-settlement-replay.md)。不要用上一笔结果作为缺失费率的回退。
2. 在计提事务内先按付款业务键查不可变决定。历史回放返回原决定，不重新取当前费率；付款号相同但参数改动应冲突。首次处理用**普通结果集**查询 `SELECT bps FROM rates WHERE merchant = ?`，确认恰好一行：零行走待配置/对账，明确 0 基点才写零决定。主键拦重复；多 Worker 写入复用[有锁与判重的结算方案](../mysql-commission-settlement/README.md)，本例只是单写者。
3. 正佣金把批准费率、金额、决定和待结算记录在同一个事务内提交。真实待配置状态可由业务在事务失败后独立保存，不伪造成功回执。若旧 SQL 必须使用变量，`SET @rate = (SELECT bps FROM rates WHERE merchant = ...)` 查无行会得到 NULL，仍须显式拒绝 NULL；不要使用 `COALESCE(@rate,0)`。

最小调用（实际参数用驱动绑定）：

```sql
SELECT bps FROM rates WHERE merchant = 'B';
-- 0 行：不计提。1 行且 bps=0：记录明确的零决定。
```

## 怎么核对结果

非 root Linux x86_64，准备 Python 3、pip、curl、dpkg-deb 和下载网络。从仓库根运行；脚本用固定包启动临时回环 MySQL，测试结束关停并删除测试数据。

```sh
sh labs/mysql-commission-missing-rate/verify.sh
```

Debian 13 x86_64 / MySQL 8.0.46 / Python 3.12.16 / PyMySQL 1.1.2。对照同一物理连接、另开读连接：

- 旧 `SELECT INTO` 路径：B 查不到后警告 1329，仍得到 200 基点并误记 200 分；标量赋值对同一缺失返回 NULL。
- 新路径：A 只产生一笔 200 分待结算，随后即使费率改成 500 基点，原号重投仍返回旧决定；改金额重投拒绝。B 无成功回执或待结算，C 保留显式零决定但无金额流水。

未接真实支付、连接池、已有账本或多写者；未验证按历史生效区间选规则和生产补偿。

[MySQL SELECT INTO 官方说明](https://dev.mysql.com/doc/refman/8.0/en/select-into.html) · [MySQL 标量子查询](https://dev.mysql.com/doc/refman/8.0/en/scalar-subqueries.html) · [MySQL 8.0 上游测试目录](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/mysql-test/t)
