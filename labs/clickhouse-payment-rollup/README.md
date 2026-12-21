# ClickHouse + chDB 增量汇总支付指标

## 适用场景

支付报表按北京时间的日期和渠道统计笔数、金额及付款人数。若日报重建时可能只收到部分日期，先看[封账清单与覆盖核对](#payment-coverage)。每日看板反复扫描明细时，可以在写入批次时先计算聚合状态，再在读取时合并状态。同一买家跨批次付款，合并后的付款人数仍按买家去重。

| 组件 | 分工 |
| --- | --- |
| [ClickHouse](../../docs/components/search-cache.md#clickhouse) | 以增量物化视图处理每个写入块，将聚合状态写进 `AggregatingMergeTree`。 |
| chDB | 在 Python 进程中运行真实 ClickHouse 引擎，执行建表、插入、回填和对账语句。 |

## 接入步骤

1. 明细表保存 UTC 时间戳、渠道、买家 ID 和以分计的金额，按 `toDate(paid_at, 'Asia/Shanghai')` 计算报表日期。
2. 建一个以日期和渠道排序的 `AggregatingMergeTree` 目标表。将 `countState()`、`sumState(amount_cents)` 和 `uniqExactState(buyer_id)` 写入对应的 `AggregateFunction` 列。增量物化视图的 `TO` 指向这张表。
3. 读取目标表仍按日期和渠道分组，使用 `countMerge`、`sumMerge` 和 `uniqExactMerge`。这样即使目标表的多个数据部件还没合并，查询也能合并各批的状态，得到完整结果。
4. 对视图创建前的明细单独回填。实验暂停新写入，将现有明细用同一聚合语句回填一次，再继续插入。接入运行中的系统时，需要确定一个明确的回填和增量边界，避免把一行同时计入两条路径。

## 本地验证

准备 Python 3.13 和可下载 chDB wheel 的网络。本实验使用 chDB 4.0.2，从仓库根目录创建虚拟环境后运行。

```sh
python3.13 -m venv .venv-clickhouse
.venv-clickhouse/bin/python -m pip install -r labs/clickhouse-payment-rollup/requirements.txt
.venv-clickhouse/bin/python labs/clickhouse-payment-rollup/verify.py
```

验证脚本在临时目录中创建表。第一笔数据在创建视图前写入，检查其在回填后才进入结果。接下来分两批插入明细，同一买家跨批付款。脚本断言原始明细的聚合结果与目标表的合并结果一致。

| 北京日期 | 渠道 | 笔数 | 金额（分） | 去重买家 |
| --- | --- | --- | --- | --- |
| 2026-11-23 | app | 1 | 1200 | 1 |
| 2026-11-24 | app | 3 | 5500 | 2 |
| 2026-11-24 | web | 1 | 900 | 1 |

实验用每行代表一笔付款的追加明细。若会重投或改写支付事实，另见[按版本重建与切换](#rebuild)。真实退款需要另按业务口径处理。实验范围为本地 ClickHouse SQL 和单机表，不涉及集群延迟或查询性能基准。

## 实测记录

2026-11-24 在 macOS 26.5 ARM64、Python 3.13.7 上运行脚本，使用 chDB 4.0.2（ClickHouse 引擎 25.8.2.1）。回填前目标表为空。回填和两批增量写入后，原始明细与汇总表的三行结果完全一致。11 月 24 日 app 渠道 3 笔、5500 分、2 个去重买家。

## 官方资料

- [ClickHouse 增量物化视图](https://clickhouse.com/docs/concepts/features/materialized-views/incremental-materialized-view) · [AggregatingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/aggregatingmergetree)
- [chDB 4.0.2 发行版](https://github.com/chdb-io/chdb/releases/tag/v4.0.2) · [chDB Session 用法](https://github.com/chdb-io/chdb)

<a id="rebuild"></a>

## 支付日报重投或纠错后，怎样把旧金额和旧买家一起移走？

**解决什么业务问题？** 同一笔付款重投，买家数看起来正确，金额却多了一笔。还有一种更隐蔽的错误，两天各有一名买家，改正身份后各天人数都不变，整个区间却应从一人变为两人。

**建议怎么使用？** 能保证每笔只写一次且从不更正，保留上面的增量视图。小报表偶尔读取，直接查当前明细更简单。若更正会跨天或改渠道，且看板需要反复查询、失败时仍能读上一次完整结果，可按封闭历史重建独立的汇总表，再一次切换。代价是全量扫描、精确买家集合和新旧两份以上的存储。这里没有给原物化视图换目标，也没有测在线迁移。

### 数据契约与接入位置

1. **核对支付身份。** 本例限定同一支付系统、单一币种，共用一套买家编号。正整数商户号和收款流水号共同标识一笔钱，`channel` 是可纠正的业务入口。多支付机构要把机构加入身份，拆单或多次实付不能用订单号代替。上游若有两份来源，先[核对同一笔收款](../../docs/scenarios/daily-sales-day-boundary.md#payment-source-reconciliation)。业务端提供权威递增的单笔版本、UTC 实付秒、入口、正整数买家号、非负整数分和是否计入。误记撤销用更高版本标为 0，真实退款另按[资金发生日](../mysql-daily-sales-range/README.md#movement-clock)核算。
2. **批处理封存。** 在[重建代码](rebuild.py)中，原实验用 `init(db, window=None)` 明确依赖外部完整性检查，建立独立 Atomic 数据库。来源核齐后由唯一发布者按严格递增批号调用 `seal` 冻结历史，每批只建一次，之后禁止改写。批号与流水版本不同。所有版本都检查，同笔同版同内容可重投，同版异内容拒发。没有任何历史也拒发。已完整覆盖但全部被撤销才允许空结果。非空不能证明齐全。需在本库拦截缺日时用[预设日历和独立清单](#payment-coverage)。
3. **重算与验收。** `current` 按收款键取最高版本的整个元组，随后才筛有效性、转北京日和分渠道。复用[原汇总 SQL](verify.py) 的状态列，每次新建空表。所有有效款的总和先用 UInt128 检查，避免原 UInt64 状态溢出。独立参照用版本倒序和 `LIMIT 1 BY` 选当前明细。除逐组和区间三项指标外，`audit` 还合并候选和参照的买家状态。两个集合各有一人，若并集有两人，说明认错了人，即使全期人数也相等仍拒发。
4. **切换与恢复。** `publish` 验收后在 `pay.plans` 记录批号、输入表、原表和候选表的 UUID，再用一次 `EXCHANGE TABLES` 切换。若生成计划前中断，可用同份输入另建空表。写入计划后中断，先核对 `system.tables`，只在原表仍在线、输入表和候选表身份匹配且重新验收通过时继续发布。候选已在线且原输入身份一致就返回已发布。盲目重做交换会把旧表换回。旧批次不能覆盖新版，未结计划挡住新批次，身份异常需人工核对。UUID 识别表，仅凭 UUID 无法发现同表原地改写。

### 复现和查账

在仓库根目录按上文安装[固定依赖](requirements.txt)。逐个运行，避免同时启动多套嵌入式实例。[验证脚本](verify_rebuild.py)自行创建临时库，先跑原例，再启动子进程，在写计划后和交换返回后分别以 81、82 直接退出。父进程重新打开同一目录核对，整条命令应返回 0 并清除测试目录。

```sh
.venv-clickhouse/bin/python -B labs/clickhouse-payment-rollup/verify_rebuild.py
```

在脚本的会话内，日表用 `daily(db)` 核对，整个区间用 `period(db)`。后者等价于下列第一条查询。若只看部分日期，在合并前用 `paid_day` 限定范围。第 2 批切换后，线上 UUID 应等于该批的候选 UUID。

```sql
SELECT countMerge(orders_state), sumMerge(amount_state), uniqExactMerge(buyers_state)
FROM pay.live;

SELECT candidate FROM pay.plans WHERE batch = 2;
SELECT uuid FROM system.tables WHERE database = 'pay' AND name = 'live';
```

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、chDB 4.0.2、ClickHouse 25.8.2.1，合成数据。原例 11 月 24 日 app 重投 1900 分，买家数没变但多算一笔。另用两商户同号付款，12 月 17 日 23:59:59 的 app 1200 分与次日零点的 web 1900 分最初都属于 7 号。首笔更正给 42 号后，区间买家从 1 变 2。再把首笔移到次日 web 并改为 1500 分，旧组消失。以下三项依次为笔数、分、去重买家数。

```text
PASS append-only replay: app 3/5500/2 -> 4/7400/2
PASS two merchants, same payment number, replay collapsed, daily buyers sum=2, period 2/3100/1
PASS duplicate state and wrong buyer with identical daily AND period totals rejected
PASS exit 81 before exchange: old report retained, newer plan and replaced input blocked
PASS exit 82 after exchange: replay kept UUID, same daily totals, period buyers 1 -> 2
PASS midnight + channel + amount correction: old app gone, web 2/3400/2
PASS recording errors withdrawn: 1/1900/1 then empty 0/0/0, no revival
PASS UInt64 overflow blocked, corrected total 501, superseded revision conflict blocked
PASS empty input blocked, previous 2/501/1 intact
PASS temporary payment database removed
```

连续运行反例时曾在重开库时遇到 `ASYNC_LOAD_WAIT_FAILED`，没有把加载异常算作业务断言。脚本在本次 Session 内关闭异步加载，前台和后台加载线程池各设为 1，并从 `system.server_settings` 核对。这些设置仅用于本机复现，参见[服务设置](https://clickhouse.com/docs/operations/server-configuration-parameters/settings)。

本例只验证本机单发布者、不可变完整历史和单次查询。未验证多进程并发发布、上游封账、交换语句执行中断电、集群副本、保留期与生产性能。脚本随临时库清除候选和旧表。实际回收前须保留待恢复计划依赖的表和审计凭据。

参考 [增量物化视图](https://clickhouse.com/docs/materialized-view/incremental-materialized-view)、[argMax 的并列语义](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax)、[精确去重](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)、[状态合并](https://clickhouse.com/docs/sql-reference/aggregate-functions/combinators)、[Atomic 表身份](https://clickhouse.com/docs/engines/database-engines/atomic)、[EXCHANGE](https://clickhouse.com/docs/sql-reference/statements/exchange) 和 [system.tables](https://clickhouse.com/docs/operations/system-tables/tables)。

<a id="payment-coverage"></a>

## 支付历史只少一天，为什么日报能对上账却少收了钱？

**解决什么业务问题？** 看板从 3100 分变成 1200 分。汇总和验收都读同一张缺失 12 月 18 日的表，双方算出来都是 1200 分。非空、行数相同或者给缺日补零都不能证明数据齐全。

**建议怎么使用？** 来源可能迟交、漏分区或只传了部分修订时，在[重建发布](rebuild.py)前加入[逐日封账检查](coverage_manifest.py)。发布任务预先确定完整的北京日期范围。上游从独立权威账本出具封账清单，下游逐日核对冻结的交付内容。核对失败继续展示上次成功结果和其截止时间，交给上游排查。上游已有可靠的完整性检查时可沿用[原重建流程](#rebuild)，它不额外计算清单。只追加且每笔只到一次时可用本页的增量视图。

### 先约定清单，再接入发布任务

1. 本例为同一支付系统、单一币种、固定商户范围的完整修订历史。首次建库时调用 `init(db, window=(date(2026, 12, 16), date(2026, 12, 21)))`，含 16 日、不含 21 日。日历独立于本次文件；首尾缺日、内部断日、同日重复或顺序错误均拒发。新建计划表增加了 `calendar` 和 `manifest_hash`，旧库需另做迁移，本实验只在新库运行。
2. [上游样例 upstream](verify_coverage.py) 按独立合成账本生成 `{"batch": 1, "days": [...]}`。每天须有 `day`、`closed: true`、`rows` 和 `sha256`。零笔也要有明确记录，行数为 0、摘要为零字节的 SHA-256。批号必须与发布申请一致。清单必须独立取得，从待核对文件现算的清单无法识别文件本身漏行。
3. 每个版本按**该版本**的实付秒转北京日。先拒绝同商户、同流水、同版不同内容，完全相同的重投只算一次。逐日核对全部修订，包括被替代的旧版和撤销版。核齐后才按最新版本汇总。所以某天的修订数与当天最终收款笔数可以不同。
4. 逐行按商户号、收款号、版本、UTC 秒、渠道 UTF-8 字节的大写十六进制、买家号、金额分、是否计入编码。整数用十进制，字段以冒号分隔。按整行字节升序排序，以单个 LF 连接，末尾不加 LF，再计算小写十六进制 SHA-256。ClickHouse 显式排序，避免依赖 `groupArray` 的收集顺序。渠道含中文或冒号也能按此规则核对。
5. 单发布者执行 `seal(db, batch)` 后调用 `publish(db, batch, manifest=proof)`。清单缺失、非空历史漏日、清单与内容不符或范围外多出一行，均不切换。整批源历史为空仍拒发。完整历史明确撤销所有误记才允许空报表。真实退款另按[资金发生日](../mysql-daily-sales-range/README.md#movement-clock)核算。

### 中断后怎样恢复

- 未记录计划时保留原报表，补齐来源后重新封存为新批次。已记录计划后保存原始清单，通过计划中的日历、清单摘要和表 UUID 核对，不能用改过的清单继续。摘要是核对凭据，无法反推出原清单。
- 切换前退出，重新取得原清单和不可变输入，重新核对并完成原计划。已切换则确认当前表和原凭据，返回 `active`，避免反向换表。原凭据丢失或表内容变了，暂停并人工核对。脚本故意改坏再恢复测试数据，用来验证保护逻辑，生产不要原地修补已封存表。

### 复现和证据

从仓库根执行，复用本页[固定依赖](requirements.txt)和[重启测试工具](verify_rebuild.py)。前两条命令只需在首次准备环境时执行。

```sh
python3.13 -m venv .venv-clickhouse
.venv-clickhouse/bin/python -m pip install --only-binary=:all: -r labs/clickhouse-payment-rollup/requirements.txt
.venv-clickhouse/bin/python -B labs/clickhouse-payment-rollup/verify_coverage.py
```

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、chDB 4.0.2 内嵌 ClickHouse 25.8.2.1。首批两笔在北京 23:59:59 与次日 00:00，金额分别为 1200 和 1900 分。输出三项依次为收款笔数、总分和去重买家数。

```text
PASS control without close records: lost Dec 18 accepted, 3100 -> 1200 cents
PASS explicit zero days + replay + Beijing midnight: 2/3100/1
PASS missing day, shortened calendar, duplicate, unclosed zero, missing or stale manifest blocked
PASS wrong payment or buyer, missing withdrawal or old revision, out-of-range row: kept 2/3100/1
PASS exits 81/82: changed proof or same-UUID input blocked, restored proof exchanged once, 2/3100/2
PASS corrected day 2/3400/2, empty source blocked, full withdrawal history 0/0/0
PASS reordered delivery + repeated UTF-8 channel containing colon: 1/900/1
PASS proof replaced after plan: 900 retained, original proof resumed to 0
PASS temporary coverage database removed
```

在测试脚本的 `finish(db)` 完成后、临时库关闭前执行下列查询。第 7 批应显示 `2026-12-16/2026-12-21`、64 和 1。最后一列核对候选表是否已经在线，单凭计划存在无法判断是否完成。

```sql
SELECT batch, calendar, length(manifest_hash) AS digest_chars, candidate = (
    SELECT uuid FROM system.tables WHERE database = 'pay' AND name = 'live'
) AS serving
FROM pay.plans ORDER BY batch DESC LIMIT 1;
```

**边界。** 本机使用真实 ClickHouse 引擎和合成账本，未对接真实支付系统或验证清单签名。若权威账本与交付同时漏记同一笔，或两者都错误地宣称某天零笔，下游无法凭摘要找回。排序和精确核对需要额外扫描和内存，只适合单日修订量可控的固定范围小报表。未测滚动窗口、并发发布者、分片集群与停电恢复。

[按时区取日](https://clickhouse.com/docs/sql-reference/functions/date-time-functions) · [groupArray 顺序](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/grouparray) · [arraySort](https://clickhouse.com/docs/sql-reference/functions/array-functions) · [SHA256](https://clickhouse.com/docs/sql-reference/functions/hash-functions) · [表 UUID 与原子交换](https://clickhouse.com/docs/sql-reference/statements/exchange)

<a id="host-publishers"></a>

## 两个日报补算进程撞在一起，旧批会把已撤销付款换回来吗？

**解决什么业务问题？** 计划任务与人工补算可能同时重建同一张支付日报。即使 ClickHouse 单次换表原子，也不会串行保护前面的读取、准备计划、校验和后面的恢复。如果中断，两批都不能把当前表名当作是否完成的凭据。

**建议怎么使用？** 所有作业确实在同一台 Linux 机器运行时，为同一个发布范围使用一个稳定锁文件，在读取当前版之前就加独占锁，直到核对换表结束。继续用[已封账清单](#payment-coverage)验输入，用表 UUID 验当前版。不是同机时不能套文件锁；用有明确所有权的单发布服务，或另验可阻断旧持有人的跨机协调。若读量不大，也可按原明细取最高版，无需换表。

1. [同机入口](publish_lock.py)使用非阻塞 `fcntl.flock`，没拿到就返回 `busy`。定时、人工和重试都要经过同一入口；不同进程必须指向同一文件且不能中途删除、重建它。同路径的不同 inode 不是同一把锁。
2. [发布事务外流程](rebuild.py)仍先冻结并核对业务日期、买家和金额，记录旧表及候选 UUID，再 `EXCHANGE TABLES`。前一计划仍未完成时，后批要停，先带原封账清单接续原批，不自动跳过。异常时先查当前 UUID 是原表还是候选，不能盲目再交换一次。
3. 读端继续读 `pay.live`：原表没交换时仍保留旧值；交换后应读候选值。旧作业迟到要返回旧批拒绝，不重新打开已撤销的收款。

```sh
sh labs/clickhouse-payment-rollup/verify-publishers.sh
```

2026-12-21，托管 Linux x86_64、Python 3.12.16、ClickHouse Server 22.8.5.29。脚本下载并校验独立 Server，走回环 HTTP；无需 Docker 或 chDB。第一批 1200 分。第二批写计划后在测试中强停，竞争进程先返回忙，之后见未完成计划仍拒绝，旧报保持 1200；按原批恢复为 1500。第三批撤销，在换表返回后强停，读端为 0；同批重试识别已发布 UUID，旧批均被拒绝，不换回 1500。[运行断言](verify_publishers.py)。只测同机独立进程和明确检查点，未验 HTTP 请求在途被杀、ClickHouse 服务崩溃、跨机锁或真实上游。

官方参考：[ClickHouse EXCHANGE](https://clickhouse.com/docs/sql-reference/statements/exchange)、[Python fcntl.flock](https://docs.python.org/3/library/fcntl.html#fcntl.flock)。
