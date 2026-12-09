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

<a id="mysql-import"></a>

## 把发货表写进 MySQL，怎样避免串单、重复或半批落库？

**先校验全部字面文本，再用供应商、订单号、发货行号做联合唯一键。** 同一来源、同一订单下的 `-1` 和 `-2` 是两条不同发货行，不从行号猜父订单。运单也是字符串，前导零是值的一部分。

- **上传端**：使用固定的 `Shipments` 工作表和三个表头 `order_reference`、`shipment_line_reference`、`tracking_reference`。POI 的 `getCellType()` 必须是 `STRING`；本例允许 ASCII 字母、数字、下划线、连字符，保留大小写和零，不用显示值、公式缓存或 `Long.parseLong`。实际服务从授权上下文取供应商，不信表格里的身份。
- **落库端**：用与来源合同一致的字符串列和比较规则。本例用 `VARCHAR ... ascii_bin` 和 `PRIMARY KEY(supplier,order_ref,line_ref)`；插入命中唯一键时锁读原行，核对运单。相同算重放，改了就拒绝并回滚整批；不使用 `INSERT IGNORE` 或自动覆盖。这个约定不代替合法改运单的单独业务流程。
- **核对**：用新连接逐个查原始字符串和条数。原文件已经把号变成非文本或损坏时，改显示样式不会恢复数字，请从可信源重新导出。应用另做上传限额、压缩安全和行权限，本例只负责小表合同与落库，不转发运单或触发外部发货。

用上面的 POI / JDK 环境，另需非 root Linux x86_64、Python 3 / pip、dpkg-deb、sha256sum。脚本下载固定 MySQL/Connector/J、启回环 TLS 实例、生成临时 XLSX 测试，不需要 Docker 或真实仓库账号。

```sh
sh labs/poi-shipment-literal-id/verify.sh --mysql
```

验收：真实 XLSX 里订单 `2900000000000000001` 的两条行号 `2900000000000000001-1`、`2900000000000000001-2` 分别保留运单 `000123`、`123`；不同订单可有相同的行引用，不同供应商的数据也不共键。同表重传新增 0、重放 3；后行改运单冲突时，前一条新行也回滚。把最后一格分别换成同样显示为 `000123` 的数值格、公式格或缺失格，都在 C3 拒绝，库中原记录不动；修正后新增 1、重放 1，最终 5 条。2026-12-09 托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / POI 6.0.0 / JDBC 8.4.0 / MySQL 8.0.46 InnoDB 实测。没有实际供应商样表、大文件续传、跨库、真实发货或并发压测。见 [POI 单元格读取](https://poi.apache.org/components/spreadsheet/quick-guide.html#Getting+the+cell+contents)和 [MySQL InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
