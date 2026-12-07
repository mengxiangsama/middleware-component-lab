# PostgreSQL 区间排他约束：同一个卸货月台不能安排两辆车

**解决什么问题？** 仓库预约月台时，两辆车开始时间不同，但卸货时段重叠。唯一索引 `(dock, start)` 检不出来；应用先查空位再写也不能单独作为最后一道防线。

**怎么使用？** 用 `tstzrange` 表示时间点区间，让 `EXCLUDE USING gist` 约束同一月台的区间不能相交。明确使用左闭右开 `[)`：10:00–11:00 结束时，11:00–12:00 可以接下一辆。业务请求先检查形状，最终让数据库决策；捕获冲突时回滚，向调度端返回“月台已占用”。

```sql
CREATE EXTENSION btree_gist;
CREATE TABLE dock_slot (
  id text PRIMARY KEY,
  dock text NOT NULL,
  slot tstzrange NOT NULL,
  CONSTRAINT half_open_finite CHECK (
    NOT isempty(slot) AND NOT lower_inf(slot) AND NOT upper_inf(slot)
    AND isfinite(lower(slot)) AND isfinite(upper(slot))
    AND lower_inc(slot) AND NOT upper_inc(slot)
  ),
  CONSTRAINT no_overlap EXCLUDE USING gist (dock WITH =, slot WITH &&)
);
```

写入时用绑定参数生成 `tstzrange(start_at, end_at, '[)')`，时间带时区偏移。若业务还要留 5 分钟清场，需将清场时间纳入占用区间。数据库分别检查遗漏边界与显式写入的特殊时间值 `infinity`；后者在范围中不算“缺省上界”，所以还需 `isfinite()`。上线前核对库版本允许安装扩展，并先清理历史冲突。不要只比较捕获的任一 SQL 错误，实际按 SQLSTATE 和约束名区分占用与坏输入。

## 最小实测

Linux x86_64、非 root、Python 3.12、curl、unzip、tar/xz。复用仓库的独立 PostgreSQL 启动器，不访问外部数据库：

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

- 东仓 10:00–11:00 已占；同月台 10:45–11:15 报 `23P01`，未新增一行。
- 同月台 11:00–12:00 相邻不冲突；西仓月台 10:45–11:15 也可预约，最终恰好 3 行。
- 空区间、双端都含、缺上界和显式 `infinity` 都拒绝，能和真正的预约冲突区分。

验证范围是独立真实 PostgreSQL、扩展和约束，没有并发压测，也没有生产迁移。[PostgreSQL 区间约束](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT) · [btree_gist](https://www.postgresql.org/docs/17/btree-gist.html) · [上游区间测试](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/test/regress/sql/rangetypes.sql)
