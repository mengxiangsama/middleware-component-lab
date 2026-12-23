# openpyxl：发货表同票多行，只有真正合并的运单列才能继承

**解决什么问题？** 一票运单 `000042` 有两条发货明细，出库员把 A2:A3 合并。按单元格值读取，第二行是空的；直接把上一票往下填，又会把下一票漏填的运单误绑到上一票。正确结果是 `000042` 两行、3 件，`000099` 一行、1 件。裸空白、错误合并或逐行对不上，整份先不登记。

**怎么使用？** 只有业务确认需要兼容纵向合并的小表时才走本例。上传后、落库前，openpyxl 用正常模式读取指定工作表和合并范围，只对运单列数据区的合法纵向范围取左上角。用服务端批准的出库清单按发货明细号逐行比对运单和件数，完全一致才把结果交给导入事务。能改模板时，优先每条明细都填文本运单号，不用合并。人工逐行确认时还要[检查隐藏行列](#visible-detail)。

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
