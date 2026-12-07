# PostgreSQL：两个班组同时停运，不能把最后一个月台关掉

**解决什么问题：**东、西仓各想暂停自己的发货月台。规则是至少保留一个接单月台；两个事务各自都看到两座在用月台，再更新不同的行。它们没抢同一行锁，但在 Repeatable Read 下可能都提交，最终没有可接单月台。

**怎么使用：**把读取全局规则与更新放在同一个 Serializable 事务里。捕捉 SQLSTATE `40001` 时回滚全部，从头重新读取和执行业务判断；读到只剩一个就拒绝，不仅仅重试原 UPDATE。生产要限定重试预算，并保证所有改变该规则的写入口采用一致的保护。可选择以业务锁等其他设计解决同一约束，但不要混用无保护的旧入口。

1. 准备非 root 的 Linux x86_64、Python 3.12、curl、unzip、tar（含 xz）、sha256sum、pip。从仓库根执行 `sh labs/postgres-last-dock-serializable/verify.sh`。脚本校验隔离包并启动只绑定回环的 PostgreSQL。
2. 对照两个连接均先读 2，再试着关闭不同月台。Repeatable Read 双提交、归零；Serializable 至少一个操作需要重试，在本演练恰有一个返回 40001。
3. 验证重试看见剩 1，拒绝停最后一座，观察连接核对最终仍为 1。不要在可能重试的信息读取或更新事务中直接发送不可重试的通知。

Debian 13 / PostgreSQL 17.8 / psycopg 3.3.2 的本地合成数据，真实并存事务；不含吞吐、跨库、生产调度或外部副作用验证。

[PostgreSQL 17 Serializable](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-SERIALIZABLE) · [上游隔离测试](https://github.com/postgres/postgres/tree/REL_17_STABLE/src/test/isolation/specs)
