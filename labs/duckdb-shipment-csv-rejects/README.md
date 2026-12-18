# DuckDB：CSV 能读完，不代表发货批次可以确认

**解决什么问题？** 承运商提交四条发货记录，其中一条件数写成文本 x，另一条是合法整数却为负。DuckDB 开启允许扫描异常行后能返回部分数据，但以“查询成功”为准入条件，会把缺件或错误件数发出去。

**怎么使用？** 用明确 schema 的 `read_csv(..., store_rejects=true)` 写入临时表，同时核对该次扫描的 `reject_errors`。按扫描、文件、行号去重统计有问题的行，不直接把错误条目数当行数。解析结果还需要业务校验（文本运单 ID、正件数、唯一键）与可信清单校验（预期行数、件数）。前面的总量检查只能排除一部分错误。有独立明细时应继续做[逐票清单核对](#csv-manifest)，再更新报表。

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
4. 比对通过后在同一事务追加已验明细，`current_shipments` 只读已提交的最高版。首发返回 `new`，同版同内容换序返回 `replay`。版本倒退、同版改清单或文件不符时停下核查。调用中断后先查当前版。仍为旧版可持固定清单和原件重试，若已有更新版则查历史明细，不把旧版重新升为当前版。修正已发布数据要另批更高版本。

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

两个连接在同一进程内，写入方已读到第 2 版，另一个连接仍读第 1 版。显式回滚后重开仍是第 1 版。重新提交后，第 1 版和第 2 版各保留一份。未测真实供应商、授权、跨进程并发发布、大文件性能、掉电、历史回收或实际交运。空清单按异常处理，需要清仓时另建可核实的空批约定。

参考 [DuckDB 1.5 CSV 拒绝表](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/data/csv/reading_faulty_csv_files.md) · [集合运算](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/sql/query_syntax/setops.md) · [事务](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/sql/statements/transactions.md) · [并发边界](https://github.com/duckdb/duckdb-web/blob/main/docs/1.5/connect/concurrency.md) · [1.5.0 读取实现](https://github.com/duckdb/duckdb/blob/v1.5.0/src/function/table/read_csv.cpp) · [上游拒绝表用例](https://github.com/duckdb/duckdb/blob/v1.5.0/test/sql/copy/csv/rejects/csv_rejects_read.test)。
