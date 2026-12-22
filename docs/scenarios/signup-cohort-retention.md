# 注册留存率显示 0%，怎么知道是没人回来还是还没统计？

**解决什么业务问题？** 按注册日看 D1/D3/D7/D14/D30，D30 指注册后第 30 个业务日当天回来，不是 30 天内回来。只有目标日已经结束并确认访问数据完整，才把“没找到回访”显示为 0%。今日未结束、未来日和较早的数据断档应显示「待统计」。

**建议怎么使用？** 先按注册日期筛会员，按固定业务日历为每个指标生成观察日；再核对观察日的访问批次是否完整。只对已确认的观察日在精确日期按会员去重。每个指标的汇总是已完整队列的回访人数之和 ÷ 这些队列的注册人数之和，不平均百分比、不把未到期人群放进分母。

| 方案 | 适用条件与取舍 | 证据 |
| --- | --- | --- |
| MySQL 按日完成标记 + 注册队列 | 可在同一数据库发布访问事实和当日的完成标记；允许早日数据断档后独立补齐 | [MySQL 实测](../../labs/mysql-cohort-retention/README.md) · [长表 SQL](../../labs/mysql-cohort-retention/retention.sql) |
| DuckDB + 两端 Parquet | 访问明细分开交付，需要按版本检查缺交与跨端去重。需要可信清单和本地空间。 | [两端到齐再出数](#two-source-retention) · [核对命令与证据](../../labs/duckdb-cohort-retention/README.md) |
| DuckDB 按来源映射本地账号 | 每端独立编号且有整版不变的核准对照表。防止跨端重号、同人多号造成错算。需要保留映射版本和原件。 | [按归属核算 D30](#account-map) |
| DuckDB 按访问时刻核对账号归属 | 同一天内账号换绑，需原始访问时间和核准的历史区间。空档或多重归属时暂停整份文件。 | [按时点计算留存](#visit-time-owner) |
| DuckDB 按观察日选择来源 | 小程序上线或网页停采，按预先确认的有效期确定应交端。需要固定排期和统一会员键。 | [上线、停采与来源断档](#source-calendar) |
| DuckDB 按发布号保存留存 | 需要复核同日补交前的报表。要维护发布号并保存每期结果和回执。 | [早报与晚报](#published-retention) |
| DuckDB + 全量注册快照 | 注册日期会更正或名单会撤人。保留各版文件及清单，按发布号复核。固定名单不需要多存副本。 | [注册换版实测](#signup-version) |
| 可信的连续完成水位 | 已有机制证明此前每一日均完整，不存在跳载；只有「最大成功日」不能证明连续 | 设计备选，未实测跨版本或跨库水位，多来源缺一不能标完成 |

## 接入位置

1. 注册与访问接入层先把真实 UTC 时刻按同一业务时区转换成日期，并使用稳定会员键。注册队列应已结算完成，分母每个会员一次。访客或没有稳定会员键的访问不算会员回访。
2. 数据批次核对完整后，在事务中发布访问数据和对应观察日的完成标记。同一 MySQL 查询读取两者一致快照。跨库或跨多个来源时应设计统一的可读发布版本，不把一个来源完成当全量完成。
3. 数据集绑定注册起止（末日排除）和当前业务日。注册月份只筛注册数据，不要同时裁掉次月访问。将 `COHORT` 展示成留存矩阵，空值显示「待统计」，而不是 BI 默认填零；`TOTAL` 使用 SQL 的已观察分子与分母，并展示覆盖队列数。无注册队列与有队列尚不可统计也要区分。

运行 `sh labs/mysql-cohort-retention/verify.sh`，比对跨月 D30、真零、缺批次和回补前后。全站首次付款见[首付场景](first-payment-cohort.md)，累计消费金额见 [新客首日消费与累计 LTV](signup-payment-ltv.md)，两者不替代精确第 N 日的活跃留存。未接现网采集或 Quick BI。

<a id="two-source-retention"></a>

## App 与网页分开交访问文件，D30 怎么算？

**先确认两端交齐，再按会员去重。** 当两个来源按日导出 Parquet，有统一会员键和可信交付清单时，推荐用 DuckDB 在本地核对。网页文件没到，即使 App 已看到回访，也先将该队列标为待统计。两端都交了合格的零行文件才可确认两端当天都无记录。若已有同库原子发布的全日完成标记，优先用上方 MySQL 路径，免去文件复制、收件和版本管理。

1. 导出后按[表结构](../../labs/duckdb-cohort-retention/schema.sql)装入固定注册快照。[导入函数](../../labs/duckdb-cohort-retention/load.py)在同一事务登记每日每端回执和访问明细，检查封存日、摘要、行数和分区。重复交付不重复写，同版冲突先隔离核查，修订另开版本。
2. 报表绑定版本、注册起止日期、业务日和 N。[查询](../../labs/duckdb-cohort-retention/report.sql)只看精确目标日，不要求从注册日起连续交齐。两端必须同版，今天和未来仍待统计。覆盖人数和实际回访人数分别展示，不能把各端人数相加。
3. 仓库根运行 `sh labs/duckdb-cohort-retention/verify.sh`。2026-12-16 在 macOS arm64、CPython 3.13.7、DuckDB 1.4.4 [实测](../../labs/duckdb-cohort-retention/README.md#evidence)，同一会员跨端三次计一人，双空批为 0/1，缺网页的队列不进分母。补交后汇总从 1/3 变为 2/4。见[运行入口](../../labs/duckdb-cohort-retention/verify.sh)和[重放、回滚与重开核对](../../labs/duckdb-cohort-retention/verify.py)，另有[五个窗口的独立校验](../../labs/duckdb-cohort-retention/verify_windows.py)。

上述收件示例验证了单进程、单写入者的文件交接。空批的日期和来源依赖可信清单。不能证明上游没漏报、自动合并跨端身份或还原同日某一分钟的看板。

<a id="published-retention"></a>

## 下午补交网页文件后，同一版 D30 变了，早报如何对账？

**按发布号保留当时的数字和文件清单。** 需要复核已经交付的报表时，在展示前保存一次查询。文件版号相同，收件日相同，也可能上午缺交、下午才补齐。只需要当前进度就沿用[当前查询](#two-source-retention)，少存一套报表。已有同库完成标记可继续走 MySQL，当前按发布号回看的实测仅覆盖 DuckDB。

- **接入**　在固定注册快照、统一会员键和可信两端文件的前提下，沿用上方收件步骤。执行[发布表结构](../../labs/duckdb-cohort-retention/publication.sql)。报表作业调用 [publish](../../labs/duckdb-cohort-retention/publication.py)，按全库唯一发布号在同一事务保存参数、队列、汇总和当时可见的目标日回执。把发布号随报表交付。复查时用 `read_release`，不重跑当前查询。
- **重试与订正**　同一发布号和参数重试取原结果。补交后要刷新则用新发布号。换参数沿用旧号会被拒绝。同号抢写或丢响应时，在新连接查原号。读库失败先停发，确认未提交且原任务已结束才能重算。只在提交成功后展示。查无发布号与已发布空队列分开处理。
- **验证**　2026-12-17 在 macOS 26.5 arm64、CPython 3.13.7 和 DuckDB 1.4.4 用[真实 Parquet 文件和本地文件库](../../labs/duckdb-cohort-retention/verify_publication.py)验证。8 名注册会员中，早报缺网页，1/3 回访，5 张回执。晚报补齐后 2/4，6 张回执。核对早报仍为 1/3。另验发布中补交、提交前后进程退出、同号竞争、重开读回与[五窗口比对](../../labs/duckdb-cohort-retention/verify_windows.py)。

仓库根执行[验证入口](../../labs/duckdb-cohort-retention/verify.sh)，核对[依赖、示例与输出](../../labs/duckdb-cohort-retention/README.md#published-retention)。

```sh
sh labs/duckdb-cohort-retention/verify.sh
```

每次发布需额外存放矩阵与文件回执。竞争只验证了同一进程内两个写连接的交错。进程退出后由另一个进程重开库核对。没有提前保存报表就无法反推任意时刻看到的数字。未验多进程同时写、独立备份、真实采集或 BI 送达。

<a id="source-calendar"></a>

## 小程序上线、网页停采，D30 还要等哪些文件？

**解决什么业务问题？** 11 月 8 日注册的会员，D30 是 12 月 8 日。若小程序当日上线，只收齐 App 和网页就定稿会漏算。网页从 9 日停采后，继续等 9 日的网页文件又会让后面的队列一直待统计。

**建议怎么使用？** 以注册日加 N 得到的**观察日**为准，事前确定每端的有效期。稳定的两端交付继续用[默认方案](#two-source-retention)，同库已有可信全日完成标记可用上方 MySQL 路径。只在采集范围按日变化、能事先确认排期且已有统一会员键时，引入来源有效期表。

1. 在新的本地 DuckDB 文件中用 [initialize_calendar](../../labs/duckdb-cohort-retention/load.py) 一次性建立[来源表与有效回执视图](../../labs/duckdb-cohort-retention/schema.sql)。停采前的观察日可以迟交，停采当天的文件不收。采集故障仍是缺交，不能缩短有效期掩盖缺报。
2. [留存查询](../../labs/duckdb-cohort-retention/report.sql)按日逐端核对同版回执，再跨端去重。缺小程序为 `MISSING_MINI`，已到期但排期断档为 `NO_PLAN`，两者都不进汇总分母。应交来源全部封空才可认定整日没有访问。即使收到过其他会员的访问，当前队列也可能是 0%。
3. 用 [publish](../../labs/duckdb-cohort-retention/publication.py) 保存结果和有效回执。补交后要刷新，另用新号发布。[原号回看](#published-retention)仍取早报。来源排期变更需另建库核对，未验证旧库迁移或在线切换。

在仓库根运行 `sh labs/duckdb-cohort-retention/verify.sh`。2026-12-17，macOS arm64、CPython 3.13.7、DuckDB 1.4.4 与真实 Parquet 文件，实测 D1、D3、D7、D14、D30。停采端残留访问若不筛选会算成 2/2，按排期得到 1/2。补交前后早晚报分别为 2/5 和 4/8。[最小示例、命令与输出](../../labs/duckdb-cohort-retention/README.md#source-calendar) · [切换和失败断言](../../labs/duckdb-cohort-retention/verify_calendar.py)。合成会员，未接真实采集或 BI。

<a id="account-map"></a>

## 两端都有账号 007，同一人又有多个号，D30 到底算几人？

**先按来源和本地账号找到会员，再按会员去重。** 如果各端已经统一会员号，直接走[跨端文件核对](#two-source-retention)。只有端内号时，需要已确认的归属表。账号在同一版内会被回收或换绑时，先[按访问时点核准归属](#visit-time-owner)，不能用今天的对照表回填历史。

- 在批次导入前用 [DuckDB 绑定映射](../../labs/duckdb-cohort-retention/accounts.py)。每个访问版固定一份映射，保留文本前导零。[收件时](../../labs/duckdb-cohort-retention/load.py)按版本、来源和本地账号匹配。映射重号拒绝绑定，漏号整件回滚，缺端的队列仍是待统计。
- 若文件写错，在核准后重交尚未入库的文件。若归属有误，换映射号和访问版，重新交齐各端，再用[新发布号](../../labs/duckdb-cohort-retention/publication.py)出报。旧报按原号复核。仅注册日变动时用[注册快照更正](#signup-version)。
- 在仓库根运行 `sh labs/duckdb-cohort-retention/verify.sh`。2026-12-20，macOS arm64、DuckDB 1.4.4、真实 Parquet 文件。[五条访问的断言](../../labs/duckdb-cohort-retention/verify_accounts.py)表明直接比本地号只算到 2/3，按来源映射得到 3/3。修正一条归属后新版为 2/3，旧版仍为 3/3。见[接入、查账 SQL 和完整输出](../../labs/duckdb-cohort-retention/README.md#account-map)。合成数据，未验证真实账号归属或身份推断。

<a id="visit-time-owner"></a>

## 同一天账号换绑，访客总人数一样，为什么 D30 从 100% 变成 50%？

**先核对访问当时的会员。** 11 月 7 日注册 A、B，X 在次日注册。12 月 7 日实际回来的是 A、B。拿日末绑定关系回填，名单变成 B、X。两边都是 2 名访客，目标队列只剩 B 被算作回访。

- 已有访问时的统一会员号，用[分端去重](#two-source-retention)。一个访问版内归属不变，用[固定映射](#account-map)。确有换绑时，额外保留可信的访问时刻和归属区间。只有当前关系或日期，无法确定换绑当天是谁回来。
- 在[收件事务](../../labs/duckdb-cohort-retention/load.py)中，按访问版、来源、账号和[左闭右开时段](../../labs/duckdb-cohort-retention/history.py)逐行核对。中午换绑，正午这一条归新会员。未命中或同时命中多人，整份文件和回执一起回滚。不得以零留存代替缺交。归属更正需要新访问版、新映射号和新发布号，保留旧报。
- 运行 `sh labs/duckdb-cohort-retention/verify.sh`。[依赖、接入及核对](../../labs/duckdb-cohort-retention/README.md#visit-time-owner) · [文件、回滚与重开断言](../../labs/duckdb-cohort-retention/verify_transfers.py)。2026-12-22，macOS arm64、CPython 3.13.7、DuckDB 1.4.4 与 Parquet 实测。提交后丢回复，原件重试共 4 条访问、D30 为 2/2。换绑时间更正后，新版 1/2、旧版 2/2。未接真实身份服务，未验证上游归属准确性。

<a id="signup-version"></a>
## 注册日期改了，访问明细没变，D30 为什么从 100% 变成 0%？

**解决什么业务问题？** 11 月 7 日、8 日各注册一人。两人分别在 12 月 7 日、8 日回来。上游对调了两人的注册日期，每日注册数看起来完全一样，但两人都不再恰好在第 30 天回来。只比总人数会漏掉这次更正。

**建议怎么使用？** 需要解释历史报表时，先按发布号查原结果。要隔离注册更正的影响，保持访问版本、实际到件、观察日排期及报表日期一致，另取发布号指定新注册全量。先比文件清单，再比两个版本中每个会员的注册日和目标日。若新名单改变了目标日范围，所需文件也会变。只有访问文件迟到时沿用[原发布流程](#published-retention)，无需复制名单。

- 在导出与报表之间用 [DuckDB 表结构](../../labs/duckdb-cohort-retention/publication.sql) 和[名单导入](../../labs/duckdb-cohort-retention/snapshots.py)保存封存版本，同版同内容重复到件保留首次收件日。每版独立替换，不能把撤掉的人从旧版拼回来。没有可信全量或统一会员键时先补上游契约。
- [发布事务](../../labs/duckdb-cohort-retention/publication.py)同时保存参数、结果和到件清单。原号重试读取已存结果，换版必须换号。提交结果不明时重连查原号。缺来源的队列仍待统计，不能把缺交解释成更正后的零留存。
- 2026-12-18，macOS arm64、DuckDB 1.4.4 本地文件实测，同一批五份访问件下旧版 2/2、新版 0/2。小程序未交时分别只有 1/1 和 0/1。见[复现命令与查询输出](../../labs/duckdb-cohort-retention/README.md#signup-version)、[验收用例](../../labs/duckdb-cohort-retention/verify_snapshots.py)和[运行入口](../../labs/duckdb-cohort-retention/verify.sh)。未验证线上导出、身份映射或老库迁移。
