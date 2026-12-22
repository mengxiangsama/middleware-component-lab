# PostgreSQL 发货回执：并发重发不能在同一条 SQL 里回查

**解决什么问题？** 仓库提交 3 包，客户端因回包不确定用原请求号重试。第一笔还未提交时，第二笔的唯一键检查会等待。第一笔提交后，第二笔的 `ON CONFLICT DO NOTHING RETURNING` 不写也不返回；若在同一条 CTE 中回查，也可能仍看不到首次写入。空结果并不代表没有受理。

**怎么用？** 已在 PostgreSQL 的服务，用 `READ COMMITTED` 短事务及 `UNIQUE(shop,request_ref)`。PostgreSQL 执行冲突等待和唯一约束，应用按租户、原请求号和原业务内容判断重放；回执行按业务约定保留且不可变。

1. 先用 `INSERT … ON CONFLICT (shop,request_ref) DO NOTHING RETURNING id,parcel_count`。有结果才是本事务新增。如果还要落包裹明细或待发记录，在第一次写入的同一事务补齐，再提交；本示例只写登记回执。
2. 无结果时在**同一事务下一条 SQL** 按完整键查询原回执。匹配包数则返回原 ID；相同请求号内容不同则拒绝，不更新旧值。下一条仍无记录时查保留策略、删除或范围错误，不能当作成功。不要用无意义的 UPDATE 强行返回旧行。
3. 提交成功才返回；提交状态不明时重试用原请求号。更高隔离级别不保证下一条 SQL 获得新快照；若收到 `40001`，回滚并限次重试整个事务。本实验未执行高隔离版本。

```sh
sh labs/postgres-shipment-receipt-snapshot/verify.sh
```

依赖 Linux x86_64 非 root、Python 3、curl、unzip、tar/xz 及网络。脚本使用校验过的 PostgreSQL 17.8 二进制和 psycopg 3.3.2，启动独立回环数据库。[建表、应用入口和并发测试](verify.py) · [PostgreSQL READ COMMITTED](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED) · [INSERT](https://www.postgresql.org/docs/17/sql-insert.html) · [官方源码](https://github.com/postgres/postgres/tree/REL_17_8)。

2026-12-23，托管 Debian 13 x86_64、CPython 3.12.16。第三连接确认第二个写者确实被第一个阻塞。首次提交后，同 SQL 的回执为空而下一条查询读到旧 ID；正确入口在真实竞争中返回原 ID，改包数被拒。首次回滚时，等待者成为真实写入者，只有一个新回执。未接承运商、MQ、MySQL 或生产数据库；不覆盖回执过期删除和高并发性能。
