# DuckDB：CSV 能读完，不代表发货批次可以确认

**解决什么问题？** 承运商提交四条发货记录，其中一条件数写成文本 x，另一条是合法整数却为负。DuckDB 开启允许扫描异常行后能返回部分数据，但以“查询成功”为准入条件，会把缺件或错误件数发出去。

**怎么使用？** 用明确 schema 的 `read_csv(..., store_rejects=true)` 写入临时表，同时核对该次扫描的 `reject_errors`。按扫描、文件、行号去重统计有问题的行，不直接把错误条目数当行数。解析结果还需要业务校验（文本运单 ID、正件数、唯一键）与可信清单校验（预期行数、件数）。前面的总量检查只能排除一部分错误。有独立明细时应继续做[逐票清单核对](#csv-manifest)，再更新报表。若当天确实没有发货，先看[仅表头文件的封账依据](#zero-release)。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/duckdb-shipment-csv-rejects/requirements.txt
.venv/bin/python -B labs/duckdb-shipment-csv-rejects/verify.py
```

2026-12-08，Linux / CPython 3.12.16 / DuckDB 1.5.0 实测。严格读拒绝 x；容错读保留 3 条，其中 1 条负件数仍需业务拒绝，保留旧批 1 条 1 件。更正后发布 4 条 11 件；缺最后一行但语法没问题时，扫描日志零错误，清单仍拒绝 3 条 9 件。两个文本编号 `000042` 与 `42` 都保留。这里只测独立内存数据库和合成临时 CSV，“发布”仅代表选中新报表内容，不验证生产落库或并发提交。

[DuckDB 异常 CSV 与拒绝表](https://duckdb.org/docs/1.4/data/csv/reading_faulty_csv_files) · [CSV 导入参数](https://duckdb.org/docs/stable/data/csv/overview) · [上游 CSV 测试目录](https://github.com/duckdb/duckdb/tree/main/test/sql/copy/csv)

<a id="csv-manifest"></a>

## 发货 CSV 明明是 4 票 11 件，怎么仍然发错仓？

**解决什么业务问题？** 两张同为 2 件的运单对调仓库，解析错误为零，按仓汇总也不变。替换一个号码或互换两票件数，同样能通过[原来的总量检查](verify.py)。要确认[发货文件](../../docs/scenarios/shipment-file-import.md#csv-manifest)与出库计划一致，得查清具体哪票、几件、从哪发。

**建议怎么使用？** 同一承运账户、每票只出现一次、每个版本都是非空完整快照，且只有一个发布者时，用出库系统独立冻结的明细逐票核对。若只有总数，可以报告解析异常或短少，不能据此确认发货。只有 XLSX 时见[工作表与出库清单](../openpyxl-shipment-text-ids/README.md#batch-integrity)。多批次的交运登记还需要[单独的归属与防重](../../docs/scenarios/shipment-file-import.md#waybill-ownership)。

### 接入与重试

1. 在报表导入任务中使用[独立文件库](manifest.py)。建库时调用一次 `initialize(database)`，不会重建已有表。每次从可信来源取严格递增的正整数版本和对应清单。清单是三元组列表，不能从待验 CSV 反向生成。每个库只服务一条发布序列。
2. 文件接收完毕后固定原件。给 `publish(database, path, revision, manifest)` 传本地单个文件。读一次到临时表，按顺序检查表头 `tracking,units,warehouse`，遇到扫描错误整批拒绝。运单号是数字文本，保留前导零。件数只接受无前导零的正整数文本，最大 2147483647。仓库标识与清单逐字匹配。
3. 清单按文本运单号建主键。两边按三列各做一次 `EXCEPT ALL`，保留重复次数。少一条、多一条都拒绝。错仓的一票会同时产生一条缺失和一条多余，两个数不能相加当作错单数。
4. 比对通过后，当前示例在同一事务追加发布回执和已验明细，`current_shipments` 只读已提交的最高版。首发返回 `new`，同版同内容换序返回 `replay`。版本倒退、同版改清单或文件不符时停下核查。调用中断后先查当前版。仍为旧版可持固定清单和原件重试，若已有更新版则查历史明细，不把旧版重新升为当前版。修正已发布数据要另批更高版本。

### 复现与核账

按前文步骤在专用虚拟环境安装 [DuckDB 1.5.0](requirements.txt)。从仓库根执行[文件库验收](verify_manifest.py)，脚本创建并清理独立 CSV 和临时文件库。

```sh
.venv/bin/python -B labs/duckdb-shipment-csv-rejects/verify_manifest.py
```

使用下面的最小调用可以保留自己的试验库。在仓库根运行，当前目录需可写。示例使用新建的唯一目录，目录名会打印出来。第二次提交只变更行序。

```python
import sys
from pathlib import Path
from tempfile import mkdtemp
import duckdb

sys.path.insert(0, "labs/duckdb-shipment-csv-rejects")
from manifest import initialize, publish

root = Path(mkdtemp(prefix="shipment-check-", dir="."))
db, source = root / "report.duckdb", root / "shipment.csv"
initialize(db)
plan = [("000042", 3, "E"), ("42", 2, "W")]
header = "tracking,units,warehouse\n"
source.write_text(header + "000042,3,E\n42,2,W\n", encoding="utf-8")
print(publish(db, source, 1, plan))
source.write_text(header + "42,2,W\n000042,3,E\n", encoding="utf-8")
print(publish(db, source, 1, plan))
with duckdb.connect(str(db), read_only=True) as connection:
    print(connection.execute("SELECT * FROM current_shipments ORDER BY tracking").fetchall())
print(root)
```

期望依次得到 `new`、`replay` 和 `[(1, '000042', 3, 'E'), (1, '42', 2, 'W')]`。下面的完整验收另用四票清单。旧版只有 1 票 1 件。新版校验成功后才变成 4 票 11 件。

2026-12-18，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0。普通模式与 `-O` 均执行实际检查。

```text
duckdb=1.5.0
PASS substitution: totals accepted 4/11, missing=1 extra=1, kept v1
PASS warehouses: totals accepted 4/11, missing=2 extra=2, kept v1
PASS quantities: totals accepted 4/11, missing=2 extra=2, kept v1
PASS duplicates, empty warehouse, malformed units, wrong width/header and missing row kept v1
PASS invalid manifests refused, writer saw v2, reader kept v1 during and after rollback
PASS v2=4/11, 000042 != 42, reordered replay, changed v2 and late v1 refused
```

两个连接在同一进程内，写入方已读到第 2 版，另一个连接仍读第 1 版。显式回滚后重开仍是第 1 版。重新提交后，第 1 版和第 2 版各保留一份。未测真实供应商、授权、跨进程并发发布、大文件性能、掉电、历史回收或实际交运。空清单按异常处理，后续另验了[独立确认零票的完整报表](#zero-release)。

参考 [DuckDB 1.5 CSV 拒绝表](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/data/csv/reading_faulty_csv_files.md) · [集合运算](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/sql/query_syntax/setops.md) · [事务](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/sql/statements/transactions.md) · [并发边界](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/connect/concurrency.md) · [1.5.0 读取实现](https://github.com/duckdb/duckdb/blob/v1.5.0/src/function/table/read_csv.cpp) · [上游拒绝表用例](https://github.com/duckdb/duckdb/blob/v1.5.0/test/sql/copy/csv/rejects/csv_rejects_read.test)。

<a id="zero-release"></a>

## 今天确认零票，为什么报表还显示昨天的运单？

**解决什么业务问题？** 昨天第 1 版有一票，今天第 2 版确实没有发货。按明细表的最大版本查，得到的还是第 1 版。反过来，文件漏传、解析失败也可能读不到明细，看到零行就清空报表会掩盖事故。

**建议怎么使用？** 默认保留[非空逐票校验](#csv-manifest)。只有出库系统能独立确认本期已封账、合计 0 票 0 件时，才启用这里的零票路径。给每个已发布版本留一张回执，零票时只写回执。读取端先查回执，再按同一版本取明细，无需删除历史运单或插入占位行。适用于单个发布者维护一条完整报表序列。增量文件、实际交运登记和仅凭供应商自报的空文件都不适用。

### 接到哪里

1. **建库与范围**　在新文件上调用 [initialize](manifest.py)。指定 `stream` 才允许零票。它代表固定承运账户及报表范围，版本由该范围的权威发布序列分配。每期使用新的递增正整数，不根据到达时间排先后。不传 `stream` 的新库仍拒绝空批。旧库没有回执表，旧程序也不会写回执。切换前停用旧写端，保留旧库单独核账，勿在旧库上重跑建表脚本。
2. **接收端**先固定原件，再由受信服务从独立封账记录构造 `ZeroConfirmation`。范围、版本必须与本次任务相符，审批号非空且不可跨版复用，状态必须为 `SEALED`，两项计数都必须是整数 0。示例只校验这些字段，未接真实审批。禁止从上传表单或 CSV 生成封账依据。空清单还要逐字节验证唯一一行 `tracking,units,warehouse` 和 LF 或 CRLF 结尾。零字节、无结束换行、额外空行、坏行、实际有货均拒绝。这条路径不依赖宽松解析后剩余的行数。有明细时沿用原 DuckDB 校验，不能同时传零票凭据。
3. **发布端**调用 [publish](manifest.py)，在同一 DuckDB 事务写 `releases` 和本版明细。版本主键防止同版新增两张回执，唯一约束阻止审批号跨版复用。每次只允许一个发布者。多处任务要先排队串行，这里没有验证多进程并发写。
4. **报表端**查 `current_report`。没有行表示从未发布。若最新版本仍早于目标版本，显示上次发布版并标明本期未到。匹配目标版、带零票审批号且计数为 0 才显示本期零票。视图按回执左联明细，用 `count(s.tracking)` 避免把空的一侧算成一票，用 `coalesce(sum(s.units), 0)` 得到 0 件。要同时展示明细，在同一读事务查 `current_shipments`，避免两次查询之间换版。
5. **故障恢复**　提交结果不明先重开文件核对 `releases`。当期同证同内容可重放，换证、空与非空互换或旧版迟到均拒绝。没有回执且尚未发布更新版时，用原件与原凭据重试。跨版复用审批号会触发唯一约束异常，应核对来源。纠错走更高的获批版本，不删除历史回执。

### 最小调用与实测

按本文开头的命令准备 Python 虚拟环境和[固定依赖](requirements.txt)。在仓库根用该环境执行下面的 Python 示例。封账记录为合成输入。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import duckdb

sys.path.insert(0, "labs/duckdb-shipment-csv-rejects")
from manifest import ZeroConfirmation, initialize, publish

with TemporaryDirectory() as tmp:
    database = Path(tmp) / "report.duckdb"
    csv = Path(tmp) / "report.csv"
    initialize(database, stream="carrier-a.daily")
    header = b"tracking,units,warehouse\n"
    csv.write_bytes(header + b"001,1,E\n")
    print(publish(database, csv, 1, [("001", 1, "E")]))
    csv.write_bytes(header)
    proof = ZeroConfirmation("carrier-a.daily", 2, "close-2", "SEALED", 0, 0)
    print(publish(database, csv, 2, [], zero=proof))
    print(publish(database, csv, 2, [], zero=proof))
    with duckdb.connect(str(database), read_only=True) as db:
        print(db.execute("SELECT * FROM current_report").fetchall())
        print(db.execute("SELECT * FROM current_shipments").fetchall())
        print(db.execute("SELECT * FROM releases ORDER BY revision").fetchall())
```

依次应得到 `new`、`new`、`replay`，当前报表为 `[(2, 'close-2', 0, 0)]`，当前明细为 `[]`，历史回执为 `[(1, None), (2, 'close-2')]`。

从仓库根执行[零票及进程退出验收](verify_zero.py)和[非空回归](verify_manifest.py)。

```sh
.venv/bin/python -B labs/duckdb-shipment-csv-rejects/verify_zero.py
.venv/bin/python -B -O labs/duckdb-shipment-csv-rejects/verify_zero.py
.venv/bin/python -B labs/duckdb-shipment-csv-rejects/verify_manifest.py
```

2026-12-21，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0，真实本地文件库。普通及优化模式均得到以下结果。

```text
duckdb=1.5.0
PASS missing/wrong closure, nonzero plan, empty file, extra bytes or bad rows kept v1=1/1
PASS reader/rollback/precommit exit kept v1; after commit exit: detail max v1=1/1, report v2=0/0
PASS replay after lost reply, conflicting v2, late v1 and reused approval refused
PASS v3=4/11, late zero refused, three receipts and five historical rows
PASS unpublished != zero on first release; default stream refuses zero
```

写事务内已看到第 2 版零票时，另一连接仍读第 1 版。回滚及子进程在提交前直接退出后，仍为 1 票 1 件。子进程在提交后、回传结果前直接退出，重开可见第 2 版零票。此时仅按明细取最大版本仍会误报第 1 版。随后第 3 版正常发布 4 票 11 件，旧零票重交被拒，历史仍有三张回执、五行明细。未验证实际封账来源、历史库迁移、并发发布、掉电或交运系统。

[主键与唯一约束](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/sql/constraints.md) · [空组聚合](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/sql/functions/aggregates.md) · [上文的事务、并发与 CSV 官方资料](#csv-manifest)
