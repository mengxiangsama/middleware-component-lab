# 前 N 次／后 N 次活动记录：按人生成候选清单

**解决什么问题？** 活动规则是「落在前四次或后四次的人，每人一条资格」。一个人在窗口内参加三次不能变成三条资格；也不能先全轮按人去重，再取四人。消息重投不算新的一次。

**怎么用？** MySQL 按轮次保存权威业务序号、事件 ID 和成员 ID。消费端只收原样重投，同号异人、同序不同事件交给核对，不覆盖；闭轮时从权威来源拿最终原始序号和完整撤销清单，确认 `1..final_seq` 完整后封版。生成清单先 `ORDER BY draw_seq LIMIT N` 取有效事件，再按成员分组，每人一条。流水出现次数只用于解释，不作为权重。若规则是「最后一条直接发固定礼物」，那是另一种按事件的规则，不用本清单替代。

**有历史导入或参与人归属争议时，先看[逐笔核对大编号和原始清单](#verified-window)。** 仅靠序号齐全和撤销清单无法证明每笔归属。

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

<a id="verified-window"></a>

## 参与次数齐全，为什么两个人只剩一份资格？

**解决什么业务问题？** 两次参与本来属于两个会员。一条消息把会员号传成了小数，直接写入整数列后却与另一人的编号相同。还有一种更难发现的情况，原始序号、总数和参加过的人都对，但两笔对应的会员互换。取最后一次时就会把资格给错人。

**建议怎么使用？** 在写入前拒收有损编号。旧数据可能被转换过、同一事件曾报过冲突或来源不止一个时，发布端用独立的全轮原始清单核对每一笔，再生成窗口。调用 [verified_window](verify_candidates.py) 会尝试封版，已经封版则复核后读取。仅供有闭轮权限的后台调用。返回值中没有通过核对的名单时，不能退回基础读取接口。

### 两种核对路径

| 来源条件 | 接入和取舍 |
| --- | --- |
| 所有写入端均保留精确身份，归属已经在上游逐笔核实 | 用 `record` 登记，`seal` 检查序号齐全、原始边界和撤销项，`candidates` 查窗口。基础路径不比对未撤销项的外部归属。 |
| 旧库导入、编号精度不明，或需要独立复核 | 提供同一轮的最终原始序号、全量原始明细和完整撤销清单。用 `verified_window` 在一个事务内逐项比较，连已封版重试也要重新核对。会占用整轮锁、传输和内存，适合可控的小轮次。 |
| 缺原始清单、发生同号异人，或不能确定哪份清单可信 | 暂停发布，保留冲突，向源端补取凭据。不能用待核对表本身反推批准名单。 |

### 接入与核对

1. **编号先验。** 在消息解码和名单接口处保留精确值。轮次、会员号按本例约定取 1 到 9223372036854775807 的整数，或不带正号、空格和前导零的 ASCII 十进制文本。可能经过 JavaScript 等浮点链路时，源端从一开始就用字符串。禁止把已经舍入的浮点数再转整数或文本。布尔值、浮点数、小数文本均拒绝。原始序号为 1 到 2147483647 的整数，事件号为 1 到 40 字节，按原始字节比较。
2. **入库防重。** [新表约束](schema.sql)保留轮内序号与事件号两组唯一键，拒绝零或负编号和空事件号。PyMySQL 写入设置 `binary_prefix=True`。整数列约束不能还原转换前的小数，写入前校验仍不可少。相同内容重投返回 `replay`，同号换成员返回 `conflict`，不改原记录。
3. **闭轮核对。** 上游冻结同一轮、同一截止点的原始记录与撤销依据。先锁 `draw_round` 行，按序逐笔核对 `(draw_seq, event_id, member_id)`。包含被撤销的原事件。未封版却已有撤销行时，保留异常供复核。所有写者须遵循同样的父行加锁顺序。
4. **读取。** 在这个事务里完成封版及查询。按有效次数递补时，先排除撤销，再取前或后 N 次，最后按会员去重。成功返回 `sealed` 或 `replay` 及候选元组。已核准的空轮返回 `()`。缺原始流水返回 `incomplete`，归属、内容或已封撤销清单不符返回 `conflict`，两者都不给名单。格式错误可能抛出 `ValueError`。异常回滚，不把失败当空轮。

在已登记下列三笔原始事件的隔离库上调用，`cfg` 为 PyMySQL 配置。完整建库和断言见[身份核对测试](verify_identity.py)。

```python
from verify_candidates import verified_window

events = [(1, b"A", "9007199254740992"),
          (2, b"B", "9007199254740993"),
          (3, b"C", "30")]
status, people = verified_window(cfg, 12, 3, events=events, cancelled=[events[2]],
                                 edge="last", n=2)
if status not in ("sealed", "replay"):
    raise RuntimeError(status)
print(people)
```

预期为 `((9007199254740992, 1, 1, 1), (9007199254740993, 1, 2, 2))`。跨端输出大编号时同样按十进制文本序列化。可以用以下只读 SQL 对照两张表与原始凭据。

```sql
SELECT r.final_seq, e.draw_seq, HEX(e.event_id) AS event_hex, e.member_id,
       c.draw_seq IS NOT NULL AS cancelled
FROM draw_round r
LEFT JOIN draw_event e ON e.round_id = r.round_id
LEFT JOIN draw_cancelled c ON c.round_id = e.round_id AND c.draw_seq = e.draw_seq
WHERE r.round_id = 12 ORDER BY e.draw_seq;
```

若提交结果不明，用同一轮的原始批准内容重试。缺失的原事件可按原身份补送后重试。已入库错账、封版冲突和已发权益均需另行裁决。本例不改写历史，不自动补发或追回，不核验清单提供者的权限与真实性。已有数据库需要单独审计和迁移，不能直接重建表覆盖旧数据。

### 复现与证据

本机 Docker Unix socket、已有 `mysql:8.4` 镜像、非 root 用户、Python 3.12 或 3.13 和 pip。仓库根运行下列命令。[Docker 入口](verify_docker.py)调用[公用隔离工具](../../scripts/lab_mysql_docker.py)，只使用本机已有镜像、随机回环端口、临时内存数据目录与 TLS。默认安装固定版本驱动到临时目录，已准备 PyMySQL 1.1.2 时也可设置 `LAB_PYMYSQL_DIR` 指向驱动的上层目录。

```sh
sh labs/mysql-draw-window-candidates/verify.sh --docker
```

2026-12-22，macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13 / InnoDB。预取驱动和临时安装驱动各运行一次，均含[原窗口](verify_candidates.py)、[撤销竞争回归](verify_cancelled.py)及[新增核对](verify_identity.py)。关键输出如下。

```text
CONTROL raw 1.6 and 2 -> one member; float(9007199254740993) -> 9007199254740992
PASS wrong owner blocked before close and on legacy sealed replay; no automatic repair
PASS invalid identities rejected; adjacent BIGINT rounds, signed max and 40-byte event exact
PASS equal counts and same member set but swapped positions rejected; replay exact; stale cancellation blocked
PASS close waited on draw_round; no early list; committed event visible; retry stable
```

对照用直接 SQL 重现旧绑定行为。1.6 入库后成为 2，与另一条 2 合并。大编号则在到达 MySQL 前就因浮点转换失真。新入口拒收这两种输入，两个相邻大编号分别保留。观察 `performance_schema.data_lock_waits` 与 `data_locks` 确认闭轮确实等在轮次行上，最后一笔提交后才读到完整明细。非法窗口触发回滚，未留下封版或撤销行。本次未重跑历史 MySQL 8.0.46 原生包，也未验证真实活动服务、超大轮次或跨库并发。

[MySQL 类型转换](https://dev.mysql.com/doc/refman/8.4/en/type-conversion.html) · [整数列舍入](https://dev.mysql.com/doc/refman/8.4/en/precision-math-rounding.html) · [锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html) · [锁等待表](https://dev.mysql.com/doc/refman/8.4/en/performance-schema-data-lock-waits-table.html) · [PyMySQL 1.1.2 参数转换](https://raw.githubusercontent.com/PyMySQL/PyMySQL/v1.1.2/pymysql/converters.py)
