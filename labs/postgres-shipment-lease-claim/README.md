# PostgreSQL 发货任务重领与过期回执

**解决什么业务问题？** 发货 Worker 拿到任务后失联，另一个 Worker 要能接手。就算还没人接手，旧回执在租期内发出、拿到行锁时已过期，也不能把任务改成完成。

**建议怎么使用？** 如果以同一个 PostgreSQL 库里的任务状态为准，领取时记下任务 ID 和代数，提交后再开始工作。回写时用同一短事务先锁行，再发一条 SQL 用数据库实时时钟重验资格。只想保护消息确认或承运商已经接单时，另查[方案比较](../../docs/scenarios/shipment-task-lease-recovery.md)。

## 接到哪里

1. 用 [verify.py 的 SCHEMA](verify.py) 建隔离任务表。工作池在独立短事务里执行 [lock_wait.py 的 CLAIM_CURRENT](lock_wait.py)。候选按优先级和 ID 排序，`SKIP LOCKED` 暂时跳过占用行。语句开始时已到期的任务可重领，更新时增加 `epoch` 并签发一分钟租期。事务提交后才分派 `(id, epoch)`。一次没领到仍要周期性重查。
2. 完成入口把专用空闲连接和原票据传给 `complete(conn, ticket)`。它在一个事务内先按 ID、代数和 RUNNING 状态执行 `SELECT ... FOR UPDATE`，再执行 `FINISH_CURRENT`。后者重验票据和 `lease_until > clock_timestamp()`，相等也拒绝。不要把两句拆到不同事务。函数拒绝已在事务中的连接，返回票据时本地提交已成功。
3. 返回 `None` 时先查任务状态和代数。已完成按事实处理，过期或已换代停止旧工作，不抢写。设置 [lock_timeout](https://www.postgresql.org/docs/17/runtime-config-client.html#GUC-LOCK-TIMEOUT) 后，行锁等待超限会抛出 [55P03](https://www.postgresql.org/docs/17/errcodes-appendix.html)，由事务上下文回滚。确认回滚后可在剩余预算内用原票据有限重试，每次重新验租期。提交结果不明时应先用独立连接核查，不能据此重发货。

若还需插入唯一回执，使用 [Redis Streams 联调路径](../redis-postgres-shipment-lease/README.md#stream-db-lock)。由调用方开启事务，调用 `finish_in_transaction` 后在同一事务写回执，避免提前提交 DONE。

<a id="pg-lease-wait"></a>

## 只换成数据库时钟为什么还会出错？

`now()` 固定在事务起点。即使用会变化的 `clock_timestamp()`，单条 UPDATE 也可能先筛出符合条件的行，随后才等行锁。实验让持锁方只锁行、到期后回滚，行版本没变。需要把时间判断放在**取得行锁之后的另一条语句**。这里保证的是锁后校验时有效，不能保证提交或物流请求返回时租期仍有效。

| 任务 | 回写路径 | 独立连接核对 |
| --- | --- | --- |
| 000031 | 预先从数据库取时间传给旧 SQL | 到期后仍命中 1 行，实验主动回滚 |
| 000032 | 单条 UPDATE 直接比较 `clock_timestamp()` | 仍命中 1 行，主动回滚 |
| 000033 | 先锁行，再用第二条 SQL 取当前时间 | 过期拒绝，保留 RUNNING/1 |
| 000034 | 有效期内等锁超过测试用的 150 ms | 收到 55P03，仍为 RUNNING/1。解锁后原代完成一次 |

前三项分别写入 1.2 秒的合成租约。观察连接检查 `pg_blocking_pids`，要求到期前和到期后都看见同一持锁者，才释放锁。每次都核对仍为 RUNNING/1，再由新 Worker 领到第 2 代。旧代失败、新代完成、重复回写无效，最终 DONE/2 且租期清空。没有观测到真实等待时测试失败。

## 运行与证据

非 root，macOS arm64 或 Linux x86_64，Python 3（含 pip）、curl、unzip、tar（支持 xz）。脚本按架构下载 [Zonky 打包的 PostgreSQL](https://github.com/zonkyio/embedded-postgres-binaries)，校验 SHA-256，将 [psycopg 二进制依赖](../postgres-shipment-check-not-valid/requirements.txt) 安装到临时目录。复用[隔离启动器](../postgres-shipment-check-not-valid/verify.py)，只监听本机回环，独立数据目录，退出后清理。

从仓库根运行，要求退出码 0，并在输出中逐项核对以下内容。

```sh
sh labs/postgres-shipment-lease-claim/verify.sh
```

```text
PASS prefetched blocked across expiry; matched=1; rolled back; takeover=000031/2 DONE
PASS inline blocked across expiry; matched=1; rolled back; takeover=000032/2 DONE
PASS locked blocked across expiry; matched=0; rejected; takeover=000033/2 DONE
PASS stale=0 current=1 duplicate=0 for all three tasks
PASS lock timeout=55P03; rolled back to IDLE; retry=000034/1 DONE; replay=0
PASS active caller transaction refused and untouched
```

**2026-12-14** 在 macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、PostgreSQL 17.8 默认 READ COMMITTED 下用四个独立连接实测。两次从头运行通过，第二次特意传入无效的 PGHOSTADDR、PGPORT 和 PGSERVICE，仍只访问隔离实例。还验证了拒绝接管外层事务时调用方自己的写入仍可见、对其他连接不可见，由调用方自行回滚。只写任务状态，未验证续租、主从切换、吞吐、公平性、Redis 组合或真实承运商调用。外部结果未知应[按原引用查单](../../docs/scenarios/carrier-create-unknown.md)。

**2026-12-08** 的 Debian 13 x86_64 / PostgreSQL 17.8 / psycopg 3.3.2 记录覆盖固定时间边界。锁住 000021 时先领 000022，回滚后 000021 可领，到期同一时刻允许换代，最后输出 `final: 000021=DONE/2; 000022=DONE/1`。本次 Mac 也复跑通过。[verify.py](verify.py) 中的 `CLAIM` 和 `COMPLETE` 接收指定时间，留作边界对照及历史实验使用，接入请用上面的当前时间路径。本轮未复跑 Linux。

[时间函数](https://www.postgresql.org/docs/17/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT) · [行锁](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS) · [READ COMMITTED](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED) · [阻塞进程](https://www.postgresql.org/docs/17/functions-info.html) · [上游并发用例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/isolation/specs/skip-locked.spec) · [psycopg 事务](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
