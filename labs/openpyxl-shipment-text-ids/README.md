# openpyxl 发货 XLSX 导入时保留运单 ID 原文

**解决什么业务问题？** 发货表中的 `000123`、长号和带后缀的编号需要逐字保留。即使首条运单看起来正确，工作表声明的末行也可能太小，导致最后一条运单没读到，连错误格式都没报。

**建议怎么使用？** 对来源已知的两列小表，在入库前用 openpyxl 按实际行检查文本 ID 和正整数件数。有独立批次清单时再核对每个编号、件数和重复次数。多份表需同批提交时，见[逐片验单和 SQLite 整批登记](#multi-file-batch)。HTTP 同次接收多份文件见[重复字段与断线处理](#multipart-batch)。分仓上传一半要放弃时见[取消未齐批次](#cancel-workbooks)。有明确收件期限时见[迟交拦截与补扫](#expire-workbooks)。单份表传到一半断线时见[按已收字节恢复](#byte-resume)。只有文件时只能校验读到的内容。

## 怎么使用

模板的可见 `shipments` 工作表只允许 `shipment_id` 和 `quantity` 两列有值。遇到重复列或右侧第二块表，见[严格验列与重传](#strict-columns)。源端写入原始编号字符串，数量写正整数。改成文本显示格式或调用 `str(cell.value)` 无法还原已数值化的长号。

准备包含 sqlite3 的 Python 3.9+，在独立虚拟环境中从仓库根运行以下命令。测试会在临时目录生成并重读真实 XLSX，无需 Excel 客户端。

```sh
python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements.txt
python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v
```

<a id="batch-integrity"></a>
## 文件里少读一行，还是供应商少发了一行？

1. 在文件接收后、业务写入前调用 [`read_shipments(path)`](import_shipments.py)。只读打开工作簿，保留公式类型。先用 `reset_dimensions()` 清除内存中的行列上限，再用 `iter_rows()` 从表头读到最后一条实际记录，先检查额外列。即使声明是看似合理的 `A1:B2` 也重扫，原文件不变。A、B 均空的行跳过，其他行遇错按物理坐标抛出 `ValueError`，不返回前面已读的记录。
2. 要验收整批时，直接调用同文件的 `read_verified_shipments(path, manifest)`。它先检查外部清单，再复用上述读取逻辑。清单由独立的出库记录提供，例如 `[("000123", 2), ("2127309374354919425-1", 5)]`。用 [Counter](https://docs.python.org/3/library/collections.html#collections.Counter) 比较每个「原文编号、件数」组合出现的次数，允许换序，返回顺序仍跟工作表一致。不要用待验文件自己生成清单。空清单只与零条有效数据行匹配。
3. 不符时暂停该批，向源端核对并重新导出。文件中真正没有的行无法重扫恢复。重复上传的幂等、并发写入和冲突回滚由下游负责，参见[发货导入方案](../../docs/scenarios/shipment-file-import.md)。单表读取函数不写库，重复行也不会自动合并。

**2026-12-14 实测**　macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0。运行上方命令，核对 [10 项测试](test_import_shipments.py) 的 `Ran 10 tests` 和 `OK`。夹具只修改生成副本的 XML 范围声明，保留原行。

| 验收输入 | 实际结果 |
| --- | --- |
| 实际到 B3，声明只到 B2 | 默认只读拿到 `000123` 的 2 件。修复后保留末行 `2127309374354919425-1` 的 5 件，合计 2 行 7 件。逆序清单通过，文件字节不变 |
| 声明外的尾行含数字或公式编号、小数件数，或空行之后缺件数 | 旧入口漏过数字、公式和小数。现在整批拒绝，分别定位 `shipments!A3` 或 `shipments!B3` |
| 源表确实只有第一条，清单有两条 | 只读返回 1 行，清单验收报 `missing=1, unexpected=0` |
| 总数都是 3 行 6 件 | `000123` 和 `123` 仍区分。替换一条或改变一次重复归属时报 `missing=1, unexpected=1`。两条分配件数不符时报 `missing=2, unexpected=2`。这两项统计的是记录条数 |

另见 [A1:A1 范围和真缺行对照](../openpyxl-shipment-dimension/README.md) 与 [3.1.5 只读迭代实现](https://foss.heptapod.net/openpyxl/openpyxl/-/raw/3.1.5/openpyxl/worksheet/_read_only.py)。2026-12-14 的版本只查指定页的前两列，现行版本同时检查额外列，完整结果和清单驻留内存。大文件需另设体积、行数和处理时间上限并隔离暂存。原单表实验未验证真实供应商模板、清单可信来源、网络上传或数据库联调。

## 怎么核对结果

2026-12-04，Debian 13 x86_64 云电脑、CPython 3.12.16、openpyxl 3.1.5。测试实际生成 XLSX、关闭并重新打开，不使用 Excel GUI。

| 工作簿输入 | 实测 |
| --- | --- |
| 文本 `000123`、`123`、两个相邻长 ID 及带后缀 ID | 输出始终逐字匹配，五条记录与原数量一一对应 |
| 长 ID 作为数字写入，但格式设置为 `@` | 重新打开仍是数值类型、值不等于输入，导入报 `shipments!A3` |
| 数字 123 设置六位显示、公式 ID、小数数量 | 按实际类型拒绝，提示 A2 或 B2 |

若源文件已经丢失精度，需回原始系统重新导出，不能从显示格式还原。本实验不验证所有电子表格程序的显示行为。

- [openpyxl 官方教程](https://openpyxl.readthedocs.io/en/3.1/tutorial.html#loading-from-a-file) · [只读模式](https://openpyxl.readthedocs.io/en/3.1/optimized.html) · [官方字符串转写源码](https://openpyxl.readthedocs.io/en/3.1/_modules/openpyxl/compat/strings.html)

<a id="strict-columns"></a>

## 清单完全匹配，为什么还漏掉右侧一组运单？

**解决什么业务问题？** 西仓交来的表中，A、B 列与出库清单逐条一致。另一列同名件数被隐藏，或在空行右边的 C4、D4 又贴了一票。旧读法把迭代上限设为 B，根本见不到这些内容。本次复现中，隐藏的 C2 写了 99，首次上传仍返回 201。换成右侧多一票 `000999`、7 件的文件后，旧接口甚至返回 200 重放，数据库仍为 4 行 8 件。

**建议怎么使用？** 只在双方明确约定可见的 `shipments` 页只有两列业务值时使用。把整行检查放在[读取器](import_shipments.py)中，先排除额外内容，再校验原文编号、正整数件数及独立清单。额外列可能是另一批，也可能是备注，不能擅自并入或忽略。允许备注或附加字段时应另定有版本的列清单。需要区分同名表头的 Java 项目可参考 [POI 中文模板](../poi-shipment-literal-id/README.md#duplicate-headers)。

### 如何接入与重试

- [只读迭代](https://openpyxl.readthedocs.io/en/stable/optimized.html)先重置工作表声明范围，调用 `iter_rows()` 时不指定列上限。表头、普通行以及 A、B 均空的行，先查 C 列及其右侧。按 openpyxl 返回的值判定，非 `None` 一律报告首个多余坐标，含隐藏列、0、布尔假、空格和公式。保留 `data_only=False`。仅带格式而值为空的列放行。缺行或短行补空单元格，缺件数仍报 B 列原坐标。
- [一次交两仓](shipment_http.py)在开写事务前验完两份。若第二份不合格，修好后按原批号重新提交两份。重传也先验表，坏表不能凭相同的前两列取到重放成功。遇到响应丢失先 GET 查回执。新旧回执的摘要均只绑定验过的业务行，不足以证明历史文件没有额外列。
- [分次交表](resume_http.py)时已验东仓仍待收齐，只需补正西仓。旧程序已暂存的行没有保留右侧内容，切换前先隔离旧批并核对原件。旧版已登记的批次需按原文件和原始出库记录对账，不能清空回执重新登记。
- [按字节续传](byte_http.py)先确认字节完整，提交时才验表。错误文件留在 `READY`，原样重试不会修好。按[文件绑定规则](#byte-resume)核对旧批并为改过的文件使用新的上传身份。旧版已提交的文件再提交会重放回执，不能替代重新验原件。

### 怎么验证

在独立 Python 3.11+ 环境中，从仓库根运行。使用合成工作簿、回环随机端口和临时 SQLite 文件库。

```sh
lab=labs/openpyxl-shipment-text-ids
python3 -m pip install -r "$lab/requirements-http.txt"
python3 -B -m unittest discover -s "$lab" -v
python3 -B "$lab/verify_http.py"
python3 -B "$lab/verify_resume.py"
python3 -B "$lab/verify_bytes.py"
```

**2026-12-19 北京时间，macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0、Werkzeug 3.1.9、SQLite 3.50.4。** [本地测试](test_import_shipments.py)与原整批测试共 21 项。声明从 A1:H5 缩到 A1:B2，仍拒绝 G5，文件字节不变。仅带样式的 C1、E2、J5 不影响 A5 的前导零。另见[同次提交](verify_http.py)、[分次补交](verify_resume.py)和[字节提交](verify_bytes.py)的实测输出。

```text
PASS width HTTP: hidden/side=400 GET=404 rows=0 corrected=201 bad retry=400 clean retry=200 receipt=1 rows=4 pieces=8
PASS width resume: east=202 west=400 missing=west corrected=201 pending=0 bad retry=400 clean retry=200 rows=4 pieces=8
PASS width bytes: matching digest=READY commit twice=400 blocks retained receipts=0 rows=0
```

在测试库关闭前，另一连接查询以下两项。一次交两仓坏表得到 0、0 行 0 件。纠正后得到 1、4 行 8 件，再传坏表或重放合规文件均不改变结果。分次交表失败后 `pending_shipment_part` 只有东仓。按字节上传的坏表两次提交均无回执。

```sql
SELECT count(*) FROM shipment_batch;
SELECT count(*), coalesce(sum(quantity), 0) FROM shipment_entry;
```

- 另跑 `python3 -B labs/openpyxl-shipment-text-ids/verify_bytes.py --large`。第 51 块写入中断后从 50,000,000 字节继续，登记 420,000 行、840,000 件，逐行核对通过。取消、到期、归档、运单归属也已回归。
- [承运账户回归](verify_mysql_scoped_waybill.py)另在本机隔离的 MySQL 8.4.13 Linux arm64 容器上调用 `exercise`，PyMySQL 1.1.2。旧批和新批都在 C4 被拒绝，仍为 5 份回执、8 行、23 件，干净旧表重放成功。[原 Linux 命令](#mysql-carrier-account-ownership)限定其对应环境，本轮未运行该下载脚本。
- 增加了对实际宽度的扫描，需控制输入体积、行列规模和处理时间。只验约定来源的规范 XLSX 和指定页，其他页、图形、批注、无序或重复 XML 坐标、真实供应商文件、历史补录与废弃块清理未验证。

[只读工作表实现](https://foss.heptapod.net/openpyxl/openpyxl/-/raw/3.1.5/openpyxl/worksheet/_read_only.py) · [openpyxl 3.1.5](https://pypi.org/project/openpyxl/3.1.5/) · [选项与公式](https://openpyxl.readthedocs.io/en/stable/api/openpyxl.reader.excel.html) · [Werkzeug 重复字段](https://werkzeug.palletsprojects.com/en/stable/datastructures/#werkzeug.datastructures.MultiDict) · [SQLite 事务](https://sqlite.org/lang_transaction.html) · [返回场景](../../docs/scenarios/shipment-file-import.md#strict-columns)

<a id="multi-file-batch"></a>
## 同一批发货分成两份同名 Excel，怎样一起验收和登记？

**解决什么业务问题？** 东仓和西仓各交一份 `dispatch.xlsx`。两份各有两行四件。把东仓和西仓的表互换后，全批的运单明细和重复次数都没变，但分仓已经错了。重传一份也不能算收齐两份。

**建议怎么使用？** 上游能提供稳定的分片号和每片独立的出库清单，且整批小到能一次读完时，用分片号匹配文件，全部核对后再开一次 SQLite 写事务。适合单机登记。只有单文件约定的 Java 接口应继续拒绝多传，见[发货导入方案](../../docs/scenarios/shipment-file-import.md)。没有独立清单时不能从文件名或文件数推断是否齐全。

### 接入与恢复

1. 由认证上下文确定供应商，并从出库系统取已冻结的批次和清单。向 [register_batch.py](register_batch.py) 传入两组有序对列表。收件端先为同名文件分配独立暂存路径，保留每次出现的分片号，避免先按文件名或分片号建字典覆盖重复项。
2. 检查文件和清单的分片号集合完全一致且各自不重复。每片必须非空，调用 [read_verified_shipments](import_shipments.py) 验证可见的 `shipments` 页和每个「运单原文、件数」的出现次数。整批校验失败时，修正后重新提供全套文件，不能只传错误的一片。
3. [batch.sql](batch.sql) 用「供应商、批次号」唯一定位回执。先按分片号排序，再在片内按运单和件数排序，保留重复项，带版本标记计算 SHA-256。相同业务内容即使文件顺序、行序或样式不同也算重放。首次写入时用分片号和片内有效行序号保存明细，重复行不会被合并。摘要不证明文件字节相同或文件来源可信。
4. `BEGIN IMMEDIATE` 取得写权限后查询回执。首次在一个事务里写回执和所有明细，失败整批回滚。已有相同内容就返回原回执，若新的有效清单及文件与已登记内容不同则抛出 `BatchConflict`，保留原账并转人工。不要自动换批次号。默认允许跨批复用运单。约定一票一批时，另见[按供应商启用](#waybill-ownership)。
5. 遇到写锁忙时退出当前尝试，按任务预算退避后用原批次重试。结果未知时用 `lookup` 按供应商和批次号只读查已提交回执。查无记录时可能有写入尚未提交。库文件缺失或查询失败应暂停并核实库路径，正常读写不会创建空库。

### 最小调用

上面的测试命令会自动生成并清理真实 XLSX 和文件数据库。下面的接入示例在独立临时目录用两份合成文件验证过。复用时将本例的 Python 模块和建表脚本放在导入程序目录，提供两个独立的暂存路径，首次运行使用全新测试库。

```python
from contextlib import closing
from pathlib import Path
import sqlite3
from register_batch import lookup, register

# 首次为全新测试库建表。正常重试与查回执时不执行这一步。
db = Path("warehouse.db")
with closing(sqlite3.connect(db)) as conn:
    conn.executescript(Path("batch.sql").read_text(encoding="utf-8"))

# 两个路径是本次已暂存的文件。供应商与出库清单应来自独立、已授权的来源。
uploads = [("west", Path("right/dispatch.xlsx")), ("east", Path("left/dispatch.xlsx"))]
plan = [("east", [("000123", 2), ("000123", 2)]),
        ("west", [("123", 1), ("2127309374354919425-2", 3)])]
receipt, replayed = register(db, "S1", "B1", uploads, plan)
assert lookup(db, "S1", "B1") == receipt
assert (receipt.part_count, receipt.row_count, receipt.pieces) == (2, 4, 8)
assert register(db, "S1", "B1", uploads[::-1], plan) == (receipt, True)
```

### 实测与判定

2026-12-15，macOS 26.5 arm64，CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0、SQLite 3.50.4。从仓库根在上述虚拟环境运行 `python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v`。原 10 项与新增 [8 项批次测试](test_register_batch.py) 连续三次均为 `Ran 18 tests` 和 `OK`。关键输出如下。

```text
PASS conflict: same batch and totals but changed allocation, original receipt preserved
PASS replay: two same-name files, 4 rows/8 pieces, 1 receipt, second supplier independent
PASS competing plans: inserted=1 conflict=1, receipt and rows agree with winner
PASS rollback: receipt and 3 earlier rows rolled back, retry=1 receipt/4 rows/8 pieces
PASS correction: west numeric A3 or hidden target rejected, same batch corrected=4/8
PASS parts: missing/extra/duplicate/empty/swapped rejected, receipts=0 rows=0
PASS writers: pending receipt invisible, busy left 0/0, concurrent retry inserted=1 replayed=1, final=4/8
```

- 旧入口会读入名称正确但已隐藏的目标页。对同一合成文件，当前入口在写库前拒绝。西仓 A3 数字长号也拒绝，更正后同批可提交。
- 测试触发器只在一条回执和三条明细已写入时拒绝第四行。新连接查到两表都是空的，移除触发器后原批次登记一次。第二个供应商使用相同批次号独立登记。
- 独立连接持写锁并插入未提交回执时，查询不可见，另一个写入在 50 毫秒等待预算后报锁忙。另两组测试用线程屏障并发调用，核对相同或不同清单下的实际提交结果，未统计锁等待分布。

只覆盖可信来源的有界小表和单机 SQLite，每次只能有一个写事务。本节未联调供应商身份、清单冻结、网络上传、对象存储、跨批次业务冲突或承运商。相同业务行分布不能证明两份物理文件各自的出处。大表分段提交另需定义检查点与可见性。

[SQLite 事务与写锁](https://www.sqlite.org/lang_transaction.html) · [只读与禁止自动建库](https://sqlite.org/uri.html) · [Python sqlite3](https://docs.python.org/3.13/library/sqlite3.html) · [返回多文件场景](../../docs/scenarios/shipment-file-import.md#multi-file-batch)

<a id="multipart-batch"></a>
## 两仓同名发货表通过 HTTP 上传，怎样避免漏收和重复登记？

**解决什么业务问题？** 每仓一份 `dispatch.xlsx`，请求里可能有两次 `east` 和一次 `west`。如果只保留同名字段的第一个值，重复就消失了。客户端也可能交齐两份表后没读到响应，无法判断能否重传。

**建议怎么使用？** 仅当来源可信、文件小、一个请求交齐全套、单机写入可串行且已有独立分仓清单时，才用这个接收入口。若两仓分别发送请求，见[逐仓交表与重启后补缺](#resume-workbooks)。已在本地收齐的文件可直接调用[整批登记](#multi-file-batch)。如果业务只允许一份表，继续拒绝多传，见[单文件与多文件的选择](../../docs/scenarios/shipment-file-import.md)。

### 请求与入库

1. 首次在空库执行 [batch.sql](batch.sql)。在上传路由校验身份和批次权限后，按服务端出库记录取出已冻结清单。调用 [shipment_app](shipment_http.py) 时传入数据库路径、私有暂存目录、供应商、批次号和清单。示例只绑定合成的 `vendor-A` 和 `out-17`，不实现登录或冻结过程。
2. 客户端向 `/batches/out-17` 发 `POST multipart/form-data`，文件字段 `east`、`west` 各一次。拒绝普通表单字段。Werkzeug 用 `files.items(multi=True)` 保留每次出现，逐份写入请求专属临时目录，以序号命名。客户端文件名不参与分仓、路径拼接或去重。
3. [register](register_batch.py) 先检查片数和片号，再用 [openpyxl](import_shipments.py) 核对每份表。东仓有两行相同的 `000123`，每行两件。西仓为 `123` 一件及 `2127309374354919425-2` 三件。两仓互换时总量相同，分仓核对仍应拒绝。通过后才在 SQLite 中一次写回执和全部四行。
4. 同路径 `GET` 只查已提交回执。响应丢失时先核对供应商、批次、摘要以及 `part_count=2`、`row_count=4`、`pieces=8`。404 仅表示本次没查到，也可能尚未提交。确认批次和权限无误后，限次退避，按原批次重传全套，不能新建批次绕过去。

| POST 结果 | 业务含义及处理 |
| --- | --- |
| 201 / 200 | 首次提交 / 原内容重放。核对 `receipt` 与 `replayed`，后者由 false 变为 true。 |
| 400 / 413 | 分片或验单失败 / 请求超限。修正后重新提交全套。示例限制请求体 256 KiB、最多 8 个 MIME 部分，业务清单仍只接受指定两份。 |
| 409 | 同批换内容，或启用[跨批限制](#waybill-ownership)后撞到旧运单。根据错误消息区分，保留原账并人工核查。 |
| 503 | 存储异常。先查原回执，排除写锁、磁盘或约束问题再重试。不能据此断言已经回滚。 |

### 复现和核对

HTTP 测试使用 `unittest.TestCase.enterContext`，请在仓库根目录用独立 Python 3.11+ 环境执行。第一组运行已有表格和本地事务测试，第二组通过真实 TCP 请求本机随机端口。每个用例都生成独立工作簿和数据库，核对后释放端口并清理文件。

```sh
python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements-http.txt
python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v
python3 -B labs/openpyxl-shipment-text-ids/verify_http.py
```

2026-12-15 在 macOS 26.5 arm64、CPython 3.13.7、Werkzeug 3.1.9、MarkupSafe 3.0.4、openpyxl 3.1.5、et-xmlfile 2.0.0 和 SQLite 3.50.4 上，18 项回归和 [5 项 HTTP 测试](verify_http.py)通过。后者用另一条连接逐行核对数据库中的分片、行序、运单原文和件数，同时检查回执及暂存目录。

```text
PASS HTTP: changed server plan and matching files=409, original receipt and rows preserved
PASS HTTP: part/byte limits=413, receipts=0 rows=0, ResourceWarning=0
PASS HTTP: client closed unread, GET=200, reversed retry=200, receipt unchanged, 4 rows/8 pieces
PASS HTTP: duplicate/missing/extra/form/swapped/bad=400, receipts=0 rows=0
PASS HTTP: fourth row failed=503, GET=404, 0/0, retry=201, 1 receipt/4 rows/8 pieces
```

- 在隔离副本仅把 `items(multi=True)` 改为 `items()`，重复东仓请求误获 201。仅依赖请求默认关闭逻辑时，第九个分片触发 413，解析器还没填充 `request.files`，出现 8 条未关闭流警告。现在创建流时即登记关闭操作，超限后也释放。
- 使用 SQLite 触发器在已插入三行时拒绝第四行，核对回执与明细均为零，移除触发器后原批次重交成功。断线用例由客户端发完请求就关闭连接，不读取响应，未控制服务端提交与断开的先后顺序。
- 只验证回环地址上串行开发服务器和合成小表。请求上限不能约束 XLSX 解压体积。本节未验证不可信文件、生产网关、跨请求续传、HTTP 并发、供应商鉴权、跨批次去重、MySQL 多文件提交或实际交运。

[Werkzeug MultiDict](https://werkzeug.palletsprojects.com/en/stable/datastructures/#werkzeug.datastructures.MultiDict) · [上传流接口](https://werkzeug.palletsprojects.com/en/stable/wrappers/#werkzeug.wrappers.Request._get_file_stream) · [解析器测试](https://github.com/pallets/werkzeug/blob/3.1.9/tests/test_formparser.py) · [开发服务器限制](https://werkzeug.palletsprojects.com/en/stable/serving/) · [返回场景](../../docs/scenarios/shipment-file-import.md#multipart-batch)

<a id="waybill-ownership"></a>
## 发货表换个批次号再传，怎么避免同一票运单登记两次？

**先确认供应商怎么分批。** 同一批里，一票运单可以占多行，甚至跨仓。若供应商保证在全部保留历史中每票只属于一批，建议在[多文件整批登记](#multi-file-batch)上启用按供应商限制。只认批次号挡不住换号重传。直接给运单列加唯一约束又会拒绝合法的同批多行。允许跨批拆分的供应商保留默认模式。

### 接入和恢复

1. 在已有 [batch.sql](batch.sql) 库上，管理端先调用 [enable_single_batch(db, supplier)](register_batch.py)。由服务端确定供应商与冻结清单。启用成功才开放该供应商写入，首次返回 `True`，已启用返回 `False`。客户端不能选择开关。
2. 同一 `BEGIN IMMEDIATE` 内建立查询索引、按原文运单统计不同批次数、安装策略表及插入触发器、登记供应商。发现跨批旧账抛 `ShipmentConflict`，同名对象 SQL 与预期不完全一致也停止并回滚，保留历史。先核对原清单、回执与对象定义，人工确认后再执行。锁忙时退避重试整个启用操作。失败后默认规则可能仍允许上传，入口必须保持关闭。
3. [register](register_batch.py) 仍先核对各仓 XLSX 再进写事务。原批原内容重放原回执。新批次先写回执，再逐行写明细。触发器只拦已启用供应商在另一批登记过的同一文本运单，换仓或改件数也拦。`000123` 和 `123` 分开，其他供应商互不影响。
4. SQLite 的 `RAISE(ABORT)` 在此只撤销失败语句。第四行冲突时，写连接还能查到回执和前三行。[登记函数](register_batch.py) 必须显式回滚整笔事务。只有约束错误码和专用消息都匹配才转为跨批冲突。提交前其他连接看不到这笔回执。
5. [HTTP 入口](shipment_http.py) 对跨批冲突回 409 和 `waybill already registered in another batch`。保留原账，停下自动重试，核对重复来源。只有确认新批未入账、重新核准完整清单并修正文件后才整批重交。原批换内容同样是 409，需按错误消息区分。其他存储错误回 503。断线先按原键查询，404 也可能仍在处理，退避后查回执或原样重放。

### 最小复现与核对

在仓库根目录使用隔离的 Python 3.11+ 环境。下面的演示生成两份真实 XLSX，验证重放、冲突和另一条连接读出的总量。

```sh
python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements-http.txt
(
  cd labs/openpyxl-shipment-text-ids || exit 1
  python3 -B - <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from register_batch import ShipmentConflict, enable_single_batch, lookup, register
from verify_http import PLAN, workbook

with TemporaryDirectory(prefix="shipment-demo-") as tmp:
    root = Path(tmp)
    db = root / "demo.db"
    with closing(sqlite3.connect(db)) as init:
        init.executescript(Path("batch.sql").read_text())

    uploads = []
    for part, rows in PLAN:
        path = root / f"{part}.xlsx"
        path.write_bytes(workbook(rows))
        uploads.append((part, path))

    # 仅演示已核准的供应商，正式接入时策略由管理端预先启用。
    enable_single_batch(db, "A")
    first, replayed = register(db, "A", "B1", uploads, PLAN)
    assert not replayed and register(db, "A", "B1", uploads, PLAN) == (first, True)
    try:
        register(db, "A", "B2", uploads, PLAN)
    except ShipmentConflict:
        assert lookup(db, "A", "B2") is None
    else:
        raise AssertionError("expected a cross-batch conflict")
    with closing(sqlite3.connect(db)) as observer:
        counts = observer.execute("""
            SELECT (SELECT count(*) FROM shipment_batch), count(*), sum(quantity)
            FROM shipment_entry
        """).fetchone()
        assert counts == (1, 4, 8)
        print("PASS demo: B1 replayed, B2 rejected, receipts/rows/pieces =", counts)
PY
)
python3 -B labs/openpyxl-shipment-text-ids/verify_ownership.py
python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v
python3 -B labs/openpyxl-shipment-text-ids/verify_http.py
```

2026-12-15，macOS 26.5 arm64，CPython 3.13.7，SQLite 3.50.4，openpyxl 3.1.5，et-xmlfile 2.0.0，Werkzeug 3.1.9，MarkupSafe 3.0.4。演示输出末尾为 `(1, 4, 8)`，依次为回执、明细、件数。未启用时同一供应商换批重传得到 `(2, 8, 16)`，历史检查会阻止直接启用。[7 项验证](verify_ownership.py)及原 18 项回归、5 项 HTTP 验证均通过。

```text
PASS ABORT: writer still sees receipt + 3 rows, observer sees no probe, rollback leaves 1/4/8
PASS migration: unrelated same-name trigger preserved, no opt-in or partial DDL
PASS failures: busy activation retried, unrelated trigger=503, no receipt or entries
PASS history: same files under A/B=2 receipts/8 rows/16 pieces, opt-in blocked, data intact
PASS HTTP: identical retry under new batch=409, last row overlap=409, GET=404, original=200/4/8
PASS correction: out-18 accepted=201, replay=200, total=2 receipts/8 rows/15 pieces
PASS competing batches: saved=1 conflict=1, winner replayed, loser absent, rows=2 pieces=3
PASS scope: same batch across parts kept, 000123 != 123, independent suppliers and opt-out OK
```

HTTP 用例将旧批 `out-17` 东仓的 `000123` 放在新批 `out-18` 西仓末行，件数从 2 改为 9。失败后仍为 1 张回执、4 行、8 件。修正后首次提交返回 201，重放返回 200，合计 2 张回执、8 行、15 件。并发用例用两个线程独立连接同一 SQLite 文件，结果一批成功一批冲突，未指定赢家。HTTP 只测回环串行请求。

只覆盖保留全部明细、只追加且使用该写入入口的本地库。修改或删除历史、归档后再导入、跨承运商或账户回收单号、号码归一化、鉴权、实际交运和 MySQL 均未验证。运单可复用时，需先定义承运商、账户与本次交运的稳定标识。

[SQLite 3.50.4 触发器测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/trigger3.test) · [写锁测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/lock3.test) · [Python sqlite3 事务控制](https://docs.python.org/3.13/library/sqlite3.html#transaction-control) · [返回业务场景](../../docs/scenarios/shipment-file-import.md#waybill-ownership)

<a id="resume-workbooks"></a>
## 东仓今天交表，西仓稍后另发请求，如何保留进度并一次登记？

**解决什么业务问题？** 两仓各交一份同名的 `dispatch.xlsx`。第一份上传成功后服务重启，第二份又可能误传或重传。仓管需要只补缺的整份工作簿，不能提前把一半运单登记为成功。

**建议怎么使用？** 仅对来源可信、单批小、单机 SQLite 写入能串行的场景使用。每次 POST 一份完整 XLSX。服务先对照出库系统给出的分仓清单，保存已核对的业务行。最后一份通过时，清除进度、写回执和所有明细共用一次提交。若能一次交齐，选[单请求多表](#multipart-batch)可省掉跨请求的进度管理。一份工作簿中途断线可另选[按整块续传](#byte-resume)。

### 哪些位置接入

1. **部署时**在新库先执行 [batch.sql](batch.sql)，然后执行一次 [resume.sql](resume.sql)。已有相同登记表的库只需后者，先停写并核对表结构。新增 `pending_shipment_part` 主键为供应商、批次、分片。触发器阻止[原整批入口](shipment_http.py)覆盖还在收件的同一批次。已经提交的相同内容仍可通过原入口回放。
2. **请求入口**在鉴权之后由服务端绑定供应商、业务批次和独立清单。用 [resume_app](resume_http.py) 建立 WSGI 应用，传已有数据库、专用暂存目录、供应商、批次号、清单。运行时须能按原批次重新取得相同清单。例程的清单是 `[("east", [("000123", 2), ("000123", 2)]), ("west", [("123", 1), ("2127309374354919425-2", 3)])]`。分片名由服务端约定，不能用客户端文件名推断。
3. **验单**复用 [Werkzeug 文件接收和关闭逻辑](shipment_http.py)与 [openpyxl 两列校验](import_shipments.py)。请求体最多 256 KiB，每次只准一个文件字段，保留重复字段以便拒绝。工作表名 `shipments`，列为文本 `shipment_id`、正整数 `quantity`。逐项核对重复次数，保留首次有效行序。请求临时文件在返回前清理，库中只保留业务行和整批摘要。
4. **进度与提交**共用 [SQLite 写事务与登记函数](register_batch.py)。先在锁外读 XLSX，再用 `BEGIN IMMEDIATE` 串行核对回执和暂存行。沿用 `shipment-v1` 摘要，覆盖全部分片、运单原文、件数和重复次数，忽略文件名、样式和行顺序。未收的西仓清单改变也会使摘要不符。每次重读都将暂存行和清单比对。收齐后在同一事务中删除进度、插入回执和明细，提交失败则回滚至本次请求之前。
5. **恢复页面**用同一地址 GET，在一个只读快照里查回执和缺片。两个请求并发返回时，早先的 202 可能比 201 更晚到达，不能用它反向覆盖已确认的完成状态。超时先查再重试，查询只能说明当前可见状态。

| 对 `/uploads/out-17` 的请求 | 结果与下一步 |
| --- | --- |
| GET | 200，`EMPTY` 尚无进度，`RECEIVING` 读取 `missing`，只有 `COMMITTED` 才带正式回执。 |
| POST，multipart 字段 `east` | 202，缺 `west`，正式表为空。同片重放仍为 202，`replayed=true`。 |
| POST，multipart 字段 `west` | 201，首次整批提交。提交后再上传任一匹配分片返回 200 和同一回执。两仓也能逆序到达。 |
| 400 / 413 | 文件或清单校验失败、字段数错误或超过请求限制。更正后只交缺片。已提交时仍会校验重交文件。 |
| 409 | 原批次清单冲突、绕过在途批次或启用[跨批限制](#waybill-ownership)后运单撞旧账。先核对原清单与归属，不能用新批号绕过。 |
| 503 或未读到响应 | 用原范围 GET。锁忙可退避后重试。持续报错或暂存行不符时暂停该批，核对原始证据，不得直接删除进度。 |

### 复跑和验收

在仓库根用独立 Python 3.11+ 环境执行。前 3 组回归原路径，最后一组用真实 TCP、临时 XLSX 与文件数据库验证分次上传。

```sh
lab=labs/openpyxl-shipment-text-ids
python3 -m pip install -r "$lab/requirements-http.txt"
python3 -B -m unittest discover -s "$lab" -v
python3 -B "$lab/verify_http.py"
python3 -B "$lab/verify_ownership.py"
python3 -B "$lab/verify_resume.py"
```

2026-12-15 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4（DELETE 日志）、Werkzeug 3.1.9、MarkupSafe 3.0.4、openpyxl 3.1.5 和 et-xmlfile 2.0.0 上实测。原 18、5、7 项分别通过。[分次上传测试](verify_resume.py)应为 9 项全部通过，退出码 0。关键输出如下。

```text
PASS concurrent HTTP: two final posts entered together, 201 + 200, same receipt and 4 rows
PASS plan: change to unreceived part and all-at-once bypass both 409; original plan completes
PASS rollback: row 4 failed, 0 receipts/0 entries, east retained; west-only retry 201
PASS validation: 400/413 leave progress intact; reordered retry preserves first ordinals; full upload replays
PASS restart: east 202, server terminated, GET missing west; unread last reply, 1 receipt/4 rows/8 pieces
PASS reader held: rollback journal observed, final POST 503, east retained, west retry 201
PASS damaged progress: equal pieces with wrong ID fail closed; restored rows allow completion
PASS supplier: shared batch ID kept separate, ownership conflict 409, no third receipt
PASS different parts: concurrent first arrivals give 202 + 201; GET committed, no pending rows
```

[测试夹具](verify_http.py)使用另一连接逐行检查。第一份提交后只有一条进度，正式回执和明细均为零。完整提交后进度为空、回执一张、明细四行八件，`000123` 两行与 `123` 一行互不合并。在第四行报错时，触发器已看到前三行和未提交回执，回滚后东仓仍在。另用读事务保持共享锁，观察到回滚日志出现，写请求超时后只重交西仓即可完成。

**边界**　终止服务发生在收到首份 202 之后。末份未读响应的测试没有控制断线与提交的先后。并发用例在 HTTP 入口会合，没有测吞吐或分布式写入。仅绑定清单的业务内容，不冻结上游计划、不保存原文件。暂存不占用跨批运单归属，冲突可能到末片才发现。本节原测试不含取消，主动撤回另见[取消与末份竞争](#cancel-workbooks)。超期清理见[固定收件期限](#expire-workbooks)。未实现鉴权，未测掉电、恶意压缩包、实际交运或 MySQL 多文件事务。

[Werkzeug 重复字段](https://werkzeug.palletsprojects.com/en/stable/datastructures/) · [3.1.9 解析测试](https://github.com/pallets/werkzeug/blob/3.1.9/tests/test_formparser.py) · [openpyxl 只读工作表](https://openpyxl.readthedocs.io/en/3.1/optimized.html) · [SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [回滚日志与锁](https://www.sqlite.org/lockingv3.html) · [SQLite 3.50.4 官方测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/lock.test) · [返回业务场景](../../docs/scenarios/shipment-file-import.md#resume-workbooks)

<a id="cancel-workbooks"></a>
## 东仓已上传，西仓还没交，怎样取消整批且不让迟到文件重新入账？

**解决什么业务问题？** 操作员发现这批不该继续导入。只删进度会重新开放批次号，迟到的整批请求就能把已撤回的 4 行、8 件登记成功。另一个风险是操作员确认取消之前，又有人交了文件。

**建议怎么使用？** 对有独立分仓清单、整批一次登记的小表，在同一个 SQLite 文件中永久保留供应商和批次号的取消记录，只清除这一批已校验的暂存行。取消只适用于还没收齐的导入。若只是暂缺西仓，继续[查询并补缺](#resume-workbooks)。已经登记的批次要核对回执，另走授权纠错。撤回上传不会撤销真实交运。

### 在项目里接入

1. 在维护窗口暂停写入，核对结构和备份。新库按 [batch.sql](batch.sql)、[resume.sql](resume.sql)、[cancel.sql](cancel.sql) 顺序各执行一次。已有续传表只加最后一份迁移，保留在途进度。两个触发器分别挡住对正式回执和暂存表的迟到插入。同步升级所有写入口。旧代码可能仍把拒绝当作存储错误。
2. 每个请求先校验身份，再用服务端确定的供应商、批次、不可变清单和授权绑定 [WSGI 应用](resume_http.py)。`database` 和 `staging` 是本机 Path，后者为专用空目录。沿用[两列小表校验](import_shipments.py)。`can_cancel` 取当前操作者的布尔权限。禁止从表单、查询串或版本值推导权限，也不要把有权限的实例共享给其他主体。

```python
from resume_http import resume_app

def bind_uploads(database, staging, supplier, batch_id, frozen_plan, can_cancel):
    return resume_app(database, staging, supplier, batch_id, frozen_plan,
                      allow_cancel=can_cancel)
```

3. 向 `/uploads/out-17` 发送 GET。仅已获取消权限且处于 `RECEIVING` 的请求返回 `version`。确认仍缺哪些仓后，向同一路径发送空正文 DELETE，带请求头 `X-Upload-Version`，值为刚审阅的版本。版本由供应商、批次、整份清单摘要和已收仓集合计算。同内容重传不会改变它。
4. [取消处理](cancel_upload.py)和末份 POST 都通过 [BEGIN IMMEDIATE](register_batch.py) 先获得写入权再复核。检查原终态、暂存内容和版本后，取消操作登记终态并删除匹配的暂存行，核对影响行数。只有事务提交后才应答。若末份先提交，取消返回 409，完整回执和明细保留。取消先提交则有效的迟到上传返回 409，包括[整批接口](shipment_http.py)。

| 操作结果 | 下一步 |
| --- | --- |
| 200 且 `CANCELLED` | 查看 `removed_parts`，原版本重复取消会得到 `replayed=true`。进度 GET 仍显示已取消。只查正式回执的旧 GET 可能为 404，不能据此判定批次可用。 |
| 400 或 405 | 检查版本头、空正文及授权。取消默认关闭。 |
| 409 | 查最新进度和原清单。进度已变时重新交给操作者决定，不能自动拿新版本重发。空批次、已提交批次也不能取消。 |
| 503、超时或服务退出 | 先恢复可写数据库并查进度，核对迁移和回执。仍为原进度且决策有效时，退避后用原版本重试。清理失败会回滚取消标记和暂存删除。 |

### 在仓库根目录复现

使用支持 sqlite3 的独立 Python 3.11+ 环境。测试用本机随机回环端口和临时文件库，生成真实 XLSX。强停只针对测试创建的子进程。

```sh
lab=labs/openpyxl-shipment-text-ids
python3 -m pip install -r "$lab/requirements-http.txt"
python3 -B "$lab/verify_cancel.py"
```

[验收脚本](verify_cancel.py)应输出 `Ran 9 tests` 和 `OK`，退出码 0。脚本自动查询独立连接并清理临时库。在自己的隔离库可按下列顺序核对暂存分片、取消记录、正式回执、正式明细。示例仅收东仓为 `1/0/0/0`，取消后为 `0/1/0/0`，末份胜出为 `0/0/1/4`。同一批不会同时有取消记录和正式回执。

```sql
WITH k(supplier, batch_id) AS (VALUES ('vendor-A', 'out-17'))
SELECT
  (SELECT count(*) FROM pending_shipment_part JOIN k USING(supplier, batch_id)) AS pending,
  (SELECT count(*) FROM cancelled_shipment_upload JOIN k USING(supplier, batch_id)) AS cancelled,
  (SELECT count(*) FROM shipment_batch JOIN k USING(supplier, batch_id)) AS receipts,
  (SELECT count(*) FROM shipment_entry JOIN k USING(supplier, batch_id)) AS entries;
```

2026-12-16 北京时间，macOS 26.5 arm64，CPython 3.13.7、SQLite 3.50.4 回滚日志模式、Werkzeug 3.1.9、MarkupSafe 3.0.4、openpyxl 3.1.5、et-xmlfile 2.0.0。以下为三次运行一致的关键输出。原有验单、登记、HTTP、跨批归属及续传 39 项回归通过。

```text
PASS reservation: both direct inserts blocked, revised/full 409, missing batch guard 503
PASS rollback: cleanup failed 503, counts=1/0/0/0, reviewed retry 200
PASS cancel first: DELETE 200, last POST 409, CANCELLED 0/1/0/0
PASS scope: stale view/changed plan/other supplier token 409, removed=2, B committed 5 rows
PASS unsafe delete: EMPTY, late full upload 201, 1 receipt/4 rows/8 pieces
PASS unread DELETE: replay 200, fresh process CANCELLED, late parts/full 409, counts=0/1/0/0
PASS last part first: POST 201, DELETE 409, COMMITTED 0/0/1/4, 8 pieces
PASS safeguards: missing migration/guard 503, empty 409, invalid input 400/404, progress intact
PASS SIGKILL: before commit RECEIVING, after commit before headers CANCELLED, retry replayed
```

并发测试用读事务延迟提交，观察到第一位写者的回滚日志，等另一请求进入 WSGI 后才放开读锁。分别验证两种顺序。强停测试一侧在日志出现且读锁仍阻止提交时结束服务，另一侧用独立连接确认取消已提交，在发送响应头之前结束服务。两次均核对断线、重开库和 `quick_check`。这不能说明断电后磁盘的表现。

边界包括单机单库、可信小文件、固定清单和不复用批次号。保留取消记录有存储成本。清理指删除暂存业务行，不保证物理擦除或回收库文件空间。本节仅验手动取消。未测生产鉴权、归档后复用、外部交运、MySQL 多文件事务或数据库回退。应用检查迁移对象名称与类型，部署时仍需核对实际定义。

[SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [回滚日志与读锁](https://www.sqlite.org/lockingv3.html) · [触发器与 ABORT](https://www.sqlite.org/lang_createtrigger.html) · [3.50.4 触发器测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/trigger3.test) · [3.50.4 写锁测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/lock3.test) · [Werkzeug 请求头](https://werkzeug.palletsprojects.com/en/stable/wrappers/) · [3.1.9 HTTP 服务源码](https://github.com/pallets/werkzeug/blob/3.1.9/src/werkzeug/serving.py) · [openpyxl 只读模式](https://openpyxl.readthedocs.io/en/3.1/optimized.html) · [返回业务场景](../../docs/scenarios/shipment-file-import.md#cancel-workbooks)

<a id="expire-workbooks"></a>
## 发货表始终缺一仓，补扫还没跑，超期的末份能入账吗？

**解决什么业务问题？** 东仓已经交表，西仓超过约定时间才交。如果只靠后台定时清理，扫描前的末份仍可能完成整批登记。若只在请求里判断，永远没人补交的批次会一直占着暂存。

**建议怎么使用？** 业务明确约定固定收件窗口、允许永久保留已取消的批次号时，用写入检查拦住迟交，再由已有作业分批清理无人继续上传的批次。若迟交仍可协商，保持[查缺补交](#resume-workbooks)和[按进度手工撤回](#cancel-workbooks)。能一次交齐时可用[单请求多表](#multipart-batch)，省去跨请求计时。

### 配置收件期限

在独立测试库按序执行 [batch.sql](batch.sql)、[resume.sql](resume.sql)、[cancel.sql](cancel.sql)、[expiry.sql](expiry.sql)，已有前三项时只迁移最后一项。先停写并核对表、触发器和所有写端，再按授权供应商配置。例如约定首份有效表写入后半小时内收齐，执行一次下列配置。

```sql
INSERT INTO shipment_expiry_policy(supplier, window_ms) VALUES ('vendor-A', 1800000);
```

- [Werkzeug 接收文件](shipment_http.py)，[openpyxl 核单](import_shipments.py)，[分仓接口](resume_http.py)绑定上游独立清单。SQLite 在首份有效分片写入时按本机 UTC 时钟固定截止毫秒，随事务一起生效或回滚。无效文件、重复交表、补交其他仓和改配置都不能延长当前批次。
- 未配置的供应商不计时。迁移前或启用前就已收件的批次没有可靠首收时间，继续补齐或人工核查后撤回。不要按部署时间批量推算截止时间。
- GET `/uploads/out-17` 只读。计时中可查 `expires_ms` 和 `expired`。若为 `RECEIVING` 且 `expired=true`，停止催交，等待清理。若业务仍要发货，应核对原回执及取消结果，另走授权新批次流程。

### 请求和补扫共用一条关闭路径

1. 通过验单的 POST 获得 [SQLite 写锁](register_batch.py)后重读暂存。达到截止时间时，[同一事务写取消记录并删除暂存](cancel_upload.py)，提交后返回 409。自动关闭由供应商策略控制，无需授予上传者 DELETE 权限。预检后若恰好跨过期限，分片或回执的插入触发器会拒绝写入，整笔事务回滚，留给下次补扫。这里按**写入检查时刻**裁决，不能保证磁盘提交或 HTTP 回包在截止前完成。
2. 已有作业调用 [sweep_once](expire_uploads.py)。`database` 为库文件的 `Path`，`resolve_manifest(supplier, batch_id, plan_digest)` 从可信来源取原来的分仓清单，格式同 [PLAN](verify_http.py)。默认只读查询候选（需要记住已扫到期的批次时改用[回拨保护](#clock-rollback)），在锁外取清单，再逐批取得写锁复核摘要、已收内容、终态和当前期限。成功登记或手动取消都在各自事务中移除计时行。
3. 调用 `page = sweep_once(database, resolve_manifest, limit=50, after=cursor)`，首次 `cursor=None`。检查 `page.results`，把 `page.next_cursor` 传给下一页。游标按截止毫秒、供应商、批次号排序，同一毫秒的异常批次也不会挡住后页。到 `None` 为止，整轮完成后下次从头复查。单次预算不够时保留游标续扫。示例未部署常驻调度器。

| 结果 | 如何恢复 |
| --- | --- |
| `EXPIRED` | 本次已清除暂存。GET 可见 `CANCELLED`，与人工取消共用记录，不能据此区分原因。分仓和整批重传均不能重开。 |
| `COMMITTED`、`CANCELLED`、`NOT_DUE` | 候选已失效或尚未到期。保留已提交结果，无需反向操作。 |
| `CHECK_PLAN`、`CHECK_PLAN_OR_STORAGE` | 原清单缺失、内容异常或数据库操作失败。保留核查线索并报警，恢复原清单和存储后从头重扫。读取整页失败时保留原游标退避重试。 |
| HTTP 503、断线或超时 | 先查进度和回执。清理事务回滚时暂存和截止行都应仍在，排障后重试。不要单独删除计时或取消记录。 |

### 复现与核账

在仓库根、独立 Python 3.11+ 环境运行。脚本使用真实 XLSX、回环随机端口和临时 SQLite 文件，自动核账后清理。

```sh
lab=labs/openpyxl-shipment-text-ids
python3 -m pip install -r "$lab/requirements-http.txt"
python3 -B "$lab/verify_expiry.py"
```

[验收脚本](verify_expiry.py)应显示 `Ran 7 tests`、`OK`，退出码 0。自己的测试库可查下列两条 SQL，再用[四项核账查询](#cancel-workbooks)对照暂存、取消、回执、明细。仅东仓入库为 `1/0/0/0`，到期未清时出现在第二条查询中，清理后两条查询都没有该批次，四项为 `0/1/0/0`。正常收齐为 `0/0/1/4`，共 8 件。

```sql
SELECT supplier, batch_id, expires_ms FROM shipment_expiry_deadline;
SELECT supplier, batch_id, expires_ms FROM shipment_expiry_due;
```

2026-12-16 北京时间，macOS 26.5 arm64，CPython 3.13.7、SQLite 3.50.4 回滚日志模式、Werkzeug 3.1.9、MarkupSafe 3.0.4、openpyxl 3.1.5、et-xmlfile 2.0.0。连续三次得到以下关键输出，原文件校验与批次登记 18 项、HTTP 5 项、跨批归属 7 项、续传 9 项和手动取消 9 项回归通过。

```text
PASS frozen: invalid=400, replay + north + policy change + reopen kept deadline, injected overdue, removed=2, rescan empty, stale=CANCELLED
PASS cursor: tied deadlines, malformed A and missing B retained, C expired, restored plans swept A+B
PASS opt-in: pre-migration progress and unconfigured supplier remain untimed
PASS guards: overdue part and receipt both blocked, prior progress intact, missing trigger=503
PASS sweep: real timeout, missing/changed plan retained, delete failure=503, rollback=1/0/0/0 with deadline, retry=EXPIRED 0/1/0/0
PASS terminal: A completed=201 1 receipt/4 rows/8 pieces, B manual cancel=200, same ID, deadlines=0
PASS lock: last XLSX staged before deadline, writer released after deadline, no sweep, POST=409, full=409, pending/cancel/receipt/rows=0/1/0/0
```

等待写锁用例采用 1 秒窗口，测试线程在截止前观察到末份文件已经落到暂存目录，等 SQLite 时钟到期后才让独立连接释放写锁。清理失败用例实际等待 250 毫秒窗口到期，并在删除时用触发器注入错误。多仓冻结、旧写端和同截止时间翻页用例在隔离库把截止值设为 0。未实际等待半小时，未测主机时钟回拨、生产调度、真实供应商鉴权、取消记录归档复用或 MySQL 多文件事务。

[SQLite 时间函数](https://www.sqlite.org/lang_datefunc.html) · [3.50.4 时间测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/date.test) · [写事务](https://www.sqlite.org/lang_transaction.html) · [触发器回滚范围](https://www.sqlite.org/lang_createtrigger.html) · [多列游标](https://www.sqlite.org/rowvalue.html) · [Werkzeug 多值文件字段](https://werkzeug.palletsprojects.com/en/stable/datastructures/) · [openpyxl 只读模式](https://openpyxl.readthedocs.io/en/3.1/optimized.html) · [业务选型](../../docs/scenarios/shipment-file-import.md#expire-workbooks)

<a id="clock-rollback"></a>
## 分仓交表已经扫到超期，清单暂缺，时钟回拨后还能补交吗？

**解决什么业务问题？** 东仓已交表，西仓迟到。补扫发现收件期限已过，但取不到原清单，只能暂缓清理。若此时系统时间回到截止前，[原只读补扫](#expire-workbooks)没有留下到期记录，西仓仍可能拿到 201，整批入账。

**建议怎么使用？** 如果业务约定一经补扫确认超期就不能恢复收件，在当前 SQLite 库为每页记录到期事实。**先提交到期标记，再到锁外取清单。** 这样即便清单暂缺，已标记的批次也不会因时钟回拨重新接受末表。仍须核对原清单和暂存内容才能取消，不能凭时间直接删除。允许协商延长的批次宜保留[人工撤回](#cancel-workbooks)，不要启用不可逆的自动关闭。

### 接入现有作业

1. 先按[固定期限](#expire-workbooks)建立分仓库并配置供应商。停写、备份并核对原结构后，一次性完整执行 [expiry-seen.sql](expiry-seen.sql)。它在原截止表末尾加 `due_seen`，替换到期视图，保留原四列和截止值。原有计时行初值为 0，不追认此前扫过的历史。没有可靠首收时间的旧批次仍需人工处理。
2. **只迁移不会自动启用。** 所有负责记录到期的作业都要给 [sweep_once](expire_uploads.py) 传 `remember_due=True`。默认仍是只读选页。新模式要求可写连接，缺少新列时即使候选为空也会报错。部署时还要核对视图和原触发器，不能只手工加列。
3. `database` 是库文件的 `Path`。沿用[独立清单](verify_http.py)和原来的 `resolve_manifest(supplier, batch_id, plan_digest)`。首次 `cursor=None`，每次处理一页，成功返回后再保存下一页游标。按截止时间、供应商和批次号依次翻页，每轮从头重查上次失败的批次。

```python
from expire_uploads import sweep_once

page = sweep_once(database, resolve_manifest, limit=50, after=cursor, remember_due=True)
print(list(page.results.values()), page.next_cursor)
```

4. 页内在同一个 `BEGIN IMMEDIATE` 事务中查到期行，按查询时的原键、截止值和摘要逐行标记。标记时不再用第二个时刻筛选。任何一行失败就回滚整页，不查清单，保留原游标退避重试。每页多一次短写事务，会与上传争写锁，建议按允许的等待时间调整页大小。
5. 释放锁后逐批取清单，[关闭事务](cancel_upload.py)再核对终态、原计划和暂存。查不到计划返回 `CHECK_PLAN`，计划冲突或关闭失败可见 `CHECK_PLAN_OR_STORAGE`。暂存和到期标记都保留，排障后从头重扫。若[分仓 POST](resume_http.py)已经按可信清单取消，补扫只读回 `CANCELLED`。断线后先查进度和回执，不能单独删除标记、取消记录或复用原号。

### 复现与核账

在独立 Python 3.11+ 环境，从仓库根运行。测试需要本机回环端口和可写临时目录。

```sh
lab=labs/openpyxl-shipment-text-ids
python3 -m pip install -r "$lab/requirements-http.txt"
python3 -B "$lab/verify_clock_rollback.py"
python3 -B "$lab/verify_expiry.py"
```

[新断言](verify_clock_rollback.py)应显示 `Ran 9 tests` 和 `OK`，[原期限回归](verify_expiry.py)为 7 项。在测试中看到 `CHECK_PLAN` 后、恢复清单前，可在同一测试库执行下列查询。示例每次结束都会清理临时库。

```sql
SELECT d.supplier, d.batch_id, d.expires_ms, d.due_seen,
       (q.batch_id IS NOT NULL) AS due
FROM shipment_expiry_deadline AS d
LEFT JOIN shipment_expiry_due AS q USING(supplier, batch_id)
WHERE d.supplier='vendor-A' AND d.batch_id='out-17';
```

回拨到截止前，受保护批次的最后两列仍为 `1,1`，GET 仍显示原截止值和 `expired=true`。关闭后计时行消失，须再查[四项核账](#cancel-workbooks)。下表依次列出暂存、取消、正式回执和发货明细行数。

| 观察时点 | 业务结果 | 四项计数 |
| --- | --- | --- |
| 默认只读补扫，或只迁移未启用，超期后回拨 | 迟到末表仍可返回 201，错误登记 4 行 8 件 | `0/0/1/4` |
| 已标记，末表到达且入口能核实原清单 | 分仓返回 409，整批重传也返回 409 | `0/1/0/0` |
| 已标记，删除暂存故障 | 末表返回 503，错误清单也不能清理 | `1/0/0/0` |
| 恢复原清单和存储后重扫 | `EXPIRED` 一次，再扫为空 | `0/1/0/0` |

### 2026-12-21 实测边界

macOS 26.5 arm64、CPython 3.13.7、Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4。实际上传 XLSX、读取进度、写文件库并核账。单批用例等待真实的 250 毫秒窗口到期，再在**隔离测试库**将时间视图固定到截止前 100 毫秒。未改主机时钟。关键输出如下。

```text
CONTROL read-only sweep: CHECK_PLAN, clock < deadline, late POST=201, counts=0/0/1/4
PASS CHECK_PLAN + rewind: expired=true, both legacy writes refused, late/full=409/409, counts=0/1/0/0
PASS cleanup aborted + rewind: POST=503, counts=1/0/0/0, changed plan held, original=EXPIRED once
PASS worker exit=72 on lookup, rewind, fresh sweep=EXPIRED, counts=0/1/0/0
```

另验清单查询暂停时上传能关闭批次，恢复查询后无第二次取消。隔离库把两行截止设为同一时刻，在写第一行时回拨，两行都被标记。三家供应商同一截止、每页两行，第二行故障时全部未标，重试后只标前两行。回拨后第三家仍可交齐，说明保护仅覆盖**已提交标记**的批次。

只读 GET、未扫页、标记事务提交前退出和未提交的写入拒绝都不能证明到期已持久化。时钟错误前跳可能造成提前关闭，应先核实时间来源，异常时暂停自动处理并人工对账。未验证主机调时、数据库整体回档、掉电、实际调度或跨机时钟一致性。

参考 [SQLite 时间语义](https://www.sqlite.org/lang_datefunc.html)、[3.50.4 时钟实现](https://github.com/sqlite/sqlite/blob/version-3.50.4/src/date.c)、[事务](https://www.sqlite.org/lang_transaction.html)、[加列规则](https://www.sqlite.org/lang_altertable.html)与[加列测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/alter3.test)、[Python sqlite3](https://github.com/python/cpython/blob/v3.13.7/Doc/library/sqlite3.rst)、[Werkzeug 回环测试服务器](https://github.com/pallets/werkzeug/blob/3.1.9/src/werkzeug/serving.py)、[openpyxl 工作簿示例](https://openpyxl.readthedocs.io/en/3.1/tutorial.html)。

<a id="cancel-archive"></a>

## 撤回记录移到历史区，原批次号仍不能重开

**解决什么问题？** 批次撤回后想把旧记录从活跃表归档。只保运单或原文件、删除拒收凭证，会让迟到的分仓表或旧全量客户端把原批次当成新批次。

**建议怎么使用？** 数量不大时直接保留原取消凭证最简单。如果必须把活跃与历史分开，先部署懂归档的读端，再在停写维护窗口执行[同库迁移](cancel-archive.sql)。用 `supplier + batch_id` 挪动原取消凭证，不改计划摘要、撤回版本和清理数量。部分上传和旧整批写入的触发器都查活跃与历史；在同一个写事务里先写历史，再删活跃记录。[归档入口](archive_cancel.py)同一原号重试返回原状态，两个位置都有或没有均不当作正常迁移。

归档不允许重新发同号，重新申报须由上游发新号；长期是否保留完整凭证应按业务期限另定。只留防重身份可继续拦写，但无法按原版本重放取消回执。这里历史仍在同一 SQLite 文件，不承诺减小库文件，不能把文件外归档或删历史当作等价替代。部署前先核对两个读写入口和备份，不能在旧读端仍在线时移动记录；旧读端即使被触发器拒写，也可能错误显示空状态。

准备隔离 Python 环境并安装 `requirements-http.txt`，从仓库根运行：

```sh
python3 -B labs/openpyxl-shipment-text-ids/verify_archive_cancel.py
python3 -B labs/openpyxl-shipment-text-ids/verify_cancel.py
```

**2026-12-17 实测**：托管 Linux x86_64，SQLite 3.55.0、openpyxl 3.1.5、Werkzeug 3.1.9。归档中途失败保留原热记录且历史为零；成功后历史一条、热记录零，重复归档不写。按原版本查询与重放撤回仍为 200，错版本 409；真实分仓工作簿与旧整批上传均 409，两个底层写入口也拒绝，正式回执和发货行均为零。原取消回归九例通过。未测异库归档、长期保留、跨机恢复、已完成批次归档或真实供应商。

[业务断言](verify_archive_cancel.py) · [SQLite 事务](https://sqlite.org/lang_transaction.html) · [SQLite 触发器](https://sqlite.org/lang_createtrigger.html)。

<a id="byte-resume"></a>
## 同一份发货 Excel 传到 50 MB 断线，怎样只补没收到的字节？

**解决什么业务问题？** 仓库的一份运单表在传第 51 块时断线。客户端已发出的字节可能还没落库。即使文件已收齐，运单仍可能错、写库也可能失败。页面要能分别显示“从哪里继续传”和“能否按回执确认登记”。

**建议怎么使用？** 当重发成本高、生成端能固定原件、服务端持有独立出库清单，且能在单机内存中验完整表并一次写库时，按已提交的连续字节数续传。只接收顺序整块。断线先 GET，只有未确认的残块才需要从块头重发。常规小表直接[整份上传](#multipart-batch)更简单。多仓各缺一张表用[按仓补交](#resume-workbooks)。另见[场景选型](../../docs/scenarios/shipment-file-import.md#byte-resume)。

### 部署与接入

1. 为这条入口建空的 SQLite 专库，依次执行 [batch.sql](batch.sql) 和 [byte_upload.sql](byte_upload.sql)。同一供应商、批次号只分配给一种入口。不要在此库启用分仓收件、取消或超期表，也不要让旧系统在别的库同时登记同一批。触发器阻挡没有完成标记的直接写入，历史回执缺少文件绑定时拒绝认领并转人工核查。
2. 在可信导出端对原始二进制文件调用 [freeze_file](byte_http.py)，保存长度、块长、整件及各块 SHA-256。默认每块 1,000,000 字节，末块取余。由服务端在鉴权后将供应商、批号、独立的「文本运单号、正整数件数」清单和同一份 `FilePlan` 绑定到 `byte_app`。示例路由只服务这一批。摘要用于比对内容，不能证明来源或授予权限。不要从刚收到的文件倒推应收清单。
3. 续传页面 GET `/file`，用本地原件核对 `sha256`、`length`，重试时还应核对原 `upload_id`。该标识绑定业务范围、清单和文件描述。POST 均带 `X-Upload-Id` 和明确的 `Content-Length`。不要用文件名、已发送量或晚到的旧响应推算续传点。
4. 文件和业务回执分开核对。[Werkzeug 接口](byte_http.py)按服务端预先冻结的块摘要验收。每块数据和下一偏移在同一写事务落库。[openpyxl](import_shipments.py) 在写锁外读取已经核对整件摘要的文件，检查可见 `shipments` 页 A、B 两列和重复次数。[登记函数](register_batch.py)用 `BEGIN IMMEDIATE` 重查绑定及回执，首次提交将完成标记、回执、明细和删除暂存块一起提交。允许重复验表，只有一份正式账。接收中的文件只追加，不能在线改块、清进度或复用批次号。

| GET 进度 | 客户端操作 | 结果与故障处理 |
| --- | --- | --- |
| `EMPTY` / `RECEIVING` | 定位到 `next_offset`，POST `/file`，`Content-Type: application/octet-stream`，`X-Offset` 填十进制起始字节 | 追加 202，已验相同块重试 200。跳块 409，短块、非块边界或摘要不符 400，超块长 413。按原件重查后补交。 |
| `READY` | 文件全收齐，空正文 POST `/commit` | 仍无正式回执。验单错 400，换原件、换清单或启用[一票一批](#waybill-ownership)后撞旧账 409，暂停并核查，不换批号绕过。写入失败回滚后仍可只重试提交。 |
| `COMMITTED` | 读取原回执，不再上传 | 首次登记 201，重试 200。清掉块后仍保留文件绑定和偏移。仅代表本库登记完成，未交运。 |

锁忙、存储错误 503 或响应丢失，先退避再 GET，按状态决定补块、重试提交或读回执。库损坏、持续冲突或原清单缺失需停下核账。重传旧块不会修复已损坏的库内数据。测试中恢复损坏块是受控还原夹具，未提供在线修复或自动清理废弃上传的流程。

### 运行与核账

从仓库根在独立 Python 3.11+ 环境运行。需有足够的临时磁盘与内存，允许在本机回环地址分配端口。使用[固定依赖](requirements-http.txt)，无需外部服务。

```sh
python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements-http.txt
python3 -B labs/openpyxl-shipment-text-ids/verify_bytes.py --large
```

2026-12-17，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、Werkzeug 3.1.9、openpyxl 3.1.5。两次运行[回环 HTTP 联调](verify_bytes.py)均得到 `Ran 7 tests`、`OK` 和以下关键输出。去掉 `--large` 只跑六项小表检查。

```text
PASS short body=12345, SIGKILL during next block, stored=50000000, receipts=0
PASS restart offset=50000000, remaining=5124306, READY
PASS COMMITTED blocks=0 receipts=1 rows=420000 pieces=840000, every ID checked
PASS file digest matched but equal-quantity replacement rejected, rows=0
PASS row 4 aborted: READY, 0 receipts; retry race: 1 receipt/4 rows/8 pieces, blocks=0
PASS unread commit reply: GET COMMITTED, same receipt on retry
```

- [合成工作簿](large_workbook.py)含 420,000 条真实单元格记录。生成两列 XLSX 后将 ZIP 条目无压缩存放，实测 55,124,306 字节。服务端按同一测试规则另生成应收清单。实际文件长度可能因依赖版本略有不同。先发满 50 块，再发声明 1,000,000 字节但只有 12,345 字节的请求并关闭发送方向。确认拒绝后重发完整第 51 块，以读事务阻止提交，观察到回滚日志后强停服务进程。重启仍有 50 块，正式账为空，原件从偏移 50,000,000 继续传。最后逐行核对带前导零和后缀的原文及数量。
- 小表另验并发首块只存一次、缺块拒绝、不同供应商隔离、换原件或清单不续接、存储损坏拦截、同件数换运单、跨批冲突与提交回包未读。第 4 行触发失败后，前 3 行与回执一同回滚。解除故障并发重试两次提交，无需重发文件。
- 仅验证本机可信输入。文件上限 64,000,000 字节只约束上传体积。组装文件、清单、解析结果和比对计数都占内存，写事务涵盖全表。未验证任意压缩比、恒定内存分批入账、任意字节截点、并行乱序块、跨机接管、提交中掉电、真实鉴权或生产网关。

### 可运行的小表接入片段

安装上方依赖后，在本实验目录运行下列 Python。使用临时库与本机回环地址，用 GET 重新取得首块后的进度。实际项目应由受信任的上游保存文件描述和清单，重启后按原批次取回，避免重新生成文件。大表客户端按偏移读原文件的方式见 [transfer](verify_bytes.py)。

```python
from contextlib import closing
from http.client import HTTPConnection
from io import BytesIO
import json, sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from werkzeug.serving import make_server
from byte_http import byte_app, freeze_file
from verify_http import workbook, QuietHandler

raw = workbook([("000123", 2), ("2127309374354919425-2", 3)])
spec = freeze_file(BytesIO(raw), width=1024)  # 生成端冻结。服务重启须取得同一份描述。
expected = [("000123", 2), ("2127309374354919425-2", 3)]  # 来自独立出库单
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "demo.sqlite"
    with closing(sqlite3.connect(path)) as db:
        for sql in ("batch.sql", "byte_upload.sql"):
            db.executescript(Path(sql).read_text())
    app = byte_app(path, "vendor-A", "out-17", expected, spec)
    with make_server("127.0.0.1", 0, app, request_handler=QuietHandler) as server:
        def send(method, route, body=None, **headers):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=10)) as conn:
                conn.request(method, route, body, headers)
                with conn.getresponse() as response:
                    data = json.load(response)
                    if response.status >= 400:
                        raise RuntimeError(response.status, data)
                    return data

        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            state = send("GET", "/file")
            assert state["sha256"] == spec.digest and state["length"] == len(raw)
            base = {"X-Upload-Id": state["upload_id"]}
            while state["state"] in ("EMPTY", "RECEIVING"):
                pos = state["next_offset"]
                headers = {**base, "X-Offset": str(pos), "Content-Type": "application/octet-stream"}
                state = send("POST", "/file", raw[pos:pos + state["width"]], **headers)
                if pos == 0:
                    state = send("GET", "/file")  # 重新查询，接续同一份原件
                    print(state["state"], state["next_offset"])
            if state["state"] == "READY":
                state = send("POST", "/commit", b"", **base)
            print(state["state"], state["receipt"]["row_count"], state["receipt"]["pieces"])
        finally:
            server.shutdown()
            thread.join()
    with closing(sqlite3.connect(path)) as db:
        print(db.execute("SELECT shipment_id,quantity FROM shipment_entry ORDER BY ordinal").fetchall())
        print(db.execute("SELECT count(*) FROM shipment_block").fetchone()[0])
```

实测依次输出 `RECEIVING 1024`、`COMMITTED 2 5`、`[('000123', 2), ('2127309374354919425-2', 3)]` 和 `0`。两条明细、五件货，暂存块已清空。接入后可在自己的测试库按批次核账，核对重试前后暂存块数、回执数、行数、件数与同一回执。

```sql
SELECT f.accepted, f.committed,
       (SELECT count(*) FROM shipment_block WHERE supplier=f.supplier AND batch_id=f.batch_id) AS blocks,
       (SELECT count(*) FROM shipment_batch WHERE supplier=f.supplier AND batch_id=f.batch_id) AS receipts,
       count(e.ordinal) AS rows_written, coalesce(sum(e.quantity), 0) AS pieces
  FROM shipment_file f LEFT JOIN shipment_entry e USING (supplier, batch_id)
 WHERE f.supplier='vendor-A' AND f.batch_id='out-17'
 GROUP BY f.supplier, f.batch_id;
```

官方资料见 [Werkzeug 请求体读取](https://werkzeug.palletsprojects.com/en/stable/wrappers/)、[3.1.9 用例](https://github.com/pallets/werkzeug/blob/3.1.9/tests/test_wrappers.py)、[SQLite 事务](https://www.sqlite.org/lang_transaction.html)、[读写隔离](https://www.sqlite.org/isolation.html)及 [openpyxl 只读模式](https://openpyxl.readthedocs.io/en/stable/optimized.html)。

<a id="mysql-carrier-account-ownership"></a>

## 两个承运账户都出现 000123，为什么不能按号码全局去重？

**按已核准的承运商＋承运账户＋运单原文确定一票，而不是按 Excel 单号或上传供应商。** 同号码在不同承运账户里可以是不同包裹；同一账户即使两个供应商上传仍是同一份归属。使用此方案前，必须确认承运商的编号实际以该账户为作用域，且在保留期内不回收。若号段全局共享、账户只是登录身份，就没有理由按账户隔离。不能确认时不要放宽。仅要求按供应商防跨批且单进程单 SQLite，可用[现有供应商门禁](#waybill-ownership)。

1. 服务端核对上传者所在的供应商、已批准账户和清单。Excel 只提供文本单号和件数；不从表的页名、文件名或自行填的承运商决定归属。用 [openpyxl 原验证](import_shipments.py)按原行和出现次数核对。真实上传大小和解压限制需要外围另加，本示例只接本地小型文件。
2. 建立[MySQL 表](mysql-scoped-waybill.sql)，使用 [register](mysql_scoped_waybill.py)在同一事务写请求回执、运单归属和明细。组合主键按精确字节区分 `000123`、`123`。同一账下同批多行保留，但跨批撞原归属就整笔回滚。请求按供应商和批次号回放；同号换账户或换内容拒绝，不偷换作用域。
3. 归属按单号排序加锁，真并发时由主键裁决；结果不明按原批次查询或原样重放。锁超时或死锁须整笔有限重试，本例未跑负载。已有历史迁入要先对齐每笔可信账户、跨批重号和撤单，缺账户不得猜；若编号会回收，须另验承运商给的交运实例号，不能随意加日期绕开重复保护。

Linux x86_64 非 root、Python 3.12/pip、curl、dpkg-deb、sha256sum。在仓库根运行：

```sh
sh labs/openpyxl-shipment-text-ids/verify-mysql-scoped-waybill.sh
```

**2026-12-18 云端实测**：Debian 13.7 x86_64、openpyxl 3.1.5、PyMySQL 1.1.2、MySQL 8.0.46。[断言](verify_mysql_scoped_waybill.py)用真实 XLSX 同一 `000123` 在三个合法作用域登记，原两行各保留，共 6 行 15 件；同号改用另一个合法账户拒绝。两个供应商共享同一承运账户时，只保存先提交的批次，冲突批连其前一条不同号码都回滚。另验真实主键锁等待及保留前导零。未连接实际承运商、鉴权、线上上传或历史迁移。

官方资料：[openpyxl 优化读取](https://openpyxl.readthedocs.io/en/stable/optimized.html) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
