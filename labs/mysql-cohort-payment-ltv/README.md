# MySQL：新客首日消费总额和人均 LTV 分开算

**解决什么业务问题？** 7 个注册用户首日一共消费 9 分，为什么看板上会有 1.29 和 29.57？它们分别可能是首日人均和累计到次日的人均，不是首日消费总额。

**建议怎么使用？** 先按原始注册会员定分母，只用支付生效时间归属每笔金额。显示三个不同字段：首日消费总额、累计消费总额和累计人均。累计 D1 包含 D0 和 D1；若要看“次日新增消费”，需另按日差统计 D1，不把累计列改个名字。

1. 数据输入约定及最小表结构见[夹具](verify_ltv.py)：注册表按 `member_id` 唯一；两个不重叠的测试支付流按 `(stream,event_id)` 唯一，金额用整数分，业务时刻存 UTC `DATETIME(3)`。相等金额、不同事件不是重复；若商城与抽赏可能记录同一笔实际扣款，先按权威交易标识归一，不能只凭两个源的各自键加总。
2. 在数据集绑定注册日期起止（右开）、当前北京时间业务日、累计窗口天数和布尔 `same_cohorts`（下文说明）。建议应用层校验窗口为小整数、起止有序。[SQL](ltv.sql)按北京时间注册日建队列，先聚合日金额，再累加。注册前 1ms 不计，恰好等于注册时刻计；北京时间次日 00:00 只进 D1。只用注册日期筛队列，不能同时截断随后的消费。
3. 每个自然日确认两路支付完整后写完成标记（同库时，数据及其完成标记须原子发布）。从注册日到第 N 日必须**每天、两路**都完成，且都早于今天；中间有缺口即使后面已完成也不放行。完整且没消费是 0；尚未完整显示“待统计”。批次全覆盖与真实采集质量需业务自行证明。
4. BI 显示 `first_day_total_cent` 作为首日总额，`cumulative_cent` 作为累计总额，`ltv_cent_per_reg` 作为按人均值；单位是分，转元再除 100。汇总行使用已完整队列累计金额之和 ÷ 这些队列的原注册人数之和，逐列口径日数不同可能纳入不同人数；同队列曲线见下文。一起展示 `registered` 和 `observed_registered`，不平均各队列的 LTV，也不只除以付费人数。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh
```

运行环境为非 root Linux x86_64 或 macOS arm64，依赖和校验方式见[运行说明](#refund-time)。临时实例退出清理。2026-12-11 托管 Linux / CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 回环 TCP/TLS 实测：

| 项目 | 结果 |
| --- | --- |
| 12 月 1 日，7 人只有 1 人花钱 | 首日三笔 4+4+1=9 分，LTV0 为 1.29 分/人；次日新增 198 分，累计 207 分，LTV1 为 29.57 分/人 |
| 12 月 3 日缺一条来源的完成标记，但 4 日有完整标记 | 合计 D1 只纳入前一队列：207/7；不是用 9 人，也不是把未到期填零 |
| 12 月 3 日另一流补齐，确实没有新增消费 | 待统计队列转为可统计；第三批首日金额 0，汇总 D1 227/9=25.22 分/人 |
| 当前业务日设为 12 月 3 日 | 即使提前写了当天完成标记，当天仍不纳入 |

这里是实收毛额的合成数据口径，不含退款、重复跨源归并、投放费用、获取渠道归因、数据回补发布作业、Quick BI 连接或性能。本地小样可比较 [pandas 手工对账](../pandas-cohort-day-window/README.md)（独立验证），数据库负责实际报表查询。官方：[日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)。

<a id="same-cohort-curve"></a>

## 每个队列消费都在累加，为什么总览 LTV1 比 LTV0 更低？

**解决什么问题？** D0 能看到新队列的大额首付；到了 D1，它还缺一个来源的数据，汇总自动换了一批人。即使任何队列的累计毛实收都没下降，合计曲线也可能下跌。若做了退款净额，下降可能是真的，本例不涵盖净额。

**建议怎么使用？** 同一条对比曲线只使用在所选最远天数也完成的注册队列，所有横轴点共用分母。要尽量展示新队列时可以保留逐列可观测模式，但它不是同一批人的增长曲线。队列明细仍保留已完成的较短窗口。

- SQL 数据集绑定 `max_day_no` 及布尔 `same_cohorts`：趋势默认传 1；逐列覆盖总览传 0。业务日期用北京时间，沿用既有范围和双源完成标记。在查询同一数据快照内先选最远天数完整队列，再聚合各点，不能只固定分母而不移除同一队列的金额。
- 看板显示 `registered`（所选区间全部注册人数）与 `observed_registered`（该口径实际入分母人数）。共同队列为 0 时显示「待统计」，不是 0 元；切换最远天数或注册过滤可能换一批人，不比较两张图的同名数值。
- 运行 `sh labs/mysql-cohort-payment-ltv/verify.sh`。MySQL 8.0.46/InnoDB/TLS，Python 3/PyMySQL 1.1.2，脚本只起隔离数据库。

2026-12-15 对照（单位：分/人）：逐列口径 D0 是 1029/9 = 114.33，D1 是 227/8 = 28.38；相同队列口径则是 29/8 = 3.63 → 227/8 = 28.38，始终 8 人。未成熟队列明细仍显示 D0 为 1000、D1 待统计；没有共同队列时整条汇总为空。只验证小样毛额和 SQL 输出，不含 Quick BI 图表、退款和生产性能。聚合空值规则见 [MySQL 8.0 聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)。

<a id="dashboard-window-labels"></a>

## 看板「LTV 14 天」不等于累计到 D14

**解决什么？** 注册日记作 D0。若看板表示「含注册日的前 14 个自然日」，最后一天是 D13；把 D14 也算进去会多统计一天。精确第 D14 天的留存又是另一回事，不是累计指标。

**怎么用？** 不改已有 [MySQL 零基日序 SQL](ltv.sql)。查询层传需要的最大偏移，展示层把「前 N 天总金额／人均 LTV」都映射到同一行的 `day_no=N-1`。若标签确实叫「累计至 DN」，才使用偏移 N。前 N 天支付上界为本地注册日加 N 天的零点，**不包含这个零点**；支付同时不能早于实际注册时刻。使用业务时区的日期，而不是注册时刻后 N×24 小时。完整性到相同截止日，覆盖未齐保留 NULL「待统计」，不填 0；人均仍除以原注册人数。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --dashboard
```

依赖同上，MySQL 8.0.46、PyMySQL 1.1.2；2026-12-16 在 OpenAI 托管 Linux x86_64、CPython 3.12.16 和回环 TLS 实测 [展示映射与合成订单](verify_dashboard.py)。两名注册者，活跃与不消费都计入分母；另一名昨日注册及本会员注册前一毫秒支付均不混入。

- D13 最后一毫秒计入，D14 零点的 200 分只计入「累计至 D14」。前 14 天 129 分、64.50 分/人；累计至 D14 为 329 分、164.50 分/人。
- D13 少一来源、或 D13 当天还未封账，前 14 天仍待统计；D13 封账后即出值，不等 D14。1–7、14、30、60、90、120 天总额和人均每列均核对。
- 可保留显示元或分、总额与人均成对显示。固定队列趋势仍使用同一个比较范围，不把逐列样本切换当作金额增长。

[MySQL 日期函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [精确日留存对照](../../docs/scenarios/signup-cohort-retention.md)。仅合成数据验证，北京时间为固定 UTC+8，未验证夏令时、真实 Quick BI 或退款。

<a id="first-day-net"></a>

## 新客首日付款后来退款，首日实收和净 LTV 要分开报

**解决什么问题？** 首日完成 200 分付款，第二天确认退款。运营要回答「当天原本收了多少」和「这批首日购买按目前已知退款还剩多少」，不能用后日退款改写首日原始实收，也不能把净额当作当天现金流。

**建议怎么使用？** 保留 D0 成功付款毛额；另按原付款归属修订 D0 净额，并显示退款截止。现金流看板则按实际退款发生日另列退款支出，不与此指标共用。净 LTV0 仍除以原注册人数，不只除以付款者。未打齐来源的退款段显示待统计，不能按零处理。

1. MySQL 保存成功支付及已确认退款。用「来源＋原成功付款号」归属；退款自身也用来源和退款号唯一，真实支付/退款适配层要处理冲突和去重。支付是北京时间 D0 的半开区间，不能包含次日零点。已确认且已接收的退款均严格早于本次 UTC 截止，后知退款留给下一版。
2. 每个来源在可信接收水位完成后，给同一截止记录封账标记。没收到两路退款封账时原实收仍可展示，净额为空。退款先按原单聚合再汇总，避免一笔付款被多条部分退款乘开；任一单累计超过原付款金额或[确认时间早于原付款](#refund-time)都需核查。
3. 在报表服务独立输出实收、核对状态、净额、人均及截止。若要求能复核历史，应保存正式版本或可信不可变输入及标记。样例仅用有界合成事实重查两个截止，不保证实际生产按时间戳查询就能重现任意已发布版本。

[报告 SQL](first-day-net.sql) · [表结构和业务断言](verify_net.py) · [MySQL CTE 手册](https://dev.mysql.com/doc/refman/8.0/en/with.html)。准备[本机依赖](#refund-time)，执行下列命令。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --net
```

**2026-12-17 实测**：OpenAI 托管 Linux x86_64、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2。首日 3 人、1 人付款、商城与抽赏同号实收共 200 分；第二天三笔已知部分退款 35 分，归原 D0 净 165 分、人均 55.00 分。次日零点那笔付款及其退款不混入；恰逢截止才知的退款不入本版。只封一路时净额待统计，累计超退款时标记核查，之前截止仍为 165 分。只覆盖单注册日/D0 和合成事实，未验实际支付渠道、退货、流水结算、跨机采集、真实 BI 或累计多日净 LTV。

<a id="cumulative-net"></a>

## 多日累计净额：按原付款日归属，缺一天不跳过

[接入目的和口径](../../docs/scenarios/signup-payment-ltv.md#cumulative-net)。2026-12-17 使用 OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46/InnoDB、Python 3.12 和固定 PyMySQL 依赖，临时本机实例与合成数据。运行 `sh labs/mysql-cohort-payment-ltv/verify.sh --cumulative-net`，脚本负责隔离实例和测试后清理。

- 同号商城 D0 付 100 分、抽赏 D1 付 200 分，D2 再付 500 分。D1 少抽赏封账，即使 D2 双源都齐，D1/D2 也不显示。补齐后实收累计 100/300/800；D3 零点、其他注册日和注册前 1 毫秒的付款不算。
- D0 多笔退款共 40 分，D1 退 50 分；知道时间刚等于截止的 D2 退款不算。以原付款日累计净额 60/210/710，固定两人；同一退款截止按封账后的固定支付输入复核。仅一路退款封账，净额仍待统计。
- D1 超退时只影响 D1 及后续净额，时间异常另见[核查明细](#refund-time)，实收和 D0 不受影响；若支付自然日尚未结束，即使先写覆盖标记也不能出数。

[MySQL 8.0 CTE](https://dev.mysql.com/doc/refman/8.0/en/with.html) · [窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-functions.html)。封账标记必须由可信上游在完成对账后写入；示例只消费标记，不实现生产发放、来源封账流程或历史快照。

<a id="refund-time"></a>

## 一笔退款时间早于付款，怎样定位净 LTV 异常？

**解决什么业务问题？** 两名注册人中只有一人支付。商城原单 7 实收 100 分，1 分退款时间早了 1 毫秒。原查询在关联时剔除了这笔已知退款，首日和累计 D0 都给出 `READY`、净额 100 分、人均 50 分。修复后保留实收，暂停发布有疑问的净额和人均值。

**建议怎么使用？** 在报表查询层使用[首日 SQL](first-day-net.sql)或[累计 SQL](cumulative-net.sql)。看到 `CHECK_REFUND` 时再读[核查明细](refund-conflicts.sql)，按来源、原付款号和退款号回查。了解[实收、净额和实际退款日的区别](../../docs/scenarios/signup-payment-ltv.md#refund-time)。

### 接入与恢复

1. 表结构沿用 [create_tables](verify_net.py)。业务日期按北京时间，付款、确认、接收时间均为 UTC `DATETIME(3)`。三条查询绑定相同的 `cohort_day` 和 `as_of_utc`，累计和明细另传 0 到 90 的整数 `last_day`，核对首日时传 0。只读已成功付款与已确认退款，假设来源内退款号唯一、原单引用有效。
2. `confirmed_utc` 与 `known_utc` 均严格早于截止才进入本版。迟到退款在下一次满足条件的截止参与核查。按来源和原单先聚合，任何一条早于付款，或同一笔付款累计退款超额，都阻断该日及以后累计净额。缺支付覆盖或退款封账仍优先待统计。不要把空值填成零。
3. 明细中 `time_conflict=1` 指该退款确认早于付款。`over_refund=1` 指该原单累计超退，此时展示该单所有可见退款。两者可同时出现。`refund_cent` 是单笔值，`paid_cent` 与 `refunded_cent` 是重复展示的原单值，不能跨明细行再相加。核对时检查同号的商城与抽赏是否分开。
4. 使用 InnoDB `REPEATABLE READ`，在同一连接执行 `START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY`，依次查询汇总和明细，读取完成立即结束事务。若中途断开，重开快照重查两者。不要跨人工审核长时间持有事务。更正需另行核实上游事实，提交后开新快照再算。只读重查不会重复扣减。
5. 本例只验证同一次读事务的稳定性。测试用独立写连接模拟已核实的时间更正，直接修改原记录可能改变同一旧截止的重查值。生产审批、证据留存、历史冻结与真实渠道对账未验证。

### 运行与核对

准备非 root 账号、Python 3.11+、pip、curl 和下载网络。macOS arm64 使用 tar 和 shasum，Linux x86_64 使用 dpkg-deb 和 sha256sum。[启动脚本](verify.sh)复用共享下载校验逻辑，在临时目录创建只监听回环地址的 MySQL。所有数据均为合成数据。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --refund-time
```

2026-12-18 在 macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL Community 8.0.46/InnoDB 回环 TLS 实测。[验证脚本](verify_refund_time.py)按北京时间 2026-12-01 注册队列检查 D0 至 D2。对照原查询已复现漏判。修复后核对退出码 0 与下列输出。

```text
PASS cutoff equality excluded; missing seal PENDING; D0 -1ms blocks D0..D2, gross=100/300/800
PASS uncommitted and rolled-back correction invisible; exact payment time allowed, D0 net=99
PASS mixed draw refunds 5+25 below 200: D0 READY, D1/D2 CHECK_REFUND
PASS same snapshot: D1 conflict and drill-down agree across correction commit
PASS corrected net=99/269/769; 2 members, LTV=49.50/134.50/384.50; replay unchanged
PASS over-refund only: draw/7 has 5+25+171=201 > 200, three details, D0 unchanged
```

[MySQL 8.0 关联条件](https://dev.mysql.com/doc/refman/8.0/en/join.html) · [时间精度](https://dev.mysql.com/doc/refman/8.0/en/fractional-seconds.html) · [窗口累计](https://dev.mysql.com/doc/refman/8.0/en/window-functions-frames.html) · [InnoDB 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [PyMySQL 连接](https://pymysql.readthedocs.io/en/latest/modules/connections.html)

<a id="channel-calendar"></a>

## 按渠道筛选时保留没有新增的日期

**这个组件在项目中解决什么问题？** 运营选择 APP 看每日新增和 1–120 天累计 LTV。日期表 LEFT JOIN 注册明细后按右表渠道分组，某天无 APP 新增会显示成 NULL 渠道，外层 APP 过滤就可能丢掉这天，还可能和实际「未归因」混在一起。

**怎么使用？** 先从可信的日期维表和有效渠道键生成 `(注册日, 统计范围, 观察天数)`，再左联各自聚合好的注册人数、付款覆盖及金额。范围是稳定键：APP/WEB 为具体渠道，`UNATTRIBUTED` 为确实没有渠道的注册，`ALL` 是跨渠道合计，不是对多个渠道 LTV 求平均。示例一次选一个范围；需并列展示时，只展开实际需要的范围，前端不要将 ALL 与各渠道重复相加。

1. 查[可复制的查询](channel-ltv.sql)和[建表、绑定及断言](verify_channel_ltv.py)。用参数绑定 `scope`、`start`、`end`，结束日不含；范围先通过允许列表验证。源日期已换算为同一业务时区；支付输入应预先去重、核对成功状态、排除注册前付款。源覆盖采用独立的逐日通过记录：注册记录只在当日应到源齐全后写入通过；付款记录要覆盖同一窗口的每一天和所有应到来源。
2. 首日就是 1 天，第 2 天累计含注册日和次日。查询输出 1–7、14、30、60、90、120 天长表，每个窗口有同口径累计金额和人均值；画表时再按 `n` 转列。支付多笔不能把注册人数放大，分母是该日范围内全部新客、包括没花钱的人。
3. 保留状态列，不要把所有 NULL 都变 0。注册未齐时人数未知；注册完整且该范围零人时金额为 0、LTV 不适用；有新增但付款未齐时累计金额和 LTV 待统计；有新增且付款齐、没有消费才是 LTV 0。真实「未归因」是范围，不是上述状态。空字符串是否也未归因由来源协议决定，本例只把 NULL 算未归因。

Linux x86_64 非 root，Python 3、curl、dpkg-deb 和下载网络，从仓库根目录执行：

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --channels
```

2026-12-18，Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46，开启 `ONLY_FULL_GROUP_BY`。APP 无新增日期仍带 APP 键；两人分母首日 ¥9.00/LTV ¥4.50，两天 ¥10.00/LTV ¥5.00；WEB 完整无支出为 0，真实未归因首日 ¥4.00；ALL 是 3 人 ¥13.00，人均 ¥4.33。注册未齐不编人数，付款未齐不编金额。

未改 Quick BI，也未验证实际占位符或图表渲染。接看板时先确认「全部」是合计还是分渠道展示、未归因如何绑定，再显示「待统计」和「不适用」；不要依赖图表默认空值规则。另未验证生产支付、撤销、跨源覆盖生成或大样本性能。

参考：[MySQL LEFT JOIN](https://dev.mysql.com/doc/refman/8.0/en/join.html) · [MySQL GROUP BY](https://dev.mysql.com/doc/refman/8.0/en/group-by-handling.html) · [Quick BI 占位符](https://help.aliyun.com/zh/quick-bi/user-guide/placeholder)。

<a id="published-net"></a>

## 退款修正后，同一个截止点还能复核原净 LTV 吗？

**解决什么业务问题？** 上午报表把退款标成待核查，下午财务更正了时间。两版业务截止时间可以相同，但拿现在的退款表重算，不能解释上午为什么没显示净额。

**建议怎么使用？** 在同一 MySQL 一致快照读取曲线与核查明细，保存为不可变的发布版。报表默认读当前版，历史链接和点进明细都使用同一个版本；保存参数和指标口径版本。只查实时变化且无需复核时，用[同快照查询](#refund-time)，不用维护发布历史。需要从原始行独立再算时还要另外保存受控的源数据及更正历史，本例只保存报告结果和异常明细。

1. **计算**：报表 Worker 用 InnoDB `REPEATABLE READ` 和 `START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY` 读取当前发布基线、D0–D2 汇总和异常。原款与退款仍按来源、原付款号相连。待封账、需核查、真实零保留不同状态，不把空值换成零。看[MySQL 一致非锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。
2. **发布**：用另一短事务锁住此报表范围的发布指针，保存完整、不可变的版本，再切换指针，一次提交。旧基线不得推进，新请求用新版本号；同版本同内容只返回原结果、同版本异内容拒绝。示例中的报表范围和规则版本是固定常量；实际项目需为注册日、时区、渠道及窗口定义稳定范围并控制访问。
3. **查询与核对**：新打开页面一次拿发布版及其汇总；打开异常明细和导出时传原版，从历史表读取，而不是重新查当前业务表。暂不可显示的净额如实保留 `CHECK_REFUND`；除报表确需外，不持久保存更多个人明细。只在授权审计范围内保留，按合规保留期设计清理。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --published
sh labs/mysql-cohort-payment-ltv/verify.sh --refund-time
```

2026-12-21，托管 Linux x86_64、MySQL 8.0.46、Python 3.12.16、PyMySQL 1.1.2。两名注册用户，D0–D2 实收累计 100 / 300 / 800 分。汇总和明细之间提交对退款的合成更正，版 1 仍显示原异常、净额留空。版 2 使用同一个业务截止点，异常为空，净累计 99 / 299 / 799 分。插入历史后故意回滚时外部仍读版 1；版 2 发布后，重查版 1 仍有原异常。同号异内容、旧基线拒绝。发布版只代表一次捕获的输入快照，不承诺是指针切换时的源最新值；需强一致时要另验源修订水位。仅验证 MySQL、合成数据与应用查询，不含审批、Quick BI、权限和大规模归档。[验证代码](verify_published_ltv.py)

<a id="zoned-days"></a>
## 洛杉矶首日只有 23 小时或长达 25 小时，LTV 的 D0 怎么算？

**解决什么问题：** 业务按当地自然日看首日消费，却用北京时间、注册后 24 小时或固定 UTC 偏移截账。夏令时当天会把次日首笔误算到首日，或漏掉首日最后一小时；回拨时，两笔本地都显示 01:30，也不能当成一笔。

**怎么使用：** 单一北京时间继续用[原先的固定 UTC+8 查询](ltv.sql)。报表能按地区选时区时，由报表配置或数据管道给出明确、固定版本的 IANA 规则，把当地今天与次日的零点分别换成 UTC。支付与注册保留 UTC 事实，由 MySQL 在 UTC 区间内核对。本例一次查一时区、一注册日；不直接汇总各时区的同名日期。

1. 用 [bounds](business_days.py) 生成 `(calendar_id, zone_id, day, start_utc, end_utc)`，落 `day_bounds`，主键含版号、时区和当地日期。保存时区数据版本；调版新建日历与封账，不原地改已发布版本。遇本地零点不存在或有两个候选，示例明确拒绝，交业务定规则。
2. MySQL 存 UTC `DATETIME(3)`，接入层统一 UTC 后再写；事件身份按支付来源与支付号，不按当地时间去重。把两路支付封账都记录到同一日历/时区/当地日；不借用上海的封账填洛杉矶。表结构见[文件夹具](verify_zoned_ltv.py)。
3. [查询](zoned-day-ltv.sql) 参数 `calendar`、`zone`、`cohort`、`as_of`（UTC）、`max_day`（建议应用校验为 0–119）。注册按 D0 左闭右开，付款不能早于实际注册时间，窗右界不含当天后的零点。从 D0 到每一日都要有连续、不重叠的 UTC 边界、双流封账且已过截止；缺口显示待统计，不补零。分母保持初始注册人数。它是实收毛额，一个固定地区切片；不替代原净 LTV 或 Quick BI 图表。

```sh
sh labs/mysql-cohort-payment-ltv/verify.sh --zoned
```

2026-12-22，OpenAI 托管 Linux x86_64，CPython 3.12.16 / tzdata 2026c，MySQL 8.0.46 InnoDB、PyMySQL 1.1.2，隔离回环 TLS。每个队列 2 人，仅 1 人消费：

| 对照 | D0 / 累计到 D1 |
| --- | --- |
| 洛杉矶春季 23 小时 | 200 / 230 分，恰逢次日零点 30 分只进 D1 |
| 洛杉矶秋季 25 小时 | 200 / 300 分，两笔本地 01:30 都保留，D0 最后 1 毫秒也计入 |
| 同一秋季付款事实在上海 | 140 / 300 分，不把两个时区的 D0 当同一批金额 |

提前写封账、错误日历版、邻日重叠和缺一路均不会提前出数。MySQL 会话改为 UTC+8 后同一洛杉矶窗口结果不变。未验真实支付、注册数据迟到、真实封账管道或跨时区总览。[Python zoneinfo](https://docs.python.org/3/library/zoneinfo.html) · [MySQL 日期/时间列](https://dev.mysql.com/doc/refman/8.0/en/datetime.html)
