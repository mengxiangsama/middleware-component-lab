# SQLite 承运商回执：复合外键不替你检查半空身份

## 这个组件在项目中解决什么问题

快递下单没收到完整结果，Worker 只拿到运单号 `000042`，不知道是哪个承运账号。如果数据库只用「账号＋运单号」复合外键，账号为 NULL 时，SQLite 可以接受这条半空引用，`foreign_key_check` 也不会报错。业务要继续保留 UNKNOWN 等查原单，仅在完整账号和运单匹配后才可标记 CREATED。

## 怎么使用

1. Python 3.11+ 自带 SQLite。在每条实际写入连接上、事务外启用 `PRAGMA foreign_keys=ON` 并复查。用[建表 SQL](schema.sql) 将权威运单表的账号和运单号设为非空复合主键，意图表保留已绑定的预期账号。
2. 意图处于 UNKNOWN 时，正式回执的两列都为空；收到不完整响应可单独留原文供核查，但不写成已建单。业务核查后用一条更新写入 CREATED、账号和运单号。CHECK 明确三者的组合、要求账号与原意图一致，再由外键查完整组合是否存在。
3. 即使账号和运单都存在，业务仍须验证外部回执的请求引用、渠道、意图和签收语义。本例不把外键当回执真实性证明。同账号下写错到另一个已经存在的运单号不靠此约束识别。旧库除了跑 `foreign_key_check`，另查状态和半空键；核对真实回执，不补猜测的账号。

```sql
SELECT id FROM legacy
WHERE state = 'CREATED' AND (account IS NULL OR waybill IS NULL);
```

## 怎么核对结果

```sh
python3 -B labs/sqlite-carrier-composite-reference/check.py
```

Debian 13、Python 3.12.16、SQLite 3.55.0 使用真实临时文件和独立读连接。旧表存下半空引用，外键核对仍为空；状态字段审计查到旧行。新约束拒绝账号/运单任一缺失、两值全空却声称 CREATED、账号 B 和不存在的 A 运单。正确 A/`000042` 提交后才从 UNKNOWN 切到 CREATED，保留前导零。

未接真实承运商、JetStream、数据库迁移或多写者，仅验证单机写入约束与提交可见性。

[SQLite 复合外键](https://www.sqlite.org/foreignkeys.html#fk_composite) · [SQLite CHECK](https://www.sqlite.org/lang_createtable.html#ckconst) · [SQLite 官方外键测试](https://github.com/sqlite/sqlite/blob/version-3.55.0/test/fkey2.test)
