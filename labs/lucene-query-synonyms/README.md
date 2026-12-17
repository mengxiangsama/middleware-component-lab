# Lucene 在查询时展开商品名称同义短语

中文商品的不同叫法只对指定类目生效时，先看[充电宝与移动电源的查询、验收和撤回](#category-aliases)。

商品里有 `USB C Charger` 和 `Type C Charger` 两种写法。用户搜索任一个名称时，可以命中两种标题，同时保留短语搜索要求的相邻词项。Lucene 的 `SynonymGraphFilter` 在查询分析阶段给两种写法建立替代路径，`QueryBuilder` 再按这些路径生成短语查询。

| 组件 | 在项目中的分工 |
| --- | --- |
| Lucene `IndexWriter` | 将原始商品标题分词并记录词项位置，供后续短语匹配。 |
| `SolrSynonymParser` 与 `SynonymGraphFilter` | 读取同义词规则，在处理查询词项时生成可替代的短语路径。 |
| Lucene `QueryBuilder` | 将查询分析器输出转换成带位置要求的短语查询。 |

## 接入步骤

1. 引入同版本的 `lucene-core` 和 `lucene-analysis-common`。商品标题使用支持位置的 `TextField`，索引时用 `StandardAnalyzer`。[实验 POM](pom.xml)
2. 在同义词文件中填写 `usb c, type c`。用开启等价展开的 `SolrSynonymParser` 读成 `SynonymMap`。查询分析器先进行同样的分词和小写归一化，再应用 `SynonymGraphFilter`。[同义词文件](src/test/resources/synonyms.txt) · [SynonymGraphFilter 源码](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/common/src/java/org/apache/lucene/analysis/synonym/SynonymGraphFilter.java)
3. 用查询分析器构造短语查询。将 `slop` 设置为 0，要求同一条匹配路径上的词项相邻。示例中的同义词作用于查询，同一个索引可以先跑普通查询，再用加载规则的分析器查询。[QueryBuilder 源码](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/util/QueryBuilder.java)

```java
var query = new QueryBuilder(queryAnalyzer)
        .createPhraseQuery("title", "USB C charger", 0);
```

## 运行与验证

准备 JDK 21+ 和可下载 Maven 依赖的网络，确认 Maven 也使用该 JDK。从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test
```

测试把三条商品记录写入同一个内存索引，复用一个 `IndexSearcher` 对照两种查询分析器。命中结果按商品 ID 排序，便于比对命中集合。[测试代码](src/test/java/io/github/middlewarelab/lucenesynonyms/QuerySynonymsTest.java)

| 短语 | 普通查询 | 同义词展开 |
| --- | --- | --- |
| `USB C charger` | `usb-c` | `type-c`、`usb-c` |
| `type c charger` | `type-c` | `type-c`、`usb-c` |

2026-12-03 在 macOS ARM64、Corretto JDK 21.0.5 和 Lucene 10.6.0 上实测，1 项测试通过。展开后的查询包含 `title:"type c charger"` 与 `title:"usb c charger"` 两个短语分支。两次展开都排除了 `Type Fast C Charger`。单独查询该商品的完整短语，验证了它已在索引中。

## 官方资料

- [Apache Lucene 10.6.0 发行版](https://github.com/apache/lucene/releases/tag/releases%2Flucene%2F10.6.0) · [系统要求](https://lucene.apache.org/core/10_6_0/SYSTEM_REQUIREMENTS.html)
- [SolrSynonymParser 源码](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/common/src/java/org/apache/lucene/analysis/synonym/SolrSynonymParser.java)

<a id="category-aliases"></a>

## 搜「快充充电宝套装」，怎样找齐移动电源又排除保护套？

**解决什么业务问题？** 同一个充电设备类目有三件商品，分别写成「快充充电宝套装」「快充移动电源套装」和「快充PowerBank套装」。三种问法都要命中这三件。用户要求快充和套装，夹入「旅行」、缺前后词、顺序颠倒或实际属于保护套类目的商品都不应混入。SKU `0007` 与 `7` 仍指向不同商品。

**建议怎么使用？** 已用 SmartCN 给标题建索引、已有精确类目和 SKU 字段时，可以只在查询端为一个类目发布一组别名。索引不动，切换前拿已知问法和完整 SKU 集合验收。没有可靠类目时，标题本身不足以区分商品与保护套。若要更换写入分词器或给现有商品补类目字段，需另做数据更新，可参考[分词切换与验收](../lucene-smartcn-catalog-title/README.md#analyzer-cutover)。

### 最小接入

1. 使用 JDK 21 和[同版依赖](pom.xml) `lucene-core`、`lucene-analysis-common`、`lucene-analysis-smartcn` 10.6.0。参照 [load 和 add](src/test/java/io/github/middlewarelab/lucenesynonyms/TitleAliasesTest.java)，用 `SmartChineseAnalyzer` 写 `TextField("title", …)`，类目和 SKU 用不分词的 `StringField`，SKU 还需存储，验收时读出原值。
2. 在查询服务中为同一个固定的 `IndexSearcher` 和规则类目创建一个 [TitleAliases](src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java)。把查询计划中的 `query()` 交给同一个搜索器，记录 `version()`。调用者负责读者的生命周期。下例放在测试类的测试方法中，复用其 11 件商品和读取全部 SKU 并排序的 `ids`。
3. 规则类目 `power` 和保护套类目 `case` 都按所选类目精确过滤。只有 `power` 展开别名，`case` 仍能单独按原短语搜索。示例要求调用方提供已确定的类目，未实现权限校验。精确商品号走 `sku`，保留前导零。

```java
var aliases = new TitleAliases(searcher, "power");
var approved = Set.of("0007", "7", "P3");
var checks = Map.of(
    "快充充电宝套装", approved,
    "快充移动电源套装", approved,
    "快充PowerBank套装", approved,
    "快充充电器套装", Set.of("charger"),
    "无线充电宝套装", Set.<String>of());
aliases.publish(1, "充电宝,移动电源,powerbank", checks);
var before = aliases.title("power", "快充移动电源套装");
aliases.disable(2);
var after = aliases.title("power", "快充移动电源套装");
System.out.println("v" + before.version() + " " + ids(before.query()));
System.out.println("v" + after.version() + " " + ids(after.query()));
System.out.println("sku " + ids(aliases.sku("power", "0007")));
```

依次得到 `v1 [0007, 7, P3]`、`v2 [7]`、`sku [0007]`。旧查询在撤回后执行，仍按它创建时的规则工作。这里的版本只表示查询规则，同一版索引可搭配不同版本的查询规则。

### 为什么要先看分词位置

`充电宝` 实际分成 `充电 / 宝`，`移动电源` 分成 `移动 / 电源`，`PowerBank` 只有一个词项 `powerbank`。由相同的 SmartCN 解析别名和查询，再用 `SynonymGraphFilter` 生成不同长度的路径，`QueryBuilder.createPhraseQuery(..., 0)` 按路径保留前后的词和顺序。短语可以出现在更长的标题里，不能代替类目过滤。

例如「快充充电，宝套装」的普通查询是 `title:"快 充 充电 ? 宝 套装"`，在本组数据只命中带逗号的 `split`。直接展开时，分隔位置被跨过，同类目竟命中三件连续标题，连 `split` 也丢了。再去掉类目过滤还会带出两件保护套。仅设 `slop=0` 挡不住这类错误。

因此先检查原始分词流。词项位置增量不为 1、空查询或超过 6 个分析后词项时抛出 `IllegalArgumentException`，接入层应提示改写，避免当成零商品。这只检查分析器保留下来的位置间隔，不保证标点逐字匹配。本例限制为一个由半角逗号分隔、含 2 或 3 种写法的等价组，每种只允许 Unicode 字母（含汉字）和数字，以限制路径数。分析后相同的写法（如 `PowerBank,powerbank`）会被拒绝。输入上限和格式都是示例策略。

### 发布失败与恢复

- 由业务侧独立给出应命中的 SKU 和应为空的查询。每次最多读期望数量加一条，同时比较数量和完整集合。只看前两条可能放过多出来的第三件。语法正确却把「充电器」加进来的规则也会被这组验收拦下。样本未涵盖的歧义仍要评估。
- 同一服务实例串行发布，验收通过才整组替换，查询只读取一次当前版本。两名发布者同时提交同号不同正文时，只有一份能生效。版本从 0 开始，发布或显式撤回都递增一版。当前版本和原始规则正文相同则直接返回，不复验更换后的清单。若要重验请提交下一版。旧版、跳版、同版不同内容或空规则都被拒绝。验收失败保留旧版，可修正规则后重试下一版。
- 撤回用 `disable`。同一实例中已经构造的查询不会随之改变。重启后从无规则的第 0 版开始。跨进程同步、持久化审批、换索引读者后重验、多个同义词组冲突以及真实流量的排序效果都未覆盖。

### 复跑与验证记录

仓库根执行下方命令。需要能下载 Maven 依赖。总计 5 项测试，其中 4 项覆盖上述中文别名，另 1 项保留本页原英文短语对照。

```sh
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test
```

2026-12-18，macOS 26.5 arm64、OpenJDK 21.0.5、Maven 3.9.11、Lucene 10.6.0。每个中文测试独立建立合成内存索引，查询前后使用同一个读者。只搜「充电宝」时从 4 件变为 7 件，搜「移动电源」和「powerbank」也得到这 7 件。加上「快充」和「套装」两个限定后，各命中相同的 3 件。下列为关键输出，列表按 SKU 排序。

```text
PASS power category: bare aliases each hit 7, qualified phrases each hit 3
PASS same 11 products: [0007], [7], [P3] -> each [0007, 7, P3]
PASS case1 and case2 stayed separate; SKU 0007 != 7; prefix, suffix and order required
PASS gap control: title:"快 充 充电 ? 宝 套装" matched [split]; unchecked synonyms [0007, 7, P3]; without category [0007, 7, P3, case1, case2]
PASS gap rejected before expansion; ordinary continuous phrase still matched
PASS exact acceptance: two expected, a third hit stopped publication
PASS invalid and wrong-meaning rules retained v1; old plan [0007, 7, P3], disabled v2 [7]
PASS competing v1 publications: one winner, one conflict; complete winning results
```

另在七份临时副本中分别去掉位置间隔检查、类目过滤或别名作用范围，放宽词距，只读期望数量，提前切换，忽略同版正文冲突。测试均发现错误。[SmartCN 分词切换](../lucene-smartcn-catalog-title/verify.sh)单独以 `--cutover` 复跑，未与这组别名实现联合切换。

[SmartCN](https://lucene.apache.org/core/10_6_0/analysis/smartcn/org/apache/lucene/analysis/cn/smart/SmartChineseAnalyzer.html) · [位置增量](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/analysis/tokenattributes/PositionIncrementAttribute.java) · [同义词图的输入要求](https://lucene.apache.org/core/10_6_0/analysis/common/org/apache/lucene/analysis/synonym/SynonymGraphFilter.html) · [Lucene 多词短语测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/util/TestQueryBuilder.java)
