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
