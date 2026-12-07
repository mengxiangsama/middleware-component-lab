# PostgreSQL 发货 SLA：次日同一时刻和满 24 小时要分开算

**解决什么问题？** 跨境仓库有两条不同的约定：“当地次日 12 点前发出”和“付款后 24 小时内发出”。跨夏令时切换时，错误地共用一个截止算法会让催单早发或晚发；连接池默认时区不同还可能让两次计算的结论不一致。

**怎么使用？** 付款和截止时间存为 `timestamptz`。自然日约定以仓库的 IANA 时区计算，PostgreSQL 可用 `date_add` 的显式时区参数；精确耗时明确加 `interval '24 hours'`。下面都是以示例付款本地 12 点为起点；独立的“固定每天 12 点”政策需要另按仓库日期和时间组合。最终用数据库的时间点比较查询待发单。

```sql
SELECT date_add(paid, interval '1 day', 'America/New_York') AS due_calendar,
       paid + interval '24 hours' AS due_elapsed
FROM order_sla;
```

如果自然日路径的原始当地时间落在夏令时缺失或重复的小时，产品还要明确约定处理方式；这里使用不会落在重复小时的午间。

## 最小运行

Linux x86_64、非 root、Python 3.12、curl、unzip、tar/xz；允许下载固定版本 PostgreSQL 17.8.0 和 psycopg 3.3.2。从仓库根执行：

```sh
sh labs/postgres-shipment-sla-clock/verify.sh
```

脚本复用仓库中 PostgreSQL 约束示例的回环测试启动器，初始化独立数据库、验证后停服，不连接已有数据库。

| 业务记录 | 自然日过去几小时 | 精确过去几小时 | 在检查时间自然日已到期 | 在检查时间 24 小时已到期 |
| --- | --: | --: | --- | --- |
| 春季跳过一小时 | 23 | 24 | 是 | 否 |
| 秋季重复一小时 | 25 | 24 | 否 | 是 |
| 普通日期 | 24 | 24 | 是 | 是 |

切换连接时区为 UTC，把自然日隐式写成 `paid + interval '1 day'` 会改变两条切换日的结果；显式时区的自然日和 24 小时结果不变。只测试 PostgreSQL 17、本地合成时点；无实际计费、按工作日规则、生产连接池或任务投递。[官方时间函数](https://www.postgresql.org/docs/17/functions-datetime.html) · [上游 timestamptz 测试](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/regress/sql/timestamptz.sql)
