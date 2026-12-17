# ClickHouse：当天没有新报价，如何取日末卡价？

**解决什么业务问题？** 卡价看板筛选 12 月 9 日时，只扫当天明细会把 8 日最后一笔报价丢掉；取最大价格又会把更早的高价误当日末价。

**建议怎么使用？** 先确定口径。历史估值取北京时间下一日 00:00 前的最后一笔，并返回报价时间、序号和来源状态；当天无新价时明确标记“沿用”，没有任何可见历史报价显示“无报价”，不是 ¥0。若统计的是“当天成交/报价”，则只看当天，不向前填。

## 最小接入

1. ClickHouse 中准备唯一卡片清单 `cards(card_id)` 和追加式报价表 `card_quotes(card_id, quote_time, received_time, quote_seq, price)`。例如用 `DateTime64(3,'UTC')` 存两个时间，用 `Decimal(12,4)` 存金额；在数据入口约束同卡同时间的序号可比较且不重复。同一个时间、同一个序号的两种不同金额不能靠 `argMax` 决定哪条是对的，写入前应隔离冲突。本例每卡只有一个市场及币种；存在多个市场、规格或币种时，要将相应键纳入聚合和连接。
2. 在报表数据集或查询服务接入 [closing-price.sql](closing-price.sql)，绑定 `report_day=2026-12-09` 与 `known_before_utc=2026-12-10 01:00:00`。用 `quote_time < 北京时间次日零点` 控制事件归属，不把报表日筛选下推成报价表的起始日；用 `received_time < 已知数据截止` 控制晚到数据是否可见。用 `argMax` 一次取回同一笔报价的金额、时间、序号，按时间再按序号择最新；连接卡片清单后用聚合计数判定有没有命中，不依赖 ClickHouse 外连接补出的默认零值。
3. 看板分别渲染 `TODAY`（当日有报价）、`CARRIED`（沿用有日期的旧报价）和 `NO_QUOTE`（当前可见历史内无报价）。若金额只供估值，前端保留报价年龄、让产品决定过期阈值。若要复刻已发布报表，记录截止及发布版本；固定截止仅在报价、接收时间、卡片范围和取价规则都有可追溯版本时才可复算。本例的卡片清单固定，不归档发布结果。

```sh
sh labs/clickhouse-card-closing-price/verify.sh
```

需要非 root Linux x86_64、CPython 3、curl、tar 及 SHA 校验工具。脚本使用 [ClickHouse 22.8.5.29](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts) 固定发行包，在独立回环 HTTP 实例执行，退出清理测试数据及临时依赖。不需要 Docker。已有同一归档时可选 `LAB_CH_ARCHIVE=/path/to/同版本.tgz`，仍校验哈希。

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

[快照表](snapshot.sql)与[发布、校验和测试](verify_snapshot.py)，2026-12-13 北京时间在托管 Debian 13 x86_64 / CPython 3.12.16 / 真实 ClickHouse 22.8.5.29 单节点回环 HTTP 上实测，5 张合成卡 × 6 天，两版各 30 行：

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

**接入方式**：[日末 SQL](closing-price.sql)在合并前固定两个截止，`min(price) != max(price)` 只用于检出数值差异；[整版采集和写入](verify_snapshot.py)均拒绝冲突状态。其他有业务意义的字段也必须纳入一致性检验。示例沿用固定卡片集合、串行发布和保留旧版的规则。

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
