# Python zoneinfo + SQLite 按仓库自然日查询发货日报

## 这个组件在项目中解决什么问题

发货服务用 UTC 秒存储交接时间，但日报按仓库所在地的零点结算。上海 12 月 1 日开头的运单，在 UTC 仍是 11 月 30 日；洛杉矶切换夏令时的自然日可能只有 23 小时或有 25 小时。从起点固定加 86,400 秒会误纳入次日发货，或漏掉当天最后一小时。

目标是按仓库和报表日期取到准确的运单及运费。Python 的 `zoneinfo` 计算边界，SQLite 按整型 UTC 时间列过滤。两者之间只传开始和结束的 epoch 秒，查询不依赖执行报表的机器时区。

## 怎么使用

1. 准备 Python 3.9+（包含 `zoneinfo` 和 `sqlite3`）及 IANA 时区数据。Linux 通常使用系统数据，没有时区数据库时可安装官方 `tzdata` 包：`python3 -m pip install tzdata`。按仓配置 IANA 名称，例如上海 `Asia/Shanghai`、洛杉矶 `America/Los_Angeles`，不要用机器时区替代。
2. 在日报任务接入 [utc_epoch_bounds](shipment_day.py)，传入当地报表日和仓库时区。分别构造当天、次日的当地零点，再各自转为 UTC epoch 秒。用 `warehouse, shipped_at` 为过滤条件；示例库的 `shipped_at` 是整数 **秒**，不是毫秒。
3. 把仓库、开始秒和结束秒绑定到 [查询](shipment_day.py)，条件是 `shipped_at >= ? AND shipped_at < ?`。以返回的运单 ID 核对明细，金额按整数分汇总；次日零点只归下一报表日。实际接入要确认使用发货成功时间，而不是建单时间。

从仓库根目录运行：

```sh
python3 -B -m unittest discover -s labs/zoneinfo-shipment-day -v
```

## 实测范围

Debian 13 x86_64 云环境，CPython 3.12.16、SQLite 3.53.1、系统 IANA 时区数据 2026c。分别设置 `TZ=UTC` 和 `TZ=Asia/Tokyo` 运行上述命令，各通过 3 项。测试写入真实的内存 SQLite，用 SQL 返回实际运单及整数分，未连接 MySQL、ClickHouse、Quick BI 或生产数据。

| 业务日期 | 实际选中及金额 | 错误用法的对照 |
| --- | --- | --- |
| 上海 2026-12-01 | 当天首、尾两单合计 200 分；前一秒、次日零点和其他仓不纳入 | 起点是 UTC 2026-11-30 16:00，是北京时间 12 月 1 日零点 |
| 洛杉矶 2026-03-08（23 小时） | 当天尾单 100 分 | 固定加 24 小时多选次日首单，合计 250 分 |
| 洛杉矶 2026-11-01（25 小时） | 两个不同 UTC 时刻的当地 01:30 加尾单，合计 290 分 | 固定加 24 小时漏尾单，只剩 210 分 |

本例在上海和洛杉矶的日期上验证零点边界。若业务使用非零点截单，或覆盖在零点发生跳时、整日跳过等规则的地区，应先定义边界冲突的业务取舍，再补对应测试。

## 官方资料

- [CPython zoneinfo 文档与示例](https://docs.python.org/3.12/library/zoneinfo.html) · [CPython 3.12 官方源码](https://github.com/python/cpython/tree/3.12/Lib/zoneinfo)
- [Python sqlite3 参数绑定](https://docs.python.org/3.12/library/sqlite3.html#how-to-use-placeholders-to-bind-values-in-sql-queries) · [SQLite 查询规划](https://www.sqlite.org/queryplanner.html)
