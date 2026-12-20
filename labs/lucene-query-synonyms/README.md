# Lucene 在查询时展开商品名称同义短语

中文别名只在某一类目生效时，先看[商品名查询与撤回](#category-aliases)。商品和包装的叫法都不同时，见[仅给指定商品展开包装别名](#product-package-aliases)。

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

因此先检查原始分词流。词项位置增量不为 1、空查询或超过 6 个分析后词项时抛出 `IllegalArgumentException`，接入层应提示改写，避免当成零商品。这只检查分析器保留下来的位置间隔，不保证标点逐字匹配。单组入口 `publish` 接受一个由半角逗号分隔、含 2 或 3 种写法的等价组，每种只允许 Unicode 字母（含汉字）和数字，以限制路径数。分析后相同的写法（如 `PowerBank,powerbank`）会被拒绝。输入上限和格式都是示例策略。

### 发布失败与恢复

- 由业务侧独立给出应命中的 SKU 和应为空的查询。每次最多读期望数量加一条，同时比较数量和完整集合。只看前两条可能放过多出来的第三件。语法正确却把「充电器」加进来的规则也会被这组验收拦下。样本未涵盖的歧义仍要评估。
- 同一服务实例串行发布，验收通过才整组替换，查询只读取一次当前版本。两名发布者同时提交同号不同正文时，只有一份能生效。版本从 0 开始，发布或显式撤回都递增一版。当前版本和原始规则正文相同则直接返回，不复验更换后的清单。若要重验请提交下一版。旧版、跳版、同版不同内容或空规则都被拒绝。验收失败保留旧版，可修正规则后重试下一版。
- 撤回用 `disable`。同一实例中已经构造的查询不会随之改变。重启后从无规则的第 0 版开始。跨进程同步、持久化审批、换索引读者后重验和真实流量排序效果都未覆盖。[商品与包装两组](#product-package-aliases)另验冲突及局部撤回。

### 复跑与验证记录

仓库根执行下方命令。需要能下载 Maven 依赖。下列单组记录对应当时的 5 项测试，其中 4 项覆盖中文别名，另 1 项为英文对照。加入商品与包装组合时同一命令运行 10 项，加入[部分组合](#selected-aliases)后共 15 项。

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

<a id="product-package-aliases"></a>

## 搜快充充电宝套装，怎样找齐移动电源组合装，又不扩大充电器的搜索范围？

**解决什么业务问题？** 同一充电设备类目里，运营确认三种商品名「充电宝、移动电源、PowerBank」和三种包装写法「套装、组合装、Kit」可以两两组合，共九件。只加商品名别名会漏掉六件。直接把包装名设为全类目的等价词，又会让「快充充电器套装」误中充电器 Kit。

**建议怎么使用？** 当全部组合都经业务确认等价，且包装词紧跟商品名时，用 `publishPair` 一起发布。只有商品名不同，沿用[单组规则](#category-aliases)。仅部分组合等价时，按[已批准的完整问法](#selected-aliases)展开。品牌、型号或上下文会改变含义且无法列清时，先保留原词查询。真正要改索引分词时，再看[重建与切换](../lucene-smartcn-catalog-title/README.md#analyzer-cutover)。

### 规则放在查询服务

- 按[实验依赖](pom.xml)使用 JDK 21、Lucene 10.6.0 的 core、analysis-common、analysis-smartcn。索引中标题用带词项位置的 SmartCN `TextField`，类目和 SKU 走精确字段，存储 SKU 供验收。固定读者场景下不用重建索引。参见[商品数据与断言](src/test/java/io/github/middlewarelab/lucenesynonyms/PairedAliasesTest.java)和[字段写入](src/test/java/io/github/middlewarelab/lucenesynonyms/TitleAliasesTest.java)。
- [TitleAliases](src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java) 解析两行等价规则。第一行是三种商品名，第二行是九种完整的「商品名 + 包装」短语。只生成一份 `SynonymMap`，只经过一次 `SynonymGraphFilter`。匹配更长的完整短语时可替换包装，仅匹配商品名时只替换商品名。单独的「套装」没有规则。对同类目其他商品，两行各写一个独立组会放大召回，见下方对照。
- `title` 先检查原始词项位置，再用零词距建短语查询并过滤所选类目。`sku` 不展开。包装前夹了「旅行」就只展开商品名。「快充」是用户给定的限定词，发布参数 `previewPrefix` 只给验收问法加前缀，不会给用户自动加词。无前缀传空串。实测不带快充的「充电宝套装」会多查出一件普通款。
- 每组 2 至 3 种写法，半角逗号分隔。拒绝分析后重复的 `kit,kits`，也保守拒绝跨组共用词项，如「移动电源」与「电源包」共用「电源」。单次查询最多 6 个原始词项，带位置间隔、空输入和超长查询应提示改写，不能当成没货。

### 如何验收、重试和只撤回包装规则

在 `PairedAliasesTest` 的测试方法里使用以下片段。复用其 20 件商品、`searcher` 及 `new TitleAliases(searcher, "power")` 创建的 `aliases`。业务应独立给出准确的 SKU 集合，不能从候选查询抄回结果。

```java
var all = Set.of("0007", "7", "A3", "B1", "B2", "B3", "C1", "C2", "C3");
var checks = Map.of(
        "快充充电宝套装", all,
        "快充移动电源组合装", all,
        "快充充电器套装", Set.of("charger"),
        "快充PowerBankKit", Set.of("joined"),
        "无线充电宝套装", Set.<String>of());
aliases.publishPair(1, "充电宝,移动电源,powerbank", "套装,组合装,kit", "快充", all, checks);
var saved = aliases.title("power", "快充充电宝套装");
aliases.publish(2, "充电宝,移动电源,powerbank",
        Map.of("快充充电宝套装", Set.of("0007", "B1", "C1")));
System.out.println("saved " + ids(searcher, saved.query()));
System.out.println("name only " + power("快充充电宝套装"));
aliases.disable(3);
System.out.println("plain " + power("快充充电宝套装"));
```

在独立测试副本中执行上方片段，实际输出如下。

```text
saved [0007, 7, A3, B1, B2, B3, C1, C2, C3]
name only [0007, B1, C1]
plain [0007]
```

自动验收在前缀、商品和包装之间加空格，逐个检查所有组合的完整 SKU 集合。再用 `checks` 核对真实用户写法、其他商品和应为空的问法。SmartCN 将 `PowerBank Kit` 分为两个词，连写的 `PowerBankKit` 只有一个词，测试中仅匹配 `joined`。如果连写也必须命中九件，把要求加入验收就会拦截这次发布，需另定连写规则。

同一服务实例内发布者串行，全部检查通过才替换当前规则。任一检查失败保留原版，修正后重试下一版。当前版号、两组原文及顺序相同视为重复，不重验新的样本。改验收清单要升版。同号改包装、跳版或重放过期版本均拒绝。撤回包装用下一版 `publish`，撤回全部用 `disable`。记录计划版本，已经取得的查询仍按原版执行。重启回到第 0 版，恢复需重新加载可信规则并验收。

### 运行与结果核对

仓库根目录执行，Maven 需能下载依赖且使用 JDK 21。仅核对本节可加 `-Dtest=PairedAliasesTest`。

```sh
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test
```

| 问法 | 原词 | 只启用商品名 | 商品名与包装组合 |
| --- | --- | --- | --- |
| 快充充电宝套装 | 0007 | 0007、B1、C1 | 全部九件 |
| 快充移动电源组合装 | B2 | 7、B2、C2 | 全部九件 |
| 快充充电器套装 | charger | charger | charger |

2026-12-18，macOS 26.5 arm64、Corretto OpenJDK 21.0.5、Maven 3.9.11、Lucene 10.6.0。固定内存索引，完整 10 项连续两次通过，含组合 5 项、单组中文 4 项和英文 1 项。复核表中完整集合、包装单搜、重叠词项、同号争用与在途查询。四组合反例里只有最后一种「快充 充电宝 旅行组合装」达到 7 个词项，整版被拦截。

```text
PASS paired: concurrent v1 with different packages kept one complete six-SKU set
PASS paired: independent groups [charger, charger-kit] -> scoped [charger]; bare package unchanged [0007, B1, C1, charger, no-speed, travel]
PASS paired: fourth combination over six terms and false joined spelling both blocked
PASS paired: 20 documents; 1 exact -> 3 by name -> all 9 spellings each find [0007, 7, A3, B1, B2, B3, C1, C2, C3]
PASS paired: order, gaps, other category, joined PowerBankKit and exact SKUs isolated
PASS paired: invalid releases kept v1; name-only v2=3, disabled v3=1, saved v1=9
```

在独立副本里把包装扩到整个类目、只验第一种组合、跳过控制样本、提前切换、放行词项重叠、忽略包装版本或只保留商品名，测试均失败。未覆盖真实商品召回率、排序、自动拆连写、任意多组冲突消解、持久化或多机发布。

官方依据见 [规则解析格式](https://lucene.apache.org/core/10_6_0/analysis/common/org/apache/lucene/analysis/synonym/SolrSynonymParser.html)、[图过滤器的输入约束和最长匹配](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/common/src/java/org/apache/lucene/analysis/synonym/SynonymGraphFilter.java)、[按路径创建短语查询](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/util/QueryBuilder.java)和[同义词图测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/common/src/test/org/apache/lucene/analysis/synonym/TestSynonymGraphFilter.java)。

<a id="selected-aliases"></a>

## 只允许三种获批的搭配互相搜到，如何避免多搜六件？

**解决什么业务问题？** 在[商品标题搜索](../../docs/scenarios/product-title-search.md#selected-aliases)中，运营只认可三句完整问法等价。即使结果数量正确，货号也可能错。用同一批 20 件合成商品对照，搜「快充充电宝套装」得到以下结果。

| 查询策略 | 命中 SKU | 如何选择 |
| --- | --- | --- |
| 原词 | 0007 | 等价关系尚未确认时保留，另两件无法召回 |
| [只替换商品名](#category-aliases) | 0007、B1、C1 | 包装必须保持原样时使用 |
| [两组展开](#product-package-aliases) | 全部九件 | 商品与紧邻包装的每种组合均等价时使用 |
| 完整问法清单 | 0007、B2、C3 | 只有指定搭配互认，代价是维护每个问法和验收样本 |

**建议怎么使用？** 在请求进入 Lucene 查询服务时，先确定类目，再用原始输入查清单。每个服务只保留一套当前规则，清单发布会替换旧规则。同一类目要同时保留多组时见[分组发布](#grouped-aliases)。清单外的短语仍可按原词搜到。若业务要限制哪些商品可见，应另行做权限或商品过滤。

### 最小接入与验收

使用 JDK 21 和 [pom.xml](pom.xml) 的 Lucene 10.6.0 依赖。复用 [20 件商品的建索引方法](./src/test/java/io/github/middlewarelab/lucenesynonyms/PairedAliasesTest.java)。标题 `title` 用 SmartChineseAnalyzer 和保留位置的 TextField，`category` 与 `sku` 用 StringField，SKU 唯一且存储原串。在固定读者上创建 `var aliases = new TitleAliases(searcher, "power");`。以下代码可放进 [SelectedAliasesTest](./src/test/java/io/github/middlewarelab/lucenesynonyms/SelectedAliasesTest.java) 新的测试方法内，直接使用其初始化好的 `aliases`。

```java
var approved = Map.of(
    "快充充电宝套装", Set.of("0007"),
    "快充移动电源组合装", Set.of("B2"),
    "快充PowerBank Kit", Set.of("C3"));
var controls = Map.of(
    "快充充电宝组合装", Set.of("7"),
    "快充充电器套装", Set.of("charger"));
aliases.publishSelection(1, approved, controls);
var hits = aliases.searchTitle("power", "快充充电宝套装", 10);
System.out.println("v" + hits.version() + " " + hits.skus().stream().sorted().toList());
System.out.println(aliases.searchTitle("power", "快充充电宝组合装", 10).skus());
```

应打印 `v1 [0007, B2, C3]` 和 `[7]`。示例对第一组排序方便核对，实际接口按搜索结果取前 N 条。SKU 单号查询走 `sku`，不能把 0007 转成 7。

[TitleAliases](./src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java) 先复制清单和对照样本。要求 2 至 9 个完整问法，每句有非空原始 SKU 集合，另给至少一条清单外的对照。清单和对照都由业务独立提供。查询短语限制为连续的 1 至 6 个词项。

1. 逐句核对类目下的原始命中，多取一件排查多召回。交换两句对应的货号，即使并集不变，也会拒绝整版。
2. 以零间距短语组成布尔查询，至少命中一句，外层强制匹配并按类目过滤。再核对每句展开后的并集和对照样本，通过后一次替换。SKU 只用于验收。实际请求仍查标题索引。
3. 仅相同类目且输入字符串完全一致才展开。换成小写 `kit` 或把一个空格改成两个都只返回 C3，连写 `快充PowerBankKit` 只返回 joined。原先其余六种搭配各自只返回一件。配件类目搜同句仍可命中自己的保护套。

### 错误恢复和换索引

同一实例串行发布，当前版本和内容完全相同可重试。并发提交不同的 v1 只有一个成功。过期、跳版、同号变更或验收失败均保留原版。撤一条用 v2 发布剩余两句，全部撤回用 `disable(3)`。本次对照中结果从三件变成两件再回到一件，已生成的旧查询在旧读者上仍返回三件。

完整输入控制展开时机，Lucene 短语仍能匹配更长的标题。第 21 件「快充充电宝套装 保护套」错分进 power 后，拿旧查询直接查新目录会多出 sleeve。让查询走绑定读者的 `searchTitle`。在调用方串行处理规则发布和切换，用 `active.get().recheckSelection(nextSearcher)` 生成候选服务，通过后才用 `active.set(candidate)` 替换。重验失败继续读旧目录，修正类目后再次核对。实测 v2 保留，power 仍命中三件，case 返回 cover 和 sleeve。调用方负责关闭失败的候选读者，也要等在途请求结束后再关旧读者。

### 复跑与证据

仓库根执行，首次需能下载依赖。

```sh
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml -Dtest=SelectedAliasesTest clean test
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test
```

2026-12-18，macOS 26.5 arm64，Corretto 21.0.5，Maven 3.9.11，Lucene 10.6.0。新测 5 项通过，完整 15 项连续两次通过。独立副本运行上方接入片段得到预期两行。关键输出如下。

```text
PASS selection: raw [0007], names [0007, B1, C1], pairs 9, selected [0007, B2, C3]
PASS selection: swapped per-phrase SKUs and false controls rejected, retained v1
PASS selection: old query leaked sleeve on 21 docs; switch blocked; fixed 21 kept v2 and 3 SKUs
```

独立副本分别去掉逐句核验、换索引重验、类目判断、同版内容比较或集合复制，测试均失败。仅覆盖单 JVM 的固定内存索引和显式换读者。未验证自动刷新、多套清单并存、重启恢复、跨机同步和真实商品排序。

官方资料见 [QueryBuilder 短语查询](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/util/QueryBuilder.java)、[BooleanQuery 最少匹配数](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/search/BooleanQuery.Builder.html)、[布尔查询示例](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/search/TestBooleanQuery.java)和 [SmartCN 分词测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/analysis/smartcn/src/test/org/apache/lucene/analysis/cn/smart/TestSmartChineseAnalyzer.java)。

<a id="grouped-aliases"></a>

## 同一类目的普通装、旅行装和充电器怎样各搜各的别名？

**解决什么问题？** 普通装有三种问法，旅行装有两种。运营批准各组内部互认。连续调用两次 `publishSelection`，普通装从三件退回一件。把五句当成等价词，搜普通装又会带出两件旅行装。

**建议怎么使用？** 如果已有精确类目、稳定且唯一的 SKU 和 SmartCN 标题位置索引，用 `publishSelections` 一次提交这个类目的所有独立组。每组对应一个短语查询，整版一起验证和切换。仅一组时沿用[单组接口](#selected-aliases)。商品和包装可以任意搭配时可选[两组词组合展开](#product-package-aliases)，无需逐句维护。不能确认哪些搭配等价时保留原词。

### 在服务哪里接入

使用 JDK 21、[Lucene 10.6.0 依赖](pom.xml)，在同一固定读者上为 `power` 类目创建 [TitleAliases](src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java)。商品字段与[原有索引](src/test/java/io/github/middlewarelab/lucenesynonyms/PairedAliasesTest.java)一致。下段可放进 [GroupedAliasesTest](src/test/java/io/github/middlewarelab/lucenesynonyms/GroupedAliasesTest.java) 的新测试方法中，复用其 20 件商品和 `aliases`。

```java
var standard = Map.of("快充充电宝套装", Set.of("0007"),
        "快充移动电源组合装", Set.of("B2"), "快充PowerBank Kit", Set.of("C3"));
var travel = Map.of("快充充电宝旅行套装", Set.of("travel"),
        "快充移动电源旅行Kit", Set.of("travel-kit"));
var charger = Map.of("快充充电器套装", Set.of("charger"),
        "快充充电器Kit", Set.of("charger-kit"));
var controls = Map.of("快充充电宝组合装", Set.of("7"), "快充PowerBankKit", Set.of("joined"));
aliases.publishSelections(1, Map.of("standard", standard, "travel", travel, "charger", charger), controls);
for (var text : List.of("快充充电宝套装", "快充充电宝旅行套装", "快充充电器套装")) {
    var hits = aliases.searchTitle("power", text, 10);
    System.out.println("v" + hits.version() + " " + hits.skus().stream().sorted().toList());
}
aliases.publishSelections(2, Map.of("standard", standard, "charger", charger), controls);
System.out.println("v2 " + aliases.searchTitle("power", "快充充电宝旅行套装", 10).skus());
```

| 发布与查询 | 规则和代价 |
| --- | --- |
| 组织清单 | 外层是组名，内层是完整输入到原词应命中 SKU 集合的映射。每组 2 至 9 句，每句按 SmartCN 分词最多 6 个连续词项。另提供至少一条对照。组名、问法应在构建 Map 之前检查重复，已被覆盖的条目无法由服务恢复。 |
| 校验与生效 | 在当前读者上逐句核对原词，再为每组构造至少命中一条短语的布尔查询，加精确类目过滤。按每句入口验证整组命中及对照，最后一次替换生效版本。SKU 只用于验收，查询实际访问索引。组越多，发布期间要运行的查询越多。 |
| 冲突处理 | 同一句不能在两组出现，也不能同时作为对照。即使输入不同，例如 `快充PowerBank Kit` 与 `快充PowerBank kit`，若两组都命中 C3 也拒绝整版。先核清归属，失败后仍用旧版。 |
| 日常检索 | 只对指定类目的原始完整输入启用组内扩展。小写或多空格的未列输入仍可能按原词命中一件。标题可以比短语更长。精确 SKU 继续用 `sku`，保留 0007 和 7 的区别。 |

### 同号重试、撤回与换索引

- 单实例串行发布。组名、分组、问法、货号及对照相同可重放。把同一句从一组移到另一组，即使七句和对应货号都没变，也不能沿用同版号。输入会被复制，调用期间不要并发修改。
- 下一版提交仍要保留的所有组。空清单不生效，全部撤回要调 `disable`。旧接口 `publishSelection` 会以单组 `default` 替换整版，不追加。撤回后原词仍能查到，已生成的查询在旧读者上仍按原规则执行。
- 调用方串行处理规则发布和读者交接。候选索引删掉 travel-kit 后，即使普通装检查通过，`recheckSelection` 也拒绝交接。确认删除符合业务意图后，示例先在旧服务发布去掉旅行组的第 2 版，再重验候选并切换。两个步骤分开生效。若删除涉及禁售，必须另外拦截旧目录的展示与下单。关闭旧读者前等在途查询完成。

### 复跑与结果

从仓库根运行。首次需要下载 Maven 与依赖。

```sh
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml -Dtest=GroupedAliasesTest clean test
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test
```

2026-12-20 在 macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Lucene 10.6.0 上实测。上面的接入片段在独立副本输出如下，排序仅为核对集合。

```text
v1 [0007, B2, C3]
v1 [travel, travel-kit]
v1 [charger, charger-kit]
v2 [travel]
```

分组测试 6 项、模块全套 21 项通过，已缓存依赖后用 `-o` 复跑全套也通过。关键输出如下。

```text
PASS control: replacing 3 -> 1, flattened standard and travel [0007, B2, C3, travel, travel-kit]
PASS independent: standard [0007, B2, C3], travel [travel, travel-kit], charger [charger, charger-kit]
PASS withdraw: travel 2 -> 1, standard 3, charger 2, old plan 2; disable reset all
PASS reader: travel-kit deleted, v1 rejected on 19 docs, approved withdrawal let v2 pass
```

两个发布线程竞争同一版时，只有一份完整清单生效。独立副本中分别去掉跨组 SKU 检查、同版清单比较、换读者重验，相关断言各失败一次。只覆盖单 JVM、内存索引和合成商品。未验重启恢复、多机发布、自动刷新、共享货号的消歧、排序效果或大词典吞吐。

[Lucene 短语查询](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/util/QueryBuilder.html) · [布尔查询](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/search/BooleanQuery.Builder.html) · [读者刷新](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/index/DirectoryReader.html) · [返回商品场景](../../docs/scenarios/product-title-search.md#grouped-aliases)
