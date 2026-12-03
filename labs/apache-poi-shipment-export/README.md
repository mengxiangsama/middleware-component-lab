# Apache POI SXSSF + Java 流式导出发货明细

## 项目中解决什么问题

运营导出某天的发货明细时，需要逐条写入运单号、仓库和包裹数。Apache POI 的 `SXSSFWorkbook` 保留一个可访问的行窗口。持续追加新行时，较早的行写入磁盘临时文件，最终一起写进 XLSX。业务可以把按需读取的记录迭代器接到写入端。

## 怎么一起用

1. 加入 Maven 依赖 `org.apache.poi:poi-ooxml:6.0.0`，用 `new SXSSFWorkbook(8)` 创建工作簿，窗口设为 8 行。
2. 创建工作表和表头，按递增行号写入每条运单的字段。窗口超出上限后，`getLastFlushedRowNum()` 可以看到最后一个已刷到磁盘的行号，那些行会从 `getRow()` 的可访问范围移出。
3. 用 `workbook.write(outputStream)` 写出 XLSX。用 try-with-resources 关闭输出流和工作簿。POI 6.0.0 的 `close()` 会清理工作簿的临时文件。

窗口控制的是写入过程中保留的可访问行。数据量增加时，磁盘临时文件也会增长。实验在测试专用目录观察刷盘文件，再用 `XSSFWorkbook` 读回生成的 XLSX。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/apache-poi-shipment-export/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、POI 6.0.0 实测如下。

- 写入 250 条运单和 1 行表头后，最后刷出的行索引是 242，从 0 开始计数。写入端读不到第 1 行和第 242 行，仍能访问第 243 行和最后一行。
- 写入过程中有 1 个包含数据的磁盘临时文件，关闭 SXSSF 后临时文件数为 0。
- XSSF 从最终文件读到 251 行，表头和 250 条运单都在。首条 `SHP-1` 来自 `east`，包裹数为 2，末条 `SHP-250` 来自 `west`，包裹数为 3。

参阅 [Apache POI 6.0.0 发布说明](https://poi.apache.org/changes.html)、[SXSSF 行窗口用法](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf) 和 [SXSSFWorkbook 6.0 API](https://poi.apache.org/apidocs/6.0/org/apache/poi/xssf/streaming/SXSSFWorkbook.html)。
