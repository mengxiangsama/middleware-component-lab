# MySQL 8.0 / InnoDB：佣金结算重放只记一次，但保留两条流水

## 这个组件在项目中解决什么问题？

佣金结算要同时扣待结算、增加可提现。一个业务操作只有一个结算号，却有两条不同方向的流水。只以事件 ID 唯一会挡住其中一条，两次通知都执行又会多转余额。

## 怎么使用？

1. 账户表、操作表及流水表都用 InnoDB。按账户、操作类型和**稳定业务引用**唯一约束操作；流水主键另加方向。一个实际支付即使收到不同投递 ID，仍使用同一业务付款引用。金额使用整数分，样例业务币种固定；生产按租户、渠道和币种定义引用作用域。
2. 所有修改同一账户的入口按相同顺序取锁：`SELECT ... FOR UPDATE` 锁账户主键行 → 尝试插入操作 → 写明细、更新余额 → 一次提交。异号的结算也要排队重新核对待结算余额。不要在两条流水之间提交。
3. 只把操作表的重复键（1062）作为重放入口，再用锁定读比较原始金额、费率及日期；变更了就报冲突，不覆盖原记录。其他数据库错误必须冒泡并回滚。生产应对 1213/1205 按事务范围和业务幂等键有界重试，不把它们当重复通知，本例未注入超时或死锁。
4. 月报只汇总已计提增量，余额之间转移不重复计入收益。佣金算法和付款、提现、退款是不同边界。

Linux x86_64，非 root，Python 3.12、pip、curl、dpkg-deb、sha256sum；请在隔离测试机从仓库根目录运行。脚本下载并校验固定的 MySQL Community 8.0.46、Debian libaio 包；解包但不安装系统服务。只启本次随机回环端口，无需 Docker 或生产账号。该版本用 `--socket=` 关闭本机 Unix 监听、`--mysqlx=OFF` 关闭 X Protocol；保持 `127.0.0.1` 且使用本轮证书和随机口令，不能用它替换生产配置。

```sh
sh labs/mysql-commission-settlement/verify.sh
```

| 独立连接核对什么 | 合成数据实测 |
| --- | --- |
| 两笔 1.99 元，每笔按示例 1% 向下截分；付款重投 | 待结算 2 分，可提现 0，重投没有再加 |
| 第一条流水后人为抛错 | 回滚后仍 2/0，结算操作与结算流水均为零 |
| 同键结算并发重放 | 第三连接看到 InnoDB 行锁等待；最终 0/2、一条结算操作、扣待结算和加可提现各一条 |
| 不同结算号同时争同一账户余额 | 后来的事务等锁，重新读到余额不足并回滚，未留额外结算操作 |
| 同键改金额及月汇总 | 改金额拒绝；已计提共 2 分，不按月原付款合计重算成 3 分 |

2026-12-08，Debian 13 x86_64、CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community Server 8.0.46；真实 InnoDB、默认 REPEATABLE READ。仅测试合成单库事务；没有跑真实支付、提现、退款、复制或现行费率。启动进程与临时数据由测试关闭和清理。

[业务场景](../../docs/scenarios/commission-settlement-replay.md) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [MySQL 8.0.46 监听实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/conn_handler/socket_connection.cc#L1290)

<a id="jdbc-replay"></a>

## Java / Connector/J：不能把 executeUpdate()==1 当成首次入账

连接参数会改变「受影响行数」的语义。这个实测里，空更新的 `INSERT ... ON DUPLICATE KEY UPDATE` 在 `useAffectedRows=false` 时首次与重放都返回 1；设为 true 后首次为 1，重放为 0。客户端与服务端预处理都复测，显式设置 `compensateOnDuplicateKeyUpdateCounts=false`。**不要靠更改线上连接池参数来兜幂等**。用账户行锁、操作表普通 INSERT 和已存业务数据的锁定读：只识别已知唯一键的 1062，内容相同才是重放、不同则冲突，两种连接设置下都只转一次。

**锁超时仍要显式回滚整笔事务。** 负例先写标记，再等被占用的余额行；1205 后，本连接仍能看到前一条未提交标记，其他连接看不到。执行 `rollback()` 后，新连接仍看不到标记或明细，按原业务键重试才写两条流水。安全实现先锁余额再写操作，异常仍整笔回滚。没有把 1213 模拟为已验证，也不把断线后的提交结果直接当作失败。

在上面的 Linux 依赖之外，装 Java 21（含单文件编译模块和 keytool）。默认入口下载并校验 Connector/J 8.4.0 JAR，Java 只连本次回环实例并验证临时 CA。

```sh
sh labs/mysql-commission-settlement/verify.sh --jdbc
```

2026-12-08，OpenJDK 21.0.13.1 / Connector/J 8.4.0 / MySQL 8.0.46 / InnoDB。两种连接设置、有无服务端预处理的计数对比共四组；安全路径在两种计数设置下通过，1205 真超时、回滚后重试通过。不代表所有驱动版本、连接池设置、死锁重试、真实提现或退款。

[Connector/J 连接属性](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-connection.html#cj-conn-prop_useAffectedRows) · [MySQL 重复键更新](https://dev.mysql.com/doc/refman/8.0/en/insert-on-duplicate.html) · [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)

<a id="grant-page"></a>

## 佣金列表首页加一条「未发放」，怎么翻页才不重、不漏？

**把待结算摘要和实发记录分开查询、分开计数。** 首页查 50 条真实发放，再附一张「未发放」摘要卡；真实总数仍只数实发。能改接口时返回 `grants`、`pendingSummary`、`totalGranted` 和 `nextCursor`；旧接口要在同一个数组里展示时，首页可有 51 项，但摘要要有单独的类型，不能参与排序、计数、游标或计算偏移。仅有正待结算额且结果无实发时，可显示一张摘要卡，真实总数仍是 0。

### 接入和验证方法

1. **MySQL**：读已提交的结算操作 `posting.kind='RELEASE'`，一笔结算算一行，不数账本的两条方向流水，也不数 `EARN`。在 `(promoter, kind, day_on DESC, ref DESC)` 建组合索引。本例的 `day_on` 和仅在查询范围内唯一的 `ref` 在入账后不变；使用自己的表时，替换为稳定的排序时间和唯一键。
2. **列表接口**：用已授权账户和相同过滤条件查询 `ORDER BY day_on DESC, ref DESC LIMIT 51`，多读的一条仅用于判断是否还有下一页。下一页补 `day_on < :day OR (day_on = :day AND ref < :ref)`；游标来自上页**最后显示的真实记录**，不能用第一张摘要、哨兵行或仅用日期。实际 API 用签名游标或服务端保存状态，绑定账户及原筛选条件；本例仅在进程内验证账户绑定。
3. **余额和总数**：首页待结算余额读 `account.pending`。如接口要求列表、总数、摘要在同一次请求中一致，用同一个短的 InnoDB REPEATABLE READ 只读快照查三者，返回前结束事务。不同页不持有数据库事务，因此翻页时真实总数可能变化。列表是否还有下一页以游标为准，别按总数推算页码后提前停。总数成本随数据量变化，不需要精确总数的界面可只提供 `nextCursor`。
4. **方案取舍**：滚动列表且新记录按正常顺序出现在顶部时，游标不会被这些前插行推偏，刷新首页可看到新记录。如果允许补录旧日期、新增落在游标之后，或需要冻结总数/任意跳页，不要宣称游标是跨页快照。需要固定清单时另做服务端快照，或见独立的 [MySQL 只追加实发投影与固定序号实测](../mysql-commission-export-fence/README.md)；本实时列表不做跨页冻结。

从仓库根目录用原 MySQL 依赖运行 [例程](verify_pagination.py)：

```sh
sh labs/mysql-commission-settlement/verify.sh --page
```

| 检查点 | 实测结果 |
| --- | --- |
| 第一页查完实发列表、还没查总数时，另一连接提交实发 101 并用完待发余额 | 请求内同一快照仍返回 ID 100…51、待发 1 分、真实总数 100。兼容列表是 50 条实发加 1 条摘要。 |
| 下一页用日期和真实引用继续 | ID 50…1，和第一页组成连续 100 个不重复的旧 ID；该次请求看到真实总数 101。刷新首页才看到新的首条 101，此时不显示摘要。 |
| 新发放 102 回填到游标之后的旧日期 | 下一页纳入 102，ID 1 由后续游标继续读取；这是实时清单，不是跨页冻结。 |
| 两种错误对照 | `OFFSET 50` 重复 ID 51，第二页到 2 就停；只用日期的游标跳过与 51 同日的 50。 |
| 仅待发、无实发；已有恰好 50 条；完全无数据 | 分别为 1 条摘要/真实总数 0、不生成多余游标、空列表/真实总数 0。借用另一账户的游标被拒绝。 |

**2026-12-09**，托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community 8.0.46 InnoDB，回环 TCP/TLS。造数和中途入账调用上面的真实单库结算函数；`EXPLAIN` 使用 `grant_page`，没有 `Using filesort`。这是小型夹具的查询计划，不代表生产性能。未测现网 API、长事务、读副本、密码学签名或实际提现。参考 [MySQL LIMIT 稳定排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html)、[降序索引](https://dev.mysql.com/doc/refman/8.0/en/descending-indexes.html)和 [InnoDB 一致性读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

<a id="refund-adjustment"></a>

## 两次小额部分退款，待结算佣金怎样冲回才不少一分？

**如果业务规则是“按原费率对同一笔付款的剩余实付向下取整”，就用累计已确认退款重算新目标，再冲回旧目标与新目标之差。** 例如实付 ¥199.99，原费率 1%，待结算 ¥1.99。退款两次，每次 ¥0.50：逐笔把退款额乘 1% 截分会两次都算 0；剩余实付从 ¥199.99 到 ¥199.49、¥198.99，目标依次是 ¥1.99、¥1.99、¥1.98，第二次应减少 1 分。已结算/已提现、是否按商品或其他分摊口径扣回，先确认业务合同，不把示例当强制规则。

- **确认入口**：只接支付层已验身份、原付款、币种、原退款号、金额与成功终态的事件。退款申请、结果未知或失败不动待结算佣金。例程用合成确认结果、单币种、一个已限定的退款号命名空间，不做真实退款或验签。真实多渠道应以约定范围内的渠道、商户及原退款号组成全局去重键。
- **原付款与流水**：用已经固化的原推广人、实付分和原费率（基点），不要读当前推广关系、当前费率或通知投递 ID。锁原付款计提行，再核原退款业务键；同退款号、同付款、同金额返回首次处理结果，同号改额/换付款拒绝。用整数分计算 `(paid_minor - cumulative_confirmed_refund_minor) * rate_bps // 10000`。额度不足不冲回；即使差额为 0，也登记该退款已经处理，计入累计。
- **原子写与核对**：在 InnoDB 同事务写追加流水、累计已退和该付款对应的净待结算金额，不能先改总余额后记流水。以原付款的初始佣金减所有正冲回差额核对当前待结算。这里的每笔差额按本地确认并入账的先后归属，最终净额不依赖退款分批；若跨月归账、历史回填需要其他生效规则，必须另行确认。
- **适用边界**：只调整尚未结算的每付款佣金。已结算返回待核对，不自动扣可提现余额；生产还要把结算状态和调整用同一锁协议保护，并把待核对项持久交给对账。若不能在分佣前确定退款，另一选择是等待一段售后窗口再释放待结算，代价是结算更晚，也不免除之后退款的规则设计。例程没有接上本目录已有的账户结转或月报。

```sh
sh labs/mysql-commission-settlement/verify.sh --refund-adjustment
```

[隔离 MySQL 建表](refund-adjustment.sql) · [调整与并发断言](refund_adjustment.py)。用同目录 MySQL 准备脚本、非 root Linux x86_64、Python 3/PyMySQL 以及 curl/dpkg-deb。**2026-12-12 实测**：OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB TLS。两笔 50 分确认事件确实竞争同一付款主键锁，目标从 199→199→198 分；未确认、同号改额或改付款、已结算和超原实付未改账。插入流水后故障，另一连接读不到未提交记录，回滚后两边仍原样；重试按原号。另以两笔原付款争同一个退款业务键：真实等待唯一键，输家回滚并在新事务核查原归属，未冲回另一付款。再退 ¥198.99 后净待结算 0、流水总冲回 199 分，重投不多冲。换推广人或当前费率不是重算来源，另付款状态未动。

无生产数据、真实渠道、外部资金、已结算扣回、并发结转、跨库和月报验证。参考 [MySQL InnoDB 锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[精确数值](https://dev.mysql.com/doc/refman/8.0/en/precision-math-decimal-characteristics.html)。

<a id="refund-release-race"></a>

## 退款冲回与佣金结转同时发生，结转多少？

**解决什么问题？** 一笔 ¥199.99 的佣金原为 ¥1.99；退款 ¥1.00 确认后应冲回 1 分。若确认退款的任务与将待结算转为可提现的任务同时走，后者不能搬走修改前的 ¥1.99，也不能误转同账户另一笔的佣金。

**怎么用？** 同库且一笔付款只做一次整笔结转时，让冲回和结转都从**同一原付款**开始加行锁，再锁对应佣金账户。冲回沿用累计退款与原费率计算的净额，只把差额从待结算扣掉，与原付款、退款流水和账户变更同时提交。结转在拿锁后读取最新净额，两个方向的账户流水、同一付款的结转回执和生命周期一起提交。不要把此前两个独立示例当成可分别写同一业务表的入口。

- 退款先提交：结转用扣减后的净额，不动其他付款的佣金。
- 结转先提交：晚到的退款返回 `SETTLED_RECONCILE`，不写可提现账户。本例不决定追扣、扣回或欠款策略；接入方接下来应记录由财务核对的任务，不能当作已经冲回。实际政策允许跨期冲回时须另外设计反向流水。
- 原退款号同内容重放、已结转原付款再次提交都返回已有结果。净额为 0 时也保存结转回执，但不造两笔金额为 0 的转账流水。

```sh
sh labs/mysql-commission-settlement/verify.sh --refund-release
```

[脚本和断言](refund_release.py)复用原 [账户双流水](verify.py) 和[退款净额](refund_adjustment.py)，额外用[回执表](refund-release.sql)绑定原付款。在 2026-12-13 北京时间，托管 Debian 13 x86_64、MySQL 8.0.46（回环 TLS）、PyMySQL 1.1.2 / CPython 3.12.16 实测：

| 实际顺序 | 结果 |
| --- | --- |
| 退款先改净额，结转在原付款主键上等 | 199 分变 198 分，只转 198；同账户另 1 分仍待结算 |
| 结转先改生命周期，退款在原付款主键上等 | 转 199；退款返回待核对，已结转余额不受影响 |
| 冲回写完但提交前报错；随后重做 | 退款流水、账户差额流水与余额全部回滚；重试只冲回一次 |
| 全额退款后的净佣金为 0 | 结转回执记 0，重放还是 0，账户没有结转流水 |

用 MySQL `performance_schema` 分别观察到两笔真实锁等待。此例不做真实资金、退款渠道、实际佣金合同、大批量同时结转、跨库或提现追缴。参考 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [事务提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

<a id="late-refund-review"></a>

## 结转后才收到退款，留一条长期可查的待对账凭证

**解决什么问题？** 原付款已把 199 分转到可提现。随后收到一笔已证实的退款，如果只返回“待核对”而不落库，Worker 重启或确认丢失后财务可能找不到它。从可提现扣款也不是这条接入规则。

**怎么用？** 在余额服务的退款入口，先验证退款终态及其原付款归属，再用稳定退款号进入短事务，保持「原付款 → 佣金账户」锁顺序。已结转时用同一个退款唯一键写 `SETTLED_REVIEW`；原付款号、退款金额和原已结转净额作为证据。不动余额，不写扣款流水，不改付款的累计待结算退款字段。未结转分支的有效入账标记是 `APPLIED`。两种结果共享唯一键，因此不能把已送审的退款换个付款号再入账。实际退款号若只在商户或渠道内唯一，需先加相应命名空间。

同号同内容返回原结论；金额或原付款变化退回冲突核对。读财务待核对清单按 `disposition='SETTLED_REVIEW'`，计算已冲回时只用 `disposition='APPLIED'` 或账户流水。前后净额相同不代表退款金额为零。当前例子只保留事实，不判断退款是否合法、应追缴多少或能否扣可提现余额；结案、分页、数据迁移、保留期和冲回账本都需单独设计。不要把工作队列删除等同于结案。

```sh
sh labs/mysql-commission-settlement/verify.sh --refund-release
sh labs/mysql-commission-settlement/verify.sh --refund-adjustment
```

[统一凭证表](refund-adjustment.sql) · [事务内登记与重放](refund_adjustment.py) · [同库竞争与待核对验收](refund_release.py)。参照 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)和 [MySQL 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

2026-12-16 北京时间，OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46/InnoDB 回环 TLS、PyMySQL 1.1.2。追踪实际付款主键锁等待：结转先提交后，独立连接查得一条待核对；新连接重送不新增，同号改额或换原付款被拒，也不能把已冲回号换到待核对分支。注入待核对写入后回滚，再送按原键留凭证；最终两个退款号、可提现仍 199 分，无额外账户流水。未联调渠道、提现、财务人工确认、恢复备份或跨库。

<a id="refund-review-close"></a>

## 已结转佣金退款：核对结案不等于扣回钱

**解决什么问题？** 客户退款发生在佣金结转后，财务确认本次不追缴。若直接修改退款记账结果、删除任务或调用扣款，历史凭证会失真，重复回调还可能把已结案任务重新打开。

**建议怎么使用？** 在财务核对入口，由业务权限先验证操作者与证据引用，再开启一个 MySQL 事务。锁原退款凭证行并核对为 `SETTLED_REVIEW`，按退款号追加一条不可变的 `NO_RECOVERY` 结案。相同操作者与证据重放返回第一次结论；换人、换证据不覆盖旧记录。待办读「有待核对凭证，但没有结案记录」。渠道回调只保留原退款凭证；展示查结案表，而不是拿回调响应当最新待办状态。这里不读写余额，真正追缴必须另走审批与独立账务凭证。

[结案表与唯一键](review-close.sql) · [事务、待办查询与运行断言](review_close.py) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

用非 root Linux x86_64，准备 Python 3/pip、curl、dpkg-deb、sha256sum 与下载网络，从仓库根执行：

```sh
sh labs/mysql-commission-settlement/verify.sh --review-close
sh labs/mysql-commission-settlement/verify.sh --refund-release
```

**2026-12-17 实测**：OpenAI 托管 Linux x86_64，MySQL 8.0.46/InnoDB、PyMySQL 1.1.2。两笔晚退款 R/R2 初始都待核对；结案写入后故意回滚，两条仍在待办；两个操作人竞争同一退款，实际观察主键等待，先提交者唯一保留。结案后同证据可重放，改证据被拦，原回调重送不会重新打开 R，R2 仍在列表，可提现仍 199 分，付款和退款流水不变。不存在或已冲回的退款不能走结案。仅验证隔离账和合成财务操作，不代表真实渠道、授权、审批、审计留存、追缴或实际提现。

<a id="batch-release-queue"></a>

## 批量结转时第一笔被退款事务锁住，后面能先处理吗？

**可以在 MySQL 用短事务跳过被锁的付款，但不能用最后一个 ID 标记结转完成。** 按已批准的可结转时间挑一笔未结转记录、锁住原付款，再用已有入账事务结转。批次只预算本轮处理数；下次从全体仍待结转的付款头部重新挑。单笔人工处理可用原 [退款与结转事务](#refund-release-race)，不用扫描。

1. 套用[就绪时间列和索引](queue-release.sql)。存 UTC 且只填业务已确认的资格时间；未知为 NULL，不用回调抵达时间替代。每轮把批准截止点冻成参数，查询 `PENDING` 且 `release_ready_at <= cutoff`。若不同账套或币种，先做范围隔离，此例只有一套。
2. 每个 Worker 用专用 MySQL 8.0/InnoDB 主库连接，在 `READ COMMITTED` 下调用 [release_one](queue_release.py)。`FOR UPDATE SKIP LOCKED` 只跳过该查询争抢的付款记录；既有路径仍按付款→账户加锁，相同账户可能等锁。不要承诺全程无等待。每笔提交或回滚独立，不做整批长事务；失败可有限重试，长期坏单应另做退避和告警。
3. 工作入口可迭代 `release_batch`，以小批为限。**没有领到不等于没有待办**，被锁的行可能仍符合。日结核对另以同一截止参数查应处理付款与业务回执；要证明批次范围固定、已完成，需冻结独立清单并排除迟到补录，本例没有实现批次封账。
4. 对账使用 `commission_payment_release` 与原付款，零分也须有结转凭证但不生成金额分录。结转日、费率、追缴和渠道规则需由真实业务提供，例子沿用合成的固定账期；不提现、不发钱。

Linux x86_64 非 root、Python 3.12/pip、curl、dpkg-deb、sha256sum。仓库根运行：

```sh
sh labs/mysql-commission-settlement/verify.sh --queue-release
sh labs/mysql-commission-settlement/verify.sh --refund-release
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、MySQL 8.0.46、PyMySQL 1.1.2。[断言](verify_queue_release.py)：独立事务真实锁着 A 时，B 结转 10 分，C 用零分凭证结案；领不到时普通读仍见到期的 A。退款确认后 A 待结 198 分；注入结转失败未留下半笔，重扫恰结转 198。截止后 1 微秒的 D 到下一轮才结转，未知日期 E 不处理。单库合成数据，未跑持续调度、真实审批、提现或规模压测。

官方资料：[MySQL 8.0 锁定读、NOWAIT 与 SKIP LOCKED](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
