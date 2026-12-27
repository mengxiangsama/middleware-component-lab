# openpyxl：发货表同票多行，只有真正合并的运单列才能继承

**解决什么问题？** 一票运单 `000042` 有两条发货明细，出库员把 A2:A3 合并。按单元格值读取，第二行是空的；直接把上一票往下填，又会把下一票漏填的运单误绑到上一票。正确结果是 `000042` 两行、3 件，`000099` 一行、1 件。裸空白、错误合并或逐行对不上，整份先不登记。

**怎么使用？** 只有业务确认需要兼容纵向合并的小表时才走本例。上传后、落库前，openpyxl 用正常模式读取指定工作表和合并范围，[复查非首格](#merge-content)后只对运单列数据区的合法纵向范围取左上角。用服务端批准的出库清单按发货明细号逐行比对运单和件数，完全一致才把结果交给导入事务。能改模板时，优先每条明细都填文本运单号，不用合并。人工逐行确认时还要[检查隐藏行列](#visible-detail)。

## 最小接入

1. 模板：可见的 `发货明细` 页，表头 `运单号 / 发货明细号 / 件数`，数据最多 1000 行；只允许运单列数据区合并，明细号必须每行填写且唯一。
2. 从服务端获取已批准的批次清单，键为发货明细号，值为 `Line(文本运单, 文本明细号, 正整数件数)`。范围如供应商、承运账户与批次由服务器绑定，而不是从上传表推导；没有独立可信清单，就无法验证合并后每行真正归哪票。
3. 在导入服务调用 [prepare_xlsx](import_rows.py)，失败返回坐标或清单差异的类型，保留原批次状态；成功再交给事务。例子无写库副作用。正式接入 MySQL 时，批次、明细和回执同事务提交，提交前仍要复查清单版本。
4. 不允许数字格式伪装成文本，也不信公式缓存。在合并范围外发现空白就要求修正，不做向下填充；不对其他列继承。不要把本例的 1000 行当成解析时的内存上限，限制上传和展开体积需要在加载前另外治理。

从仓库根目录，在一个独立的 Python 环境执行：

```sh
python3 -m pip install -r labs/openpyxl-shipment-merged-waybill/requirements.txt
python3 -B labs/openpyxl-shipment-merged-waybill/test_import_rows.py
```

```python
from import_rows import Line, prepare_xlsx

# 例：由同一承运账户的已批准批次查询形成。不是从 XLSX 回填。
roster = {
    "L-101": Line("000042", "L-101", 2),
    "L-102": Line("000042", "L-102", 1),
    "L-103": Line("000099", "L-103", 1),
}
with open("supplier.xlsx", "rb") as upload:
    prepared = prepare_xlsx(upload, roster)
# 批次清单版本仍有效时，再在独立事务中登记 prepared。
```

## 实测与边界

2026-12-19，北京时间 07:00 轮。OpenAI 托管 Linux（Debian 13、x86_64）、CPython 3.12.16、openpyxl 3.1.5。命令连续通过两轮，每轮 6 条测试。实际由 openpyxl 生成、序列化并重开 XLSX：A3 的值为 `None`，但 A2:A3 范围可见；解析前三行归两票共 4 件。把范围挪到 A3:A4 时，总件数依旧 4，却会将 L-102 归到 `000099`，逐行比对拒收。另验证裸空白、跨列或跨表头合并、重叠、数字或公式编号、重复明细、缺件数。真实格式文件留在测试内存，无工作簿落盘。未测恶意或大工作簿、供应商自定义模板、线上承运商、数据库写入或回执。

上游：[官方源仓库（Heptapod）](https://foss.heptapod.net/openpyxl/openpyxl)、[官方合并与取消合并示例](https://openpyxl.pages.heptapod.net/openpyxl/editing_worksheets.html#merge-unmerge-cells)、[MergedCellRange 源码](https://openpyxl.pages.heptapod.net/openpyxl/_modules/openpyxl/worksheet/merge.html)。其他问题如工作表声明范围漏行，另看 [openpyxl 重扫案例](../openpyxl-shipment-dimension/README.md)。

<a id="visible-detail"></a>

## 清单完全一致，为什么复核时只数到三件，导入却有四件？

**解决什么业务问题？** 同一票的 A2:A3 合并，第 3 行明细 L-102 有 1 件，行被隐藏。未标隐藏的明细合计 3 件，全表却有 4 件。原检查只要求工作页可见且数据与批准清单一致，实测会返回全部三条明细。

**建议怎么使用？** 对约定逐行人工复核的三列小表，先在 [prepare_xlsx](import_rows.py) 核对隐藏标记，再做合并范围和逐行清单比对。发现隐藏就整份拒收，不能只导入显示的行，也不自动展开后代替人工签字。若合同允许隐藏辅助数据，先划清业务范围，或让上游另出逐行填票的平表。

- 行范围包含表头、合并从属行和末条。默认隐藏行（`zeroHeight`）一律要求重出。列按隐藏区间与 A:C 的交集判断。B:C 分组可能只在 B 有记录。模板外空白第 5 行和 D:F 隐藏不影响本例的四行三列。
- 核实原批次后由提供方展开、重新复核、另存提交。服务端继续用原批准清单校验。重读不写库，正式登记仍需在事务里校验批次版本、用批次键防重。已入账的差异按明细核查，不能靠再导一次补偿。

在独立 Python 3.13 环境从仓库根运行[可见性测试](verify_visibility.py)和[原合并回归](test_import_rows.py)。

```sh
python3 -m pip install -r labs/openpyxl-shipment-merged-waybill/requirements.txt
python3 -B labs/openpyxl-shipment-merged-waybill/verify_visibility.py
python3 -B labs/openpyxl-shipment-merged-waybill/test_import_rows.py
```

2026-12-23，macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5，实际序列化、重开合成 XLSX。原 6 项通过，新例输出如下。

```text
CHECK unhidden_units=3 all_units=4
CHECK hidden_detail header last_row grouped_columns tracking_column default_hidden=blocked
CHECK corrected=3_lines/4_units repeat=identical changed_units=blocked
```

验证的是文件中的显式隐藏标记。未启动 Excel，未验证客户端动态筛选、字号颜色、行高列宽造成的遮挡、人工签字或数据库写入。

[官方仓库](https://foss.heptapod.net/openpyxl/openpyxl) · [行列与分组](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/worksheet/dimensions.html) · [分组示例](https://openpyxl.readthedocs.io/en/stable/worksheet_properties.html) · [发行版](https://pypi.org/pypi/openpyxl/3.1.5/json)

<a id="saved-filter"></a>

## 隐藏标记全为空，复核清单仍可能少一件

[合并运单全量复核](../../docs/scenarios/shipment-file-import.md#saved-filter)要求每条明细都经过确认。在 [import_rows.py](import_rows.py) 的隐藏检查后、运单继承前拒收 filterMode 和工作表或表格对象中的 filterColumn。仅有筛选范围可继续。规则偏保守，单为按钮样式保留的列设置也会触发退回。不要在导入端模拟 Excel 筛选。

在隔离 Python 环境从仓库根运行，依赖见 [requirements.txt](requirements.txt)。

~~~sh
python3 -m pip install -r labs/openpyxl-shipment-merged-waybill/requirements.txt
python3 -B labs/openpyxl-shipment-merged-waybill/verify_visibility.py
python3 -B labs/openpyxl-shipment-merged-waybill/test_import_rows.py
~~~

[文件用例](verify_visibility.py)保存并重开 XLSX。工作表 A1:C4 的第二列只选 L-101 和 L-103，按文件里保存的编号集合计算为三件，L-102 的一件仍在合并区。旧实现放行了全表。另构造件数高于平均值的动态条件、B1:C4 表格自身的筛选以及工作页筛选模式，分别检查拒收原因。用户清除条件、保留下拉范围并重新确认后，仍按原批准清单逐行核对。

2026-12-27，macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。原六项回归通过，隐藏检查与新增用例运行两次，筛选检查输出均为

    CHECK matched=3 roster=4 hidden=0 list/dynamic/table/mode=blocked cleared=4 repeat=4

重复解析无写入。并发提交和重试仍需在下游事务按批次判重。未验证界面显示、动态条件实际重算或解析器未保留的扩展字段。

[官方筛选示例](https://openpyxl.readthedocs.io/en/stable/filters.html) · [筛选模型](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/worksheet/filters.html) · [表格模型](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/worksheet/table.html) · [版本与项目来源](https://pypi.org/pypi/openpyxl/3.1.5/json)

<a id="merge-content"></a>

## 合并格的第二行看起来空白，原文件却有运单号

[发货归属核对](../../docs/scenarios/shipment-file-import.md#merge-content)要求非首格没有值。普通模式会把下行替换为合并占位，所以仅检查合并后的值不足以证明这一点。

[prepare_xlsx 和 check_followers](import_rows.py) 对已限大小、可定位的小表读取一次字节快照。正常模式确定允许的合并范围，有合并时再对同一快照用 read_only=True、data_only=False 遍历 A 列，保留公式供检查。发现值立即按坐标拒收，既不自动覆盖也不按相同编号放行。两遍解析有额外开销，上传及解压限制仍须独立实施。

按上节准备 [依赖](requirements.txt)，从仓库根运行

~~~sh
python3 -B labs/openpyxl-shipment-merged-waybill/verify_visibility.py
python3 -B labs/openpyxl-shipment-merged-waybill/test_import_rows.py
~~~

[合成文件](verify_visibility.py)先写 A3 再声明合并，复现导出端只写范围却未清除旧值的情况。A2 是 000042，A3 是 000099。普通模式看到 None，只读模式读到 000099。原实现仍返回批准的三行。修正后同时拒收残留的 000099、公式 =A2、相同的 000042 及数字 0。清空非首格重新生成文件，两次均返回三行四件。只解析，不登记，提交仍需按批次判重。

2026-12-27，macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。两轮均通过隐藏、筛选和残留值检查，原六项回归通过。

    CHECK A3 normal=None streaming=000099 blocked=4 corrected=3_lines/4_units

仅验证解析器能读到的单元格值。上游已删除的数据无法恢复，未验证 Excel 界面或实际供应商文件。

[只读示例](https://openpyxl.readthedocs.io/en/stable/optimized.html) · [合并说明](https://openpyxl.readthedocs.io/en/stable/editing_worksheets.html) · [工作表实现](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/worksheet/worksheet.html) · [版本与项目来源](https://pypi.org/pypi/openpyxl/3.1.5/json)
