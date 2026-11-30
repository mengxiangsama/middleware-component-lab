# Apache Lucene + Java 库存索引刷新与提交

Java 商品服务把 SKU 和库存数写入本机索引。库存从 7 改成 3 后，新的商品查询需要尽快看到 3，正在处理的查询仍可以沿用已取得的搜索视图。应用通过 `SearcherManager` 发布新的搜索视图，通过 `IndexWriter.commit()` 创建后续目录读者可打开的提交点。

## 接入步骤

1. 在 Java 项目加入 `org.apache.lucene:lucene-core:9.12.3`。用 `FSDirectory` 打开索引目录，用 `IndexWriter` 写入索引。SKU 用 `StringField` 保存原样标识，库存数用 `StoredField` 保存并随命中结果读取。[Maven 依赖](pom.xml)
2. 以 `Term("sku", "SKU-42")` 更新同一个 SKU。调用 `IndexWriter.updateDocument(term, doc)`，让 Lucene 删除匹配该词项的旧文档并写入新文档。查询也使用相同词项，本例检查更新后仍只有一个 SKU 文档。
3. 用写入端创建 `SearcherManager`。每次查询先 `acquire()`，在 `finally` 中 `release()`。完成更新后执行 `maybeRefreshBlocking()`，让随后取得的搜索器看到新文档。已经取得的搜索器保持原视图。[SearcherManager](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/search/SearcherManager.html)
4. 按业务恢复要求定期显式 `commit()`。直接按索引目录打开的 `DirectoryReader` 从已提交索引读取。测试在提交前后分别打开新的目录读者，用来核对可重新打开的版本。[IndexWriter](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/index/IndexWriter.html) · [DirectoryReader](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/index/DirectoryReader.html)

## 运行与验证

准备 JDK 17+，在仓库根目录运行。Maven Wrapper 会下载固定版本依赖，[JUnit 示例](src/test/java/io/github/middlewarelab/lucene/InventoryRefreshTest.java)使用临时文件系统目录保存索引。

```sh
./mvnw -B -ntp -f labs/lucene-nrt-stock/pom.xml clean verify
```

| 阶段 | 同一个 SKU 的读取结果 |
| --- | --- |
| 初始提交 | 管理器上持有的旧搜索器读取库存 7。 |
| 写入库存 3，刷新后取得新搜索器 | 命中 1 条，库存为 3。仍持有的旧搜索器读取 7。 |
| 写入端提交前，按目录打开读者 | 读取上次已提交的库存 7。 |
| 显式提交后，重新按目录打开 | 命中 1 条，库存为 3。仍持有的旧搜索器读取 7。 |

2026-11-30 在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上使用 Lucene 9.12.3 实测通过。每个搜索视图都恰好命中一条 SKU 记录。

在实际查询中，用应用的刷新周期控制后续请求可见的时间，用独立的提交策略控制可重新打开的版本。实验覆盖本机文件系统上的单写入端和搜索视图刷新，提交后的进程崩溃恢复与故障磁盘需要另做测试。搜索服务层的快照分页可参考 [OpenSearch PIT](../opensearch-pit-pagination/README.md)。

## 官方资料

- [Apache Lucene 9.12.3 发行版](https://github.com/apache/lucene/releases/tag/releases%2Flucene%2F9.12.3) · [9.12.3 系统要求](https://lucene.apache.org/core/9_12_3/SYSTEM_REQUIREMENTS.html)
- [ReferenceManager 刷新与引用生命周期](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/search/ReferenceManager.html)
- [Lucene 9.12.3 核心 API](https://lucene.apache.org/core/9_12_3/core/index.html)
