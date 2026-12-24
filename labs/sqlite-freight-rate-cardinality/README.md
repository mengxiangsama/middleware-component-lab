# SQLite 运费封账，先核对出库清单，再逐票套价

**解决什么业务问题？** 三票运费 900、0、400 分。漏掉免费自提的一票，总额仍是 1300 分。即使票数也对，互换后两票的服务档位仍会让免单落到错误的运单。单看费率是否唯一，甚至可能把整批漏传当作没有异常，清空上一版。

**建议怎么使用？** 仓库按承运账户和服务档位计价时，先用独立封账清单核对每个账户的文本运单及其服务档位，再要求每票恰好命中一条费率。两步都通过才在同一事务换版。如果承运商已按票给出费用，改用[逐票挂账](../duckdb-freight-positional-join/README.md)。[比较对账方案](../../docs/scenarios/shipment-reconciliation-freshness.md#freight-manifest)

<a id="freight-manifest"></a>

## 哪些输入可以发布

适合能在内存里核对的小批次。一个本地库只处理同一账期、币种、计价规则版本的一批非空运单。上游先核准范围并完成入库。用 Python 3.11+ 和 SQLite 3.37+，无需额外包。

1. 在新库按 [freight.py 的 SCHEMA](freight.py) 建表。出库方单独提供 `(account, tracking, service)` 三元组清单，不能从待验的 `shipment` 反查生成。独立清单必须非空，每个账户内运单号唯一，三列都用非空文本。两个账户可各有 `0007`，同账户的 `0007` 与 `7` 分开记。
2. 在导入端完整提交 `shipment` 和 `staged_rate`。出库暂存保留重复行，不做覆盖或预去重。[STRICT 表的 ANY](https://www.sqlite.org/stricttables.html) 保留输入类型。传入数字运单不会和文本运单相等。费率表按账户和档位接收文本键，费用是非负整数分。某票有两条相同零价也要拒绝。费率应用条件更复杂时先按合同筛出本批有效的行。
3. 在生成报表、标记本班成功之前，用独占的空闲连接调用 `replace_report(db, manifest)`。采用 `isolation_level=None` 和显式 SQL 事务。成功返回后，读 `published` 核对账户、运单、档位和分值。失败时保留上版，不刷新成功时间。

旧示例只用 `tracking` 作主键。升级时调用方须传清单，并按 `(account, tracking)` 读取。旧报表只有运单号和金额，无法推回账户与档位。先用原始资料在新库重建并核对，保留旧版待确认，不能把新表定义直接套在旧库上。本例没有执行在线迁移。

### 事务内的核对顺序

| 检查点 | 拦截条件与处理 |
| --- | --- |
| `manifest` | 独立清单为空、错类型、空白或重复键时，先找出库方核实。双方都空也拒绝。确需发布零票时，另见 [DuckDB 零票回执](../../docs/scenarios/shipment-file-import.md#csv-zero-release)，其验证范围是 CSV 发布。 |
| `coverage` | [BEGIN IMMEDIATE](https://www.sqlite.org/lang_transaction.html) 后，把清单装入连接私有临时表。用[双向 EXCEPT](https://www.sqlite.org/lang_select.html) 核对三列。档位错位同时报告缺少和多出的三元组。集合比较会去重，另按账户与运单检查重复。 |
| `rates` | 在同一事务内用账户和档位左连接，用 `COUNT(r.line_id)` 逐票统计右表非空主键。只在恰好一条时取金额。零条是缺价，命中一条 0 分才是免费。 |
| 写入与提交 | 整批换版，提交前逐行回读，拦截静默漏写。异常回滚。库内读者在本例的写入间隙仍读到旧版。 |

`Rejected.stage` 和 `details` 给出核查位置。修正后整批重跑。遇到 `SQLITE_BUSY`，本例立即返回数据库异常，调用端应限次退避，重新确认输入仍是同一已封批次后再从头核对。不要复用等待前算出的金额。提交回执丢失时先重连查 `published`，同一输入重跑结果相同。这里没有持久版本回执，不能靠现有明细证明哪个批次成功，也不能让过期批次自动重试覆盖新版本。

## 运行与核对

在仓库根目录运行。[费率回归](verify.py)用内存库，[清单、读写竞争和进程中断验证](verify_manifest.py)每项新建临时文件库，结束后移除。

```sh
python3 -B labs/sqlite-freight-rate-cardinality/verify.py
python3 -B labs/sqlite-freight-rate-cardinality/verify_manifest.py
python3 -B -O labs/sqlite-freight-rate-cardinality/verify.py
python3 -B -O labs/sqlite-freight-rate-cardinality/verify_manifest.py
```

复用示例的合成出库清单与修正后费率，观察漏票、保留旧版和补齐后发布。

```sh
(
  cd labs/sqlite-freight-rate-cardinality || exit 1
  python3 -B - <<'DEMO'
import sqlite3
from contextlib import closing
from freight import SCHEMA, Rejected, report, replace_report
from verify import SEED, CORRECT, MANIFEST

with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
    db.executescript(SCHEMA + SEED + CORRECT)
    db.execute("DELETE FROM shipment WHERE tracking='0008'")
    try:
        replace_report(db, MANIFEST)
    except Rejected as err:
        print(err.stage, err.details)
    print("kept", report(db))
    db.execute("INSERT INTO shipment VALUES ('west','0008','pickup')")
    replace_report(db, MANIFEST)
    print("released", report(db))
DEMO
)
```

应输出 `coverage [('missing', 'west', '0008', 'pickup')]`。`kept` 的三笔金额为 1200、0、300 分。`released` 为 900、0、400 分，其中 `west/0008` 仍为自提 0 分。文件库可在新连接上核对以下结果。

```sql
SELECT account, tracking, service, cents
FROM published ORDER BY account, tracking;
```

## 验证证据

2026-12-21，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。用[原脚本](https://raw.githubusercontent.com/mengxiangsama/middleware-component-lab/eeed25877fcde8a4c530e9b17ede37c49ef02592/labs/sqlite-freight-rate-cardinality/verify.py)修正费率后分别删除自提票、对调西区账户的两票档位、删除全部运单。三批均被旧函数接受，金额依次为 `900/400`、`900/400/0` 和空表。本版均拒绝，保留原三票。

- 费率回归通过。两价和缺价同时报告，第三票写失败回滚，修正后重跑仍是三票。
- 新增文件库 12 项在普通与 `-O` 模式均为 `OK`。覆盖跨账户同号、前导零、两侧重复、同价多行、输入类型和静默漏写。双连接实测开始写入时遇锁、检查与换版期间阻止并发改票，以及 DELETE 日志模式下读锁导致提交失败并回滚，释放锁后可重试。
- 子进程在写第二票前退出，重开仍是旧版。提交后立即退出，重开为新版，完整性检查均为 `ok`。使用本机合成数据，未验断电、跨机、真实承运商、来源真实性、双方共同漏票、费率版本误配或正式零票封账。

历史记录保留 2026-12-20 的 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0 内存库结果。当时验证了[标量子查询](https://sqlite.org/lang_expr.html#subquery_expressions)把多价取首行、缺价经 `COALESCE` 变零，以及[逐票匹配数](https://sqlite.org/lang_aggfunc.html)与写入回滚。独立出库清单和文件库恢复属于本次新增范围。

[SQLite 3.50.4](https://www.sqlite.org/releaselog/3_50_4.html) · [集合运算测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/select4.test) · [文件锁测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/lock.test) · [Python sqlite3](https://docs.python.org/3.13/library/sqlite3.html) · [CPython 事务测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_sqlite3/test_transactions.py)

<a id="release-fence"></a>
## 运费总额不变，怎样拦截错费率和迟到的旧批次？

**解决什么问题：** 关账三票仍共 1300 分，实付票一张少 10 分、另一张多 10 分，看总额仍会放行。新版发布后，旧重试还可能用合法但已过期的规则覆盖当前结果。

**怎么使用：** 每个账期和币种使用独立账表（示例一个 SQLite 文件）。封账端提供本账期的独立出库清单，财务计价端提供已经批准、严格递增的修订号和该清单实际用到的账户/档位/费用（整数分）。待验费率只用于生成候选，不能用来签发自己的批准依据。发布服务用独立连接调用：

```python
# 新库执行 freight.SCHEMA 和 release.RELEASE_SCHEMA；加载待验 shipment、staged_rate。
state = publish_release(db, "2026-12", "CNY", 3, approved_shipments, approved_tiers)
scope_and_revision, rows = published_release(db)
```

- [发布代码](release.py)在 `BEGIN IMMEDIATE` 内先核当前账期/币种和修订号，再用[既有清单和逐票费率检查](freight.py)对比每票金额；明细与当前版本标识同一事务提交。版号不能用到达顺序或任务结束时间代替。
- 同版本同内容只返回原发布结果，不依赖待验区是否已换批；同版本不同内容拒绝。低版本即使当初有效也拒绝。遇到 SQLite 写锁，调用方退避，整笔重新校验；新版失败时保留旧版。
- 查询侧用单个 `SELECT` 取版本和明细，避免跨读拼旧版本号与新数据。本例只保留当前版，历史归档和旧版冲正需要独立设计。旧无版本库不能猜版本；迁移需对账并停用旧写入口，不能清空旧数据当迁移。

```sh
python3 -B labs/sqlite-freight-rate-cardinality/verify_release.py
```

2026-12-22，云端 Linux x86_64，CPython 3.12.16、SQLite 3.55.0，同文件多连接、真实 WAL。[验收断言](verify_release.py) 6 项通过：1300 分但 840/0/460 与批准的 850/0/450 不符时仍保留 v2；更正后 v3 生效。旧 v2 在新版写锁期间收到 `SQLITE_BUSY`，释放后重试按过期拒绝。旧读事务仍见 v2 明细，新读见 v3；新版记录写入失败时，明细与版号一起回滚。同版相同内容无写入，缺少批准、旧库未迁移和错误币种拒绝。

这里只验证同一文件中使用同一发布入口的写者；未验真实出库/费率批准方、数据库恢复到旧备份、跨库同步或历史保留。[SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [隔离与 WAL](https://www.sqlite.org/isolation.html)

<a id="freight-final-check"></a>

## 发布返回成功，为什么账单仍挂着旧版号？

**建议在最后一次写入后复核。** 只在写明细后检查一次，会漏掉更新版号时触发的改动。[SQLite 触发器](https://www.sqlite.org/lang_createtrigger.html) 可用 `RAISE(IGNORE)` 跳过后续执行，先前的修改仍在事务中。[官方示例](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/trigger3.test)也覆盖了 UPDATE 的忽略行为。

沿用[版本发布](#release-fence)的依赖和批准输入。在 [release.py](release.py) 的 UPSERT 之后，用同一写连接执行 `published_release(db)`，同时核对版本信息和按账户、运单排序的逐票明细。小批次多一次全表读取，代价随票数增加。只看受影响行数无法发现第二种故障。

| v2 升 v3 时注入的规则 | 修复前另一连接读到的版号与金额（分） | 修复后 |
| --- | --- | --- |
| 更新前跳过版号写入 | v2，850 / 0 / 450 | v2，900 / 0 / 400 |
| 更新后重新分摊两票 | v3，840 / 0 / 460 | v2，900 / 0 / 400 |

两种故障都报 `Rejected.stage == "publication_mismatch"` 并[回滚事务](https://www.sqlite.org/lang_transaction.html)。暂停发布，核对触发器与审批规则，修正后重试原 v3。若已返回成功但回执丢失，重放同版同内容只返回 `replayed`。此检查不会自动修复历史错账，已经发布的错误需要独立核账后走更高批准版。

从仓库根目录运行[隔离文件库测试](verify_release.py)，无需安装外部包。

```sh
python3 -B labs/sqlite-freight-rate-cardinality/verify_release.py -v
```

2026-12-25，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 WAL。修复前两个新增断言均失败。修复后两次运行均为 `Ran 8 tests`、`OK`。两项触发器测试均从第二连接核对回滚结果，移除测试用临时触发器后 v3 为 850 / 0 / 450 分，再次提交同版返回 `replayed`。另跑 `verify.py` 和 `verify_manifest.py` 通过。仅测本地事务内变化，未验真实计价系统、提交后外部改写或跨库恢复。
