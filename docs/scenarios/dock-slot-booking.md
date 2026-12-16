# 卸货月台怎样防止预约重叠，改约失败还能保住原位？

**解决什么业务问题？** 两辆车都查到同一座月台空闲。第一辆要用 10:00–11:00，第二辆要用 10:45–11:15。调度系统必须只准一辆占用重叠时段。改约没有成功时原时段仍有效，迟到的取消请求也不能把改好的时段释放。

**建议怎么使用？** 先确认时长、起点粒度、清场时间和每座月台能否同时接多辆车。容量为一、时长可变时，让 PostgreSQL 对有效预约做区间排他检查。查空位只辅助选时间，保存时由数据库决定能否占用。

| 预约方式 | 方案与取舍 | 覆盖范围 |
| --- | --- | --- |
| 起止时间可变，或每车清场时长不同 | [区间排他约束](../../labs/postgres-dock-slot-exclusion/schema.sql)按月台与时段共同判断。需要 `btree_gist`。清场时间要提前算入结束时间 | [并发预约与改约](../../labs/postgres-dock-slot-exclusion/verify_commands.py)，包含取消、回滚和同号重试 |
| 每车只占一个 UTC 整点开始的小时 | [整点校验和部分唯一索引](../../labs/postgres-dock-slot-exclusion/fixed_hour.sql)，无需扩展。限制更强，不能覆盖任意时长 | [顺序写入对照](../../labs/postgres-dock-slot-exclusion/verify.py)，含跨时区重复和取消复用。未验证并发改约 |

<a id="booking-changes"></a>

## 接入预约服务

1. 用稳定的月台编号和预约号，带时区偏移提交起止时间。区间为左闭右开，两辆车可以在 11:00 交接。只限制开始时间唯一会漏掉不同起点的重叠。
2. 在[写入入口](../../labs/postgres-dock-slot-exclusion/booking.py)用独立连接调用 `apply`。新约用版本 0，改约与取消带查询时看到的版本。改约直接更新原行，撞期时回滚到保存点并保留原时段。取消只改变当前有效版本，提交后时段才释放。
3. 提交结果不明，用原请求号和原参数重试。旧回执说明当时的结果。查当前占用要看 `dock_slot` 中未取消的行。旧版修改返回 `STALE`，同号改参返回 `KEY_CONFLICT`。想重试曾被拒绝的时段，重新查空位并换新请求号。死锁或序列化失败需有界重试整个事务。

macOS arm64 或 Linux x86_64、非 root、Python 3.10+、pip、curl、unzip 与支持 xz 的 tar。在仓库根运行以下命令。它会启动临时 PostgreSQL，运行两个方案，再退出清理。

```sh
sh labs/postgres-dock-slot-exclusion/verify.sh
```

**2026-12-17 实测**　macOS arm64、PostgreSQL 17.8、psycopg 3.3.2，任意时长方案使用 btree_gist 1.7。两种方案的[接入与核对命令](../../labs/postgres-dock-slot-exclusion/README.md)及[验证记录](../../labs/postgres-dock-slot-exclusion/README.md#dock-evidence)分别列明。自由时段争抢时，先占者提交则等待者被拒，先占者回滚则等待者成功。最后五份预约中只有 B、D、F 仍有效。未接入实际门禁、车辆、跨库派车或多车容量管理，见[待办](backlog.md)。

两个班组同时停运，要求至少留一座月台接单时，约束跨越多行，另看 [Serializable 全事务重试](../../labs/postgres-last-dock-serializable/README.md)和[并发对照](../../labs/postgres-last-dock-serializable/verify.py)。2026-12-17 在同版本隔离实例单独复跑，Repeatable Read 下两次停运均提交，Serializable 下一个事务收到 `40001`，重读后保留一座。未与预约接口联调。
