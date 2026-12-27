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

本例只验证输入和 UTC 区间，不写预约库、不接真实仓库，不验证锁、自动调度、未来时区政策变化或修改已有记录。另有 [Python 与 PostgreSQL 单车位联调](../postgres-dock-slot-exclusion/README.md#local-booking)，起止分别输入时复用这里的 `resolve`，按 UTC 检查先后和改约冲突。多车容量见[月台冲突方案](../../docs/scenarios/dock-slot-booking.md)。已有预约换版另见[两版规则复核](#zone-upgrade)。

[Python zoneinfo 官方示例](https://docs.python.org/3.12/library/zoneinfo.html#using-zoneinfo) · [PEP 495 的跳时定义](https://peps.python.org/pep-0495/#mind-the-gap) · [CPython zoneinfo 测试](https://github.com/python/cpython/blob/3.12/Lib/test/test_zoneinfo/test_zoneinfo.py)

<a id="zone-upgrade"></a>

## 预约后当地取消换钟，司机还是按原来的九点来吗？

**解决什么业务问题？** 已确认的预约使用旧时区规则生成。巴拉圭改用固定 UTC−03 后，2025 年 4 月 7 日亚松森仓原订 09:00 的车，按原 UTC 时间到达时当地已是 10:00。回放这次真实规则变化，区分更新显示和重新抢占时段。

**建议怎么使用？** 对固定实际时长的预约，发布前先从同一批已确认记录取出仓库地区、原始当地开始时间、当时选定的偏移和两个 UTC 端点。按原记录对应的规则版本分组，传给 [audit](rule_change.py)。两个规则对象用相同地区名分别从独立 TZif 文件载入，无需改系统时区或清缓存。原版本必须来自可信的部署记录，单凭偏移吻合无法证明用的是哪版。缺原件先查档。

1. 先按旧规则回读 UTC 起点核对当地时间与偏移。矛盾时拒绝推断。始末必须是带 `datetime.UTC` 的正时长区间。
2. 按新规则显示原占用两端，再用[往返校验](booking_time.py)查原钟点的候选。零个为 `GAP`，多个为 `REVIEW_FOLD`，即使有一个恰好是旧时刻也请司机确认。唯一候选改变为 `START_SHIFT`，仅结束显示改变为 `END_SHIFT`，两端不变为 `STABLE`。状态按上述顺序取一项，始终保留两端展示值。只查端点，未检查长预约内部所有规则变化。
3. 约定绝对时刻的保留占用并告知新钟点。约定当地时间的重新确认后再按原时长发起[改约](../../docs/scenarios/dock-slot-booking.md#booking-changes)。写前复查预约版本和最新容量，撞期保留原位，重试沿用同一改约号。只读复核本身可重跑，不释放车位，不发送通知。

在仓库根用 Python 3.13 运行[历史回放](verify_upgrade.py)。用两个临时目录隔离同名数据包。

```sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  for v in 2024.2 2025.1; do
    python3 -m pip install --no-cache-dir --target "$tmp/$v" "tzdata==$v"
  done
  TZ=UTC python3 -B labs/zoneinfo-dock-local-time/verify_upgrade.py "$tmp/2024.2" "$tmp/2025.1"
)
```

2026-12-23，macOS 26.5 arm64、CPython 3.13.7，tzdata 2024.2（IANA 2024b）与 2025.1（2025a）。在 UTC、Asia/Tokyo、America/Asuncion 三种进程时区下，合成回执与真实规则文件的结果一致，原三个测试分别通过。

```text
CHECK booked=13:00Z-14:00Z local=09:00->10:00 keep=clear rebook09=12:00Z:conflict
CHECK first_23:30=END_SHIFT second_23:30=START_SHIFT same_rules=STABLE
CHECK rollback repeated=2 gap=0
CHECK invalid_receipts=4 rejected replay=same
```

上一车占用 UTC [12:00, 13:00)，原约相邻无冲突，按新九点改约则完全重叠。另验 3 月 22 日旧规则两个 23:30，第一辆只变结束时间，第二辆起点也变。反向切回旧版，3 月出现双候选，10 月 5 日 00:30 无候选。四份矛盾回执均拒绝。撞期仅做区间计算，未测并发迁移、数据库写入或真实车队调度。

[IANA 变更](https://raw.githubusercontent.com/eggert/tz/2025a/NEWS) · [官方数据包](https://raw.githubusercontent.com/python/tzdata/master/README.rst) · [独立载入](https://docs.python.org/3.13/library/zoneinfo.html) · [上游测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_zoneinfo/test_zoneinfo.py)

<a id="zone-choice"></a>

## 司机点确认前，预约版本或时区规则又变了怎么办？

[月台改约](../../docs/scenarios/dock-slot-booking.md#zone-choice)先核对司机看到的选项是否仍有效。保留原占用用 keep，只有司机明确要维持原钟点时才选 local 并回传展示的 UTC 偏移。回拨时两个同名钟点必须分开选，跳时没有候选，需另约或明确保留原位。

1. 服务端按[上节](#zone-upgrade)加载两版规则并调用 audit。把有效预约号、版本、原回执和两份规则对象组成 [Offer](rule_change.py)，保存在服务端并绑定司机。示例要求单进程复用同一对规则对象。重新加载同版文件也要求刷新，适合短时确认。跨进程需另做可信版本绑定。
2. 接收选择时先鉴权，重读有效预约生成 current。调用 plan(offered, current, "local", timedelta(hours=-3)) 或 plan(offered, current, "keep")。不要接受客户端自行构造的快照。快照不匹配时重新展示，取消的预约不再生成候选。
3. 返回值是 UTC 起止，按原实际时长计算。相同输入可重算。若仍在原时段，无需释放车位。若移动，写入端还须在事务中复核版本、规则及容量，同一确认重试沿用改约号，冲突后保留原位。只读函数本身无法阻止校验后的并发修改。

仓库根运行[选择测试](verify_choice.py)，依赖与上节相同。

~~~sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf -- "$tmp"' EXIT
  for v in 2024.2 2025.1; do
    python3 -m pip install --only-binary=:all: --no-cache-dir --target "$tmp/$v" "tzdata==$v"
  done
  for tz in UTC Asia/Tokyo; do
    TZ="$tz" python3 -B labs/zoneinfo-dock-local-time/verify_choice.py "$tmp/2024.2" "$tmp/2025.1"
  done
)
~~~

2026-12-27，macOS 26.5 arm64、CPython 3.13.7、tzdata 2024.2 与 2025.1。合成预约配合真实规则文件，两种进程时区均得到

    keep=13:00Z local=12:00Z duration=60m replay=same
    stale=4 rejected invalid=3 rejected
    fold=02:30Z/03:30Z missing=rejected gap=keep-only

预约号不同、预约版本变化、规则回退及同版重载均要求刷新。另拒绝保留原位却带偏移、使用旧偏移和未知动作。回拨当天第二个 23:30 从 UTC 03:30 开始，仍占用一小时。原规则复核脚本与三个当地时间测试通过。未验证实际页面、鉴权、改约写入或通知。
