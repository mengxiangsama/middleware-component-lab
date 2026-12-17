# 前 N 次／后 N 次活动记录：按人生成候选清单

**解决什么问题？** 活动规则是「落在前四次或后四次的人，每人一条资格」。一个人在窗口内参加三次不能变成三条资格；也不能先全轮按人去重，再取四人。消息重投不算新的一次。

**怎么用？** MySQL 按轮次保存权威业务序号、事件 ID 和成员 ID。消费端只收原样重投，同号异人、同序不同事件交给核对，不覆盖；闭轮时从权威来源拿最终原始序号和完整撤销清单，确认 `1..final_seq` 完整后封版。生成清单先 `ORDER BY draw_seq LIMIT N` 取有效事件，再按成员分组，每人一条。流水出现次数只用于解释，不作为权重。若规则是「最后一条直接发固定礼物」，那是另一种按事件的规则，不用本清单替代。

- [建表](schema.sql)：`(round_id, draw_seq)` 定顺序、`(round_id, event_id)` 去重；不拿入库时间或自增 ID 冒充源业务顺序。
- [代码与断言](verify_candidates.py)：写入和封版先锁同一轮次行，已封版输入不可变，原样重投可返回成功。闭轮通知和最终序号须来自已授权、可信的源；遇到缺序不发布，先补齐。闭轮截点与资格策略在服务端固定，不由来路不明的请求决定。
- 查询在同一条语句读取封版状态、窗口及分组。未封版不返回清单，已封但空轮返回真正空清单；本例不足 N 次时取已有事件，实际活动可另行规定门槛。生产查询需另行验证授权和数据留存。

需要非 root 用户、Python 3.12 或 3.13、pip 和 curl。Linux x86_64 另需 dpkg-deb，macOS arm64 另需 tar 和 shasum。使用独立 MySQL 8.0.46 与 PyMySQL 1.1.2，无需 Docker。若有撤销先看[有效次数递补](#cancelled-window)。

```sh
sh labs/mysql-draw-window-candidates/verify.sh
```

| 合成记录业务顺序 D、A、A、A、B | 结果 |
| --- | --- |
| 后四次 | 取 A、A、A、B，成员 A/B 各一条 |
| 前四次 | 取 D、A、A、A，成员 A/D 各一条 |
| B 先送且重复送，同序异成员或换事件 | 原样重放不重复，冲突拒绝 |
| 缺第 3 次就收闭轮信号 | 不封版；补齐第 3 次后才发布，封版后第 6 次不能改写 |

2026-12-14，OpenAI 托管 Debian 13 x86_64，CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 回环 TLS。另验证不同轮次隔离及空轮。没有抽取获奖人、验证概率、发礼物、接真实 Broker、测试高并发或断线。 [MySQL LIMIT 与排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)

<a id="cancelled-window"></a>

## 后三次参与中有一次撤销，谁应该递补？

**解决什么业务问题？** 本轮按顺序有 D、E、A、A、B 五次参与，最后一笔 B 被撤销。规则若是「最后三次有效参与，每人一份资格」，先取最后三条再删 B，只剩 A，漏了 E。直接删掉 B 的原记录，闭轮时又分不清是业务撤销还是漏收。

**建议怎么使用？** 当活动方能给出同一轮的最终原始序号和完整撤销清单时，保留每一笔原事件，按原始序号核对完整性。封版时一起保存撤销记录和最终序号。查询先排除撤销，再取前后 N 条有效事件，最后按人去重。这里只有参与资格，没有抽取或发放。

| 产品约定 | 应取哪些记录 | 取舍 |
| --- | --- | --- |
| 只看有效次数，允许递补 | 撤销 B 后，从剩下的四条里取最后三条 E、A、A | 得到 A 和 E。需要有完整的撤销依据。 |
| 固定最后三个原始位置，撤销不递补 | 先取 A、A、B，再删 B | 本例的对照查询只得到 A。这种规则不适合承诺凑足三次有效记录的活动。 |
| 没有撤销，或名单尚未收到 | 已确认零撤销传 `cancelled=()`。未收到清单就等上游核对 | 不能用空数组代替上游超时。原始流水齐全也不能证明撤销清单齐全。 |

### 存储和接入

1. **活动消费端**用 [record](verify_candidates.py) 在本轮登记原始序号、事件 ID 和成员 ID。重投同一笔不会增加次数。同一轮同序或同事件换人要核查。撤销只针对指定的一次参与，同一人其他有效记录仍保留。
2. **闭轮处理器**调用 [seal](verify_candidates.py)。本次将 `cancelled` 改为必传关键字参数，值为若干组 `(原始序号, 事件 ID 字节串, 成员 ID)`。最终序号包括所有撤销。先按[表约束](schema.sql)保证序号为正且轮内唯一，再核对原始总数与最大序号都等于最终序号。即使第 5 笔已撤销，没收到原始第 5 笔仍返回 `incomplete`。
3. **同一事务**在轮次行上做 `FOR UPDATE`，和普通登记串行。核对所有待撤销事件的三项身份后，写入 `draw_cancelled`，再写 `draw_round.final_seq`。撤销表按轮次和序号引用不可变原事件。调用方使用 `seal`，不要把内部的 `seal_in_tx` 放入已有旧读视图的长事务。所有写入者须遵循同一加锁顺序。
4. **候选查询端**调用 [candidates](verify_candidates.py)。同一条 SQL 先用 `NOT EXISTS` 排除本轮撤销，再按原序号升序或降序取最多 N 条，最后按成员汇总。N 为 1 到 500 的整数，取自活动规则。返回行依次为成员 ID、窗口内次数、最小和最大原序号。输出按成员 ID 排序，次数仅用于核对。

以下片段接在[示例建表](schema.sql)之后。先在独立测试库建一个空轮次 `INSERT INTO draw_round (round_id) VALUES (42)`。沿用[脚本](verify.sh)设置的模块路径，用指向这份隔离库的 PyMySQL 连接配置 `cfg`。以下为示例断言，业务接入时要直接调用写入函数并检查返回状态。

```python
from verify_candidates import record, seal, candidates

for seq, member in enumerate([40, 50, 10, 10, 20], start=1):
    result = record(cfg, 42, seq, f"E{seq}".encode(), member)
    assert result in ("recorded", "replay")
status = seal(cfg, 42, 5, cancelled=[(5, b"E5", 20)])
assert status in ("sealed", "replay")
print(candidates(cfg, 42, "last", 3))
```

预期为 `((10, 2, 3, 4), (50, 1, 2, 2))`。成员 10 是 A，成员 50 是 E。可在同一测试库核对原始序号和撤销位置。

```sql
SELECT r.final_seq, e.draw_seq, e.member_id, c.draw_seq IS NOT NULL AS cancelled
FROM draw_round r JOIN draw_event e USING (round_id)
LEFT JOIN draw_cancelled c USING (round_id, draw_seq)
WHERE r.round_id = 42
ORDER BY e.draw_seq;
```

两次运行片段，仍保留 5 行，`final_seq` 均为 5，只有序号 5 的 `cancelled` 为 1。

### 重试与恢复

- **尚未封版**返回 `None`。缺序先补原事件，再重交完整闭轮通知。所有记录都撤销时，已封版的返回值为 `()`，不应重新导入或从其他轮补人。
- **重复或冲突**按最终序号和完整撤销内容判断。相同内容换序返回 `replay`。同数量换事件、换人或改变已封版清单都返回 `conflict`，保留原结果并转核对。单份清单中有重复序号、越界或缺少清单会抛出参数错误。
- **事务失败**时一起回滚。提交响应未知时使用原通知在新连接核对重试，不按增量逐条撤销。若两个合法请求互相矛盾，先成功提交的版本会保留。这不能判断哪个来源正确。实际发生争议应暂停使用名单，按权威记录人工裁决。
- **迁移边界**　原例只有一种全有效输入。旧库加表前先确认历史轮次确实无撤销，写入和查询端一起升级。已有历史撤销的轮次不能直接按空表推断有效。此实现没有封版后更正、撤销恢复或奖品追回流程。

### 运行和实测证据

从仓库根运行。依赖同上，可用 `LAB_MYSQL_MAC_ROOT` 指向已核验的 macOS 发行目录、`LAB_PYMYSQL_DIR` 指向独立驱动目录。共享[启动器](../mysql-commission-settlement/verify.py)创建回环 TLS 临时实例，测试结束停止并删除临时数据。

```sh
sh labs/mysql-draw-window-candidates/verify.sh --cancelled
```

2026-12-17，北京时间，macOS 26.5 arm64、CPython 3.13.7、MySQL Community 8.0.46 / InnoDB、PyMySQL 1.1.2。先复跑原窗口示例，再执行[撤销、递补和竞争断言](verify_cancelled.py)。核对退出码 0 及以下关键输出。

```text
PASS missing raw E5, absent list, duplicate, out-of-range and identity mismatch blocked
PASS last 3 after cancelling B: truncate-first=A, filter-first=E,A,A -> A/E; raw=5
PASS first 3 backfill=A/E, cancelling one A keeps the other, all cancelled=sealed empty
PASS commit: waiting notice conflicted, sealed 1,5 only; last=A/E
PASS rollback: waiting notice sealed 1,2 only; last=A/B
temporary instance removed
```

两次竞争均通过 `performance_schema.data_lock_waits` 观察到第二连接等待第一连接。提交前独立查询仍见 5 条原始事件、0 条已提交撤销和未封版状态。先到事务提交时只撤 1、5，回滚时另一事务只撤 1、2。没有访问真实活动系统，未验证上游凭证、清单被截短、进程崩溃、网络断线或大批量性能。

[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [锁等待视图](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html) · [MySQL 8.0.46 LIMIT 回归](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/limit.test) · [PyMySQL 事务示例](https://github.com/PyMySQL/PyMySQL/blob/v1.1.2/docs/source/user/examples.rst)

### Mac 下载较慢时

本次脚本直接下载 MySQL 在 180 秒时超时。上述业务实测使用断点续传完成并核对 SHA-256 的同版官方包。若也遇到下载超时，可在自己的临时目录保存[官方 macOS arm64 压缩包](https://cdn.mysql.com/Downloads/MySQL-8.0/mysql-8.0.46-macos15-arm64.tar.gz)。在同一终端把 `archive` 设为该文件的绝对路径。下载部分文件后，可对同一 URL 和文件用 `curl -qfL --continue-at - -o "$archive" "$url"` 续传，其中 `url` 是上面的官方链接。

回到仓库根运行以下已验证的命令。会核对摘要，在独立目录解包，运行后删除这次解包的目录，原始压缩包由调用方保留。未预取驱动时仍需联网安装 PyMySQL 到临时目录。

```sh
(
    set -eu
    : "${archive:?set archive to the downloaded MySQL tar.gz}"
    expected=6ca4a361a45f5019fbf6d500997986b4aaf6f0e30ff9c41179d1e8ecd635f3db
    test "$(shasum -a 256 < "$archive" | awk '{print $1}')" = "$expected"
    server=$(mktemp -d "${TMPDIR:-/tmp}/draw-mysql.XXXXXXXX")
    trap 'rm -rf -- "$server"' EXIT
    tar -xzf "$archive" --strip-components 1 -C "$server"
    LAB_MYSQL_MAC_ROOT="$server" sh labs/mysql-draw-window-candidates/verify.sh --cancelled
)
```
