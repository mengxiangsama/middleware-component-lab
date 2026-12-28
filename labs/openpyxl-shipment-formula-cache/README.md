# openpyxl：发货表中的公式缓存不能当作结算金额

## 解决什么问题，怎么使用

一张发货结算表改成 7 件、每件 2 分，但合计公式缓存还是 10 分。用 `data_only=True` 直接读，程序读到的是文件里保存的旧结果。这里把库存数量和单价分额作为必须为字面量的业务输入，在服务端求出 14 分；合计若是字面量还要与计算结果一致。

需要 Python 3.11+ 和 openpyxl 3.1.5。依赖如需安装请使用独立环境 `python -m pip install openpyxl==3.1.5`：

```sh
python3 -B labs/openpyxl-shipment-formula-cache/verify.py
```

## 接入步骤

1. 对需要验证原始单元格类型的输入，用 `load_workbook(path, data_only=False)`。保留源行和列地址，不要把公式或格式化字符串当合格的数量输入。
2. `data_only=True` 仅获取已保存缓存（可能旧或为空），不会在服务端重算。可按业务明确定义：由可信字面量计算派生结果，或拒绝公式要求表单修正。不要尝试执行上传者自定义公式。
3. 按整数分计算此例的件数乘单价，处理真实折扣、舍入、税费时另定规则。显式填写的合计如果不等于服务端结果，应报具体单元格；测试不写真实发货结算。

## 如何核对

脚本真实写 XLSX，然后**仅作为测试数据构造方式**预置一个旧缓存。两种读取模式分别看到 D2 的 10 与 `=B2*C2`，服务端得到 14。输入公式 B3 和写死但不符的合计 D4 被拒，字面量匹配的行通过。未运行 Excel/LibreOffice、未验证公式重算或生产导入。

[openpyxl 读取选项](https://openpyxl.readthedocs.io/en/3.1/tutorial.html#loading-from-a-file) · [openpyxl 公式说明](https://openpyxl.readthedocs.io/en/3.1/simple_formulae.html)

<a id="statement"></a>
## 同一金额掩盖件数与单价对调时如何整批核对？

在[发货结算导入](../../docs/scenarios/shipment-file-import.md#settlement-inputs)里，先固定上传文件和对应批次的审批底单，再调用 [reconcile(path, approved)](statement.py)。适用于可信来源、大小受控的单工作表，按全表核对，包括隐藏行。不要把本例用作不受信任文件的安全检查。

1. 表头依次是 shipment_id、quantity、unit_cost_cents、total_cents。不允许合并单元格。approved 为独立的发货单号、件数、整数单价分三元组序列。示例为 `[("000123", 7, 2), ("123", 4, 3)]`。底单为空或同票重复都拒绝。
2. openpyxl 以 data_only=False 读取。先复用 validate 检查字面量和合计，再按发货单号核对件数、单价与整批覆盖。失败抛出 ValueError，不产生部分入账结果。校验通过后才交给另一个写入事务。
3. 从仓库根目录的独立虚拟环境运行[整批脚本](verify_statement.py)和[旧缓存回归](verify.py)。脚本创建临时 XLSX，预置公式缓存用于复现，结束后删除。

```sh
python3 -m pip install openpyxl==3.1.5
python3 -B labs/openpyxl-shipment-formula-cache/verify_statement.py
python3 -B labs/openpyxl-shipment-formula-cache/verify.py
```

```text
same 14 cents, swapped inputs rejected at B2
late mismatch, input formula, duplicate, missing and reordered columns blocked
cached=10 recomputed=14; 000123 and 123 distinct; corrected total=26; replay stable
```

2026-12-28，macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。两轮均复现逐行重算接受 2×7，底单要求 7×2 时整批拒绝 B2。修正后返回 000123 对应 14 分、123 对应 12 分。倒序明细与倒序底单复跑不改变结果。另验末行金额和单价不符、输入公式、缺票、重复票与列顺序错误。未运行桌面 Excel、真实底单查询或并发入账。

[发行信息](https://pypi.org/pypi/openpyxl/3.1.5/json) · [加载实现](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/reader/excel.html) · [3.1.5 源码](https://foss.heptapod.net/openpyxl/openpyxl/-/raw/3.1.5/openpyxl/reader/excel.py)
