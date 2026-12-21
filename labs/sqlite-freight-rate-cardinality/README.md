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
