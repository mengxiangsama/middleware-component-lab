# SQLite FTS5 为已有商品表维护全文索引

本机商品工具已有一张 SQLite 商品表，运营需要按标题关键词搜索。FTS5 的外部内容表可以索引既有商品记录，继续用原表作为内容来源。新增搜索功能时先补齐历史索引，再用 SQLite 触发器随原表事务更新索引。批量导入请先看[替换写的误命中与修复](#fts-import-repair)，再按[商品标题搜索场景](../../docs/scenarios/product-title-search.md)选择全文或子串查询。旧批次可能晚到时，先看[按来源版本导入](#source-revision)。[FTS5 外部内容表](https://sqlite.org/fts5.html#external_content_tables)

| 组件 | 分工 |
| --- | --- |
| SQLite 商品表 | 保存商品 ID 与标题，作为搜索结果的内容来源。 |
| FTS5 虚拟表 | 按商品 ID 建立词项索引，由 `MATCH` 查询。 |
| 触发器 | 随商品新增、改名和删除调整索引。 |

## 怎么接入

1. 建立带 `content='products'`、`content_rowid='id'` 的 FTS5 虚拟表，将业务表的整数主键作为索引的 rowid。查询时用 `MATCH ?` 绑定搜索词。[FTS5 查询语法](https://sqlite.org/fts5.html#full_text_query_syntax)
2. 为原表注册新增、更新和删除触发器。更新时先给 FTS5 提供旧标题以删除旧词项，再插入新标题。[索引 SQL](index.sql)
3. 初始化时执行 `INSERT INTO product_search(product_search) VALUES ('rebuild')`，让已有商品进入索引。发布后可以针对外部内容表执行 `integrity-check` 并传入 `rank=1`，以核对索引与原表是否一致。[FTS5 管理命令](https://sqlite.org/fts5.html#special_insert_commands)

## 怎么运行和验证

准备启用了 FTS5 的 Python 3 SQLite 模块，从仓库根目录运行。脚本使用两个实际 SQLite 连接和独立临时数据库，结束时删除临时文件。

```sh
python3 -B labs/sqlite-fts5-product-index/verify.py
```

2026-12-03 在 macOS ARM64、Python 3.13.7 和 SQLite 3.50.4 上实测两次。[验证脚本](verify.py)

| 阶段 | 关键词与结果 |
| --- | --- |
| 已有商品 101，刚建索引 | `charger` 返回空，执行 `rebuild` 后返回 `[101]`。 |
| 新增商品 102 | `lamp` 返回 `[102]`。 |
| 在一个连接内改名但还没提交 | 写连接搜索 `adapter` 返回 `[101]`，另一个连接仍查到已提交的 `charger`。 |
| 回滚改名 | `charger` 恢复为 `[101]`，`adapter` 返回空。 |
| 提交改名和删除商品 102，重开数据库 | `adapter=[101]`，`charger=[]`，`lamp=[]`，同时通过索引完整性检查。 |

<a id="fts-import-repair"></a>
## 批量覆盖商品后，旧标题为什么还搜得到？

**先看导入端如何处理同一主键。** 这里的 `INSERT OR REPLACE` 写的是主表 `products`。发生主键冲突时，SQLite 删除原行再插入。写连接的 `recursive_triggers=OFF` 时，这次隐式删除不触发删除触发器。新标题进入索引，旧词项却可能保留。查询用旧词找到了旧行号，再从主表读到了新标题。普通 `SELECT` 能读到正确标题，也无法证实词项正确。[REPLACE 行为](https://www.sqlite.org/lang_conflict.html) · [外部内容表的查询与不一致](https://www.sqlite.org/fts5.html#external_content_table_pitfalls)

**怎样接入？** 把[商品导入与查询模块](product_titles.py)接在已校验来源和顺序的导入批次上。连接使用 `sqlite3.connect(path, isolation_level=None)`，调用写入函数前须处于空闲状态。先完成上面的初始化和回填。下面在已有表、触发器和正确索引的连接 `db` 上调用。

```python
from product_titles import import_titles, search_titles

import_titles(db, [(101, "compact adapter"), (102, "desk charger")])
assert search_titles(db, "charger") == [(102, "desk charger")]
assert search_titles(db, "adapter") == [(101, "compact adapter")]
```

- `import_titles` 用一个事务写一批。缺 ID 等非法输入使整批回滚。按主键执行 [UPSERT](https://www.sqlite.org/lang_upsert.html)，标题相同跳过，变化时由原来的更新触发器处理。所有写入路径都要遵循约定。测试另开写连接显式设为 `recursive_triggers=ON`，同一替换样本通过了核对。该开关依赖连接，且替换仍有先删后插的语义。
- `search_titles` 绑定参数并按 [FTS5 字符串规则](https://www.sqlite.org/fts5.html#fts5_strings)转义双引号，用户输入的 `OR` 不会扩成两个可选条件。默认 [unicode61](https://www.sqlite.org/fts5.html#unicode61_tokenizer) 按词匹配。需要字面子串时显式传 `substring=True`，由主表的 [instr](https://www.sqlite.org/lang_corefunc.html#instr) 查找。

### 存量排查和修复

先留存可恢复副本，确认主表正确并停用问题写法。在隔离副本或受控维护连接上执行以下核对。最后一条使用 FTS5 写命令，需可写连接。

```sql
SELECT id, title FROM products ORDER BY id;
SELECT rowid, title FROM product_search WHERE product_search MATCH 'charger' ORDER BY rowid;
INSERT INTO product_search(product_search, rank) VALUES ('integrity-check', 1);
```

普通 FTS5 `integrity-check` 在本例通过。指定 [rank=1](https://www.sqlite.org/fts5.html#the_integrity_check_command) 才同时比较外部表。本例在已知的替换写入后得到 `SQLITE_CORRUPT_VTAB`。仅凭错误码无法认定原因，源表存疑或存在其他损坏迹象时应停止自动处理。

确认只有派生索引失配后，从同一模块导入并单独调用 `rebuild_index(db)`，从主表[重建整个索引](https://www.sqlite.org/fts5.html#the_rebuild_command)并在同一事务内检查，提交后重开连接复核。不要在每次搜索或每批导入后重建。

| 失败点 | 验证与恢复 |
| --- | --- |
| 已有写入者，`BEGIN IMMEDIATE` 失败 | 修复方没有取得事务，不处理对方的事务。等写入者结束再试。 |
| 读者保持快照，重建后 `COMMIT` 繁忙 | [回滚日志模式](https://www.sqlite.org/lang_transaction.html)下提交可能返回 `SQLITE_BUSY`，本例显式回滚仍活动的事务。重新打开确认旧错仍在，释放冲突后整笔重试。 |
| 新批次尾行无 ID | 拒绝生成新商品号，先前行的改名和索引更新一起回滚。修正后按原 ID 重放。 |

### 实测输出

2026-12-15，macOS 26.5 ARM64，Python 3.13.7，SQLite [3.50.4](https://www.sqlite.org/releaselog/3_50_4.html)。在仓库根运行，要求 Python 3.11+ 的 [sqlite3 错误属性](https://docs.python.org/3.13/library/sqlite3.html#sqlite3.Error.sqlite_errorname)和 FTS5。脚本只使用临时文件，显式使用 `journal_mode=DELETE` 和零等待连接来重现竞争。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_import.py
```

```text
PASS REPLACE OFF: charger=[101, 102] with 101='compact adapter', plain check OK, rank=1 SQLITE_CORRUPT_VTAB
PASS switch only: adapter=[], lamp=[101], stale charger still matches 101
PASS busy repair: BEGIN and COMMIT each hit SQLITE_BUSY, rolled back, mismatch confirmed after reopen
PASS retry: charger=[102], lamp=[101], adapter=[], source unchanged, rank=1 OK
PASS clean UPSERT: invalid second row rolled back, batch replay wrote 0, charger=[102], adapter=[101]
PASS literal substring: 充电器 in 轻便充电器 -> instr=[103], default FTS5 phrase=[]
PASS REPLACE ON control: charger=[102], adapter=[101], rank=1 OK
```

[验证脚本](verify_import.py)分别创建失配库、正常导入库和递归触发器对照库。失配库先改成 `compact adapter`，再改成 `bright lamp`，正常库只改到 `compact adapter`。控制商品 102 始终保留。对照 [SQLite 同版外部内容测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/ext/fts5/test/fts5content.test)。未模拟进程崩溃、磁盘故障、跨设备写入或大表重建成本。

<a id="source-revision"></a>

## 旧批次迟到，商品重新显示旧标题或被删除后又搜到了

**解决什么业务问题？** 当主表和搜索结果一起变旧，FTS5 的 `rank=1` 检查可以通过。此时重建仍然读旧主表。要阻止旧改名覆盖新标题，也要区分过期消息与来源真正恢复商品的操作。

**建议怎么使用？** 商品 ID 稳定、每个 ID 的来源版本可比较、每条事件都提供完整目标状态时，在批量导入前比较版本。原[有序导入](#fts-import-repair)足以处理按序输入，成本更低。如果来源只有增量补丁、复用商品号、版本重置，或多个渠道各自编号，先在来源侧解决顺序和身份，不能按到达时间或文件名推测。

### 接入和切换

1. 停止旧写入，保存可恢复副本。在同一份可信快照中取得所有在用商品的 ID、完整标题和版本，以及可能收到旧事件的已删除 ID 和删除版本。核实并按需修复主表和[外部内容索引](index.sql)。未收到过删除信息的 ID 无法从当前主表反推出历史。
2. 用 `sqlite3.connect(path, isolation_level=None)` 打开空闲连接。在已有表上一次性执行 [initialize_versions](versioned_titles.py)，由它核对所有在用行、检查索引，并在同一事务建立[版本表](versions.sql)。已有记录只凭本地标题就从版本 1 起算是不安全的。已删除行必须来自可信清单。切换期间保留后续输入，从快照对应的位置接续。
3. 所有增量写入改走同一入口。参数为 `(商品 ID, 来源版本, 动作, 标题)`。前两项均为正的有符号 64 位整数。`PUT` 需要完整非空标题，`DELETE` 必须显式传 `None`。每个商品保留一行当前版本，包括已删除商品。版本可跳号，不能因删除就丢掉记录。
4. 下面例子要求主表和索引已有 101、102 两条对应商品，103 曾被删除。版本表尚未创建，`db` 是上述连接。在示例目录导入模块。

```python
from product_titles import search_titles
from versioned_titles import initialize_versions, import_versioned_titles

initialize_versions(db, [
    (101, 1, "PUT", "USB charger"),
    (102, 1, "PUT", "desk charger"),
    (103, 7, "DELETE", None),
])
assert import_versioned_titles(db, [(101, 5, "PUT", "bright lamp")]) == {101: "APPLIED"}
assert import_versioned_titles(db, [(101, 3, "PUT", "compact adapter")]) == {101: "STALE"}
assert search_titles(db, "lamp") == [(101, "bright lamp")]
assert search_titles(db, "charger") == [(102, "desk charger")]
```

### 导入、竞争与恢复

- 先检查整批输入，同一商品同一版本的标题不同、或同版删除和改名并存，都拒绝。哪怕批里还有更高版本，也不忽略这些矛盾。内存和持锁时间随批量增长，示例面向可控的小批次。
- 复用 [write_batch 与 UPSERT](product_titles.py)，拿到 `BEGIN IMMEDIATE` 的写权限后才读取当前版本。先核对涉及的主表行与版本表，再检查输入中有无与当前版本冲突的记录。发现绕过入口的可见差异就暂停导入，回到来源核对。无法发现没有留下可见差异的历史改写。
- 每个 ID 只应用完整状态中最高的一版。版本更高返回 `APPLIED`，同标题也推进版本，防止中间版本后来改回去。显式删除同时移除主表行和索引词，记录删除版本。最高版和当前版相同且内容相同返回 `REPLAY`，更低返回 `STALE`。两者都不写入。只留当前版本，无法审计跨批次的全部旧版异文，不能据此执行每一版的业务副作用。
- 冲突或基线不符时保留输入，核对源数据，修正后整批再导。写竞争或提交繁忙时，本例回滚自己仍持有的事务。释放冲突后有界重试，重新比较版本。提交结果未知时用新连接核对版本和标题，再重放原批。不要无条件降低版本。旧读事务可能仍然看到旧的主表和词项，结束后重新读取。
- 复用 `search_titles` 查询，不需要修改搜索端。排查时同时看 `SELECT product_id, revision, title FROM product_title_versions ORDER BY product_id`、主表与真实 `MATCH` 结果。版本表只保存最新接受状态，来源缺失历史或已有删除版本丢失时，先拿到可靠基线再恢复。

### 运行和实测范围

Python 3.11+，需要 SQLite FTS5 与 UPSERT。仓库根执行[验证脚本](verify_versions.py)。使用独立临时文件库，退出码应为 0。是否运行最后一条 WAL 检查看输出。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_versions.py
```

2026-12-15，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。最终脚本两次通过下方前 7 个 PASS，输出 `SKIP WAL`。SQLite 官方说明了[多连接 WAL 重置问题](https://www.sqlite.org/wal.html#the_wal_reset_bug)。一次成功读写不能证明不受该问题影响。脚本仅对 3.51.3 及以上和官方列出的 3.44.6、3.50.7 补丁版运行 WAL 竞争项。

同日同机用 [verify_macos.sh](verify_macos.sh) 复跑两次。需要动态链接 SQLite 的 Python、已装的 C 编译器、curl 和下载网络。脚本校验 [3.51.3 官方源码摘要](https://www.sqlite.org/releaselog/3_51_3.html)，临时编译，只有测试进程加载该库。若 Python 仍使用其他库则停止，不会把旧版结果标为 3.51.3。

```sh
sh labs/sqlite-fts5-product-index/verify_macos.sh
```

```text
sqlite3.c SHA3-256 OK
SQLite 3.51.3
PASS control: late unversioned import reverted 101, rank=1 passed, rebuild kept adapter
PASS cutover: missing active row, ambiguous baseline, stale FTS and bypass write refused
PASS v5 then unchanged v8: v7 stale, v8 replay, zero writes, lamp=[101], charger=[102]
PASS conflicts: same batch and current revision refused, 102 rollback, cable=[], rank=1 OK
PASS rebuild + reopen: deleted 101, 103 and 104 stayed absent, charger=[102]
PASS explicit v10 PUT: camera=[101], lamp=[], adapter=[], rank=1 OK
PASS busy COMMIT: delete and insert rolled back together, retry camera=[105], charger=[102]
PASS WAL: v3 busy then stale, old snapshot v1, next read v5 with lamp=[101]
```

| 对照 | 核对结果 |
| --- | --- |
| 迟到批次写回旧标题 | 有序接口收到乱序输入，主表变旧且索引检查通过。重建仍能搜到 adapter。 |
| 切换与改名 | 缺在用行、含多个起始版本、索引残留或绕过版本入口导致的标题不符被拒绝。101 在 v5 改成 lamp，v8 同名推进，迟到 v7 不覆盖。 |
| 版本冲突与删除 | 101 同版冲突使先改的 102 也回滚。101 在 v9 删除，103 在基线即删除，104 首次收到删除。重建、重开、重发旧版后三者仍查不到，101 收到 v10 才恢复。 |
| 提交繁忙 | 独立文件库中读者占用回滚日志模式的快照，写入提交失败。重开确认 101 的删除与 105 的新增均未生效，重试后一起生效。 |
| WAL 写竞争 | 一个写者在提交前停住，另一个写者收到 SQLITE_BUSY。高版本提交后低版本重试被拒，原读快照仍见 v1，下一读事务见 v5。 |

只在一个本地文件、合成数据上核对。未验证来源版本是否完整、跨机同步、掉电、WAL 检查点压力、在线迁移、大表性能或多源冲突仲裁。

[SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [快照隔离](https://www.sqlite.org/isolation.html) · [UPSERT](https://www.sqlite.org/lang_upsert.html) · [FTS5 外部内容](https://www.sqlite.org/fts5.html#external_content_tables) · [SQLite 3.50.4 上游示例](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/ext/fts5/test/fts5content.test) · [场景选型](../../docs/scenarios/product-title-search.md#source-revision)
