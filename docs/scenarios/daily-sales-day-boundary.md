# 北京时间销售日报，为什么凌晨的付款落到了昨天？

**解决什么业务问题？** 付款落在今天凌晨，却被按 UTC 午夜的分桶归到昨天。给错误日期补零不会修正金额。另一类问题是日报只选几天，却读取大量历史数据；改 `GROUP BY` 本身并不能证明少读了数据。

**建议怎么使用？** 明确报表按实际付款时间还是下单时间。若按下单日重导后金额翻倍，先查[同日旧分片](#order-reexport)。若统计实付日报，在应用里按北京时间计算起止日期对应的时间戳，用原始付款时间的半开区间筛选，再按北京时间归日。最后左连完整的日期表补零。对于只查少数日且有合适索引的 MySQL 表，用真实执行计划核对读取范围，不把某个索引当作固定答案。

| 方案 | 适用条件与取舍 | 当前证据 |
| --- | --- | --- |
| JDK 日历年归档键 | 已有可信结算日期；日报不与周报混用字面格式 | [真实跨年文件碰撞](#archive-calendar-date) |
| MySQL：原始时间范围 + 北京日期聚合 | 直接查订单或支付事实，日期少，已有或能评估合适的索引；先保证口径正确 | [MySQL 样例](../../labs/mysql-daily-sales-range/README.md)，校验临界时刻、补零和读取行数 |
| MySQL 毫秒资金事实：按收款与退款各自的生效日 | 已能取得可信生效时间，且要区分毛收款、退款和下单金额；缺时间需对账 | [收款与退款发生日实测](../../labs/mysql-daily-sales-range/README.md#movement-clock) · [资金日报 SQL](../../labs/mysql-daily-sales-range/movement.sql) |
| ClickHouse：增量聚合＋合并状态 | 看板重复聚合大量明细；适合每笔只进一次、不会更正且回填边界明确的场景 | [ClickHouse/chDB 支付汇总](../../labs/clickhouse-payment-rollup/README.md)，独立实测，不是 MySQL→ClickHouse 联调 |
| ClickHouse 可更正支付日报 | 有权威版本、数据量允许整批重算且看板读得多 | [按支付身份重建](#payment-rebuild) · [漏日时保留上版](#payment-coverage)，单发布者 |
| DuckDB 按渠道或滚动七日统计买家 | 订单已归日，离线核对重复购买。滚动查询需要前六天资料和独立封账，不能加各日去重人数 | [同日多单、跨日复购与缺报](#rolling-buyers) |
| DuckDB 七日净买家 | 区分付款窗口与退款截止日。按原单核对，缺退款封账时只展示已核实的毛实付 | [退清后重算有效买家和复购](#net-rolling-buyers) |

## 接入顺序

1. 由服务端将用户选的本地开始日、结束日转换成 UTC 时间边界。若 UI 的结束日包含当天，传给 SQL 的结束边界是**下一日零点**，不拼 `23:59:59`。按原表实际时间单位绑定。
2. 报表数据集用 [日报 SQL](../../labs/mysql-daily-sales-range/daily.sql)，先在 `WHERE` 用 `paid_epoch_s >= start AND paid_epoch_s < end` 限定事实，再把入选的每一笔转为北京日期汇总。金额用分，类型不使用浮点；如有多个渠道，先保证映射的是实际成功付款且不重复计入。
3. 日期表只负责显示范围中的空日。若来源断流或某天覆盖不明，显示未知而不是零。零金额日、未付、退款或撤销需要按本业务确认口径。
4. 用 [实测查询与对照](../../labs/mysql-daily-sales-range/README.md#实际执行计划)检查查询：两种日期过滤先核对结果相等，之后才对比访问范围和过滤前的行数；不要把默认开启索引条件下推后输出的行数，当作扫描的索引条目数。全站首付不是这个查询，见[首付历史与补录](first-payment-cohort.md)；不能先裁掉全站首付所需的历史。

运行 `sh labs/mysql-daily-sales-range/verify.sh` 复核秒级日界和执行计划。运行 `sh labs/mysql-daily-sales-range/verify.sh --movement` 复核毫秒资金事实的两个发生日。两项分别测试真实 MySQL 8.0.46 的合成资料，不认定现网字段或性能。

### 下单日、实付日、回调日和退款日不要混用

- **按下单日统计订单金额**用订单创建时间，并明确计不计未付；**按收款日统计毛实收**用可信的支付生效时间。回调或导入时间只记录消息何时到达。已成功但没有生效时间的事件进[待对账清单](../../labs/mysql-daily-sales-range/movement-reconcile.sql)，不能改用提前的下单日或晚到的回调日。
- **按退款日统计资金流出**用确认退款的生效时间；同一订单可能有不同的部分退款。退款不改写原收款日的毛实收。若财务要求把退款归回原销售日、算净收入或以结算入账日为准，另定义指标，不能把这个现金活动例子当作政策。
- 按源的渠道与商户范围、事件种类和稳定业务流水号防重；不要按消息投递号或全都按订单号去重。实际回调验签、账本状态和重复资金核对是[另一套验证](payment-notify-idempotency.md)。

<a id="payment-source-reconciliation"></a>

### 商城和收银台都有一笔款，怎么避免重复？

**建议：** 先用权威「支付渠道＋商户＋交易号」核对，加出来的是已核实部分、不是全部实收。同一身份的金额、会员、实付时间一致才计一笔。解析不了或冲突先单列，不按金额去重，也不要先按某天剪掉参与核对的来源行。有可靠且唯一的支付事实表时，直接从该表聚合更简单。

[两来源 MySQL 8.0.46 核对与日报实测](../../labs/mysql-payment-source-reconciliation/README.md) · [身份核对 SQL](../../labs/mysql-payment-source-reconciliation/reconcile.sql) · [日报汇总 SQL](../../labs/mysql-payment-source-reconciliation/daily.sql)：三笔各 ¥7，直接相加 ¥28，按金额去重 ¥7，核实结果 ¥21；新增可核实映射后 ¥24，但仍有待核对。没有接 Quick BI、生产数据、真实渠道或退款。

<a id="payment-rebuild"></a>

## 支付数据会重投、改买家或跨天换渠道，日报怎样纠错？

**解决什么问题？** 一笔款从昨晚 app 改到今天 web，旧日不能残留。只改买家也可能改变区间去重人数，即使每天的金额、笔数、人数都相同。

**建议怎么使用？** 已有唯一、只追加的支付事实时，用[原增量视图](../../labs/clickhouse-payment-rollup/verify.py)。来源允许更正且读取不频繁时，可直接按最高版本查明细。小型看板反复查询、需要失败时沿用上版时，选[封存、重建与发布](../../labs/clickhouse-payment-rollup/rebuild.py)。代价是整批扫描、去重集合和额外存储。多来源先做[支付身份核对](#payment-source-reconciliation)，实际退款按资金发生日处理，不能把退款当作误记撤销。

- 先[核对来源是否缺日](#payment-coverage)。确认历史齐全后，由一个任务发布。按商户和收款号合并同版重投，同一版本内容冲突就停止发布。按最高版本选整行，再看有效性、北京日期和渠道。ClickHouse 用独立汇总表重算，区间合并买家状态，不能加各日人数。逐组检查买家集合，避免人数对上却认错人。
- 切换前记录批号及输入、旧表、候选表 UUID。进程中断后先查线上 UUID，已切换就返回原结果，未切换就核对原计划并继续发布。整批历史缺失保留上版，历史齐全且全部撤销才发空结果。
- 仓库根目录按[固定依赖](../../labs/clickhouse-payment-rollup/requirements.txt)准备 Python 3.13 虚拟环境，执行 `.venv-clickhouse/bin/python -B labs/clickhouse-payment-rollup/verify_rebuild.py`。[断言](../../labs/clickhouse-payment-rollup/verify_rebuild.py)与[复现命令、查账 SQL 和输出](../../labs/clickhouse-payment-rollup/README.md#rebuild)覆盖重投、身份纠正、跨日迁移与两次进程退出。
- 2026-12-18，macOS arm64、chDB 4.0.2 内嵌 ClickHouse 25.8.2.1。两笔共 3100 分，纠正买家后区间人数从 1 变 2。改日、改入口和金额后只剩次日 web 两笔 3400 分。未验外部付款、MySQL 同步、多发布者或集群切换。

<a id="payment-coverage"></a>

## 支付日报源表有数据，却少了一天，怎样判断能不能发布？

**先区分零笔与漏采。** 上游可能迟交或缺分区时，建议由调度任务固定北京日期范围，再用独立账本的逐日封账清单核对。只在核齐后重建、换表。给缺失日期补零会把漏采伪装成零收入。若上游已经完整核对，可用[原重建流程](#payment-rebuild)节省逐日排序和摘要成本。

- 在单发布者任务中先封存本批全部修订。清单按天写明是否封账、去重修订数和 SHA-256。每个日期都必须出现一次，零笔日也需要封账。完全相同的重投折叠，同版冲突拒发。更正跨天时按各版实付时间分别核对，撤销和旧版都要在场，最后才取每笔最高版本。
- 核对失败继续展示上次成功结果及其时间。换表计划同时记录日历、清单摘要与表 UUID。进程重启后用原清单核对，防止内容被替换或反向换表。凭据缺失时暂停并核查来源。
- [封账规则与 SQL](../../labs/clickhouse-payment-rollup/coverage_manifest.py) · [重建发布](../../labs/clickhouse-payment-rollup/rebuild.py) · [独立封账样例、缺日和进程退出验证](../../labs/clickhouse-payment-rollup/verify_coverage.py) · [固定依赖](../../labs/clickhouse-payment-rollup/requirements.txt) · [命令与查账证据](../../labs/clickhouse-payment-rollup/README.md#payment-coverage)

在仓库根目录按实验说明准备 Python 3.13 虚拟环境，运行以下命令。

```sh
.venv-clickhouse/bin/python -B labs/clickhouse-payment-rollup/verify_coverage.py
```

2026-12-18，macOS arm64、chDB 4.0.2 内嵌 ClickHouse 25.8.2.1。漏掉 12 月 18 日时，原流程把 3100 分覆盖为 1200 分。启用清单后拦截缺日、等额换单、漏撤销和等量换买家，仍为 2 笔、3100 分、1 位买家。全部误记均有撤销记录时才发布空结果。只测小规模合成账本，未验证真实支付方封账、签名或集群。若两端同时漏记，须另找独立来源对账。

<a id="jdbc-session-timezone"></a>

## JDBC 回读时刻正常，为什么销售日报还是串到前一天？

**用独立连接检查 TIMESTAMP 真实时刻。** 若应用驱动假定 UTC 而会话按 +08:00，写入和原连接读出可能互相抵消。选用同一 UTC 解释的驱动与会话，业务日报的日界仍按北京时间换算，查询用半开区间。上线前确认已有 NOW() 和连接池会话约定；这不自动修旧数据。

2026-12-19 真实 MySQL 8.0.46 + Connector/J 8.4.0：错配时同连接看对，但独立 UTC 查询把 ¥12.50 算前一天；对齐后前／当／次日分别 ¥0.70／¥12.50／¥0.90。[依赖、配置、运行方法](../../labs/mysql-jdbc-sales-timezone/README.md) · [真实 JDBC 断言](../../labs/mysql-jdbc-sales-timezone/Verify.java) · [临时数据库夹具](../../labs/mysql-jdbc-sales-timezone/verify.py) · [脚本](../../labs/mysql-jdbc-sales-timezone/verify.sh)。

<a id="archive-calendar-date"></a>

## 元旦销售日报归档，为什么覆盖了去年同一天？

ISO 风格的周规则下，2027 年 1 月 1 日会落在 2026 周所属年。不能用 `YYYY-MM-dd` 拼日账键；统一用北京时间 LocalDate、日历年和文件内日期复核。真实本地文件对照：旧键碰撞，修正后 2026-01-01 的 1200 分与 2027-01-01 的 2400 分分别保留。未连支付库及对象存储。

[接入和命令](../../labs/jdk-strict-settlement-date/README.md#archive-date) · [真实 CSV 验证](../../labs/jdk-strict-settlement-date/VerifyArchive.java)

<a id="host-publishers"></a>

## 两个补算进程争发支付日报，怎样阻止旧批换回旧账？

**解决什么业务问题？** 定时任务写了发布计划还没换表，人工重算就到了。如果两方只看表名，晚到的旧批会覆盖已纠错或撤销的金额。

**建议怎么使用？** 同机运行时用同一个稳定文件锁，覆盖读取计划、校验、换表和验 UUID。未完成的原批先带原清单恢复；新批等待，已发布的批重试不交换。换表只保证名字切换原子，不替代发布者互斥。不同主机另验协调方案。

`sh labs/clickhouse-payment-rollup/verify-publishers.sh` 在 2026-12-21 用 ClickHouse Server 22.8.5.29 实测：计划后强停保留 1200 分，恢复原批为 1500；撤销后换表强停保持 0，旧批不换回。[依赖、流程、验证范围](../../labs/clickhouse-payment-rollup/README.md#host-publishers) · [独立进程断言](../../labs/clickhouse-payment-rollup/verify_publishers.py)。未验跨机互斥、服务端崩溃和真实支付渠道。

<a id="rolling-buyers"></a>
## 今天往前七天，买过的人有多少，回来再买的有多少？

**解决什么业务问题？** 会员跨日、跨渠道付款，各日人数和各渠道人数相加都会重复。同日两单算多次购买，但只贡献一个付款日。若只提取今天的明细，又会漏掉前六天的购买记录。

**建议怎么使用？** 在已有唯一订单、会员身份和北京付款日的离线报表中，把展示日作为窗口截止日。先向前取足六天，按每个截止日和会员分别数订单数、不同付款日数。业务要求隔日再买时看至少两天，允许同日多单时看至少两单。游客可贡献金额和订单，不能当成已知会员。要找历史上首次付款的会员，另查[首次付费](first-payment-cohort.md)。

- **日内按渠道拆分**可用 [DuckDB 渠道与总计 SQL](../../labs/duckdb-distinct-buyer-rollup/report.sql) 和[原例断言](../../labs/duckdb-distinct-buyer-rollup/verify.py)。未知渠道和全站总计用分组标识区分。原例 2026-12-05 在 Debian 13 x86_64、Python 3.12.16、DuckDB 1.4.4 验证，渠道小计人数之和 4，全站 3。原例不校验封账。
- **连续七个业务日**用[表结构](../../labs/duckdb-distinct-buyer-rollup/rolling-schema.sql)、[逐窗查询](../../labs/duckdb-distinct-buyer-rollup/rolling.sql)和[覆盖与更正断言](../../labs/duckdb-distinct-buyer-rollup/verify_rolling.py)。独立封账与逐单核对通过才显示数字。缺报时受影响窗口返回待核日期，补齐后重算。先处理[重投与更正](#payment-rebuild)，不要把修订明细直接计作新订单。
- 仓库根目录运行 `sh labs/duckdb-distinct-buyer-rollup/verify.sh --rolling`。[依赖、接入与核对表](../../labs/duckdb-distinct-buyer-rollup/README.md#rolling-buyers) · [脚本](../../labs/duckdb-distinct-buyer-rollup/verify.sh)。2026-12-22 在 macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4 复跑原例并实测另一组滚动数据。12 月 7 日截止有 3 位买家，2 位至少两单，1 位跨日复购。等额改买家获批后分别为 4、1、0。本次只验证毛实付。扣回退款另见[七日净额](#net-rolling-buyers)，未验真实封账或跨库联调。

<a id="net-rolling-buyers"></a>
## 一周买了两天，第二单后来全退，还算复购吗？

**先问报表要回答哪一天的问题。** 若看实际付款行为，保留[毛实付买家](#rolling-buyers)。若看退款后还留下几笔有效购买，建议按原订单扣除截至指定日期已成功的退款。只剩一分钱仍算一单，全退只去掉这笔。会员在窗口里没有其他正余额订单时才退出买家数。

| 要回答的问题 | 计算方式 |
| --- | --- |
| 每天结束时，过去七天有多少人还保留有效购买？ | 每一行用自己的展示日作退款截止，不用后一天的成功退款去改前一天的行。 |
| 统一复核到 9 日，1 至 7 日的购买还剩多少？ | 只延长退款核对到 9 日。8 日、9 日新付款仍排除。分次退款按原单累加，其他订单的退款不抵这笔。 |
| 今天实际退了多少钱，或者还可以再申请退多少？ | 资金流出看[退款发生日](../../labs/mysql-daily-sales-range/movement.sql)。申请时查[未决额度](partial-refund-budget.md)。新客人均指标另查[净 LTV](signup-payment-ltv.md#first-day-net)。 |

在离线看板查询层复用[支付窗口](../../labs/duckdb-distinct-buyer-rollup/rolling.sql)，加入[退款事实和封账](../../labs/duckdb-distinct-buyer-rollup/refund-schema.sql)。用 [report](../../labs/duckdb-distinct-buyer-rollup/net_rolling.py) 传展示首尾日和可选复核日。[DuckDB 查询](../../labs/duckdb-distinct-buyer-rollup/net-rolling.sql)按原单核对，再统计正余额订单和登录会员。同日两单可以算多单，跨日复购需要两个不同付款日。游客只计金额与订单。

缺退款封账、同额换原单、累计超退或退款早于付款时，受影响窗口的五个净指标为 `NULL`，仍可展示核对通过的毛实付。先查待核日期并按批准结果更正，再重查。按日归集无法判定同一天内的先后顺序，也无法按数据到达时间还原当时的屏幕。如能提供准确时刻，见[同日时序核对](#same-day-clock)。

从仓库根运行 `sh labs/duckdb-distinct-buyer-rollup/verify.sh --net`。见[接入、命令和核对表](../../labs/duckdb-distinct-buyer-rollup/README.md#net-rolling-buyers)与[断言](../../labs/duckdb-distinct-buyer-rollup/verify_net_rolling.py)。2026-12-23 在 macOS arm64、Python 3.13.7、DuckDB 1.4.4 上实测。固定 1 至 7 日，毛实付 850 分。7 日日末净 830 分、3 位买家、1 位跨日复购。复核到 9 日变为 380 分、2 位买家、0 位跨日复购。使用合成输入和真实文件库，未接真实支付渠道、跨库封账或 BI。


<a id="cross-day-clock"></a>
## 次日复核七日净买家时，跨日退款时间与账日不符

若跨日退款也需要逐笔核时，在 [timed_report](../../labs/duckdb-distinct-buyer-rollup/timed_report.py) 指定 `include_cross_day=True`。冻结七日付款范围，延长退款观察期。原单或退款时刻缺失、日期冲突、先后不明时，保留毛指标，暂停受影响窗口的五项净指标，按退款号回源更正。只有同日退款能提供时刻时，沿用[默认模式](#same-day-clock)，它依赖上游保证跨日日期可靠。

[核对用例](../../labs/duckdb-distinct-buyer-rollup/verify_times.py) · [运行与输出](../../labs/duckdb-distinct-buyer-rollup/README.md#cross-day-clock)。2026-12-25 DuckDB 1.4.4 实测，7 日日末净买家为 1，延至 8 日复核时因 r3 待核，更正后为 0。未验证真实渠道时钟。

<a id="same-day-clock"></a>
## 同日退款早于付款，七日净买家还能发吗？

先保留核对通过的毛实付，暂停受影响窗口的净指标。按日统计会把 09:59 的退款从 10:00 的同日付款中扣掉。若上游已保证顺序，只需[按日核对](#net-rolling-buyers)。需要独立复核时，给同一业务日的原单和成功退款补上可信的业务时刻。缺时刻、日期不符或先后无法确定时，查退款号并更正，结束旧读事务后再查。只有日期时不能假设当天的退款一定更晚。

[原按日报表](../../labs/duckdb-distinct-buyer-rollup/net_rolling.py) · [带时间核对的报表](../../labs/duckdb-distinct-buyer-rollup/timed_report.py) · [验证用例](../../labs/duckdb-distinct-buyer-rollup/verify_times.py) · [接入与结果](../../labs/duckdb-distinct-buyer-rollup/README.md#same-day-clock)。执行 `sh labs/duckdb-distinct-buyer-rollup/verify.sh --times`。2026-12-24，DuckDB 1.4.4 实测两名买家，早退时净买家待核，更正后为 1，延长退款核对至次日为 0。未验证真实交易系统的时钟或到达版本。

<a id="parquet-split-timestamp"></a>

## 新旧 Parquet 列名一致，为什么支付日报还是串天？

**解决什么问题？** 一批导出是北京时间本地墙钟，另一批是 UTC 时刻。合并不报错，全期 2,200 分没变，指定日却把 1,700 分算成了 700 分。

**怎么使用？** 先[排查缺值](#payment-null)，核对每组文件的来源声明和列类型，分别把时区明确成真正的时刻，再由同一业务时区取日期。无时区不能猜，错配不发布。 [PyArrow 写入与 DuckDB 实测](../../labs/arrow-duckdb-payment-day/README.md) · [运行和断言](../../labs/arrow-duckdb-payment-day/check.py)。两路无重叠的合成数据，不是生产日报或渠道集成。

<a id="iso-week-report"></a>

## 元旦所在周被拆成两周，人数又多算了，怎么修？

**解决什么问题？** 周一开始的销售周可能跨自然年。把自然年拼到 ISO 周号上会拆开本来相同的一周；把日付费人数相加，也会重复计算同一人。

**建议怎么使用？** 用北京时间周一作为周报主键，ISO 周标签用 MySQL `YEARWEEK(week_start,3)` 生成。选取跨年但连续的七天，从已去重的实付事实算周内独立买家，检查七天内每个来源都明确封账。缺报就暂不发布，不把它补成零。若指标要最近七天而不是自然周，用同页滚动窗口方案。

[接入与运行](../../labs/mysql-sales-iso-week/README.md) · [周报 SQL](../../labs/mysql-sales-iso-week/weekly.sql) · [实测脚本](../../labs/mysql-sales-iso-week/verify.py)。MySQL 8.0.46 实测 2026-12-31 与 2027-01-01 同属 2026 第 53 周；补齐空日报后得 4 笔、1000 分、3 人。未接真实支付或 BI。

<a id="payment-null"></a>

## 支付日报笔数正确但实收少了，空金额可以填零吗？

除非来源明确给出零分，否则暂停发布。DuckDB 的 `count(*)` 计入空金额那行，`sum(cents)` 会跳过它。缺付款时间也不能拿导出日代替。对已封存且互不重叠的两份 Parquet，在[按来源归日](#parquet-split-timestamp)前由 [PyArrow 分批检查](../../labs/arrow-duckdb-payment-day/check.py)金额和付款时间。代价是多读两列。若来源少了一整笔，仍需[独立清单对账](#payment-manifest)。

2026-12-26，PyArrow 26.0.1 与 DuckDB 1.5.0 实测，旧查询把一笔 700 分加一笔未知金额报为两笔 700 分。新流程拒绝该批，源端补齐后两个会话时区都得到两笔 1700 分。替换日报要按[重算流程](#payment-rebuild)另行控制发布。[命令及输出](../../labs/arrow-duckdb-payment-day/README.md#payment-null) · [失败与恢复断言](../../labs/arrow-duckdb-payment-day/verify_contract.py)

<a id="payment-directory"></a>
## 支付日报金额变成目录名，为什么连独立清单都没报错？

先确认付款号、时刻和金额是否完整写在 Parquet 内。若是，在[新旧明细和清单三处读取](../../labs/arrow-duckdb-payment-day/check.py)都禁用 Hive 分区推断，再做[逐笔核对](#payment-manifest)。只修明细会让清单仍受路径影响。若字段只在目录中，需另行定义分区契约。

2026-12-28，PyArrow 26.0.1 与 DuckDB 1.5.0 在 macOS arm64 [实写本地文件](../../labs/arrow-duckdb-payment-day/verify_partitions.py)。旧版在 cents=900 下把 300 分和 350 分都读成 1800 分。修复后拒绝差异，保留旧日报，查清来源后重算得到两笔 300 分。[运行、输出和恢复步骤](../../labs/arrow-duckdb-payment-day/README.md#physical-columns)。未验对象存储或并发换档。

<a id="payment-manifest"></a>

## 支付日报漏一笔又重一笔，总额和笔数都对怎么查？

如果支付号 01 和 1 各收 500 分，文件却把 01 写了两次，日报仍会显示两笔 1000 分。建议聚合前用独立封账明细逐笔验收。按[来源解释时间](#parquet-split-timestamp)，再对照付款号、时刻、整数分及出现次数。只做[字段检查](#payment-null)无法发现整行丢失。没有独立来源时只能排查重复，无法据此证明齐全。

在汇总任务调用 [reconciled](../../labs/arrow-duckdb-payment-day/check.py)，有差异就停发并重取完整批次。2026-12-26，PyArrow 26.0.1 和 DuckDB 1.5.0 实测等额替换报缺一多一，补发后连续两次通过。仅验已封存的非空本地文件，未验真实渠道或并发发布。[运行和结果](../../labs/arrow-duckdb-payment-day/README.md#payment-manifest) · [清单断言](../../labs/arrow-duckdb-payment-day/verify_manifest.py)

<a id="order-reexport"></a>
## 订单日报重导后金额翻倍，明明只扫了当天分区，为什么？

**建议** 同一天下单数据可能整批更正时，由上游提供封存的版本、文件清单、笔数和金额分。只读清单指定的文件，在本地 DuckDB 事务中整日替换。若目录已保证只有一份完整快照，直接[按日期过滤](../../labs/duckdb-parquet-report/verify.py)更简单。若按实付时刻归日，另查[支付事实](#payment-manifest)。

- 旧版两笔 1900 分，新版更正为 1700 分。两版都留在当天目录时，通配符会汇总成四笔 3600 分。执行计划能说明过滤了哪些文件，不能证明来源版本正确。
- 在导出封账之后、看板读取之前调用 [publish](../../labs/duckdb-parquet-report/snapshot.py)。核对文件内日期、版号、唯一订单号、笔数和金额。失败保留旧版并标明版本，补齐后整批重试。同版仅允许明细完全相同，迟到旧版拒绝。单写者串行发布，重启后查库确认版本。
- 常规路径要求单日完整非空快照、单币种、一单一行。清空最后一单须有[独立零单确认](#order-empty)。增量更正不能直接覆盖全日。新版本等额换单需要独立订单底单才能识别，不能靠总额判断。单笔日期更正见[两日一起发布](#order-move)。多机竞争和对象存储未验。

[验证脚本](../../labs/duckdb-parquet-report/verify_snapshot.py) · [环境、命令及输出](../../labs/duckdb-parquet-report/README.md#reexport)。2026-12-29，DuckDB 1.4.4 本地 Parquet 文件与持久库实测两轮，删除旧行后注入写入失败，重开仍为第二版两笔 1700 分。

<a id="order-empty"></a>
## 订单日报更正为零单，怎么区分确实没订单和文件还没到？

**建议** 下单日报只有在上游明确确认该日该版为零单、控制笔数和金额都为零、指定的 Parquet 文件结构正确且确实没有明细时才发布零。未到齐就保留上次结果及原版号，不能把空目录当零单。若只是支付日报没有记录，还要按支付时间与封账进度判断。

1. 沿用[整日替换](#order-reexport)，在 [publish](../../labs/duckdb-parquet-report/snapshot.py) 传入由可信封账流程提供的 EmptyApproval。DuckDB 同一事务更新明细和 order_day_head。查询看板时从日期表左连发布记录，缺发布记录显示未发布，有记录且 order_count 为 0 才显示零单。金额为零也可能有订单。
2. 仅看明细不能得知删除最后一单后的版号。保留独立发布记录后，原版重试可确认，迟到旧版与同版非空回填都会拒绝。确需恢复订单就核准更高版本。单写者串行提交，失败按原始清单重试。
3. [零单验证](../../labs/duckdb-parquet-report/verify_empty.py) · [命令与输出](../../labs/duckdb-parquet-report/README.md#empty-day)。2026-12-29，DuckDB 1.4.4 本地重开后第 2 版为零单，次日未发布，第 3 版恢复一笔 700 分。此单日示例未验上游审批真实性、跨日迁单与跨机竞争。

<a id="order-move"></a>
## 订单日报跨日迁单，怎样避免漏单或两天都算？

订单 001 的 700 分从 24 日改归 25 日。分两次发布可能造成短暂漏单或重复。若只是同一天的修订，沿用[整日重导](#order-reexport)。若是订单改日期两天重复计数的风险，在首次更正前改用 [move_order](../../labs/duckdb-parquet-report/snapshot.py)，由一个 DuckDB 事务更新两天的完整快照、版号和回执。

要求订单号全局唯一，两天已发布且只有一个写入者。本接口只允许指定一单改日期。多单见[双向迁单](#order-moves)。已经重复入账或金额同时变化时，先核实源账，不能套用这个示例。支付时间归属也不能从订单日期推算。

[依赖、接入及查询命令](../../labs/duckdb-parquet-report/README.md#move) · [两连接实测](../../labs/duckdb-parquet-report/verify_move.py)。2026-12-29，macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。同一读事务保持 700 和 300 分，下一事务看到 0 和 1000 分。重开重放仍仅一笔 001。未接正式审批和多机写入。

<a id="cutoff-audit"></a>
### 退款成功跨午夜错账，如何复核七日净买家？

要求成功日与账日一致时，在发布前使用 [DuckDB 事后核对](../../labs/duckdb-distinct-buyer-rollup/timed_report.py) 的 `audit_cutoff=True`。晚入账的成功退款可能暴露早一天的冲突。保留毛额，净指标暂缓，按退款号查证后重跑。若只关心截止日前入账记录，用[原跨日核对](#cross-day-clock)。2026-12-29 DuckDB 1.4.4 文件库[实测](../../labs/duckdb-distinct-buyer-rollup/verify_times.py)覆盖午夜前一微秒、回滚和重开，见[命令与输出](../../labs/duckdb-distinct-buyer-rollup/README.md#cutoff-audit)。依赖当前快照已有次日退款，无法发现尚未到达的数据。

<a id="order-moves"></a>
## 两天订单互换归属日期

**解决什么业务问题？** 多笔订单跨日纠错时，两天笔数和总额可能都没变。即使两天各有两笔 300 分的订单，也要能拒绝换错订单号的导出。

**建议怎么使用？** 报表发布前取得独立审批的两个方向的订单号和两个日期的完整新版 Parquet。由单写入队列调用 [move_orders](../../labs/duckdb-parquet-report/snapshot.py)，DuckDB 按清单推算预期明细，同一事务核对并发布两日和回执。一笔用 [move_order](#order-move)，仅一天内部更正用[单日重导](#order-reexport)，避免重读两天数据。

两日已有发布版本且订单号全局唯一时适用。任一侧失败均回滚，重试须带齐双向清单。跨三天、同时更改金额或存在重复订单时先回源对账。2026-12-31 在 macOS arm64、DuckDB 1.4.4 验证等额错换、并发读和重开重放，见[示例](../../labs/duckdb-parquet-report/verify_moves.py)和[安装、核对及证据](../../labs/duckdb-parquet-report/README.md#order-moves)。
