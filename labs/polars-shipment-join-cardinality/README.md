# Polars：对账关联时检查仓库档案的多对一关系

发货对账表需要给每笔运费补上商家对应的仓库名称。同一个商家和仓库在档案里出现两次时，一笔运费可能在关联后变为两行。Polars 可以在执行关联时验证档案键的唯一性，让对账任务在生成汇总前发现这类数据问题。

若输入已经带有上次导出的仓名，先看[重新匹配时的字段约定](#warehouse-refresh)。

## 接入对账任务

1. 将运费明细和仓库档案读成 Polars `LazyFrame`。金额使用整数分，商家 ID 和仓库 ID 一起作为匹配键。同名仓库编码可以在不同商家下使用。
2. 调用 [`attach_warehouse_profiles`](reconciliation.py) 做左关联，用 `validate="m:1"` 校验右侧档案对联合键的唯一性。这样多笔费用可以对应同一个仓库档案。
3. 调用 `collect()`，让 Polars 执行关联和校验。校验通过后再汇总或导出报表。用 `profile_found` 识别待补档案的记录，它们的运费仍保留在明细和总额中。

## 本地验证

实测使用 Python 3.13.7、Polars 2.2.0。示例在内存构造四笔运费和仓库档案，用实际查询结果核对行数、仓库名称和分币总额。

```bash
cd labs/polars-shipment-join-cardinality
python3 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt
.venv/bin/python -B -m unittest -v
```

| 检查 | 实测结果 |
| --- | --- |
| 两个商家共享仓库编码 `east` | 按联合键分别关联到 A 东仓、B 东仓，四笔运费合计 4,509 分 |
| `shipment-104` 的档案缺失 | 保留这笔 700 分运费，`profile_found=false` |
| 给同一个商家的 `east` 添加重复档案 | 默认关联会产生 6 行、总额变为 7,808 分。使用 `m:1` 的查询在 `collect()` 时报告校验失败 |

## 官方参考

- [Polars LazyFrame.join 与关联基数](https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.join.html)
- [Polars Lazy API](https://docs.pola.rs/user-guide/lazy/using/)
- [Polars 2.2.0 发布说明](https://github.com/pola-rs/polars/releases/tag/py-2.2.0)

<a id="warehouse-refresh"></a>
## 仓库撤档、改名或补档后，怎样重跑上次的运费表？

[发货对账导出](../../docs/scenarios/shipment-export-filter.md#warehouse-refresh)需要展示当前仓名时，优先读取未关联的费用明细。只有上一份结果时，先确认它没有丢行、重复费用或丢失原始键。原来按多对一关联只检查了右表唯一性。左表带有同名列时，新的仓名会落到带后缀的列中，继续读原列就会拿到旧值。即使总额正确也可能三笔都配错。

### 接入和重试

1. 在汇总之前调用 [attach_warehouse_profiles](reconciliation.py)。`warehouse_name` 与 `profile_found` 是本步骤独占的输出列，每次都删除已有值后重算。若要保留发货时的名称，请先另存为历史字段。旧程序已经生成多套后缀列的文件要先核实来源并明确选列。
2. 用不可变的同一批费用和指定版本档案做左关联。缺档案时保留费用，仓名为空、匹配标志为假。标志只表示找到了该键，不能保证名称填写完整。
3. `collect()` 成功后再导出。重复档案使查询失败时保留原文件，按联合键核查后换用修正的档案重算。重复读取相同输入不会累加费用。不要让并发任务覆盖正在读取的文件，示例没有多写者发布控制。

### 复现与证据

从仓库根目录运行，需要 Python 3.13 和 pip，可用的 wheel 版本见 [requirements.txt](requirements.txt)。[重跑脚本](verify_refresh.py)写入临时 Parquet，再扫描上次导出的结果。[回归测试](test_reconciliation.py)另覆盖只带一个旧字段的输入。运行后可按变量 `deps` 定位并清理本次临时依赖目录。

```sh
deps=$(mktemp -d) || exit 1
python3 -m pip install --no-cache-dir --only-binary=:all: -r labs/polars-shipment-join-cardinality/requirements.txt --target "$deps"
PYTHONPATH="$deps" python3 -B labs/polars-shipment-join-cardinality/verify_refresh.py
PYTHONPATH="$deps" python3 -B labs/polars-shipment-join-cardinality/test_reconciliation.py
```

2026-12-24，macOS 26.5 arm64、Python 3.13.7、Polars 2.2.0。修复前，001 和 002 仍显示 A-old 和 B-old，003 仍缺档案。修复后，001 撤档保留 120 分，002 同为 east 但属于另一商家，改名为 B-new 并保留 510 分，003 补为 A-west 并保留 700 分。两次刷新都与原始费用重新关联的结果一致。

```text
001 missing, 002 B-new, 003 A-west; 3 rows, 1330 cents; replay equals fresh
duplicate rejected; original Parquet unchanged; corrected retry OK
```

以上只验证本地合成数据、文件读写和实际关联。未验证真实仓库版本来源、跨机发布和超大文件内存占用。参考 [关联验证](https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.join.html)、[删除列](https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.drop.html)、[版本](https://api.github.com/repos/pola-rs/polars/releases/tags/py-2.2.0)、[官方示例](https://docs.pola.rs/user-guide/transformations/joins/)。
