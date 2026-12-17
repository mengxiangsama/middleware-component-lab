# 卸货月台怎样避免超约和重复预约？

**解决什么问题？** 10:00 到 11:00 已有一辆车。另一辆车想约 10:45 到 11:15。开始时间不同，两车仍会同时占用月台。单车位应拒绝另一辆，能接多辆时要核对余量。调度员改约、取消或断线重试时，也不能把原位丢掉或把新预约取消。

**建议怎么使用？** 先确认容量和时长。多车共享固定容量看[最高同时占用](#shared-capacity)。单车位固定一小时且只能整点开始，用[整点唯一索引](#fixed-hour)。单车位允许任意起止时间，用[区间排他约束](#booking-changes)，配合预约版本和请求回执。见[场景与选型](../../docs/scenarios/dock-slot-booking.md)。

## 运行方法

非 root 用户，macOS arm64 或 Linux x86_64，Python 3.10+、pip、curl、unzip、支持 xz 的 tar。保留 Python 断言。从仓库根目录运行以下命令。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

[启动脚本](verify.sh)校验 [Zonky PostgreSQL 17.8.0 包](https://github.com/zonkyio/embedded-postgres-binaries)的 SHA-256，安装[临时驱动](../postgres-shipment-check-not-valid/requirements.txt)，复用[隔离实例启动器](../postgres-shipment-check-not-valid/verify.py)。只监听动态回环端口，不使用现有数据库。手动核对时，可在测试函数末尾执行下方查询。实例退出后临时目录会清理。

<a id="fixed-hour"></a>

## 每车固定一小时，只在整点交接

使用 [fixed_hour.sql](fixed_hour.sql)。只传起点，结束时间由起点加一小时得到。数据库用 `date_bin` 核对 UTC 整点，部分唯一索引只约束未取消的 `(dock, starts_at)`。维护本地营业日历时先核对时区与可用班次。

[顺序写入对照](verify.py)在安装 `btree_gist` 前运行。允许任意时段且只限制起点唯一时，两条重叠记录都被接受。换成固定整点表，10:45 违反 `whole_hour`，返回 `23514`。10:00 UTC 已占，18:00 +08:00 是同一时刻，返回 `one_active_hour/23505`。11:00 UTC 可接下一辆，取消首单后 10:00 可重新预约。

这条路径只验证时段规则与取消复用。需要连续多个整点、清场时间或任意时长时，不能只登记第一个小时。

<a id="booking-changes"></a>

## 任意时长，改约失败时保住原位

在新库执行 [schema.sql](schema.sql)。需允许安装 `btree_gist`。已有库先排查历史重叠、空区间及无效边界，单独评估加约束的锁与上线窗口。

- `dock_slot` 用 `tstzrange` 保存有限的左闭右开区间。相同月台用 `=`、时间重叠用 `&&`。只对未取消的行执行排他检查。10:00–11:00 与 11:00–12:00 可以相接。若要留清场时间，把它计入占用区间。特殊时间值 `infinity` 有显式边界，所以同时检查 `upper_inf` 与 `isfinite`。
- 在预约服务调用 [booking.py](booking.py) 的 `apply`。每个请求用独立的 psycopg 连接，使用 `READ COMMITTED`、`autocommit=True`，让函数管理事务。时间带偏移，按 UTC 规范化。下例假设 `conn` 已连接到建好表的测试库，模块目录在导入路径中。

```python
from datetime import datetime
from booking import apply

start = datetime.fromisoformat("2026-12-17T10:00:00+08:00")
end = datetime.fromisoformat("2026-12-17T11:00:00+08:00")
result = apply(conn, "req-1", "book", "visit-42", 0, "east-3", start, end)
assert result == ("BOOKED", 1)
```

| 操作 | 传入值 | 数据库行为 |
| --- | --- | --- |
| 新约 | 新请求号、`book`、预约号、0、月台和起止时间 | 成功为版本 1。已用过的预约号即使取消也不复用 |
| 改约 | 新请求号、`move`、原预约号、看到的版本、新月台及时间 | 一条条件 UPDATE 改原行，成功才升版。排他冲突回到保存点，原预约保持不变 |
| 取消 | 新请求号、`cancel`、原预约号、看到的版本 | 只更新匹配版本且未取消的行。提交后可复用时段，取消记录保留 |

**重试与核对。** `dock_request` 先按请求号占位，再在同一事务中保存操作结果。同号竞争者等提交后用新语句读回执。相同内容返回第一次结果，同号改参返回 `KEY_CONFLICT`。只把 `no_overlap/23P01` 转为 `OCCUPIED`。这个拒绝也有回执，想在空出后再订应发起新请求。版本已变、记录取消或不存在时返回 `STALE`，先刷新预约再决定。

提交结果不明时按原请求号和原参数重试，区分历史回执与当前占位。A 的初次申请即使仍返回 `BOOKED`，当前也可能已是版本 3、已取消。遇到死锁或序列化失败，回滚后有界重试整笔事务。不要在事务中发出不可回滚的派车通知。

```sql
SELECT request_id, outcome, applied_revision
FROM dock_request WHERE request_id IN ('a1', 'move-ok', 'cancel-new')
ORDER BY applied_revision;

SELECT id, revision, cancelled, lower(slot), upper(slot)
FROM dock_slot WHERE dock = 'east-2' ORDER BY id;
```

第一条查询返回 A 的三次成功回执，版本依次为 1、2、3。第二条返回 A、B、D、F、G 共五条记录，其中 A、G 已取消。查当前占用时给第二条加上 `AND NOT cancelled`，只剩 B、D、F。

<a id="dock-evidence"></a>

## 2026-12-17 验证记录

macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、PostgreSQL 17.8、btree_gist 1.7。运行上方命令。[并发断言](verify_commands.py)用第三个连接查询 `pg_blocking_pids`，确认后一个事务确实等待前一个事务，并检查未提交回执不可见。以下时间均为 UTC。

| 操作 | 实测结果 |
| --- | --- |
| A 占 10:00–11:00，B 抢 10:30–11:30 | A 提交，B 收到占用回执。另一组 C 回滚，C 和回执都不存在，等待者 D 取得 11:30–12:30 |
| A 改到 12:00–13:00，撞上 D | A 仍持有 10:00–11:00，版本 1，E 仍约不进来 |
| A 改到 13:00–14:00，与旧版本取消并发 | 改约升至版本 2，迟到取消返回 `STALE`。B 重放原请求仍被拒，换新请求成功 |
| 取消 A，F 等待同一时段 | 取消回滚时 F 被拒。再次取消并提交，F 成功，重放 A 的旧请求不会复活 A |
| G 同号并发和等价时区重试，再让取消先于改约 | 只产生一份预约，旧版改约被拒。最终有效预约为 B、D、F |

[原有边界断言](verify.py)一并通过，跨月台可重叠，同月台相邻可接续，空区间、双闭、缺上界、显式无穷均返回 `23514`。本轮另在临时副本放宽取消版本判断、让已取消行继续占位、忽略同号改参，三种改动都被测试发现。2026-12-08 的 Linux 顺序写入记录保留在[维护日志](../../docs/maintenance-log.md)。

以上单车位实测仅验证单库合成预约。未覆盖真实车辆、门禁、跨库调度、多容量月台、请求回执归档或故障切换。示例假定每个业务范围内月台号、预约号和请求号均有明确唯一性，回执与取消记录持续保留。

[PostgreSQL 区间排他](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT) · [btree_gist](https://www.postgresql.org/docs/17/btree-gist.html) · [部分唯一索引](https://www.postgresql.org/docs/17/indexes-partial.html) · [隔离级别](https://www.postgresql.org/docs/17/transaction-iso.html) · [psycopg 事务和保存点](https://www.psycopg.org/psycopg3/docs/basic/transactions.html) · [上游并发插入用例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/isolation/specs/insert-conflict-do-nothing.spec)

<a id="shared-capacity"></a>

## 任意时段可同时接多辆车

**解决什么业务问题？** 每辆车占一个名额，入场前不分固定车位。跨时段可能先后遇到多辆车，只要任一时刻都不超过容量就可接单。两名调度员同时争抢最后一个名额，也只能有一人成功。

**建议怎么使用？** 单库、固定容量、同一月台的写入可以串行时，用[共享容量规则](shared.sql)。需要固定车位身份时，按每个车位做单容量排他更直接。见[方案比较](../../docs/scenarios/dock-slot-booking.md#shared-capacity)。

### 接入与核对

在空的实验库依次运行 [schema.sql](schema.sql) 和 [shared.sql](shared.sql)，前者建立单容量对照和 `btree_gist`，后者复用列、默认值和区间检查，不复制单容量排他索引。两者**不共享任何预约或回执数据**。不要把切换搜索路径当成存量迁移。共享容量连接单独配置 `options="-c search_path=shared"`，使用可信的 schema、`autocommit=True` 和 `READ COMMITTED`。不要让同一业务在两套表之间切换。

先初始化容量。下面用独立月台号演示接入。初始化语句只运行一次，重试时复用同一月台。新开连接 `conn`，让 [booking.py](booking.py) 在 Python 导入路径里。时间使用 UTC，清场时间已算在结束时刻内。

```python
from datetime import datetime, timezone
from booking import apply

assert conn.execute("SELECT current_schema()").fetchone() == ("shared",)
conn.execute("INSERT INTO dock_capacity (dock, places) VALUES ('demo', 2)")

def book(key, start, end):
    return apply(conn, "req-" + key, "book", key, 0, "demo",
                 datetime.fromisoformat("2026-12-17T" + start).replace(tzinfo=timezone.utc),
                 datetime.fromisoformat("2026-12-17T" + end).replace(tzinfo=timezone.utc))

assert book("one", "10:00", "11:00") == ("BOOKED", 1)
assert book("two", "11:00", "12:00") == ("BOOKED", 1)
assert book("three", "10:30", "11:30") == ("BOOKED", 1)
assert book("four", "10:15", "11:45") == ("OCCUPIED", None)
```

按所有有效预约的起点独立复算最高占用。左闭右开的预约只有在入场时刻才可能抬高峰值。用同一份测试数据，第一条查询应返回 3 份有效预约、最多同时 2 辆。第二条应返回一条 `OCCUPIED`，版本为空。

```sql
WITH active AS (
  SELECT slot FROM shared.dock_slot WHERE dock = 'demo' AND NOT cancelled
)
SELECT (SELECT count(*) FROM active) AS bookings,
       max((SELECT count(*) FROM active b WHERE b.slot @> lower(a.slot))) AS peak
FROM active a;

SELECT outcome, applied_revision FROM shared.dock_request WHERE request_id = 'req-four';
```

### 为什么要先等锁再算峰值

- [写入触发器](shared.sql)在实际写入后执行，旧预约改期后只计新行，取消后不计占用。新约触发主键冲突并跳过插入时，不会误报容量不足。跨台改约按月台编号顺序锁两行。使用 `FOR NO KEY UPDATE`，和外键检查的键共享锁兼容，同一月台的容量复核彼此等待。
- 触发器声明为 `VOLATILE`，等锁后用独立 SQL 读已提交的竞争结果和自己的更改。示例拒绝其他隔离级别。禁止将加锁和峰值计算合成同一语句依赖旧快照。批量调整和多请求长事务另需处理死锁，示例每次只提交一个命令。
- 对每个相交时段取交集，左端记 +1、右端记 −1。`UNION ALL` 保留同一时刻的多辆车，先合并同一时间的净变化再累加。11:00 一进一出抵消，不能先把入场车重复计入。核对的是峰值，单查起点会漏掉中段满载，累计相交行数又会把先后到达的车误算成同时在场。
- 只有 `23514/dock_capacity_peak` 在共享路径转成满位回执。其他检查错误直接向外抛出。回执和预约同一事务，失败改约保留原时段。锁超时或死锁先回滚整笔事务，按原请求号退避重试并限制次数。已明确被拒的请求不自动转成预约。
- 容量行初始化后锁定名额数，避免直接降低上限使已有预约超额。未实现在线调容、候补排队、多车位绑定、回执归档、故障切换或跨库派车。实际接入需防止绕过触发器，并评估热点月台排锁和区间扫描开销。

### 验证记录

2026-12-17，macOS 26.5 arm64、Python 3.13.7、psycopg 3.3.2、PostgreSQL 17.8、btree_gist 1.7。在仓库根运行 `sh labs/postgres-dock-slot-exclusion/verify.sh` 两次，输出一致。使用隔离实例与合成车辆，未接实际仓库。

[并发用例](verify_shared.py)使用[第三个连接](verify_commands.py)查 `pg_blocking_pids` 和未提交回执。另将 09:30 至 12:30 UTC 按每 15 分钟取点，枚举 78 个区间并逐个回滚，对照独立的逐点计数。这里的 15 分钟仅用于生成对照数据。实际改约还验证了 10:35–11:25 的非整刻区间。

```text
PASS unguarded: both saw 1/2, committed 3/2
PASS east: A then B, C spans handoff; two overlaps accepted, middle-only overload rejected
PASS independent oracle: 20 accepted + 58 rejected, all probes rolled back
PASS cancel rollback: X retained west; commit: X moved east, stale cancel refused, west reused
PASS last of 3: R committed, S refused; after R cancelled, U rolled back, V booked
PASS direct overflow=23514/dock_capacity_peak; resize and repeatable read blocked
PASS unrelated check propagated without receipt
PASS timeout 55P03 left no Z or receipt; two retries returned one booking
PASS independent peak audit east=2 south=3 west=1 active=A,B,P,Q,V,X,Y,Z
```

临时副本中分别移除月台锁、把 `UNION ALL` 改成去重、拒绝刚好满额的请求、将其他检查错误也当满位，四种错误均被测试发现。

[隔离级别](https://www.postgresql.org/docs/17/transaction-iso.html) · [行锁冲突表](https://www.postgresql.org/docs/17/explicit-locking.html) · [触发器可见性](https://www.postgresql.org/docs/17/trigger-datachanges.html) · [函数与快照](https://www.postgresql.org/docs/17/xfunc-volatility.html) · [区间运算](https://www.postgresql.org/docs/17/functions-range.html) · [窗口累加](https://www.postgresql.org/docs/17/tutorial-window.html) · [上游区间用例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/rangetypes.sql)

<a id="capacity-resize"></a>

## 月台要从 2 位降到 1 位，同时有人预约怎么办？

**建议让调容和预约锁同一行，等锁后检查现在起所有未结束预约的同时占用峰值。** 已订两辆不能强行降到一位；降容先提交，等待的第二辆应按新容量判断。如果维护可以停写，保持原固定容量方案更简单；要预约「明天 10 点起降容」则需要按时段定义容量，本例不覆盖。

1. 在[共享容量结构](shared.sql)基础上、暂停写入并核对当前有效数据后安装 [增量 DDL](capacity-change.sql)。启用修订号和请求回执，原来直接拒绝变更的触发器替换为检查峰值的触发器。配置修改应限制给已授权的业务入口，本例只验证数据库行为。
2. 后台使用 `READ COMMITTED` 连接调用 [resize](capacity_change.py)，带月台、预览所见修订号、新容量和稳定请求号。PostgreSQL 更新该月台容量元数据时与预约写入争锁；得到锁后的 `VOLATILE` 触发器重新读取当时已提交的预约。忽略已结束区间，已在用及未来预约仍算，半开区间交接不会误计。拒降时回滚候选容量，但保留这次拒绝回执；不会静默取消预约。
3. 提交不明用原号原参重放。若已得到容量不足的拒绝，等取消或完成后按新修订读状态，用新请求号重新提交；并发改版后刷新预览。锁超时则整个事务回滚，原号可重试。只改一座月台。多座一起调容、提前生效的时间表、真实车辆仍在场但预约已结束、管理员强制改期等都须另定规则。
4. 核对 `shared.dock_capacity(places, revision)`、`shared.dock_slot` 中未取消预约及 `shared.capacity_change_receipt`。容量是预约承诺，不是门禁核实出来的实时车数。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

运行环境、依赖见本页前面。**2026-12-17 云端实测**：Debian 13.7 x86_64、CPython 3.12.16、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[断言](verify_capacity_change.py)用 `pg_blocking_pids` 核实三次真实锁等待：第二辆先提交，降容被拒且保留两份预约；降容先提交则第二辆被拒；降容回滚则第二辆成功。已结束预约不阻止，仍在预约时段的两辆会阻止。另验直改 SQL、旧修订、同号重放和 55P03 之后原号重试。仅隔离单库与合成预约，未验证生产角色、DDL 上线时延、规模性能或实时车辆。

官方资料：[PostgreSQL 17 事务隔离](https://www.postgresql.org/docs/17/transaction-iso.html) · [VOLATILE 函数的快照](https://www.postgresql.org/docs/17/xfunc-volatility.html) · [17.8 源码](https://github.com/postgres/postgres/tree/REL_17_8)。
