# openpyxl 发货 XLSX 导入时保留运单 ID 原文

## 这个组件在项目中解决什么问题

第三方发货表里的运单 ID 可能是 `000123`、带后缀的编号，或者超过常见数字精度范围的长号。把它当金额或数量读，会吞掉前导零，甚至把两个长号合为一个。工作簿中把显示格式改为文本，也不会把已经以数字保存的值恢复成原始字符串。

openpyxl 在只读模式下可以核对单元格类型。预期是文本 ID 逐字保留，对数值或公式 ID 报出准确单元格，在完整校验后才交付导入记录。

## 怎么使用

1. 准备 Python 3.9+，在虚拟环境运行 `python -m pip install -r labs/openpyxl-shipment-text-ids/requirements.txt`。模板的 `shipments` 工作表前两列是 `shipment_id` 和 `quantity`。生成 ID 时传字符串，例如 `str(order_id)`；不要仅设置 `number_format="@"`。数量仍以整数保存。
2. [导入代码](import_shipments.py) 用 `load_workbook(..., read_only=True, data_only=False, keep_links=False)` 逐行检查，读取实际存储的字符串 ID，数量校验为正整数。禁止用 `str(cell.value)` 修补一个已数值化的 ID，遇错返回工作表与单元格。
3. 检查通过才把结果交给 Java 导入层；ID 在 JSON、数据库和日志边界仍应保持无损文本。真实下载需限制工作簿体积和行数。样例先返回整批结果，不直接修改数据库；大批量导入可采用隔离暂存并统一核对。

```sh
python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、openpyxl 3.1.5。测试实际生成 XLSX、关闭并重新打开，不使用 Excel GUI。

| 工作簿输入 | 实测 |
| --- | --- |
| 文本 `000123`、`123`、两个相邻长 ID 及带后缀 ID | 输出始终逐字匹配，五条记录与原数量一一对应 |
| 长 ID 作为数字写入，但格式设置为 `@` | 重新打开仍是数值类型、值不等于输入，导入报 `shipments!A3` |
| 数字 123 设置六位显示、公式 ID、小数数量 | 按实际类型拒绝，提示 A2 或 B2 |

若源文件已经丢失精度，需回原始系统重新导出，不能从显示格式还原。本实验不验证所有电子表格程序的显示行为。

- [openpyxl 官方教程](https://openpyxl.readthedocs.io/en/3.1/tutorial.html#loading-from-a-file) · [只读模式](https://openpyxl.readthedocs.io/en/3.1/optimized.html) · [官方字符串转写源码](https://openpyxl.readthedocs.io/en/3.1/_modules/openpyxl/compat/strings.html)
