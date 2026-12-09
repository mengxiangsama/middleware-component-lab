# ClickHouse：未登录访问只算次数，跨天登录人数重算

**解决什么业务问题？** 原始埋点已在 ClickHouse。看板想展示总访问次数、未登录访问次数和登录访问人数；跨两天时同一个账号只算一人，重投不能多出一次访问。

**建议怎么使用？** 不必为了看板将日志同步到 MySQL。查询先按页面和北京时间筛选，将未登录的 NULL 或确认代表匿名的 0 统一成 NULL，再消除同内容重投。用 `count()` 和 `countIf` 算访问次数，用 `uniqExact(member_id)` 算所选范围内登录人数；不要用 `ifNull(member_id, 0)` 后算人数，也不要求和日 UV。

## 接入与运行

1. 埋点明细用 UTC 时间，访问时确定账号身份。最小字段是 `page`、稳定的 `event_id`、`visited_at DateTime64(6, 'UTC')` 和 `member_id Nullable(UInt64)`。[测试建表和数据](verify.py)使用 MergeTree。旧表如果存 Unix 秒或已有页面映射，先核实其类型、单位、匿名标记与事件 ID，再映射到这四列；不能把现有自增日志行 ID 无条件当成重送时不变的事件 ID。
2. 数据服务对 [报表 SQL](report.sql) 绑定页面和开始/结束日期；12 月 8–9 日的参数是 `home / 2026-12-08 / 2026-12-10`。结束日期不含当日零点。先在服务端验证日期和区间上限。
3. 看板趋势使用 `DAY`，顶部卡片使用 `PERIOD`。没有观测到访问的日期没有日行，完整性已确认时可以连接日期维表补 0；如果采集状态未知，不能把缺失说成 0。

同事件 ID 的页面、时间和登录身份必须在采集侧保持不变。SQL 只折叠规范化后相同的行，不会把改了身份或时间的两笔强行选一笔；实务中应在入口拒绝或隔离这种冲突。本示例不实现冲突检测。没有稳定事件 ID 时，应先明确表中一行是否就是一次访问，不要用会员和秒时间替代事件 ID，否则两次真实点击可能被吞掉。

```sh
sh labs/clickhouse-visit-pv-uv/verify.sh
```

依赖 Python 3.12 和 [固定 wheel 版本](requirements.txt)，无需 Docker 或服务端访问。2026-12-09 在托管 Debian 13 x86_64 实跑，chDB 4.5.1 / ClickHouse 引擎 26.11.1.1，嵌入式 MergeTree。合成明细如下：

| 范围（北京时间） | 总次数 | 登录次数 | 未登录次数 | 登录人数 |
| --- | ---: | ---: | ---: | ---: |
| 12-08 | 5 | 3 | 2 | 2 |
| 12-09 | 3 | 2 | 1 | 2 |
| 整段 | 8 | 5 | 3 | 3 |

同一会员两天都来，日人数相加变 4；把匿名当成 ID 0 做精确去重也会错误返回 4 人。直接数原始行会把两次重投算入，变成 10 次。还核对了北京时间零点前后微秒、另一页面、空页面和缩窄日期。两个不同事件 ID 即使同一会员在同一微秒访问，也保留两次。

以上为嵌入式引擎证据；独立 Server 验证见下。未联调 Quick BI、真实埋点、分片或性能。`uniqExact` 需要为不同会员保存状态，先在目标版本与数据量上核实成本；有近似误差容忍时再比较 Redis HLL 等方案。

### 旧版 22.8 Server 实测：SQL 能运行，不等于行标签对

在官方 Linux x86_64 Server **22.8.5.29** 上，用 HTTP 参数 `param_page`、`param_start_day`、`param_end_day` 执行同一查询。旧版接受原来的 `GROUPING(day)` 标签写法，但把 8 次的汇总标成 1970-01-01 的日行，还把两个真实日行标成区间行。看板可能没有报错，却把数字放错位置。

当前 SQL 用 `GROUPING SETS` 生成两个粒度，显式打开 `group_by_use_nulls=1`，用日期是否为 NULL 判断区间行。源日期来自非空时间戳，真实日行不会为 NULL。不要删掉这项设置，也不要改成在 BI 外层汇总每日去重人数。22.8 Server 的 HTTP 测试和 26.11.1.1 嵌入式回归均得到上表结果。

```sh
sh labs/clickhouse-visit-pv-uv/verify-server.sh
```

脚本使用 Python 标准库，临时下载并校验官方 22.8.5.29 发行包，只在回环地址起一个短时实例，退出后清理。2026-12-09 在托管 Debian 13 x86_64 / Python 3.12.16 验证。旧版只用于兼容性复现，不是部署建议；未连 Quick BI、真实采集和集群，未验证目标表字段映射、性能或升级。

官方资料：[uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)、[DateTime64](https://clickhouse.com/docs/sql-reference/data-types/datetime64)、[GROUPING](https://clickhouse.com/docs/sql-reference/aggregate-functions/grouping_function)、[chDB 上游](https://github.com/chdb-io/chdb)。 另见 [22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)、[GROUP BY 与汇总空值](https://clickhouse.com/docs/sql-reference/statements/select/group-by)、[HTTP 接口参数](https://clickhouse.com/docs/interfaces/http)。
