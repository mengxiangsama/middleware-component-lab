# ClickHouse：四位小数的卡价变化怎样保留窗口第一笔的前值？

**解决什么问题？** 球星卡报表筛选 09:00 到 10:00 之后，要算“这笔比上一次变化多少”。只在筛选后的记录上做 `lagInFrame`，窗口内第一笔找不到 09:00 之前的前值，即使使用四位小数也会漏掉真实的第一次涨跌。

**怎么使用？** 保留每个 SKU 在起点前最后一笔，并与区间内明细合并；按 SKU 分组，用时间和稳定的源序号排序计算前值；最后才在外层限制显示区间。使用 `Decimal(12,4)` 存储价格，没有历史前值时用 `NULL` 而非填 0。示例固定北京时间及左闭右开区间 `[09:00, 10:00)`。

## 数据流和接入步骤

1. ClickHouse 中保留原始价格事件的 SKU、时间、源序号与十进制定点价；排序键使用 `(sku, at, source_seq)`。序号按来源提供稳定顺序，同一 SKU 同时间的记录仍可确定先后。若相同时间、相同序号出现不同价格，应在写入时核查冲突。
2. 查询先对开始之前的明细按 SKU 找一条前值，使用 `argMax(tuple(at, source_seq, price), tuple(at, source_seq))` 保留整行，再与窗口内的记录 `UNION ALL`。
3. 对合并结果使用 `lagInFrame(toNullable(price), 1)`，窗口为 `PARTITION BY sku ORDER BY at, source_seq ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING`。计算 `price - preceding_price`，再用外层查询去掉仅作基线的行。
4. 仪表盘将缺历史标记为“无可比前价”，和真实差额 0 区分。大历史表不要不加限制地遍历所有 SKU：所选 SKU、历史存储布局和能否使用可靠的起点快照，应按业务和执行量设计。

完整查询见 [query.sql](query.sql)。

## 运行与验收

需 Linux x86_64、Python 3.12、pip。脚本临时安装 chDB 4.5.1 和固定引擎包 chdb-core 26.11.1，运行真实 ClickHouse 内嵌引擎，不连接报表或线上数据库。

```sh
sh labs/clickhouse-price-window-predecessor/verify.sh
```

| SKU / 序号 | 窗口内价格 | 实际前价 | 实际差值 |
| --- | ---: | ---: | ---: |
| 000042 / 4，09:00 | 12.3499 | 12.3401 | +0.0098 |
| 000042 / 5，09:00 | 12.3549 | 12.3499 | +0.0050 |
| 000042 / 6 | 12.3500 | 12.3549 | -0.0049 |
| 000042 / 7 | 12.3500 | 12.3500 | 0.0000 |
| 000043 / 1 | 5.5000 | 无 | 无 |

测试将同一毫秒的两笔以反序写入，仍按源序号排序；10:00 正点记录不进入报表。对照错误写法，09:00 第一笔的前价显示无而不是 12.3401。仅测嵌入式 ClickHouse 26.11.1.1、合成价格和小型历史，不推断生产版本、集群计划、看板或大数据量的表现。

参见 [ClickHouse lagInFrame](https://clickhouse.com/docs/reference/functions/window-functions/lagInFrame)、[Decimal](https://clickhouse.com/docs/sql-reference/data-types/decimal)、[argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) 和 [chDB](https://github.com/chdb-io/chdb)。
