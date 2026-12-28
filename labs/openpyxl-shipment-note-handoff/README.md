# openpyxl 发货导出保留超过单元格上限的备注

**解决什么问题？** 发货交接备注很长，导出能保存、单数也没少，但一格的备注尾部可能被静默截掉。靠工作簿能打开或只数行不能发现。

**建议怎么使用？** 需要 XLSX 自包含且备注量较小，主表保留每单一行，超长备注按原顺序写到“Note Parts”明细表。主表注明拆分和段数。写候选文件后重新打开，核对每段单号、序号和文字，再替换已交付文件。必须仅一格时不要截断：拒绝超限、要求缩短或按已经核验的原文附件另交付。大量备注建议独立制品；这不是百万行流式例程。

1. 在导出时冻结发货 ID 与原始备注。按 32,767 个 UTF-16 单元和 253 个换行符（LF）两条上限拆分，不切开 Python 字符。原单号与备注都写为文本。假如单格实际限制还受阅读端或其他格式约束，应按实际端验收，不仅凭这里的单元数。
2. 主表字段为 `shipment, mode, note, part_count`。两项均合规用 `INLINE`，任一超限用 `PARTS` 并置空备注列。明细字段 `shipment, part_no, text`，从 1 开始按序拼回，不能自动去空格或从字符串补回无据的内容。
3. [publish](verify.py)在目标目录写候选，重新读取并逐格比较含类型要求的预期结果，成功后才在同一文件系统用 `os.replace` 切换。缺段、错单、内容更改或存盘失败不交付新文件。示例只覆盖一个发布者，不替代领取令牌、跨机器共享发布或正式归档。

```sh
python3 -m pip install openpyxl==3.1.5
python3 -B labs/openpyxl-shipment-note-handoff/verify.py
```

2026-12-23，OpenAI 托管 Linux x86_64、Python 3.12.16、openpyxl 3.1.5。直接写 32,768 个中文字符时，回读只剩 32,767 个。拆段回读保留尾字，边界处的表情保持完整，恰好 32,767 个中文字符保持一格，运单号 `00042` 原样保留。注入缺段时拒绝新版，旧文件逐字节保持，修复后才切换。只验证 openpyxl 写回读与本机替换，不保证所有 Excel 客户端、合并表格、长备注容量或多进程发布。

参考 [Microsoft Excel 规格与限制](https://support.microsoft.com/en-us/office/excel-specifications-and-limits-1672b34d-7043-467e-8e27-269d656771c3) · [openpyxl 单元格实现](https://openpyxl.readthedocs.io/en/stable/_modules/openpyxl/cell/cell.html)。

<a id="line-feeds"></a>
## 交接备注字数不多，换行太多怎么办？

Excel 规格还限制每格最多 253 个 LF。旧版写入 254 次换行，openpyxl 3.1.5 回读仍显示 `INLINE 254`，仅比较文字会放行。若接收方只收一格，超限时拒绝交付并协商附件。能接收明细表时，在生成工作簿前调用 [chunks 和 publish](verify.py)。每增加一个字符或一对 CRLF，先检查两项上限，超限则另起一段。按序直接拼接，不额外插入换行，空行和尾空格也要保留。

回读时再逐格数 LF，超限与缺段一样拒绝替换。修正源数据或分段逻辑后从冻结批次重新生成。若写入端改变了回车等字符，原文比对会拒绝交付。需要多进程发布时另做互斥，单文件替换不能判断哪个批次更新。

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0。按上方命令两次写入并回读实际 XLSX，均追加输出

```text
LF 253 inline, 254 -> 2 parts, 507 -> 3; mixed limits exact; invalid candidate rejected
```

253 次换行仍在主表，254 次分两段，507 个连续 LF 分三段。中文、表情和多行混合样本分三段并逐字恢复。注入跳过分段的错误后，候选文件未发布，旧文件逐字节不变。CRLF 仅验证拆段边界，未实测桌面 Excel 打开、显示或打印。

参考上方 Microsoft 规格、[openpyxl 保存示例](https://openpyxl.readthedocs.io/en/stable/tutorial.html)、[3.1.5 发布元数据](https://pypi.org/pypi/openpyxl/3.1.5/json)。
