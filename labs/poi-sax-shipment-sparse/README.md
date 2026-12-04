# Apache POI SAX：稀疏 XLSX 按列地址导入发货明细

## 解决什么问题，怎么使用

发货工作簿的 A、B、C 列分别是运单号、SKU 和件数。若某行没有 B 单元格，事件读取可能只回调 A3、C3；如果应用按到达顺序把第二次回调作为 SKU，数量就被错放到 SKU。这里按原始列地址归位：缺 SKU 报 B3，件数为 0 报 C4，缺件数报 C5。

需要 JDK 21 和支持 `--parallel` 的 curl（7.66.0+），以及 Maven Central 网络。脚本用 POI 6.0.0 真实写入小 XLSX，再用事件式读取；不依赖 Office、Docker 或 Maven 缓存：

```sh
sh labs/poi-sax-shipment-sparse/verify.sh
```

## 接入步骤

1. 验证模板表头和列约定。以 `XSSFReader` 找到目标工作表，给 `XSSFSheetXMLHandler` 提供样式、共享字符串及自己的每行处理器。
2. 在 `startRow` 清空行缓冲区。在 `cell` 用 `CellReference` 取列位置，不用回调次数猜列。缺失格没有值时保持空，不把文本标识转成数字。
3. 在 `endRow` 把缺失格、格式错误和业务值错误区分开，按工作表实际行列报错。当前例子一行只报第一个错误，正常运单 `000123-1` 原样保留。
4. 真实大表应限制文件大小与数据量，逐行输出或分批持久化，不像验收夹具那样把所有行留在内存。格式化文本适合约定模板，本例不验证外部工作簿的公式、原始数字类型、多 Sheet 或合并格。

## 如何核对

| 输入 | 预期行为 |
| --- | --- |
| A2/B2/C2 均有效 | 导入 `000123-1 / SKU-A / 2` |
| A3 与 C3 存在，B3 未在文件中 | SAX 只报 A3、C3；拒绝 B3 缺失，不列错位 |
| C4 确实写了 0 | 拒绝 C4，原因是必须大于 0，不是缺失 |
| C5 未写入 | 拒绝 C5 缺失 |

验证只是解析合成工作簿，不调用仓储接口，无性能结论。POI 的 Log4j 提示未配置日志实现不影响脚本断言。

[Apache POI 事件式读取](https://poi.apache.org/components/spreadsheet/how-to.html#xssf_sax_api) · [POI 6.0.0 官方 XSSFSheetXMLHandler](https://github.com/apache/poi/blob/REL_6_0_0/poi-ooxml/src/main/java/org/apache/poi/xssf/eventusermodel/XSSFSheetXMLHandler.java)
