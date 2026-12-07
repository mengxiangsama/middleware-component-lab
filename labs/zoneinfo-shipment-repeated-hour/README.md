# Python zoneinfo：发货看板不要把夏令时回拨的两个 01:00 合成一桶

## 这个组件在项目中解决什么问题

洛杉矶仓在回拨当天有两个当地 01:30，分别是回拨前和回拨后一小时。按时段展示运费时，总数即使正确，两小时也可能合成一列。目标是展示 01:00−07:00 的 1,190 分和 01:00−08:00 的 2,600 分，不串桶。

## 怎么使用

1. 从数据库接受 UTC 或带明确偏移的时间；输入没有偏移、又只写当地 01:30 时，不能猜是哪次，先要求数据源补足。仓库展示时用 IANA 时区名。
2. 对本例这种按实际经过时间、以 UTC 整点为边界的小时桶，用完整 UTC 起点作为聚合键；例如还可与仓库 ID 组合。**不要**按带同一个 `ZoneInfo` 对象的当地 `datetime` 当字典键：即使 `fold` 不同，同一墙钟时间仍可能判相等。
3. 显示侧将 UTC 起点转为仓库时间并保留偏移。汇总核对桶个数、两个时段的值与总金额，不能只核对总额。

```python
instant = datetime.fromisoformat(occurred_at).astimezone(UTC)  # 已验证源含偏移
hour_key = instant.replace(minute=0, second=0, microsecond=0)
amount_by_hour[hour_key] += cents
tick_label = hour_key.astimezone(ZoneInfo("America/Los_Angeles")).isoformat()
```

仓库根目录运行，需 Python 3.11+ 与系统 IANA 数据或官方 `tzdata`：

```sh
TZ=UTC python3 -B labs/zoneinfo-shipment-repeated-hour/verify.py
TZ=Asia/Tokyo python3 -B labs/zoneinfo-shipment-repeated-hour/verify.py
```

| 显示桶 | UTC 起点 | 核对结果 |
| --- | --- | --- |
| 01:00−07:00 | 08:00Z | 1,190 分 |
| 01:00−08:00 | 09:00Z | 2,600 分 |
| 02:00−08:00 | 10:00Z | 500 分 |

Debian 13 x86_64、CPython 3.12.16、系统 IANA 2026c 两种进程时区均通过。旧键只得到 3,790 与 500 两桶，新键三桶，**总金额都是 4,290 分**。倒序输入不改结果，无偏移时间被拒绝。只验洛杉矶这次回拨与固定 UTC 整点桶；如果产品要求按半小时偏移区的当地整点截取，应另行定义各桶从哪个真实时刻开始，而不是用这里的 UTC 取整替代。[按仓库自然日找日报范围](../zoneinfo-shipment-day/README.md)是另一个问题。

参考：[Python zoneinfo 的 fold](https://docs.python.org/3.12/library/zoneinfo.html#using-zoneinfo) · [PEP 495 时间比较](https://peps.python.org/pep-0495/#aware-datetime-equality-comparison) · [CPython 官方实现](https://github.com/python/cpython/tree/3.12/Lib/zoneinfo)
