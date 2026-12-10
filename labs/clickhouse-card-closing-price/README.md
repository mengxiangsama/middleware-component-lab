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
