# JDBC + H2：退款未决时不提前计算下一笔

## 解决什么问题，怎么使用

**解决什么业务问题？** 商品行 3 件、优惠后实付 10 元。A 先退 1 件，冻结 3.33 元，但结果不明。如果这时按 A 已成功算 B 的 2 件退款，B 是 6.67 元。若 A 后来失败，单独退两件应为 6.66 元。还要防止本地写入失败后只改了退款状态，订单行却仍卡在未决。

**建议怎么使用？** 单机 H2 用一个短事务保存原申请 ID、冻结金额和订单行未决标识。结果未知就挡住本行下一笔，并继续占用原付款额度。核实渠道结果后，再用一个短事务一起更新申请状态与订单行累计值。两个入口都使用独占的自动提交连接，[本地写入失败后按阶段恢复](#transaction-recovery)。若原申请仍在但行指针为空，查[新单拦截](#missing-pointer)。若写进程被强停，先看[提交返回后仍丢失记录的反例](#crash-recovery)。

若按件分摊为 0 分，先看[零分退件与尾差](#zero-cash-return)。其他行也在退款时，见[同一付款下的多行预算](#shared-payment)。整单受理后按渠道结果选择[统一结算](#batch-refund)或[分笔确认](#split-refund)。若分笔入账时进程退出，见[按付款和批号找回待查子号](#split-crash)。

准备 JDK 21、curl、sha256sum 或 shasum 和 Maven Central 网络。从仓库根目录运行：

```sh
sh labs/h2-refund-pending-line/verify.sh
```

H2 2.3.232 和 Java JDBC 用真实数据库执行事务，支付渠道结果由合成测试提供；不连支付接口或线上库。脚本在独立临时目录下载固定版本 JAR、编译示例，退出清理 JAR 和 classes，默认不使用共享 Maven 缓存。已有相同版本 JAR 时，可按[本地依赖运行方式](#busy)指定只读来源。

## 在哪里接入

1. 创建[付款、订单行和退款请求表](schema.sql)，每条订单行必须绑定原付款。读结算时已确定的行实付整数分、原件数、确认件数与金额，不重新计算历史优惠。新退款分额用 `floor(行实付分 × 新累计已退件数 / 原件数) - 已确认退款分`。
2. 以订单行主键 `SELECT ... FOR UPDATE` 锁住同一行。重复 ID 先核对件数，返回原金额；同 ID 改参数则拒绝。其他申请遇到未决槽不得新建；空槽且原付款余额足够才写本次现金冻结金额和未决 ID，提交后释放数据库锁。正额渠道请求、重试或查询放在事务外，重试沿用原 ID 与金额。零分保留待验收标识，不发渠道退款。
3. 结果不明保持未决，最终确认才在事务内结算或释放。重复成功不再累计。实际使用需依据所接产品的状态语义，不用查询成功的返回码替代退款确认。多行共同占额时另看[付款锁和预算核对](#shared-payment)。

## 如何核对

| 隔离测试 | 实际结果 |
| --- | --- |
| A 未提交时 B 也开始执行 | 独立读连接看不到未提交 A；之后 B 因已存在未决 A 不能新增 |
| A 不明后确认失败 | 重试同 ID 仍为 333 分；B 只冻结 666 分，重复确认不重复累计；最后一件 334 分 |
| A 不明后确认成功 | B 冻结 667 分，最后累计恰好 1000 分 |

只测本机 H2、两条写连接的受控交错、第三条读连接与单行状态。未在 MySQL、支付渠道、共享付款总账或真实超时中验证。

<a id="refund-basis"></a>

## 累计退款错了一分，下一笔还能继续吗？

**问题与建议**　迁移后件数和金额各自都在合法范围，组合起来却可能不对。三件同价商品实付 1000 分，第一件的成功回执是 333 分。订单行若只记 332 分，下一笔按 `666 - 332` 就会冻结 334 分。建议暂停这条订单行的新申请，避免把旧账差异转给下一笔。

在 [Verify.java](Verify.java) 的 `reserve` 锁行并排除重放及未决后，`refundCents` 先算 `floor(行实付分 × 已退件数 / 总件数)`。与累计分不符就抛出 `reconcile cumulative refund`，回滚本次事务，不改旧账。原申请重放仍返回原记录。核对每笔成功回执、零分验收记录和结算时的分摊规则，获批修正后再按同一申请号重试。若件数与金额一起出错且仍满足等式，这一步无法发现，仍需逐笔对账。

按页首依赖从仓库根运行[验证脚本](verify.sh)，查看下面这行输出。

```sh
sh labs/h2-refund-pending-line/verify.sh
```

```text
PASS basis: 332/334/666 blocked, no B; restored 333, B=333 C=334 total=1000
```

2026-12-25，macOS 26.5 arm64、OpenJDK 25+36、H2 2.3.232 内存库。修复前复现 `332` 导致 B 冻结 334 分。修复后两次基线测试均通过。注入 332、334、666 分时，另一连接均读到原累计值、A 成功、B 不存在且无未决占位。测试恢复已知的 333 分后，重复申请 B 只冻结一次，C 承接尾差，最终 3 件共 1000 分。另跑 `--zero-cash`、`--shared-payment`、`--batch`、`--split`、`--identity` 回归通过。错账注入仅覆盖单行新申请，渠道结果为合成输入，不涉及真实打款、自动修账或旧库迁移。

<a id="transaction-recovery"></a>
## 冻结或结算写到一半报错，怎么恢复？

[Verify.java](Verify.java) 的 `reserve` 和 `settle` 都通过 `inTransaction` 管理事务。旧写法只捕获 `Exception`，漏掉了 [AssertionError](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/AssertionError.html)。在冻结的两条 SQL 执行后触发断言，方法抛错，另一条连接却读到 `pending_id=A` 和 `PENDING/333`。原因是 `finally` 中切回自动提交会提交当前事务。见 [JDBC 模式切换约定](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html#setAutoCommit%28boolean%29)和 [H2 2.3.232 实现](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/jdbc/JdbcConnection.java)。

入口先检查 `autoCommit`。传入已有手动事务就拒绝，调用方仍可自行回滚。使用框架托管事务时，让事务管理器统一控制边界，勿直接套用这个自行提交的封装。在示例事务内，遇到 SQL 异常、运行时异常或 `Error` 时尝试回滚并重新抛出原异常。只有提交或回滚正常返回后才切回自动提交。

| 已知情况 | 先用独立连接核对 | 下一步 |
| --- | --- | --- |
| A 冻结提交前失败，已回滚且未向渠道发送 | 无 A 记录，未决标识为空，已退 0 件 0 分 | 原 ID、原件数重新申请。只有正额冻结提交后才能发送 |
| A 已冻结，更新成功状态后在订单行入账前失败，已回滚 | A 仍为 `PENDING/333`，未决标识为 A，已退 0 件 0 分。B 被挡 | 依据同号已核实的成功结果重试本地结算，不再发起退款。重复确认不增加累计值 |
| 渠道结果未知 | A 继续占用未决槽 | 向渠道查原号，不能用本地回滚推断渠道失败 |

若提交报错，或提交后恢复连接模式报错，交易可能已经生效。回滚失败时不再切换模式。丢弃状态不明的连接，换连接按原号核对两表和渠道证据，无法判定时保留额度转人工。此次没有注入提交、回滚或连接重置本身的故障。提交调用中的 TCP 断连另见[请求与回复分开截断](#commit-cut)。

**2026-12-14 实测** 在 macOS 26.5 arm64、JDK 21.0.5、H2 2.3.232 上从仓库根目录运行 `sh labs/h2-refund-pending-line/verify.sh`。内存库的 `verifyRollback` 在冻结两次写入后、结算第一次写入后分别抛出断言错误。另由测试连接在事务外加临时 CHECK 约束，让第二次写入真实失败（[H2 错误码 23513](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java)）。核对回滚状态后移除约束，再重放同一合成成功结果两次，只有首次入账。调用方另插入一条未提交行，两个入口均拒绝，原连接仍可读，独立连接不可见，调用方回滚后消失。

```text
PASS reserve rollback: no A, no pending, confirmed=0/0
PASS SQLSTATE 23513: line rejected, A still PENDING, confirmed=0/0
PASS settle rollback: A=333 PENDING blocked B, replay once, B=667, confirmed=3/1000
PASS caller transaction: both refused, private write preserved until caller rollback
```

同日也回归了下方 `--restart` 正常关闭重开路径。这组异常注入仅覆盖内存库，未测框架托管事务或真实渠道。

## 进程正常退出后，怎样继续未决退款

**解决什么业务问题？** Worker 提交了 A 的退款冻结金额和未决槽后退出，新进程不能把结果未知当作未申请，更不能换 ID 重算下一笔金额。

**建议怎么使用？** 把原申请 ID、已冻结金额和未决槽保存在可恢复的同一事务台账中。重启后先按原 ID 读回台账，向真实渠道查询并核对最终结果；结果仍未知就继续占槽。此例保留原 `reserve()`、`settle()` 算法，用 H2 文件库验证正常关闭后分阶段重开。`UNKNOWN` 是传入结算方法的查询结论，落盘的申请状态仍是 `PENDING`、订单行仍为 `pending_id=A`。

从仓库根执行：

```sh
sh labs/h2-refund-pending-line/verify.sh --restart
```

[运行脚本](verify.sh) 用官方 Maven Central 的 H2 2.3.232 JAR 和 JDK 编译 [Verify.java](Verify.java)。`--restart` 先运行内存并发、迟到成功和事务回滚用例，然后由父 JVM 顺序启动四个不同 PID 的子 JVM，复用同一个全新临时文件库。前一子进程关闭全部 JDBC 连接并退出 0 后，才启动下一进程。每个阶段打印 JDBC 读到的 H2 版本。无参数命令只运行内存用例。

| 子进程 | 从文件读回及业务核对 |
| --- | --- |
| reserve | 唯一初始化 schema；A 冻结 1 件、333 分并提交，确认仍为 0 件/0 分，未决为 A |
| pending | 重开已有库，读到 A 的 `PENDING` 和 333 分；同 ID 同件数重放仍为 333 分；同 ID 改件数拒绝；B 的 2 件申请被挡且没有残留记录；`UNKNOWN` 不释放 A |
| settle | 再重开；只有明确的合成 `FAILED` 才释放 A，然后 B 2 件 666 分和 C 1 件 334 分分别确认成功；重复成功不多记 |
| audit | 第四个 JVM 独立重开：A=FAILED/333，B=SUCCESS/666，C=SUCCESS/334；确认累计 3 件/1000 分、未决 ID 为 NULL、PENDING 冻结合计 0 分 |

文件 URL 使用 `jdbc:h2:file:<本轮绝对路径>;DB_CLOSE_ON_EXIT=FALSE;LOCK_TIMEOUT=8000`。恢复阶段再加 `IFEXISTS=TRUE`，不会因路径错误新建空库，也不重新初始化或清空表。文件连接不使用内存示例的 `DB_CLOSE_DELAY=-1`，不关闭文件锁，不开启 `AUTO_SERVER`；只验证前后顺序运行，不验证多个 JVM 同时共享文件。每个子进程最多等 30 秒，父进程超时或异常时先停止自己的子进程并等待退出，再由脚本删除临时 JAR、classes 与文件库；父 JVM 的正常终止钩子也处理仍在运行的子进程。强制杀死父进程或掉电无法保证执行这些清理逻辑。

### 验证记录

2026-12-09，macOS 26.5 ARM64、OpenJDK 25、H2 JDBC 实际版本 `2.3.232 (2024-08-11)`。执行上面的 `--restart` 命令，原内存路径与四个不同子 JVM 的文件重开路径通过，关键输出：

```text
pending A=333 blocked B; A failed -> B=666 and C=334; duplicate success unchanged
late A success -> B=667; both paths finish at 1000 cents
reopened pending=A/333; same ID replay=333; changed units rejected; B absent; UNKNOWN retains slot
synthetic A FAILED releases slot; B SUCCESS=666; C SUCCESS=334; repeated success unchanged
independent reopened audit: A FAILED/333, B SUCCESS/666, C SUCCESS/334; pending=0 cents; confirmed=3 units/1000 cents
restart PASS: four distinct child JVMs exited normally; final ledger=3 units/1000 cents
```

这些是正常提交、关闭 JDBC、退出 JVM 后重开的证据，没有注入 SIGKILL、掉电、磁盘写入丢失或文件损坏。渠道终态是合成输入，没有真实退款 API、付款级多行预算、MySQL 迁移或集群验证；不能据此声称任意崩溃都能恢复或退款渠道已确认。原内存记录与本次文件重开证据分别成立。

<a id="crash-recovery"></a>
## 退款提交后进程被强停，怎样核对是否生效？

**先查原号，不凭空槽补发。** 单机 H2 文件库即使返回了 `commit()`，默认延迟写入时仍可能丢失最后一次冻结或结算。若本地台账要承受写进程被杀，在独立测试库对比 `WRITE_DELAY=0`，上线前评估提交延迟。保留可从台账之外找回的原申请号、订单行、件数和渠道单号。遇到渠道结果不明时暂停该行后续退款，先核查原单。

用带 `javac` 的 JDK 21、curl、可访问 Maven Central 的网络和支持 SIGKILL 的 Unix 环境，从仓库根运行以下命令。它只强停自己启动的测试子 JVM，无需另开终端。

```sh
sh labs/h2-refund-pending-line/verify.sh --crash
```

[CrashRecovery.java](CrashRecovery.java) 复用 [Verify.java](Verify.java) 的 `reserve` 和 `settle`。父进程只为每个独立文件库初始化一次 [schema.sql](schema.sql)，随后关闭连接。写进程和恢复连接均以 `IFEXISTS=TRUE` 重开。测试代理在两条写入后用当前事务查验两表，分别停在调用真实 JDBC 提交前，或底层提交已返回、业务方法尚未返回时。父进程等到对应信号才调用 `destroyForcibly()`，检查退出码 137 后再开库。不会在两个进程间并发共享文件。

### 默认延迟的两个反例

2026-12-14 在 macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 上，最终版连续四次运行得到相同观察。每次有两个默认文件库，均从 `INFORMATION_SCHEMA.SETTINGS` 核对 `WRITE_DELAY=500`。

- A 冻结 1 件 333 分并提交，立即强停。重开时申请和未决标识同时消失。本地查不到 A 无法证明未发送。此例没有调用渠道，故意停在核对结果，不自动补发。
- 另一个库先冻结 A 并正常关库。新进程将 A 结算成功，提交返回后强停。重开仍是 `PENDING`，累计 0 分。只重放已核实的合成成功结果两次，重开后共计 333 分。

能否赶上写入取决于时序。复跑时 `OBSERVED` 也可能显示已保存的完整状态。程序接受完整的提交前或提交后状态，申请与订单行不一致则失败。

### 关闭写入延迟后的四个中断点

第三个库在 JDBC 文件 URL 追加 `WRITE_DELAY=0`，写进程再次核对配置。这个设置会持久化并影响全库，执行设置命令还会提交当前事务，应在业务事务外配置。见 [H2 命令文档](https://h2database.github.io/html/commands.html#set_write_delay)、[2.3.232 事务存储实现](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/mvstore/tx/TransactionStore.java)和 [H2 进程中断测试](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/test/poweroff/TestRecoverKillLoop.java)。

| 强停点 | 重开时申请和订单行 | 恢复动作 |
| --- | --- | --- |
| 冻结提交前 | A 不存在，未决为空，已退 0 件 0 分 | 示例确认尚未发送，下一进程按原号、原件数再冻结 |
| 冻结提交返回后 | A 未决 333 分，槽为 A，已退 0 件 0 分 | 同号返回原金额，改件数拒绝。结果未知仍挡住 B |
| 成功结算提交前 | A 仍未决，已退 0 件 0 分 | 阻止 B。拿到同一笔已核实的成功凭证后，仅重试本地结算 |
| 成功结算提交返回后 | A 成功 333 分，槽为空，已退 1 件 333 分 | 重复成功无变化，冲突终态拒绝。B 退剩余 2 件 667 分 |

每次应看到六行 `KILLED`，每行包含子进程 PID 和 `exit=137`。关键输出如下。

```text
OBSERVED default after reserve commit: A absent, slot empty
OBSERVED default after settle commit: A PENDING/333, confirmed=0/0
PASS default settle recovery: replay verified outcome only, confirmed=1/333
PASS before reserve commit: A absent, slot empty, confirmed=0/0
PASS after reserve commit: A PENDING/333, changed units refused, UNKNOWN blocks B
PASS before settle commit: A PENDING/333, confirmed=0/0, B absent
PASS after settle commit: A SUCCESS/333, replay unchanged, conflict rejected
PASS reopened audit: A=333, B=667, attempts=2, confirmed=3/1000, slot empty
```

最后一次关库再开，核对两笔明细之和、订单行累计和空槽。脚本退出时清理临时数据库、JAR 与编译目录。这里只验证了指定配置和提交前后两个边界，未在 JDBC 提交内部注入故障，未测掉电、存储故障、真实渠道或跨库总额控制。多商品行共用一笔付款时，见[付款级预算与发送进程恢复](../../docs/scenarios/partial-refund-budget.md#dispatch-crash)。

[H2 锁与事务](https://h2database.github.io/html/features.html#locking) · [JDK 21 JDBC Connection](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html) · [累计金额实验](../jdk-biginteger-partial-refund/README.md)

[部分退款业务场景](../../docs/scenarios/partial-refund-budget.md) · [场景索引](../../docs/scenarios/README.md)

<a id="commit-cut"></a>

## JDBC 提交时断线，冻结或结算是否已经生效？

**解决什么业务问题？** 一行 3 件，实付 1000 分。第一笔 A 退 1 件。冻结时连接断开，客服看不到返回值。如果误判没冻结就换号，可能重复申请。结算时断线又可能重复记账。需要先确定 333 分是否已经计入，再处理 B 的 2 件。

**建议怎么使用？** 在售后服务的冻结和结算入口保留原申请身份和参数，提交异常时放弃故障连接。调用方应能从独立凭据找回同一申请号。用新连接在主库短事务里先锁订单行，核对申请状态、未决标识、累计件数和金额。核账后释放锁，再执行渠道查询。需要补账时让原事务重新加锁、校验并按原号幂等处理。

### 在哪一步恢复

1. 沿用[退款台账结构](schema.sql) 和 [`reserve`、`settle`](Verify.java)。每次使用独立的自动提交连接，由例程管理一次本地事务。网络调用留在事务外。连接池接入时应使失效连接退出复用。
2. [`inspect`](CommitDisconnect.java) 使用新连接，在同一事务中按订单行 `SELECT ... FOR UPDATE` 再读申请明细。这样会等前一事务结束。若锁等待超时或读数互相矛盾，继续暂停并对账。核账快照不能用作另一个事务无条件写入的许可。
3. 冻结分支 `recoverA` 只接受两种前态。已冻结就复用原金额。无记录且原行没有未决、累计没变时，还需独立证据证明没有对外发送，才可按原号重试。`neverSent` 在测试中是受控前提，真实系统不能信任请求端自报。示例未实现持久化人工审核流程。
4. 结算分支使用同一份已核实的合成成功结果，重放本地 `settle`。返回 `true` 表示本次写入了终态，`false` 在同号同成功结果下表示已处理。未知结果也可能返回 `false`，必须结合证据和台账状态判断。未决时不能为 B 计算下一笔。换件数或用相反终态覆盖 A 均拒绝。

### 如何复现并核对

需要 JDK 21（含 javac）、curl 和到 Maven Central 的访问。从仓库根运行下列命令。[脚本](verify.sh)在独立临时目录中下载 H2 2.3.232、编译和建库。无需启动外部数据库或提供渠道凭据。

```sh
sh labs/h2-refund-pending-line/verify.sh --commit-cut
```

**2026-12-15 实测**，macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232。文件库设置 `WRITE_DELAY=0`，H2 TCP 服务和测试转发器只绑定 `127.0.0.1` 动态端口。每个断点使用独立连接，先用空事务预热驱动的提交命令。测试包装器在实际调用 JDBC 提交前核对事务内两表的写入，启用单向截断，再调用真实驱动。捕获并校验驱动原异常和被拦截的非空数据，未模拟 JDBC 返回值。

- **REQUEST** 在提交期间截住第一段上行数据并断开两端。故障连接关闭后，用独立直连事务锁行并确认前态仍在。
- **REPLY** 放行上行，扣住第一段下行数据。先经另一条直连拿到行锁并读到已提交的新状态，才切断返回路径。客户端仍看到相同异常。
- 测试用方向标签验证预期，恢复依据是新连接读到的状态和业务证据。例程不解码协议帧，不切断数据库内部写盘。两个订单行分别对应两个对照组，各自独立核账。

| 位置 | REQUEST 后独立重读 | REPLY 后独立重读 |
| --- | --- | --- |
| 冻结 A | 没有 A，槽空，累计 0 件 0 分 | A 未决 333 分，槽为 A，累计 0 件 0 分 |
| 确认 A 成功 | A 未决 333 分，槽为 A，B 被拒 | A 成功 333 分，槽空，累计 1 件 333 分 |
| 同号成功连续重放 | 首次生效，第二次无变化 | 两次都无变化 |

核对进程退出码为 0，并检查以下输出。关闭服务后以 `IFEXISTS=TRUE` 重开文件库，逐行核对两笔明细及其合计、订单行累计和空槽。退出后清理数据库、类文件及 JAR。

```text
PASS REQUEST reserve commit error=90067: A absent, slot empty
PASS missing A without proof of no dispatch: retry refused
PASS REQUEST settle commit error=90067: PENDING/333, replay=true/false
PASS REQUEST changed units + conflicting result refused, UNKNOWN blocked B, total=3/1000
PASS REPLY reserve commit error=90067: A PENDING/333, slot A
PASS REPLY settle commit error=90067: SUCCESS/333, replay=false/false
PASS REPLY changed units + conflicting result refused, UNKNOWN blocked B, total=3/1000
PASS reopened file: both lines A=333 B=667, slots empty
```

这是单机 H2 服务与真实 JDBC TCP 客户端的断连验证。渠道结果为合成输入。未覆盖数据库内部中断、主从延迟、掉电、连接池淘汰、真实退款 API 或跨商品行总额度。进程强停另看[文件库重启对照](#crash-recovery)。多行付款和外部请求中断见[部分退款场景](../../docs/scenarios/partial-refund-budget.md#h2-commit-cut)。

[JDBC commit](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html#commit%28%29) · [H2 2.3.232 提交实现](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/jdbc/JdbcConnection.java#L480-L493) · [H2 TCP 用法](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/docsrc/html/tutorial.html) · [连接中断错误码](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java#L1266)

<a id="zero-cash-return"></a>
## 按件退款算出零分，退件和最后一分钱怎么入账？

**解决什么业务问题？** 3 件商品实付 1 分。先退 2 件，按累计件数向下取整，本次应退 0 分。旧逻辑写入 `PENDING/0`，实测普通合成 `SUCCESS` 就把两件算成已退，无需退件凭据。反过来，若这两件已经收回却没记，最后一件又会按第一件计算。

**建议怎么使用？** 先确定是否允许零分退件，以及谁能最终确认接收或拒收。适合有独立验收依据、单行同价且只用一个 H2 台账的项目。按件分摊可能在首笔或两笔正额之间出现零分。零分不发起渠道退款。保留该行的未决标识，等可信终态后在本地一次入账。无验收流程时可先拒绝自动处理，如[MySQL 付款预算示例](../mysql-partial-refund-budget/README.md#line-allocation)。只做试算见 [JDK 整数算法](../jdk-biginteger-partial-refund/README.md)。

### 从申请到入账

1. [建表](schema.sql)区分正额和零分状态，`return_ref` 在库内唯一。按订单行和申请号定位原记录。使用独占的自动提交连接，让 [Verify.java](Verify.java) 在短事务里先锁订单行，重试先查原申请，禁止改件数。
2. `reserve` 以原实付分、原件数和已确认累计计算本次差额。正额才建 `PENDING`。零分写 `AWAITING_RETURN`，保留 `pending_id`，此时件数和金额都没变。未决金额合计为 0 也可能还有待办。渠道适配器需同时核对当前未决号、`PENDING` 和正金额，另按原号控制发送及查询。
3. 验收适配器在事务外确认凭据来源、身份和终态。用已核实的订单行、原申请号、件数、稳定凭据号和结论构造 `ReturnEvidence`。缺证或未决继续核对，不能用超时推定拒收。普通渠道结算 `settle` 拒绝零分记录。
4. `decideReturn` 在同一写事务内核对当前申请，写入凭据和终态，再更新订单行。接收为 `RETURNED_NO_CASH`，仅增加 `refunded_units`。拒收为 `RETURN_REJECTED`，两个累计均不变。两种终态都会释放原申请的未决标识。这里的 `refunded_units` 包含已验收的零分件数，`refunded_cents` 只统计正额退款成功金额。

### 最小调用和复现

从仓库根运行。需要 JDK 21、curl、sha256sum 或 shasum 和 Maven Central 网络。[脚本](verify.sh)在临时目录准备并校验 H2 2.3.232，编译后执行[文件库联测](ZeroCash.java)，结束清理本次 JAR、类文件及数据库。

```sh
sh labs/h2-refund-pending-line/verify.sh --zero-cash
```

下面是同包 Java 调用片段。使用已建表的全新隔离库，先按下面的 SQL 建立原付款与订单行。每次业务调用都独立提交。示例用固定合成凭据，实际接入要先验真。

```sql
INSERT INTO payment_budget(id,paid_cents) VALUES('pay-tiny',1);
INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES('pay-tiny','tiny',3,1);
```

```java
var a = Verify.reserve(db, "tiny", "A", 2);
Verify.equal(a, new Verify.Attempt(2, 0, "AWAITING_RETURN"));
// Synthetic verified input for the lab. Keep the original reference on retry.
var receipt = new Verify.ReturnEvidence("tiny", "A", 2, "receipt-A", Verify.Decision.ACCEPTED);
Verify.equal(Verify.decideReturn(db, "tiny", "A", receipt), true);
Verify.equal(Verify.decideReturn(db, "tiny", "A", receipt), false);
Verify.equal(Verify.reserve(db, "tiny", "B", 1), new Verify.Attempt(1, 1, "PENDING"));
```

用另一条连接查询。按下列列顺序，末件 B 尚未确认时结果为 `tiny/2/0/B/2/0/0/1`。仅在已核实成功的实验分支执行 `Verify.settle(db, "tiny", "B", Verify.Result.SUCCESS)` 后，结果为 `tiny/3/1/null/2/1/1/0`。两条查询均已在隔离库核对。

```sql
SELECT l.id, l.refunded_units, l.refunded_cents, l.pending_id,
       SUM(CASE WHEN a.status='RETURNED_NO_CASH' THEN a.units ELSE 0 END) AS local_units,
       SUM(CASE WHEN a.status='SUCCESS' THEN a.units ELSE 0 END) AS cash_units,
       SUM(CASE WHEN a.status='SUCCESS' THEN a.cents ELSE 0 END) AS cash_cents,
       SUM(CASE WHEN a.status IN ('AWAITING_RETURN','PENDING') THEN 1 ELSE 0 END) AS unresolved
FROM order_line l LEFT JOIN refund_attempt a ON a.line_id=l.id
WHERE l.id='tiny'
GROUP BY l.id, l.refunded_units, l.refunded_cents, l.pending_id;
```

### 重试、竞争与恢复

- 同凭据同终态重放返回 `false`，不会覆盖后来申请的未决标识。改凭据、改结论或改件数均拒绝。跨申请复用同一凭据触发唯一冲突 23505，保留未决，先核查身份。多个来源须在入库前确定不冲突的凭据命名范围。
- 两个验收连接同时竞争同一行时，从 H2 的 `INFORMATION_SCHEMA.SESSIONS.BLOCKER_ID` 确认两个写者都在等待。放锁后同据一笔生效、一笔回放。互斥终态只有一笔生效，另一笔冲突。先提交的记录需要保留供人工裁决，提交顺序本身不能证明哪份凭据正确。
- 在写入凭据后让订单行更新违反约束，23513 使同一事务全部回滚。独立连接确认待验收仍在、凭据为空后，原号原凭据可重试。提交结果不明时先换连接核账。旧版 `PENDING/0` 遇到重放或普通结算都要停止，按原业务凭据人工对账。示例为新库建表，未提供历史迁移程序。

### 实测证据

2026-12-16 北京时间，macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232。新命令连续三次退出码 0，关键输出一致。最后一行分别核对了首笔接收和首笔拒收后重新按 1 件、2 件申请的结果。

```text
PASS blank IDs refused, middle zero delta: 1 + 0 + 1 cents, confirmed 4 units/2 cents
PASS A=2 units/0 cents AWAITING_RETURN, cash outcomes and invalid evidence refused, B blocked
PASS reopen: 23513 rolled back receipt and decision, retry counted 2 units/0 cents once
PASS late A replay kept B pending, B=1 cent settled once, excess units refused
PASS reused receipt 23505, rejection changed no totals, B=0 and C=1 cent
PASS two H2 lock waiters: one applied, one replay
PASS two H2 lock waiters: one applied, one conflict
PASS reopened audit: tiny=2 local + 1 cash, declined=1 local + 2 cash, each 3 units/1 cent, pending=0
```

该路径使用同一 JVM，关闭全部连接后以 `IFEXISTS=TRUE` 重开文件库。真实运行 H2 行锁、约束、事务回滚与重开。本节只核对单行。多行共享额度见[付款锁实测](#shared-payment)。未测零分流程的进程强停、断电、仓储验签、收货入库、真实打款或退券。原有正额用例的[强停](#crash-recovery)与[提交断线](#commit-cut)另有证据。

[行锁与事务](https://h2database.github.io/html/features.html#locking) · [SELECT FOR UPDATE](https://h2database.github.io/html/commands.html#select) · [H2 2.3.232 JDBC 实现](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/jdbc/JdbcConnection.java) · [事务测试](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/test/db/TestTransaction.java) · [23505 与 23513](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java) · [锁等待会话列](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/table/InformationSchemaTable.java) · [H2 示例](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/samples/HelloWorld.java) · [Java 21 事务接口](https://github.com/openjdk/jdk21u/blob/master/src/java.sql/share/classes/java/sql/Connection.java) · [返回部分退款场景](../../docs/scenarios/partial-refund-budget.md#zero-cash-return)

<a id="shared-payment"></a>
## 两条商品行共用一笔付款，零分退件和现金退款怎样一起核算？

**解决什么业务问题？** 一笔付款实收 1000 分，甲行三件分到 1 分，乙行一件分到 999 分。甲行前两件验收只增加退件数量。若还有一笔独立的 1 分历史退款，乙行申请 999 分后，甲行最后一件虽按分摊应退 1 分，整笔付款已经没有额度。

**建议怎么使用？** 单机 H2 已经保存完整申请明细、付款与商品行归属固定、同一行的件数必须按次结算时，同时检查行上限和付款上限。只需试算可看[整数分摊](../jdk-biginteger-partial-refund/README.md)。已用 MySQL 的系统可比较[同库预算](../mysql-partial-refund-budget/README.md#line-allocation)，该例遇到零分会暂停建现金单。若无法判断历史退款和当前明细是否重叠，先对账。

### 接入和锁顺序

1. [新库结构](schema.sql)要求每条 `order_line` 通过非空外键绑定 `payment_budget`。结算时固化行实付、实付总额和币种口径。示例只处理一种币种的整数分。`prior_refunded_cents` 仅存建账前已核实、未在 `refund_attempt` 重复记录的已退金额，默认 0。建账前的未决款也必须查清。旧库应先核对并迁移，不能在旧表上直接运行新版。
2. [reserve](Verify.java) 先锁订单行。以 `(line_id,id)` 查旧申请，件数一致直接返回原记录。即使当前余额为 0 也允许回放。若接外部渠道，必须为这个组合保留稳定、全局唯一的渠道退款号，不能把行内申请号单独当作跨行唯一号。
3. 零分只写 `AWAITING_RETURN` 并占本行未决位置。可信终态交给 `decideReturn`，详见[验收与拒收](#zero-cash-return)。其他行仍可申请。正额才调用 `checkBudget`，按已锁行查原付款并执行 `SELECT ... FOR UPDATE`。使用独占的自动提交连接和 `READ_COMMITTED`，取得付款锁后**另发一条查询**，汇总本付款所有 `PENDING` 和 `SUCCESS` 的金额。付款余额不足就回滚，不建立申请，也不把 999 分自动改成 998 分。
4. 本节逐行现金写入按一条订单行、再一条付款的顺序加锁。持有付款锁后不再锁第二条商品行。渠道调用在提交之后进行。结算 `settle` 将已核实的终态和行累计一起提交。只有明确失败并成功提交后才释放现金占用。结果未知保留 `PENDING`。不要只统计 `pending_id`，成功记录已经清掉该标识。
5. [付款锁等待超时](#busy)，先换连接查原申请。确认未创建且未发送后，用原号重试，重新核对件数与余额。若是提交断线且不知是否发出，请看[按原号恢复](#commit-cut)。不要直接换号。并发量大或历史记录多时，按申请明细重算要衡量扫描成本和锁等待时间。

### 复现和核账

在仓库根运行。需要 JDK 21、curl、sha256sum 或 shasum、Maven Central 网络。[脚本](verify.sh)校验 H2 2.3.232 JAR，在临时目录编译并运行[文件库验证](SharedPayment.java)，结束自动移除数据库和构建产物。

```sh
sh labs/h2-refund-pending-line/verify.sh --shared-payment
```

测试使用 `WRITE_DELAY=0`。甲行是后缀 `-a`，乙行为 `-b`。在自己的隔离库可用下列查询对照，先按付款分组，再扣一次历史金额。件数和未决申请另按行查。

```sql
SELECT b.id, b.paid_cents, b.prior_refunded_cents,
       SUM(CASE WHEN a.status='PENDING' THEN a.cents ELSE 0 END) AS held,
       SUM(CASE WHEN a.status='SUCCESS' THEN a.cents ELSE 0 END) AS returned,
       b.paid_cents - b.prior_refunded_cents
         - SUM(CASE WHEN a.status IN ('PENDING','SUCCESS') THEN a.cents ELSE 0 END) AS available
FROM payment_budget b JOIN order_line l ON l.payment_id=b.id
LEFT JOIN refund_attempt a ON a.line_id=l.id
WHERE b.id IN ('exact','full','won','lost')
GROUP BY b.id, b.paid_cents, b.prior_refunded_cents ORDER BY b.id;
SELECT id, refunded_units, refunded_cents, pending_id FROM order_line
WHERE payment_id='full' ORDER BY id;
```

| 付款 | 历史已退 | 未决 | 本账成功 | 可用 | 业务结果 |
| --- | ---: | ---: | ---: | ---: | --- |
| exact | 0 | 0 | 1000 | 0 | 乙行 999 分和甲行末件 1 分均成功 |
| full，首次关库前 | 1 | 999 | 0 | 0 | 甲行已验收 2 件 0 分，无末件申请。乙行未决号为 B |
| full，重开并结算后 | 1 | 0 | 999 | 0 | 乙行 1 件 999 分，未决号已清，甲行末件仍被拒 |
| won | 1 | 0 | 1 | 998 | 乙行先冻结成功，写入失败终态的事务回滚时仍占额。明确失败提交后甲行才能退 1 分 |
| lost | 1 | 0 | 1 | 998 | 乙行冻结回滚，等待中的甲行取得额度。两组都不能再退乙行 999 分 |

### 真实验证范围

2026-12-16 北京时间，macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232。三次运行均得到以下关键输出，退出码 0。通过 `INFORMATION_SCHEMA.SESSIONS.BLOCKER_ID` 核实真实锁等待。乙行持锁期间，甲行零分验收完成，末件现金申请的短等待连接报 50200，未留申请。新连接重试等待期间，另一笔付款可独立结算。关闭全部连接后用 `IFEXISTS=TRUE` 重开核账。

```text
PASS input: excessive prior, unknown payment and non-READ_COMMITTED cash writer refused
PASS exact: Z blocked only A, B held 999, A accepted 2/0 then held 1, success=1000
PASS full: prior 1 + unknown 999, replay OK, accepted 2/0, tail refused with no slot
PASS lock: accepted 2/0, tail timeout=50200 no slot, other payment completed, B committed, A refused until FAILED committed, available=998 cannot cover 999
PASS lock: accepted 2/0, tail timeout=50200 no slot, other payment completed, B rolled back, waiting A took 1, available=998 cannot cover 999
PASS reopen: B pending then success once, 1+999 still full, no tail, all budgets reconciled
```

另复跑无参、`--restart`、`--zero-cash`、`--crash` 和 `--commit-cut`。强停和提交断线仍是原有单行用例。多行用例在同一 JVM 内使用独立连接，合成验收与退款终态，不证明实际收货或退款到账。本节未验证多行同一请求原子退、真实渠道、多币种、历史迁移、其他服务绕过付款锁写入或掉电。

[H2 事务与锁](https://h2database.github.io/html/features.html#locking) · [SELECT FOR UPDATE](https://h2database.github.io/html/commands.html#select) · [H2 2.3.232 错误码](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java) · [事务测试](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/test/db/TestTransaction.java) · [返回部分退款选型](../../docs/scenarios/partial-refund-budget.md#h2-shared-payment)

<a id="batch-refund"></a>

## 一张售后单退两行，如何避免只冻结或只结算其中一行？

**解决什么业务问题？** 同一笔付款实收 1000 分，甲行应退 600 分，乙行应退 400 分。另有一笔不在明细里的历史退款 1 分，可用 999 分。若逐行调用 `reserve`，甲行会先提交，乙行才发现余额不足。售后单被拒，甲行却还占着 600 分。用独立连接复核[原逐行调用](https://github.com/mengxiangsama/middleware-component-lab/blob/15faf3400edecf78e565897f5c732b1e6d9060fd/labs/h2-refund-pending-line/Verify.java)可见这一结果。

**建议怎么使用？** 单机 H2 已统一记录同笔付款下所有退款，且这张售后单只能整笔确认成功或失败时，用一个本地事务冻结所有行，再用另一个本地事务统一结算。各行可分别处理时用[逐行申请](#shared-payment)，锁定范围更小。含零分的申请需要[单独验收](#zero-cash-return)，本例拒绝整批。支持独立子退款号和部分成功时见[分笔核账](#split-refund)。见[退款场景选型](../../docs/scenarios/partial-refund-budget.md#h2-batch)。

### 从仓库根复现

准备 JDK 21、curl、sha256sum 或 shasum 和 Maven Central 网络。[运行脚本](verify.sh)校验 H2 2.3.232 JAR，在临时目录创建文件库，运行[并发与恢复断言](VerifyBatch.java)，退出后删除本次数据库与构建文件。

```sh
sh labs/h2-refund-pending-line/verify.sh --batch
```

### 售后入口和查单任务

1. 用[新库结构](schema.sql)固定付款、行归属、件数和实付分。旧库需先核账并迁移，尤其要区分逐行申请与合并申请。`refund_attempt.is_batch` 区分两种请求，不能按相同字符串猜测旧单分组。付款与申请号共同标识整单，各明细仍以行号与申请号唯一。保留全部明细，不能单独归档某一行。
2. 售后入口从已授权订单取行号与退件数量。调用 [reserveBatch](BatchRefund.java)，传空闲自动提交连接，隔离级别为 `READ_COMMITTED`。至少两行，禁止重复行、跨付款和非正额。按 Java 字符串自然顺序逐行加锁，再锁付款，拿锁后重新查询该付款与申请号的整组明细。换序重试返回已有金额与当前状态，`created=false`。变更行集或件数拒绝。不要让逐行入口拆开结算合并明细。
3. 新申请复用[单行累计分摊与付款余额算法](Verify.java)，每行以整数分计算，合计用 `long`。可用额扣除账外已退、全部未决和成功明细。足额才一起写明细和每行的 `pending_id`。任何一步失败都回滚。所有写入方遵守相同锁顺序，持有付款锁后不再加锁其他订单行。
4. 本地提交后才在事务外发起渠道请求，给整笔申请分配稳定且唯一的外部退款号。回执不明时查原号。确认归属、币种、整笔金额和可信结果后才调用 [settleBatch](BatchRefund.java)。未知结果保留占用，失败释放全部行，成功一起增加各行累计。重复终态不再入账，冲突停下核查。旧单重放也不会清掉新单的未决号。
5. 处理锁超时或提交结果不明时换连接查原申请，核对完整行集与渠道记录。已确认外部成功但本地结算回滚，只重试本地结算。查不到本地明细也不能据此推断渠道一定没收到。这里没有实现可靠发送或自动查单。

下面使用[验收程序](VerifyBatch.java)中 `seed(db, "sale", 0, false)` 初始化的独立新库，尚未创建 S。示例代码和实验类放在同一默认包。两行都有一件，付款足额。

```java
var items = java.util.List.of(new BatchRefund.Item("sale-a", 1),
                              new BatchRefund.Item("sale-b", 1));
var hold = BatchRefund.reserveBatch(db, "sale", "S", items);
if (!hold.equals(new BatchRefund.Receipt(1000, "PENDING", true))) throw new AssertionError();
// 下面仅演示已核实的整笔结果。真实系统还要在事务外查原退款号。
BatchRefund.settleBatch(db, "sale", "S", items, 1000, Verify.Result.UNKNOWN);
boolean applied = BatchRefund.settleBatch(db, "sale", "S", items, 1000, Verify.Result.SUCCESS);
boolean replay = BatchRefund.settleBatch(db, "sale", "S", items.reversed(), 1000, Verify.Result.SUCCESS);
if (!applied || replay) throw new AssertionError();
```

在另一连接执行下列核对。S 应有两行 `SUCCESS`，甲乙分别退 1 件 600 分和 1 件 400 分，累计值相同，两个未决号均为 NULL。这里只看这一张单，核对整笔付款还要用[付款汇总查询](#shared-payment)。

```sql
SELECT a.id, a.line_id, a.units, a.cents, a.status,
       l.refunded_units, l.refunded_cents, l.pending_id
FROM refund_attempt a JOIN order_line l ON l.id = a.line_id
WHERE l.payment_id = 'sale' AND a.id = 'S' AND a.is_batch
ORDER BY a.line_id;
```

### 2026-12-17 实测结果

macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库，`WRITE_DELAY=0`、`LOCK_TIMEOUT=8000`。同一 JVM 内关闭全部连接，再用 `IFEXISTS=TRUE` 重开。三次运行上述命令得到以下结果。

```text
PASS available=999, request=600+400 denied, no details or slots
PASS hold B failed 23513: both rolled back; retry held 1000 once; UNKNOWN still held
PASS reopened: failed R freed both, late R left S; settle B failed 23513, retry paid 600+400 once
PASS payment lock wait: single 1 rolled back, batch held 1000, single retry denied
PASS payment lock wait: single 1 committed, no partial batch
PASS concurrent AB/BA: both waited on A, B free, one creation and one replay
PASS two positive lines settled 3000000000 cents without int overflow
PASS final reopen: S SUCCESS, two details, total 1000, both slots free
```

- 第二行写入分别触发 H2 检查约束错误 23513。冻结失败后两行都无记录，结算失败后两行都仍未决。独立读连接核对明细、累计和未决号。重开时同号重放保留已成功的 1000 分。
- 另一组实收 1001 分，已退 1 分，第三行再抢 1 分。通过 `INFORMATION_SCHEMA.SESSIONS.BLOCKER_ID` 观察整批等待付款锁。第三行提交后整批被拒，回滚后整批可占 1000 分。另让两个相反行序的同号申请一起等在甲行，此时乙行仍可加锁，最终一笔新建、一笔重放。
- 仅验证真实 H2 本地台账，渠道终态为合成输入。没有实际支付、仓库验收、跨库事务或真实渠道部分成功测试。[进程强停](#crash-recovery)和[提交时断线](#commit-cut)只覆盖原单行流程。

[H2 2.3.232](https://github.com/h2database/h2database/releases/tag/version-2.3.232) · [H2 并发与回滚示例](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/test/db/TestTransaction.java) · [H2 FOR UPDATE](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/res/help.csv) · [JDBC Connection](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html)

<a id="split-refund"></a>

## 一张售后单只有部分商品退成，怎么核账？

**解决什么业务问题？** [一张售后单](../../docs/scenarios/partial-refund-budget.md#h2-split)只有全部商品都能占到额度才受理。渠道分笔处理，甲已退 600 分，乙 200 分结果未知，丙 200 分明确失败。既不能重发甲，也不能因为丙失败就放掉乙的额度。

**建议怎么使用？** 同一付款、各行都是正额、每行一笔且能按子号查清结果时，整单冻结，逐笔确认。代价是整单受理要同时锁多行，还要长期保存每笔身份与终态。只有一次整笔结果时选[统一结算](#batch-refund)。允许部分受理时选[逐行冻结](#shared-payment)。零分件走[退件验收](#zero-cash-return)。若只有付款累计额，无法从两条同额明细中认出成功行，应保留未决并核对原始流水。

### 接入售后受理与查单

1. [schema.sql](schema.sql)适用于新库。保留原付款预算、行归属、实付分和全部申请。分笔模式在 `is_batch=TRUE` 的每行保存非空的 `part_ref`，所有分笔引用在这个库内唯一。统一结算的合并行不填该字段。老库要先核账和迁移，不能把历史同号行猜成分笔申请。示例假设同一渠道、商户和币种，子号从专用命名空间分配，不能复用其他退款的外部号。
2. [BatchRefund.reserveSplit](BatchRefund.java)接收授权后的商品行、件数和子号映射。传空闲自动提交连接，隔离级别为 `READ_COMMITTED`。先按行号排序锁行，再按[共享预算](Verify.java)锁原付款。足额才一起写申请与未决号。原号换序重放返回各行最新状态，子号、行集或件数变化则拒绝。提交后才允许发渠道请求，网络操作在事务外。重复申请或提交异常先查原记录，不能据此重新打款。
3. 查单端在验签并核实渠道、商户、币种及状态含义后，按原付款号、申请号、行号和子号匹配，核对件数、金额。一次 `settlePart` 先锁该行再锁付款，只修改对应子单与订单行。未知与重复终态返回 `false`，调用方还要查看原状态。超时、查无记录和未通过验真均不能当失败。按原来的子退款号限次退避查询，超限转人工，继续占额。
4. 仅确认不会迟到成功的失败才释放本行。确认成功但本地回滚时，换连接核实明细后只补账。若同一子号终态相互冲突，停止自动处置，核查渠道流水及关联申请。失败后再申请需要单独审批，示例用独立的逐行申请 C2 演示，未实现审批、自动重发或跨库冲正。

从空的隔离库执行 [schema.sql](schema.sql)，再写入以下合成数据。付款 `pay` 实付 1001 分，另有 1 分已退历史，四行各一件。运行完整脚本时，程序自行建库并准备数据，无需手工插入。

```sql
INSERT INTO payment_budget (id, paid_cents, prior_refunded_cents) VALUES ('pay', 1001, 1);
INSERT INTO order_line (payment_id, id, total_units, paid_cents)
VALUES ('pay','A',1,600), ('pay','B',1,200), ('pay','C',1,200), ('pay','D',1,1);
```

以下 Java 片段与实验类放在同一默认包，导入 `java.util.List`、`java.util.Map`，用 JDBC 连接 `db` 访问刚才的库。回执为合成输入。

```java
var items = List.of(new BatchRefund.Item("A", 1), new BatchRefund.Item("B", 1),
        new BatchRefund.Item("C", 1));
var refs = Map.of("A", "r1", "B", "r2", "C", "r3");
var group = BatchRefund.reserveSplit(db, "pay", "S", items, refs);
// 生产中先在事务外核实每个子号对应的结果。
BatchRefund.settlePart(db, new BatchRefund.PartResult(
        "pay", "S", "A", "r1", 1, 600, Verify.Result.SUCCESS));
BatchRefund.settlePart(db, new BatchRefund.PartResult(
        "pay", "S", "B", "r2", 1, 200, Verify.Result.UNKNOWN));
BatchRefund.settlePart(db, new BatchRefund.PartResult(
        "pay", "S", "C", "r3", 1, 200, Verify.Result.FAILED));
```

写完后关闭连接并以 `IFEXISTS=TRUE` 重开同一文件库，执行以下查询。A 为 SUCCESS，累计 600 分。B 为 PENDING，未决号 S。C 为 FAILED，累计 0。可用分为 1001 − 1 − 600 − 200 = 200。若此后新增 C2，核账要一起看 C2，不能把订单行的累计值当作 S 的单笔金额。

```sql
SELECT a.line_id, a.id, a.part_ref, a.cents, a.status, l.pending_id, l.refunded_cents
FROM refund_attempt a JOIN order_line l ON l.id = a.line_id
WHERE l.payment_id = 'pay' ORDER BY a.line_id, a.id;
```

### 运行和验收

从仓库根运行。准备 JDK 21、curl、sha256sum 或 shasum 及 Maven Central 网络。[脚本](verify.sh)核对 H2 JAR 的 SHA-256，编译后用临时文件库执行[业务断言](VerifySplit.java)，退出时清理该目录。上面的查询适用于自行调用片段时保留的库。

```sh
sh labs/h2-refund-pending-line/verify.sh --split
```

2026-12-18，macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232，`WRITE_DELAY=0`。关键输出如下。

```text
PASS reserved 600+200+200; swapped IDs and wrong modes rejected; duplicate child 23505 rolled back both rows
PASS after 23513 rollback: two blocked A confirmations, one write, one replay
PASS A SUCCESS 600, B UNKNOWN holds 200, C FAILED releases 200; history=1, available=200
PASS reopen: mixed replay, late C failure left C2 held; B confirmed once, C2 settled once
PASS final reopen: original S paid 800, separate C2 paid 200, pending=0, 1+1000=1001; extra cent denied
```

- 另一张申请第二行复用已有子号触发 23505，两行都未占用。两笔同额回执互换子号、件数或金额错误、跨付款及混用统一结算均被拒绝。
- 在甲的订单行上加 CHECK 令写入失败，23513 后另一连接仍见三行未决。移除故障后，借助 [BLOCKER_ID 检查](VerifyBatch.java)证实两个补账连接都等在甲的行锁上。放行后只有一次写入。
- 关闭全部连接再以 `IFEXISTS=TRUE` 重开，逆序重放原单读回三种状态。新申请 C2 持有丙时重放旧失败，未决号仍为 C2。乙随后确认，丙按新申请结算，重开后成功额共 1000 分，历史 1 分也计入预算，丁再退 1 分被拒。
- 另从新库执行上述初始化 SQL、Java 调用与只读核账，重开后实得 `A/S/r1/600/SUCCESS/null/600`、`B/S/r2/200/PENDING/S/0`、`C/S/r3/200/FAILED/null/0`。
- H2 事务、锁等待、约束失败与重开均实测。分笔结果是合成输入，未验证实际渠道通知、支付到账、分笔流程强停或旧库迁移。

参考 [H2 2.3.232 锁与唯一约束](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/res/help.csv) · [隔离级别](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/docsrc/html/advanced.html) · [事务测试](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/test/db/TestTransaction.java) · [JDBC 连接](https://github.com/openjdk/jdk21u/blob/jdk-21.0.5-ga/src/java.sql/share/classes/java/sql/Connection.java)。

<a id="split-crash"></a>
## 分笔退款入账时进程被杀，重启只剩付款号和售后单号

**解决什么业务问题？** 同一张售后单 S 中，甲已退 600 分，丙明确失败后另获批准申请 C2，乙的 200 分在记账时进程退出。内存里的子号表没了。运维要找出该查哪一笔，不能把同额的丙当成乙，或把整单再发一次。

**建议怎么使用？** [分笔退款](#split-refund)已在本地整单冻结、子号与原行永久绑定时，从原文件库按原付款和批号读取**全部**明细，再筛待查项。只读核账不走可能新建冻结的 `reserveSplit`。若经过迁移或清理，先[核对原审批与子号](#split-identity)。如果渠道只给整单终态，走[统一结算](#batch-refund)。单行强停另见[默认写入延迟的丢失反例](#crash-recovery)。

### 接入和处置

1. 在重启后的对账任务或人工查单入口，用已确认的原库地址、`IFEXISTS=TRUE` 和独立自动提交的 `READ_COMMITTED` 连接。先核对文件、商户和币种归属。使用[现有表](schema.sql)，本例假设新库、冻结时一起保存的明细完整且没有被清理。批号只在同一付款下标识该批，子号在本库唯一。
2. 以 [BatchRefund.inspectSplit](BatchRefund.java) 的一次联表查询读出行、子号、件数、分和状态。只对 `PENDING` 查原渠道子号，未知持续占额。调用方事务、查无此批、统一结算批、少于两行或本批未决状态与行占用不符时停止自动处理。若历史行可能被删，还须拿原申请清单核对完整性，三行丢一行仅凭剩余两行无法证明齐全。
3. [SplitRecovery.pending 和 recover](SplitRecovery.java) 分开检查原始明细和待查子号。下列调用中 `db` 为上述连接。查单时不持数据库锁，不能拿这份快照证明渠道成功。

```java
var snapshot = BatchRefund.inspectSplit(db, "pay", "S");
var refs = snapshot.stream().filter(row -> row.status().equals("PENDING"))
        .map(BatchRefund.Child::ref).toList();
```

4. 查单期间可能已有回执入账。验真并核对渠道、商户、币种，使用独立证据中的付款号、批号、行、子号、件数、金额与结果调用 `BatchRefund.settlePart`。该方法锁行再锁付款，重读原明细。同一终态重放不写，终态冲突停止并人工核查。已核实成功但本地未记账，只补本地账。明确失败后另行批准的新申请有自己的状态，不能由旧回执解冻。

### 从仓库根目录复现

准备 JDK 21 及以上、POSIX shell、curl、sha256sum 或 shasum，以及 Maven Central 访问。用支持强停退出码 137 的环境运行。脚本校验 H2 2.3.232 JAR 的 SHA-256，创建两个临时文件库，退出清理。仅对本次创建的子 JVM 强停。

```sh
sh labs/h2-refund-pending-line/verify.sh --split-crash
```

[子进程](SplitRecovery.java)在同一事务内先确认乙的状态和累计金额已被更新。测试代理只拦截 JDBC 提交边界，分别在真正提交前、提交返回后且业务方法尚未收到结果时发信号。[父进程](CrashRecovery.java)强停子进程并等待其退出，重开原库，用[独立断言](VerifySplit.java)核对申请、行和付款。配置为 `WRITE_DELAY=0;DB_CLOSE_ON_EXIT=FALSE;LOCK_TIMEOUT=8000`。

| 强停点 | 刚重开时 S 的明细 | 要查的子号 | 收到同一可信成功结果后 |
| --- | --- | --- | --- |
| 提交前 | 甲成功、乙未决、丙失败 | 仅乙 r2，未知仍冻结 200 分 | 只补一次 |
| 提交返回后 | 甲乙成功、丙失败 | 空，丙仍是失败 | 不再写入 |

2026-12-21，macOS 26.5 arm64、OpenJDK 25、H2 2.3.232。两次子进程均以 137 退出。核对以下输出，最后一行在两组各出现一次。

```text
PASS BEFORE query=[r2] writes=1 replay=0 conflict=rejected
PASS AFTER query=[] writes=0 replay=0 conflict=rejected
PASS reopen S=800 r3=FAILED C2=200-held history=1 extra=denied other=[x1, x2]
```

再开库，S 确认 800 分，丙的新申请 C2 仍冻结 200 分，加历史 1 分恰好占满实付 1001 分，再申请 1 分被拒。另一笔付款的同号 S 仍有 x1、x2，不混入本单。另验拒绝调用方事务、未决槽缺失、未知批号和统一结算批。只验证文件库、进程强停和本地补账。回执和审批是合成输入，未测实际查单、支付到账、跨库补偿、提交内部中断、掉电或写盘故障。

参考 [H2 写入延迟](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/res/help.csv)、[数据库设置](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/engine/Database.java)、[事务测试](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/test/org/h2/test/db/TestTransaction.java)、[文件连接参数](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/docsrc/html/features.html) 与 [JDK 25 进程强制终止和等待](https://github.com/openjdk/jdk/blob/jdk-25-ga/src/java.base/share/classes/java/lang/Process.java)。

<a id="split-identity"></a>

## 迁移后没有待查子单，能直接结案吗？

**解决什么业务问题？** 售后单 S 有三行。A 成功退 600 分，B 的 200 分未知，C 的 200 分失败后另开 C2。漏掉 B，现存两行都已终结。把 B 和 C 的子号互换，件数、金额、子号集合仍相同，待查对象却从 r2 变成 r3。见[部分退款场景](../../docs/scenarios/partial-refund-budget.md#split-identity)。

**建议怎么使用？** 在迁移验收或离线恢复时暂停该批写入，使用独立保存的原申请和冻结子号映射，先对全批，再筛未决。若原库一直完整且只丢内存列表，直接用[原批查单](#split-crash)即可。没有独立清单时隔离并找回原件，不能从待验表复制一份充当对照。

1. 核实商户、币种、原付款和批号归属。沿用[原表](schema.sql)，使用指向已存在文件的独立自动提交 READ_COMMITTED 连接。调用方提供该批的完整行号、子号、件数、冻结分额。下例在同包使用 [BatchRefund](BatchRefund.java)，其中 db 是上述连接。
2. 从 [VerifyIdentity](VerifyIdentity.java) 的合成审批换成真实归档。逐行核对不依赖输入顺序。缺行、多行、重复号、换绑、改件数或金额就中止，不返回部分名单。先回到已核实的源库或修复迁移流程，再从头比对。不要自动插入、清空占额或重发。
3. 通过时只查原未决子号。结果未知继续占额，明确终态按[分笔结算](#split-refund)调用 settlePart。重复相同成功只入账一次。独立清单不证明退款结果，名单也不锁住后续操作，恢复写入后必须复核当前状态。

```java
var approved = java.util.List.of(
    new BatchRefund.ApprovedChild("A", "r1", 1, 600),
    new BatchRefund.ApprovedChild("B", "r2", 1, 200),
    new BatchRefund.ApprovedChild("C", "r3", 1, 200));
var rows = BatchRefund.inspectApproved(db, "pay", "S", approved);
var pending = rows.stream().filter(row -> row.status().equals("PENDING"))
        .map(BatchRefund.Child::ref).toList();
```

JDK 21 以上、curl、shasum 或 sha256sum、Maven Central 网络。从仓库根执行，脚本下载并校验 H2，结束后清理临时文件。

```sh
sh labs/h2-refund-pending-line/verify.sh --identity
```

2026-12-24，macOS 26.5 arm64、OpenJDK 25、H2 2.3.232，真实文件库关闭后复制三份。仅在两个一次性副本注入错误，另一个干净副本用于恢复验证。两次均输出以下结果。

```text
PASS missing raw pending=[] blocked
PASS swapped raw pending=[r3] blocked
PASS clean query=[r2] paid=800 C2-held=200 replay=0
```

两份坏副本只读核对前后明细一致。干净副本只查 r2，合成成功回执重复提交后重开，原批累计 800 分、C2 冻结 200 分、历史 1 分。另复跑 `--batch`、`--split`、`--split-crash`。未测试真实审批归档、在线迁移、原件与明细共同错误、真实查单或自动修复。

官方参考　[H2 事务测试](https://raw.githubusercontent.com/h2database/h2database/version-2.3.232/h2/src/test/org/h2/test/db/TestTransaction.java) · [隔离级别](https://raw.githubusercontent.com/h2database/h2database/version-2.3.232/h2/src/main/org/h2/engine/IsolationLevel.java) · [文件库](https://raw.githubusercontent.com/h2database/h2database/version-2.3.232/h2/src/docsrc/html/features.html)

<a id="split-cutover"></a>
## 子号金额没变，迁移时却丢了未决状态

[分笔退款迁移](../../docs/scenarios/partial-refund-budget.md#split-cutover)中，冻结清单不含后来发生的状态变化。若要证明目标库保留了源库停写时的待查项，在恢复任务之前用 [BatchRefund.inspectCutover](BatchRefund.java) 做一次只读验收。

1. 暂停该付款相关写入，等在途事务结束。独立保存源库的付款号、批号和全批子号状态，不能从待验库反推。沿用[原审批清单与连接要求](#split-identity)。同包调用示例如下，状态为合成输入，实际接入时必须核实来源与停写批次。
2. 原申请、状态清单都一致才从返回值筛选未决。缺少可信快照、身份不符、重复子号、未知状态或任一差异均停下核查，不按差异自动补发。核实原件后重做迁移，再对整批验收。
3. 恢复写入后不再拿旧快照判断新结果。按原子号复查，未知继续占额，已核实结果走原结算事务。没有实现跨库锁或快照采集，调用方必须保障停写。相同错误若已存在于两端，本检查无法识别。

```java
var cut = new BatchRefund.Cutover("pay", "S", java.util.List.of(
    new BatchRefund.FrozenStatus("r1", "SUCCESS"),
    new BatchRefund.FrozenStatus("r2", "PENDING"),
    new BatchRefund.FrozenStatus("r3", "FAILED")));
var pending = BatchRefund.inspectCutover(db, "pay", "S", approved, cut).stream()
    .filter(row -> row.status().equals("PENDING")).map(BatchRefund.Child::ref).toList();
```

从仓库根目录执行 `sh labs/h2-refund-pending-line/verify.sh --identity`。2026-12-25，macOS 26.5 arm64、OpenJDK 25、H2 2.3.232，[文件库测试](VerifyIdentity.java)两次通过，新增及相关输出如下。

```text
PASS lost raw pending=[] blocked
PASS stale cut blocked, updated cut pending=[]
PASS clean query=[r2] paid=800 C2-held=200 replay=0
```

错误副本同步改掉 B 的状态和占位后，单验身份会放行空名单。新检查拒绝且明细未变。干净副本入账后，旧快照被拒，更新的合成快照通过，C2 仍冻结 200 分。另跑 `--batch`、`--split`、`--split-crash` 通过。未联调真实审批、迁移平台或渠道。

<a id="receipt-padding"></a>
## 零分退件的验收单号带空格，为什么唯一约束没有挡住？

[部分退款](../../docs/scenarios/partial-refund-budget.md#receipt-padding)中，tiny/A 已凭 receipt-A 确认两件。旧版给另一行 declined/A 提交同号加尾空格，H2 VARCHAR 存下不同值，第二次验收竟然成功。此例约定验收单号在本库内独占且首尾不允许空白。

在 [Verify.java](Verify.java) 的 ReturnEvidence 构造时检查首尾码点，按 Character.isWhitespace 或 isSpaceChar 拒绝，保留内部字符和大小写。不要静默修剪后自动通过。输入错误先核对来源，暂留 AWAITING_RETURN。精确复用由 UNIQUE 拦截，遇到 23505 回查原归属，不能换号绕过。同一申请相同决定与凭据重放不再计件，冲突转人工。历史数据若已有多种写法，先按仓储原单核账，避免直接合并。

按文首依赖运行[切换申请与重开核账](ZeroCash.java)及相关回归：

~~~sh
sh labs/h2-refund-pending-line/verify.sh --zero-cash
sh labs/h2-refund-pending-line/verify.sh
sh labs/h2-refund-pending-line/verify.sh --shared-payment
~~~

2026-12-28，macOS 26.5 arm64、Corretto 21.0.5、H2 2.3.232。零分用例三次均有以下输出：

~~~text
PASS 4 padded receipts refused, declined/A still awaiting return, credited=0
PASS reused receipt 23505, rejection changed no totals, B=0 and C=1 cent
~~~

前空格、尾空格、前制表符、尾不换行空格分别被拒绝。另一连接核对原凭据未变，新申请仍待验且累计 0 件 0 分。随后按独立拒收凭据结案，重开核账两行各 3 件 1 分，未决现金为零。基线和共享付款预算回归通过。真实本地 JDBC 事务，仓储验收及渠道结果由测试提供。未验证外部验真、跨库竞争或绕过 Java 直接写表。

[H2 VARCHAR 源码](https://raw.githubusercontent.com/h2database/h2database/version-2.3.232/h2/src/main/org/h2/value/ValueVarchar.java) · [官方 SQL 测试](https://raw.githubusercontent.com/h2database/h2database/version-2.3.232/h2/src/test/org/h2/test/scripts/datatypes/varchar.sql) · [JDK 21 字符判断](https://raw.githubusercontent.com/openjdk/jdk21u/master/src/java.base/share/classes/java/lang/Character.java)

<a id="busy"></a>
## 退款等付款锁超时，原号重试还能用原来的余额吗？

必须重新算。单机 H2 在渠道调用前用 [reserve](Verify.java) 先锁商品行再锁付款。若等待付款锁时收到 [50200](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java)，回滚整个本地事务并关闭连接。不能从错误码推断渠道结果。若提交或发送结果不明，先走[查原申请](#commit-cut)。

在新连接核实本地未建单且确认未发送后，用同一行、同一申请号和件数限次退避重试。重新持锁读取额度，其他申请未决时继续扣减可用额。余额不足就停止，等权威结果确认失败释放额度后再评估。不要在事务中等待渠道，也不要更换申请号。

[实测程序](VerifyBusy.java)用独立连接持有付款锁，将 [LOCK_TIMEOUT](https://h2database.github.io/html/commands.html#set_lock_timeout) 设为 250 毫秒以复现冲突。实付 1000 分，历史已退 1 分。B 等锁失败后，第三连接在 B 连接关闭前已能锁住商品行，且无申请、无冻结。关库重开，A 抢先占 1 分，B 需要 999 分而仅剩 998 分。输入 A 已失败的合成结果后，B 重试和重放总共只冻结一次。

2026-12-29，macOS 26.5 arm64、Corretto 21.0.5、H2 2.3.232 文件库。仓库根运行：

```sh
sh labs/h2-refund-pending-line/verify.sh --busy
sh labs/h2-refund-pending-line/verify.sh --shared-payment
sh labs/h2-refund-pending-line/verify.sh
```

网络慢时可先将 H2_JAR 环境变量设为已有 h2-2.3.232.jar 的绝对路径。[脚本](verify.sh)复制到临时目录后按同一固定摘要核对，校验失败即退出。指定本地包两次实测输出一致：

```text
h2.jar: OK
50200: B absent, line unlocked, held=0
reopen: prior=1 A=1 available=998 B=999 rejected
A failed: B replayed, held=999 once, available=0
CLEANUP: wrapper removes H2 JAR, compiled classes and isolated file database
```

共享付款及基础回归通过。未测真实支付渠道、自动重试调度、锁超时后的跨机恢复或 MySQL 错误码。

<a id="missing-pointer"></a>
## 恢复后未决标识丢了，怎样避免重复占件？

适用于同库保存订单行和退款申请、所有写入方先锁行的服务。继续使用稳定的原申请号。新号进入 [reserveCents](Verify.java) 时，先按原规则检查件数、金额与行标识，再查询该行是否还有 PENDING 或 AWAITING_RETURN。发现任何一条就抛错回滚。[多行受理](BatchRefund.java)复用同一检查。沿用 READ_COMMITTED 和[行锁](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/res/help.csv)，增加一次按行查询，未测长历史下的开销。

在 JDK 21 环境沿用本页 H2 依赖，从仓库根运行[恢复测试](VerifyOrphan.java)。

```sh
sh labs/h2-refund-pending-line/verify.sh --orphan
```

2026-12-30，macOS 26.5 arm64、Corretto 21.0.5、H2 2.3.232。测试主动清空两个行标识再关闭重开，模拟不完整恢复。旧代码接受了第二笔 333 分。修改后独立连接核对申请总数仍为 2，三行累计未动。

```text
reopened: cash, zero and batch blocked; original attempts: 2
A failed after reconciliation; B replay: 333 cents pending
```

初版测试已知原单 A，手工恢复其标识并注入确定失败结果。当前脚本改走[审批核对](#restore-pointer)，随后 B 可冻结 333 分，重复提交仍是同一笔。零分退件仍待验收。实际处理先停写、核实原始凭证与外部结果，不能依据待修数据猜测归属。未知时继续冻结，已成功时按原号入账。未调用支付或仓储系统，未验证两表同时丢失后的自动修复。返回[部分退款](../../docs/scenarios/partial-refund-budget.md#missing-pointer)。

<a id="restore-pointer"></a>
## 只补回未决关联，怎样避免重复冻结？

先暂停相关写入，保留原库与独立凭证。只处理原行标识缺失、其余账本已核对的单行正额退款。把独立审批中的付款号、行号、申请号、申请前行快照、件数与分数交给 [RestorePointer.restore](RestorePointer.java)，使用独占自动提交连接和 READ_COMMITTED。

1. [锁定订单行](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/res/help.csv)，核对付款归属、快照及原分摊。所有未决记录中必须仅有这一笔，包含待验收退件和批次子单在内的其他候选都会阻断恢复。
2. 再锁付款，原申请已占预算，新增占用按零核查。只写空标识，返回 true。相同关联重放返回 false。遇到冲突保留原记录转人工核账。锁忙或提交结果不明时重新读取并用同一审批复核，不改号重发。
3. 恢复后仍是 PENDING。按原渠道号核实结果，再走既有结算。原申请缺失、零分和批次不适用。本例不校验凭证来源、不重建整本流水，也不代替对账。

2026-12-30，macOS 26.5 arm64、Corretto 21.0.5、H2 2.3.232。沿用[上节命令](#missing-pointer)运行 [VerifyOrphan](VerifyOrphan.java)，新增输出如下。

```text
wrong identity, amount, ambiguity and short budget blocked
A restored once at exact budget; 333 pending, B blocked
```

测试注入错号、错付款、金额差一分、两个同额候选及仅剩 332 分的预算。拒绝后标识仍为空。可用上限恢复到 333 分后只关联一次，换连接重试仍冻结 333 分。模拟 A 最终失败后 B 占用该行，旧审批不能覆盖 B。测试中删除额外候选仅用于撤掉人为故障，线上保留全部凭据。返回[场景](../../docs/scenarios/partial-refund-budget.md#restore-pointer)。
