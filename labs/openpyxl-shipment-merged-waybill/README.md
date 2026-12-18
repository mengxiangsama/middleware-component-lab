# openpyxl：发货表同票多行，只有真正合并的运单列才能继承

**解决什么问题？** 一票运单 `000042` 有两条发货明细，出库员把 A2:A3 合并。按单元格值读取，第二行是空的；直接把上一票往下填，又会把下一票漏填的运单误绑到上一票。正确结果是 `000042` 两行、3 件，`000099` 一行、1 件。裸空白、错误合并或逐行对不上，整份先不登记。

**怎么使用？** 只有业务确认需要兼容纵向合并的小表时才走本例。上传后、落库前，openpyxl 用正常模式读取指定工作表和合并范围，只对运单列数据区的合法纵向范围取左上角。用服务端批准的出库清单按发货明细号逐行比对运单和件数，完全一致才把结果交给导入事务。能改模板时，优先每条明细都填文本运单号，不用合并。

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
