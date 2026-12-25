# openpyxl：不同 Excel 日期系统下仍读到同一个发货时间

## 这个组件在项目中解决什么问题

两个仓库模板看起来都写着“2026-12-04 00:00”，但工作簿分别用 1900 和 1904 日期系统，同一日期的底层序列号相差 1462 天。如果导入时把每个数字都硬按同一个起点转换，发货时间会错约四年。正确做法是让 openpyxl 按各工作簿规则解码，并按业务约定赋予时区。

## 怎么使用

1. 用 `load_workbook(path, read_only=True, data_only=False)` 读取并保留公式类型，核对 `workbook.epoch`。对于本批必须是时间字面量的列，要求 `cell.is_date` 且转出的值是 `datetime`。再按下方[整秒模板](#dispatch-seconds)检查显示格式和小数秒。普通数字、公式或缺失都给出单元格位置，不凭猜测转换，也不把公式缓存当作新结果。
2. XLSX 日期没有时区。这个仓库导入协议明确全是北京时间；读出当地时间后转成 UTC 保存。其它地区应按仓库实际时区和夏令时规则设计，不能按导入机器所在时区猜。
3. 发货日报按约定的仓库当地业务日统计。存储 UTC 的日期可能是前一天，本例的北京时间 12 月 4 日 00:00 存成 12 月 3 日 16:00 UTC，不是跨天错误。

在仓库根目录运行，需 Python 3 和 openpyxl：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/openpyxl-warehouse-date-epoch/requirements.txt
.venv/bin/python -B labs/openpyxl-warehouse-date-epoch/verify.py
.venv/bin/python -B labs/openpyxl-warehouse-date-epoch/verify_precision.py
```

| 两份临时工作簿 | 实测 |
| --- | --- |
| 同一显示时间、两个不同 epoch | 两个底层日期数字相差 1462 天 |
| 按各文件 epoch 解码，按北京时间转 UTC | 均为 `2026-12-03T16:00:00+00:00` |
| 相同序列号在普通数字单元格中，或发货格含日期公式或为空 | 拒绝，不自动猜日期 |

Debian 13 x86_64、CPython 3.12.16、openpyxl 3.1.5，实测生成并重新读取真实 XLSX 文件；未读取业务原始文件，不覆盖 Excel 历史虚构闰日或多时区问题。[文本运单 ID](../openpyxl-shipment-text-ids/README.md)是同模块的另一种类型边界。

参考：[openpyxl 官方时间文档](https://openpyxl.readthedocs.io/en/stable/datetime.html) · [Microsoft Excel 两种日期系统](https://support.microsoft.com/en-us/office/date-systems-in-excel-e7fe7167-48a9-4b96-bb53-5612a800b487) · [openpyxl 上游](https://foss.heptapod.net/openpyxl/openpyxl)

<a id="dispatch-seconds"></a>
## 仓库只填了日期，能算凌晨零点发货吗？

不能仅凭解码值认定。导入后若要按秒计算履约时效，先约定发货列必须显示到秒。只需要发货日的日报可以单独收日期，别用它推算时长。见[发货文件导入](../../docs/scenarios/shipment-file-import.md#dispatch-seconds)。

在预检阶段按上面的只读方式打开文件，把时间单元格和坐标交给 [utc_dispatch_time](verify.py)。本例模板只接受 `yyyy-mm-dd h:mm:ss` 或 `yyyy-mm-dd hh:mm:ss`，解码后小数秒必须为零。其他自定义格式即使可读也先退回。遇到错误应保留原件，列出坐标，向仓库核对发货记录后重新导出并整批重验。只改格式无法证明原始时刻。

运行上方第二个验证命令。[整秒用例](verify_precision.py)生成两份独立 XLSX。B2 是日期，B3 只显示日期却存了 9 点，B4 隐藏 37 秒，B5 隐藏 100 毫秒。B2 和 B6 解码后都是同一个零点，只有 B6 符合时间模板。B7 显示并保留 37 秒。

2026-12-24，macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。旧函数在 1900 工作簿中接受了 B2 至 B7，首组断言失败。修正后连续两次结果如下，原日期系统、普通数字、公式和空格缺值用例也通过。

```text
1900 accepted=B6,B7 rejected=B2,B3,B4,B5
B6=2026-12-03T16:00:00+00:00 B7=2026-12-03T16:00:37+00:00
1904 accepted=B6,B7 rejected=B2,B3,B4,B5
B6=2026-12-03T16:00:00+00:00 B7=2026-12-03T16:00:37+00:00
```

验收范围是北京时间的本地文件预检。重复读取不写业务数据。未验证并发登记、真实仓库或 Excel 客户端。若源头已把缺失时间补零并套上合规样式，需另查出库凭据。XLSX 解码精度有限，不能据此检出所有亚毫秒差异。

[日期系统和示例](https://openpyxl.readthedocs.io/en/stable/datetime.html) · [格式判断源码](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/styles/numbers.html) · [上游及发行版](https://pypi.org/pypi/openpyxl/3.1.5/json)

<a id="dispatch-zone"></a>
## 海外仓出库表的回拨和跳时怎样处理？

[发货导入](../../docs/scenarios/shipment-file-import.md#dispatch-zone)按出库瞬间核算履约。纽约仓 2026-11-01 的 01:30 可能相差一小时。只有当地时间的模板须在落库前消除歧义。固定北京仓的示例不适用于这张表。

先用 [literal_dispatch_time](verify.py) 检查时间列，再给 [dispatch_utc](verify_zones.py) 传单元格、坐标、仓库配置的 IANA 时区和可选的 UTC 偏移量（timedelta）。复用[时区往返校验](../zoneinfo-dock-local-time/booking_time.py)，按唯一出库号从独立记录取偏移。样例用内存字典提供偏移，原始凭据真实性需另验。

从仓库根按上方步骤安装依赖，使用 Python 3.11+ 和 IANA 时区数据，保留相邻的 zoneinfo-dock-local-time 目录。运行 `.venv/bin/python -B labs/openpyxl-warehouse-date-epoch/verify_zones.py`。

2026-12-26，macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5、系统时区数据 2026f。两次生成并重读临时 XLSX，结果一致。

```text
1900 rejected=B2(gap),B3(overlap),B6(offset) UTC=05:30,06:30,08:00
1904 rejected=B2(gap),B3(overlap),B6(offset) UTC=05:30,06:30,08:00
```

- B2 是 3 月 8 日不存在的 02:30，给出偏移也拒绝。B3 是回拨日的 01:30，缺凭据待核。
- B4 和 B5 同为 01:30，偏移分别为 −04:00 和 −05:00，对应 05:30 和 06:30 UTC。B6 的 03:00 与 −04:00 冲突，B7 同一时间无需偏移即可确认 08:00 UTC。

出现拒绝项时先保留行号，回查扫描记录并修正后重验。预检不写库，重复运行不会登记发货。未验证并发入库、真实扫描终端或 Excel 客户端。

[openpyxl 日期说明](https://openpyxl.readthedocs.io/en/stable/datetime.html) · [zoneinfo 示例](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/zoneinfo.rst) · [上游测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_zoneinfo/test_zoneinfo.py)
