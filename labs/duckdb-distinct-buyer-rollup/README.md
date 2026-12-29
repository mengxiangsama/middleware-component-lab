# DuckDB GROUPING SETS：分渠道去重人数不能相加

## 解决什么问题，怎么使用

若要查询近七天买家和复购，见[跨日去重与封账](#rolling-buyers)。

同一会员一天里在 App 和网页各完成一笔付款，单渠道都应算一人，但全站只算一人。直接将渠道人数相加会把该会员算两次。用 DuckDB 的 `GROUPING SETS ((channel), ())` 让渠道行与总计行分别从原始订单去重，再用 `GROUPING_ID(channel)` 区分真实未知渠道和总计行。

准备 Python 3.11+、pip 和可下载 DuckDB 1.4.4 wheel 的网络，从仓库根目录执行：

```sh
sh labs/duckdb-distinct-buyer-rollup/verify.sh
```

脚本安装到临时目录、不使用 pip 缓存，随后用真实 DuckDB 执行 [report.sql](report.sql) 和断言；结束删除临时依赖。

## 接入步骤

1. 先确定支付事实的粒度。本例每个订单一条记录，金额为实付整数分，业务日期已算好且只纳入 `PAID`。如果源表是一单多商品或一单多条付款记录，先按自己的支付口径聚成一单，不能直接用本例的订单数。退款调整和时区另定义。
2. 报表同时算支付订单数、去重登录会员数和实付分。游客订单可计入订单和金额，但 NULL 会员号不计进登录人数。未知渠道保留，避免它的已付订单从总金额消失。
3. 聚合时传入查询日期。报表根据 `row_kind` 展示：0 代表渠道行，渠道为空显示「未知渠道」；1 代表全站总计，不用渠道空值推断层级。前端不可重新加总会员数，也不能把总计行再次纳入求和。
4. 日期没有任何匹配事实时样例仍返回总计：订单和人数为 0，金额为 NULL。数据平台应核对独立的采集覆盖再决定显示「0」或「待核对」。

## 核对业务结果

| 12 月 5 日分组 | 支付订单 | 去重会员 | 实付（分） |
| --- | ---: | ---: | ---: |
| App | 2 | 2 | 1500 |
| 网页 | 2 | 1 | 1700 |
| 未知渠道 | 1 | 1 | 700 |
| 全站 | 5 | 3 | 3900 |

渠道会员数之和 4，全站真实 3；订单和金额则可加。测试排除待支付、限制日期，并对空日期断言。只测本机合成数据，未连接实际支付、看板或文件存储，不保证生产性能或采集完整性。

[DuckDB GROUPING SETS 官方示例](https://duckdb.org/docs/lts/sql/query_syntax/grouping_sets) · [DuckDB 1.4.4 官方仓库](https://github.com/duckdb/duckdb/tree/v1.4.4)

<a id="rolling-buyers"></a>
## 看板只选 12 月 7 日，过去七天有几位买家、几位复购？

**解决什么业务问题？** A 在 1 日和 7 日各付一单，B 在 2 日分两次付款，C 在 4 日买了一次。另有一笔游客付款。每天的登录买家数相加得 4，按渠道分别去重后相加得 5，全站这七天实际只有 3 位登录买家。按订单数判断有 2 人买过至少两单，按付款日期判断只有 A 在不同日回来买过。

**建议怎么使用？** 先确认“复购”按订单还是按自然日计算。离线看板需要每天一行时，用[滚动查询](rolling.sql)分别返回两个指标。每个截止日 D 含当天和前六个业务日。在报表层筛选输出日期，不要先把明细截成屏幕上那几天。只需要某一天各渠道的小计时，用上面的 [report.sql](report.sql)，不用展开七天。若要排除退清的订单，见[逐单扣回退款](#net-rolling-buyers)。

### 接入报表

1. 在支付事实完成[身份核对与修订处理](../../docs/scenarios/daily-sales-day-boundary.md#payment-source-reconciliation)后接入。[表结构](rolling-schema.sql)假定一个业务范围、一种币种、一单一行，`order_id` 全局唯一。只统计状态为 `PAID`、实付整数分为正的订单。`paid_day` 已按付款生效时刻归为北京时间日期。会员编号用已统一的文本键，未登录传 SQL NULL。游客只贡献订单和金额，未知渠道的登录会员仍计入全站。
2. 独立对账方提供逐日封账单 `day_seal` 和批准的逐单清单 `approved_paid`。零笔日也要交一条笔数为 0 的封账单。按订单号与付款日双向核对，比较会员、渠道、实付分和批准笔数。不能从待检表反查一份清单充当独立证据。
3. 将首尾两个展示日按顺序绑定到 SQL，两端均包含。若展示 7 至 17 日，输入需覆盖 1 至 17 日。先读 `pending_days`。列表非空时，该行五个指标全部为 NULL，展示待核日期。列表为空且七天确无支付才显示全零。
4. 按截止日和会员归组。每单计入 `paid_orders` 和 `paid_cents`。每个非空会员计一次 `buyers`，至少两单计一次 `multi_order_buyers`，至少两个付款日计一次 `repeat_day_buyers`。跨渠道也只认同一个会员键。

```python
# db 已接入上述三张表，工作目录为本实验目录。
from datetime import date
from pathlib import Path

sql = Path("rolling.sql").read_text(encoding="utf-8")
rows = db.execute(sql, [date(2026, 12, 7), date(2026, 12, 17)]).fetchall()
```

### 更正、补交与恢复

- 某日缺报或不一致，只有包含那天的窗口待核。补齐后可重跑相同查询。修改 D 日的一笔付款时，复核 D 至 D+6 各行。付款跨天移动时，旧日和新日各自影响的范围取并集。
- 先拿到批准更正，再用同库事务更新相关事实和核对资料。写入失败先回滚，重试前核对已提交内容。查询只读，重跑不会累加。主键会拒绝重复订单，不能把同号不同内容盲目当作成功。
- 每笔付款最多参与七个输出日，核对还需保留逐单清单。只看一天时成本高于直接查当日。大表、多发布者或需要保存历史版本时另评估[重建与发布](../../docs/scenarios/daily-sales-day-boundary.md#payment-rebuild)。

### 复现和核对

仓库根目录使用 Python 3.11+、pip 和可下载 [DuckDB 1.4.4](requirements.txt) 的网络。下列命令会先回归原渠道日汇总，再跑独立的滚动样本。

```sh
sh labs/duckdb-distinct-buyer-rollup/verify.sh --rolling
```

| 截止日或变更 | 订单 | 实付分 | 登录买家 | 至少两单 | 至少两天 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 12 月 7 日 | 6 | 850 | 3 | 2 | 1 |
| 12 月 8 日，1 日移出窗口 | 5 | 750 | 3 | 1 | 0 |
| 12 月 14 日，七天均封账且无付款 | 0 | 0 | 0 | 0 | 0 |
| 7 日的 A 改为 D，核准后再查 7 日 | 6 | 850 | 4 | 1 | 0 |

**2026-12-22 实测**　macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。[验证代码](verify_rolling.py)只展示 7 至 17 日。删除 5 日零笔封账单后，7 至 11 日全部待核，12 日不受影响，补交即恢复。另验错人、跨日移动、事实与批准清单同时少一单等 9 组异常与回滚。更正事务提交前，第二个连接两次读到原结果，提交后读到新结果。固定种子生成的 179 单按 44 个跨年窗口逐行与 Python 直接扫描结果比对通过。

合成资料，真实内存库。没有验证上游封账可信度、两侧与封账笔数同时出错、跨进程发布、退款后净额重算、生产性能或持久化恢复。本例不判断历史首购。

[DuckDB 1.4 日期序列](https://duckdb.org/docs/1.4/sql/functions/list.html) · [聚合、去重与 FILTER](https://duckdb.org/docs/1.4/sql/functions/aggregates.html) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html)

<a id="net-rolling-buyers"></a>
## 第二次购买分两次退清，七日复购在哪一天消失？

**解决什么业务问题？** A 在 1 日和 7 日付款。第二单 200 分，8 日退 80 分，9 日再退 120 分。看 1 至 7 日的购买记录，8 日复核时 A 仍有两天购买，9 日复核时只剩一天。若直接按会员把所有退款从所有付款里减掉，无法判断哪一个付款日应当退出复购统计。

**建议怎么使用？** 先把购买范围和退款截止分开。展示日 D 始终取 D−6 到 D 的付款，按每张原订单保留净额大于零的部分。按日末观察就只扣到 D 日，回看一批历史窗口就指定统一复核日。若只看发生过的购买，继续用[毛实付七日窗口](#rolling-buyers)。若问当天的退款支出，看[资金发生日](../mysql-daily-sales-range/README.md#movement-clock)。处理退款申请要另查[未决额度](../../docs/scenarios/partial-refund-budget.md)，本报表不做审批。

### 最小接入

1. 在同一 DuckDB 数据库复用[支付事实和封账](rolling-schema.sql)。单一币种、金额为整数分，日期已经按北京时间归好。保留原成功支付及原始金额，后续全退也保留 `PAID` 事实。若业务库只剩当前订单状态，先取得可还原原付款的台账。跨源的订单号、退款号、会员键要先统一身份。
2. 创建[三张退款表](refund-schema.sql)。`refund_fact` 为按退款号整理好的当前事实，只有 `SUCCESS` 计入。每个成功退款有原订单、生效日和正金额。同单多次部分退款保留各自的退款号。主键会拒绝重复号，包括原样重投。接入方先核对已保存的内容，完全一致才按原结果确认，异值交上游裁决，不能忽略冲突。
3. 对账方独立提供成功清单 `approved_refund` 和按退款生效日的 `refund_day_seal`。清单按退款号、原单、日期、金额逐条核对，封账另验笔数。没有退款也需显式零笔封账。需要保留窗口外旧订单和对应批准资料，以便核实今天退的是哪一单。
4. 在报表查询层调用 [report](net_rolling.py)。参数是日期，首尾均含。统一复核日不得早于最后展示日。函数把原 [rolling.sql](rolling.sql) 的结果作为 `paid_windows`，与[净额 SQL](net-rolling.sql)合成一条只读语句，三项日期均绑定传入。下面假设已在本实验目录打开并填好上述表的连接 `db`。

```python
from datetime import date
from net_rolling import report

d7, d9 = date(2026, 12, 7), date(2026, 12, 9)
daily = report(db, d7, d9)       # 三个七日窗口，各自截至本行日末
review = report(db, d7, d9, d9)  # 同样三个付款窗口，退款都核对到 9 日
print(daily[0], review[0])
```

返回的前四列为展示日、实际退款截止日、支付待核日期和退款待核日期。接着五列是毛实付，最后五列是扣回退款后的结果。两组的顺序相同，依次为订单数、金额分、登录买家数、至少两单的买家数、至少两个付款日的买家数。游客正余额计入订单和金额，不能合成一名登录买家。多次退款先按原单汇总，防止一笔付款被复制多遍。

### 什么时候必须停算

- 每行支付封账覆盖 D−6 至 D，退款封账覆盖 D−6 至退款截止日。支付缺报时两组数字全部为 `NULL`。仅退款缺报时保留已核对的毛实付，净额五列全部为 `NULL`。两类待核日期都为空且没有正余额订单时才显示净指标全零。
- 按 `pending_refund_days` 中的日期排查，先核对是否漏交零笔日，再核对成功清单与原付款。即使总笔数、总金额都相同，两笔等额退款换了订单也应挡住。未知原单、退款早于付款或累计超退都要查，禁止把负值截成零。若原单在窗口内，窗口开始前的异常退款日期也会返回。
- 退款按日统一核对。旧订单的正常退款不会抵掉本周新单，但旧订单的异常会让覆盖该退款日的窗口一起待核。统一复核跨度越长，需要的完整日历越长。若只缺 8 日退款封账，7 日日末仍可看，复核至 9 日的 7 日窗口则须等待。
- 修订前先确认上游批准结果，同库事务内一并更新事实、批准清单及变动前后日期的封账，失败回滚。重跑按原订单重新计算，不累计扣减。改动生效日时复核新旧两侧，另检查曾按共同截止日导出的历史报表。

### 复现与结果

从仓库根目录运行以下命令。需要 Python 3.11+、pip 和 [DuckDB 1.4.4](requirements.txt) 对应平台的 wheel。[脚本](verify.sh)临时安装依赖，先运行原渠道和毛实付窗口回归，再执行[净额验证](verify_net_rolling.py)。无需启动外部服务。

```sh
sh labs/duckdb-distinct-buyer-rollup/verify.sh --net
```

**2026-12-23 实测**　macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。两次独立运行的关键输出一致。固定 12 月 1 至 7 日的六单，毛实付始终为 850 分、3 位买家、2 人多单、1 人跨日。下表只改变退款截止日。

| 截至 | 正余额订单 | 净额分 | 登录买家 | 至少两单 | 至少两天 | 当日变化 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 7 日 | 6 | 830 | 3 | 2 | 1 | B 已部分退 20 分。上月订单退的 99 分不抵本周付款 |
| 8 日 | 6 | 750 | 3 | 2 | 1 | A 第二单退 80 分，仍有余额 |
| 9 日 | 4 | 380 | 2 | 1 | 0 | A 第二单退清，C 唯一订单全退。9 日新付款 400 分不进入旧窗口 |
| 10 日 | 3 | 250 | 2 | 0 | 0 | B 第一单退清，游客部分退 |
| 11 日 | 1 | 20 | 0 | 0 | 0 | 只剩游客余额 |
| 12 日 | 0 | 0 | 0 | 0 | 0 | 全退且覆盖齐全 |

若改看 8 日自身的七日窗口，1 日已移出，因此 8 日行是 5 单、650 分、3 位买家、1 人多单、0 人跨日。它与固定 7 日窗口复核至 8 日的 750 分回答不同问题。

```text
NET Dec 7 gross (6, 850, 3, 2, 1) review through Dec 7..12 [(6, 830, 3, 2, 1), (6, 750, 3, 2, 1), (4, 380, 2, 1, 0), (3, 250, 2, 0, 0), (1, 20, 0, 0, 0), (0, 0, 0, 0, 0)]
NET daily Dec 8 (5, 650, 3, 1, 0) Dec 9 (2, 450, 1, 0, 0) duplicate IDs rejected
NET rollback: 12 refund faults; gross retained, affected net withheld
NET missing Dec 8: Dec 7 day-end valid; Dec 9 review held; pre-window refund detected
NET committed correction Dec 9 -> 10: old snapshot held, reopen (5, 500, 2, 2, 1)
NET DuckDB 1.4.4: 164 orders, 179 refunds, 44 day-end + 44 restated windows match Python
NET two same-day refunds leave one cent; total 18446744073709551615 buyers 3
```

十二组异常注入后回滚均恢复原结果。另把 A 最后一笔退款从 9 日改到 10 日，已开启快照的读连接在写方提交后仍看到原值，结束读事务后重新查，7 日窗口复核至 9 日变为 5 单、500 分、2 位买家、2 人多单、1 人跨日。关闭文件再只读打开结果一致。另用合成资料对照 Python 逐单计算，44 个跨年窗口分别按两种截止逐行核对。大数样本核实同日两次部分退款后只剩一分钱，合计超过有符号 64 位仍为精确整数。

**边界。** 这是基于当前可见事实、按生效日期计算的统计。无法判断同一天内的支付与退款先后，也无法还原历史某一时刻已经收到的消息。重现原屏需另存输入版本及到达时间。未验真实上游封账、清单和笔数共同回退、跨库快照、跨进程发布或大表性能。查询会读取历史退款并展开核对日历，先评估历史规模。

参考 [DuckDB 1.4.4 发布记录](https://api.github.com/repos/duckdb/duckdb/releases/tags/v1.4.4)、[日期序列](https://duckdb.org/docs/1.4/sql/functions/list)、[聚合与去重](https://duckdb.org/docs/1.4/sql/functions/aggregates)、[窗口函数](https://duckdb.org/docs/1.4/sql/functions/window_functions)、[事务与快照](https://duckdb.org/docs/1.4/sql/statements/transactions)和[官方求和测试](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/test/sql/aggregate/aggregates/test_sum.test)。

<a id="same-day-clock"></a>
## 同日先退款后付款，七日看板要不要扣掉这个买家？

**先暂缓受影响的净指标。** 两笔成功退款合计正好等于原单，也可能有一笔时间早于付款。按日关联无法发现这种错误。如果上游已经保证因果顺序，继续用[原按日方案](#net-rolling-buyers)。需要复核原始时刻时，在[销售日报](../../docs/scenarios/daily-sales-day-boundary.md#same-day-clock)查询层把 [report](net_rolling.py) 换成 [timed_report](timed_report.py)。

### 需要什么数据

1. 沿用原单、成功退款、独立批准清单及每日封账。另在建库时执行一次 `timed_report.DDL`，为同日成功退款提供 `payment_clock(order_id, paid_at)` 和 `refund_clock(refund_id, refunded_at)`。每个主键一条，先消除重复投递，冲突需核实后再入库。
2. 两列都用固定东八区业务时间，写入前统一换算，再保存为无时区的微秒 `TIMESTAMP`。用支付及退款成功时刻，不能拿消息到达时间代替。两边日期必须与原业务日一致。这里要求退款严格晚于付款，精度不足导致同刻也先待核。
3. 调用 `timed_report(db, first, last, review_day=None)`，参数同原接口。单条 SQL 复用原结果，末尾新增 `pending_time_refunds`。核对七天付款范围内的同日成功退款，按退款号列出异常。复核日延长只增加退款观察期，不纳入新付款。默认跨日仍走原按日规则。需要逐笔核时见[跨日复核](#cross-day-clock)。
4. 有异常时五个净指标均为 `NULL`。结合原来的付款与退款待核日排查，不能把空值写成零。上游核实后在事务内更正，提交后从新快照重查。重复读取不写账，也不会自动更改退款状态。

### 怎么复现

Python 3.13.7、pip 和 [DuckDB 1.4.4](requirements.txt)。在仓库根目录执行，脚本临时安装依赖并依次运行原统计、滚动、退款和[同日核对](verify_times.py)。

```sh
sh labs/duckdb-distinct-buyer-rollup/verify.sh --times
```

2026-12-24，macOS 26.5 arm64，真实 DuckDB 文件和两个连接，合成订单。12 月 1 日 A 付 100 分，两笔退 60 和 40 分。2 日 B 付 200 分，8 日退清。核对 1 至 7 日，A 第一笔退款比付款早一微秒，原按日统计只剩 B。新查询保留毛买家 2 人，净值待核。改成晚一微秒后，旧读事务仍待核，新快照剩 1 人、200 分。复核到 8 日则为零。2 至 8 日的窗口本就不含 A，不会被 A 的异常阻断。

```text
day-only buyers=1; early r1: gross buyers=2, net held; next window buyers=0
missing payment/refund clocks, tie and both date mismatches held; rollback OK
snapshot held; corrected +1us: buyers=1, reviewed Dec 8=0; seal guard and reopen OK
```

还验了时刻缺失、同刻、日期错位、回滚、缺封账和只读重开。未验时钟漂移、来源真实性、真实支付渠道、历史到达版本和大表性能。若上游只到秒，需另外取得可靠顺序证据，不能自行加一微秒放行。

参考 [版本](https://api.github.com/repos/duckdb/duckdb/releases/tags/v1.4.4)、[事务](https://duckdb.org/docs/1.4/sql/statements/transactions)、[时间戳](https://duckdb.org/docs/1.4/sql/data_types/timestamp)、[官方聚合测试](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/test/sql/aggregate/aggregates/test_sum.test)。

<a id="cross-day-clock"></a>
## 退款账日是 8 日，成功时刻却在 1 日，能把 2 日的买家扣掉吗？

先暂停相关净指标。若有独立的付款和退款成功时刻，在[销售日报](../../docs/scenarios/daily-sales-day-boundary.md#cross-day-clock)查询层启用跨日核对。复用上方两张时刻表，为窗口内原单和截至复核日的成功退款补齐时间，使用同一东八区口径。代价是需要更多明细，缺时刻也会暂缓发布。

```python
from datetime import date
from timed_report import timed_report

end = date(2026, 12, 7)
row = timed_report(db, end, end, date(2026, 12, 8), include_cross_day=True)[0]
net_buyers, pending_ids = row[11], row[-1]
```

[查询](timed_report.py)按付款日选择原单，再按退款账日截至各行的观察日。仅延长观察期不会多算 8 日付款。异常时查 `pending_time_refunds` 及原有两组待核日。更正需核实来源，在事务中更新后从新快照重查。重复查询不能代替更正。只提供日期且上游能保证日期正确时，保留原来的按日统计。

在仓库根执行 `sh labs/duckdb-distinct-buyer-rollup/verify.sh --times`，核对[跨日断言](verify_times.py)的两行输出。

```text
Dec 7 buyers=1; Dec 8 and reviewed Dec 7 held for r3; gross unchanged
cross-day clocks corrected: reviewed buyers=0; wrong payment day held; rollback OK
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 文件库。r3 全退 200 分，默认模式复核得零。开启跨日核对后，缺时刻或退款时间落在 1 日均待核，7 日原日末仍为 1。补正至 8 日零点后复核为零。付款时刻改错日期再次待核，回滚及只读重开后恢复。未验真实时间来源、数据到达历史与大表性能。

<a id="cutoff-audit"></a>
## 退款在午夜前成功，次日才入账，昨天的净买家还能发布吗？

若合同要求成功日与账日一致，事后复核时对矛盾记录暂缓发布五项净指标。若允许跨日入账且只按账日统计，沿用按日查询。仅想核对观察期内已入账退款的时间顺序，使用[跨日核对](#cross-day-clock)。

在日报发布前，将同一东八区业务时间的成功时刻和账日一起载入前述表，保留截止日之后已知的退款记录。调用 [timed_report](timed_report.py) 的 `audit_cutoff=True`，它同时开启跨日核对。对付款窗口内的原单，若退款账日或成功时刻所在日已到截止范围，时序异常就列入 `pending_time_refunds`。原有扣款仍只用账日，避免提前扣减。该模式使用当前快照，不能还原历史当时可见的信息。缺失未来记录或其时刻时无法提前识别。

```python
from datetime import date
from timed_report import timed_report

end = date(2026, 12, 7)
row = timed_report(db, end, end, audit_cutoff=True)[0]
print(row[11], row[-1])  # 净买家、待核退款号
```

核实 r3 的渠道成功时刻，若账日有误须同时更正事实、审批明细与两天封账，若时刻有误则更正时刻表。事务提交后重开快照，检查全部待核列表再发布。重查只读，发布端另需版本防重。

仓库根执行 `sh labs/duckdb-distinct-buyer-rollup/verify.sh --times`，在[断言](verify_times.py)中核对：

```text
late posting: Dec 6 buyers=1; Dec 7 gross=300, net held r3; Dec 8 held r3
midnight restored: Dec 7 buyers=1; Dec 8 buyers=0
```

2026-12-29，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 文件库。直接运行脚本对应的四个 Python 入口。8 日账的 200 分退款时刻前移到 7 日 23:59:59.999999，原账日核对仍报 1 人，复核暂缓，毛额仍为 300 分。重复查询一致，回滚至 8 日零点后只读重开通过。未验渠道取时、真实封账与并发发布。[时间类型](https://duckdb.org/docs/1.4/sql/data_types/timestamp.html) · [列替换](https://duckdb.org/docs/1.4/sql/expressions/star.html)
