# ClickHouse：当天没有新报价，如何取日末卡价？

**解决什么业务问题？** 卡价看板筛选 12 月 9 日时，只扫当天明细会把 8 日最后一笔报价丢掉；取最大价格又会把更早的高价误当日末价。

**建议怎么使用？** 先确定口径。历史估值取北京时间下一日 00:00 前的最后一笔，并返回报价时间、序号和来源状态；当天无新价时明确标记“沿用”，没有任何可见历史报价显示“无报价”，不是 ¥0。若统计的是“当天成交/报价”，则只看当天，不向前填。

保存整版、核对漏卡或处理写入超时时，见[按计划逐行复核和本地 Docker 命令](#checked-publication)。

## 最小接入

1. ClickHouse 中准备唯一卡片清单 `cards(card_id)` 和追加式报价表 `card_quotes(card_id, quote_time, received_time, quote_seq, price)`。例如用 `DateTime64(3,'UTC')` 存两个时间，用 `Decimal(12,4)` 存金额；在数据入口约束同卡同时间的序号可比较且不重复。同一个时间、同一个序号的两种不同金额不能靠 `argMax` 决定哪条是对的，写入前应隔离冲突。本例每卡只有一个市场及币种；存在多个市场、规格或币种时，要将相应键纳入聚合和连接。
2. 在报表数据集或查询服务接入 [closing-price.sql](closing-price.sql)，绑定 `report_day=2026-12-09` 与 `known_before_utc=2026-12-10 01:00:00`。用 `quote_time < 北京时间次日零点` 控制事件归属，不把报表日筛选下推成报价表的起始日；用 `received_time < 已知数据截止` 控制晚到数据是否可见。用 `argMax` 一次取回同一笔报价的金额、时间、序号，按时间再按序号择最新；连接卡片清单后用聚合计数判定有没有命中，不依赖 ClickHouse 外连接补出的默认零值。
3. 看板分别渲染 `TODAY`（当日有报价）、`CARRIED`（沿用有日期的旧报价）和 `NO_QUOTE`（当前可见历史内无报价）。若金额只供估值，前端保留报价年龄、让产品决定过期阈值。若要复刻已发布报表，记录截止及发布版本；固定截止仅在报价、接收时间、卡片范围和取价规则都有可追溯版本时才可复算。本例的卡片清单固定，不归档发布结果。

```sh
sh labs/clickhouse-card-closing-price/verify.sh
```

使用发行包脚本时需要非 root Linux x86_64、CPython 3.9 以上、上海时区数据、curl、tar 及 SHA 校验工具。脚本使用 [ClickHouse 22.8.5.29](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts) 固定发行包，在独立回环 HTTP 实例执行，退出清理测试数据及临时依赖。不需要 Docker。已有同一归档时可选 `LAB_CH_ARCHIVE=/path/to/同版本.tgz`，仍校验哈希。

| 合成数据 | 12 月 9 日北京时间日末结果 |
| --- | --- |
| 卡 1：昨日最高 ¥19，最后一刻同时间两个序号，序号 2 较新 | 取 ¥12.3499，不取最高价；标记沿用昨日 |
| 卡 2：当日 23:59:59.999 实际报价 ¥0 | 当日报价，显示 ¥0 |
| 卡 3：没有报价；卡 4：第一笔在次日 00:00 | 当日均为无报价，不显示 ¥0；次日卡 4 才出现 |
| 卡 1：后来收到一笔 9 日 ¥11.5000 | 接收时间刚好等于旧截止时不纳入；截止向后 1ms，9 日修订为 ¥11.5000，但不覆盖 10 日零点 ¥99 |

2026-12-10 实测：OpenAI 托管 Debian Linux x86_64、CPython 3.12.16、真实 ClickHouse 22.8.5.29 单节点 MergeTree。仅验证单日报表、静态卡片清单和追加报价；未测 Quick BI 下推行为、真实行情、多个市场、源纠错/重放去重、高吞吐、多日密集查询及分布式部署。高频多日查询可考虑物化日快照、按分区重算受影响区间，但本例未验证该替代，不宜直接将单日扫描复制为全量方案。

参考：[argMax 官方语义与并列示例](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) · [22.8 发行版聚合实现](https://github.com/ClickHouse/ClickHouse/blob/v22.8.5.29-lts/src/AggregateFunctions/AggregateFunctionArgMinMax.h)。

<a id="late-quote-snapshot"></a>

## 晚到卡价会影响哪几天，怎样保留上次发布的结果？

**解决什么问题？** 补到 12 月 8 日的一条报价时，只重算 8 日会漏掉后面仍在沿用旧报价的日期；重算整段也不应把次日零点已经生效的独立报价盖掉。金额相同但报价时间变了，也会改变看板解释。

**怎么用？** 以北京时间为估值日，以接收截止为本版可见数据水位，使用[单日口径](closing-price.sql)重算需要核对的一小段日期。固定卡片范围、保存每版独立快照；页面和导出按发布版本读取，不直接拼入迟到的新事实。修订版保存后，用[差异 SQL](snapshot-diff.sql)比较价、状态、报价时间和原记录序号，给出真正改动的卡片与日期。不要在小范围重算中遗漏晚到报价之后仍沿用该价格的日期。

```sh
sh labs/clickhouse-card-closing-price/verify.sh --snapshot
```

[快照表](snapshot.sql)与[验证用例](verify_snapshot.py)，2026-12-13 北京时间在托管 Debian 13 x86_64 / CPython 3.12.16 / 真实 ClickHouse 22.8.5.29 单节点回环 HTTP 上实测，5 张合成卡 × 6 天，两版各 30 行：

| 核对点 | 结果 |
| --- | --- |
| 晚到 12 月 8 日、¥11.5000 的卡 1 | 8、9、10 日从 ¥12.3499 变为 ¥11.5000；11 日北京零点已有 ¥99，11、12 日不受影响。 |
| 晚到的卡 4 价格仍是 ¥3，但报价更新 | 8、9 日金额不变，来源报价时间和序号变化，差异不能省略。 |
| 晚到报价比同日已选报价旧；真实零价；从未报价 | 卡 5 无变化，真实零仍为 0，无历史报价仍为空。 |
| 发布后回看 | 接收截止推进 1 毫秒才让刚好等于旧截止的记录可见；旧版依然 30 行且内容完全相同；同一单写者重用版号被拒绝。 |

示例通过一个有界批次落地一个版本，不是数据库对重用版号的并发约束。重算多次查询要求来源只追加、截止前事实已齐且范围冻结；不能靠同一截止修复回填接收时间、原地更正或读到变化的范围。线上需单写者或另行协调构建、完整性和发布指针。未验证大表受影响范围的高效定位、并发发布、自动切换或 BI。参考 [ClickHouse argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) · [MergeTree](https://clickhouse.com/docs/engines/table-engines/mergetree-family/mergetree)。

<a id="conflicting-quote"></a>

## 同一报价号来了两个金额，不替来源猜一个

**解决什么问题？** 同一卡片同一报价时刻同一源序号，先收到 11.5000，后来又收到 19.2500。不带完整唯一排序键的 `argMax` 遇到相同最大键不能作为业务仲裁。也不能用最大价格、最后接收的价格或旧估值假冒当期有效报价。

**建议怎么使用？** 接入单一可信报价流时，按卡片、报价时刻、源序号定义源身份。在事件日界和接收截止内，先按身份合并，金额相等是重复；不同则记录冲突。再按报价时刻和源序号选日末候选。若胜出的身份有冲突，诊断查询显示 `QUOTE_CONFLICT`、空金额和冲突身份；报表发布端拒绝整版，旧版保持原样。不把冲突当无报价或零元。未胜出的旧冲突留在输入账，不能阻止无关日期的估值。人工查明后，仅由可信来源发出更高序号的更正，以新截止重算和核对再发布。若多个来源的序号不可比，先定义权威来源或裁决，不能直接套用。

**接入方式**：[日末 SQL](closing-price.sql)在合并前固定两个截止，`min(price) != max(price)` 只用于检出数值差异；[整版采集和写入](snapshot.py)均拒绝冲突状态，见[验证用例](verify_snapshot.py)。其他有业务意义的字段也必须纳入一致性检验。示例沿用固定卡片集合、串行发布和保留旧版的规则。

```sh
sh labs/clickhouse-card-closing-price/verify.sh
sh labs/clickhouse-card-closing-price/verify.sh --snapshot
```

**2026-12-17 实测**：OpenAI 托管 Linux x86_64 单节点 ClickHouse 22.8.5.29。相同报价重投不改旧截止结果；把截止移后 1 毫秒可见 19.2500 冲突，诊断保留源序号 2 但不显示金额，候选版无写入；后面已有新报价的日期不受影响。可信更正序号 3 以 10.2500 发布 30 行，历史第 1、2 版保留。原每天日界、零价、旧版差异脚本同时复验。未验证生产行情、采集鉴权、多源仲裁、并行发布、BI 或性能。

[ClickHouse argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) · [版本对应聚合函数源码](https://github.com/ClickHouse/ClickHouse/blob/v22.8.5.29-lts/src/AggregateFunctions/AggregateFunctionArgMinMax.h)。

<a id="preferred-quote-source"></a>

## 主备来源：缺失才能回退，冲突不能藏

[接入方案](../../docs/scenarios/card-price-as-of-day.md#preferred-quote-source)。2026-12-17 使用 OpenAI 托管 Debian 13 x86_64、Python 3.12.16 与 SHA-512 校验的 ClickHouse 22.8.5.29 单节点。运行 `sh labs/clickhouse-card-closing-price/verify.sh --source-policy`。

- 主源未封账，全部标为待主源确认，备源已封也不替代。
- 主源 10.25 与备源同一时刻、同序号但不同价格不算源内冲突；备源后续升到 99 仍选合格主源 10.25。主源超过 24 小时，才用正好 48 小时的备源 30。更旧的备源以及次日零点的报价都不纳入。
- 主源胜出同号金额不同留空并报冲突，即使备源有 90；采用备用时，备用自身同号冲突也留空。真实零价仍为 0。较高主源序号的更正刚好落在旧接收截止，旧版查到原状态；新截止才见 12.5。新截止未封备源时，依赖备价的卡片仍待确认。

[argMax 官方语义](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax)。两个价龄窗口以次日北京时间零点为基准，左闭右开。样本使用已对齐的身份、币种和价格定义，两路封账是测试输入，不验证采集完成或多源快照写入。

<a id="checked-publication"></a>

## 快照行数和总额都对，为什么仍然漏了一张卡？

**解决什么业务问题？** 5 张卡 × 6 天应有 30 个不同的「日期、卡号」组合。把 12 月 8 日的卡 3（无报价）换成卡 2（真实零元）的第二行，行数还是 30，合计仍为 275.3996，但无报价从 9 条变成 8 条。即使有 30 个不同的组合，两张卡的价格也可能填反。

**建议怎么使用？** 对有独立任务清单、必须复核后发布的小型报表，先把批准范围与候选数据分开保存。写前逐行重算，写后按同一版读回。应答不明时只读复核。只需查看一天行情时直接用[日末查询](closing-price.sql)，省去版本管理。仅在两版分别通过核对后才用[差异 SQL](snapshot-diff.sql)解释补录影响。

### 接到报表任务

- 调度方在取数前固定一个 [Plan](snapshot.py)。它包含正整数版号、首末估值日（均含，最多 31 天）、毫秒精度 UTC 接收截止和升序、不重复的卡号元组。卡号要来自可信任务清单。直接从本次导出或待核查的 `cards` 表反推会漏掉两边共同的缺失。截止不早于末日的北京时间次日零点。报价与接收截止仍用严格小于，恰好落在边界的记录不入本版。
- 固定同一份输入、取价规则和日期范围。先建[快照表](snapshot.sql)，沿用 [exercise 的卡片与报价表](verify_snapshot.py)。示例只用单节点、单写者，假定截止前事实已封存，迟到更正用新截止和新版本。多次 SELECT 不提供跨查询事务快照。
- `capture` 逐日执行 [closing-price.sql](closing-price.sql)，先验卡号和日期，再拒绝胜出报价冲突。完整保存审过的 `Draft` 和原计划。复核依据包括状态、价格、报价时间和序号。示例按查询顺序逐项比较，相同数据乱序也会拒绝。
- `publish` 要求版号未用，再从封存输入重算，与审过的内容相等才按显式列名批量写入。按版号、日期和卡号回读，连同每行的截止核对。应用只让核对成功、获准对外的版本进入看板。不要用最大版号推断当前版本。报表指针、审批和持久化保存审核稿由调用方负责。

```python
# 在本目录从报表任务调用。db 的最小接口和造数见 verify_container.py 与 verify_snapshot.py。
from datetime import date
from snapshot import Plan, capture, publish, recover

plan = Plan(1, date(2026, 12, 7), date(2026, 12, 12),
            "2026-12-13 00:00:00.000", (1, 2, 3, 4, 5))
reviewed = capture(db, plan)
# 审核通过，另存 plan 和 reviewed 后，只由确定的写入者调用一次。
confirmed = publish(db, plan, reviewed)
```

写入超时或重启后，取回原任务的两份记录，执行 `confirmed = recover(db, plan, reviewed)`。此操作不写入。

| 结果 | 后续处理 |
| --- | --- |
| 返回已核对的整版 | 已存行、原审核稿和按原计划重算的结果一致，沿用原号，不再追加。 |
| 返回 `None` | 当前没查到该版。先确认原写入是否仍在途，保留上次公开版，不能据空结果立即重发。 |
| 内容不符、同号残缺或无法核实 | 停止切换，保留异常版调查。核实输入并确认旧写入结束后，用新号重建并复核。不要按原号补行。 |

### 复现及证据

本地需要 Python 3.9 以上、上海时区数据、Unix 套接字的本机 Docker 和已存在的 `clickhouse/clickhouse-server:22.8`。从仓库根运行。[容器入口](verify_container.py)复用[隔离脚本](../clickhouse-visit-pv-uv/verify_docker.py)，按本地镜像 ID 启动，禁用网络，使用 tmpfs，容器内客户端通过回环访问，不映射端口。每条命令使用不同实例。

```sh
python3 -B labs/clickhouse-card-closing-price/verify_container.py --snapshot
python3 -B labs/clickhouse-card-closing-price/verify_container.py
python3 -B labs/clickhouse-card-closing-price/verify_container.py --source-policy
```

2026-12-21 北京时间，macOS 26.5 arm64、CPython 3.13.7、Docker Desktop 引擎 27.3.1、ClickHouse Server 22.8.21.38 Linux arm64。旧实现的本机对照实际写入了少一天的 25 行、总额未变却只有 29 个不同键的 30 行，以及错误的截止。新实现两次通过[整版验证](verify_snapshot.py)。原单日、晚到纠错、同号不同价及主备取价也在各自适用范围内复验。

```text
PASS withheld 25/30 rows, 30 rows with 29 keys, and 30 keys with two prices swapped
PASS refused a shorter plan, wrong cutoff, repeated card and 1 ms early close; exact close accepted
PASS dropped acknowledgement after INSERT; two read-only checks found 30 rows; wrong cutoff and changed review refused
PASS v4/v6 total=275.3996 each; distinct keys=30/29 unknown=9/8; v5 and v6 blocked; v7 verified
PASS card list and draft both missing card 3 blocked; restored list verified v4
```

第 4 版由真实 INSERT 写入后，测试适配器主动丢弃成功回执。第 5、6 版通过单独 SQL 注入缺日和重复键，均被拒绝使用，旧版没有追加。第 7 版重新核对成功。第 8 版的卡片表和候选稿同时缺卡 3，独立计划仍将其拦住。

重算和读取整版会增加查询次数及内存用量。MergeTree 排序键不保证唯一，先查再写不能协调并发写者。此处没有证明任意大小的 INSERT 整批原子、真实断网、进程重启恢复、多源快照、生产采集封账或 BI 切换。原 Linux 发行包路径的历史证据保留原日期，本轮只核对其启动脚本语法。

[MergeTree 排序与索引](https://clickhouse.com/docs/engines/table-engines/mergetree-family/mergetree) · [INSERT 语法](https://clickhouse.com/docs/sql-reference/statements/insert-into) · [插入原子性条件](https://clickhouse.com/docs/guides/developer/transactional) · [22.8.21.38 的 argMax 示例](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/aggregate-functions/reference/argmax.md)
