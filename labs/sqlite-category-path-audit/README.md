# SQLite：发布商品类目前检查父级丢失和循环

**解决什么问题**：类目表同步后，有的父类目没导进来，有的两个类目误指对方。不能用不完整的面包屑覆盖正在使用的商品目录，也不能让查询不停向上找。

**怎么使用**：先把全量类目导入带唯一整数 ID 的暂存表，运行 [audit.sql](audit.sql) 做发布前检查。SQL 对每条类目沿父节点向上走，记录访问过的 ID，并设最大层数。有无效路径就保留原目录。全部有效仍可能漏掉整片叶子，涉及真实替换或商品迁移时，还要[核对完整目录和在用商品](#category-retirement)。需要 Python 3 和 SQLite 3.37+（示例使用 `STRICT` 表），没有额外 Python 依赖：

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

上面的路径审计使用内存数据库，不测试生产商品表、并发导入、外部搜索索引更新或大型目录性能。 [SQLite WITH](https://sqlite.org/lang_with.html) · [窗口函数](https://sqlite.org/windowfunctions.html) · [内置字符串函数](https://sqlite.org/lang_corefunc.html)

<a id="staging-id"></a>

## 空编号会让缺失的父节点重新出现吗？

2026-12-20 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 内存库运行上面的命令，验证空 ID 和空批均遭拒绝。另运行[联调脚本中的 null_control](../mysql-catalog-category-approval/verify_tree.py)对比新旧表。即使有 STRICT 和 CHECK(category_id>0)，INTEGER PRIMARY KEY 仍给首行的空 ID 分配 1，让本应找不到父级 1 的球星卡误连到错误的根。采用[暂存表](staging.sql)的 STRICT, WITHOUT ROWID 后，空 ID 直接违反非空约束。仍可无损转换的文本数字要在入口另行检查。空批拒绝发布并保留旧库。审计保留原有四列，第五列 leaf_to_root_ids 只为有效路径返回带分隔符的叶到根编号链。见[真实联调](../mysql-catalog-category-approval/README.md#ancestor-release)与[业务选型](../../docs/scenarios/catalog-category-approval.md#ancestor-release)。

<a id="category-retirement"></a>

## 下线服饰、把鞋拆成子类，原商品怎么办？

**解决什么业务问题？** 同步丢了服饰（12），其余四条路径照样全部有效。即使确实要下线 12，还得迁走外套。鞋（11）新增跑鞋（15）后编号仍在，外键也无法发现商品还挂在父级。验收条件是新旧目录完整切换、原商品全部指向有效叶子、无关商品不变，失败时不留半版。

**建议怎么使用？** 目录与归类在同一个本地 SQLite 文件、允许短时间串行写时，发布接口核对独立批准的整版内容、退役清单和受影响商品，再一起提交。只做导入质检可以先跑上面的路径审计。固定目录要保留未受影响的旧预览，可选[按祖先链推进规则版本](../mysql-catalog-category-approval/README.md#ancestor-release)。两种发布策略的边界见[业务选型](../../docs/scenarios/catalog-category-approval.md#category-retirement)。

### 最小复现

从仓库根运行，使用 Python 3.11+ 标准库和带 WAL 的 SQLite 3.37+。不用安装第三方包。脚本在本地临时目录创建专用数据库，退出时清理。不要加 `-O`。

```bash
python3 -B labs/sqlite-category-path-audit/verify_release.py
python3 -B labs/sqlite-category-path-audit/verify.py
```

[可执行验证](verify_release.py)中的 `seed` 先发布第 1 版，给三个 SKU 各挂一个叶子。对照 `PLAN`、`split` 与 `verify` 的断言核对第 2 版。

| SKU | 原类目 / 绑定版本 | 发布后类目 / 绑定版本 | 原因 |
| --- | --- | --- | --- |
| coat | 12 / 1 | 14 / 2 | 服饰下线，迁到新服饰 |
| shoe | 11 / 1 | 15 / 2 | 鞋变成父级，迁到“商城 / 运动 / 鞋 / 跑鞋” |
| belt | 20 / 1 | 20 / 1 | 配饰不受影响 |

### 发布端与商品编辑端

1. 空文件只初始化一次。在[实现](release.py)中用 `connect(path)` 打开各自连接，`initialize(db)` 启用 WAL 并创建[暂存表](staging.sql)和[正式表、退役记录及回执](release.sql)。每连接启用外键、`synchronous=FULL`，锁等待设为零，调用方负责关闭。读目录与商品用同一读事务，按编号关联，路径文字仅展示。
2. 审批端从可信快照独立取得 `Approval(base, nodes, retire, moves)`。依次是审批所见目录版本、完整的编号/父编号/名称、批准删除的编号和每笔迁移的 SKU/旧编号/绑定版本/目标编号。**不能从收到的残缺上传反推审批清单**。首次发布基线为 0，唯一根为 1。示例用合成审批数据，没有实现鉴权、签名或审批工作流。
3. 同步接口调用 `publish(db, request_key, approval, delivered)`。按编号比对整版内容，顺序可变，同数量换父级也拒绝。在 `BEGIN IMMEDIATE` 持有写事务期间先查历史回执，再核对基线、消失的编号与退役清单完全相同，禁止复用已退役编号。用[递归 SQL](audit.sql)检查每条路径，最多 32 条父边。审批明确允许的改名与移父级仍可发布。
4. 找出所有不再指向新目录非根叶子或[祖先编号链变更](#same-label-move)的绑定，逐条比对批准清单与版本。替换目录、迁移商品并加一、登记退役版本和回执在一个事务完成。延迟外键到提交时校验，只保证引用存在，叶子资格由写入口判断。所有写者必须走受控入口，禁止直接修改表、删除回执或重置版本。
5. 商品编辑端用 `bind(db, base, sku, expected_version, leaf)`。新商品传 0，已有商品传读取时的绑定版本。只接受当前目录里的非根叶子。重复新增触发主键冲突，旧版本修改被拒绝。这个接口没有发布回执，响应不明时先查归类和版本，不能直接覆盖。

### 抢写、恢复和证据

- 抢写返回 `SQLITE_BUSY`，释放连接后可有界退避并重试整个请求。商品先挂到 11，旧迁移单会漏掉它，必须补批。发布先完成，旧目录上的绑定请求必须刷新。即使某件商品从 12 改去 20 又改回 12，版本已经从 1 变成 3，旧迁移也要重新审批。
- 同一发布键只有内容完全一致才能重放。提交前退出，重开仍是旧版，可按原请求重试。提交后丢回复，原键返回已提交版本。第 3 版生效后重放第 2 版也不会倒退。已提交的误操作按当前状态另批修正版本，退役编号不能复活。示例没有自动逆向补偿。
- 2026-12-22 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 实测。两次独立执行均得到以下关键输出。另一连接的读事务跨发布仍读第 1 版，新读事务见第 2 版。子进程分别在 SQLite 执行 COMMIT 前和发布函数返回后直接退出，父进程重新打开文件核对五张表、完整性和外键。原内存实验仍检出 1 个孤儿、4 条环相关结果，修复后发布 11 行。

```text
valid=4/4 lost=12 blocked; wrong tree, retirement, split, target, cycle, ABA blocked
SQLITE_BUSY x2; reapproved late SKU; reader=1->1->2; replay=2 current=3
exit before/after COMMIT -> 1/2; replay assignments [('belt', 20, 1), ('coat', 14, 2), ('shoe', 15, 2)]
retired [(12, 2)] integrity=ok foreign_key_check=clean
```

该策略整表扫描并保存每次批准内容，适合小目录。编号链未变且仍是叶子时默认保留原商品，不能检测编号含义被偷换，也没有验证规则继承、物理断电、跨主机写入、MySQL 动态迁移或外部搜索索引同步。

[SQLite 3.50.4](https://www.sqlite.org/releaselog/3_50_4.html) · [事务与锁](https://www.sqlite.org/lang_transaction.html) · [读快照](https://www.sqlite.org/isolation.html) · [WAL](https://www.sqlite.org/wal.html) · [延迟外键](https://www.sqlite.org/foreignkeys.html) · [官方外键用例](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/fkey2.test) · [Python sqlite3](https://docs.python.org/3.13/library/sqlite3.html)

<a id="same-label-move"></a>
## 面包屑文字没变，为什么还要核对商品？

[类目发布](../../docs/scenarios/catalog-category-approval.md#same-label-move)把运动（10）从专区 30 移到同名专区 31。鞋和服饰仍在运动下面，按显示路径、叶子资格或直接父级都查不出变化。修复前空迁移清单也能发布。

在 [publish](release.py) 的写事务内，对正式表和暂存表分别执行[递归查询](audit.sql)，按从叶子到根的编号序列比较。审批端在 moves 逐件列明受影响的绑定。鞋移走又移回后，若批准留在 11，传入 ("shoe", 11, 3, 11)，提交后绑定版本升至 4。少列、多列或版本过期均回滚，刷新后重新审批。提交结果未知时用原键和原内容重试。

按上方依赖从仓库根运行 `python3 -B labs/sqlite-category-path-audit/verify_release.py`。2026-12-26，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。两次运行 [ancestry](verify_release.py)，均在临时 WAL 文件核对全部显示路径未变、运动的父编号变成 31、服饰版本升至 2、腰带仍为 1。关闭再打开后重放，五张表不变。

```text
same labels, ancestor 30->31: incomplete/extra/stale blocked; shoe v4 coat v2 belt v1 replay=2
```

多一次整树检查，适合小目录。只改名称且编号链不变不触发逐件复核，编号含义变动要另设审核。不会自动更新旧发布，历史误挂需另查原始审批并发起修正。未验证真实审批、继承规则或多库联动。

[事务](https://www.sqlite.org/lang_transaction.html) · [外键测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/fkey2.test) · [递归查询说明](https://www.sqlite.org/lang_with.html)
