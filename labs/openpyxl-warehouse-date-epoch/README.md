# openpyxl：不同 Excel 日期系统下仍读到同一个发货时间

## 这个组件在项目中解决什么问题

两个仓库模板看起来都写着“2026-12-04 00:00”，但工作簿分别用 1900 和 1904 日期系统，同一日期的底层序列号相差 1462 天。如果导入时把每个数字都硬按同一个起点转换，发货时间会错约四年。正确做法是让 openpyxl 按各工作簿规则解码，并按业务约定赋予时区。

## 怎么使用

1. 用 `load_workbook(path, read_only=True, data_only=False)` 读取并保留公式类型，核对 `workbook.epoch`。对于本批必须是时间字面量的列，要求 `cell.is_date` 且转出的值是 `datetime`。普通数字、公式或缺失都给出单元格位置，不凭猜测转换，也不把公式缓存当作新结果。
2. XLSX 日期没有时区。这个仓库导入协议明确全是北京时间；读出当地时间后转成 UTC 保存。其它地区应按仓库实际时区和夏令时规则设计，不能按导入机器所在时区猜。
3. 发货日报按约定的仓库当地业务日统计。存储 UTC 的日期可能是前一天，本例的北京时间 12 月 4 日 00:00 存成 12 月 3 日 16:00 UTC，不是跨天错误。

在仓库根目录运行，需 Python 3 和 openpyxl：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/openpyxl-warehouse-date-epoch/requirements.txt
.venv/bin/python -B labs/openpyxl-warehouse-date-epoch/verify.py
```

| 两份临时工作簿 | 实测 |
| --- | --- |
| 同一显示时间、两个不同 epoch | 两个底层日期数字相差 1462 天 |
| 按各文件 epoch 解码，按北京时间转 UTC | 均为 `2026-12-03T16:00:00+00:00` |
| 相同序列号在普通数字单元格中，或发货格含日期公式或为空 | 拒绝，不自动猜日期 |

Debian 13 x86_64、CPython 3.12.16、openpyxl 3.1.5，实测生成并重新读取真实 XLSX 文件；未读取业务原始文件，不覆盖 Excel 历史虚构闰日或多时区问题。[文本运单 ID](../openpyxl-shipment-text-ids/README.md)是同模块的另一种类型边界。

参考：[openpyxl 官方时间文档](https://openpyxl.readthedocs.io/en/stable/datetime.html) · [Microsoft Excel 两种日期系统](https://support.microsoft.com/en-us/office/date-systems-in-excel-e7fe7167-48a9-4b96-bb53-5612a800b487) · [openpyxl 上游](https://foss.heptapod.net/openpyxl/openpyxl)
