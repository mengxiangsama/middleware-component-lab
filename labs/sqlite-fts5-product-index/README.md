# SQLite FTS5 为已有商品表维护全文索引

列表翻页时导出仍是旧标题，见[独立连接导出](#fresh-export)。本机商品工具已有一张 SQLite 商品表，运营需要按标题关键词搜索。FTS5 的外部内容表可以索引既有商品记录，继续用原表作为内容来源。新增搜索功能时先补齐历史索引，再用 SQLite 触发器随原表事务更新索引。批量导入请先看[替换写的误命中与修复](#fts-import-repair)，再按[商品标题搜索场景](../../docs/scenarios/product-title-search.md)选择全文或子串查询。旧批次可能晚到时，先看[按来源版本导入](#source-revision)。已有单源版本表时，先[核对当前快照并补装触发器](#version-guards)。多家供应商各自编号时，见[指定供稿方与切换](#supplier-authority)。[FTS5 外部内容表](https://sqlite.org/fts5.html#external_content_tables)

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
2. 用 `sqlite3.connect(path, isolation_level=None)` 打开空闲连接。在初次切换时执行 [initialize_versions](versioned_titles.py)，由它核对所有在用行、检查索引，并在同一事务建立[版本表](versions.sql)。已有记录只凭本地标题就从版本 1 起算是不安全的。已删除行必须来自可信清单。切换期间保留后续输入，从快照对应的位置接续。
3. 旧版本库升级先按[当前快照补装检查](#version-guards)。所有增量写入改走同一入口。参数为 `(商品 ID, 来源版本, 动作, 标题)`。前两项均为正的有符号 64 位整数。`PUT` 需要完整非空标题，`DELETE` 必须显式传 `None`。每个商品保留一行当前版本，包括已删除商品。版本可跳号，不能因删除就丢掉记录。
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

2026-12-15，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。当时的脚本两次通过下方前 7 个 PASS，输出 `SKIP WAL`。SQLite 官方说明了[多连接 WAL 重置问题](https://www.sqlite.org/wal.html#the_wal_reset_bug)。一次成功读写不能证明不受该问题影响。脚本仅对 3.51.3 及以上和官方列出的 3.44.6、3.50.7 补丁版运行 WAL 竞争项。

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
| 切换与改名 | 缺在用行、含多个起始版本或索引残留会拒绝切换。旧脚本的 `bypass write refused` 实际在写错后的版本重放才拒绝。现在的[切换测试](#version-guards)另验写入当场被拦截。101 在 v5 改成 lamp，v8 同名推进，迟到 v7 不覆盖。 |
| 版本冲突与删除 | 101 同版冲突使先改的 102 也回滚。101 在 v9 删除，103 在基线即删除，104 首次收到删除。重建、重开、重发旧版后三者仍查不到，101 收到 v10 才恢复。 |
| 提交繁忙 | 独立文件库中读者占用回滚日志模式的快照，写入提交失败。重开确认 101 的删除与 105 的新增均未生效，重试后一起生效。 |
| WAL 写竞争 | 一个写者在提交前停住，另一个写者收到 SQLITE_BUSY。高版本提交后低版本重试被拒，原读快照仍见 v1，下一读事务见 v5。 |

本节单源实验使用本地文件与合成数据，未验证来源版本是否完整、跨机同步、掉电、WAL 检查点压力、在线迁移或大表性能。多源交接另见[下一节](#supplier-authority)。

[SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [快照隔离](https://www.sqlite.org/isolation.html) · [UPSERT](https://www.sqlite.org/lang_upsert.html) · [FTS5 外部内容](https://www.sqlite.org/fts5.html#external_content_tables) · [SQLite 3.50.4 上游示例](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/ext/fts5/test/fts5content.test) · [场景选型](../../docs/scenarios/product-title-search.md#source-revision)

<a id="version-guards"></a>

## 版本表里明明是新标题，旧工具为什么还能改回去？

**解决什么业务问题？** 101 的第 5 版是 `bright lamp`，103 的第 7 版已删除。未升级的导入程序只写 `products`，可以把 101 改回 `compact adapter`，还把 103 当成新品插入。索引跟着主表一起改错，`rank=1` 仍通过。下一批正确的版本事件才报 `BaselineMismatch`，搜索早已显示错误结果。

**建议怎么使用？** 采用上节单源方案时，先停旧任务，核实来源，再让同一份 SQLite 文件检查每次商品变更。当前[普通导入](product_titles.py)取得写锁后发现版本表，直接拒绝整批。旧程序不认识这个检查，因此还要装[三个持久触发器](versioned_titles.py)。事件本身迟到仍由版本比较处理。多供应商各自编号时用[供稿归属](#supplier-authority)，不要在同一库叠加两种导入。

### 首次切换和已有版本库升级

1. 维护窗口停写，保留原库副本和待处理输入。按[上节接入示例](#source-revision)准备与当前切换点对应的完整可信快照，包含已删 ID 的最后版本。要求示例表结构、默认启用触发器、无临时同名表，使用独立空闲连接和默认元组行。只适用于可全量核对的小目录。
2. 首次和升级都执行 `initialize_versions(db, snapshot)`。它在一个 `BEGIN IMMEDIATE` 事务里核对在用商品和外部索引。新库创建版本表，旧库逐行核对全部 ID、版本和标题，包括删除记录。**已运行的旧库必须提供当前基线**，不能再交最初那份清单。旧库不会被参数覆盖。三个触发器逐条安装，提交后才放开业务写入。重复交相同基线不会重复安装。缺触发器的旧库调用新版增量入口会暂停，先完成升级。
3. 统一走 `import_versioned_titles`，先更新版本表，再改商品和 FTS5。新增和更新后，商品 ID 对应的有效标题必须逐字相同，不能改主键。删除后必须已有该商品的空标题删除记录。触发器用 `RAISE(ABORT, ...)` 撤销违规语句，`write_batch` 负责回滚本批前面已成功的语句。外部程序也要自行回滚整批。它若提交早先的语句，不能靠 ABORT 自动撤销。
4. 在同一读事务核对下列差异，预期零行。另查真实搜索结果并在空闲写连接运行 [CHECK](product_titles.py)。这只能说明本地数据一致。来源漏发删除、版本本身错误，还要对照独立快照。

```sql
SELECT p.id FROM products p
LEFT JOIN product_title_versions v ON v.product_id = p.id
WHERE v.title IS NOT p.title
UNION ALL
SELECT v.product_id FROM product_title_versions v
LEFT JOIN products p ON p.id = v.product_id
WHERE v.title IS NOT NULL AND p.id IS NULL;
```

本次在 3.50.4 执行上面的核对 SQL，正确导入时返回零行。分别给 101 写错标题、漏掉在用 102、插回已删除的 103、增加未登记的 104，查到四个对应 ID，此时索引检查仍通过。

- 旧程序先提交时，重试切换仍要重读快照。读者挡住切换提交时，先确认事务已回滚，等冲突解除后有界重试。提交结果不明时，保持停写，用新连接和同一份确认过的快照再核对。
- 发现主表错、版本不符、同名触发器被替换时暂停并保留现场。核对权威清单后修复或从可信副本恢复，再检查索引并重试。只重建索引会保留错误标题。触发器定义按保存的 SQL 全文比对，手工改写即使等价也需人工核对。
- 这项检查只约束商品行与版本表的关系。没有校验来源身份。能关闭触发器、修改版本表、改表结构或直接写索引的程序仍可造成损坏。应限制库文件写入者。多源库、在线迁移、掉电和大表耗时不在本次验证范围。

### 命令和结果

Python 3.11+ 标准库、SQLite FTS5、可写临时目录。仓库根运行[切换断言](verify_cutover.py)，需正常开启 Python 断言。Mac 上可另按[固定版本脚本](verify_macos.sh)的编译前提复跑。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_cutover.py
python3 -B labs/sqlite-fts5-product-index/verify_versions.py
```

2026-12-19，北京时间，macOS 26.5 arm64、Python 3.13.7，SQLite 3.50.4 和核对源码摘要后临时编译的 3.51.3 各运行两次。切换测试用回滚日志模式的临时文件库，合成商品。两版均有下列输出。

```text
PASS unguarded: rank=1 OK after rebuild, adapter=[101], camera=[103], upgrade refused
PASS verified repair + reopen: lamp=[101], camera=[], guards=3
PASS upgrade: missing or older tombstone refused, busy COMMIT guards=0, retry twice guards=3
PASS changed trigger: upgrade and import refused
PASS legacy first: busy, old snapshot refused, confirmed v2 adapter=[101]
PASS open writer: plain import refused, 8 old SQL writes aborted, lamp=[101], camera=[]
PASS batch rollback: charger=[102], delete v6 replay, explicit v7 restores camera=[101]
```

另在 3.50.4 用独立 Python 进程加载[切换前的原版模块](https://github.com/mengxiangsama/middleware-component-lab/blob/6a508da81006ff5ff46d7d696a100dd7551faa44/labs/sqlite-fts5-product-index/product_titles.py)，保持同一条连接跨过切换。新版提交 101 的 v5 后，旧进程分别调用 `import_titles` 改回 101、插回 103，两次都报 `SQLITE_CONSTRAINT_TRIGGER`，事务已退出。重开后 `lamp=[101]`、`charger=[102]`、`adapter=[]`、`camera=[]`。脚本内用两条连接直接复用旧 UPSERT，同时覆盖替换导入、未知商品、直接改标题、改行号和删除，共八次拒绝，无需检出历史文件。

原单源、多源测试均通过。3.50.4 按原脚本跳过 WAL。3.51.3 另跑通 WAL 竞争与固定导出。直接修改版本表的对照中，改写成功，下一次重放才拒绝。下方多源方案没有安装单源触发器。

[触发器与 RAISE](https://www.sqlite.org/lang_createtrigger.html) · [ABORT 的范围](https://www.sqlite.org/lang_conflict.html) · [事务和提交繁忙](https://www.sqlite.org/lang_transaction.html) · [SQLite 3.50.4 触发器示例](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/trigger1.test) · [返回场景](../../docs/scenarios/product-title-search.md#version-guards)

<a id="supplier-authority"></a>

## 两个供应商各自给标题编号，换供稿方时用哪一版？

**解决什么业务问题？** 商品 101 原来用甲的第 900 版 `USB charger`，运营已经选定乙的第 1 版 `compact adapter`。把两家的文件当作同一来源时，第 1 版会被当成旧数据。此时主表与索引仍然一致，重建也改不了供稿归属。

**建议怎么使用？** 在能为每个商品明确指定一家供稿方的本地目录中，按商品和供应商分别保存最新完整状态。只有当前供稿方影响搜索，候选内容留待审核。确认交接后，即使乙的编号更小也可以生效。代价是要维护来源映射、候选状态和审批。上游已为每件商品统一编号时，仍用[单源版本导入](#source-revision)。没有可信归属或统一顺序时无法判断全局新旧，应暂停争议商品的自动覆盖。

### 接入与最小示例

1. 先把不同供应商的商品映射到同一稳定商品 ID。由接入端从已核验的渠道绑定供应商 ID，不能直接信任报文自报的身份。要求每家对同一商品的版本严格递增，传完整标题或显式删除。商品、供应商和版本均用正整数。编号重置、局部补丁和自动合并不在此方案内。
2. 在维护窗口停掉所有旧写入者。准备 `products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)`、[索引及触发器](index.sql)，补齐存量索引。在可信基线上一次性导入各家状态（含历史删除）和每个商品的唯一当前供稿方。[初始化](supplier_titles.py)在事务中建[两张表](supplier_titles.sql)，比对当前供稿与主表并做外部内容检查。来源是否漏报须另行核实。已有单源版本表时，先在独立副本上据可信来源准备新基线，核对后再切换。示例不做原地迁移。
3. 每个连接使用 `isolation_level=None`、元组结果，并在事务外启用外键。代码假设已准备好仅含 101 和 102 的在售表及索引，`db` 为空闲连接，当前模块可从实验目录导入。供应商 10 为甲，20 为乙。

```python
from product_titles import search_titles
from supplier_titles import initialize_suppliers, import_supplier, preview, transfer

db.execute("PRAGMA foreign_keys=ON")
initialize_suppliers(db, [
    (101, 10, 900, "PUT", "USB charger"),
    (101, 20,   1, "PUT", "compact adapter"),
    (102, 10,   2, "PUT", "desk charger"),
], [(101, 10), (102, 10)])

review = preview(db, 101, 20)
# 示例假定业务方已批准该份 review。真实服务应从受控存储取回原审批内容。
generation = transfer(db, review)
result = import_supplier(db, 10, [(101, 901, "PUT", "bright lamp")])
assert generation == 2 and result == {101: "CANDIDATE"}
assert search_titles(db, "adapter") == [(101, "compact adapter")]
assert search_titles(db, "charger") == [(102, "desk charger")]
assert search_titles(db, "lamp") == []
```

4. 导入任务给 [import_supplier](supplier_titles.py) 传入**同一来源**的一批完整状态。复用[批内校验](versioned_titles.py)和[写事务与搜索](product_titles.py)。每个商品取这一来源批内最高版，低版返回 `STALE`，同版同文返回 `REPLAY`。当前供稿方的新版本返回 `OWNER`，同时更新主表和触发器维护的索引。其他来源返回 `CANDIDATE`，只更新候选。没有登记的组合、同批或与当前版本同号异文、主表与供稿不符均拒绝整批。只留各家最新状态，无法比对所有历史异文。
5. 切换时把 [preview](supplier_titles.py) 返回的商品、当前归属代次、双方 ID、版本和标题作为一份审核记录。业务服务核实权限并保留原记录。通过后交给 `transfer`，在 `BEGIN IMMEDIATE` 内重读核对，再一起切换归属和搜索标题。即使新旧标题一样，代次也要增加。示例没有实现审批系统。

### 故障处理与验收

| 现象 | 处理 |
| --- | --- |
| 当前供稿方删除 | 保留归属和删除版本，撤掉主表标题和搜索词，不自动采用候选。当前供稿方更高版本明确恢复，或另行批准交接给有效候选，才能重新展示。此处只管理搜索目录，不改变订单和库存 |
| 两方任一版本变化、候选已删或切走再切回 | 拒绝旧审核记录。核对当前状态，确实还要切换时重新审批。不要在重试时悄悄重新生成审核记录 |
| 写入或提交报 `SQLITE_BUSY` | 结束冲突事务。确认当前操作已回滚后，原批次或原审核记录做有界重试，由入口重新比较 |
| 提交结果未知、重复请求 | 新连接核对归属、代次、来源行与实际搜索。重复切换会被拒绝，不会再推进代次。没有任务回执，不能仅凭现状判断具体由谁操作 |
| 旧路径或绕过入口的 SQL | 已启用多源归属的库拒绝本版普通和单源入口。旧多源库先[离线升级并拦截旧写入](#supplier-guards)，限制文件写权限。出现差异时暂停写入，核对来源后恢复主表，再核对 FTS5 |

在同一个读快照核对归属和实际标题，再核对关键词的命中 ID。完整性检查在空闲写连接执行。只检查词项不能证明供稿选择正确。

```sql
BEGIN;
SELECT o.product_id, o.generation, o.supplier, s.revision, s.title, p.title
FROM title_owners o JOIN supplier_titles s USING(product_id, supplier)
LEFT JOIN products p ON p.id = o.product_id ORDER BY o.product_id;
SELECT rowid, title FROM product_search WHERE product_search MATCH 'adapter';
COMMIT;
INSERT INTO product_search(product_search, rank) VALUES('integrity-check', 1);
```

从仓库根运行。第一条要求 Python 3.11+ 和启用 FTS5 的 SQLite。第二条是 [Mac 固定版本复跑](verify_macos.sh)，需已有 C 编译器、curl、能动态加载 SQLite 的 Python。脚本核对源码摘要，只在临时目录编译并加载。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_suppliers.py
sh labs/sqlite-fts5-product-index/verify_macos.sh
```

2026-12-16，macOS 26.5 arm64、CPython 3.13.7。SQLite 3.50.4 与临时编译的 3.51.3 各跑两次，均得到以下[多源业务断言](verify_suppliers.py)输出。供稿切换使用独立文件库、回滚日志模式、多个连接顺序交错，提交繁忙由未结束的读事务触发。原单源 WAL 测试在 3.51.3 另行通过。

```text
PASS control: comparing B v1 to A v900 dropped the approved adapter, FTS integrity still OK
PASS mode: plain and single-source imports refused, both initialization orders fenced
PASS baseline: missing owner, wrong title, unknown supplier and bypass refused; batch rolled back
PASS handover: B v1 beat A v900 by approval, old A-B-A review refused, A v901 stayed hidden
PASS delete: no fallback after rebuild and reopen; explicit B v3 restored 101, deleted A refused
PASS review: either revision changed => reject; same-title switch advanced generation, lamp=[101]
PASS busy COMMIT: owner, generation and index rolled back; retry adapter=[101], charger=[102]
```

合成商品和审核记录，未接生产写入、真实鉴权、自动选源、跨设备复制或供稿源重新编号。未验证多源 WAL 竞争与在线迁移。官方说明与示例见 [事务与提交繁忙](https://www.sqlite.org/lang_transaction.html) · [外键](https://www.sqlite.org/foreignkeys.html) · [UPSERT](https://www.sqlite.org/lang_upsert.html) · [FTS5 外部内容与完整性检查](https://www.sqlite.org/fts5.html) · [3.51.3 外部表测试](https://github.com/sqlite/sqlite/blob/version-3.51.3/ext/fts5/test/fts5content.test) · [锁竞争测试](https://github.com/sqlite/sqlite/blob/version-3.51.3/test/lock.test) · [3.51.3 发行说明与源码摘要](https://www.sqlite.org/releaselog/3_51_3.html) · [Python 事务控制](https://docs.python.org/3.13/library/sqlite3.html)。返回[商品标题搜索](../../docs/scenarios/product-title-search.md#supplier-authority)。

<a id="supplier-guards"></a>

## 切换了供稿方，旧导入任务却把搜索标题改回去了

**解决什么业务问题？** 商品 101 已从甲交给乙，搜索应命中乙的 `compact adapter`。旧连接仍能直接把 `products` 改成甲的 `USB charger`。索引跟着改，连 `rank=1` 校验也能通过。这个检查只比对主表和索引，无法证明标题来自获批的供稿方。

**建议怎么使用？** 先停用旧任务并限制目录文件的写权限。若多源目录还有漏掉的旧客户端，在同一个 SQLite 文件中安装持久触发器，拒绝与当前供稿不一致的商品变更。多家正常投稿仍走[审核和供稿切换](#supplier-authority)。只有一套全局版本时用[单源保护](#version-guards)。若主表本来就对、只有索引错，先按[外部内容核对与重建](#fts-import-repair)处理。

### 接入与恢复

1. 限上节的 [products 和索引结构](index.sql)及[多源表](supplier_titles.sql)。新库在 `initialize_suppliers` 事务内自动安装。旧多源库先停写，备份并在副本上核实表结构、原有 FTS5 触发器及独立的供稿和审批导出。需要所有已登记来源的最新完整状态，含未采用的候选和删除版本，还需要每件商品的当前供稿方及审批代次。不能从待修库反推可信输入，不能在旧库重跑初始化把代次归一。
2. 维护入口调用 [upgrade_suppliers](supplier_titles.py)。下例对应[测试](verify_supplier_guards.py)中已经切到乙的旧文件，`db` 是空闲的 `sqlite3` 连接，`isolation_level=None`。示例只展示导出格式。实际接入应使用同一截止点的可信数据。

```python
from supplier_titles import upgrade_suppliers

db.execute("PRAGMA foreign_keys=ON")
snapshot = [
    (101, 10, 900, "PUT", "USB charger"), (101, 20, 1, "PUT", "compact adapter"),
    (102, 10, 2, "PUT", "desk charger"),
    (103, 20, 4, "DELETE", None), (103, 10, 99, "PUT", "unused camera"),
]
upgrade_suppliers(db, snapshot, [(101, 20, 2), (102, 10, 1), (103, 20, 1)])
```

3. 在 `BEGIN IMMEDIATE` 内比对全部来源、归属、外键、可见行与外部内容索引，随后补装缺失的保护。重复执行相同核对不会增加规则或推进代次。同名定义改变时停止，导入和交接也会检查定义。若缺快照、代次不符或主表已错，保持停写，按可信导出和备份恢复，在副本上重新对账。仅索引错时才能直接用 [rebuild_index](product_titles.py) 后重试。提交遇到 `SQLITE_BUSY` 时写入封装回滚，等读事务释放后有限重试。提交结果未知先重开核查。
4. 线上写入端只给 [import_supplier 和 transfer](supplier_titles.py) 传入已鉴权的供稿或审批。它们持写锁先更新来源或归属，再按商品是否存在选择更新或插入。旧程序往已有 ID 插入时提前拒绝，含同值替换和 UPSERT，防止替换隐式删除旧行。插入完成后按实际 ID 核对，未指定 ID 时不能依赖插入前的行号。更新禁止换 ID，标题按二进制比较。删除要求当前供稿有明确删除状态。候选不能代替已删除的供稿。合法的同值更新仍可通过。
5. 旧连接收到 `SQLITE_CONSTRAINT_TRIGGER` 应撤销整批，隔离旧任务并追查来源。`RAISE(ABORT)` 只撤销当前语句，测试也核实了显式事务仍打开。不能靠重试旧 SQL 或关闭递归触发器解决。外部审批、供应商鉴权、直接改供稿表或索引、禁用触发器、改结构和文件写权限需要另行控制。

### 复现与核对

在仓库根目录运行，使用支持 FTS5 的 Python 3.11+ 自带 sqlite3，无需外部服务。先核对[交接与删除回归](verify_suppliers.py)，再运行[旧写入与升级测试](verify_supplier_guards.py)。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_suppliers.py
python3 -B labs/sqlite-fts5-product-index/verify_supplier_guards.py
```

旧库反例中 `adapter` 为空。恢复后对照上节查询，应看到 101 归 20、代次 2、版本 1，`adapter=[101]`、`charger=[102]`。测试核对每次拒绝后的供稿、归属、主表、六组搜索和外部内容完整性。乙第 2 版删除后 101 消失，第 3 版明确恢复后只有 101 命中 `speaker`。

2026-12-23，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4，临时文件、DELETE 日志模式。两次运行得到相同结果。

```text
SQLite supplier guards 3.50.4
PASS fresh: 10 legacy statements x recursive OFF/ON blocked; owner delete, restore speaker=[101]
PASS unguarded: rank=1 OK but charger=[101,102], adapter=[]; refused upgrade
PASS upgrade: verified snapshot and index; busy COMMIT 0 guards, retry 4; old connection blocked
PASS upgraded: 10 legacy statements x recursive OFF/ON blocked; owner delete, restore speaker=[101]
PASS altered trigger: transfer and upgrade refused, generation=2
```

仅用合成数据和同机独立连接，包含升级前打开的写连接。未接实际供应商，未验证在线迁移、WAL、掉电、跨机或大库性能。参阅 SQLite [触发器和 RAISE](https://www.sqlite.org/lang_createtrigger.html)、[替换和冲突处理](https://www.sqlite.org/lang_conflict.html)、[事务](https://www.sqlite.org/lang_transaction.html)及 [FTS5 外部内容检查](https://www.sqlite.org/fts5.html)。

<a id="bounded-search-export"></a>

## 商品边改名边导出时，先冻结小批结果，再慢慢传输

**解决什么问题？** 运营要导出某个关键词的全部命中。第一批传出后，商品导入会新增匹配项或改掉旧标题。每页重跑实时查询会把不同时间的命中拼成一份文件；把长读事务一直绑在下载连接上，又可能阻止 SQLite WAL 完整检查点。

**建议怎么使用？** 对本地小目录和大小有上限的导出，在独立空闲连接用一次 FTS5 查询读齐商品 ID 与显示标题，不只冻结 ID。用 `LIMIT 上限+1` 判定是否超额，超额不发出第一批，让用户缩小范围。拿到完整结果、语句结束并释放连接后，才分页写文件或发送响应。生产还应约束单条标题长度、并发导出和总内存；这里的行数上限本身不保证字节上限。

- 实时翻页仍适合用户可接受变化的浏览结果，不承诺是一份固定报表。
- 小批固定集合的写出不占读事务；重新发起是新快照。要断线续传原文件，需要另存同一份导出产物与回执，示例未实现。
- 超限的大报表要单独设计版本快照或离线归档，不应加大上限后在在线库长期阻塞检查点。

Python 3.11+ 标准库 sqlite3、启用 FTS5 的 SQLite 和可写临时目录；从仓库根运行：

```sh
python3 -B labs/sqlite-fts5-product-index/verify_export.py
```

**2026-12-17 实测**：托管 Linux x86_64、Python 3.12.16、SQLite 3.55.0/FTS5/WAL，两个运行均通过，另复跑原基本索引示例。词 cable 原始 101/102/103，同期写入后新请求 100/101/103/104，改名的 102 可搜 lamp。实时按 ID 续页拼成 101/103/104；固定导出在改名后仍按原完整 ID 与标题输出。上限 2 拒绝三条，全无匹配返回空。故意保持旧读事务时 PASSIVE 返回 `(0,4,0)`，TRUNCATE 忙；退出旧读事务后 WAL 实测为 0 字节，固定结果仍可继续发送。帧数随环境不同；不要把主动 TRUNCATE 放在每个读请求，也不要手动删除 WAL。

[取数接口](search_export.py) · [完整断言](verify_export.py) · [SQLite WAL](https://sqlite.org/wal.html) · [SQLite FTS5](https://sqlite.org/fts5.html) · [SQLite WAL 上游测试](https://github.com/sqlite/sqlite/blob/master/test/wal.test)。未验证大表性能、HTTP/CSV 写出、持久导出回执、跨机复制或真实运营端。

<a id="literal-export"></a>

## 搜索框要求保留加号，导出为什么多了 C# 教材？

**解决什么业务问题？** 商品页按连续字符搜 `C++`，运营导出却用了 FTS5 短语。默认 unicode61 会把这里的加号、井号当作分隔符，且折叠大小写。即使索引完整、输入加了双引号，导出仍可能多行。反过来，搜「充电器」时，短语也可能漏掉「轻便充电器」。先对齐[商品标题搜索](../../docs/scenarios/product-title-search.md#literal-export)口径。

**建议怎么使用？** 本地小目录要保留标点和大小写时，从同一个请求传递查询文本和严格布尔开关。列表调用 [search_titles](product_titles.py)，导出接口在发送第一行之前用独立空闲连接调用 [capture_titles](search_export.py)。沿用 [商品表和索引](index.sql)，无需改表或重建。这里的连续字符匹配会扫描主表，不等于整字段相等。按词找资料则两端均保留默认短语模式。

```python
from product_titles import search_titles
from search_export import capture_titles

term, literal = "C++", True
visible = search_titles(db, term, substring=literal)
batch = capture_titles(export_db, term, 2, substring=literal)
```

两个查询各读自己的快照。若要复现页面当时的结果，需在展示时保留那份结果。字面模式用绑定参数的 `instr` 先筛选再取上限加一行，空格保留，百分号、下划线没有通配含义。上限 1 至 10000，超额抛出 `ExportTooLarge`，缩小范围后整次重查。只读重试不会写商品，改名提交后重查可能命中其他商品，不能拼接两份。下载失败复用内存中的同一份，进程退出后恢复原文件、大表性能和网络传输均未验证。

从仓库根运行 [验证脚本](verify_literal_export.py)。需要 Python 3.11+、启用 FTS5 的 SQLite 和可写临时目录。第二条可选命令在 Mac 上需要编译器、curl 和可动态加载临时 SQLite 的 Python，脚本校验源码后编译并复跑[原导出回归](verify_export.py)。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_literal_export.py
sh labs/sqlite-fts5-product-index/verify_macos.sh
```

2026-12-24 在 macOS 26.5 arm64、Python 3.13.7 实测。SQLite 3.50.4 两次及优化模式输出一致。3.51.3 复验得到相同 ID，另通过原 WAL 导出测试。六行初始数据中，4 和 5 才包含大写 C 和两个加号。改名后 1 加入，4 退出，原批次标题保持不变。

```text
C++ phrase [1, 2, 3, 4, 5] literal [4, 5] 充电器 phrase [] literal [6]
cap=1 rejected, retry [4, 5] after rename [1, 5]
SQLite 3.50.4 temporary database removed
```

官方参考　[FTS5](https://www.sqlite.org/fts5.html) · [分词测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/ext/fts5/test/fts5tokenizer.test) · [instr](https://www.sqlite.org/lang_corefunc.html) · [函数实现](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/src/func.c)

<a id="fresh-export"></a>

## 列表还没读完，如何导出已提交的商品改名？

**建议** 在[商品搜索](../../docs/scenarios/product-title-search.md#fresh-export)的导出处理器调用 [capture_from_file](search_export.py)。传服务配置中的可信本地数据库路径。示例使用已有 products 表和 [FTS5 触发器](index.sql)，需要启用 FTS5 的 Python sqlite3、可正常读取 WAL 的文件环境。无需额外包。

```python
from search_export import capture_from_file

rows = capture_from_file(catalog_path, "cable", 1000)
# 返回后连接已关闭，再写响应。字面子串查询传 substring=True。
```

每次调用都以 mode=ro 打开新连接，用一个 SELECT 读取该语句开始时已提交的 ID 和标题。并发更新可能改变下次结果，要求重传同一份时应保留首次返回值。ExportTooLarge 时不发部分结果。遇到锁忙可限次重新读取，文件不存在或索引异常先查配置和数据。上限只管行数，另需约束标题长度和并发。此方法不适用于内存库。

在仓库根运行[多连接回归](verify_fresh_export.py)和原有两组导出测试。

```sh
python3 -B labs/sqlite-fts5-product-index/verify_fresh_export.py
python3 -B labs/sqlite-fts5-product-index/verify_export.py
python3 -B labs/sqlite-fts5-product-index/verify_literal_export.py
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。两轮新测试均得到以下输出。旧游标读完之前 TRUNCATE 检查点返回忙，之后返回 (0, 0, 0)。原有分页、超限与字面匹配回归通过。未测真实下载服务、连接池或网络盘。

```text
in_transaction=False; shared reader still sees 101/102/103
cap=3 rejected; fresh=100/101/103/104; lamp=102; listing finished; WAL cleared
uncommitted delete invisible; retry after rollback unchanged
```

[隐式读事务](https://sqlite.org/lang_transaction.html) · [只读 URI](https://sqlite.org/uri.html) · [Python 示例](https://docs.python.org/3.13/library/sqlite3.html#how-to-work-with-sqlite-uris) · [SQLite WAL 测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/wal.test)
