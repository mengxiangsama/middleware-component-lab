# PostgreSQL advisory lock：定时报表用事务锁，别把锁遗留给连接

## 解决什么问题，怎么使用

两个仓库日报 Worker 可能同时处理同一天、同一个仓。希望同仓互斥，另一个仓继续运行，也不能因连接池复用而把锁留给后续请求。使用 PostgreSQL `pg_try_advisory_xact_lock(日码, 仓号)` 做短事务内互斥，再用日报业务键拒绝顺序重复写入。

准备 Linux x86_64（非 root）、Python 3.12、pip、curl、unzip、tar/xz 及 SHA-1 校验工具。在仓库根目录运行：

```sh
sh labs/postgres-advisory-report-scope/verify.sh
```

脚本使用 Zonky 17.8.0 的测试分发启动真实 PostgreSQL 17.8，绑定本机 TCP 回环，驱动为 Psycopg 3.3.2。实验将套接字目录禁用以明确走 TCP；库和日志只在临时目录，不需要 Docker。

## 在哪里接入

1. 为所有 Worker 约定相同的稳定业务键与应用命名空间。此次用两个整数示范 `(20261205, 42)`。正准备写结果时，在同一连接的事务中调用 `SELECT pg_try_advisory_xact_lock(?, ?)`（按驱动使用参数绑定）。返回 false 表示这次没拿到，不执行二次写。换仓号不冲突。
2. 锁和实际写日结应在同一事务，锁随提交或回滚释放。先拿锁再核对或写业务结果。示例约束 `PRIMARY KEY(day, warehouse)`，即使后来的任务又拿到锁，也不会重复插入同一结果。不能只用锁替代幂等或版本校验。
3. 对比 `pg_try_advisory_lock` 的会话锁：提交不是释放，需要显式解锁或关闭真正的连接。不把连接池「归还连接」当作关闭；若系统用了 PgBouncer 或其他代理，按实际池化模式另测。不要把远程调用或不可控工作放到持锁短事务里。

## 如何核对

- A 获得东仓锁时，B 不能抢同仓，但能拿另一个仓的锁。独立查询看不到 A 未提交的行。
- A 提交后，B 可拿到同仓的事务锁；再次插入由唯一业务键拒绝，最终仅有 A 的行。
- 单独获得会话锁后，即使 A 提交，B 仍拿不到同键事务锁；A 真实关闭连接后 B 可取到。

仅验证本机 PostgreSQL 的锁、JDBC 之外的 Psycopg 连接及数据库状态，不测试实际连接池／代理、真实日结、HA 或 PostgreSQL 集群。测试实例采用隔离的合成数据，此鉴权配置不能用于生产。

[PostgreSQL 17 advisory locks](https://www.postgresql.org/docs/17/explicit-locking.html#ADVISORY-LOCKS) · [锁函数](https://www.postgresql.org/docs/17/functions-admin.html#FUNCTIONS-ADVISORY-LOCKS) · [Zonky 测试发行包](https://github.com/zonkyio/embedded-postgres-binaries)
