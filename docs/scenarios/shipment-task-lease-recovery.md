# 发货任务超时重领，避免旧 Worker 覆盖新结果

## 解决什么业务问题？

发货 Worker A 领到任务后超时，Worker B 接手；A 恢复后才报成功。系统若只凭任务 ID 或一次消息 ACK 判断完成，可能让 B 的结果被覆盖，也可能把 B 正在处理的消息提前从待确认列表移走。目标是能补领、只接受当前一轮的数据库回执，并清楚区分消息确认和真实发货。

## 建议怎么使用？

任务和回执同在 MySQL 时，优先用 **MySQL 短事务领取 + 租期和递增代数**，不必先加消息队列；已有 PostgreSQL 时复用同类方案。领取时用 `FOR UPDATE SKIP LOCKED` 找当前可领行，提交租期与代数后才做外部工作。回写不认旧票据；MySQL 和 PostgreSQL 的单库示例都在同一事务内先锁行，再用另一条 SQL 重验数据库时间和票据。若需要用 Redis 提醒 Worker，Redis 负责投递，不能代替业务数据库的代数与结果核验。

| 方案 | 适用条件与取舍 | 验证范围 |
| --- | --- | --- |
| MySQL 租约、代数与锁后重验时间 | 已有 MySQL 任务表、允许轮询；数据库保存唯一回执，不需要 Redis | [真实 MySQL 8.0.46 示例](../../labs/mysql-shipment-lease-claim/README.md)，验证等锁跨过期限、接手、回滚和同票据重放 |
| PostgreSQL 租约和代数 | 业务结果由任务表保存；需要处理超时重领和迟到回执；轮询有负载，也不保证严格公平 | [真实 PostgreSQL 例程](../../labs/postgres-shipment-lease-claim/README.md)核对跳锁、到期重领、[锁后拒绝与超时重试](#pg-lease-wait) |
| Redis Streams 接管 + 有归属的 ACK | 已有 Redis Streams 消费组；需要保护当前待确认项，不能凭旧 Worker 的普通 ACK 完成 | [真实 Redis 例程](../../labs/redis-stream-owner-ack-guard/README.md)，检查 owner 和投递次数；不保护业务数据库写入 |
| MySQL 保存任务与结果、Redis Streams 唤醒 | 已有 MySQL 台账且需要消息提醒。Redis 单独回退时既要核对旧回执，也要补扫库内积压 | [裁剪补扫](#trimmed-notification)、[空库重建](#restart-generation)及[旧 RDB 恢复](#rdb-rollback)均已联调，只写同库合成结果 |
| PostgreSQL 保存业务结果、Redis 负责投递 | Redis 作为唤醒，数据库代数与业务幂等键才是防重复写依据；要设计崩溃在提交后、ACK 前的恢复 | [真实组合联调](../../labs/redis-postgres-shipment-lease/README.md)覆盖先接管后获租约、[回写锁超时和回执插入失败](#stream-db-lock)、[进程强停与提交结果未读](#worker-exit)、[提交请求或回包断流](#commit-link) |

## 接入步骤与失败边界

1. 工作池把 [MySQL 领取和回写 SQL](../../labs/mysql-shipment-lease-claim/verify.py) 或 [PostgreSQL 领取与回写](../../labs/postgres-shipment-lease-claim/lock_wait.py) 放入对应入口。任务表保存租期，Worker 保留领取时的任务 ID 和代数。使用数据库时钟，暂时跳过被锁行不等于永久丢失；后续轮询再查。
2. 写回执时带上自己领取获得的代数。返回零行时重新判断任务是否被接管或过期，不覆盖当前状态；外部承运商请求仍要独立业务幂等，不能依靠数据库回执回滚已经执行的调用。
3. 如由 Redis Streams 接管消息，在当前业务结果已入库后才用 [确认脚本](../../labs/redis-stream-owner-ack-guard/ack.lua) 核对当前 owner 和投递次数再 ACK。普通 XACK 不校验调用方归属。数据库已提交但 ACK 丢失时，由现任消费者核对数据库回执再 ACK，不重新发货。不要将 Redis 投递次数当业务库的全局栅栏；删除或同名复用等情形另做验证。

外部承运商已调用但结果未知时，不依赖本地租约推断对方没下单；按[原引用查单](carrier-create-unknown.md)处理，避免换号重复创建。这一规则与本页租约/ACK 实验是不同验证范围。

## 最小验证

```sh
# MySQL 8.0：Linux x86_64 非 root / Python 3，需 pip、curl、dpkg-deb
sh labs/mysql-shipment-lease-claim/verify.sh

# PostgreSQL 单库，macOS arm64 或 Linux x86_64，非 root，Python 3、pip、curl、unzip、tar（支持 xz）
sh labs/postgres-shipment-lease-claim/verify.sh

# Redis 与 PostgreSQL 同任务联调，macOS arm64 或 Linux x86_64，另需 C 编译器和 make
sh labs/redis-postgres-shipment-lease/verify.sh
# 另验发货 Worker 在提交前后被强停
sh labs/redis-postgres-shipment-lease/verify.sh --worker-exit

# Redis 旧快照与 MySQL 最新任务，macOS arm64 或 Linux x86_64
sh labs/redis-mysql-shipment-trim-recovery/verify.sh --rdb

# 使用 Redis 7.4.12 的可执行文件，脚本仅启动隔离回环实例
python3 -B labs/redis-stream-owner-ack-guard/verify.py /path/to/redis-server /path/to/redis-cli
```

**2026-12-09 MySQL**：托管 Debian 13 x86_64，CPython 3.12.16、PyMySQL 1.1.2 与 MySQL 8.0.46，真实同库事务。旧完成先等锁、后过期，锁后重验拒绝；直接在一次 UPDATE 读语句开始时间的对照命中一行并回滚。B 以代数 2 完成，独立连接只得到一条合成回执；不含真实承运商和 Redis。

**2026-12-08 自有云分别复跑：**PostgreSQL 17.8 / psycopg 3.3.2：锁住 000021 时先领 000022；到期前不能重领，到期后代数 1→2；旧代和重复回执 0 行。Redis 7.4.12：旧普通 ACK 清掉待确认项而原消息仍在；带 owner 和次数校验后旧回执为 0，新接手 Worker 的正确 ACK 为 1、重复为 0。同日 [组合实验](../../labs/redis-postgres-shipment-lease/README.md)另验先接管再获租约、回滚后无法确认、提交后不 ACK 的重投恢复。未验证真实发货、故障转移、跨库事务或外部恰好一次。剩余缺口见 [待办](backlog.md)，发布证据见 [维护记录](../maintenance-log.md)。

[PostgreSQL SELECT 行锁](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE) · [Redis XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [Redis XACK](https://redis.io/docs/latest/commands/xack/)

<a id="pg-lease-wait"></a>

## PostgreSQL 发货回执等锁时过期，还没有人重领能算成功吗？

不能只看代数没变。拿到行锁后租期也要有效。在 [lock_wait.py](../../labs/postgres-shipment-lease-claim/lock_wait.py) 里用 `CLAIM_CURRENT` 领取并提交，将原任务号和代数交给 `complete`。它用专用空闲连接在一个事务内锁住任务，再单独执行带 `clock_timestamp()` 的条件更新。单条 UPDATE 可能在等锁前就读了时钟，`now()` 又固定在事务起点。

- 返回空时先查状态。过期的旧 Worker 停止回写，由下一轮领取新代。若承运商可能已接单，先[查原单](carrier-create-unknown.md)。
- 锁超时 `55P03` 要先回滚，确认回滚后可用原票据有限重试。重试仍要锁后重验。提交结果未知先查库，不据此重新交运。

[运行脚本](../../labs/postgres-shipment-lease-claim/verify.sh) · [2026-12-14 单库实测与关键输出](../../labs/postgres-shipment-lease-claim/README.md#pg-lease-wait)覆盖 PostgreSQL 17.8 真实锁等待、过期拒绝、重领与超时恢复。Redis 组合下的处理见[等锁时保留待确认项](#stream-db-lock)。

<a id="stream-db-lock"></a>

## Redis 接管后，PostgreSQL 回写等锁或失败，能 ACK 吗？

先用独立连接查已提交的 DONE 和同代回执。查不到就保留待确认项。Redis 的接管只改变消息归属，不能提前换掉数据库租约。已用 PostgreSQL 轮询且无需消息唤醒时，沿用[单库方案](#pg-lease-wait)即可。

- 在 [run_lab.py](../../labs/redis-postgres-shipment-lease/run_lab.py) 用 `claim_current` 只领消息指定的任务。忙行跳过后还要复查。用 `write_current` 先锁后重验，任务和唯一回执一起提交。旧代或过期停止回写。
- 锁超时 55P03 回滚后，原租期仍有效可有限重试。约束失败 23514 先改正输入。提交结果不明先查库。若已提交但漏 ACK，接手方核实结果后用[当前投递的归属校验](../../labs/redis-stream-owner-ack-guard/ack.lua)确认，不重做发货。
- [运行脚本](../../labs/redis-postgres-shipment-lease/verify.sh) · [2026-12-14 联调输出](../../labs/redis-postgres-shipment-lease/README.md#stream-db-lock)。Redis 7.4.12 与 PostgreSQL 17.8 实测等锁跨期、超时和插入失败均保留待确认项，恢复后只一条 12 件回执。省略 ACK 后再接管，旧消费者确认 0、现任 1、重复 0。未验证实际掉电、主从切换或真实承运商。

<a id="worker-exit"></a>

## 发货 Worker 被强停，没收到 PostgreSQL 提交结果，要重新登记吗？

**解决什么业务问题？** 同一条 Redis 消息在提交前、提交结果未读、提交成功但尚未 ACK 三种情况下都可能留在待确认列表。接手者需要判断这批货究竟记过没有。

**建议怎么使用？** 先按消息携带的原任务号查 PostgreSQL 主库，核对 DONE、同代唯一回执和可信清单的件数。三者相符就复用原结果。若只需数据库轮询，选[单库租约](#pg-lease-wait)可省去 Redis 消息接管。若承运商是否已接单也不明，应先[按原业务引用查单](carrier-create-unknown.md)，本地记录无法证明外部未执行。

1. 接管 Redis 消息后，把当前投递和两个独立的自动提交连接交给 [recover](../../labs/redis-postgres-shipment-lease/worker_exit.py)。查不到已提交结果时，用 [claim_current](../../labs/redis-postgres-shipment-lease/run_lab.py) 只尝试领取原任务。行忙或原租约未到期时保留消息，稍后重查。
2. 领到新代数后才在事务中锁行、重验租期并写本地结果。提交结果不明就重新查库。回执件数冲突暂不确认，核查原清单。核对通过后用[归属校验脚本](../../labs/redis-stream-owner-ack-guard/ack.lua)确认当前消息、消费者和投递次数。旧消费者与重复确认均返回 0。
3. 从仓库根执行 `sh labs/redis-postgres-shipment-lease/verify.sh --worker-exit`。见[脚本](../../labs/redis-postgres-shipment-lease/verify.sh)、[依赖、各断点和核对输出](../../labs/redis-postgres-shipment-lease/README.md#worker-exit)。2026-12-15 在 macOS arm64、Redis 7.4.12、PostgreSQL 17.8、psycopg 3.3.2 上真实强停三个独立 Worker。提交前停止的任务在到期后由第 2 代完成。已提交但未读结果和已收到结果的两组均复用第 1 代。另有一个正常对照。换消息号重投后仍共 4 张回执、48 件，待确认 0。

只验证 Worker 进程终止时两个服务进程仍运行的场景。未读结果组由独立连接确认提交已生效，未验证网络丢包、数据库执行提交过程中断、主从切换、整机掉电或真实交运。

<a id="commit-link"></a>

## 发货提交断线，怎样分辨没写入和只丢回包？

**解决什么业务问题？** Worker 等不到 PostgreSQL 的 COMMIT 回包，Redis 消息仍在待确认列表。需要避免接手时少登或多登一批货。

**建议怎么使用？** 已有 Redis Streams 和 PostgreSQL 时，消息接管只决定谁来核对。断开有疑问的连接，按原任务号在主库复查结果，复用[强停恢复的 recover](../../labs/redis-postgres-shipment-lease/worker_exit.py)。只有单库轮询需求可选[数据库租约](#pg-lease-wait)。若不确定的是承运商是否接单，改查[外部原单](carrier-create-unknown.md)。

- 上行提交请求被挡住时，原事务断开回滚。原租期内不确认，拿到新代数后才登记并复查。
- 下行回包被挡住时，若 DONE、同代回执与原清单相符，只确认当前投递。件数冲突、查询失败或记录不一致时保留消息，核查后再试。不能把查询失败当成没有回执。
- 从仓库根执行 `sh labs/redis-postgres-shipment-lease/verify.sh --commit-link`。见[双向对照代码](../../labs/redis-postgres-shipment-lease/commit_link.py)和[依赖、命令与实测输出](../../labs/redis-postgres-shipment-lease/README.md#commit-link)。2026-12-17 在 macOS arm64 用 Redis 7.4.12、PostgreSQL 17.8、psycopg 3.3.2 和 Toxiproxy 2.13.0 验证回环 TCP 单向断流。上行阻断后第 2 代完成，下行阻断复用第 1 代，共 2 张回执、24 件，待确认 0。未验证随机丢包、提交中数据库崩溃、双库切主或真实交运。

<a id="trimmed-notification"></a>

## Stream 消息被裁掉后，为什么 pending 为 0 仍有未发货任务？

[Redis 7.4.12＋MySQL 8.0.46 联调](../../labs/redis-mysql-shipment-trim-recovery/README.md)：两条待确认正文被裁剪，`XAUTOCLAIM` 清走两个悬空 ID，却没有接管到任何正文。以 MySQL 任务状态为准，补发到期 READY 的原任务号，包括从未成功写入 Redis 的任务；跳过已完成、执行中和未到期。重复补发只重复提醒，不重复库内结果。

`sh labs/redis-mysql-shipment-trim-recovery/verify.sh` 实测 101 和 103 补做、已完成的 102 不重做、104/105 不提前做。这里的“做”是同库合成业务结果，不是承运商真实发货；已进入 RUNNING 的过期任务仍按上面的租约方案处理。

[补扫、幂等和确认代码](../../labs/redis-mysql-shipment-trim-recovery/verify_trim.py)。

<a id="restart-generation"></a>

## Redis 重启丢 Stream，旧 ACK 会不会确认新任务？

MySQL 继续当唯一业务台账。若确认旧 Stream 要重建，先协调发布和消费，再给新 Stream 分配库内递增代数。消费者 ACK 时使用收到消息时的旧 Stream key，不按当前代数重写。已经发到新 Stream 的提醒需要补读时，消费组从 `0-0` 建组；`$` 会从尾部开始。补扫按原任务号，已提交只重放，RUNNING 仍走租约接管。

[重启恢复教程](../../labs/redis-mysql-shipment-trim-recovery/README.md#restart-generation) · [可运行代码](../../labs/redis-mysql-shipment-trim-recovery/verify_restart.py)。真实 Redis 7.4.12 + MySQL 8.0.46 联调，显式复号对照证明同名重建会误确认，按代隔离不误确认。验证的是关闭持久化的隔离进程重启和同库本地结果，不是线上主从切换或承运商联调。

<a id="rdb-rollback"></a>

## 从旧 RDB 恢复后，发货提醒又出现了一条、又少了一条，怎么处理？

**先确认 MySQL 任务和回执仍是最新的。** Redis 快照可能同时撤销一次 ACK 和一次新投递。原消费组还在时，接管恢复出来的待确认项，同时从 MySQL 查到期未完成任务。即使 `XPENDING` 为 0 也要查库。

| 恢复后的观测 | 接入点和处理 |
| --- | --- |
| 旧提醒复现，库内已是 DONE | 消费端按原任务号锁行，核对唯一回执和件数。相符只重放结果，提交后校验本次归属再 ACK。回执缺失或件数不符则停止确认、保留待核查 |
| 快照后的提醒丢失，库内仍是到期 READY | 在独立补扫任务中按原任务号重新提醒。允许重复投递，写入和完成在同一事务内提交。RUNNING 走租约接管，未到期的继续等待 |
| 消费组或整个 Stream 已经没了 | 走[换代重建与从头读组](#restart-generation)。只有正文被裁掉则查[裁剪补扫](#trimmed-notification) |

以上假定旧进程已隔离，回执是同库本地效果。若 MySQL 也回退，先对账，暂停自动执行。真实交运结果不明时走[按原引用查承运商](carrier-create-unknown.md)。只需轮询、无需低延迟唤醒时，优先使用上面的 MySQL 单库租约，省去消费组与快照恢复。

从仓库根执行 `sh labs/redis-mysql-shipment-trim-recovery/verify.sh --rdb`。2026-12-15 在 macOS arm64、CPython 3.13.7、Redis 7.4.12、MySQL 8.0.46 和 PyMySQL 1.1.2 上联调。两次加载相同 RDB，独立连接核实 101 和 102 仍各一件。见[恢复步骤与输出](../../labs/redis-mysql-shipment-trim-recovery/README.md#rdb-rollback)、[真实快照和接管](../../labs/redis-mysql-shipment-trim-recovery/verify_rdb.py)及[锁行核对与补扫](../../labs/redis-mysql-shipment-trim-recovery/verify_trim.py)。

<a id="claim-cursor"></a>

## XAUTOCLAIM 暂时空批，不等于接管完毕

Redis 扫描前段可以只碰到还没到期的待确认项。即使正文为空，只要返回非 `0-0` 的下一游标，就沿它继续；每次预算耗尽时记住游标，下次接着查。回到 `0-0` 只结束当前趟，稍后从头复查。已确认正文被裁剪才走缺失补扫；消息归属还是不等于数据库租约。

[Redis＋MySQL 游标实测、命令和核对](../../labs/redis-mysql-shipment-trim-recovery/README.md#claim-cursor) · [例程](../../labs/redis-mysql-shipment-trim-recovery/verify_cursor.py)：第一批空却要继续，后两项是一条新做和一条已提交重放；较早一项后来到时可在下一趟接管，未到阈值的一律不动。

<a id="mysql-lease-renew"></a>

## MySQL 的发货心跳等锁跨过租期，还能续租吗？

不能。即便还没有接手者，拿到行锁后的数据库时刻已过期，就要拒绝旧票据。续租使用同一 Worker 和代数，先锁任务，再单独取 MySQL 当前时间；有效期只能延长，不能缩短。已换代、已完成或已过期都不让旧 Worker 复活，需按正常任务接手流程重新领票据。

[接入步骤及实测](../../labs/mysql-shipment-lease-claim/README.md#mysql-lease-renew) · [可运行验证](../../labs/mysql-shipment-lease-claim/verify.py)。`sh labs/mysql-shipment-lease-claim/verify.sh --renew`：有效续租后超过原截止仍不能被接手；真实等待跨期则不续，B 用代数 2 写唯一回执。单条 UPDATE 用等待前时刻则错误更新一行，已回滚。只是 MySQL 和合成回执，未运行定时心跳或外部发货。

<a id="aof-pel-restart"></a>

## AOF 重启带回 Redis 待确认项，为什么仍要扫 MySQL？

恢复的待确认不是业务进度；对账时一条可能已做、另一条还未做。接管后按原号查 MySQL，已做只确认，未做等本地事务提交再确认。此后仍按 MySQL 到期 READY 补扫从未入队的任务。若没有低延迟需求，直接用 MySQL 租约轮询更简单；若恢复的是旧快照，走[旧 RDB 分支](#rdb-rollback)。

[运行与 AOF 配置](../../labs/redis-mysql-shipment-trim-recovery/README.md#aof-pel-restart) · [运行入口](../../labs/redis-mysql-shipment-trim-recovery/verify.sh) · [强停与待确认实测](../../labs/redis-mysql-shipment-trim-recovery/verify_aof.py) · [本地结果](../../labs/redis-mysql-shipment-trim-recovery/verify_trim.py)。实际 Redis 进程强停及同目录恢复，未验停电、主从或真实发货。

<a id="due-retry"></a>

## 第一单缺资料要稍后重试，别拖住后面的单

在 MySQL 持久化尝试次数、原因及下次到期时间，提交后才确认 Redis 的本次唤醒。重复提醒只读原退避状态。补扫直接找已到期任务再取小批，不先取最老未完单再决定能不能跑。达到上限后等待人工，保持故障证据，不把坏单标成发货成功。无需实时唤醒时可用 MySQL 单库模式；外部承运结果未知则按原编号查单，不能直接重提。

[接入与实测命令](../../labs/redis-mysql-shipment-trim-recovery/README.md#due-retry) · [真实 Redis/MySQL 对照](../../labs/redis-mysql-shipment-trim-recovery/verify_retry_due.py)。2026-12-16，101 退避，0 秒 102 仍完成，60 秒 101 二试失败转人工，120 秒 103 没有提醒也可由 MySQL 补扫完成。真实重领和事务回滚，逻辑时间模拟，无承运联调。

<a id="retire-consumer"></a>

## 发货 Worker 下线，能不能先删掉 Redis 消费者？

**解决什么问题？** 直接 `XGROUP DELCONSUMER` 会清掉这个消费者的待确认记录。消息正文虽然仍可查，但正常拉取和超时接管不再发回旧消息，导致待确认归零、业务账仍漏一笔。

**建议怎么使用？** 先停旧 Worker 并防止它以原身份继续写；替换实例接管遗留待确认项，核对旧身份已无待确认再移除。处理每条消息仍须先查或提交持久回执，再确认。已经误删时用源任务与已提交回执兜底，不把重置全组位点当常规恢复。

[接入、运行和两组对照](../../labs/redis-stream-consumer-retirement/README.md) · [Redis + SQLite 实测](../../labs/redis-stream-consumer-retirement/verify.py)。先删漏记 B，lag/pending 双零但累计只有 40 件；先接管再删，A 不重复加、B 补齐，总量 60 件。未接真实仓库或集群。
