# 当天没新报价，日末卡价看板应该显示什么？

**解决什么业务问题？** 日末估值不能因为当天没有新报价就漏卡，也不能把没有历史报价的卡显示成零元，或用未来的价格回填历史。

**建议怎么使用？** 如果看的是估值，取北京时间次日零点前最后一笔有效报价，保留报价时点和“当日报价 / 沿用 / 无报价”。如果看的是成交或当天变动，另设仅当日指标，不用沿用价冒充当天报价。

| 方案 | 适用条件与取舍 | 证据 |
| --- | --- | --- |
| 在 ClickHouse 报表查询按日截取 | 已有独立报价明细；适合先验证口径。报价时间限定所属日期、接收时间限定本版看得见的数据。保留下一日午夜之前的历史，最后以时间＋源序号取一笔 | [真实 ClickHouse 22.8.5.29 例程](../../labs/clickhouse-card-closing-price/README.md) · [参数化 SQL](../../labs/clickhouse-card-closing-price/closing-price.sql) |
| 保存带版本的每日快照 | 日期跨度和卡片数较大时考虑。减少线上重复查询，但要留存版本、处理晚到触发的日期范围和可重跑策略 | [有界周期、串行写的两版实测](#late-quote-snapshot)，不代表高效增量或并发发布 |
| 仅当天报价/成交明细 | 适用于事件活动，不适用于估值；没有记录是当天无活动，不代表价格为零 | 业务口径区分，未单独实测成交数据 |

接入时，数据写入层提供可比较的源序号、事件时间、接收时间、精确价格；报表层绑定业务日和接收截止，显示金额与实际报价时间。示例中昨日有 ¥19 的高价，但最后一笔是 ¥12.3499；次日无新报价时沿用 ¥12.3499。晚到的历史报价允许在修订版重新计算，不擅自回写已发布版本。校验时另选一条实际零元报价，以及一张从未报价的卡，确认零与空分开显示。

运行：`sh labs/clickhouse-card-closing-price/verify.sh`。2026-12-10 在托管 Linux 的单节点 ClickHouse 22.8.5.29 实测；不是 Quick BI、生产行情或多日快照联调。若问题是已存金额的四位小数丢失，用[卡价小数精度与回填](card-price-precision.md)；若问题是区间首笔涨跌，应看[窗口前驱](../../labs/clickhouse-price-window-predecessor/README.md)，和日末估值不是同一口径。

<a id="late-quote-snapshot"></a>

## 补录 8 日报价，为什么 9、10 日也要重新估值？

因为日末估值沿用最近报价。先保留原发布版本，再对有界周期用新的接收截止重算并比对；若有一笔已生效的更新报价，它后面不受这次补录影响。金额不变但报价时间和身份变化，也要列入差异，不能悄悄覆盖历史版本。

[ClickHouse 两版实测与边界](../../labs/clickhouse-card-closing-price/README.md#late-quote-snapshot) · [快照重算代码](../../labs/clickhouse-card-closing-price/verify_snapshot.py) · [差异 SQL](../../labs/clickhouse-card-closing-price/snapshot-diff.sql)。合成样本只改 8–10 日旧沿用结果，11 日零点新报价挡住后续影响；另验同价换来源、实际零价及无报价。示例只支持小范围、固定卡片集和串行写，不是自动确定全历史影响范围或发布大促大表。

<a id="conflicting-quote"></a>

## 同一报价号出现两个金额，日末报表先别发

同一卡、同一时刻和源序号，金额相同是重投，金额不同则不能按谁最后到或谁更贵来选。对日末胜出报价标记冲突，保留报价身份与旧报告，新版整版暂缓；可信来源用更高序号更正后再重算。后面已被另一笔有效报价覆盖的日期不变。

[实测和运行命令](../../labs/clickhouse-card-closing-price/README.md#conflicting-quote) · [报价判定 SQL](../../labs/clickhouse-card-closing-price/closing-price.sql) · [拒绝整版、旧报告不变及更正后发布](../../labs/clickhouse-card-closing-price/verify_snapshot.py)。ClickHouse 22.8.5.29 单节点串行实测，未验真实数据源和并行发布。

<a id="preferred-quote-source"></a>

## 主来源和备用来源都有报价，日末该用谁？

**建议：** 先固定同一卡片、评级、币种和价格口径，再给数据来源定优先级与最长允许价龄。主源未确认收齐，不能把“还没收到”当“没有价”；主源已封账而且没有合格报价，才查已封账的备用源。胜出的主报价金额冲突时待核查，不用备用价把问题遮掉。不能跨来源比较各自的报价序号。

1. 接入时按「卡片＋来源＋报价时间＋源内序号」保存事实，接收时刻固定。原样重投可以归并，金额变了是冲突；后续按该源更高序号更正，并保留原记录。各来源在同一个报告截点对账后才写齐全标记，不能用行数大致相近推断齐全。
2. 报表查询按北京时间次日零点截断，先按每个来源选最后的合格身份。[示例策略](../../labs/clickhouse-card-closing-price/source-policy.sql)固定主源近 24 小时、备源近 48 小时；价龄是业务阈值，不是所有卡片的推荐默认。只晚到一分钟的备源也不覆盖合格主源。允许只用单源时，沿用前面的单源方案，少维护一个封账依赖。
3. 返回状态、来源、报价时间和源内号；无新鲜报价或冲突时金额留空，实际零价保留。核查前保留旧报告，不把冲突价格写入新公开版；[已有单源快照门禁](card-price-as-of-day.md#conflicting-quote)可参考，本轮只验证多源查询。对外保存版本时要连同策略和封账截止冻结。

```sh
sh labs/clickhouse-card-closing-price/verify.sh --source-policy
```

[ClickHouse 22.8.5.29 实测与环境](../../labs/clickhouse-card-closing-price/README.md#preferred-quote-source) · [双源封账和边界测试](../../labs/clickhouse-card-closing-price/verify_source_policy.py)。未接真实供应商、实际成交、币种折算、采集封账或 BI。
