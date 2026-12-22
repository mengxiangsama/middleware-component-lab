# DuckDB + Parquet 合并改版前后的订单导出

## 在项目中解决什么问题

财务按渠道核对订单时，要同时读取旧版和新版导出。新版 Parquet 交换了字段顺序，并新增 `discount_cents`。DuckDB 用 `read_parquet(..., union_by_name = true)` 按列名合并文件，旧文件缺失的优惠金额以 `NULL` 出现在查询中。这样可以保留订单总金额，并单独统计已知优惠的覆盖范围。[DuckDB 合并文件结构](https://duckdb.org/docs/lts/data/multiple_files/combining_schemas)

## 怎么使用

1. 确认各批次共同字段的含义和类型。示例用整数分保存订单总额与优惠，用订单号和渠道标识每条记录。
2. 把当期需要核对的文件列表传给 `read_parquet`，启用 `union_by_name`，再显式选择业务列。保留 `NULL`，同时输出订单总数和优惠已知的订单数。
3. 用 `COUNT(discount_cents)` 统计已知优惠的订单。声明优惠为 0 的订单会计入这个数。用 `SUM(discount_cents)` 汇总已知优惠，整组没有已知值时会返回 `NULL`。[Parquet 读写](https://duckdb.org/docs/stable/data/parquet/overview) · [DuckDB 聚合函数](https://duckdb.org/docs/stable/sql/functions/aggregates)

[报表 SQL](report.sql) 的参数是 Python 文件路径列表。`union_by_name` 适用于此处的同名兼容字段和增列。如果字段改名或含义改变，先为不同文件版本建立显式映射，再汇总。

## 怎么运行和验证

在仓库根目录运行，准备 Python 3.12 或更新版本。

```sh
(
  lab_venv=$(mktemp -d)
  trap 'rm -rf -- "$lab_venv"' EXIT
  python3 -m venv "$lab_venv"
  "$lab_venv/bin/python" -m pip install -r labs/duckdb-parquet-schema/requirements.txt
  "$lab_venv/bin/python" -B labs/duckdb-parquet-schema/verify.py
)
```

脚本在临时目录写出两份真实 Parquet。默认按旧文件在前读取时，结果结构中没有新增的优惠列。启用按名称合并后，按两个文件顺序分别读取，逐行核对订单号、渠道、金额和优惠。旧记录与新版未填写记录的优惠都保持 `NULL`，新版明确填写的 0 保持为 0。

| 渠道 | 订单数 | 总金额（分） | 优惠已知订单数 | 已知优惠合计（分） |
| --- | ---: | ---: | ---: | ---: |
| app | 3 | 4,700 | 2 | 200 |
| web | 2 | 4,300 | 0 | `NULL` |

2026-12-03 在 macOS 26.5 ARM64、Python 3.13.7 和 DuckDB 2.0.1 上实测通过。

[DuckDB 2.0.1](https://github.com/duckdb/duckdb/releases/tag/v2.0.1) · [实验脚本](verify.py)

<a id="fee-unit-contract"></a>

## 月度运费 Parquet 列名没变，金额从分换成元怎么办？

**解决什么业务问题？** 两版都叫 `fee_amount`。旧版一票是 2500 分，新版一票是 25.00 元。DuckDB 可以把它们拼成同一列，但直接相加得 2525.00，误当分只剩 25.25 元。正确的已知运费为 50.00 元，另有一票免邮和一票待确认。

**怎么使用？** 在批任务读取前，为每个不可变文件提供经过批准的版本清单。DuckDB 核对列的类型，再按版本分开读取：v1 的 `BIGINT` 已是分；v2 的 `DECIMAL(12,2)` 先精确乘 100 再转整数。返回归一后的文本运单和整数分，之后再汇总；保留空和真实零，报告已知数。**列的物理类型只能拒绝与契约不符的文件，不能自己决定单位。** 如果来源单位变化但类型没变，也必须靠可信的版本记录，不能靠文件名、路径或样本猜。

1. 实际接入由上游在发布后固定承运账户、账期、文件版本和不可变对象标识，报告只从这批文件读。这个本地例程信任外部批准的清单、文件内容稳定和单账户每票一行；不执行写库或发布。
2. Python 使用 [approved_detail](fee_units.py) 传 `[(old_path, "cents-v1"), (new_path, "yuan-v2")]`。版本未知、文件缺失、类型不符、路径重复或运单冲突时，不返回部分结果，让报告保留上次版本。需要多明细时，先明确账单行身份，不随意按运单去重。
3. 归一后核对行数、运单、整数分及覆盖率。已知 3 / 全部 4，已知费用 5000 分；不能把未知当 0，也不能把部分合计标成最终总账。若同名列确实只有可兼容的新增/换序，才使用上方 `union_by_name` 示例。

在隔离 Python 环境中运行：

```sh
python3 -m pip install duckdb==1.5.0
python3 -B labs/duckdb-parquet-schema/test_fee_units.py
```

2026-12-19 北京时间 11:00，OpenAI 托管 Debian 13 x86_64、Python 3.12.16、DuckDB 1.5.0，用真实 Parquet 连续验两次。换序清单得到相同的 4 行：2500、2500、0、NULL；错误版本、重复文件、重复运单和缺文件均拒绝。仅验证本地不可变文件的类型和金额汇总，未验对象存储、同名同类型但上游错报单位、分摊、完整性清单来源或真实账单。

上游：[DuckDB Parquet 合并示例](https://duckdb.org/docs/1.5/data/parquet/tips) · [DuckDB UNION ALL BY NAME 官方示例](https://duckdb.org/2025/01/10/union-by-name) · [DuckDB 源仓库](https://github.com/duckdb/duckdb/tree/v1.5.0)。

<a id="required-freight-column"></a>

## 分仓运费封账：逐份核对必填字段，再按名称合并

**解决什么问题？** 兼容可选字段缺失不等于能忽略必填字段。月度对账收到东仓 1200 分，西仓的元数据版本错了，没有应有的整数分列。按名称并表后行数仍对，SUM 只加出 1200 分。西仓如果提交了零行且缺列，检查合并后的 NULL 数甚至完全看不出来。

**怎么用？** 上游封存已批准的账期、承运账户、货币及文件版本。DuckDB 在[封账入口](test_required_fee.py)逐个读取 Parquet 的本地 schema 视图，核对 `tracking VARCHAR` 和 `fee_cents BIGINT`，允许非业务元数据和字段换序。然后按名称合并再检查金额 NULL，全部满足才短事务替换发布结果。即使有效空分片也须有契约字段。只允许读取不可变的候选文件：先验结构再重读数据时不能允许换文件。

依赖 Python 3.12 和 DuckDB 1.5.0，在隔离环境运行：

```sh
python3 -m pip install duckdb==1.5.0
python3 -B labs/duckdb-parquet-schema/test_required_fee.py
PYTHONOPTIMIZE=1 python3 -B labs/duckdb-parquet-schema/test_required_fee.py
```

2026-12-21，托管 Debian 13 x86_64、Python 3.12.16。真实文件实测保留旧报 1400 分，直到逐份核对后才发布 2100 分；不覆盖源对象清单可信性、货币或单位身份、重复运单、行级授权和并发发布。需要这些保证先在上游明确，不从物理类型猜单位。若必填列的单位不同见上节。

参考：[DuckDB 官方按名称合并说明](https://duckdb.org/2025/01/10/union-by-name) · [Parquet 读取](https://duckdb.org/docs/1.5/data/parquet/tips) · [DuckDB 1.5.0 源仓库](https://github.com/duckdb/duckdb/tree/v1.5.0)。

<a id="approved-file-bytes"></a>

## 供应商改传同名运费文件时，只使用已批准的字节

**解决什么问题？** 东仓 1200 分，西仓审批的是 900 分。若验列之后同名西仓文件被替换成 1900 分，行数、运单号、类型甚至文件长度都可以不变。按原路径再读会发布 3100 分，而已批准的是 2100 分。

**怎么使用？** 上游批准时固定账期、承运账户、货币、分片和文件精确长度及 SHA-256 摘要。报表进程通过可信清单取得这些值，不能拿现场待验文件重新计算批准值。应用分块复制并同遍复核，把通过的副本放在报表进程独占的临时目录；DuckDB 只对副本验列、查重复与空金额，然后一次事务换下当前报表明细。查询总额从发布明细计算。遇到清单内文件缺失、摘要不符、截断或超过本地预算的批次时，保留旧报和错误原因。

接到现有封账任务的[调用入口](approved_files.py)是 `publish(db, members, private_parent, byte_budget=...)`。每个 `Member(part, path, size, digest)` 对应一份批准原件。共享目录只用来接收，不作为通过检查后的再次读取位置。已有对象存储不可变版本时可直接固定版本或快照，避免复制；不能固定版本时按本例隔离。示例只处理一个账期和一个承运账户；生产要另外核对必达分片集合及审批来源，明确报表发布者和版本顺序。

```sh
# 在隔离 Python 环境运行；仓库根目录
python3 -m pip install duckdb==1.5.0
python3 -B labs/duckdb-parquet-schema/test_approved_files.py
PYTHONOPTIMIZE=1 python3 -B labs/duckdb-parquet-schema/test_approved_files.py
```

2026-12-22 OpenAI 云端 Debian 13 x86_64，Python 3.12.16、DuckDB 1.5.0，读写真实 Parquet。未固定副本时同名换件把两票加到 3100 分。换件先于复制则拒绝；换件发生在副本结构检查后，发布的仍是批准的 1200 和 900 分。截断、超预算、事务提交前注入异常均保留旧报 1400 分；副本目录用后移除。未验真实审批、全量分片覆盖、多发布者、远端对象版本、强停残留或大文件吞吐。预算限制的是暂存文件字节，不是 DuckDB 内存或扫描耗时。

官方参考：[DuckDB 源仓库](https://github.com/duckdb/duckdb)、[按名称合并示例](https://duckdb.org/2025/01/10/union-by-name)、[事务边界](https://duckdb.org/docs/current/sql/statements/transactions)。
