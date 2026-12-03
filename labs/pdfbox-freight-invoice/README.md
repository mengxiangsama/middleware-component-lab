# Apache PDFBox + Java 提取运费发票字段

财务对账服务收到带文本层的供应商运费发票后，可以按双方约定的标签读取发票编号、币种和运费。PDFBox 把 PDF 上按坐标绘制的文字整理成可读文本，Java 将固定字段映射为结构化记录，供后续与运费明细对照。

## 怎样接入

1. 引入 `org.apache.pdfbox:pdfbox:3.0.8`。业务入口完成文件格式校验后，用 `Loader.loadPDF` 打开 PDF，并在读取后关闭文档。格式识别可参考 [Tika 凭证校验](../tika-upload-content-type/README.md)。
2. 用 `PDFTextStripper` 读取文本，并启用 `setSortByPosition(true)`。示例发票把部分字段值先画到右列，然后再画左列标签。按页面位置排序后，同一行的标签和值可以一起读取。
3. [提取代码](src/main/java/io/github/middlewarelab/pdfbox/FreightInvoiceExtractor.java) 找到 `Invoice ID`、`Currency` 和 `Freight total`，每个标签必须只有一个非空值。金额转成 `BigDecimal` 保留十进制精度，币种转成 `Currency`。遇到重复或缺失字段时，调用方可把该发票转人工核对。

## 运行验证

使用 JDK 17，在仓库根目录执行。测试在临时目录用 PDFBox 创建两份全合成 PDF，读取后删除文件。测试用到的字体缓存位于构建目录。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/pdfbox-freight-invoice/pom.xml clean test
```

| 合成输入 | 实测结果 |
| --- | --- |
| 标签与值的绘制顺序交错 | 提取发票号 `FRT-DEMO-101`、币种 `CNY` 和精确金额 `138.40` |
| 同一份 PDF 出现两条 `Freight total` | 抛出字段不唯一的异常 |

## 官方资料

- [Apache PDFBox 3.0.8](https://pdfbox.apache.org/download) · [PDFBox 3.0 的 Loader](https://pdfbox.apache.org/3.0/migration.html)
- [文本提取和位置排序](https://pdfbox.apache.org/3.0/faq.html#text-extraction) · [PDFTextStripper 3.0.8 源码](https://github.com/apache/pdfbox/blob/3.0.8/pdfbox/src/main/java/org/apache/pdfbox/text/PDFTextStripper.java)
