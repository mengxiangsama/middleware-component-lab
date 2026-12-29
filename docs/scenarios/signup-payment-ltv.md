# 新客首日花了多少，和累计 LTV 有什么区别？

**解决什么业务问题？** 商城与抽奖上报同笔支付时，先查[跨源收款重复](#capture)。看板不应把首日总消费和按注册用户累计平均的 LTV 混作同一指标，也不能只把付过钱的人当分母。

**建议怎么使用？** 按北京时间的注册日建队列；从支付生效时刻区分首日、次日以及累计窗口。首日总额是 D0 实收合计；LTV0 是这笔合计除以原注册人数；LTV1 是 D0+D1 合计除以原注册人数。两路支付来源或任一日期未完成时，先显示「待统计」；汇总时只用完整队列的金额和注册人数。

| 路线 | 何时选 | 证据 |
| --- | --- | --- |
| MySQL 注册队列＋日金额＋完成标记 | 已有 MySQL 事实数据、可提供每个来源的完成标记；输出首日总额、累计额、人数、人均，方便看板使用 | [真库运行例程](../../labs/mysql-cohort-payment-ltv/README.md) · [参数化 SQL](../../labs/mysql-cohort-payment-ltv/ltv.sql) |
| MySQL 实收、净额和退款核查 | 已有原付款关联和退款封账，要区分跨日退款、时间异常和超退 | [首日净额](#first-day-net) · [多日净额](#cumulative-net) · [核查明细](#refund-time) |
| pandas 小样离线核对 | 适合对账时审计会员和成功支付记录；不是线上 MySQL 查询和 BI 等价替代 | [独立 pandas 例程](../../labs/pandas-cohort-day-window/README.md) |
| MySQL 与 pandas 同批复核 | 离线人均差 0.01 分或抽取期间有补封账。需要同库一致快照和独立渠道识别 | [核对人均舍入、观察人数和封账变更](#same-snapshot) |

MySQL 样本中 7 人首日共消费 9 分，即首日总额 **9 分**、LTV0 **1.29 分/人**。次日再消费 198 分，累计到次日 207 分、LTV1 **29.57 分/人**。其中 1 人付款，6 人未付款。原 pandas 样本是 3 人付款，人数与总额相同不保证明细相同。合并不同大小的注册队列时按各队列人数加权。报表集成要显式标明“分/元、总额/人均、当日/累计”和覆盖人数，不能用默认填零代替完成标记。

运行 `sh labs/mysql-cohort-payment-ltv/verify.sh`。2026-12-11 的隔离 MySQL 8.0.46 测试包含同额不同事件、双源完成缺口、跨日毫秒边界、注册前消费和真零；没有连接 Quick BI、实际商城或退款。只要统计精确日活跃的，请看[留存](signup-cohort-retention.md)；只要统计全站历史首次付款人数，请看[首付](first-payment-cohort.md)。

<a id="same-snapshot"></a>

## 新客人均首日消费，离线 3.62 分，数据库 3.63 分，差在哪里？

**解决什么业务问题？** 运营怀疑漏了订单，但两边可能只是舍入规则不同，也可能读取了不同时间的封账状态，参与汇总的人已经变了。

**建议怎么使用？** 小样复核时，先用同一个 MySQL 只读一致快照取报表、注册、实收和双源完成标记。按队列日期和 D 序核对人数、首日与累计整数分，最后才检查人均。29 分除以 8 人得 3.625 分，逢半取偶显示 3.62，按本例 SQL 的正数逢半向上显示 3.63。只在整数分和对应分母相同时才用舍入解释差异。若整条曲线的分母变化，先查[固定队列](#same-cohort-curve)。

- [运行、核对表与恢复](../../labs/pandas-cohort-day-window/README.md#same-snapshot) · [MySQL 双连接实测](../../labs/pandas-cohort-day-window/verify_mysql.py) · [独立复算与逐行比对](../../labs/pandas-cohort-day-window/audit.py) · [支付归日与舍入](../../labs/pandas-cohort-day-window/cohort.py)。准备临时依赖和本机镜像后运行 `python3 -B labs/pandas-cohort-day-window/verify_mysql.py`。
- 2026-12-22，macOS arm64、pandas 2.2.3 和 MySQL 8.4.13 真实联调两次。补封账前固定 8 人，补封账后新快照固定 9 人，混读两版被拦截。未覆盖跨库、逐笔归属证明或真实 BI。

<a id="same-cohort-curve"></a>

## 总览累计 LTV 下跌，先核对每一列是不是同一批人

**建议**：画累计趋势时，以最远展示天数的双源覆盖选一批完成队列，同一条线的金额和分母都固定这批人；每个天数用各自完整队列的方式可另做覆盖总览，不用于解释同一批用户的增长。

[接入、命令及验证](../../labs/mysql-cohort-payment-ltv/README.md#same-cohort-curve) · [SQL](../../labs/mysql-cohort-payment-ltv/ltv.sql) · [口径对照](../../labs/mysql-cohort-payment-ltv/verify_ltv.py)。MySQL 8.0.46 实测逐列换人时 114.33→28.38 分/人；固定 8 人时 3.63→28.38。无共同队列则待统计，队列明细不受影响。未接 Quick BI 或退款表。

<a id="dashboard-window-labels"></a>

## LTV 前 14 天与累计到 D14，差一整天

**怎么用？** 注册日是 D0；「前 N 个自然日」把总额和人均一起读 `day_no=N-1`，D(N) 零点不算进来。「累计至 DN」才含 DN，「DN 留存」仅查目标日。以同一个截止日判断支付范围和双源完成，不改注册分母，不把未完成显示为零。

[接入与实测](../../labs/mysql-cohort-payment-ltv/README.md#dashboard-window-labels) · [启动命令](../../labs/mysql-cohort-payment-ltv/verify.sh) · [原 SQL](../../labs/mysql-cohort-payment-ltv/ltv.sql) · [展示与边界断言](../../labs/mysql-cohort-payment-ltv/verify_dashboard.py)。MySQL 8.0.46 实测前 14 天 129 分、累计至 D14 329 分；跨月边界、前日注册排除、D13 缺来源和未封账均核对。本例未联调真实看板。

<a id="first-day-net"></a>

## 首日付款第二天退款，首日总额和净 LTV0 怎么显示？

保留首日原始实收；净额作为另一列，按原付款归回 D0 并带上退款截止。同号不同来源要分开，两路退款未封账时仅净额待统计，超退或[退款确认早于付款](#refund-time)先核查。需要看实际退款现金流时另按退款发生日统计。

[例子、命令和口径](../../labs/mysql-cohort-payment-ltv/README.md#first-day-net) · [SQL](../../labs/mysql-cohort-payment-ltv/first-day-net.sql) · [核对脚本](../../labs/mysql-cohort-payment-ltv/verify_net.py)。MySQL 8.0.46 实测 3 人实收 200 分，翌日退款 35 分后净额 165 分、人均 55 分；未验证真实渠道和 Quick BI。

<a id="cumulative-net"></a>

## D0 到 D2 都要看净 LTV，晚退款怎么改曲线？

**建议**：一条线固定同一批注册人。按北京时间算原付款发生在注册后第几天，把退款扣回那笔付款，再逐日累计。不是把退款统一放到退款日，也不要把 D1 没入齐的数据当成零后继续画 D2。只需要看收入趋势时保留实收累计；资金实际何时退回则单独看退款流水，不混进净 LTV 时间轴。

1. 从 MySQL 把注册、实收、确认退款读进同一次查询。用「来源＋原付款号」核对，先把同一付款的多笔退款汇总，保留整数分；分母固定为注册人数，包括从未支付的人。
2. 门禁分开：每个支付日必须结束且商城、抽赏双源齐全，累计到 D2 之前 D0、D1、D2 都得齐。退款侧必须在同一个截止上有两路封账，并核对确认时间和入账可见时间；缺一源时实收仍可显示，净额待统计。某个原付款日有超退或[退款时间异常](#refund-time)时，该日及后续累计净额待核查，已覆盖的实收仍可显示。
3. 在报表查询层绑定注册日、包含的最大 D 序、退款截止，照[完整 SQL](../../labs/mysql-cohort-payment-ltv/cumulative-net.sql)返回每个 D 序的状态与两列金额。接口校验 D 序范围为 0–90，再执行查询。只在展示人均时舍入；分母为零时人均留空。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --cumulative-net
```

[MySQL 8.0.46 实测与示例输出](../../labs/mysql-cohort-payment-ltv/README.md#cumulative-net) · [核对脚本](../../labs/mysql-cohort-payment-ltv/verify_cumulative_net.py)。实收累计 100、300、800 分；2 个注册人，归回原单后净累计 60、210、710 分，人均 30、105、355 分。此次只覆盖单一注册日、两种来源和固定 UTC+8，未接真实 Quick BI 或退款渠道。旧退款截止可以过滤后知的退款，但**不能**冻结之后更正的注册、付款或覆盖标记；要复核历史发布版，另保留固定支付版本或冻结报表结果。

<a id="refund-time"></a>

## 退款确认时间比付款早 1 毫秒，净 LTV 还能出数吗？

**解决什么业务问题？** 一名新客实付 100 分，已知一笔退款 1 分，确认时间却早于付款。直接过滤这笔退款会让报表显示 `READY`、净额 100 分。即使金额很小，时序矛盾也需要核对。

**建议怎么使用？** 把付款实收与净额分开。支付覆盖完整时继续展示实收。已确认、已接收且都早于统计截止的退款应按来源和原付款号参与核查。确认与付款同毫秒可以扣减。早于付款则标记 `CHECK_REFUND`，相关净额和人均值留空。缺封账优先显示 `PENDING`。不要据此自动修改渠道流水。

| 要回答的问题 | 应读的数据 |
| --- | --- |
| 注册当天实际收了多少 | [首日实收](../../labs/mysql-cohort-payment-ltv/first-day-net.sql)保留毛额，原注册人数不变 |
| 截止当前，原付款还剩多少 | [累计净额](../../labs/mysql-cohort-payment-ltv/cumulative-net.sql)从异常原付款所属日开始暂停展示后续净额。只有 D1 异常时保留 D0 |
| 哪笔退款需要查 | [核查明细](../../labs/mysql-cohort-payment-ltv/refund-conflicts.sql)区分时间冲突和同一原单多次部分退款累计超额。实际退款支出日另看[销售日报](daily-sales-day-boundary.md) |

在报表服务中，汇总和明细使用同一注册日、最大 D 序、UTC 截止及同一 InnoDB 一致快照。核对来源、交易号和时间基准后，按权威更正重新计算。更正回滚时继续待核查。若要复核历史发布值，还须保存当时的数据版本或报表结果。

从仓库根运行 `sh labs/mysql-cohort-payment-ltv/verify.sh --refund-time`。见[测试代码](../../labs/mysql-cohort-payment-ltv/verify_refund_time.py)和[最小依赖、接入与输出](../../labs/mysql-cohort-payment-ltv/README.md#refund-time)。2026-12-18 在 macOS arm64、MySQL 8.0.46 和 PyMySQL 1.1.2 上实测。两人队列更正后 D0 至 D2 净累计为 99、269、769 分，人均 49.50、134.50、384.50 分。仅用合成事实验证报表和并发读取，未接真实渠道、审批或 BI。

<a id="channel-calendar"></a>

## APP 筛选后丢零新增日期，LTV 的空值和零怎么区分？

**先生成选中的渠道和日期，再拼数据。** 某天 APP 为零时，输出仍标为 APP，不能取右侧 NULL 当渠道；真实无来源会员可看未归因。应到注册没齐时人数待统计；已齐但零新增时 LTV 不适用；已有新增但支付未齐时金额待统计；确认完整且未消费才是 LTV 0。全部范围按总金额除以总新客人数。

2026-12-18 MySQL 8.0.46 开启 ONLY_FULL_GROUP_BY 实测 1–7、14、30、60、90、120 天输出。其中两位 APP 新客的首日金额为 ¥9.00、人均 ¥4.50；两天 ¥10.00、人均 ¥5.00。未连真实 Quick BI。[接入、命令和范围](../../labs/mysql-cohort-payment-ltv/README.md#channel-calendar) · [SQL](../../labs/mysql-cohort-payment-ltv/channel-ltv.sql) · [结果断言](../../labs/mysql-cohort-payment-ltv/verify_channel_ltv.py) · [运行器](../../labs/mysql-cohort-payment-ltv/verify.sh)。

<a id="published-net"></a>

## 退款时间修正后，怎么复核昨天发布的净 LTV？

**解决什么业务问题？** 同一注册队列和截止点，昨天是退款待核查，今天已修正；按当前表重算会把昨日的核查原因抹掉。

**建议怎么使用？** 汇总与核查明细在一次 InnoDB 一致读中冻结，按发布版保存，两者一同更新指针。表格、下钻、导出都带原版；只需要实时查询时，用[一次一致读](#refund-time)即可。仅有历史输出不能从原始流水独立重算。

2026-12-21 在托管 Linux 真实 MySQL 8.0.46 验证：同一截止，版 1 净值为空且保留原退款异常；版 2 的 D0–D2 净累计变为 99 / 299 / 799 分，旧版可精确查看。回滚不露一半结果，同号异内容及旧基线拒绝。运行 `sh labs/mysql-cohort-payment-ltv/verify.sh --published`，见[依赖、接入与范围](../../labs/mysql-cohort-payment-ltv/README.md#published-net)及[验证代码](../../labs/mysql-cohort-payment-ltv/verify_published_ltv.py)。未接 Quick BI、生产审核或历史完整源数据。

<a id="zoned-days"></a>
## 夏令时当天怎么按当地注册日算新客首日消费？

**推荐先生成带时区和版本的自然日边界，再由 MySQL 按 UTC 事实查询。** 固定北京时间用[原方案](#dashboard-window-labels)即可；洛杉矶购物报表不能截固定 24 小时，也不能按重复的本地时刻判重。队列日期、支付日窗和封账都用同一个当地日历版本，UTC 付款下界不早于注册时刻、上界不含次日零点。

报表配置选 IANA 时区，数据准备调用[日历生成器](../../labs/mysql-cohort-payment-ltv/business_days.py)；数据集调用 [MySQL 窗口与封账查询](../../labs/mysql-cohort-payment-ltv/zoned-day-ltv.sql)。拿不到连续、双流且已到截止的边界，就显示待统计。按[建表与用法](../../labs/mysql-cohort-payment-ltv/README.md#zoned-days)运行 `sh labs/mysql-cohort-payment-ltv/verify.sh --zoned`。

2026-12-22 [MySQL 8.0.46 实测](../../labs/mysql-cohort-payment-ltv/verify_zoned_ltv.py)：洛杉矶春季 23 小时和秋季 25 小时，D0 都是 200 分；秋季两笔本地 01:30 均不丢，同一事实上海 D0 只有 140 分。未验证实际 Quick BI、历史重算、退款或跨时区总览，不跨时区相加 D0。

<a id="jdbc-report-time-zone"></a>

## JDBC 报表归日偶尔少收，旧导出一跑更明显

**解决什么问题？** MySQL `TIMESTAMP` 的比较边界跟随会话时区。旧导出在共享池改时区后即使回滚并归还，下一次借用同一物理连接也可能在错误时区查询；付款笔数甚至相同。

**建议怎么使用？** 用固定 UTC 的报表数据源，按注册业务日计算半开窗口再转 UTC，并在同一借用连接发现会话漂移时拒出报表。不能改旧导出时用独立池；能改就把显示时区转换移出 JDBC 会话。 [HikariCP + MySQL 实测](../../labs/hikaricp-mysql-report-time-zone/README.md)（[Java 例程](../../labs/hikaricp-mysql-report-time-zone/Verify.java)）中两笔 130 分误变成两笔 100 分，双池隔离恢复。此证据只覆盖实收归日，不代替注册队列和双源封账验证。

<a id="capture"></a>
## 新客 LTV 同笔收款算两次，两个来源的事件号还不同怎么办？

如果每行是一笔完整成功收款，在汇总前用[机构、商户、收款流水号检查重叠](../../labs/pandas-cohort-day-window/audit.py)。重复时暂停发布，核实归属后重算。仅有来源内部编号时不能自动判重。不同机构同号、同额也可能是独立收款。

[运行与证据](../../labs/pandas-cohort-day-window/README.md#capture) · [重算示例](../../labs/pandas-cohort-day-window/verify_captures.py) · [回归测试](../../labs/pandas-cohort-day-window/test_cohort.py)。2026-12-29，pandas 2.2.3 离线实测，两人注册，首日人均从误算的 900 分纠正为 450 分。未核验真实渠道或数据库发布。
