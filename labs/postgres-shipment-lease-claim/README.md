# PostgreSQL：领取发货任务时跳过锁，补领后拒绝旧回执

**解决什么问题：**多个仓库工作者从一个待办表领取发货任务。优先任务被另一事务占用时，空闲工作者可先领取下一条。已领取任务超时可重领，但旧工作者随后回报成功，不能把新一轮工作提前标为完成。

**怎么使用：**领取用一条 SQL：`WITH ... SELECT ... FOR UPDATE SKIP LOCKED` 按优先级和 ID 找候选，`UPDATE ... RETURNING` 原地写租期和递增代数 `epoch`。提交领取后才做外部处理。回写同时检查 ID、代数、运行状态和未过期租期，0 行表示该回执不可用。

1. 用 [verify.py](verify.py) 的 `SCHEMA` 建任务表。将 `CLAIM` 与 `COMPLETE` 放到工作者的领取和回执入口，分别用短事务。示例用显式测试时间复现到期边界；实际部署应以同一个数据库时钟为准，不将工作者的本地时钟作为授权依据。
2. 在非 root 的 Linux x86_64 上准备 Python 3.12、pip、curl、unzip、tar（含 xz）和 sha256sum。从仓库根目录运行 `sh labs/postgres-shipment-lease-claim/verify.sh`。它校验临时 ZIP/JAR 哈希，启动只绑定回环地址的 PostgreSQL，不使用现有数据库。
3. 核对独立观察连接：首单 `000021` 被锁时另一工作者领走 `000022`；首事务回滚后可以重领 `000021`。到期前无任务可领，到期的同一时刻能重新领取，代数从 1 变为 2。旧代回执和重复回执均返回 0 行，最后两单都完成。

Debian 13 / PostgreSQL 17.8 / psycopg 3.3.2，三个真实工作者连接加一个观察连接。只验证数据库任务状态，不保证外部发货接口恰好执行一次，不代表队列严格公平或者没有表级锁。外部副作用需独立幂等键，或使用有明确交付约束的 outbox；上线另测吞吐、索引与持续重试策略。

[PostgreSQL 锁定读（含 SKIP LOCKED）](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE) · [UPDATE RETURNING](https://www.postgresql.org/docs/17/sql-update.html) · [上游并发用例](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/isolation/specs/skip-locked.spec)
