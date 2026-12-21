# Python zoneinfo：月台预约不能把不存在的当地时间悄悄改成下一小时

## 这个组件在项目中解决什么问题

洛杉矶仓在 2026-03-08 跳过 02 时。司机填 02:30，直接 `replace(tzinfo=ZoneInfo(...))` 不报错，却可能登记为实际 03:30。11 月回拨时同样的 01:30 则确实对应两个不同预约。月台排程要先拒绝不存在的时间，并让司机明确选回拨前还是回拨后，再提交 UTC 占用区间。

## 怎么使用

1. 准备 Python 3.11+ 和 IANA 时区数据。建约、改约入口从**仓库配置**取 IANA 时区。前端提交当地年月日时分；回拨重叠时展示两个带偏移的选项，让司机回传选中的偏移。即使传了偏移，服务端仍检查它属于这个仓库的该墙钟时间。
2. 调 [booking_time.py](booking_time.py) 中的 `utc_candidates`。分别试 `fold=0/1`，经 UTC 来回并检查是否仍是用户填写的墙钟值，按 UTC 去重。零个候选提示改选时间；两个候选而无偏移提示选择；一条匹配才可以登记。不要默认选 `fold=0`，不要用进程时区解释输入。
3. 约的是实际经过 30 分钟，因此 [occupancy](booking_time.py) 在 UTC 上加时长，后续服务以 `[start_utc, end_utc)` 检查冲突。保留原墙钟、选定偏移和仓库时区便于复核。若产品让用户分别选起点与终点，要分别解析并验证终点晚于起点，不能照搬固定时长。

```python
from datetime import datetime, timedelta
from booking_time import occupancy

start, end = occupancy(datetime(2026, 11, 1, 1, 30),
                       "America/Los_Angeles", 30, timedelta(hours=-8))
# 09:30 UTC 到 10:00 UTC
```

## 怎么核对结果

```sh
TZ=UTC python3 -B labs/zoneinfo-dock-local-time/test_booking_time.py
TZ=Asia/Tokyo python3 -B labs/zoneinfo-dock-local-time/test_booking_time.py
```

在 Debian 13 x86_64、Python 3.12.16 / IANA 2026c，两个进程时区各跑 3 个测试：

- 03-08 02:30 在朴素方法落到 03:30；严格方法拒绝，即使给了 -07:00 或 -08:00。
- 11-01 01:30 不给偏移就要求选择；-07:00 登记 08:30–09:00 UTC，-08:00 登记 09:30–10:00 UTC；-06:00 无效。第一笔当地结束显示 01:00−08:00，不能按显示的小时数字推断发生倒序。
- 上海 09:00 转 01:00 UTC，相邻半小时可在同一 UTC 时点交接。

本例只验证输入和 UTC 区间，不写预约库、不接真实仓库，不验证锁、自动调度、未来时区政策变化或修改已有记录。另有 [Python 与 PostgreSQL 单车位联调](../postgres-dock-slot-exclusion/README.md#local-booking)，起止分别输入时复用这里的 `resolve`，按 UTC 检查先后和改约冲突。多车容量见[月台冲突方案](../../docs/scenarios/dock-slot-booking.md)。

[Python zoneinfo 官方示例](https://docs.python.org/3.12/library/zoneinfo.html#using-zoneinfo) · [PEP 495 的跳时定义](https://peps.python.org/pep-0495/#mind-the-gap) · [CPython zoneinfo 测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_zoneinfo/test_zoneinfo.py)
