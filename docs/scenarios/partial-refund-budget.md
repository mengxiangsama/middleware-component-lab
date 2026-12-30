# 一笔付款多次部分退款：不能退超实付

**解决什么业务问题？** 同一笔付款实付 99.99 元，不同商品行同时申请退 60.00 和 40.00 元，单看两条申请都合法，但合计超出一分钱。如果已发出的 60.00 元退款超时不明，也不能把额度提前释放给另一条申请。

**建议怎么使用？** MySQL 同库时，按**原付款**加锁成一个短事务，先做申请幂等和额度预占；网络调用放在事务外。可用额度 = 实付金额 − 已确认成功 − 处理中或结果未知。未知状态保留额度和原渠道退款单号；只有对上的权威终态才更新成功或释放。金额统一用整数分。行显示空闲但仍有未决申请时查[恢复后重复占件](#missing-pointer)。若按件计算得到 0 分，先确认[本地退件规则](#zero-cash-return)。

| 方案 | 适合什么情况、主要取舍 | 证据 |
| --- | --- | --- |
| MySQL 已确认退款展示 | 同毫秒累计和跨页期初；只读，不做预算裁决 | [逐笔窗口实测](#refund-running-window) |
| MySQL InnoDB 锁原付款 + 退款申请台账 | 多条商品行共享一笔付款，需要统一上限；同一付款的额度操作串行，不同付款不必共锁。依赖所有写路径遵守同一把原付款锁。 | [可运行示例与证据](../../labs/mysql-partial-refund-budget/README.md) |
| MySQL 商品行实付快照 + 原付款预算 | 限品券叠整单活动后，按结算行实付分次按件退；先防同一行未决和超件数，再防原付款超额。 | [商品部分退款联调](../../labs/mysql-partial-refund-budget/README.md#line-allocation)：三行实付守恒、退款分次尾差、真实行锁与非渠道状态验证。 |
| 单机 H2 同一张售后单分笔确认 | 受理须整单冻结，每行有独立退款号和结果。要保存各行映射与状态 | [子单核账与失败处理](#h2-split)、[强停后找回待查子号](#h2-split-crash)，真实台账、合成回执。 |
| 单机 H2 同一张售后单合并多行 | 同一付款下各行都是正额，要求在本地整单受理，统一确认终态 | [整单冻结和结算](#h2-batch)，多行锁定，不处理渠道部分成功。 |
| MySQL 同库零分退件 | 允许先收货后按累计件数退尾差。要有稳定的单笔验收凭证，所有写入口共用原付款锁。 | [零分与现金分账核对](#mysql-zero-return) |
| 单机 H2 付款锁 + 零分退件 | 两个商品行同用一笔付款，需要按验收记零分件数，并让未知现金退款继续占额 | [锁竞争、历史退款与重开对账](#h2-shared-payment)、[等锁超时重试](#busy)，逐行申请，未接真实支付渠道。 |
| 订单行未决槽 + 累计分摊 | 同一行按数量退款，下一笔金额依赖上一笔实际成功数量，不能用付款总额度代替这条规则。 | [H2 未决门禁及正常进程重开](../../labs/h2-refund-pending-line/README.md) · [进程强停后核账](#h2-crash) · [提交断线后核账](#h2-commit-cut) · [JDK 整数尾差](../../labs/jdk-biginteger-partial-refund/README.md)。H2 与 JDK 分别实测。已有 MySQL 时优先看同库联调。 |

接入路径：售后服务用已授权的购买记录确定行金额和内部稳定申请 ID → MySQL 校验原付款并预占 → 渠道适配器在事务外使用原渠道退款 ID 请求或查询 → 适配器验真、核对交易号、退款号、币种、金额及真实终态 → 事务更新台账。超时或查询成功但业务结果仍未知，不释放、不换号重发；不同证据或两个互斥终态冲突，保留状态交由对账。

2026-12-08 使用真实 MySQL 8.0.46/InnoDB 对并发、超限一分、原号重放、结果未知、回滚和终态冲突实测。退款结果为合成证据，未联系支付服务，也没验证到账、签名、网关错误码或跨库流程。与[支付回调重复](payment-notify-idempotency.md)和[未付关单](order-unpaid-timeout.md)是不同业务门槛。

<a id="zero-cash-return"></a>
## 三件一共付了一分，先退两件分到零分，怎么处理？

**解决什么业务问题？** 先退 2 件，累计向下取整得到 0 分。若把零分当作渠道已成功，退件还没验收就会消耗两件。若完全不记，最后一件又可能分不到应退的 1 分。

**建议怎么使用？** 仅当业务允许零分退件、同一行按相同规则分摊且能取得可信的最终验收结果时，才采用本地退件路径。未决期间暂停这行下一笔。接收后只加件数，拒收不加件数，两者都要留凭据。没有可靠凭据时保留未决并核对原申请。

| 需求 | 选择与边界 |
| --- | --- |
| 只算每次金额 | [JDK 累计分摊](../../labs/jdk-biginteger-partial-refund/README.md)可以算出 0 和 1，没有验收或入账能力。 |
| 单机台账需要记零分件数 | [H2 验收路径与实测](../../labs/h2-refund-pending-line/README.md#zero-cash-return)按订单行串行，独立记录零分终态，代价是同一行必须等本次定案。 |
| 单机 H2 多行共享原付款额度 | [付款锁和分行验收](#h2-shared-payment)分别核算现金与件数，要求所有现金申请都经过同一台账。 |
| MySQL 多行共享原付款额度 | [按件分摊](../../labs/mysql-partial-refund-budget/README.md#line-allocation)默认拒绝零分。明确允许时，启用[MySQL 本地验收](#mysql-zero-return)，同一付款下的现金申请仍受总额限制。 |

在[台账表](../../labs/h2-refund-pending-line/schema.sql)上由售后调用 [reserve](../../labs/h2-refund-pending-line/Verify.java)。`AWAITING_RETURN` 要按原申请核对验收，不能发起现金退款。验真后调用同文件的 `decideReturn`。普通退款只处理 `PENDING` 且金额为正的申请。迟到的旧验收回放不能清除新申请，同一凭据绑定别的申请或出现互斥结果时转对账。

运行 `sh labs/h2-refund-pending-line/verify.sh --zero-cash`，见[运行入口](../../labs/h2-refund-pending-line/verify.sh)和[并发及重开核账](../../labs/h2-refund-pending-line/ZeroCash.java)。2026-12-16 在 macOS arm64、JDK 21.0.5、H2 2.3.232 实测。首笔接收 2 件后累计 2 件 0 分，末件成功后合计 3 件 1 分。拒收路径同样守住总额。验收凭据和渠道结果均为合成输入，未对接真实仓储或支付系统。

<a id="mysql-zero-return"></a>
## MySQL 三件实付一分，先收两件后怎样保住末件的一分？

**解决什么业务问题？** 前两件按累计比例取整为 0 分。仓库未验收就计件会提前放行末件，验收后不记件又会一直算成零。另一行的现金退款结果未知时，还要防止整笔付款超退。

**建议怎么使用？** 只有业务允许零分退件且每笔申请有可信的最终收货凭证，才开启本地验收。默认遇零分停下，不建现金退款。同一商品行只能有一笔未决。只有单机 H2 的项目见[H2 付款锁方案](#h2-shared-payment)，只做试算可看[JDK 算法](../../labs/jdk-biginteger-partial-refund/README.md)。

1. 在[付款和现金账](../../labs/mysql-partial-refund-budget/schema.sql)及[结算行快照](../../labs/mysql-partial-refund-budget/line-schema.sql)上，所有写入口先锁原付款。售后用 [reserve_line](../../labs/mysql-partial-refund-budget/line_allocation.py) 按申请号核对行与数量。零分待验不进[现金派发队列](../../labs/mysql-partial-refund-budget/dispatch_recovery.py)，原号即使拒收后也不能改为现金申请。
2. 仓储适配器核实凭证后调用 [decide_return](../../labs/mysql-partial-refund-budget/zero_return.py)。验收增加有效件数，拒收原件数不变，重新申请换号。原号原凭证同结论可重放，改凭证、串单或反向结论转核对。超时重连先读原申请。
3. 末件按累计件数算出 1 分后再查付款可用额。余额不够就暂停，未知不释放。用[现金结算](../../labs/mysql-partial-refund-budget/run_lab.py)核对原渠道终态。如果 Python 开启优化后返回 `applied` 却仍见 `HELD`，先复核原号及账本。旧逻辑曾把 SQL 放进断言，修复后按受影响行数判定，不能据本地漏记重发退款。

在仓库根运行 `sh labs/mysql-partial-refund-budget/verify-zero.sh`。需要 Python 3、pip、本机 Docker 和指定镜像。见[镜像、步骤和 SQL 实测](../../labs/mysql-partial-refund-budget/README.md#mysql-zero-return)、[运行入口](../../labs/mysql-partial-refund-budget/verify-zero.sh)与[并发及重放验收](../../labs/mysql-partial-refund-budget/verify_zero.py)。2026-12-18，macOS arm64、MySQL 8.4.13。两个连接竞争验收和拒收只计两件，现金申请和派发任务均为零。另有 999 分和 1 分未决时末件申请被拒，后者明确失败才放行。仓库与渠道回执均为合成输入，未验真实验签、到账或跨库交付。

<a id="h2-shared-payment"></a>
## 一行退件分到零分，另一行退款结果未知，还能退最后一分钱吗？

**解决什么业务问题？** 实付 1000 分。甲行三件共 1 分，乙行一件 999 分，另有一笔不在当前申请明细中的历史退款 1 分。甲行先退两件分到 0 分。如果乙行的 999 分仍在处理中，两行各自没超上限，再退甲行最后 1 分就会超出原付款。

**建议怎么使用？** 已经使用单机 H2、能完整核对同一付款的历史退款和全部未决申请时，分开控制退件数量与现金余额。允许零分退件就[按验收记件](#zero-cash-return)。现金不足时暂停这一笔并核账，不改小申请金额。已有 MySQL 的服务优先用[同库付款预算与零分验收](#mysql-zero-return)。

1. 在[付款、订单行与申请表](../../labs/h2-refund-pending-line/schema.sql)固定每行归属。可用分 = 实付分 − 明细外已确认退款分 − 全部行的成功分 − 全部行的未决分。历史金额不能重复扣除。
2. 售后调用 [reserve](../../labs/h2-refund-pending-line/Verify.java)，按行和原申请号判重。零分只等本行验收。正额要再锁原付款，在锁内重新汇总。这个逐行入口每笔事务修改一行，提交后才对外请求。需整单处理时改用[合并申请](#h2-batch)。
3. 结果未知时继续占额。明确失败并成功提交本地结算后才释放额度。成功退款清除行上的未决号，金额仍计入总额。锁等待超时要查原申请后再试，不能据此认定对方退款失败。

从仓库根运行 `sh labs/h2-refund-pending-line/verify.sh --shared-payment`。见[并发与重开断言](../../labs/h2-refund-pending-line/SharedPayment.java)及[依赖、核账 SQL 与输出](../../labs/h2-refund-pending-line/README.md#shared-payment)。

2026-12-16，macOS arm64、OpenJDK 21.0.5、H2 2.3.232。实测历史已退 1 分加乙行未决 999 分时，甲行两件零分验收成功，末件被拒。重开后乙行成功仍挡住末件。乙行冻结回滚或结算为失败后，甲行可退 1 分。未接真实仓储、支付渠道或跨库账本。

<a id="h2-batch"></a>
## 一张售后单同时退两条商品行，怎样避免只退了一半？

**解决什么业务问题？** 甲行应退 600 分，乙行应退 400 分，原付款仅剩 999 分可退。逐行提交会先占住甲行。若要求整张售后单一起受理，应当两行都不冻结。

**建议怎么使用？** 单机 H2、同一笔付款、所有行均为正额且只会有一个整笔终态时，先在本地一起冻结，核实渠道结果后再一起结算。代价是同时持有多行锁。各行独立处理时选[逐行共享付款额度](#h2-shared-payment)。含[零分退件](#zero-cash-return)时另行验收。渠道可能部分成功且能逐笔核实时，选[分笔结算](#h2-split)。

- 使用[新库结构](../../labs/h2-refund-pending-line/schema.sql)。售后入口调用 [reserveBatch](../../labs/h2-refund-pending-line/BatchRefund.java)，按固定顺序锁完商品行，再锁付款、检查整单明细和可用额。相同付款与申请号换序可重放，改件数或换行拒绝。未知状态保留全部占用，确认结果后用 `settleBatch` 同时入账或释放。若结算回滚，按原号核对后只补本地账。
- JDK 21、curl、shasum 或 sha256sum 和 Maven Central 网络。运行 `sh labs/h2-refund-pending-line/verify.sh --batch`，见[两连接核账与并发断言](../../labs/h2-refund-pending-line/VerifyBatch.java)和[接入代码、核对 SQL 与输出](../../labs/h2-refund-pending-line/README.md#batch-refund)。
- 2026-12-17，H2 2.3.232 文件库实测。余额差 1 分时两行都未占用。足额时第二行写失败可整批回滚，换序并发只创建一次，重开后成功明细为 600 和 400 分。仅本地事务，未验真实渠道到账、整批强停、跨库补偿或混合零分申请。

<a id="h2-split"></a>
## 一张售后单退三行，一笔成功、一笔未知、一笔失败，能把整单重退吗？

**解决什么业务问题？** 甲已退 600 分，乙 200 分还在查，丙 200 分明确失败。重退整单可能重复打款，整单释放会把乙还在占用的额度让给其他商品。两笔 200 分也不能只靠金额认领。

**建议怎么使用？** 整单必须一起受理、每行都是正额且渠道支持独立子退款号和逐笔终态时，先在同一 H2 事务冻结全部行，提交后再逐笔核对。按原付款、申请、商品行和固定子号找明细，再比件数与分值。若渠道只给一个整笔终态，用[统一结算](#h2-batch)。若各行可独立受理，[逐行申请](#h2-shared-payment)持锁更少。只有累计金额时保留未决，等待逐笔证据。

- 售后受理调用 [reserveSplit](../../labs/h2-refund-pending-line/BatchRefund.java)。在[新库](../../labs/h2-refund-pending-line/schema.sql)保存全套行与子号，行锁按固定顺序取得，再锁原付款。重放只能读原结果，不能换子号或删行重算。
- 查单任务拿到可信结果才调用同文件的 `settlePart`。成功只记一次，未知保留本行冻结，明确且不可逆的失败只释放这一行。对已核实成功的子单，写库失败只重试本地结算。终态冲突要停下核查。若要再退失败行，须另行批准新申请，旧回执不能清掉新申请。
- JDK 21、curl、sha256sum 或 shasum，能访问 Maven Central。运行 `sh labs/h2-refund-pending-line/verify.sh --split`。见[调用、核账 SQL 与输出](../../labs/h2-refund-pending-line/README.md#split-refund)、[脚本](../../labs/h2-refund-pending-line/verify.sh)及[跨连接与重开断言](../../labs/h2-refund-pending-line/VerifySplit.java)。

2026-12-18，macOS arm64、OpenJDK 21.0.5、H2 2.3.232 文件库。实付 1001 分，另有 1 分历史退款。混合结果后剩 200 分可用。乙确认成功，丙新申请单独成功，原单共退 800 分，新申请退 200 分，再退 1 分被拒。只测本地账本，回执和另行批准均为合成输入。未接真实支付、跨库补偿或外部冲正。

<a id="h2-split-crash"></a>
## 分笔退款补账进程被杀，子号清单丢了，哪些款还要查？

**解决什么业务问题？** 同一张售后单有成功、未知和失败三种结果。乙的 200 分入账时进程退出，只剩原付款号和售后单号。丙也是 200 分，失败后另有一张新申请。怎样避免查错子号或重复入账？

**建议怎么使用？** 单机 H2 已按[分笔模式](#h2-split)完整保存行与子号时，重启查单入口先用 [inspectSplit](../../labs/h2-refund-pending-line/BatchRefund.java) 按原付款和批号只读全部明细。只查未决子号，未知保留冻结，核实结果后复用同文件的 `settlePart`。同结果重放不写，冲突停下核查。空待查清单仍可能包含失败。查不到原批或怀疑明细缺失时先[核对原申请](#split-identity)，不能重建或重发。若是首发时不确定渠道是否收到，另看[首发断点](#dispatch-crash)。只给整单结果时选[统一结算](#h2-batch)。

- JDK 21 及以上、curl、SHA-256 校验工具与 Maven Central 网络。在仓库根运行 `sh labs/h2-refund-pending-line/verify.sh --split-crash`。见[接入和核对输出](../../labs/h2-refund-pending-line/README.md#split-crash)、[强停与重开断言](../../labs/h2-refund-pending-line/SplitRecovery.java)。
- 2026-12-21，macOS 26.5 arm64、OpenJDK 25、H2 2.3.232 文件库，`WRITE_DELAY=0`。提交前强停只查 r2，补账一次。提交返回后强停无需再补。两组再次开库，原单成功 800 分，丙的另单仍冻结 200 分，历史 1 分，再退 1 分被拒。只测本地恢复，查单结果为合成输入，未验证支付渠道、掉电或写盘故障。

<a id="h2-refund-basis"></a>
## 上次退款少记一分，能让下一笔自动补上吗？

**先停下新申请，核对旧账。** 同价商品按累计件数向下取整时，3 件实付 1000 分，已退 1 件应记 333 分。若实际已退 333 分、订单行只记 332 分，直接相减会让第二件错退 334 分。若误记成 666 分，还会把现金退款错分到[零分退件](#zero-cash-return)。

在 [H2 新申请入口](../../labs/h2-refund-pending-line/Verify.java) 锁行后、占款前核对累计值。不符时保留原账，查清成功回执和退件记录，经授权纠正后按原号重试。已有未决先[按原号核账](#h2-transaction)。若历史逐件定价不同，应核原始分摊明细，不能强套均摊规则。

[运行与核对](../../labs/h2-refund-pending-line/README.md#refund-basis) · [执行脚本](../../labs/h2-refund-pending-line/verify.sh)。2026-12-25 本机 H2 2.3.232 实测三种错账均未冻结新申请，恢复后末件退 334 分。未联调渠道或自动修账。

<a id="h2-transaction"></a>
## 退款冻结报错却占了额度，或结算只改了申请状态，怎么重试？

单机 H2 按件退款时，用两个本地短事务分别处理冻结和结算。售后入口在 [`reserve`](../../labs/h2-refund-pending-line/Verify.java) 内一起写申请和未决标识。仅正额退款在提交后走渠道，[零分申请](#zero-cash-return)等退件验收。查单确认后，`settle` 一起写申请终态、累计件数和金额并清掉未决标识。两处都需要独占的自动提交连接，拒绝接管调用方事务。多个商品行共用一笔付款时，另验[付款额度保护](#h2-shared-payment)。

从仓库根用 JDK 21、curl 和 Maven Central 网络运行 `sh labs/h2-refund-pending-line/verify.sh`。2026-12-14 在 H2 2.3.232 和 JDK 21.0.5 上用独立连接核对了以下结果，见[异常注入、输出与恢复边界](../../labs/h2-refund-pending-line/README.md#transaction-recovery)。

- 冻结提交前断言失败并回滚，两表都没有 A 的冻结痕迹。确认未发出后可沿用原号重试。
- A 已冻结 333 分。结算时断言失败或订单行更新违反 CHECK 约束（H2 报 23513），回滚后 A 仍为 `PENDING`，已退 0 分，B 不能申请。对同一已核实的成功结果重放本地结算两次只计一次，B 随后退 667 分，总计 3 件 1000 分。
- 手动事务中的未提交行仍由调用方控制。若提交结果不明，换连接核账。若渠道结果不明，保留额度查原号，不能据本地异常再次打款。此处渠道结果为合成输入，进程强停见[文件库核账](#h2-crash)。

## 单机 H2 退款台账，正常重启后怎样接着处理？

已有 Java/H2 单机工具可用 [文件库恢复例程](../../labs/h2-refund-pending-line/README.md)保留订单行未决槽、原申请 ID 与冻结金额。持久化位置和事务逻辑见 [`Verify.java`](../../labs/h2-refund-pending-line/Verify.java)，运行：

```sh
sh labs/h2-refund-pending-line/verify.sh --restart
```

需要 JDK 21+（包含 javac）、curl 和 Maven Central 网络。脚本在独立临时目录下载 H2 2.3.232，编译到临时 classes，并由不同子 JVM 依次打开同一绝对路径文件库。只有首阶段初始化表，恢复阶段使用 `IFEXISTS=TRUE` 且不重建表；上一子 JVM 关闭连接、退出后才开始下一阶段，不是单 JVM 里换一个 Connection。

2026-12-09 在 macOS 26.5 ARM64、OpenJDK 25、H2 JDBC 元数据 2.3.232 上实测：A 提交 1 件/333 分后退出；新 JVM 读到 A 仍为 PENDING、pending_id=A，同 ID 回放保留 333 分，改件数拒绝，B 没有新申请，UNKNOWN 结果不释放槽。再重开，仅合成的明确 FAILED 才释放 A；随后 B 两件 666 分、C 一件 334 分确认成功。最后独立 JVM 重开核对 A FAILED/333、B SUCCESS/666、C SUCCESS/334，成功 3 件/1000 分，未决金额为 0；重复成功不再累计。[关键输出与验证限制](../../labs/h2-refund-pending-line/README.md)

H2 的 `mem:` 示例仅在原 JVM 生存期保留数据；上述 `--restart` 仅验证正常关闭。另见[强停对照](#h2-crash)。两者均未验证掉电、损坏恢复、多 JVM 同时打开文件、集群或自动发送/查单任务。渠道结果仍为合成证据，不代表真实退款已到账。现有系统用 MySQL 时继续优先采用上表的同库预算方案，不因这个实验迁移到 H2；多个商品行共用付款见[同一 H2 文件内的付款锁](#h2-shared-payment)。[H2 数据库模式与关闭](https://h2database.github.io/html/features.html#closing_a_database)

<a id="h2-crash"></a>
## 退款提交后 JVM 被强停，重启却查不到申请，能再退吗？

**先暂停该行后续退款，按原号核对。** 售后服务应能从独立的业务凭证找回原申请身份。在重启入口同时查 `refund_attempt` 和 `order_line`，核对件数、分摊金额、未决标识与已退累计。只在能证明确实未发送、未冻结时，才按原号原参数重新冻结。若可能已发送，先查原渠道单。身份缺失、两表不一致或渠道已成功但本地缺申请时，暂停自动处理并转人工对账。已有同号成功凭证且本地仍未决时，只重放本地结算。已成功则不重复累计。

单机 H2 文件库可在业务事务外配置 `WRITE_DELAY=0` 并评估写入成本。2026-12-14 用 H2 2.3.232、JDK 21.0.5 实测，默认 500 毫秒延迟下，提交返回后立即强停曾使冻结消失，也曾使成功结算退回未决。设置为 0 后，冻结和结算各自在提交前强停读回旧状态、提交返回后强停读回新状态。A 333 分和 B 667 分最终合计 1000 分。仅测单行本地台账，渠道结果为合成输入，未测掉电或提交调用内部中断。

从仓库根执行 `sh labs/h2-refund-pending-line/verify.sh --crash`。见[测试入口](../../labs/h2-refund-pending-line/verify.sh)、[强停控制与两表核对](../../labs/h2-refund-pending-line/CrashRecovery.java)、[依赖、命令和六次强停的证据](../../labs/h2-refund-pending-line/README.md#crash-recovery)。若问题是请求有没有到达网关，另看[首发进程中断](#dispatch-crash)的 MySQL 与回环 HTTP 实验。

<a id="h2-commit-cut"></a>

## 部分退款的 JDBC 提交报断线，怎么知道钱记了几次？

**先暂停这笔操作，换连接按原号核账。** 同一次 `commit()` 报错，可能是请求没到数据库，也可能是数据库已提交但回复没到客户端。错误码不能说明是哪一种。丢弃断线连接，在主库用新事务先锁订单行，再按原订单行和原申请号核对退款记录。付款渠道是否收到指令要另查，不能用本地异常替代渠道结果。

| 独立重读看到什么 | 建议操作 |
| --- | --- |
| 冻结后找不到 A，未决标识为空、累计未变 | 只有原申请身份可追溯、另有未发送证据且额度仍可用时，才按原号原件数重新冻结。缺少证据就暂停核查 |
| A 为 `PENDING/333`，订单行仍指向 A，累计 0 分 | 保留冻结，阻止下一笔 B。渠道未知时查原单。已有可信的同号成功证据时，只补本地结算 |
| A 为 `SUCCESS/333`，未决标识已清，累计 1 件 333 分 | 直接返回已入账结果。相同成功结果重放应无新增记账，矛盾的失败结果需核查 |
| 两表不一致、查库仍失败或无法核实原号 | 不换号，不释放额度。停止自动推进，交由对账处理 |

[单行例程](../../labs/h2-refund-pending-line/CommitDisconnect.java)复用 [冻结和结算事务](../../labs/h2-refund-pending-line/Verify.java)。从仓库根执行 `sh labs/h2-refund-pending-line/verify.sh --commit-cut`。见[脚本](../../labs/h2-refund-pending-line/verify.sh)和[四处断连与实测输出](../../labs/h2-refund-pending-line/README.md#commit-cut)。2026-12-15，H2 2.3.232、JDK 21.0.5，本机 TCP 实测四次提交都报 `90067`。结算请求被截断时，两次重放仅首次入账。回复被截断时，两次均未增加金额。两组最终都只有 A 333 分、B 667 分。

这个方案适用于单行本地台账。多行共用一笔付款要按所用台账核对[H2 付款锁](#h2-shared-payment)或[MySQL 付款级预算](../../labs/mysql-partial-refund-budget/README.md)。若断在外部退款请求，转到[渠道发送中断](#dispatch-crash)。本例使用合成渠道结果，未测真实到账、数据库内部写盘故障或掉电。

## 退款任务跑一半，接管先查原退款单

**解决什么？** 已预占退款额度，发送方在记录结果前退出，后来的人无法判断渠道有没有收到。按新号重发或立即释放额度都有风险。

**怎么用？** MySQL 将占额与任务一起提交。首次领取先在库里标记“可能已发送”，再调用渠道；后续 Worker 沿原退款号查询，用短租约和领取代数防止旧回执修改台账。保留未知占额，只有匹配且经过适配器验真的终态才完结。若渠道没有这类查询或不能判定最终失败，先对账，不把“查不到”视为可重发。

[同库任务恢复例程](../../labs/mysql-partial-refund-budget/README.md#dispatch-recovery) · [领取和终态事务](../../labs/mysql-partial-refund-budget/dispatch_recovery.py)。`sh labs/mysql-partial-refund-budget/verify.sh --dispatch-recovery` 实测 8.0.46 的提交前回滚、到期查原号、旧领取代数回写拒绝及 ¥60 未决占额。没有真实渠道发送、自动调度、重发许可或到账证明。简单服务也可先做台账＋人工对账；高吞吐再考虑独立队列、退避或分流，不把队列 ACK 当退款终态。

若具体表现是“HTTP 断连，但渠道可能已收；首次查单还没找到”，继续看 [MySQL＋回环 HTTP 联调](../../labs/mysql-partial-refund-budget/README.md#dispatch-http) 与[可执行代码](../../labs/mysql-partial-refund-budget/dispatch_http.py)。隔离实验用 1 次 POST、3 次同号 GET 复现先 404、再 200 但差一分、最后证据匹配；前两步持续保留 ¥60，最终只记一次。命令 `sh labs/mysql-partial-refund-budget/verify.sh --dispatch-http`；这只证明合成端点，不代表任何真实支付渠道的 404 含义或接入完成。

<a id="dispatch-alipay"></a>

## 支付宝第二笔退款：累计 99.99 元，并不是这次退 99.99 元

用 [EasySDK 2.2.3 回环实测](../../labs/alipay-easysdk-partial-refund/README.md)：同一原交易先退 ¥60.00，再申请 ¥39.99。同步接口的 `refund_fee` 是原交易累计额；按原退款号查询，才用 `refund_amount` 核对这一笔。方案要求 SDK 验签，再核对订单、渠道交易号、退款号、单笔分值和 `REFUND_SUCCESS`；仅 `code=10000`、差一分或签名无效都不能记成功。保留未知占额，沿用原号，别把查不到当最终失败。完整命令：`sh labs/alipay-easysdk-partial-refund/verify.sh`。单组件命令没有启动 MySQL。

要落到额度和台账，运行 [EasySDK＋MySQL 组合实测](../../labs/mysql-partial-refund-budget/README.md#dispatch-alipay)：`sh labs/mysql-partial-refund-budget/verify.sh --dispatch-alipay`。从已占额记录按原号查单，经真实 SDK 验签，合成回包串到第一笔或差一分时继续占 ¥39.99；证据吻合后恰好记一笔 ¥39.99，旧 Worker 与重复结果不多记。[回环 Java 适配器](../../labs/alipay-easysdk-partial-refund/Verify.java) · [MySQL 测试桥和断言](../../labs/mysql-partial-refund-budget/dispatch_alipay.py)。从未连接外部支付宝网关，不验证到账。

<a id="dispatch-retry"></a>

## 多次查单都没有结果，怎么退避且不退超实付？

短事务按原付款校验是否到下一查单时间，记录领取次数和退避。最后一次仍未知就转人工，同时保持原号和预占；崩溃没写回也在租约到期后进人工，不无限轮询。不具备长期自动退避时，可先用持久化台账加人工核对，不能把「已放弃自动查」当终态。

[MySQL 退避与人工核对实测](../../labs/mysql-partial-refund-budget/README.md#dispatch-retry) · [命令与代码](../../labs/mysql-partial-refund-budget/dispatch_retry.py)：三次仍未知继续占 ¥60，¥40.00 被拒；人工同号取得完全匹配的证据才记账。仅校验合成证据与数据库流程，不代表真实支付/调度联调。支付宝累计与单笔字段如何取值仍看上节。

<a id="dispatch-crash"></a>

## Worker 被直接杀掉，能看出退款请求发出去没有吗？

**不能从本地未决状态判断。** 首发权提交后、发请求前强停，与网关收到请求但回包前强停，MySQL 都留下相同的占额和待查状态。接管先按原退款号查，拿到匹配终态才变更台账；缺少权威结果时保留原占用，走[退避与人工对账](#dispatch-retry)。不按新号补发，也不因一次查不到就释放额度。

[强停与恢复实测](../../labs/mysql-partial-refund-budget/README.md#dispatch-crash) · [运行代码](../../labs/mysql-partial-refund-budget/dispatch_crash.py)。运行 `sh labs/mysql-partial-refund-budget/verify.sh --dispatch-crash`。真实 SIGKILL、MySQL 和回环 HTTP；请求已收分支只记一次 ¥60，发前退出分支 0 次 POST、404 后仍占 ¥60。适用于已有稳定退款号和可靠查单接口的路径；只有通用 HTTP 超时而无业务查单时，不把网络错误当终态，先做人工核对。未连接真实支付渠道。

<a id="paid-coupon-return"></a>

## 实付全退，但没有退齐商品，能返优惠券吗？

**如果下单约定「实付全退且商品全部退回才返原券」，就让两类凭证各自齐备再返。** 零分行仍要验收；渠道已退 100 分不等于退齐。MySQL 同库用原订单锁串行记录，最后才核对原券占用代次；原券已到期不延长。若约定不返券，就不释放。未付款订单另看[超时退券](order-unpaid-timeout.md#timeout-coupon-return)。

[接入、命令和节选结果](../../labs/mysql-partial-refund-budget/README.md#paid-coupon-return) · [表结构](../../labs/mysql-partial-refund-budget/coupon-return.sql) · [事务](../../labs/mysql-partial-refund-budget/coupon_return.py) · [验证入口](../../labs/mysql-partial-refund-budget/verify-coupon-return.sh) · [断言](../../labs/mysql-partial-refund-budget/verify_coupon_return.py)。真实 MySQL 验证先退全款仍占券、补齐凭证才返、过期不续、回滚和末笔退款并发重放。仓储及渠道凭证均为合成，未验证真实支付或售后条款。

<a id="refund-running-window"></a>

## 同一毫秒两笔退款，明细如何逐笔展示已退累计？

MySQL 默认按时间窗口会把同毫秒两条都计入第一行；先翻页再求累计又丢期初。按业务时间与持久序号排序，显式 ROWS 并先求累计再分页。实测 1000/6000/9999 分，第二页末笔保留前 6000；未知申请不计入已确认总额，却仍可能占写侧预算。仅验证固定合成账本。

[接入与运行](../../labs/mysql-refund-running-window/README.md) · [窗口及翻页 SQL](../../labs/mysql-refund-running-window/report.sql) · [真实 MySQL 验证](../../labs/mysql-refund-running-window/check.py)

<a id="late-submit-reply"></a>

## 部分退款已经成功，原请求随后超时，为什么又变成待查？

发渠道前落退款号并占额。提交受理或超时不是终态，只允许更新还在发送中的申请；退款成功回调和查单共用同一个结算入口，同库一次转已退并记录效果。超时先到就保留原占用，继续查原退款号；成功先到就不能被迟到回执覆盖。[接入与复现](../../labs/mysql-refund-submit-reply/README.md) · [并发实测代码](../../labs/mysql-refund-submit-reply/run.py)。已验真实 InnoDB 两种争锁顺序、原回执重发和错金额拒绝；渠道输入是合成，不代表支付厂商联调。

<a id="split-identity"></a>

## 迁移后分笔退款待查为空，怎样排除漏了一笔？

有独立冻结清单时，暂停该批写入，在恢复查单前按原付款与批号对齐所有商品行、子号、件数和分额。只看总额可能把两笔同额子号对调。缺少原件就先隔离，不能自动结案或补发。若只有进程重启且原库完整，见[直接从明细找回待查项](#h2-split-crash)。

2026-12-24 在 OpenJDK 25、H2 2.3.232 文件库实测。漏掉唯一未决行时旧查询返回空，等额互换后误选 r3。两份副本均被拦下。干净副本只查 r2，合成回执重复处理未多退。未对接支付渠道。

从仓库根执行 `sh labs/h2-refund-pending-line/verify.sh --identity`。[接入与输出](../../labs/h2-refund-pending-line/README.md#split-identity) · [核对入口](../../labs/h2-refund-pending-line/BatchRefund.java) · [文件库断言](../../labs/h2-refund-pending-line/VerifyIdentity.java)

<a id="split-cutover"></a>
## 迁移后子号和金额都对，但未决变成失败，可以结案吗？

先暂停结案。若迁移把 B 的未决记录改成失败并清空行占位，[原申请核对](#split-identity)仍能通过。停写迁移时，在恢复查单调度前用 [inspectCutover](../../labs/h2-refund-pending-line/BatchRefund.java) 对照独立保存的同一时点全批状态，再筛未决。正常重启且原库可信时直接[按批找回](#h2-split-crash)，不用维护额外快照。在线迁移有并发更新时不能照搬停写验收。

2026-12-25，OpenJDK 25、H2 2.3.232 文件库。错误副本返回空待查名单，新增检查将其拦下。干净副本只查 r2，重复合成回执未多记账。快照只证明两端记录相符，不能证明真实渠道结果。[命令与恢复边界](../../labs/h2-refund-pending-line/README.md#split-cutover) · [文件库用例](../../labs/h2-refund-pending-line/VerifyIdentity.java)

<a id="receipt-padding"></a>
## 零分退件换个申请，验收单号多一个空格就能再次记件？

当仓储约定一张验收单只对应一次处理，且编号不允许首尾空白时，在构造 ReturnEvidence 时拒绝首尾空白。保留库内唯一约束，防止不同申请抢用同一规范编号。同一申请按原结果重放。输入有误就维持待验，核对仓储原单后重试，禁止直接补记已退件数。

若一单可验收多笔申请，应由仓储提供稳定的验收明细标识并核对分配件数。若空格本身有意义，按上游编号契约比对。以上两种情况未在此例验证。

[入口](../../labs/h2-refund-pending-line/Verify.java) · [跨申请测试](../../labs/h2-refund-pending-line/ZeroCash.java) · [命令与 H2 2.3.232 实测](../../labs/h2-refund-pending-line/README.md#receipt-padding)

<a id="busy"></a>
## 退款预占等待付款锁超时，怎样重试？

仅在确认未发给渠道、旧事务已回滚且查不到原申请时，才用原号重跑[本地预占](../../labs/h2-refund-pending-line/VerifyBusy.java)。按[共享付款规则](../../labs/h2-refund-pending-line/SharedPayment.java)重新扣除历史已退、成功与未决金额。重试时另一商品可能已用掉一分钱，不能复用上次看到的余额。

[命令与证据](../../labs/h2-refund-pending-line/README.md#busy)（2026-12-29，H2 2.3.232）。实测超时释放行锁、重开后余额不足拒绝、竞争申请确认失败后原号只占一次。未联调支付渠道。

<a id="missing-pointer"></a>
## 订单行显示空闲，旧退款还在等待，能开新单吗？

暂停该行的新申请。付款预算有余也不能证明商品件数可用，零分退件甚至不占用金额。H2 中在持有订单行锁时核查未决申请，发现未决标识丢失就整笔拒绝，包括多行申请。按原号查明渠道或仓储结果，经复核[恢复单行正额申请对应关系](#restore-pointer)，再走原单结算。

[单行检查](../../labs/h2-refund-pending-line/Verify.java) · [多行接入](../../labs/h2-refund-pending-line/BatchRefund.java) · [重开文件库测试](../../labs/h2-refund-pending-line/VerifyOrphan.java) · [2026-12-30 H2 2.3.232 命令与证据](../../labs/h2-refund-pending-line/README.md#missing-pointer)。若原申请也丢失，此检查无法识别，不能凭本地空记录重发。

<a id="restore-pointer"></a>
## 同一行有两笔未决退款，怎样找回原关联？

多笔候选时保持停写，逐笔核账，不能凭金额相等或时间最近挑一笔。仅单行正额申请、唯一未决记录仍在、原始凭证可独立复核时，用 [H2 恢复事务](../../labs/h2-refund-pending-line/RestorePointer.java) 只补回行标识。原金额仍占用，未知结果继续等待。没有独立凭证时维持[新单拦截](#missing-pointer)。

[恢复与重放测试](../../labs/h2-refund-pending-line/VerifyOrphan.java) · [2026-12-30 H2 2.3.232 运行证据](../../labs/h2-refund-pending-line/README.md#restore-pointer)。审批和渠道结果使用测试数据，未验证自动获取。
