# SQLite FTS5 为已有商品表维护全文索引

本机商品工具已有一张 SQLite 商品表，运营需要按标题关键词搜索。FTS5 的外部内容表可以索引既有商品记录，继续用原表作为内容来源。新增搜索功能时先补齐历史索引，再用 SQLite 触发器随原表事务更新索引。批量导入请先看[替换写的误命中与修复](#fts-import-repair)，再按[商品标题搜索场景](../../docs/scenarios/product-title-search.md)选择全文或子串查询。[FTS5 外部内容表](https://sqlite.org/fts5.html#external_content_tables)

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
