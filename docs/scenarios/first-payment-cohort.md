# 历史补进一笔支付，新增付费人数要重算哪几天？

**解决什么业务问题？** 某会员 12 月 1 日抽赏、12 月 2 日首买商城。补进一笔实际发生在 11 月 30 日的商城付款后，全站首付从 12 月 1 日移到 11 月 30 日，商城首付从 12 月 2 日移到 11 月 30 日，抽赏首付仍在 12 月 1 日。仅刷新最近一天会留下旧的新增人数。

**建议怎么使用？** 按实际成功付款时间认定首付，而不是注册、建单、导入的时间。先在统一且完整的支付历史上分别算「会员全站首付」和「会员品类首付」，再按北京时间筛报表。接收历史补录时同时刷新新旧首付日；若不能可靠定位影响日期，先回建覆盖整个变动范围的历史分区。明确区分当时发布口径和按新资料重算口径。

| 方案 | 适合哪些情况 | 证据 |
| --- | --- | --- |
| MySQL 8.0 读历史 + 带接收时点的日汇总 | 业务库同源、使用统一会员键，历史规模可承受；读到补录后需要重建受影响日期 | [MySQL 重算示例](../../labs/mysql-first-payment-backfill/README.md)，实测历史日移位、旧截止重放、零值覆盖 |
| MySQL 小范围按日事务替换 | 单发布者、已核对目标日；重算失败须保留上一版 | [TRUNCATE 与 DML 事务对照](#truncate-rebuild) |
| DuckDB 全历史查询 | 离线导出已包含所需历史，适合核对指标定义，不必修改业务库 | [DuckDB 首付指标](../../labs/duckdb-first-payment-scopes/README.md)，独立验证月界与注册日差异；不验证增量补录 |
| [DuckDB 按批次重算](#void-as-of) | 付款、永久撤销、[注册日更正](#signup-history)和[账号合并与拆回](#identity-history)按批保留，需要复核不同版本 | [三版核对](../../labs/duckdb-first-payment-scopes/README.md#void-as-of)，含跨月补录、批次回滚与零值。核对作废的原单看[错撤与重建](#void-keys)。另验[注册日补录](../../labs/duckdb-first-payment-scopes/README.md#signup-history) |
| 维护首付事实和增量校正队列 | 线上历史查询太重，需记录每个会员在各口径的新旧首付及对应受影响日期，按版本发布 | [MySQL 影响日期登记](../../labs/mysql-first-payment-backfill/README.md#incremental-impact)实测同会员锁竞争与回滚；另有[同库发布实测](#publish-generation)，不等同实际报表作业或跨库恢复 |

## 在项目哪里接入

1. 数据同步层将抽赏、商城等来源映射成合格支付事实，使用当前口径的统一会员键、品类、唯一付款引用、付款时间和接入时间。来自多个来源的同一笔支付先对账去重；本例两个来源互斥，不把产品名或获客渠道当作会员键。若商城订单和收银台记录有重叠，先用[跨来源核对](daily-sales-day-boundary.md#payment-source-reconciliation)；其已确认部分不等于所有成员的首付历史齐全。
2. 报表数据集引用 [MySQL 统计 SQL](../../labs/mysql-first-payment-backfill/report.sql)；日期控件只传显示起止。需要把报表固定到某一资料版本时另传接收截止，而不是把报表开始日当历史起点。
3. 补进历史后重算受影响的日期，完整替换该范围，包含变成零的指标。已发布版本需能追溯时，保存结果与输入版本；示例中的接收截止只对不回写的事实和稳定维表有效。若原始历史缺失，注明「自某日起首次」或补齐经过核验的首付基线。
4. 「当天付费人数」「全站首付」「品类首付」「当日注册且付费」保留独立指标。一个人可以先后成为多个品类首付；品类首付不能相加当全站首付，日付费人数也不能直接相加当区间人数。

运行 `sh labs/mysql-first-payment-backfill/verify.sh`，查看 [实测结果](../../labs/mysql-first-payment-backfill/README.md#实测结果)。未接 Quick BI、实际支付渠道或生产数据；何时把退款、改单视为更正须先确定业务规则。

<a id="first-product-tie"></a>
## 全站新增按首笔品类拆分，商城和抽赏同刻付款归谁？

看各产品首次转化时，保留原有品类首付指标，允许同一人同时出现。看全站新增构成时，在封批后的 DuckDB 日报用[归属 SQL](../../labs/duckdb-first-payment-scopes/first_product.sql)。按人比较全历史的付款瞬间，同品类并列只计一次，跨品类并列单列待核。抽赏、商城、待核相加要等于全站新增。补录或作废会改变日期和归属，重新核对新旧日期及零值。

[运行命令和三批证据](../../labs/duckdb-first-payment-scopes/README.md#first-product-tie) · [对账断言](../../labs/duckdb-first-payment-scopes/verify_first_product.py)。2026-12-24 DuckDB 1.4.4 实测同刻、相差一微秒、跨日补录、作废和旧批重读。源记录丢失的时间精度无法靠报表恢复。

<a id="incremental-impact"></a>

## 多人并发补录，怎样知道旧哪天和新哪天要重算？

同库、只追加合格付款时，按会员串行决策，把统一付款事实、全站与品类首付日和受影响的范围/日期同事务写入。较晚支付可入账但不推后首付；同键重放不增加日期，报表按真实人数覆盖（含 0），不要按影响行数做增量。只有需要减少全历史重扫才推荐维护这套事实；源历史缺失时先补验证过的基线，退款或原地更正另走回建。

[增量实测教程](../../labs/mysql-first-payment-backfill/README.md#incremental-impact) · [事务与断言](../../labs/mysql-first-payment-backfill/verify_impact.py) · [日期重算查询](../../labs/mysql-first-payment-backfill/impact-recount.sql)。真实 MySQL 8.0.46 实测两补录争锁、独立读、回滚和重放；并发发布和固定已发布版本见下节；跨库恢复不在本实验范围。

<a id="publish-generation"></a>

## 首付日报慢任务晚回来，怎样不给补录后的报表倒退？

小型同库报表用 MySQL 源代次拦截过期汇总，并在同一事务写全量版本与更新指针。下游只读已发布版；需要历史比较就固定代次。实测补录令 12 月 3 日商城首付 1 → 0 之后，旧作业无法覆盖；争锁、回滚、重试与旧版查询各自有断言。若流量或报表很大，先评估全量聚合与全局写锁的代价。

[接入与核对](../../labs/mysql-first-payment-backfill/README.md#publish-generation) · [MySQL 发布表](../../labs/mysql-first-payment-backfill/publish-schema.sql) · [可运行发布流程与断言](../../labs/mysql-first-payment-backfill/verify_publish.py)。未验证实际 BI、任务调度、历史迁移、跨库和版本清理。

<a id="void-first-fact"></a>

## 确认原始支付事实无效：首付可能往后移，也可能消失

只追加支付可以更新更早的首付；**确认某笔从来不是有效支付**时不能用同一逻辑。别原地删历史，也别把正常退款默认等同从未付款。收到已经人工或上游核准的事实更正后，原付款关联一条有稳定引用的撤销记录；MySQL 按会员串行更新，按仍有效的全历史分别求全站和原品类首付。原日期与新日期都加入待重算；同日仍有一笔可保持不变，已无候选时删除首付事实，并把旧日汇总正确覆盖到 0。

[实测方案](../../labs/mysql-first-payment-backfill/README.md#void-first-fact)保持原付款不改写，撤销记录、首付事实和影响日期同事务。回滚不发布任何一个范围；重试按原更正号，无效原支付回放不复活；其他会员不受影响。此处维护当前值。按旧资料重算见[批次复核](#void-as-of)，查当时发布结果需另保留发布版本。缺少完整支付历史或不能确定事实是否无效时，先核对或回建，不能从当前首付日猜下一个候选。

<a id="append-void-interleave"></a>

### 补录和撤销同时到：先锁会员，再读候选

只有撤销路径加锁不够：补录和撤销必须共用同一个会员锁，拿锁后才取用于决策的历史快照。同一会员的全站和品类首付不能分别上版本；把事实与需重算的范围、日期一起提交，让报表按最新的有效事实覆盖整日，而不是把影响记录的行数加减当成最终人数。

[争锁实测](../../labs/mysql-first-payment-backfill/README.md#append-void-interleave)：原商城 1 日无效，补一笔商城 2 日，另有抽赏 4 日。撤销先提交可以短暂使全站候选变 4 日，补录先提交则不经过这个状态；两种合法顺序最后全站与商城都是 2 日，抽赏仍 4 日。若报表两次更新合并处理，按实际影响日期的并集重算（先撤销的路径含 4 日），旧影响不能加减重放。只证明同库和同会员，跨来源完整性、跨库串行和下游发布不在这个实测范围。

<a id="void-as-of"></a>

## 昨天补录，今天撤销，怎样按昨天已知的事实复核首付？

**解决什么业务问题？** 补录让 A 的首付跨到上月。核实这笔付款从未有效后，今天的首付日又移了回来。若旧版仅限制付款的接收时间，却套用今天的撤销清单，上月那个人会从旧版消失。

**建议怎么使用？** 已有连续、封存的全量起点和后续批次，且会员维表与规则固定时，用 DuckDB 离线核对。将核对批号与日期范围一起保存，付款和撤销都取到同一批，排除该版本已知的无效付款，再按完整历史求首付。代价是保留输入和重扫历史。只有当前行或原地改写过的数据，先找历史快照。

- 在导出落地后、报表聚合前，按[表和过滤规则](../../labs/duckdb-first-payment-scopes/history.sql)建独立库，用[批次导入与查询](../../labs/duckdb-first-payment-scopes/replay.py)串行提交，每次复用[原指标 SQL](../../labs/duckdb-first-payment-scopes/report.sql)。按北京时间选显示日期，缺日补零。截止时刻不含等号。
- 运行 `sh labs/duckdb-first-payment-scopes/verify.sh`。[入口](../../labs/duckdb-first-payment-scopes/verify.sh)和[断言](../../labs/duckdb-first-payment-scopes/verify_replay.py)覆盖失败整批回滚、重放、多连接快照与重开文件。11 月 30 日全站首付应为 0 → 1 → 0，重看第二批仍为 1。[2026-12-15，DuckDB 1.4.4 实测与限制](../../labs/duckdb-first-payment-scopes/README.md#void-as-of)。
- 若业务要同步修复当前首付和影响日期，选 [MySQL 8.0.46 撤销事务](#void-first-fact)（2026-12-14）。若要读已发布的汇总，查[发布版本](#publish-generation)（MySQL 8.0.46，2026-12-13）。这些实验各自独立。未保存发布记录时，输入重算无法证明当时看板展示的值。正常退款需另定指标规则。

<a id="void-keys"></a>

## 作废后首付总人数正确，怎么变成另一位会员了？

**解决什么业务问题？** 付款号 `007` 属于当天注册的抽赏会员 A，`7` 属于更早注册的商城会员 B。把前者转成数字，可能错撤后者。两种结果的全站首付都是 1，品类和当天注册付费却恰好相反。

**建议怎么使用？** 在离线导入作废明细时，把更正号、原付款号按原始文本保留。有独立审批资料就给 [load_batch](../../labs/duckdb-first-payment-scopes/replay.py) 传同批 `VoidManifest`，提交前逐对核对，提交后用 `audit` 复查。少传清单时，单凭类型和外键无法识别已经写成文本 `7` 的错号。没有可信原始资料时，先暂停受影响日报。只需重算有效首付见[按批复核](#void-as-of)，渠道真实退款另看[部分退款](partial-refund-budget.md)。

- Python 3.12 或 3.13、pip、DuckDB 1.4.4。仓库根执行 `sh labs/duckdb-first-payment-scopes/verify.sh`。查看[最小接入和结果表](../../labs/duckdb-first-payment-scopes/README.md#void-keys)及[文件库断言](../../labs/duckdb-first-payment-scopes/verify_void_keys.py)。
- 2026-12-19 在 macOS arm64 实测。正确撤销后 12 月 1 日保留 B 的商城首付，A 的全站首付移到 2 日。错误配对被拒，未知原单整批回滚。重开换序重发返回 `REPLAY`，旧读事务结束后才看到新批。已封错的旧库只读保留，另建新库核对更正。未验真实审批、自动换库或跨数据流裁决。

<a id="signup-history"></a>

## 首付日报里，补录注册日后如何查当时的注册日付费人数？

**解决什么业务问题？** 付款并未改变，晚到的会员资料却让上周的「当天注册且付费」从 0 变成 2。只按批号限制付款和撤销，还会读到未来的注册日。

**建议怎么使用？** 要复核当时掌握的资料，用 DuckDB 离线保存初始会员快照，后续注册日更正与付款、撤销按同一批入库。按所查批号为每名会员取当时最后收到的注册日，再与付款日比较。只问当前口径就用最新快照和全历史付款。若要核实已发布数字，需另查[发布记录](#publish-generation)。若要算注册人均金额，转到[新客 LTV](signup-payment-ltv.md)。

- Python 3.12 或 3.13 配合 pip，导入任务按[建表及选版 SQL](../../labs/duckdb-first-payment-scopes/history.sql)建新库，调用 [load_batch 和 report](../../labs/duckdb-first-payment-scopes/replay.py)。注册信息缺失时保留付费会员。同批同会员重复会回滚整批，原批重送核对所有更正，已提交后的修改另开新批。
- 仓库根运行 `sh labs/duckdb-first-payment-scopes/verify.sh`。对照[断言](../../labs/duckdb-first-payment-scopes/verify_replay.py)和[接入示例与输出](../../labs/duckdb-first-payment-scopes/README.md#signup-history)。2026-12-17，DuckDB 1.4.4 文件库重开后，前三批的 12 月 1 日注册日付费人数为 0 → 2 → 1，全站首付均为 2。旧付款直接关联第三批注册信息会把第一批误算成 1。
- 本节需要统一会员键、可追溯的初始快照和完整更正批次，代价是保留输入和重扫历史。只验证本机单写入者与独立读连接。该次未验证 MySQL 联调或 BI 展示，[会员合并](#identity-history)另有实测，不能用当前快照推回已丢失的历史。

<a id="identity-history"></a>

## 两个账号合并后，商城首付没变，全站新增为什么少了一个？

**解决什么业务问题？** 老号上月付过抽赏，新号本月第一次买商城。按账号统计，新号是全站新增。按同一人追溯核对，他只是商城新客。误合并拆回后，复核中间那版仍要按当时的归属算。

**建议怎么使用？** 原始付款保留账号、上游能提供已核准的归属变更时，用 [DuckDB 按批复核](../../labs/duckdb-first-payment-scopes/README.md#identity-history)。在导出和报表之间把全历史有效付款映射到所查批次的主账号，再分全站和品类计算首付，最后筛日期。注册日取全组最早日，缺任一账号的注册日，暂不计该组的注册日付费。需保留历史并重扫。会员键固定时可沿用[注册日更正](#signup-history)。要查已经发出的汇总，另查[发布记录](#publish-generation)。

- 新库用[归属表和按批查询](../../labs/duckdb-first-payment-scopes/history.sql)。在 [load_batch](../../labs/duckdb-first-payment-scopes/replay.py) 传 `identities=[("A", "B")]` 合并，后批用 `[("A", "A")]` 拆回。不传沿用原归属。未知账号、链式或循环归属会回滚整批。重试核对原批完整变更，纠错另开新批。
- Python 3.12 或 3.13 加 pip，仓库根运行 `sh labs/duckdb-first-payment-scopes/verify.sh`。2026-12-18，macOS arm64、DuckDB 1.4.4，[六批实测](../../labs/duckdb-first-payment-scopes/verify_identity.py)中前三版同一天全站首付 1 → 0 → 1，商城首付始终为 1。[可复制示例与读回结果](../../labs/duckdb-first-payment-scopes/README.md#identity-history)另列同批撤销与注册日缺失的结果。
- 只验本地离线重算。没有原号、没有历史归属，无法仅靠今天的主号还原。该组未验证自动认人、同号按订单拆分、按付款发生时归属统计或真实 BI。仅个别付款挂错账号另看[逐笔更正](#payment-owner)。两处记录的是同一笔收款时，先做[付款去重](daily-sales-day-boundary.md#payment-source-reconciliation)。

<a id="payment-owner"></a>
## 只有一笔商城付款挂错会员，怎么纠正首付又保留旧日报？

**解决什么业务问题？** 老客 A 当天有两笔实收，只有商城那笔属于新客 B。把两个账号合并会把 A 的旧付款一起带过去，漏掉 B 的全站首付。

**建议怎么使用？** 有完整批次、稳定付款号和独立核准的更正时，选 DuckDB 离线逐笔复核。保留原付款，在计算首付前按所查批次更正这一笔的账号，再映射到人、重算双方全部有效历史。需留存并重扫明细。两号是同一人用[整号合并](#identity-history)，付款本身无效用[按原号作废](#void-keys)。本方案不转移资金，也不能证明当时看板显示值。

- 新库装[归属变更表和查询](../../labs/duckdb-first-payment-scopes/history.sql)。给 [load_batch](../../labs/duckdb-first-payment-scopes/replay.py) 传 `owner_changes=[("007", "A", 0, "B")]`。后续指令引用上次改号的批号。旧指令、同批作废或目标未知时整批回滚，已封批纠错另开新批。同一批重试核对完整内容。若上游已把 `007` 写成另一个有效号 `7`，可在导入前[核对独立审批清单](#owner-approval)。
- Python 3.12 或 3.13 加 pip，在仓库根运行 `sh labs/duckdb-first-payment-scopes/verify.sh`。见[接入片段与结果](../../labs/duckdb-first-payment-scopes/README.md#payment-owner)、[八批断言](../../labs/duckdb-first-payment-scopes/verify_owner.py)和[运行入口](../../labs/duckdb-first-payment-scopes/verify.sh)。
- 2026-12-20，macOS arm64、DuckDB 1.4.4。12 月 1 日付费人数由 1 变 2，全站首付由 0 变 1，商城首付仍为 1。已验读快照、合并时改号、拆回、迟到旧指令、重放、作废和只读重开。未验审批真实性、多写入者和线上 BI。

<a id="truncate-rebuild"></a>

## 首付日报重算失败，为什么回滚后旧数据仍为空？

MySQL 8.0 的 TRUNCATE 隐式提交了已有运行回执并清空整张表，后续遇到重复键回滚无法恢复。单发布者重算已确认的一天，删除目标日、插入完整行和成功回执要放在同一个 InnoDB 事务里。实测失败保留旧版商城 1、抽赏 2；正确提交后商城 0、抽赏 3，相邻日商城仍 9。并发发布和固定旧版阅读见[按代次](../../labs/mysql-first-payment-backfill/README.md#publish-generation)。

[教程](../../labs/mysql-first-payment-truncate-boundary/README.md) · [运行命令](../../labs/mysql-first-payment-truncate-boundary/verify.sh) · [独立连接校验](../../labs/mysql-first-payment-truncate-boundary/check.py)

<a id="draw-payment-attribution"></a>

## 付款成功但查不到会员，抽赏实收和首日实收怎么统计？

**解决什么问题？** 渠道维表未同步，会丢掉真实实收；先过滤维表再左连又会把已知站外渠道和未归因合并成一类。首单为 ¥7、当天还有 ¥3 时，若指标定义为首次抽赏当日实收，不能只算第一笔。

**建议怎么使用？** 先用全量有效抽赏历史定品类首付日，按报表日取付款事实并连接完整维表。分开目标渠道、待归因和明确排除，待归因不算未付款也不算新增。MySQL 实测总实收 ¥26；核准一笔 ¥7 属于 APP 的复购买家后，APP ¥15 → ¥22，已确认首日仍为 ¥10。 [接入与运行](../../labs/mysql-first-payment-attribution/README.md) · [统计 SQL](../../labs/mysql-first-payment-attribution/report.sql)。不代表实际 Quick BI 的口径或线上数据。

<a id="first-changes"></a>
## 更正后两类首付人数都没变，名单也一样吗？

只看规模用[互斥拆分](#first-product-tie)。核对新增名单时，在发布前用 DuckDB 比较两版封批的全站首次付费日和首个品类。两人互换归属不会影响人数。查十二月时，只要新旧任一首日在十二月就保留两侧，才能查出移到十一月的会员。按统一身份核对，身份本身变更时还要回看映射记录。

[差异 SQL](../../labs/duckdb-first-payment-scopes/first_changes.sql) · [断言](../../labs/duckdb-first-payment-scopes/verify_first_product.py) · [接入、命令和证据](../../labs/duckdb-first-payment-scopes/README.md#first-changes)。2026-12-26，DuckDB 1.4.4 本地实测，未联调 BI 或审批。

<a id="payment-fold"></a>
## 海外渠道首付提前入批，凌晨一点出现两次怎么办？

导入付款前保留偏移量，按 UTC 时刻比较付款与资料可用时间。付款等于封批时刻可以收录，晚于它就拒绝整批。统计仍按北京日，不改成 UTC 日。首选上游直接给 UTC 或带偏移的时间。只有当地时间和地区名时，回拨重复区间还要知道是哪一次，无法确认就隔离核对。

[导入入口](../../labs/duckdb-first-payment-scopes/replay.py) · [拒绝、重放与重开测试](../../labs/duckdb-first-payment-scopes/verify_replay.py) · [DuckDB 1.4.4 命令与证据](../../labs/duckdb-first-payment-scopes/README.md#payment-fold)

<a id="owner-approval"></a>
### 首付更正错移同名付款，为什么全站人数没变？

**解决什么业务问题？** 商城付款 `007` 和抽赏付款 `7` 都在 A 名下，修订号都是 0。误把后一笔改给 B，全站首付仍是 1，抽赏首付却多了 1 人。付款归属审批漏行也不能靠汇总发现。

**建议怎么使用？** 单笔改归属且有独立审批时，在 [DuckDB 封批入口](../../labs/duckdb-first-payment-scopes/replay.py) 传入 `owner_manifest`，核对批号及全部付款号、原账号、修订号、新账号。仅校验修订号能挡住过期指令，无法区分这两笔。缺少可信原件时先暂停争议批次发布。账号合并和付款作废分别走身份映射和作废流程。

[运行与重试步骤](../../labs/duckdb-first-payment-scopes/README.md#owner-approval) · [错单对照与重开断言](../../labs/duckdb-first-payment-scopes/verify_owner.py)。2026-12-30 在 DuckDB 1.4.4 单写者环境用合成审批数据验证，未接真实审批系统。
