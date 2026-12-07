# ICU4J：发货面单标题按 UTF-8 字节限长，不切断可见字符

**解决什么问题？** 仓库名要交给有 UTF-8 字节预算的旧面单接口。直接截字节可能产生无效 UTF-8；按 Java `char` 或 Unicode 码点截断，也可能把一个组合 emoji 或带重音的字切成另一种可见内容。

**怎么用？** 用 ICU4J 的字符边界迭代器走完整的扩展字素簇（例如一个 emoji 及其肤色或连接成分）。从头按簇累计 UTF-8 字节，装不下下一个簇就停止，返回原文的最长合法前缀。不跳过中间的簇，也不做 Unicode 规范化。

## 最小接入

1. 引入 Maven 坐标 `com.ibm.icu:icu4j:79.1`，在组装面单字段时调用 [LabelPrefix.fit](LabelPrefix.java)，每次调用使用独立的 `BreakIterator.getCharacterInstance(ULocale.ROOT)`。不要在线程间共享可变的迭代器。
2. 先用 UTF-8 编码器拒绝未配对的代理项，避免 Java 转换时悄悄替换数据。按字段实际编码算预算；字节上限必须来自对接契约，不使用字符数、显示宽度或整个 HTTP JSON 报文大小代替。
3. 只用于允许截断的展示文本，不截断 SKU、运单号、签名输入。若真实字段要求非空，且首簇本身超过预算，生产调用方应按契约拒绝或另选显示名。

## 实测

需要 JDK 21 与从 [ICU 79.1 官方发布](https://github.com/unicode-org/icu/releases/tag/release-79.1) 获取并验摘要的 JAR。把路径换为本机依赖位置，Java 源文件模式无需生成应用 JAR：

```sh
java --class-path /absolute/path/to/icu4j-79.1.jar labs/icu4j-shipment-label-byte-limit/LabelPrefix.java
```

| 输入和字节预算 | 实测前缀 |
| --- | --- |
| `仓库👩🏽‍💻A`，10 | `仓库`（6 字节）；按码点会错误留下 `仓库👩` |
| 同一标题，20 / 21 / 22 | `仓库` / `仓库👩🏽‍💻` / 全标题 |
| `e` + combining acute + `X`，1 / 3 | 空 / 未改写的组合重音字符 |

另核对零预算、负预算和损坏的 UTF-16。仅验证本地字素边界和 UTF-8 字段字节数，不模拟面单接口、打印宽度或数据库。参考 [ICU 边界分析](https://unicode-org.github.io/icu/userguide/boundaryanalysis/) · [ICU4J BreakIterator](https://unicode-org.github.io/icu-docs/apidoc/released/icu4j/com/ibm/icu/text/BreakIterator.html)。


## Java 21 已自带字符边界，什么时候足够？

先用应用支持的语言和实际 JDK 补测试，不必为这组中文标签直接增加依赖。以下命令只用 JDK 的 `java.text.BreakIterator` 而不用 ICU4J JAR：

```sh
java labs/icu4j-shipment-label-byte-limit/CompareJdk21.java
```

OpenJDK 21.0.13.1 上，原中文、组合 emoji、重音的边界与 ICU4J 79.1 一致。但 `U+0915 U+094D U+0924` 的天城文组合在 6 字节预算下，该 JDK 返回前两个码点，ICU4J 79.1 返回空；在 9 字节时两者都保留完整组合。不同版本的规则可能变化；若业务支持这类文本且要求保留完整组合字，以使用的运行时版本和明确语料验收，而不是把原中文用例推广到所有语言。参考 [Java 21 字符边界](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/BreakIterator.html) · [Unicode 15.1 GB9c](https://www.unicode.org/reports/tr29/tr29-43.html#GB9c)。
