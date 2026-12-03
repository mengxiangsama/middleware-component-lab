# Lucene 在查询时展开商品名称同义短语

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
