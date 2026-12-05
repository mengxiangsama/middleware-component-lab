# Apache POI：显示同样是 000123，只有文本格可当发货行号

## 解决什么问题，怎么使用

供应商的运单行号必须逐字保留，例如 `000123-1`。Excel 样式能把数值 123 显示为 000123，公式缓存也能存相同文字。只读取格式化文字无法证明原值是文本；若号码原先是超长数值，还可能早已损失精度。对约定为文本的列，用 POI 检查原始类型，再取字面量，不从格式猜编号。

需要 JDK 21、支持 `--parallel` 的 curl 和 Maven Central 网络。从仓库根目录执行：

```sh
sh labs/poi-shipment-literal-id/verify.sh
```

脚本在临时目录下载 POI 6.0.0，写真实 XLSX 后对照 SAX 格式化读和 XSSF 类型读，退出删除 JAR 与样例表。

## 在哪里接入

1. 在模板约定里区分订单号和行号，声明 ID 列为文本并保留前导零和后缀。按表头位置取列，先判断缺格，再查 `getCellType()`。小文件可用 `XSSFWorkbook`，限制上传体积和行数。
2. 对字面文本字段，只接受 `CellType.STRING` 并检查业务格式；数值、公式、失败/空值按源地址报明原因。不要用 `DataFormatter` 的结果、重新设置单元格样式、或运行公式来修补外部数据。缓存是已保存的派生值，这里不把它当原始 ID。
3. 大表用事件解析时，POI 的 `SheetContentsHandler.cell` 只给地址、格式化文字和评论。若仍有同一合同，保留工作表 XML 的源类型和公式标记，不能仅凭回调判断；这个例子不提供生产大表解析器。
4. 先校验再调用数据库；不把行号转换成 Long。需要联合表头时另保留父订单字段，不靠去掉后缀猜主键。

## 如何核对

| 原始单元格 | SAX 格式化文字 | 仅字面文本合同 |
| --- | --- | --- |
| A2 文本 | 000123 | 接收 |
| A3 数值 123、格式六个零 | 000123 | 拒绝 A3：数值型 |
| A4 公式、已缓存文本 | 000123 | 拒绝 A4：公式 |
| A5 文本 | 000123-1 | 原样接收 |
| A6 不存在 | 无回调 | 拒绝 A6：缺失 |

测试使用自建常量公式生成缓存，仅用于造样例。导入分支不执行公式。未验证实际供应商表、工作簿大小或写库。

[POI 事件读取](https://poi.apache.org/components/spreadsheet/how-to.html#xssf_sax_api) · [POI 6.0.0 SAX 回调源码](https://github.com/apache/poi/blob/REL_6_0_0/poi-ooxml/src/main/java/org/apache/poi/xssf/eventusermodel/XSSFSheetXMLHandler.java)
