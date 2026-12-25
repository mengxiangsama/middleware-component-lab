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

<a id="warehouse-code"></a>

## 两仓截成同名时保留稳定仓码

**解决什么业务问题？** 16 字节装不下「上海中心仓东」和「上海中心仓西」的最后一字。只按字素截断会得到两份「上海中心仓」。见[制单前的仓库标题选型](../../docs/scenarios/shipment-label-title.md)。

**建议怎么使用？** 只在允许带仓码且要求保留部分名字的字段使用。将 [WarehouseTitle](WarehouseTitle.java) 和 [LabelPrefix](LabelPrefix.java) 放在同包，使用 ICU4J 79.1。示例用一个大写字母加三位数字的业务仓码，外加方括号和一个空格共七个 ASCII 字节。剩余预算交给 ICU，按完整字素取前缀。不要为适配示例而截断真实标识。

```java
var directory = java.util.List.of(
    new WarehouseTitle.Warehouse("A001", "上海中心仓东"),
    new WarehouseTitle.Warehouse("A002", "上海中心仓西"));
var titles = WarehouseTitle.prepare(directory, 16);
String title = titles.get("A001");
```

- 在创建面单请求前冻结目录、短名、模板预算和依赖版本。输入一仓一行，名称应是已审核的单行展示名。重复仓码、非法码、控制字符、无可用前缀或损坏 UTF-16 都会中止本批。没有自动清洗或替代字符。非空白检查不能证明字形可见。
- 同一批交换顺序不改变按码查得的值。方法不写库，目录并发变更时由调用方校验版本。重新制单要留存首次生成结果或原输入快照。接口超时应查原单，不能把重复计算标题视为允许重复开单。
- 只核对 UTF-8 字节与文本差异。渠道是否删掉仓码、打印机是否缺字、实际纸宽能否容纳，以及租户间仓码分配均未验。

从仓库根运行。下面用 OpenJDK 25 多源文件启动、curl 和 macOS 的 shasum。临时目录只放本次下载的官方 JAR。

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'rm -f "$work/icu4j-79.1.jar"; rmdir "$work"' EXIT
  jar="$work/icu4j-79.1.jar"
  curl -fsSL --proto '=https' --proto-redir '=https' 'https://github.com/unicode-org/icu/releases/download/release-79.1/icu4j-79.1.jar' -o "$jar"
  echo "28b292e60d0d00c496bae88a15b2615f89f781be13670aeac9dc90f189570e07  $jar" | shasum -a 256 -c -
  java --class-path "$jar" labs/icu4j-shipment-label-byte-limit/VerifyTitle.java
  java --class-path "$jar" labs/icu4j-shipment-label-byte-limit/LabelPrefix.java
  java labs/icu4j-shipment-label-byte-limit/CompareJdk21.java
)
```

2026-12-24，macOS 26.5 arm64、OpenJDK 25+36、ICU4J 79.1。[仓码验证](VerifyTitle.java)两次输出一致，首簇为 15 字节的组合 emoji 时，21 字节拒绝，改用获批短名可恢复，22 字节完整保留。

```text
name only: 上海中心仓 x2; 16 bytes: [A001] 上海中 / [A002] 上海中
21 bytes: rejected; approved short name: [B001] 东仓; 22 bytes: full emoji
PASS reordered retry, duplicate/invalid code, newline, blank and malformed tail
```

原前缀测试通过。JDK 25 对上文天城文样例的六字节预算返回空，和历史 JDK 21 输出不同。这里只比较给定样本。[ICU4J 边界实现](https://raw.githubusercontent.com/unicode-org/icu/release-79.1/icu4j/main/core/src/main/java/com/ibm/icu/text/BreakIterator.java)

<a id="name-content"></a>
## 截短后只剩仓码和空白怎么办？

[制单必须保留仓名](../../docs/scenarios/shipment-label-title.md#name-content)时，在 [WarehouseTitle.prepare](WarehouseTitle.java) 调用字素截短后、拼仓码前判断保留内容。10 字节减去仓码区的 7 字节只剩 3 字节。原名以 U+200B 开头再接“东仓”，保留的只有零宽空格。旧版 `isBlank()` 仍会放行。校验原名或连仓码一起校验也会误判。

- 本模板用 ICU4J UnicodeSet 要求至少一个字母、数字或具有 Extended_Pictographic、Emoji_Presentation 属性的码点。默认可忽略字符、未分配码点和单独的肤色修饰符不作依据。只检查，不删除字符，保留组合图标的连接符。
- 纯标点名也会被拒，若允许此类名称需调整模板规则。不要自动跳过前导占位符。整批停止并审批短名，沿用原仓码和预算重试。并发改名时仍要校验目录版本。字符属性无法证明设备能打印字形。

从仓库根执行上方[仓码示例的完整命令](#warehouse-code)，检查 [VerifyTitle.java](VerifyTitle.java) 输出中新增的一行。

```text
PASS placeholder-only rejected; 10 bytes: [B001] 东; accents and 007 preserved
```

2026-12-26，macOS 26.5 arm64、OpenJDK 25+36、ICU4J 79.1。修复前复现只剩 U+200B、U+00A0 或 U+3164 仍通过。修复后两次运行都拒绝上述前缀及单独的变体选择符、组合重音、连字符和肤色修饰符。获批短名“东仓”保留“东”，数字 007、组合重音字与完整组合图标回归通过。未接承运商或打印机。

[ICU 属性](https://raw.githubusercontent.com/unicode-org/icu/release-79.1/icu4j/main/core/src/main/java/com/ibm/icu/lang/UProperty.java) · [集合实现](https://raw.githubusercontent.com/unicode-org/icu/release-79.1/icu4j/main/core/src/main/java/com/ibm/icu/text/UnicodeSet.java) · [官方属性测试](https://raw.githubusercontent.com/unicode-org/icu/release-79.1/icu4j/main/core/src/test/java/com/ibm/icu/dev/test/lang/UCharacterTest.java)
