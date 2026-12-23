# openpyxl 发货导出保留超过单元格上限的备注

**解决什么问题？** 发货交接备注很长，导出能保存、单数也没少，但一格的备注尾部可能被静默截掉。靠工作簿能打开或只数行不能发现。

**建议怎么使用？** 需要 XLSX 自包含且备注量较小，主表保留每单一行，超长备注按原顺序写到“Note Parts”明细表。主表注明拆分和段数。写候选文件后重新打开，核对每段单号、序号和文字，再替换已交付文件。必须仅一格时不要截断：拒绝超限、要求缩短或按已经核验的原文附件另交付。大量备注建议独立制品；这不是百万行流式例程。

1. 在导出时冻结发货 ID 与原始备注。按场景约定的保守阈值 32,767 UTF-16 单元拆分，不切开 Python 字符。原单号与备注都写为文本。假如单格实际限制还受阅读端、换行数或其他格式约束，应按实际端验收，不仅凭这里的单元数。
2. 主表字段为 `shipment, mode, note, part_count`。短备注 `INLINE`，超长 `PARTS` 并置空备注列。明细字段 `shipment, part_no, text`，从 1 开始按序拼回，不能自动去空格或从字符串补回无据的内容。
3. [publish](verify.py)在目标目录写候选，重新读取并逐格比较含类型要求的预期结果，成功后才在同一文件系统用 `os.replace` 切换。缺段、错单、内容更改或存盘失败不交付新文件。示例只覆盖一个发布者，不替代领取令牌、跨机器共享发布或正式归档。

```sh
python3 -m pip install openpyxl==3.1.5
python3 -B labs/openpyxl-shipment-note-handoff/verify.py
```

2026-12-23，OpenAI 托管 Linux x86_64、Python 3.12.16、openpyxl 3.1.5。直接写 32,768 个中文字符时，回读只剩 32,767 个。拆段回读保留尾字，边界处的表情保持完整，恰好 32,767 个中文字符保持一格，运单号 `00042` 原样保留。注入缺段时拒绝新版，旧文件逐字节保持，修复后才切换。只验证 openpyxl 写回读与本机替换，不保证所有 Excel 客户端、合并表格、长备注容量或多进程发布。

参考 [Microsoft Excel 规格与限制](https://support.microsoft.com/en-us/office/excel-specifications-and-limits-1672b34d-7043-467e-8e27-269d656771c3) · [openpyxl 单元格实现](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/cell/cell.html)。
