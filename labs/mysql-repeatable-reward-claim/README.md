# MySQL 循环领奖：重试与下一次点击是两件事

**解决什么？** 累计达标多轮时，点一次只领一轮；丢了回复不能把同一次点击算成下一轮。**怎么用？** 固定点击目标和标识，锁进度后先读取原回执，再用同一事务提交该轮全部发放、进度和回执。适用前提与其他方案见[循环任务领奖](../../docs/scenarios/repeatable-reward-claim.md)。

## 事务顺序

[DDL](schema.sql) 定义三张 InnoDB 表：`progress` 主键是会员和任务实例，`grant_ledger` 每轮每类奖励唯一，`claim_receipt` 每个会员和任务实例内的操作 ID 唯一。本例第 `n` 轮门槛为 `n×10`，奖励为测试徽章 1 与积分 5；发放明细就是合成账本，不调用外部服务。

请求示例：`{"taskRunId":900,"expectedRound":1,"requestId":"click-7a"}`。服务鉴权后使用会员主键，先校验请求字段格式、实例归属和访问权限；示例只提供事务入口，没有 HTTP 鉴权层。

1. 以 READ COMMITTED 开始事务，按点查主键 `SELECT accrued,next_round ... FOR UPDATE`。相关写入口须对同一个会员和任务实例采用同一锁序。积累进度走同一行；本例只测领奖事务。
2. 查 `claim_receipt`：命中按保存的目标轮核对。同轮回原结果；不同轮拒绝复用键。这里先查原回执，因为成功后当前轮已经变化；如果先验当前轮，合法的成功重试也会被报成过期。
3. 未命中时，拒绝旧轮、超前轮和未达标请求。插入两项奖励，推进 `next_round`（不扣累计值），写成功回执，最后提交后返回。示例拒绝不记回执；生产若还有其他会改变业务含义的参数，要一并绑定原请求或内容摘要。
4. 在 Java 实现时用同一个 JDBC 连接或同一个 Spring 事务，确保异常向事务边界传播并整笔回滚。不能在两项发放之间调用外部服务；独立的库不受这里的回滚保护。

实际事务和用例见 [verify_claim.py](verify_claim.py)。重放回执是当时结果，查询接口才代表最新进度。

## 运行

macOS arm64 可用相同命令，环境和下载说明见[本机验证](#missing-points-account)。在非 root 的 Linux x86_64 上准备 Python 3、pip、curl、sha256sum、dpkg-deb。默认复用 [MySQL 准备脚本](../mysql-commission-settlement/mysql-env.sh)下载并校验 8.0.46 和 libaio，PyMySQL 固定 1.1.2；也能通过 `LAB_MYSQL_ROOT`、`LAB_LIBAIO_DIR`、`LAB_PYMYSQL_DIR` 使用对应已解包的依赖。仅启动临时回环实例，不读取业务配置。

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh
```

## 实测结果

2026-12-10，托管云 Linux x86_64（Debian 13），MySQL Community 8.0.46、PyMySQL 1.1.2、CPython 3.12.16；示例启动真实 InnoDB 回环实例，通过 SQL 核对进度、奖励明细及回执。

| 输入 | 独立连接核对的状态或结果 |
| --- | --- |
| 旧实现：第 1 轮提交后丢弃答复，用同一请求再发 | 已写第 1 和第 2 轮，四条明细、没有回执，累计与门槛为 110/30；唯一键并未冲突 |
| 新实现：同样弃掉第 1 轮答复，按原键原轮重试 | 返回原回执 110/20，仍只有第 1 轮两条明细；原键指定第 2 轮拒绝，另一个新键指定旧轮也拒绝 |
| 第 2 轮写入第一项后异常 | 回滚到第 1 轮已领取状态，第 2 轮无明细、无回执，仍 110/20 |
| 用户主动指定第 2 轮并用一个新键 | 110/30，发放账本四条；此时再重放第 1 轮仍回历史 110/20，当前进度不退回 |
| 两个不同的键并发抢同一轮；另一个未达标请求 | `performance_schema.data_lock_waits` 观察到真实等待；一个成功一个旧轮拒绝，9/10 没有写发放明细或回执 |

“丢答复”由测试代码在提交后故意丢弃返回值，不是网络故障注入。未验证 HTTP、Java/JDBC、外部真实发奖、任务周期切换、规则热改、生产迁移或负载。

官方资料：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)

<a id="voided-round"></a>

## 已作废不是没领过：原轮次不能用新请求重新发奖

**解决什么业务问题？** 原领奖表按会员、任务实例、奖励、轮次唯一，作废记录仍占原键。查询若只查「已领取」会返回空，随后再次插入仍报重复键；如果独立的积分服务已先发，领奖事务回滚也不会撤销独立发放。

**建议怎么使用？** 在领奖服务先以固定目标查询完整原身份，不加 `status=1`。先锁进度、校验历史请求号不改目标，再对具体轮次取已存在状态，作废明确返回作废、不新增奖励、不把本次请求挪到下一轮。已领取的原请求可确认是重放。以下实测选择「作废不自动补发」，不是你的奖励政策。

1. 任务、领奖和奖励同在 InnoDB 时，核对后再写领奖行、奖励账与进度，保持一个短事务；任何错误应整笔回滚，重复键不等于先前工作全部取消。现有多项奖励同时发放可继续复用上文的整体事务；本变体只聚焦每轮一项。
2. 之前已经推进到新轮并满足条件时，用户可以明确发起下一轮的新请求。如果进度仍指向已作废轮，需要产品裁定是否推进或补发，不能静默跳过。作废标记不能推断原奖励已经扣回，账实仍要另核对。
3. 外部服务需要单独持久化发放意图、原授予 ID、可查状态及消费侧幂等；授权补发/撤回应是有原因、可审计的新操作，与原记录相连。不要删旧行、把状态加入唯一键、直接翻回已领取或让客户端更换请求号来绕过唯一性。这里没有实现外部发放或补发。

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh --void
```

2026-12-12，OpenAI 托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB／回环 TLS：

| 对照 | 结果 |
| --- | --- |
| 旧逻辑只查 status=1 | 返空，插入同原键实际报 1062；另一连接事先提交的合成 5 点，主事务回滚后仍在 |
| 按原身份查所有状态 | 原作废轮用旧键或新键都返回 VOID，不写奖励；作废轮仍指向当前时不自动推进 |
| 真正可领的下一轮 | 注入失败后不留领奖和奖励，原键重试只给 5 点一次；原作废行及原发放记录保留 |

[建表、事务及断言](verify_void.py)。独立提交用同一隔离 MySQL 的两个连接模拟，不表示外部服务联调。未验证作废操作本身、作废与领取并发的状态迁移、退款/扣回、补发、生产表或实际积分。[MySQL 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="external-result-unknown"></a>

## 外部积分已经到账，但领奖接口没拿到结果

**解决什么业务问题？** 一次点击领第 1 轮的 5 分。积分服务可能已记账，领奖端却没收到响应；用户刷新后再点，不能重复加 5 分，也不能误领第 2 轮。

**建议怎么使用？** 同库继续用上文的一次事务。跨服务则先把固定轮次、发放量和唯一操作号写成可恢复的发放意图，领取接口读意图进度。发送前先把状态写为 `IN_DOUBT` 并提交；HTTP 不在数据库事务中。查原操作号，只有权威回执的会员、任务实例、轮次、积分数均与意图相符时，才在一笔本地事务内标记完成并推进轮次。查不到、回执对不上、或本地写入失败都不放开当前轮。暂不可见可有界重查；有明确查询期限，超过期限转人工核对。

| 接入位置 | 最小持久化与动作 |
| --- | --- |
| 领奖入口 | MySQL 进度及意图，按「会员＋任务实例＋固定轮次」唯一，另设操作号唯一键。仅按已鉴权会员和任务范围读取，冻结服务端奖励快照，原点击读原操作；新键不能发当前待核对轮。 |
| 发放 Worker | 以意图为单条待发表，行锁抢 `READY`，提交 `IN_DOUBT` 后才向积分服务发原操作；积分端在独立事务内写积分流水和余额，按原操作号判重。 |
| 核对 Worker | 不猜是否已发，以原操作号查权威记录，拒绝范围或金额不一致，成功时短事务锁进度后更新意图和轮次；迟到的旧回执只能确认旧轮。 |

Linux x86_64 的依赖同上，macOS arm64 另见[本机验证](#missing-points-account)。HTTP 侧用 Python 标准库，不需要 Docker 或外部账户。在仓库根目录运行以下命令。

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh --external
```

[建表、HTTP 服务与断言](verify_external.py)。命令会启动一个回环 MySQL 实例，领奖端和合成积分服务分别使用不同 schema、独立连接/事务与受限数据库账号，两端跨库读均被拒绝；通过真实回环 HTTP 发放、断开和查原号。不用通用数据库事务包住 HTTP，也没有启动外部积分生产系统。

| 验收点 | 实测业务结果 |
| --- | --- |
| 服务记账后断开，没有任何成功响应 | 余额 5、流水 1；领奖仍显示 `110/10`，原号待核对、换新号不产生新意图 |
| 查原号返回 404、错报 6 分、写了两处但在提交前回滚 | 仍是 `110/10`，已入账 5 分原样保留；只查同一个号 |
| 查到正确 5 分并提交，之后重复确认旧回执 | 只推进至 `110/20`，余额 5、流水 1 |
| 用户明确用新操作领第 2 轮 | 另记 10 分，余额 15、流水 2，显示 `110/30`；原号整条链路只有一次 POST |

**边界（2026-12-13）**：Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。合成服务明确模拟「首次查询尚不可见」和错误的回执，不代表其他供应商的 404 语义。未验证真实服务、批量 Outbox、多个 Worker 并发、分实例数据库、发请求前进程强停或授权扣回。若在发请求前就停了，这种状态也会是 `IN_DOUBT`：仍保留原号，不能盲目推进。只有供应商明确支持足够久的同号幂等，且业务允许，才考虑按明确策略同号补发；本节的丢回包用例不补发。进程强停后经授权重提见[首发前强停与并发恢复](#before-send-crash)。后续[余额异常用例](#missing-points-account)单独验证核清后按原号重提。没有权威查询结果时保留待核对，不改号重发。示例不含生产鉴权和网络加固。

参考 [MySQL InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[CPython HTTP 响应前断开测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_httplib.py)和 [Python RemoteDisconnected](https://docs.python.org/3.12/library/http.client.html#http.client.RemoteDisconnected)。

<a id="missing-points-account"></a>

## 领奖接口说成功，积分却没加，能不能重发？

**解决什么业务问题？** 会员已领两轮，余额 15 分，页面为 `110/30`。第三轮应加 15 分。若余额行缺失，按操作号写入一条流水仍可能成功，而更新余额影响零行。旧例在此情况下发放、查询均返回 200，页面跳到 `110/40`，实际没有账户收到这 15 分。

**建议怎么使用？** 先核对积分系统是否保证流水和余额一起提交。能控制积分端时，在其本地事务内锁账户、按原号查重、核对增量，成功后才让领奖端推进。只接第三方时，应依赖其明确的权威入账凭证和幂等期限。缺少这些条件就保留待核对状态，不能根据一次 404 或单条旧流水补发。奖励与进度在一个库时优先用[同库事务](#事务顺序)。

### 接入与恢复

1. 在[积分端的 wallet_credit](verify_external.py) 里按会员锁余额行，再按原操作号锁流水。已有记录必须匹配会员、任务实例、轮次与分值。新操作找不到账户返回 `ACCOUNT_MISSING`，不创建余额为零的账户，也不生成成功流水。
2. 在同一 InnoDB 事务里写流水和预期入账后余额 `balance_after`，增加余额。要求 `cursor.execute` 的更新结果为一行，且锁内回读等于原余额加应发分值。任一不符抛出异常，由事务边界回滚两项写入后再返回 `BALANCE_MISMATCH`。仅检查影响行数会漏掉实际加了 1 分却应加 15 分的情况。
3. 领奖端保留 `IN_DOUBT`，继续占住第三轮。先核实账户身份、历史余额、原操作及到账记录。示例用已保存的测试快照恢复余额 15，再从新连接读取原意图。只有已核清未到账、获得补发授权且服务保证原号幂等时，才允许按原号原内容重提。重复请求不再加分，改量冲突。原号查询确认后，同一笔领奖事务写完成状态和下一轮。这里没有自动补发或真实审批。
4. 旧流水没有可信入账凭证时，示例用 `balance_after IS NULL` 标识，发放和查询都返回 `UNVERIFIED`，不推进也不再发。该字段只对遵守上述事务约定的写入者有效。历史记录要逐笔对账，不能用当前余额回填，后续消费或再次发奖也会改变余额。示例直接造出缺凭证的旧记录，未执行存量表迁移或修复已误推进的历史轮次。

### 复现与核对

在非 root 的 macOS arm64 上准备 Python 3、pip、curl、tar 和 shasum。从仓库根运行下列命令。脚本下载[官方 MySQL 8.0.46 arm64 包](https://cdn.mysql.com/Downloads/MySQL-8.0/mysql-8.0.46-macos15-arm64.tar.gz)并核对固定 SHA-256，PyMySQL 1.1.2 安装到临时目录。也可将 `LAB_MYSQL_MAC_ROOT` 指向已解包且含 `bin/mysqld` 的该版本目录，`LAB_PYMYSQL_DIR` 指向隔离的驱动目录。无需安装系统服务。

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh --external
```

[验证入口](verify.sh)调用[测试与断言](verify_external.py)，在回环地址启动临时 MySQL 和合成积分 HTTP 服务。故障注入只操作测试库。观察上节两轮的输出后，再核对以下四项。测试用独立审计连接读取进度、意图、账户和流水，结束后移除实例。

```text
PASS missing: POST=409 GET=404, no new credit, IN_DOUBT, 110/30
PASS rollback: +0 and +1 instead of +15 rejected, balance=15, credits=2, 110/30
PASS repair: reloaded intent, same-ID retry and replay, changed amount=409, balance=30, credits=3, 110/40
PASS legacy: no balance evidence, GET=409 POST=409, balance=30, IN_DOUBT, 110/40
```

2026-12-15 在 macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 实测。旧逻辑对照在两轮成功后移除测试余额行，用第三轮的原号发放并查回，实得 200、200、流水 15 分、余额表零行、下一轮为 4。修复后用两次临时触发器分别令余额不变、少加 14 分，均回滚。预解包与从头下载两种路径通过，原有断线、错额回执、同库并发领奖及作废拦截也通过。仅验一个实例中的独立账号、库和事务。未验证真实积分服务、多 Worker 并发恢复、进程强停或扣回。此处 HTTP 状态为例程约定。

[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [UPDATE 的影响行数](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [PyMySQL 游标](https://pymysql.readthedocs.io/en/latest/modules/cursors.html) · [返回场景](../../docs/scenarios/repeatable-reward-claim.md#missing-points-account)

<a id="external-authorization-void"></a>

## 外部积分还没发出，运营撤回授权能生效吗？

**只有在发送资格还未提交时，才能在领奖库确认撤回。** 撤回和 Worker 领取锁同一原操作。撤回先提交，Worker 不许发；Worker 已把意图改成 `IN_DOUBT`，实际请求可能已发或仍会发，本地不能撤回。HTTP 查不到也不证明原请求不会到达。积分与任务同库时，优先在同一事务决定是否发放，不需要这条外部发送边界。

1. 在[原外部发放表](verify_external.py)基础上加[取消状态与回执](external-void.sql)。审批侧先核对会员、任务、轮次、授权和操作号。入参以原操作为范围，传可信决策引用，不从前端假定权限。示例只接收合成审批，不判断真实角色。
2. 调用 [cancel](cancel_external.py)。同操作、同取消决策返回原回执，同操作换决策不覆盖。撤回凭证和 `CANCELLED` 一笔提交，不推进轮次、不清理被作废的原身份；换点击号仍不能绕过。失败回滚可重试。实际业务如要重开轮次，应设计另一次明确核准，不能删掉原记录自动重领。
3. 所有首发 Worker 必须通过 [take_for_send](verify_external.py)。锁同一意图，将 `READY` 改成 `IN_DOUBT`，提交之后才能带原号发 HTTP。若状态已成 `CANCELLED` 则不给发送资格。状态为 `IN_DOUBT` 仍走[查原号](#external-result-unknown)，保留同一轮，避免将 404 当终态；要停止对方的已受理操作或扣回积分，需要实际外部能力、权限与补偿业务证据。此例没有发送取消请求。
4. 对照本地 `intent`、`authorization_void`、进度，以及外部服务按原号给出的确认。发送和撤回各用独立事务，数据库事务中不发网络请求。

沿用原 MySQL/HTTP 依赖。仓库根运行：

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh --external-void
sh labs/mysql-repeatable-reward-claim/verify.sh --external
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46、回环 HTTP。[断言](verify_external_void.py)观察到两种锁等待：发送资格先提交，查询仍真实返回 404，撤回被拒；原操作后续只加 5 分。第二轮撤回先提交，Worker 得不到发送资格，HTTP 没有该操作的 POST，原轮次保留。撤回回滚无记录，随后只留一条回执，换决策或换点击号不生效。没有真实账号、发放、扣回、审批或多进程调度。

官方资料：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [HTTP 404 语义](https://www.rfc-editor.org/rfc/rfc9110.html#name-404-not-found)。

<a id="before-send-crash"></a>

## 发送资格已提交，首个积分请求还没发就崩溃了怎么办？

**先按原号查账，保留这一轮。** 发奖进程把操作改成 `IN_DOUBT` 后可能在发请求前退出。即使 GET 返回 404，现场也可能是[积分已经到账、查询暂时不可见](#external-result-unknown)，或原 Worker 仍会发送。不能用查询结果单独授权补发。积分在同一数据库时直接用[同库事务](#事务顺序)，少一次跨服务核对。

| 现场证据 | 领奖侧的处理 |
| --- | --- |
| 原号已确认，会员、任务实例、轮次、分值全部吻合 | 调用 [complete](verify_external.py) 确认原轮，丢回包无需再发 |
| 只有 404、确认内容不符、[历史流水缺少入账凭证](#missing-points-account)或幂等期已过 | 保持待核对。按原号有界退避查询，超限转人工，不切回 `READY`、不换号、[不撤回](#external-authorization-void) |
| 核实未入账，已获同号重提授权，积分端承诺在整个重试窗口内并发去重 | 只重提冻结的那笔。即使两个 Worker 同时发，积分和进度也各生效一次 |

### 接入与并发控制

1. 领奖接口用 [start](verify_external.py) 固定操作与轮次。首发 Worker 的 `take_for_send` 在本地提交后才返回。提交之后禁止靠重新抢首发资格恢复。
2. 把 [recover](verify_before_send.py) 放在核对任务的受控重试分支。示例注入可信的测试决定 `(BEFORE-SEND, 7, 42, 1, 5)`。它代表原号、会员、任务实例、轮次和积分。接入方要先查权威账本并核对审批权限、有效期和幂等期限，不能从客户端或 404 构造决定。恢复连接一次读取当前轮待核对的意图，缺审批、号码或任一字段不符均不发。请求取自库内冻结值，不根据新规则重算。
3. 不持本地事务发 HTTP。读完可能已有其他 Worker 完成，必须允许重复到达。[积分端](verify_external.py)在自己的事务里锁余额、按原号核对流水，重复且内容相同就返回原确认。领奖端收到匹配确认后，先锁进度再锁意图，首笔一并写 `DONE` 和下一轮，第二笔只回 `REPLAY_DONE`。请求超时或本地事务失败仍回到查原号流程。

### 怎么复现

非 root 的 macOS arm64 上准备 Python 3.13、pip、curl、tar 和 shasum，沿用[临时实例与预解包选项](#missing-points-account)。从仓库根运行，脚本只向本轮派生的发送子进程发 SIGKILL。

```sh
sh labs/mysql-repeatable-reward-claim/verify.sh --before-send
sh labs/mysql-repeatable-reward-claim/verify.sh --external
sh labs/mysql-repeatable-reward-claim/verify.sh --external-void
```

第一条命令的[断言](verify_before_send.py)用管道让子进程停在首个 POST 之前。另一连接读到已提交状态后，父进程强停子进程并核对退出码。此时审计连接可证明没有流水。两条独立测试连接再分别锁住余额和进度，以 [data_lock_waits](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html) 确认每处都有两个不同会话等待，依次放开。中途余额已是 5，领奖仍未确认。最后核对唯一流水、余额、原意图和下一轮。

```text
PASS before send: GET=404 POST=0 credits=0 balance=0 IN_DOUBT 110/10
PASS concurrent retry: balance waiters=2 progress waiters=2 POST=2 DONE+REPLAY_DONE
PASS final: credits=1 balance=5 next_round=2 110/20
temporary instance removed
```

**2026-12-20 实测**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。全新下载与预解包两条路径均通过。另两条命令分别覆盖已入账丢回包和[撤回与发送争锁](#external-authorization-void)。发送者是独立进程，恢复者是双线程、独立连接。回环 HTTP 使用合成服务，同一 MySQL 实例分库分账号。未接实际积分服务、审批或调度系统，未验跨主机故障、幂等记录过期后补发和自动退避。

[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [Python 子进程终止](https://docs.python.org/3.13/library/multiprocessing.html#multiprocessing.Process.kill) · [返回循环领奖场景](../../docs/scenarios/repeatable-reward-claim.md#before-send-crash)
