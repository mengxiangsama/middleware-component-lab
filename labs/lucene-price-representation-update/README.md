# Lucene：商品已经排到最低价，为什么过滤和展示还是旧价？

**解决什么问题？** 同一价格如果分别存为排序列、范围搜索字段和展示字段，只更新其中一份会让列表互相矛盾。例如商品按 200 分排到第一，但商品卡展示 700 分，筛选“300 分以内”也找不到它。

**怎么使用？** 用稳定的 SKU 词项定位商品，把新价格的 DocValues、Point 和 StoredField 都构造到同一份新文档，调用 `updateDocument(term, document)`，刷新搜索视图后用一个搜索器完成排序、过滤与结果展示。同一次索引更新中核对这三种读法。只有字段确实仅供排序时，才考虑只更新 DocValues。

## 最小字段和刷新

| 字段 | 作用 |
| --- | --- |
| `sku`（StringField） | 保留 SKU 前导零，作为更新的精确键 |
| `price_sort`（NumericDocValuesField） | 对结果按整数分排序 |
| `price_filter`（LongPoint） | 对价格做区间查询 |
| `price_display`（StoredField） | 从已命中文档读出同一价格 |

```java
writer.updateDocument(new Term("sku", sku), product(sku, newPriceCents));
manager.maybeRefreshBlocking();
var searcher = manager.acquire();
try {
    // 使用该搜索器完成范围过滤、排序与 StoredField 读取。
} finally {
    manager.release(searcher);
}
```

示例保留第二个 500 分的 SKU 作为参照，对 700 分的 SKU 依次做只更新列的错误演示和完整文档替换。批量更新不必每个 SKU 刷新一次，可以按可见性预算刷新。若多个写入者会重试或乱序，还需上游版本规则防止旧快照覆盖新值。不是用索引替代下单时的价格校验。

## 实际运行

准备 JDK 21 和 Maven Central 上的 `org.apache.lucene:lucene-core:9.12.3` JAR。本例在内存索引里运行，无需独立 Lucene 服务。

```sh
java -cp /path/to/lucene-core-9.12.3.jar labs/lucene-price-representation-update/Verify.java
```

| 阶段 | 排第一 | SKU 000042 排序/展示（分） | 300 分以内 |
| --- | --- | ---: | --- |
| 初始 | 000043（500） | 700 / 700 | 无 |
| 只更新 DocValues | 000042（200） | 200 / 700 | 无 |
| 用稳定词项完整替换 | 000042（200） | 200 / 200 | 仅 000042 |

同时检查两个商品文档都在且没有重复 SKU。本例验证 Lucene 9.12.3 单进程的近实时视图，无分片、持久化恢复、性能基准或 Elasticsearch/OpenSearch 的直接结论。

官方参考：[IndexWriter](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/index/IndexWriter.html)、[NumericDocValuesField](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/document/NumericDocValuesField.html) 和 [Apache Lucene 源码](https://github.com/apache/lucene)。
