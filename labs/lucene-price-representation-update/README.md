# Lucene：商品已经排到最低价，为什么过滤和展示还是旧价？

**解决什么问题？** 同一价格如果分别存为排序列、范围搜索字段和展示字段，只更新其中一份会让列表互相矛盾。例如商品按 200 分排到第一，但商品卡展示 700 分，筛选“300 分以内”也找不到它。

**怎么使用？** 用稳定的 SKU 词项定位商品，把[同版商品标题](#title-repair)和新价格的 DocValues、Point 和 StoredField 都构造到同一份新文档，调用 `updateDocument(term, document)`，刷新搜索视图后用一个搜索器完成排序、过滤与结果展示。同一次索引更新中核对这三种读法。只有字段确实仅供排序时，才考虑只更新 DocValues。

## 最小字段和刷新

| 字段 | 作用 |
| --- | --- |
| `sku`（StringField） | 保留 SKU 前导零，作为更新的精确键 |
| `title`（TextField，存储原文） | 按词搜索并展示商品名称 |
| `price_sort`（NumericDocValuesField） | 对结果按整数分排序 |
| `price_filter`（LongPoint） | 对价格做区间查询 |
| `price_display`（StoredField） | 从已命中文档读出同一价格 |

```java
new Product(sku, title, newPriceCents).replace(writer);
manager.maybeRefreshBlocking();
var searcher = manager.acquire();
try {
    // 使用该搜索器完成范围过滤、排序与 StoredField 读取。
} finally {
    manager.release(searcher);
}
```

示例保留第二个 500 分的 SKU 作为参照，对 700 分的 SKU 依次做只更新列、遗漏标题的替换、完整恢复、重放和改名涨价。批量更新不必每个 SKU 刷新一次，可以按可见性预算刷新。若多个写入者会重试或乱序，还需上游版本规则防止旧快照覆盖新值。不是用索引替代下单时的价格校验。

## 实际运行

准备 JDK 21 和 Maven Central 上的 `org.apache.lucene:lucene-core:9.12.3` JAR。本例在内存索引里运行，无需独立 Lucene 服务。

```sh
java -cp /path/to/lucene-core-9.12.3.jar labs/lucene-price-representation-update/Verify.java
```

| 阶段 | 排第一 | SKU 000042 排序/展示（分） | 300 分以内 |
| --- | --- | ---: | --- |
| 初始 | 000043（500） | 700 / 700 | 无 |
| 只更新 DocValues | 000042（200） | 200 / 700 | 无 |
| 只替换价格和 SKU（丢失标题） | 000042（200） | 200 / 200 | 仅 000042 |
| 用稳定词项完整替换 | 000042（200） | 200 / 200 | 仅 000042 |

同时检查两个商品文档都在且没有重复 SKU。本例验证 Lucene 9.12.3 单进程的近实时视图，无分片、持久化恢复、性能基准或 Elasticsearch/OpenSearch 的直接结论。

官方参考：[IndexWriter](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/index/IndexWriter.html)、[NumericDocValuesField](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/document/NumericDocValuesField.html) 和 [Apache Lucene 源码](https://github.com/apache/lucene)。

<a id="title-repair"></a>
## 筛价对了，搜索标题却找不到商品

`updateDocument` 会删除匹配的旧文档并添加新文档。旧文档里的标题不会自动继承。让调价和改名共用 [Product.replace](Verify.java)，从权威数据源取得同一版的 SKU、标题和价格。实际索引还有类目等字段时也要一起重建。只收到差量时先回源，失败则保留原文档并限次重试。若已经丢词，修复写入路径后按最新快照补写并刷新。

从仓库根运行以下命令，在临时目录下载官方 JAR。结束后只清理本次下载。

```sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -f "$tmp/core.jar" && rmdir "$tmp"' EXIT
  curl -fsSL https://repo.maven.apache.org/maven2/org/apache/lucene/lucene-core/9.12.3/lucene-core-9.12.3.jar -o "$tmp/core.jar"
  java -cp "$tmp/core.jar" labs/lucene-price-representation-update/Verify.java
)
```

2026-12-25，macOS 26.5 arm64、OpenJDK 25、Lucene 9.12.3，内存索引两次运行通过。JDK 25 有向量 API 提示。检查同一个搜索器中的排序、展示、词项和价格区间组合查询。

- `price fields only` 的排序和展示均为 200 分，但搜 charger 零条。输出的 title=null 表示该阶段预期无标题命中。
- `restored` 和 `replayed` 均只找到一件 300 分以内的 charger，SKU 为 000042，展示 200 分。
- `renamed` 改成 compact adapter、600 分。旧词 charger 零条，新词 adapter 一条，加上价格上限后零条。参照商品仍能按 cable 找到。

[场景与其他方案](../../docs/scenarios/product-title-search.md#price-document) · [写入语义](https://github.com/apache/lucene/blob/releases/lucene/9.12.3/lucene/core/src/java/org/apache/lucene/index/IndexWriter.java) · [官方更新示例](https://github.com/apache/lucene/blob/releases/lucene/9.12.3/lucene/demo/src/java/org/apache/lucene/demo/IndexFiles.java) · [搜索器管理](https://github.com/apache/lucene/blob/releases/lucene/9.12.3/lucene/core/src/java/org/apache/lucene/search/SearcherManager.java)
