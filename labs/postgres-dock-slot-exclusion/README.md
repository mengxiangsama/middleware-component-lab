# 同一卸货月台怎样避免重复预约？

**解决什么问题？** 10:00 到 11:00 已有一辆车。另一辆车想约 10:45 到 11:15。开始时间不同，两车仍会同时占用月台。调度员改约、取消或断线重试时，也不能把原位丢掉或把新预约取消。

**建议怎么使用？** 先确认每次能占用多久。固定一小时且只能整点开始，用[整点唯一索引](#fixed-hour)。允许任意起止时间，用[区间排他约束](#booking-changes)，配合预约版本和请求回执。见[场景与选型](../../docs/scenarios/dock-slot-booking.md)。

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

仅验证单库合成预约。未覆盖真实车辆、门禁、跨库调度、多容量月台、请求回执归档或故障切换。示例假定每个业务范围内月台号、预约号和请求号均有明确唯一性，回执与取消记录持续保留。

[PostgreSQL 区间排他](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT) · [btree_gist](https://www.postgresql.org/docs/17/btree-gist.html) · [部分唯一索引](https://www.postgresql.org/docs/17/indexes-partial.html) · [隔离级别](https://www.postgresql.org/docs/17/transaction-iso.html) · [psycopg 事务和保存点](https://www.psycopg.org/psycopg3/docs/basic/transactions.html) · [上游并发插入用例](https://github.com/postgres/postgres/blob/REL_17_8/src/test/isolation/specs/insert-conflict-do-nothing.spec)
