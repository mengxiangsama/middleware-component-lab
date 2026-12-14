# MySQL 发货任务租约：过期可重领，旧 Worker 的回执不能覆盖

**解决什么业务问题？** A 领取发货任务后卡住，B 需要接手。A 可能在到期前就发出回执，但 SQL 一直在等锁，到真正写入时已过期。只看任务 ID，甚至直接在一条会等锁的 SQL 里比较租期，都可能让过期 Worker 写入。

**建议怎么使用？** 用 MySQL 8.0 InnoDB 保存任务和本地业务回执。短事务领取时跳过已锁行、写租期与递增领取代数；先提交再做耗时工作。回写先拿到任务行锁，再发一条新的 SQL 以数据库时间重验租期、Worker 和代数，状态与回执同事务提交。该机制不阻止过期 Worker 在外部调用承运商。

## 最小接入

1. 用[表结构](schema.sql)建立任务和本地回执：`next_claim_at` 对 READY 是可领取时间、对 RUNNING 是租约截止、对 DONE 为 NULL。任务以 `(next_claim_at,id)` 定位候选，回执以任务 ID 约束只留一条。用数据库 UTC 时间和 `DATETIME(6)`；本例 Worker 使用 `READ COMMITTED`。
2. **领取入口**开启短事务。按到期时间和 ID 查第一条 `FOR UPDATE SKIP LOCKED`，在同一连接更新当前 Worker、下次可领时间与 `epoch = epoch+1`；提交后才把 `id+worker+epoch` 交给执行者。空结果可能只是当时被锁；短暂退避后再扫，不把它当成任务永久丢失。
3. **结果入口**在短事务中先按 ID `SELECT ... FOR UPDATE`。锁到后由应用在同一连接发送**第二条独立语句**，按 ID、Worker、代数、RUNNING 和 `next_claim_at > UTC_TIMESTAMP(6)` 条件更新；更新 1 行才插入本地回执。MySQL 的 `UTC_TIMESTAMP()` 是语句开始时间，直接在等待行锁的 UPDATE 中用它，对比的可能是等待之前的时间。不要把逻辑包进单个 CALL 后假定每段 `NOW()` 都重新计时；本例用同一事务里的客户端两个语句。
4. 已提交后的同票据、同内容重试查回存储结果，不再写；同票据异内容冲突；过期/旧票据不写回执。租期是允许进入本地完成写入的时间窗，并非外部任务完成的证明。生产接入还要确认 Worker 身份、不复用已完成 ID、为高频失败设重试次数和告警，并保持领取与回执都不在持锁时调用外部接口。

领取和回执 SQL 及调用在 [verify.py](verify.py) 的 `claim()` 和 `finish()`，Java 项目可在两个独立事务入口用现有 JDBC/MyBatis 执行相应语句。没有对接真实承运方；外部结果不明应走[原引用查单](../../docs/scenarios/carrier-create-unknown.md)，不能只凭租期换单号。

## 运行与业务验收

Linux x86_64、非 root、Python 3/pip、curl、dpkg-deb。脚本下载固定 MySQL 和 PyMySQL，创建独立 TCP/TLS 回环实例，无需 Docker、Redis 或线上账号。

```sh
sh labs/mysql-shipment-lease-claim/verify.sh
```

| 实验 | 核对结果 |
| --- | --- |
| 101 的领取未提交，另一个 Worker 继续找任务 | 跳过 101 并完成 102，101 回滚后可领 |
| 旧回执等待行锁，开始等待时仍有效，放锁时已过期 | 通过 MySQL 观察到真实行锁等待；安全路径拒绝 101 的旧回执 |
| 101 到期，由 B 接手 | 代数由 1 到 2；旧 A 无法写入；B 的首次注入失败整笔回滚，随后只落一条 B 的回执；同内容重试返回旧结果，异内容冲突 |
| 对照 201：去掉前置锁定读，直接在 UPDATE 中比较时间 | SQL 在租约有效时发出、到期后才执行更新，仍命中 1 行；对照事务回滚 |

2026-12-09，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。用真实数据库时钟和多个连接；假回执不代表真实发货。未验 Java/Spring 事务、故障切换、限流、实际调度吞吐、承运商或 Redis ACK。

官方资料：[MySQL 锁定读与 SKIP LOCKED 示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [UTC_TIMESTAMP 求值时机](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [MySQL Server 8.0.46](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。

<a id="mysql-lease-renew"></a>

## 长任务的心跳等锁到过期，不能把旧租约续回来

**解决什么？** 任务还没结束，Worker 在到期前发送续租，但更新等锁到过期。如果仍用旧的时间判断，即使没有人重领，旧 Worker 也可能把已经失效的租约续回来，阻止后续接手。

**怎么用？** 在原 Worker 和原代数范围内续租。先按任务 ID 锁行，再用第二条 SQL 取 MySQL UTC 时间。只接受仍 RUNNING、票据一致且尚未到期的请求；新截止不得缩短当前截止，续租不改代数。过期或票据已旧，都不能换个新时间重试来恢复旧所有权。若仍要执行任务，走正常接手并领取新代数。

- [最小代码](verify.py)的 `renew()` 使用已有 InnoDB 表、`READ COMMITTED` 与同一连接。先 `SELECT ... FOR UPDATE`，然后取 `UTC_TIMESTAMP(6)` 和从该时间起算的候选截止；更新后立刻提交。SQL 不持锁等网络。30 秒是实验中的单次上限，不是生产建议；续租周期、最大累计时间、进度门槛、停机策略需要按业务另定。这里判的是取得锁后是否准许续租，不是严格的提交时刻保证。
- 事件入口使用可信 Worker 身份，原票据中带 task ID 和代数。失败时区别 `UNCHANGED`（当前截止更晚）、`EXPIRED`（已失效，无变更）与 `STALE`（完成或换了票据）。提交结果未知按原任务号和票据查主库，不换代自动重试。真实外部发货仍需业务幂等和查原引用。

```sh
sh labs/mysql-shipment-lease-claim/verify.sh --renew
```

2026-12-14，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。观察独立连接中的实际锁等待：

| 对照 | 结果 |
| --- | --- |
| 有效续租并申请一个更短截止 | 保留延长后的截止，代数仍是 1；超过原截止后 B 不能领取，A 能完成 |
| 续租在锁上等待跨过截止 | 在尚无人领时就返回 EXPIRED，不更新行；B 随后领代数 2，A 再续或回写均被拒绝，只落 B 的一条回执 |
| 一条 UPDATE 用等待前的 UTC_TIMESTAMP | 到期后仍更新 1 行，证明只比较语句时间会续回旧租约；测试回滚该对照，B 仍可接手 |

未验证真实调度器、周期心跳、自适应时长、跨库/故障转移、Redis、承运商、应用事务或真的发货。参见 [MySQL 日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) 与 [行锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
