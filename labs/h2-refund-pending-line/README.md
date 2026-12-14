# JDBC + H2：退款未决时不提前计算下一笔

## 解决什么问题，怎么使用

**解决什么业务问题？** 商品行 3 件、优惠后实付 10 元。A 先退 1 件，冻结 3.33 元，但结果不明。如果这时按 A 已成功算 B 的 2 件退款，B 是 6.67 元。若 A 后来失败，单独退两件应为 6.66 元。还要防止本地写入失败后只改了退款状态，订单行却仍卡在未决。

**建议怎么使用？** 单机 H2 用一个短事务保存原申请 ID、冻结金额和订单行未决标识。结果未知就挡住下一笔。核实渠道结果后，再用一个短事务一起更新申请状态与订单行累计值。两个入口都使用独占的自动提交连接，[本地写入失败后按阶段恢复](#transaction-recovery)。

准备 JDK 21、curl 和 Maven Central 网络。从仓库根目录运行：

```sh
sh labs/h2-refund-pending-line/verify.sh
```

H2 2.3.232 和 Java JDBC 用真实数据库执行事务，支付渠道结果由合成测试提供；不连支付接口或线上库。脚本在独立临时目录下载固定版本 JAR、编译示例，退出清理 JAR 和 classes，不使用共享 Maven 缓存。

## 在哪里接入

1. 创建 [订单行和退款请求表](schema.sql)。读结算时已确定的行实付整数分、原件数、确认件数与金额，不重新计算历史优惠。新退款分额用 `floor(行实付分 × 新累计已退件数 / 原件数) - 已确认退款分`。
2. 以订单行主键 `SELECT ... FOR UPDATE` 锁住同一行。重复 ID 先核对件数，返回原金额；同 ID 改参数则拒绝。其他申请遇到未决槽不得新建；空槽才写本次冻结金额和未决 ID，提交后释放数据库锁。渠道请求、重试或查询放在事务外，重试沿用原 ID 与金额。
3. 结果不明保持未决，最终确认才在事务内结算或释放。重复成功不再累计。实际使用需依据所接产品的状态语义，不用查询成功的返回码替代退款确认。此例只验证一行的策略；若多个商品行、运费或其他退款共用原付款，还要给付款级额度单独设限。

## 如何核对

| 隔离测试 | 实际结果 |
| --- | --- |
| A 未提交时 B 也开始执行 | 独立读连接看不到未提交 A；之后 B 因已存在未决 A 不能新增 |
| A 不明后确认失败 | 重试同 ID 仍为 333 分；B 只冻结 666 分，重复确认不重复累计；最后一件 334 分 |
| A 不明后确认成功 | B 冻结 667 分，最后累计恰好 1000 分 |

只测本机 H2、两条写连接的受控交错、第三条读连接与单行状态。未在 MySQL、支付渠道、共享付款总账或真实超时中验证。

<a id="transaction-recovery"></a>
## 冻结或结算写到一半报错，怎么恢复？

[Verify.java](Verify.java) 的 `reserve` 和 `settle` 都通过 `inTransaction` 管理事务。旧写法只捕获 `Exception`，漏掉了 [AssertionError](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/AssertionError.html)。在冻结的两条 SQL 执行后触发断言，方法抛错，另一条连接却读到 `pending_id=A` 和 `PENDING/333`。原因是 `finally` 中切回自动提交会提交当前事务。见 [JDBC 模式切换约定](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html#setAutoCommit%28boolean%29)和 [H2 2.3.232 实现](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/jdbc/JdbcConnection.java)。

入口先检查 `autoCommit`。传入已有手动事务就拒绝，调用方仍可自行回滚。使用框架托管事务时，让事务管理器统一控制边界，勿直接套用这个自行提交的封装。在示例事务内，遇到 SQL 异常、运行时异常或 `Error` 时尝试回滚并重新抛出原异常。只有提交或回滚正常返回后才切回自动提交。

| 已知情况 | 先用独立连接核对 | 下一步 |
| --- | --- | --- |
| A 冻结提交前失败，已回滚且未向渠道发送 | 无 A 记录，未决标识为空，已退 0 件 0 分 | 原 ID、原件数重新申请。只有冻结提交后才能发送 |
| A 已冻结，更新成功状态后在订单行入账前失败，已回滚 | A 仍为 `PENDING/333`，未决标识为 A，已退 0 件 0 分。B 被挡 | 依据同号已核实的成功结果重试本地结算，不再发起退款。重复确认不增加累计值 |
| 渠道结果未知 | A 继续占用未决槽 | 向渠道查原号，不能用本地回滚推断渠道失败 |

若提交报错，或提交后恢复连接模式报错，交易可能已经生效。回滚失败时不再切换模式。丢弃状态不明的连接，换连接按原号核对两表和渠道证据，无法判定时保留额度转人工。此次没有注入提交、回滚或连接重置本身的故障。

**2026-12-14 实测** 在 macOS 26.5 arm64、JDK 21.0.5、H2 2.3.232 上从仓库根目录运行 `sh labs/h2-refund-pending-line/verify.sh`。内存库的 `verifyRollback` 在冻结两次写入后、结算第一次写入后分别抛出断言错误。另由测试连接在事务外加临时 CHECK 约束，让第二次写入真实失败（[H2 错误码 23513](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java)）。核对回滚状态后移除约束，再重放同一合成成功结果两次，只有首次入账。调用方另插入一条未提交行，两个入口均拒绝，原连接仍可读，独立连接不可见，调用方回滚后消失。

```text
PASS reserve rollback: no A, no pending, confirmed=0/0
PASS SQLSTATE 23513: line rejected, A still PENDING, confirmed=0/0
PASS settle rollback: A=333 PENDING blocked B, replay once, B=667, confirmed=3/1000
PASS caller transaction: both refused, private write preserved until caller rollback
```

同日也回归了下方 `--restart` 正常关闭重开路径。异常注入仅覆盖内存库，未测框架托管事务、进程强杀或真实渠道。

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

[H2 锁与事务](https://h2database.github.io/html/features.html#locking) · [JDK 21 JDBC Connection](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html) · [累计金额实验](../jdk-biginteger-partial-refund/README.md)

[部分退款业务场景](../../docs/scenarios/partial-refund-budget.md) · [场景索引](../../docs/scenarios/README.md)
