# SQLite FTS5 为已有商品表维护全文索引

本机商品工具已有一张 SQLite 商品表，运营需要按标题关键词搜索。FTS5 的外部内容表可以索引既有商品记录，继续用原表作为内容来源。新增搜索功能时先补齐历史索引，再用 SQLite 触发器随原表事务更新索引。[FTS5 外部内容表](https://sqlite.org/fts5.html#external_content_tables)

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
