# 商品批量改名后，为什么搜旧词还会返回新标题？

**解决什么业务问题？** 运营把商品 101 从 `USB charger` 改成 `compact adapter`，搜 `charger` 却还能看到 101 的新标题。修复时既要去掉误命中，又要保留确实叫 `desk charger` 的 102，并且下一批导入不能再写坏索引。

**建议怎么使用？** 如果商品主表在 SQLite，先查主表、真实 `MATCH` 结果和导入 SQL。使用外部内容 FTS5 时，行号来自索引，显示的标题来自主表。确认是替换式写入漏删旧词后，先让所有导入路径按稳定商品 ID 做 UPSERT，再从核实过的主表重建索引并核对。只改以后的写法无法清理历史残留。

## 先确定搜索语义

| 业务要求 | 选择和代价 | 已验证范围 |
| --- | --- | --- |
| 本地目录按词或短语搜，商品改名与索引一起提交 | SQLite FTS5 外部内容表加触发器。查询用索引，需要维护写入路径和存量一致性 | [初始化和普通改名](../../labs/sqlite-fts5-product-index/README.md)于 2026-12-03 在 SQLite 3.50.4 实测。2026-12-15 用同版本复跑，并验证[替换误命中、纠正和恢复](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair) |
| 小目录按字面找标题里的连续字符 | 用 `instr(title, ?) > 0` 直接查主表，省去同步，代价是扫描和区分大小写。切换查询语义前要让调用方知情 | [同次对照](../../labs/sqlite-fts5-product-index/verify_import.py)中，搜「充电器」能找到「轻便充电器」。默认 FTS5 短语查询在这条样本上无命中 |
| 独立站内搜索，还要过滤类目、可售状态和价格排序 | [Meilisearch 商品列表](../../labs/meilisearch-storefront/README.md)按 SKU 异步写入，等任务成功后查。需另行处理源库同步和索引延迟 | 1.58.0 于 2026-11-24 验证筛选、排序和缺货更新。未与此 SQLite 库联调，也未验证替换导入修复 |

**先区分症状。** 旧词命中已改名的商品，要检查写入与索引一致性。只有中文片段搜不到，先比较完整标题、分词和子串语义。若错的是下架后的可售状态，另查[库存展示防乱序](stock-display-out-of-order.md)。

## 从导入到验收

1. 现有表为 `products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)`。首次接入用[建表与触发器](../../labs/sqlite-fts5-product-index/index.sql)关联主键与索引行号，回填历史行。商品导入使用 [import_titles](../../labs/sqlite-fts5-product-index/product_titles.py)，有冲突时更新主表。触发器先移除旧词再写新词，整批一起提交。每个 ID 在批内只出现一次时，紧接着重放相同批次不会再次写入。
2. 搜索框走同一模块的 `search_titles`，默认把输入作为短语。对照主表与新旧词命中的 ID，运行[带外部内容核对的检查](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)。发现不一致时暂停使用可疑结果，保留原库和导入记录，核实数据源、触发器和所有写入端。
3. 确认主表可信且修好写入后，在维护窗口调用 `rebuild_index`。提交前执行 `rank=1` 检查。遇到写入竞争或提交繁忙，先确认已退出本次事务，待冲突解除后有界重试。重新连接再查主表和新旧词，均符合预期后开放搜索。

在仓库根用 Python 3.11+ 和启用了 FTS5 的 SQLite 运行。两条命令分别用隔离的临时文件库验证[历史回填与改名回滚](../../labs/sqlite-fts5-product-index/verify.py)和[替换导入与修复](../../labs/sqlite-fts5-product-index/verify_import.py)。

```sh
python3 -B labs/sqlite-fts5-product-index/verify.py
python3 -B labs/sqlite-fts5-product-index/verify_import.py
```

[完整断言](../../labs/sqlite-fts5-product-index/verify_import.py)让 101 从 `compact adapter` 再改成 `bright lamp`，证明只改写法仍残留 `charger`。最终 `charger=[102]`、`lamp=[101]`、`adapter=[]`，主表不变。[实测输出与官方说明](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)记录 macOS ARM64、Python 3.13.7 与 SQLite 3.50.4。

本例假定商品 ID 固定、导入有序。旧批次晚到可能改回旧标题。同批多行同 ID 按输入顺序更新，导入前需自行裁决重复行。未验来源版本仲裁、WAL 模式锁竞争、大目录在线重建或中文分词质量。
