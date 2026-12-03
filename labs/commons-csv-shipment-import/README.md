# Commons CSV + Commons IO 读取发货对账单

## 项目中解决什么问题

仓库发来的 UTF-8 CSV 可能带 BOM，列的顺序也可能和系统模板不同。备注里的逗号和换行属于单元格内容。这个示例先按 CSV 格式读取文件，再按列名映射运单号、运费和备注，供后续对账使用。表头错误会在解析运费前报出。

## 怎么一起用

1. 加入 `org.apache.commons:commons-csv:1.14.1` 和 `commons-io:commons-io:2.22.0`。用 Commons IO 的 `BOMInputStream` 跳过 UTF-8 BOM，再用 UTF-8 解码成字符。
2. 用 Commons CSV 的 `CSVFormat.RFC4180` 读取记录。`setHeader()` 使用文件首条记录作为表头，`DuplicateHeaderMode.DISALLOW` 拒绝重名列。开始迭代前确认存在 `shipment_id`、`fee_cny`、`note`。
3. 用 `row.get("fee_cny")` 按表头取值，再用 `new BigDecimal(原字符串)` 解析元金额，保留金额精度。业务可用 `new ShipmentImport().read(path)` 得到每条记录。

实验覆盖本地小文件的解析和表头校验。对账任务可把解析后的记录交给数据库写入或批处理。

## 运行与验证

从仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/commons-csv-shipment-import/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16 实测。测试确认样例首三个字节为 `EF BB BF`，实际列顺序为 `note,fee_cny,shipment_id`。首条备注的逗号和内嵌换行保留，两笔运费 `0.10` 和 `0.20` 元精确合计 `0.30` 元。重名 `fee_cny` 和缺少 `fee_cny` 的文件都在解析明细金额之前报错。

参阅 [Apache Commons CSV 使用指南](https://commons.apache.org/proper/commons-csv/apidocs/index.html)、[DuplicateHeaderMode](https://commons.apache.org/proper/commons-csv/apidocs/org/apache/commons/csv/DuplicateHeaderMode.html) 和 [Commons IO BOMInputStream](https://commons.apache.org/proper/commons-io/apidocs/org/apache/commons/io/input/BOMInputStream.html)。
