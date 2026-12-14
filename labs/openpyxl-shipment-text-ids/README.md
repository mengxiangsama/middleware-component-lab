# openpyxl 发货 XLSX 导入时保留运单 ID 原文

**解决什么业务问题？** 发货表中的 `000123`、长号和带后缀的编号需要逐字保留。即使首条运单看起来正确，工作表声明的末行也可能太小，导致最后一条运单没读到，连错误格式都没报。

**建议怎么使用？** 对来源已知的两列小表，在入库前用 openpyxl 按实际行检查文本 ID 和正整数件数。有独立批次清单时再核对每个编号、件数和重复次数，全部匹配才交给写入端。只有文件时只能校验读到的内容。

## 怎么使用

模板的 `shipments` 工作表前两列是 `shipment_id` 和 `quantity`。源端写入原始编号字符串，数量写正整数。改成文本显示格式或调用 `str(cell.value)` 无法还原已数值化的长号。

准备 Python 3.9+，在独立虚拟环境中从仓库根运行以下命令。测试会在临时目录生成并重读真实 XLSX，无需 Excel 客户端。

```sh
python3 -m pip install -r labs/openpyxl-shipment-text-ids/requirements.txt
python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v
```

<a id="batch-integrity"></a>
## 文件里少读一行，还是供应商少发了一行？

1. 在文件接收后、业务写入前调用 [`read_shipments(path)`](import_shipments.py)。只读打开工作簿，保留公式类型。先用 `reset_dimensions()` 清除内存中的行列上限，再用 `iter_rows(min_row=1, min_col=1, max_col=2)` 从表头读到最后一条实际记录。即使声明是看似合理的 `A1:B2` 也重扫，原文件不变。A、B 均空的行跳过，其他行遇错按物理坐标抛出 `ValueError`，不返回前面已读的记录。
2. 要验收整批时，直接调用同文件的 `read_verified_shipments(path, manifest)`。它先检查外部清单，再复用上述读取逻辑。清单由独立的出库记录提供，例如 `[("000123", 2), ("2127309374354919425-1", 5)]`。用 [Counter](https://docs.python.org/3/library/collections.html#collections.Counter) 比较每个「原文编号、件数」组合出现的次数，允许换序，返回顺序仍跟工作表一致。不要用待验文件自己生成清单。空清单只与零条有效数据行匹配。
3. 不符时暂停该批，向源端核对并重新导出。文件中真正没有的行无法重扫恢复。重复上传的幂等、并发写入和冲突回滚由下游负责，参见[发货导入方案](../../docs/scenarios/shipment-file-import.md)。这里没有写库，重复行也不会自动合并。

**2026-12-14 实测**　macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0。运行上方命令，核对 [10 项测试](test_import_shipments.py) 的 `Ran 10 tests` 和 `OK`。夹具只修改生成副本的 XML 范围声明，保留原行。

| 验收输入 | 实际结果 |
| --- | --- |
| 实际到 B3，声明只到 B2 | 默认只读拿到 `000123` 的 2 件。修复后保留末行 `2127309374354919425-1` 的 5 件，合计 2 行 7 件。逆序清单通过，文件字节不变 |
| 声明外的尾行含数字或公式编号、小数件数，或空行之后缺件数 | 旧入口漏过数字、公式和小数。现在整批拒绝，分别定位 `shipments!A3` 或 `shipments!B3` |
| 源表确实只有第一条，清单有两条 | 只读返回 1 行，清单验收报 `missing=1, unexpected=0` |
| 总数都是 3 行 6 件 | `000123` 和 `123` 仍区分。替换一条或改变一次重复归属时报 `missing=1, unexpected=1`。两条分配件数不符时报 `missing=2, unexpected=2`。这两项统计的是记录条数 |

另见 [A1:A1 范围和真缺行对照](../openpyxl-shipment-dimension/README.md) 与 [3.1.5 只读迭代实现](https://foss.heptapod.net/openpyxl/openpyxl/-/raw/3.1.5/openpyxl/worksheet/_read_only.py)。本例只查指定页的前两列，完整结果和清单驻留内存。大文件需另设体积、行数和处理时间上限并隔离暂存。未验证真实供应商模板、清单可信来源、网络上传或数据库联调。

## 怎么核对结果

2026-12-04，Debian 13 x86_64 云电脑、CPython 3.12.16、openpyxl 3.1.5。测试实际生成 XLSX、关闭并重新打开，不使用 Excel GUI。

| 工作簿输入 | 实测 |
| --- | --- |
| 文本 `000123`、`123`、两个相邻长 ID 及带后缀 ID | 输出始终逐字匹配，五条记录与原数量一一对应 |
| 长 ID 作为数字写入，但格式设置为 `@` | 重新打开仍是数值类型、值不等于输入，导入报 `shipments!A3` |
| 数字 123 设置六位显示、公式 ID、小数数量 | 按实际类型拒绝，提示 A2 或 B2 |

若源文件已经丢失精度，需回原始系统重新导出，不能从显示格式还原。本实验不验证所有电子表格程序的显示行为。

- [openpyxl 官方教程](https://openpyxl.readthedocs.io/en/3.1/tutorial.html#loading-from-a-file) · [只读模式](https://openpyxl.readthedocs.io/en/3.1/optimized.html) · [官方字符串转写源码](https://openpyxl.readthedocs.io/en/3.1/_modules/openpyxl/compat/strings.html)
