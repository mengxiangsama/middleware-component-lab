# DuckDB：承运商运费表换行顺序，不能按行位置对账

## 这个组件在项目中解决什么问题

仓库出库清单与承运商账单各有 3 票。承运商按自己的顺序导出，按行位置拼接后总运费仍是 2400 分，东仓却成了 2100 分而非 1500，西仓少记 600 分。两个承运账户可同时有 `000042`，同一账户的 `000042` 和 `42` 也可能是两票。

## 怎么使用

1. 使用 Python 3 和固定的 DuckDB 1.5.0。只接同一账期、同币种、按账户每票恰好一条运费的两份独立 CSV。先确认输入批次和约定模板；样例按固定列模式读取，账户与运单从文件读为 VARCHAR，费用先按文本读取并[校验整数分](#freight-cents)，不依据顺序、金额或相似号补匹配。
2. 导入任务先暂存完整的两份文件。运行 [reconcile.sql](reconcile.sql) 对两侧分别按「承运账户＋文本运单」分组计数，再检查每个键两侧都恰好一次。示例也拒绝必填字段空值及负费用。错键、漏票、重复或缺值，当前批返回待核对，不进入下游发布。
3. 核对通过后用同一批暂存表按组合键连接，再归集仓库。若账单同票有多项收费和部分冲销，改用[费用行核对](#billing-lines)。只有裸金额或文件顺序，没有权威关联键时不能证明逐票正确。
4. `POSITIONAL JOIN` 用于两侧物理顺序本身就是有保证的对应关系；它不会核对业务键，输入不同长度还能得到补 NULL 的行。现实上游可独立排序时不能用它做账。仅有两个表头时拒绝对账，若确无出库，应另用独立封账回执。

在独立 Python 环境，从仓库根目录运行：

```sh
python3 -m pip install --no-cache-dir -r labs/duckdb-freight-positional-join/requirements.txt
python3 -B labs/duckdb-freight-positional-join/verify.py -v
```

**2026-12-20 实测**：Debian 13 x86_64 / Python 3.12.16 / DuckDB 1.5.0；普通和优化模式各通过 2 个测试。读取真实临时 CSV：位置拼接得到东 2100、西 300，按键是东 1500、西 900，总额都 2400。核对同号跨账户及前导零；以一张重复票或不认识的票替换另一票时，即使仍是 3 行也拒绝；空金额拒绝，没有补零。

合成 CSV 和单进程读侧示例，不含真实承运账单、计费、输入版本证明、并发发布或会计落账。两边共同错漏也不能靠此检测。

参考：[DuckDB POSITIONAL JOIN](https://duckdb.org/docs/sql/query_syntax/from#positional-joins) · [v1.5.0 官方执行实现](https://github.com/duckdb/duckdb/blob/v1.5.0/src/execution/operator/join/physical_positional_join.cpp)。

<a id="billing-lines"></a>

## 同票拆成多行费用，又有部分冲销，月结时该付多少？

**解决什么业务问题？** 承运商把基础费、每段燃油附加费、冲销拆成多行，还会重复交付。两条 100 分的燃油费可能各收一次，也可能是同一行重传。按金额去重会少算，整份相加可能多收，也可能因冲销重传而少付。

**建议怎么使用？** 在账期关闭、文件冻结后，生成分仓应付报表前，用 [Python 入口](verify_lines.py) 和 [DuckDB 核对 SQL](billing_lines.sql) 复核整批。已有每票一条最终运费时沿用上面的[逐票校验](verify.py)。没有可靠行号、需要跨期追索或费种由项目自己定价时，先看[场景与选型](../../docs/scenarios/shipment-reconciliation-freshness.md#billing-lines)。

### 输入约定和接入位置

仅处理一个非空账期、单币种、每票至少一笔正收费。准备两个只读、完整且在核对期间不变的 UTF-8 CSV，分隔符为英文逗号。表头、列顺序须与下表一致。账户、运单、仓库和行号都是区分大小写的文本，仅接收英文字母、数字、下划线和短横线。金额和数量使用不带符号、无多余前导零的十进制整数，最多 15 位，金额单位为分。

| 文件 | 表头 | 来源与约束 |
| --- | --- | --- |
| `control.csv` | `account,waybill,warehouse,line_count,gross_cents,credit_cents` | 出库仓归属与独立取得的同批逐票结算汇总，按账户和运单唯一。各票有效行数含冲销，不含重传。收费总额大于零，冲销总额可为零。不能从待核明细反推这张表 |
| `lines.csv` | `account,waybill,line_id,kind,fee,original_id,cents` | 账户内收费和冲销共用一套不可变行号。费种为 `BASE` 或 `FUEL`，两种方向金额都大于零。`CHARGE` 的原行号留空，`CREDIT` 必须填写原收费行号 |

1. 在该实验目录调用下面的函数。每次创建独立的内存库，按文本暂存，校验后才用整数计算。核对通过返回逐票结果，列依次为账户、运单、仓库、收费、冲销和净额。下游按仓库汇总最后一列，保留全额冲销的零金额票。
2. 先按完整字段消除原样重传，再查同一账户、同一行号是否出现多个内容。按原收费关联已去重的冲销，核对账户、原行号、文本运单和费种。累计冲销不得超过这笔收费，即使整票仍有余额。账单行可乱序。
3. 按账户和运单双向核对票集合、有效行数、收费与冲销。任何问题都不返回部分仓库的结果。`Rejected` 可给出问题类型、账户及对应行号或运单，表头错误会指明输入表。文件读取和解析异常同样中止。保留旧报表及问题原件，让上游补齐或裁决冲突后交付整批新快照，重新核对。不要叠加两次运行的结果，也不自动扣款或退款。

```python
from verify_lines import reconcile

rows = reconcile("control.csv", "lines.csv")
print(rows)
```

### 复现与验收

从仓库根目录在独立 Python 环境安装[固定依赖](requirements.txt)。测试自动创建临时 CSV，无需提供业务文件。

```sh
python3 -m pip install --no-cache-dir -r labs/duckdb-freight-positional-join/requirements.txt
python3 -B labs/duckdb-freight-positional-join/verify_lines.py -q
python3 -B labs/duckdb-freight-positional-join/verify.py -v
```

2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0 上运行。拆行 7 项、原单费 2 项在普通及 `-O` 模式均通过。拆行连续三次业务输出一致，关键输出如下。

```text
CHECK conflicting_id=blocked corrected=1100
CHECK wrong_ticket/account/fee/missing/credit=blocked cumulative=501>500 blocked
CHECK missing_line/unknown_ticket/missing_ticket/duplicate_ticket/empty/count/gross_credit=blocked
LIMIT substituted_same_amount_id=undetected
CHECK partial_ticket=400 credited_once=300
CHECK raw=900 distinct_amount=1000 net=1100
CHECK tickets [('A', '000042', 'east', 700, 500, 200), ('A', '42', 'east', 300, 300, 0), ('B', '000042', 'west', 900, 0, 900)]
```

账户 A 的 `000042` 收 500、100 和 100 分。第一次冲销 300 后应付 400，再冲 200 后应付 200。另一票 `42` 全额冲销后仍在结果里。B 的同号票独立计 900。重复交付一条 100 的收费和一条 300 的冲销后，直接求和得 900 分，逐票对带方向的金额去重得 1000 分，按行号复核得到东仓 200、西仓 900，共 1100 分。即便独立汇总也写了冲销 501，仍会拦下累计超过原费 500 的账单。

**证据边界。** 实际读写的是合成 CSV。把 F2 换成另一个未用的等额行号 F3 时，票级汇总完全相同，实验确实未检出。需要证明每个行号真实时还要独立的行级凭据。同样未验证真实承运商文件、来源身份、跨账期余额、合同定价、并发换版、正式发布和资金操作。多个发布者仍需在报表层按账期和批准版本串行切换。

参考 [DuckDB 1.5 的 CSV 读取](https://duckdb.org/docs/1.5/data/csv/overview.html)、[整串校验](https://duckdb.org/docs/1.5/sql/functions/regular_expressions.html)、[整行去重](https://duckdb.org/docs/1.5/sql/query_syntax/select.html)、[反连接和外连接](https://duckdb.org/docs/1.5/sql/query_syntax/from.html)、[聚合](https://duckdb.org/docs/1.5/sql/functions/aggregates.html)和 [v1.5.0 官方求和用例](https://raw.githubusercontent.com/duckdb/duckdb/v1.5.0/test/sql/aggregate/aggregates/test_sum.test)。

<a id="freight-cents"></a>

## 账单合计没变，为什么还要退回 900.4 分？

**解决什么业务问题？** 承运商每票只给一笔整数分运费。直接按 BIGINT 读 CSV，900.4 变成 900，三票合计仍为 2400，原来的逐票核对也能通过。表头从 cents 改为 yuan 但仍按列位置读取，还可能错用金额单位。

**建议怎么使用？** 在[发货对账](../../docs/scenarios/shipment-reconciliation-freshness.md#freight-cents)任务归仓前，固定同一账期、同一币种的两份非空 UTF-8 CSV，核对期间禁止替换文件。表头依次为 `account,waybill,warehouse` 和 `account,waybill,cents`。在本实验目录用 [stage_files 和 reconcile](verify.py) 处理实际文件，路径传入 pathlib.Path 对象。

```python
from pathlib import Path
import duckdb
from verify import stage_files, reconcile

with duckdb.connect() as db:
    stage_files(db, Path("manifest.csv"), Path("fees.csv"))
    rows = reconcile(db)
```

Python 先比对列名和顺序。DuckDB 用 VARCHAR 暂存，要求金额整串为 ASCII 数字且可转为 BIGINT，允许零和前导零。只用 TRY_CAST 无法证明原文没有小数。通过后按[账户与运单](reconcile.sql)查重、查缺，最后才输出账户、文本运单、仓库和整数分。多项收费或冲销改走[费用行核对](#billing-lines)，不要放开负号。

异常时关闭该连接，整批隔离，保留旧报表。取得更正后的完整文件对再开新连接。只读复算不累加金额。输入封存、真实单位证明、并发发布防重及财务入账不在样例内，列名未变却偷偷换单位仍需独立核对。

在隔离 Python 环境从仓库根运行[反例与恢复测试](verify_contract.py)，并复跑原逐票与拆行测试。

```sh
python3 -m pip install --no-cache-dir -r labs/duckdb-freight-positional-join/requirements.txt
python3 -B labs/duckdb-freight-positional-join/verify_contract.py
python3 -B labs/duckdb-freight-positional-join/verify.py
python3 -B labs/duckdb-freight-positional-join/verify_lines.py
```

2026-12-24，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0，临时 CSV 和内存库。普通及加 `-O` 各通过 3、2、7 项。旧版另复现 -0.1 分变 0。新入口整批拒绝小数、负小数、指数、前置空格、正号、空值及溢出。更正后重跑得到同一组三票。

```text
DuckDB 1.5.0
corrected and replayed: east=1500 west=900; explicit zero accepted
BIGINT total=2400 despite 900.4; rejected 7 invalid cents inputs
wrong unit, changed manifest header and two header-only files rejected
```

官方参考　[CSV](https://duckdb.org/docs/1.5/data/csv/overview.html) · [regex](https://duckdb.org/docs/1.5/sql/functions/regular_expressions.html) · [cast](https://duckdb.org/docs/1.5/sql/expressions/cast.html) · [version](https://pypi.org/pypi/duckdb/1.5.0/json) · [example](https://raw.githubusercontent.com/duckdb/duckdb/v1.5.0/test/sql/copy/csv/test_read_csv.test)
