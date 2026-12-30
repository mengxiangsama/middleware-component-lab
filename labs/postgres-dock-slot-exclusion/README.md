# 卸货月台怎样避免超约和重复预约？

**解决什么问题？** 10:00 到 11:00 已有一辆车。另一辆车想约 10:45 到 11:15。开始时间不同，两车仍会同时占用月台。单车位应拒绝另一辆，能接多辆时要核对余量。调度员改约、取消或断线重试时，也不能把原位丢掉或把新预约取消。

**建议怎么使用？** 先确认容量、时长和能否挪车。单车位满约且司机愿意等，看[取消后按登记顺序补位](#waitlist)。司机分别填写当地起止时间时，先看[回拨、跳时和实际占位](#local-booking)。需要全程同位或宽车占相邻两位，看[固定车位自动分配](#fixed-bays)。首次预约接受多个台，看[按偏好选台](#preferred-docks)。已约车要换月台并保住原时段，查[同库跨台改派](#bay-transfer)。多车共享固定容量看[最高同时占用](#shared-capacity)。检修指定位置看[按编号停用](#bay-maintenance)，只占特定时段的几个名额看[分时停用](#maintenance-window)。单车位固定一小时且只能整点开始，用[整点唯一索引](#fixed-hour)。单车位允许任意起止时间，用[区间排他约束](#booking-changes)，配合预约版本和请求回执。见[场景与选型](../../docs/scenarios/dock-slot-booking.md)。

<a id="dock-run"></a>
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
- 容量行初始化后锁定名额数，避免直接降低上限使已有预约超额。在线调整基础容量看[即时调容](#capacity-resize)，提前停用一段时间看[检修排程](#maintenance-window)。本节未验证候补排队、多车位绑定、回执归档、故障切换或跨库派车。实际接入需防止绕过触发器，并评估热点月台排锁和区间扫描开销。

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

**建议让调容和预约锁同一行，等锁后检查现在起所有未结束预约的同时占用峰值。** 已订两辆不能强行降到一位；降容先提交，等待的第二辆应按新容量判断。如果维护可以停写，保持原固定容量方案更简单；明天 10 点到 12 点仅停用部分名额时看[分时检修](#maintenance-window)。

1. 使用同一提交的[共享容量结构](shared.sql)，暂停写入并核对当前有效数据后安装 [增量 DDL](capacity-change.sql)。启用修订号和请求回执，原来直接拒绝变更的触发器替换为检查峰值的触发器。配置修改应限制给已授权的业务入口，本例只验证数据库行为。
2. 后台使用 `READ COMMITTED` 连接调用 [resize](capacity_change.py)，带月台、预览所见修订号、新容量和稳定请求号。PostgreSQL 更新该月台容量元数据时与预约写入争锁；得到锁后的 `VOLATILE` 触发器重新读取当时已提交的预约。忽略已结束区间，已在用及未来预约仍算，半开区间交接不会误计。启用[检修扩展](#maintenance-window)后，当前版本也会合计停用的名额。拒降时回滚候选容量，但保留这次拒绝回执；不会静默取消预约。
3. 提交不明用原号原参重放。若已得到容量不足的拒绝，等取消或完成后按新修订读状态，用新请求号重新提交；并发改版后刷新预览。锁超时则整个事务回滚，原号可重试。只改一座月台。多座一起调容、提前生效的时间表、真实车辆仍在场但预约已结束、管理员强制改期等都须另定规则。
4. 核对 `shared.dock_capacity(places, revision)`、`shared.dock_slot` 中未取消预约及 `shared.capacity_change_receipt`。容量是预约承诺，不是门禁核实出来的实时车数。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

运行环境、依赖见本页前面。**2026-12-17 云端实测**：Debian 13.7 x86_64、CPython 3.12.16、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[断言](verify_capacity_change.py)用 `pg_blocking_pids` 核实三次真实锁等待：第二辆先提交，降容被拒且保留两份预约；降容先提交则第二辆被拒；降容回滚则第二辆成功。已结束预约不阻止，仍在预约时段的两辆会阻止。另验直改 SQL、旧修订、同号重放和 55P03 之后原号重试。仅隔离单库与合成预约，未验证生产角色、DDL 上线时延、规模性能或实时车辆。

官方资料：[PostgreSQL 17 事务隔离](https://www.postgresql.org/docs/17/transaction-iso.html) · [VOLATILE 函数的快照](https://www.postgresql.org/docs/17/xfunc-volatility.html) · [17.8 源码](https://github.com/postgres/postgres/tree/REL_17_8)。

<a id="fixed-bays"></a>

## 宽车整段要占相邻两位，怎样自动选位？

**解决什么业务问题？** 1、2 号位 10 点到 11 点已约，3、4 号位 11 点到 12 点已约。10:30 到 11:30 每一刻都空两位，车却要在 11 点换到另一侧。另一种情况是整段只剩 2、3 号位，中间隔着过道。两种情况都不能承诺给宽车。

**建议怎么使用？** 先让仓库列出真正能同时使用的单位置和相邻双位。每辆车在整段时间占用同一组位置，系统按起始位编号从小到大选第一组。若只承诺接车数量、可以互换位置，用[共享容量峰值](#shared-capacity)更简单。调度员已选好一个位置时，可把该位置作为[单车位](#booking-changes)资源。

### 最小接入与核对

在仓库根运行下方命令。依赖和隔离方式见本页开头，原有整点、单车位、共享容量和即时调容也会一起验证。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

在空的隔离测试库依次执行 [schema.sql](schema.sql) 和 [fixed-bays.sql](fixed-bays.sql)。只复用前者的时间检查、字段和 `btree_gist`。固定车位业务只写 `fixed` 下的表，不能同时用其他方案分配相同资源。接入前核对并冻结布局，限制写入口。以下月台允许单车占任一位，宽车只可占 1+2 或 3+4。整数区间右端不计入，例如 `[1,3)` 表示 1、2 号。

```sql
INSERT INTO fixed.dock VALUES ('north');
INSERT INTO fixed.layout VALUES
  ('north','[1,2)'), ('north','[2,3)'), ('north','[3,4)'), ('north','[4,5)'),
  ('north','[1,3)'), ('north','[3,5)');
```

预约服务引入 [bays.py](bays.py) 和 [booking.py](booking.py)。使用驱动 psycopg 3、`autocommit=True`、`READ COMMITTED` 的独立连接 `db`，每次命令通过 `assign` 提交。不要把原单车位的 `apply` 用于固定布局。下方一组命令可放到 [verify_bays](verify_bays.py) 的连接作用域里，在上方初始化之后运行。

```python
from datetime import datetime
from bays import assign

start = datetime.fromisoformat("2026-12-18T10:00:00+08:00")
end = datetime.fromisoformat("2026-12-18T11:00:00+08:00")
def reserve(key, truck):
    return assign(db, key, "book", truck, 0, "north", start, end, width=2)

assert reserve("r1", "T1") == ("BOOKED", 1, (1, 2))
assert reserve("r2", "T2") == ("BOOKED", 1, (3, 4))
assert reserve("r3", "T3") == ("OCCUPIED", None, ())
assert assign(db, "cancel1", "cancel", "T1", 1, "north") == ("CANCELLED", 2, (1, 2))
assert reserve("r3", "T3") == ("OCCUPIED", None, ())
assert reserve("r4", "T3") == ("BOOKED", 1, (1, 2))
```

这里的 T1 至 T3 是预约号。下面两条查询分别核对当前占用和历史回执。应只有 T2 在 3+4、T3 在 1+2。r3 仍是拒绝，r4 才是成功。

```sql
SELECT id, revision, bays FROM fixed.reservation
WHERE dock='north' AND kind='truck' AND NOT cancelled ORDER BY id;
SELECT request_id, outcome, assigned FROM fixed.receipt
WHERE request_id IN ('r3','r4') ORDER BY request_id;
```

### 写入、失败与恢复

- 先登记请求，再锁同一月台行。等锁后另发查询，排除和整个申请时段有交集、同时占用候选位置的有效预约。外键要求组合已登记，GiST 排他约束拦住同台、位置和时间都重叠的写入。相邻时段可交接，清场时间要算入结束时间。不同位置也会等同一把锁，按编号优先可能留下零散空位。
- `book` 传宽度 1 或 2。`move` 传当前版本和新时段，限同台同宽，重新选位时排除自身，有可能换位。找不到位置则保留原位和版本。`cancel` 只传预约身份、当前版本和月台。迟到操作返回 `STALE`。同一预约号不能另建一单。
- 未登记这种宽度返回 `NO_LAYOUT`，应先核对布局。有合法组合但都不适用于整个时段返回 `OCCUPIED`，可改时间再申请。两种拒绝都持久化。提交结果未知用原号原参重放，拿到当时的版本及位置。同号改参数返回 `KEY_CONFLICT`。拒绝后重新申请需新号，旧成功回执不能当作当前通行许可。
- 锁超时 `55P03` 会回滚预约和请求登记。退避后原号有限重试。未知月台、配置错误或意外约束错误向外抛出，先排查布局和旁路写入。单次改约只更新一行，无需先取消再补位。

### 可复核的结果

2026-12-18 在 macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、PostgreSQL 17.8、btree_gist 1.7 实测。复用已校验发行包和重新下载运行的断言结果一致。[验证程序](verify_bays.py)枚举两个相邻小时各 16 种占用，按单车和宽车分别用集合核对首个可用组合。用[第三连接](verify_commands.py)看真实锁等待及未提交回执。

```text
PASS no approved pair: NO_LAYOUT even with both numbered places empty
PASS fixed bays: 2 free throughout but no continuous bay; exact handoff took 1+2
PASS aisle: 2+3 rejected (23503), single 2 accepted; partial overlap rejected (23P01)
PASS 512 probes rolled back: single 175/256, pair 31/256 accepted, all matched physical positions
PASS pair contention: commit -> 3+4, rollback -> 1+2, last pair had one winner
PASS move retained old pair on failure; stale cancel refused; original receipt 3+4 after 1+2 reused
PASS same key, different width: commit -> KEY_CONFLICT; rollback -> single 1; one receipt each
PASS timeout 55P03: no booking or receipt; retry took 1+2 once; active collisions=0
```

七份临时副本分别只看起点、改约不排除自身、将位置重叠改为相等、移除月台锁、回执不校验宽度、继续计算已取消预约、混淆没有布局与满位，均触发预期失败。仅回环单库合成预约。未验证实际场地、变更布局、候补排队、跨台迁移、全局最优排车或生产负载。

[PostgreSQL 区间排他](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT) · [区间运算](https://www.postgresql.org/docs/17/functions-range.html) · [行锁](https://www.postgresql.org/docs/17/explicit-locking.html) · [隔离级别](https://www.postgresql.org/docs/17/transaction-iso.html) · [上游排他例子](https://github.com/postgres/postgres/blob/REL_17_8/contrib/btree_gist/sql/not_equal.sql)

<a id="atomic-swap"></a>

## 同一月台的两辆车互换预约时段

**解决什么问题？** A 占 10:00–11:00，B 占 11:00–12:00。两车同意互换，逐辆改期时第一笔会撞上另一辆；先取消又可能被第三辆抢走。仓库要么一次把 A 改到 11:00、B 改到 10:00，要么两笔都保留原状。

**怎么使用？** 在测试库启用 `btree_gist`，加载 [swap.sql](swap.sql)，按实时时区输入 `[开始,结束)`。调度接口确认两车都允许互换、时长与清场要求都适合对方时段，再用空闲的 psycopg 3 自动提交连接调用 [swap.py](swap.py) 的 `swap(conn, ("A", 1), ("B", 1))`。函数自行开始和提交事务，带上两张预约当前版本，不要套在调用方外层事务中。

1. 按预约号顺序锁两行，然后重查双方都未取消、版本匹配且属于同一月台。旧页面发出的命令返回 `STALE`，跨月台返回 `DIFFERENT_DOCK`。
2. 平时排他约束按语句立即检查。仅在交换事务里把命名约束暂时延后，交换两段并各加一次版本，再切回立即检查，让数据库复核最终没有重叠。整笔提交之后才返回 `SWAPPED`；约束冲突为 `OCCUPIED`。不删原记录，也不提前释放车位。
3. 提交成功后再展示和通知。连接中断不能从 `STALE` 推断原请求成功；基础交换未存回执，需要重试时使用[带回执交换](#swap-receipt)。锁超时或死锁应回滚，由调用端有限重试和复核，不对旧版本自动换新。

在仓库根运行：

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

[验证脚本](verify_swap.py)核对旧方案第一笔就被拒绝、最终仍冲突时两行一起回滚、未提交时另一连接仍见旧状态，以及两个反向请求同时等锁时仅一笔交换成功。PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2，Linux x86_64 云端隔离库。最终 A 11:00、B 10:00、两行版本均为 2，C 原时段不受影响。示例限同月台、两张单车位预约；不验证迁移已有排他约束、改约权限、跨台交换、消息通知和实际派车。

参考 [区间排他约束](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT)、[延后与立即复核](https://www.postgresql.org/docs/17/sql-set-constraints.html)及[官方回归示例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/constraints.sql)。

<a id="maintenance-window"></a>
## 明天中午检修两位，怎样避免把跨午间的车辆约进来？

**解决什么业务问题？** 同一月台可接 3 辆，11:00–14:00 已有一辆，明天 12:00–13:00 检修占两位。另一辆想从 11:30 停到 13:30。只查到达时还有两个空位，会漏掉中间一小时的满载。若直接把全天容量降成 1，又会挡住午间以外的车辆。

**建议怎么使用？** [月台的车位可以互换](../../docs/scenarios/dock-slot-booking.md#maintenance-window)、每辆占一位、检修明确停用几个名额时，先登记检修号、起止时间和停用数。对每个时段合计在约车辆与检修占位，最高值不能超过月台容量。开始和结束都按预约时间推算，无需依赖到点执行两次调容任务。

- 只需从现在起调整基础容量时用[即时调容](#capacity-resize)。已排检修也要参与降容检查，已结束的区间不再阻止降容。
- 检修占用固定数量，两项互不重复的检修同时进行就相加。原有 3 位、停用 2 位，后来扩到 4 位就能接 2 辆。要求扩容后仍只放行一辆、动态封闭整台、同一台设备被两张工单重复登记时，需要额外的业务规则。
- 共享名额只保证总量。需要停用指定编号并约束宽车时，选[固定布局下指定位置检修](#bay-maintenance)，两套占位表不能并行管理同一月台。

### 接入和核对

在空的隔离实验库按同一提交依次加载 [schema.sql](schema.sql)、[shared.sql](shared.sql)、[capacity-change.sql](capacity-change.sql)、[maintenance.sql](maintenance.sql)。第三步允许即时调整基础容量，若固定容量可以省略第三步。不要直接覆盖旧库。排期脚本检查当前的预约和容量触发器，过旧或停用时以 `0A000` 拒绝，先回滚并核对版本。不能单独复制新表、强行跳过检查或混用老调容逻辑。

调度后台在审批后调用 [plan](maintenance.py)，司机预约入口继续调用 [apply](booking.py)。两者使用独立的 `READ COMMITTED` 连接，psycopg 设置 `autocommit=True`、`options="-c search_path=shared"`，一次请求一个事务。只有外层提交成功后才可通知司机或安排开工。以下片段在实验目录内运行，`db` 指向已装完上述四份结构的临时库。

```python
from datetime import datetime, timedelta, timezone
from booking import apply
from capacity_change import resize
from maintenance import plan


def demo(db):
    def at(hour, minute=0):
        return datetime(2099, 5, 2, hour, minute, tzinfo=timezone(timedelta(hours=8)))

    db.execute("INSERT INTO dock_capacity(dock,places) VALUES ('demo',3)")
    print(apply(db, "v1", "book", "truck-1", 0, "demo", at(11), at(14)))
    print(plan(db, "p1", "schedule", "lift", 0, "demo", at(12), at(13), 2))
    print(apply(db, "v2", "book", "truck-2", 0, "demo", at(11, 30), at(13, 30)))
    print(apply(db, "v3", "book", "truck-3", 0, "demo", at(13), at(14)))
    print(resize(db, "r1", "demo", 1, 2))
```

首次执行依次得到 `BOOKED`、`PLANNED`、`OCCUPIED`、`BOOKED`、`EXISTING_BOOKINGS`。拒降后基础容量仍为 3。初始化月台只执行一次。用另一个连接核对下方三行，预期占用分别为 1、3、2，余量为 2、0、1。这里的三个时点方便业务核账，写入检查会计算整个区间。

```sql
WITH moments(t) AS (
  VALUES ('2099-05-02 11:30+08'::timestamptz),
         ('2099-05-02 12:00+08'::timestamptz),
         ('2099-05-02 13:00+08'::timestamptz)
)
SELECT t AT TIME ZONE 'Asia/Shanghai' AS local_time,
       coalesce(sum(l.units),0) AS used, c.places - coalesce(sum(l.units),0) AS free
FROM moments CROSS JOIN shared.dock_capacity c
LEFT JOIN shared.dock_load l ON l.dock=c.dock AND l.slot @> t
WHERE c.dock='demo' GROUP BY t,c.places ORDER BY t;
```

### 竞争、撤销与恢复

1. `shared.dock_load` 合并有效车辆和未取消检修。按左闭右开区间与待查范围求交，开始加占位数、结束减占位数。用 `UNION ALL` 保留同时开始的两项作业，先合并同一时刻的净变化再求累计最大值，允许边界交接。
2. 两类写入共用[容量行锁和峰值函数](shared.sql)。`VOLATILE` 触发器先等待月台行锁，再用新的查询调用 `shared.peak_use`，读取竞争者的提交和本事务的变动。即时调容在取得同一行锁后只查当前时刻至未来。预约或检修先提交，另一方看到余量不够就拒绝。先写者回滚则按释放后的状态复查。
3. `schedule` 用修订 0，`revise` 传当前修订和完整的新月台、时段、停用数，`cancel` 只传请求号、动作、检修号和修订。改期或加量超额时回滚候选变更，旧计划和修订不变。迟到的撤销得到 `STALE`。实际开工延误或延长需重新核准，不能靠数据库自动赶走已预约的车辆。
4. 预约和检修共用 `shared.dock_request`。同号同参重放原结果，换操作或名额数返回 `KEY_CONFLICT`。提交结果不明时重新连接后按原号重试。已拒绝的请求即使腾出位置也保留原结果，应刷新状态并用新号申请。查当前安排读 `shared.dock_maintenance` 和 `shared.dock_slot`，旧的成功回执不会复活已撤销的计划。即时调容另用 `shared.capacity_change_receipt`。
5. 容量检查只将指定的 `23514/dock_capacity_peak` 作为满位处理。锁超时或死锁时先回滚整个事务，再按原号有限次退避重试。表结构、权限和参数错误需要修复，不能按满位吞掉。不要允许普通预约入口写检修表，审批与生产角色授权需要接入方实现。

### 实测与边界

按[运行方法](#运行方法)准备非 root 用户、Python 3.10+、pip、curl、unzip 与支持 xz 的 tar，在仓库根运行。脚本包含原有回归，使用独立 PostgreSQL 和回环临时端口，退出时清理数据。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[验证代码](verify_maintenance.py)通过独立连接的 `pg_blocking_pids` 确认真实等待。以下为本节关键输出。

```text
PASS disabled booking or capacity trigger rejected before installation (0A000)
PASS day capacity 3: 1 van + 2 blocked at noon; crossing OCCUPIED, noon handoffs accepted
PASS failed changes retained original plan; stale cancel refused, old refusal replayed, noon vans=3
PASS overlapping jobs added, adjacent jobs handed off: 36 windows, 108 rolled-back probes
PASS 5 observed waits: booking vs plan, rollback and immediate resize vs future plan
PASS 55P03 left no job or receipt; concurrent same-key retry with altered count refused
PASS finished plan ignored, active plan blocked resize, 4 places minus 2 still leaves 2
```

其中 36 个候选时段来自 9 个相隔 15 分钟的边界，每段分别尝试车辆占 1 位、检修占 2 位和 3 位。每次结果都与手工分段的预期占用核对，108 次试写全部回滚。5 次锁等待覆盖预约与检修两种先后顺序、检修回滚、即时降容与检修的两种顺序，另验同号并发改量。停用任一必要触发器的反例只在临时库执行。

另在独立临时库对照[本次改动前的结构](https://github.com/mengxiangsama/middleware-component-lab/tree/ce76402a51c0775077236fdf4ce2b117cba23800/labs/postgres-dock-slot-exclusion)。旧版预约触发器只计车辆，试验中直接叠加未设安装检查的检修表后，3 位会接受 2 位检修加 2 辆车。最终脚本在旧结构和新预约搭配旧调容两种条件下都拒绝安装，回滚后检修表不存在。另验当前固定容量路径直接加检修，3 位停 2 位，第一辆成功、第二辆被拒。安装检查仅针对示例中的函数和触发器绑定，未验证存量迁移、真实审批、门禁、物理检修、跨库派车或生产吞吐。

官方资料见 [PostgreSQL 17 区间运算](https://www.postgresql.org/docs/17/functions-range.html)、[行锁](https://www.postgresql.org/docs/17/explicit-locking.html)、[函数快照](https://www.postgresql.org/docs/17/xfunc-volatility.html)、[触发器状态](https://www.postgresql.org/docs/17/catalog-pg-trigger.html)、[阻塞会话](https://www.postgresql.org/docs/17/functions-info.html)、[17.8 区间测试](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/rangetypes.sql)与 [psycopg 3.3.2 事务](https://github.com/psycopg/psycopg/blob/3.3.2/docs/basic/transactions.rst)。

<a id="bay-maintenance"></a>
## 只检修 2 号位，宽车能不能跨过这段时间？

**建议把工单和车辆写进同一张占位表。** 车辆可以选位，工单只能停用指定位置。北月台允许宽车使用 1+2 或 3+4。2 号检修时，宽车只能约 3+4。若 3 号也停用，空着的 1 和 4 可以分别接普通车，却无法接一辆宽车。只关心停用几个可互换名额时，用[分时检修](#maintenance-window)即可。回到[业务选型](../../docs/scenarios/dock-slot-booking.md#bay-maintenance)。

### 接入和核对

在仓库根用本页[运行方法](#运行方法)的环境执行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。脚本在临时回环实例跑完原用例和[指定位置检修测试](verify_bay_maintenance.py)，结束清理。手工接入时，在**空测试库**运行 [schema.sql](schema.sql)、[固定布局](fixed-bays.sql)，按[上文 north 例子](#fixed-bays)只插入月台与布局，不运行前面的 T1–T3。每个可以单独检修的编号都要登记单位置，只有双位组合不够。

审批服务调用 [maintain](bays.py)，司机预约仍用同文件的 `assign`。两者复用[时间和版本校验](booking.py)。使用 psycopg 3 的独立 `READ COMMITTED` 连接 `db`，设 `autocommit=True`。下面演示一次 10:00–11:00 检修及后续改期，时间均为北京时间。

```python
from datetime import datetime, timedelta, timezone
from bays import assign, maintain

start = datetime(2026, 12, 19, 10, tzinfo=timezone(timedelta(hours=8)))
end = start + timedelta(hours=1)
minute = timedelta(minutes=1)
plan = ("job-1", "schedule", "M2", 0, "north", 2, start, end)
assert maintain(db, *plan) == ("BOOKED", 1, (2,))
assert assign(db, "car-1", "book", "T1", 0, "north",
              start - minute, end + minute, width=2) == ("BOOKED", 1, (3, 4))
assert assign(db, "car-2", "book", "T2", 0, "north",
              end, end + timedelta(hours=1), width=2) == ("BOOKED", 1, (1, 2))
assert maintain(db, "delay", "revise", "M2", 1, "north", 2,
                start, end + minute) == ("OCCUPIED", None, ())
assert maintain(db, *plan) == ("BOOKED", 1, (2,))
```

另开连接复核。M2 仍为版本 1，停用区间是 10:00–11:00。T1 占 3+4，T2 恰在 11:00 取得 1+2。`delay` 只有拒绝回执。

```sql
SELECT id, kind, revision, bays,
       lower(slot) AT TIME ZONE 'Asia/Shanghai' AS starts,
       upper(slot) AT TIME ZONE 'Asia/Shanghai' AS ends
FROM fixed.reservation WHERE dock='north' AND NOT cancelled ORDER BY id;
SELECT request_id, outcome, applied_revision, assigned
FROM fixed.receipt WHERE request_id IN ('delay','job-1') ORDER BY request_id;
```

### 并发、拒绝和恢复

- 车辆与检修共用预约号空间，请求号也全局唯一。先认领请求，再锁月台，等锁结束后用新语句查整段占用。车辆选首个可用组合，检修只查核准单位置。未登记返回 `NO_LAYOUT`，不会停用任何位置，应先核对布局。时间与位置都重叠时，GiST 排他约束也会拦截直接插入。
- `revise` 只改时间。延长撞车返回 `OCCUPIED`，禁止先撤旧单。提前放行先确认现场已安全，缩短结束时间或调用 `maintain(db, "finish", "cancel", "M2", 1, "north", 2)`。须提供当前版本和原位置。改期返回 `MOVED` 表示时段变化，位置不变。错入口、错位、旧版本都返回 `STALE`。拒绝不会替调度员迁车。
- 回执与占位同事务提交。锁超时 55P03 回滚后，按原号原参数有限退避重试。响应丢失同样重放，改目标位置会返回 `KEY_CONFLICT`。历史成功和拒绝都按原结果返回，再申请用新请求号。实际通行另查当前未取消记录。
- **上线前停用所有旧写入端。** 旧车辆取消 SQL 缺少类型检查，实测可以误撤检修。车辆清单限定 `kind='truck'`，排位则必须计入两类。分开授权司机和审批服务，禁止旁路写入。示例没有实现身份认证、在线升级或门禁控制。

### 2026-12-19 实测

macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。用[第三连接](verify_commands.py)观察实际锁等待。原用例输出保持一致，包括 512 次固定布局试分配。另验缩短至 10:45 后 10:45–11:00 可重用 1+2，取消前 10:30–10:45 仍不可用。

```text
PASS old UPDATE without kind cancelled maintenance; control rolled back
PASS bay 2 closed: boundary trucks 1+2, crossing 3+4; extending by 1 min refused
PASS kind, dock, bay and revision protected; cancelled v3; replay v1; fresh truck 1+2
PASS bays 2 and 3 closed: two singles but no pair; raw overlap 23P01, wide closure 23514
PASS 5 waits: work first, truck first, rollback, changed target, stale cancel; 55P03 retry; collisions=0
```

七个隔离反例分别去掉目标位筛选、回执中的位置、入口类型、原位校验、排位时的检修记录、单位置限制或检修侧月台锁，均未通过。同一月台的不同位置也要串行复核，吞吐需另测。仅限单库、冻结布局、一单停用一个登记位置。未验真实设备、整排原子停用、跨台派车和在途工单迁移。

[PostgreSQL 排他约束示例](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT) · [17.8 上游用例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/rangetypes.sql) · [行锁](https://www.postgresql.org/docs/17/explicit-locking.html) · [语句快照](https://www.postgresql.org/docs/17/transaction-iso.html) · [psycopg 事务](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)

<a id="bay-transfer"></a>

## 宽车从 A 改派到 B，目标台突发检修，原位还能保住吗？

**解决什么业务问题？** 一辆宽车已约好 10:00–11:00 的 A 台 1+2。B 台只核准 3+4，4 号位在 10:30–10:31 停用。若先取消 A 再订 B，第二步会被拒，司机可能两边都没位置。目标台确认有位前要保留原预约，成功后也只能有一笔有效占位。

**建议怎么使用？** 对尚未入场、允许改派的同库预约，调用 [transfer](bays.py)，指定原台、目标台和当前版本。时段和占用宽度沿用原单，目标台按已核准的布局重新选位。只改同台时间用 [assign 的 move](#fixed-bays)。车辆位置可互换时选[共享容量](#shared-capacity)，无需配置相邻组合。两车交换时段另看[同台单车位交换](#atomic-swap)。已入场车辆的安全调度、现场许可和门禁需另行校验。

### 接入调度操作

按[运行方法](#运行方法)执行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。下面片段用于**独立的空测试库**，先运行 [schema.sql](schema.sql) 和 [fixed-bays.sql](fixed-bays.sql)。把本实验目录放在 Python 导入路径，使用 psycopg 3 的独立连接 `db`，设 `autocommit=True` 和 `READ COMMITTED`。每个事务只提交一个调度命令，业务层在数据库提交后再通知司机。示例为 UTC，区间左闭右开。

```python
from datetime import datetime, timezone
from bays import assign, maintain, transfer

def at(minute):
    return datetime(2026, 12, 20, 10, minute, tzinfo=timezone.utc)

end = datetime(2026, 12, 20, 11, tzinfo=timezone.utc)
db.execute("INSERT INTO fixed.dock VALUES ('A'),('B')")
db.execute("""
    INSERT INTO fixed.layout VALUES
    ('A','[1,2)'),('A','[2,3)'),('A','[1,3)'),
    ('B','[3,4)'),('B','[4,5)'),('B','[3,5)')
""")
print(assign(db, "reserve", "book", "truck", 0, "A", at(0), end, width=2))
print(maintain(db, "close", "schedule", "job", 0, "B", 4, at(30), at(31)))
print(transfer(db, "try-1", "truck", 1, "A", "B"))
print(maintain(db, "open", "cancel", "job", 1, "B", 4))
print(transfer(db, "try-1", "truck", 1, "A", "B"))
print(transfer(db, "try-2", "truck", 1, "A", "B"))
print(assign(db, "late", "cancel", "truck", 1, "A"))
```

第一次 `try-1` 返回 `OCCUPIED`，车还在 A 台 1+2，版本 1。撤销检修后，原号重投仍返回原拒绝。用新号 `try-2` 得到 `('TRANSFERRED', 2, (3, 4))`，迟到的旧取消返回 `STALE`。按下面两条查询分别看当前有效预约和历史决策。

```sql
SELECT id, dock, bays, lower(slot), upper(slot), revision
FROM fixed.reservation WHERE id='truck' AND NOT cancelled;

SELECT request_id, payload->>'source', payload->>'target',
       outcome, applied_revision, assigned
FROM fixed.receipt WHERE payload->>'action'='transfer' ORDER BY request_id;
```

车辆行应只有 B 台的 `[3,5)`，即 3+4，时段仍为 10:00–11:00 UTC，版本 2。回执应有两行，`try-1` 没有分配位置，`try-2` 是版本 2 的成功记录。后续改派到 C 时，重试 `try-2` 仍说明当时在 B 成功过。司机查询应读第一条 SQL 的现状。

### 竞争与恢复

- 先在 `fixed.receipt` 认领请求号。操作、预约号、原版本、原台和目标台共同决定是否同一次申请。同号改参返回 `KEY_CONFLICT`。回包丢失后用原号原参重试，不能拿当前月台重拼历史参数。
- 正反向都按 `dock COLLATE "C"` 顺序对两个月台行取 `FOR NO KEY UPDATE` 锁。等锁后另发语句，锁定原台未取消且版本匹配的车辆预约。不能用这个入口迁移检修单。原台不符、已取消或版本过期返回 `STALE`，回到原台也不会恢复旧版本。
- 目标台没有同宽核准组合返回 `NO_LAYOUT`，有组合但找不到可用满整个时段的位置返回 `OCCUPIED`。两者都保留原预约。检查布局时同时排除[检修和车辆占位](#bay-maintenance)。通过后只更新原行的月台、位置和版本，排他约束再检查冲突。新位置、旧位释放和回执一起提交或回滚。
- 未配置月台或参数不合法会报错。等锁超时 `55P03` 回滚后没有新回执，按原号限次退避重试。遇死锁也应回滚整笔再试，本文未注入死锁。若已收到明确拒绝，要在条件变化后重查并用新请求号。已成功但后来又要改回时，按当前版本重新申请，原位可能已有其他车。
- 只适用于单库、冻结布局、唯一预约号。所有写入端须采用同一套锁与版本规则，回执至少保留到重试窗口结束。按台串行会让同台不同车位的请求相互等待。没有校验同一实车使用两个不同预约号，也未覆盖自动择台、在线换布局、跨库、现场设备或生产负载。

### 2026-12-20 实测

macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。两次完整运行[预约和检修回归](verify.py)与[跨台用例](verify_transfer.py)。另在隔离库跑通本节调用和两条查询。可在脚本输出末尾查到以下结果。

```text
PASS cancel first: no live truck (rolled back); 1 min closure: OCCUPIED, kept A 1+2 v1
PASS old refusal stable; new request B 3+4 v2; replay B v2 while current C v3
PASS 5 waits: source reuse BOOKED/rollback OCCUPIED, repair OCCUPIED, rival STALE, retry v2
PASS B->A: 55P03 no receipt; same key waited on A with B lockable, then A 1+2 v2; back at B v3 rejected v1
PASS active bay collisions after transfers=0
```

先撤再订的反例只在强制回滚的事务内观察到两头无位。正式路径用[第三个连接](verify_commands.py)观察阻塞。改派提交后等在原台的新车才占到原位，改派回滚则新车被拒。另验检修先提交、两名调度员争改同一版本、同号并发重试。反向请求等 A 时第三连接仍能立即锁 B。六份隔离反例分别漏记目标台、反序加锁、把宽车当单车、忽略版本、忽略检修或移除月台锁，都被断言或数据库拒绝。

参考 [PostgreSQL 17 显式锁与锁顺序](https://www.postgresql.org/docs/17/explicit-locking.html)、[读已提交的语句快照](https://www.postgresql.org/docs/17/transaction-iso.html)、[区间排他示例](https://www.postgresql.org/docs/17/rangetypes.html)、[阻塞会话查询](https://www.postgresql.org/docs/17/functions-info.html)。

<a id="local-booking"></a>
## 司机填了两个 01:30，月台到底被占了多久？

**解决什么业务问题？** 洛杉矶仓 2026-11-01 有两个 01:30。司机选第一个到第二个，实际占用一小时。只比较表单上的数字会错误地拒绝这次预约。没有显式选择偏移时，Python 与 PostgreSQL 对这个钟点的默认解释相差一小时。春天跳过的 02:30 则可能误占本来空着的 03:30。

**建议怎么使用？** 单车位、司机分别选起止时刻时，在服务端分别验证两端，再交给[区间排他与改约事务](#booking-changes)。若只选起点、固定卸货 30 分钟，改用 [occupancy](../zoneinfo-dock-local-time/booking_time.py) 在 UTC 上加时长。若业务只提供 UTC 整点的一小时班次，可以直接选[固定时段](#fixed-hour)。

### 请求怎样进入数据库

1. 以仓库配置绑定月台与 IANA 地区。前端分别传起止日期、时刻和选中的 UTC 偏移。对回拨重叠的时刻展示两个带偏移的候选。遇到跳时空档提示改选，不自动平移。不要让客户端指定月台的时区规则。
2. 在预约服务中使用 [apply_local](booking.py)，让 `labs/postgres-dock-slot-exclusion` 与 `labs/zoneinfo-dock-local-time` 这两个目录在应用的模块搜索路径内。它复用 [resolve](../zoneinfo-dock-local-time/booking_time.py) 做 UTC 往返验证。哪一端有歧义，哪一端就要选偏移。普通时刻可不传偏移，传了也要核对。两端转换完成才判断结束是否晚于开始。
3. 先按[单车位表结构](schema.sql)建库。用独立的 psycopg 连接，`autocommit=True`、`READ COMMITTED`。实际占位使用 `tstzrange` 的左闭右开区间。PostgreSQL 不保留输入的地区名，故在回执 `payload.local` 另存地区和带偏移的起止时间，连同 UTC 区间和处理结果在同一事务中提交。以下示例假定已取得连接 `conn`。

```python
from datetime import datetime, timedelta
from booking import apply_local

wall = datetime(2026, 11, 1, 1, 30)
decision = apply_local(
    conn, "req-17", "book", "truck-17", 0, "la-2", wall, wall,
    timedelta(hours=-7), timedelta(hours=-8),
    dock_zones={"la-2": "America/Los_Angeles"},
)
# 空台首次返回 ("BOOKED", 1)，占用 08:30–09:30 UTC
```

改约传 `move` 和当前的预约版本号。取消沿用 `apply(conn, request_id, "cancel", booking_id, revision)`，无需重算时区。在仓库根目录运行以下代码，给 [local_receipt.sql](local_receipt.sql) 传入一个请求号，同时查那次申请和预约现状。返回的 `active_start_utc`、`active_end_utc` 是按 UTC 显示的时间。取消后两列为空。查询只返回当地时间入口的建约、改约回执。取消和纯 UTC 请求要直接按请求号查 `dock_request`。查不到时还要确认原事务是否仍在执行。

```python
from pathlib import Path

query = Path("labs/postgres-dock-slot-exclusion/local_receipt.sql").read_text(encoding="utf-8")
print(conn.execute(query, ("req-17",)).fetchone())
```

先核对请求和预约归属，再向司机展示。前两列 `outcome` 和 `applied_revision` 表示当时的处理结果。改约曾被拒绝，即使现在的时段与申请相同，也要看是哪次操作成功。新约被拒时，查询不会返回同一预约号下别的车的时段。改约会关联该编号的当前记录，必须由业务端验证调用者是否有权查看。

### 撞期、重试和改约

- 时间输入无效时不进事务，没有占位或回执。更正输入可用原号再提交。改约收到 `OCCUPIED` 后，旧位和版本保留，即使后来空出，原请求仍返回历史拒绝。重新申请要换新请求号。
- 提交结果不明时先查回执，或在同一入口按原请求号与原参数重试。死锁、锁超时等数据库错误回滚后再有限重试。有效请求在相同请求号下改偏移、换地区或换成纯 UTC 入口会返回 `KEY_CONFLICT`。时区配置或数据变更后，旧输入还可能在重新解析时就被拒绝，应按原号核实，避免改号重订。
- 原预约回执不跟着改约更新。改约后旧版本取消返回 `STALE`。区间冲突时等持锁事务结束，再看实际占用。规则只防止同一月台重叠，不验证同一司机在别的月台是否另有预约。

### 运行和核对

除[原脚本依赖](#dock-run)外，启用该选项需 Python 3.11+ 和系统 IANA 数据。脚本只给本次子进程补充模块路径，启动临时回环数据库。保留 Python 断言，从仓库根运行。默认入口不带 `--local-time`，只跑原有用例。

```sh
TZ=UTC sh labs/postgres-dock-slot-exclusion/verify.sh --local-time
TZ=Asia/Tokyo sh labs/postgres-dock-slot-exclusion/verify.sh --local-time
```

**2026-12-21 实测**　macOS 26.5 arm64、Python 3.13.7、系统时区数据 2026f、psycopg 3.3.2、PostgreSQL 17.8、btree_gist 1.7。在 UTC 和 Asia/Tokyo 进程时区下分别执行原有回归和[当地时间联调](verify_local.py)。写连接使用洛杉矶时区，独立观察连接使用 UTC。[争锁检查](verify_commands.py)通过 `pg_blocking_pids` 验证实际等待。可核对以下结果。

| 操作 | 预期结果 |
| --- | --- |
| 对照组不选偏移，直接解释 01:30 | Python 默认得到 08:30 UTC，PostgreSQL 选择 09:30 UTC。把时区直接附给春季 02:30 会阻挡真正的 03:30，已回滚对照数据 |
| A、B 同填 01:15 至 01:45，选不同偏移 | 两车可分别占用 08:15 和 09:15 开始的半小时。同一请求号并发改偏移返回 `KEY_CONFLICT` |
| A 想移到第二段，另有 C 等第一段 | 七个无效改约均没有回执。B 还在时 A 撞期保位。B 取消后重新改约，事务回滚时 C 仍订不到，提交时 A 升至版本 2，C 才能占第一段 |
| 第一个 01:30 到第二个 01:30 | 跨回拨占 60 分钟。和后半段重叠的车被拒，09:30 UTC 正好交接可订 |
| 回拨 01:50 至 01:10，跳时 01:45 至 03:15 | 实际分别占 20 和 30 分钟。这个用例最终有 6 张有效预约，共 200 分钟 |
| 用原请求号核对 | `tz-a` 申请时是 −07:00 的版本 1，现占 09:15 UTC 的版本 2。`tz-b` 当时成功，现已取消。另用新请求号尝试占用 A 的预约号，返回 `ID_USED`，查不到 A 的现占时段 |

仅联调合成输入与真实单车位数据库。测试采用原参数重试，未模拟网络丢包。未联调浏览器、真实派车、时区规则升级后的历史迁移、多车容量、跨库调度或 Java 请求写入。

官方资料见 [Python 回拨示例](https://docs.python.org/3.13/library/zoneinfo.html)、[PostgreSQL 对不明确时间的处理](https://www.postgresql.org/docs/17/datetime-invalid-input.html)、[范围排他约束](https://www.postgresql.org/docs/17/rangetypes.html)、[时区存储](https://www.postgresql.org/docs/17/datatype-datetime.html)和 [psycopg 时间适配](https://github.com/psycopg/psycopg/blob/3.3.2/docs/basic/adapt.rst)。

<a id="preferred-docks"></a>
## 宽车第一次预约，首选 B 放不下，能自动改选 A 吗？

**解决什么业务问题？** 一辆宽车要从 10:00 停到 11:00，司机优先选 B，也接受 A。B 的 4 号位只在 10:30 检修一分钟，3+4 这对位置就不能整段交付。把 B 和 A 分成两次独立建约，若第一次其实已提交、调用方却没收到结果，第二次可能又占一份。

**建议怎么使用？** 对同库、布局固定、司机认可少量备选月台的**新预约**，用一个请求提交按偏好排列的列表，在同一事务中选第一座能整段停下的月台。每次只建一份预约。若已明确月台，用[单台选位](#fixed-bays)减少等待。若车辆已经约好，要保留原时段和车宽并指定新台，走[原单改派](#bay-transfer)。位置可互换、只看同时在场数时用[共享容量](#shared-capacity)。

### 接入和核对

按[运行方法](#dock-run)准备非 root 用户、Python 3.10+、pip、curl、unzip 和支持 xz 的 tar。从仓库根目录运行。脚本自动启动并清理隔离的回环数据库，保留 Python 断言。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

默认从 Maven Central 下载对应架构的 PostgreSQL 包，下载上限调至 180 秒。重复运行也可把 `DOCK_POSTGRES_JAR` 设为同版本同架构的本地 JAR 文件路径，脚本复制后执行相同的 SHA-256 校验。驱动仍由 pip 安装到临时目录。

1. 在新库依次执行 [schema.sql](schema.sql)、[fixed-bays.sql](fixed-bays.sql) 和 [choice.sql](choice.sql)。需要能创建 `btree_gist` 扩展。按[建数脚本](verify_preferred.py)登记月台和获准的单、双车位组合。连续编号可能隔着过道，不能自行拼成一对。
2. 预约服务确认允许使用的月台和车宽后调用 [book_first](preferred.py)。使用独立的 psycopg 自动提交连接 `db`，隔离级别 `READ COMMITTED`。把装卸和必要的清场时间计入带偏移的左闭右开区间。下面的片段可放在 `verify_preferred` 末尾，示例库此时两台都空闲，返回 `('BOOKED', 1, 'pref-B', (3, 4))`。

```python
from datetime import datetime, timezone
from preferred import book_first

start = datetime(2026, 12, 21, 17, tzinfo=timezone.utc)
end = datetime(2026, 12, 21, 18, tzinfo=timezone.utc)
result = book_first(db, "demo-request", "demo-truck", ["pref-B", "pref-A"],
                    start, end, width=2)
print(result)
```

3. 原请求回执在 `fixed.receipt`，申请成功才在 `fixed.choice` 保存当次选中的台。当前站位以 `fixed.reservation` 的版本、取消标志和位置为准。仍在测试函数内用 `db.execute(...).fetchone()` 核对下列查询。这里查的是 10:00 的首约，之后已改派。

```sql
SELECT r.outcome, c.dock, r.assigned, r.applied_revision,
       s.dock AS current_dock, s.bays, s.revision, s.cancelled
FROM fixed.receipt r
LEFT JOIN fixed.choice c USING (request_id)
LEFT JOIN fixed.reservation s ON s.id = r.payload->>'booking'
WHERE r.request_id = 'pref-first';
```

原回执应为 `BOOKED / pref-A / [1,3) / 1`，当前应为 `pref-B / [3,5) / 2 / false`。重放历史回执不能作为门禁放行依据。

### 等锁、失败与重试

- 调用[原回执和分配逻辑](bays.py)，先占请求号。按 `COLLATE "C"` 的固定顺序对全部候选月台取 `FOR NO KEY UPDATE` 行锁，与改派次序一致。等齐后用新语句按**司机顺序**逐台复核车位与时间两个维度的重叠，包含检修。选中第一台就停止。GiST 排他约束拦住重叠写入。所有写端必须遵守相同的月台锁规则。
- 只有 `NO_LAYOUT` 和 `OCCUPIED` 才继续往后看。所有候选都没有核准组合返回前者，至少一台有组合但整段放不下返回后者。预约号已用则返回 `ID_USED`。空名单、重复项或未配置月台拒绝整次新申请，不擅自忽略错误的备选。
- 原号同参重试读取原结果，包括拒绝。候选顺序、车宽、预约号和归一到 UTC 的起止都参与比对。换序或混用单台入口返回 `KEY_CONFLICT`。收到满位回执后再申请要换请求号。提交结果不明先用原号原参核对，缺失成功回执对应的月台记录要停下核账。
- 等锁超时 `55P03` 不代表没有车位。回滚后有限次重试原请求。写入选中台失败时预约和回执一起回滚。若调用方套了外层事务，必须等外层提交成功才能回应司机。锁全部候选会让空闲首选也受繁忙备选影响，名单很长或吞吐要求高时要先实测等待成本。

### 2026-12-21 验证记录

macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[真实多连接断言](verify_preferred.py)通过 `pg_blocking_pids` 确认等待，另用 `NOWAIT` 确认偏好 B 的请求等 A 时还没锁 B。脚本输出包含下列五行。

```text
PASS B closed 1 minute -> A 1+2; moved to B 3+4 v2, replay A v1; reorder refused; busy replay fixed
PASS result write 23514 rolled back booking and receipt; same request chose B
PASS 4 waits: B committed -> A, B rolled back -> B, same key -> B once, reordered key -> conflict
PASS 55P03 no receipt; prefers B, waits for A with B lockable, retry booked B
PASS missing/unexpected choices=0; active bay collisions=0
```

合成预约，单库实测。未接现场门禁、外部权限或生产调度，不保证全局最优分配，未验证既有预约自动迁移、候补排队、动态换布局、跨库或回执归档。这里传入已确定的时刻，当地钟点跨回拨的单车位实测见[当地时间入口](#local-booking)。

参考 [PostgreSQL 17.8 事务可见性](https://github.com/postgres/postgres/blob/REL_17_8/doc/src/sgml/mvcc.sgml)、[区间与排他](https://github.com/postgres/postgres/blob/REL_17_8/doc/src/sgml/rangetypes.sgml)、[查询加锁](https://github.com/postgres/postgres/blob/REL_17_8/doc/src/sgml/ref/select.sgml)、[官方区间测试](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/rangetypes.sql)、[psycopg 3.3.2 事务](https://github.com/psycopg/psycopg/blob/3.3.2/docs/basic/transactions.rst)、[Zonky 测试发行包](https://github.com/zonkyio/embedded-postgres-binaries/blob/master/README.md)。

<a id="swap-receipt"></a>
## 两车交换已经提交但司机没拿到回执，重试怎么办？

**解决什么问题：** 第一次交换可能已提交，队列或接口重投会带原预约版本。直接把 `STALE` 当成失败会误导司机；直接按最新版本再交换则可能换回去。要让同一请求拿回当时两个车位分配，而不是拼出当前时刻表。

**怎么使用：** 在调度服务把稳定请求号和两张预约各自的版本传给 [swap_with_receipt](swap.py)。两边是对称操作，先按预约 ID 规范化请求对。生产在认证和授权后为调用者及操作域隔离请求号；本例是单调度范围。读已占用时段可独立查询，不用它补写历史回执。

```python
outcome = swap_with_receipt(conn, "dispatch-818", ("booking-A", 4), ("booking-B", 7))
```

需要 PostgreSQL、psycopg 和 `btree_gist`，运行 [建表示例](swap.sql) 或沿用下列完整验证。调度端提供空闲的 READ COMMITTED、autocommit 连接；函数自管事务。

- PostgreSQL 先在 `dock_swap_request` 争取唯一请求号，再按稳定 ID 锁定两张预约。命名排他约束只在交换的 savepoint 内延迟，写完两行再检查。保存实际落库的两个时段、月台与版本，不用读取请求时正在变化的视图。
- 同请求号同内容读原回执（A/B 顺序颠倒仍相同）；同号改任一版本返回冲突。新号带老版本还是过期，不替调用方升级期望。失锁、断线或意外写错不写正式回执，回滚后再用原号查或重试。其他旧写端与回执保留期另行设计，不在本例迁移现网。
- 回执与两行改约同一提交；即使后续再次改约，旧回执仍保留原有结果。通知/派车有独立消费确认，不能由交换回执推断已送达。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

2026-12-22，OpenAI 托管 Linux x86_64、PostgreSQL 17.8、psycopg 3.3.2、btree_gist 1.7。[多连接断言](verify_swap_receipt.py)：阻塞第一个交换时，反序重投在原事务等待；放行后都收到 11:00/10:00、v2/v2，只交换一次。写回执时注入异常，两预约及请求号均回滚；同号恢复的第二次交换到 v3/v3，重新连接回查首单仍是 v2/v2。模拟未拿到响应后按原号重读，未制造真实断网或派车。仅同一月台、两张单车位预约、一个数据库。[PostgreSQL 延迟约束](https://www.postgresql.org/docs/17/sql-set-constraints.html) · [READ COMMITTED](https://www.postgresql.org/docs/17/transaction-iso.html)

<a id="waitlist"></a>

## 原车取消，怎样让已经在等的车先补位？

**解决什么业务问题？** 单车位月台原有 A 占 10:00–12:00，R 占 12:00–13:00。四辆车按下表顺序登记候补。A 取消时，新车也在申请。若先提交取消、稍后再通知候补来抢，空位就可能被新车占走。

**建议怎么使用？** 对明确同意自动转正的司机，在取消占位的事务中按登记顺序检查整个时段。冲突者留队，继续看下一位。每确定一辆就立刻计入占用，再判断下一辆。时段均为左闭右开。

| 登记顺序 | 申请时段（UTC） | A 取消提交后 | 原因 |
| --- | --- | --- | --- |
| long | 11:30–12:30 | 继续等 | 后半小时与 R 重叠 |
| B | 10:00–11:00 | 转正 | 完整时段空闲 |
| C | 10:00–11:00 | 继续等 | B 先登记 |
| D | 11:00–12:00 | 转正 | 与 B、R 恰好交接 |

这种顺序允许跳过暂时排不下的申请。长单可能长期等待。若整段两小时的车先到，哪怕两个短单能多接一辆，也应先给这辆长车。严格禁止越过队首、追求最多车辆或需要司机二次确认的业务不能直接套用。无需自动补位时选[普通预约](#booking-changes)，见[场景选型](../../docs/scenarios/dock-slot-booking.md#waitlist)。

### 接入与恢复

1. 在空测试库执行 [schema.sql](schema.sql)，再执行 [waitlist.sql](waitlist.sql)。后者单独建立 `standby` 表并复用原回执表结构，需预置月台，例如 `INSERT INTO standby.dock VALUES ('east');`。它与普通预约、交换和多车位样例各自独立。一个实际月台只能由一套入口管理，已有预约需要单独迁移。禁止绕过服务直接写表。
2. 调度服务在鉴权后用空闲的 psycopg 连接调用 [apply_waitlist](waitlist.py)。每次一个命令，使用 `READ COMMITTED`。沿用 [record_request](booking.py) 的幂等回执。先认领请求号，再锁月台行，后续语句读取刚提交的占用。登记号在拿到月台锁后分配，按登记号排序，不能按预约号或客户端时间排序。
3. `join` 要求业务预约号全局唯一、版本 0、带偏移的两个未来时刻。能放下就 `BOOKED`，否则 `WAITING`，均为版本 1。只有已确认预约参与 GiST 区间排他。候补转正沿用原号并升版。撤候补用 `withdraw`，取消已确认预约用 `cancel`，两者都要传当前版本及原月台。状态、版本或可操作时限不符返回 `STALE`。
4. 每个新命令锁定月台后用 `clock_timestamp()` 取一次决策时刻。起点已到的新申请返回 `TOO_LATE`，已有候补变成 `EXPIRED`，已开始的预约不能再取消。无新命令时过期标记可能尚未落库，读取时还要对照起点。此规则只保证决策时尚未到点，需到场准备期时应另设提前截止。
5. 请求重放返回历史结果。同号换动作、时段或月台返回 `KEY_CONFLICT`，新请求复用已登记的预约号返回 `ID_USED`。超时或死锁回滚后用原号原参有限重试，提交结果不明也用原号查询或重放。确定收到业务拒绝后若要另提申请，改用新请求号。回执写入失败时取消和所有转正一并回滚。

下列调用展示[验证脚本](verify_waitlist.py)中 B 的状态变化。假设 A、R 和长单已经登记，`start` 是未来某日的 10:00 UTC，`db` 是上述专用连接。不要对同一笔预约误把退出候补改成取消。

```python
from datetime import timedelta
from waitlist import apply_waitlist

join_b = ("join-B", "join", "B", 0, "east", start, start + timedelta(hours=1))
apply_waitlist(db, *join_b)                              # WAITING, 1
apply_waitlist(db, "cancel-A", "cancel", "A", 1, "east")  # CANCELLED, 2
apply_waitlist(db, *join_b)                              # WAITING, 1（历史回执）
apply_waitlist(db, "leave-B", "withdraw", "B", 1, "east")  # STALE, None
```

在 A 取消提交后、B 取消之前，用同一条查询同时看回执和现状。应得 `WAITING, 1, BOOKED, 2`。完整测试稍后又取消了 B，此时最后两列为 `CANCELLED, 3`。放行还需核实司机身份、预约仍有效及到场时间。

```sql
SELECT q.outcome, q.applied_revision, b.state, b.revision
FROM standby.dock_request q
JOIN standby.reservation b ON b.id = (q.payload->>'booking')
WHERE q.request_id = 'join-B';
```

### 运行与证据

按[运行方法](#dock-run)在仓库根运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。2026-12-22，macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。使用独立回环实例和合成预约，通过[第三连接观察阻塞](verify_commands.py)及[候补并发实测](verify_waitlist.py)核对事务提交后的状态。

```text
PASS waitlist: rollback kept A; commit booked B+D before newcomer; C then long promoted
PASS join-B replay WAITING v1, current BOOKED v2; cancelled v3; other dock independent
PASS withdrawal first -> next booked; promotion first -> withdrawal STALE, booking retained
PASS 55P03 and receipt 23514: X retained, Y waiting, no receipt; same key twice -> Y v2
PASS 24 queue orders: first full or middle -> 1 truck; first short -> 2 adjacent trucks
PASS cancellation waited across start: early EXPIRED, later BOOKED; past join TOO_LATE
PASS standby_no_overlap=23P01; active overlaps=0; incomplete receipts=0
```

锁超时和故意拒写回执后原车仍在，原号并发重试只转正一次。另验 24 种登记顺序和锁等待跨过申请起点。将队列改成只查队首、按预约号排序、去掉版本判断、改用事务开始时间、去掉月台锁的五份独立副本，分别触发相应的测试失败。此实现取消时持锁遍历本台候补，适合短队列。未验证高负载、通知送达、跨台排队、候补改期、多车共享容量、真实门禁和旧库迁移。

PostgreSQL 官方参考包括[行锁](https://www.postgresql.org/docs/17/explicit-locking.html)、[读已提交](https://www.postgresql.org/docs/17/transaction-iso.html)、[区间排他示例](https://www.postgresql.org/docs/17/rangetypes.html)与[事务时间和实时时钟](https://www.postgresql.org/docs/17/functions-datetime.html)。

<a id="zone-move"></a>

## 月台时区换版后怎样改约，才能在撞期时保住原位？

[月台预约场景](../../docs/scenarios/dock-slot-booking.md#zone-move)中，司机要求维持当地九点。原位对应新版十点。若双方同意按绝对时刻到场，只更新展示。需要移动时，先复核司机选择，再让数据库裁决版本和时段。

1. 在[联调脚本](verify_rule_change.py)的 prepare 中，按预约号回读有效记录的版本、月台及 UTC 端点，结合服务端保存的原回执及两版规则对象调用 [plan](../zoneinfo-dock-local-time/rule_change.py)。本例按实际一小时生成候选，给数据库传带时区的 UTC 时间。
2. 调 [apply](booking.py) 传请求号、move、预约号、原版本、月台及新起止。条件更新只匹配未取消的原版本。[单车位约束](schema.sql)拒绝同月台重叠时，内层保存点撤销更新，外层仍提交 OCCUPIED 回执。调度先改动时版本不符，提交 STALE。
3. 应答丢失时按相同请求号和原 UTC 参数重试，不用最新规则重算。改参数复用请求号会触发 KEY_CONFLICT。确认撞期后若时段腾空，先重读并重新确认，换新号提交。回执只代表该次操作，当前安排要另查。

沿用[临时实例依赖](#dock-run)，本模式需 Python 3.11+、系统可读取洛杉矶和凤凰城时区，另在临时目录分别安装 tzdata 2024.2 和 2025.1。仓库根运行，包含原月台及当地起止时间回归。

~~~sh
sh labs/postgres-dock-slot-exclusion/verify.sh --rule-change
~~~

2026-12-27，macOS 26.5 arm64、CPython 3.13.7，使用预下载的同版 JAR 和 wheel。UTC 与 Asia/Tokyo 两种进程时区下，真实回环数据库与两版时区数据均得到以下结果。

    PostgreSQL=17.8 psycopg=3.3.2 btree_gist=1.7
    PASS clash=OCCUPIED keep=13Z/v1 after_release=OCCUPIED reconfirm=12Z/v2 replay=v2
    PASS dispatch=14Z/v2 driver_waited=STALE replay=STALE receipts=3

核对脚本从 dock_slot 读取起止与版本。A 撞期后仍为 13:00–14:00 UTC，腾空后重放原拒绝，重新确认才改到 12:00–13:00，重复提交仍为版本 2。B 的调度员先持锁，[第三连接确认阻塞](verify_commands.py)后放行，司机请求未覆盖 14:00–15:00 的安排。最后从 dock_request 抽查三个请求的最终回执。

预约和司机选择为测试数据，规则快照在处理期间固定。未覆盖规则热切换、原回执归档、司机鉴权、通知或多车容量改约。

[PostgreSQL 区间约束](https://www.postgresql.org/docs/17/rangetypes.html) · [17.8 上游示例](https://raw.githubusercontent.com/postgres/postgres/REL_17_8/src/test/regress/sql/rangetypes.sql) · [Python 时区测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_zoneinfo/test_zoneinfo.py) · [巴拉圭规则变化](https://raw.githubusercontent.com/eggert/tz/2025a/NEWS)

<a id="promotion-inbox"></a>
## 补位后取消仍显示未读提醒，怎样避免司机白跑？

**解决什么业务问题？** A 取消后 B、D 补位。即使提交后应用断线，两条提醒都应可查。D 已读、B 又取消且 C 补上时，未读列表应只剩 C。

**建议怎么使用？** 复用[单车位自动候补](#waitlist)。在独立新库按顺序装 schema.sql、[waitlist.sql](waitlist.sql)。已有库需迁移新增表和视图，部署前的补位不会自动生成提醒。只展示当前预约可直接查询 reservation。

1. [waitlist.py](waitlist.py) 的 _promote 用 [WITH 与 RETURNING](https://www.postgresql.org/docs/17/queries-with.html) 仅为实际转正行写入预约号和新版本。直接约上不写。任一提醒或回执写失败，原车取消和所有补位一起回滚。临时故障恢复后以原请求号、原参数有限重试。
2. 司机打开预约页或重连时，服务端按已授权的预约号查询。下面的 B 为隔离库示例，实际用绑定参数。视图只显示当前仍在该版本、已约、未开始且未读的记录。先展示再确认，掉线可能重复展示，用预约号和版本去重。
3. 展示后用独立 READ COMMITTED 连接调用 `mark_seen(conn, "east", "B", 2)`。与取消共用月台行锁。返回 True 代表这次写入已读，False 时刷新，可能已读或已失效。取消后保留历史记录。查询后仍可能取消，出发前需复查当前状态。

```sql
SELECT booking, revision, dock, slot FROM standby.unread_promotion WHERE booking='B';
SELECT booking, revision, seen_at FROM standby.promotion_notice WHERE booking='B';
```

按[运行方法](#dock-run)准备 Python、curl、unzip 和 tar，从仓库根执行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。脚本建立并清理临时库。[验证脚本](verify_waitlist.py)在库内断言，2026-12-31 macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2 输出：

```text
PASS inbox: reconnect B+D, D seen once, cancelled B hidden, only C unread
PASS notice failure: X retained, Y waiting, concurrent retry created one Y v2 notice
PASS standby_no_overlap=23P01; active overlaps=0; incomplete receipts=0
```

以两个数据库连接先后读取模拟页面重连。拒写 Y 提醒后原车 X 保位，解除故障再并发重试只生成一条提醒。未测真实司机端、鉴权、短信送达、已读记录归档或多车位候补。
