# SQLite：整批发货登记不要用 INSERT OR IGNORE 判断重试

## 这个组件在项目中解决什么问题

仓库把两票包裹暂存到本地 SQLite，业务约定一批要么全入，要么全部退回。其中一票件数为 0。若为了重试而改用 `INSERT OR IGNORE`，合法的一票会提交，坏票悄悄消失，服务没收到异常却只登记了一半。预期是：坏批次零写入，修好提交两票，原请求重投不新增。

## 怎么使用

1. SQLite ≥3.37（示例用 STRICT），Python 3 自带 sqlite3。按[表结构](schema.sql)分别约束「账户＋稳定行请求号」和「账户＋包裹号」。入口解析为明确的文本 ID 和整数件数；不拿行号或全局包裹号代替业务请求号，不依赖 SQLite 的类型转换做输入验证。
2. 在专用空闲连接开启一个事务，以 `INSERT … ON CONFLICT(account, request_id) DO NOTHING` 只处理目标唯一键。若未插入，同一事务读取原包裹号与件数，内容完全一致才算重投。同号内容变更要失败；包裹被其他请求占用和 CHECK 等约束错误不能当作重投。
3. 业务返回的新增数在提交成功后才有效。任一坏行回滚本次全部新增，保留之前已提交的原记录。示例依赖 Python 默认事务管理，不能直接嵌进另外一个已打开的事务；对调用超时、忙锁和已有连接另设计重试。若业务允许跳过个别坏行则用[保存点](../sqlite-shipment-savepoint/README.md)并记录拒绝原因，不套用全进全退规则。

```sh
python3 -B labs/sqlite-shipment-targeted-replay/verify.py -v
PYTHONOPTIMIZE=1 python3 -B labs/sqlite-shipment-targeted-replay/verify.py -v
```

**2026-12-20 实测**：Debian 13 x86_64 / Python 3.12.16 / SQLite 3.55.0。常规与优化模式各 2 项通过。错误 IGNORE 无异常但只留 1 票。新路径用实际文件库及第二读连接核对：坏批 0、修好 2、同内容重投新增 0；改件数或不同请求抢同包裹均导致本批回滚。另一个账户能独立使用相同号。未测试 HTTP 文件解析、并发抢锁、提交断线、承运商交接或 MySQL。

参考：[SQLite ON CONFLICT 处理](https://sqlite.org/lang_conflict.html) · [SQLite 目标 UPSERT](https://sqlite.org/lang_upsert.html) · [官方 UPSERT 测试](https://github.com/sqlite/sqlite/blob/master/test/upsert1.test)。
