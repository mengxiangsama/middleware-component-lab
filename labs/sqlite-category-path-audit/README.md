# SQLite：发布商品类目前检查父级丢失和循环

**解决什么问题**：类目表同步后，有的父类目没导进来，有的两个类目误指对方。不能用不完整的面包屑覆盖正在使用的商品目录，也不能让查询不停向上找。

**怎么使用**：先把全量类目导入带唯一整数 ID 的暂存表，运行 [audit.sql](audit.sql) 做发布前检查。SQL 对每条类目沿父节点向上走，记录访问过的 ID，并设最大层数。只有所有类目都走到根节点才发布，否则保留原目录。需要 Python 3 和 SQLite 3.37+（示例使用 `STRICT` 表），没有额外 Python 依赖：

```bash
python3 -B labs/sqlite-category-path-audit/verify.py
```

## 接入目录同步

1. 用 `NULL` 表示根节点。上传后的批次只写独立暂存表，不直接更改已发布表。如果暂存表要先收齐坏记录以便定位，不在暂存阶段强制父类目外键，但实际使用的正式关系仍可保留约束。父节点和是否允许多根按目录业务另行校验。
2. 传入业务允许的父边数 `:max_depth`；示例把范围限制为 1–64。读取结果中的 `category_id` 和 `outcome`，用 ID 回查原导入记录。路径遍历用带分隔符的整数 ID，避免把 1 和 11 误当成同一个；业务展示用名称。
3. 在同一导入批次的稳定快照中审计并替换；可以在事务里校验、写正式表并提交，不能在校验以后让其他写者改掉这批暂存数据。如果规模较大，先压测整表开销，考虑仅审计受影响的子树或维护已有路径。

| 状态 | 含义 |
| --- | --- |
| `valid` | 走到根，返回完整 `public_path`。 |
| `orphan` | 找不到已登记的父节点。 |
| `cycle` | 重复遇到已走过的同一个 ID；自指和多个节点互指都包括。 |
| `depth_limit` | 检查预算用完但还没走到根，不等于“没问题”或“必有循环”。 |

## 核对业务结果

实际 SQLite 对 11 个合成类目发现 1 个孤儿和 4 个指向环的结果，其中包括下游节点，并把无效路径设为 NULL。减小检查深度后，返回深度受限而不误报根路径。第一次发布失败时原目录仍是“上次发布”。修复父级且深度允许后，真实写入 11 个类目，其中系列路径为“商城 / 潮玩 / 盲盒 / 系列”。

实验使用内存数据库，不测试生产商品表、并发导入、外部搜索索引更新或大型目录性能。 [SQLite WITH](https://sqlite.org/lang_with.html) · [窗口函数](https://sqlite.org/windowfunctions.html) · [内置字符串函数](https://sqlite.org/lang_corefunc.html)

<a id="staging-id"></a>

## 空编号会让缺失的父节点重新出现吗？

2026-12-20 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 内存库运行上面的命令，验证空 ID 和空批均遭拒绝。另运行[联调脚本中的 null_control](../mysql-catalog-category-approval/verify_tree.py)对比新旧表。即使有 STRICT 和 CHECK(category_id>0)，INTEGER PRIMARY KEY 仍给首行的空 ID 分配 1，让本应找不到父级 1 的球星卡误连到错误的根。采用[暂存表](staging.sql)的 STRICT, WITHOUT ROWID 后，空 ID 直接违反非空约束。仍可无损转换的文本数字要在入口另行检查。空批拒绝发布并保留旧库。审计保留原有四列，第五列 leaf_to_root_ids 只为有效路径返回带分隔符的叶到根编号链。见[真实联调](../mysql-catalog-category-approval/README.md#ancestor-release)与[业务选型](../../docs/scenarios/catalog-category-approval.md#ancestor-release)。
