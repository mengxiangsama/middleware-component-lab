# Apache Lucene + Java 库存索引刷新与提交

Java 商品服务把 SKU 和库存数写入本机索引。库存从 7 改成 3 后，新的商品查询需要尽快看到 3，正在处理的查询仍可以沿用已取得的搜索视图。应用通过 `SearcherManager` 发布新的搜索视图，通过 `IndexWriter.commit()` 创建后续目录读者可打开的提交点。

库存消息可能乱序时，先在写入前做[下架版本检查](#delist)。刷新与提交本身不会判断哪条业务消息更新。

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

<a id="delist"></a>
## 下架商品还有库存，重开索引后怎样拦住旧上架消息？

适用于已有本机 Lucene 索引、同一 SKU 由单一消费者串行写入、权威来源为上下架和数量提供统一递增版本的场景。把 [apply](src/test/java/io/github/middlewarelab/lucene/StockVersionTest.java) 放在库存快照接收和索引写入之间。这里固定一个 SKU，每次读取已提交视图并单独提交，适合验证规则或低频更新。多线程并行读后再写会竞争，不能把此实现当作原子版本比较。

1. 初始数据从权威库构建。按 SKU 查版本时包含下架文档。缺记录返回 reload，暂停应用消息并从权威源补齐；多条命中停止处理。缺少可信基线时不能直接用旧消息建档。
2. 低版本丢弃，同版同内容视为重放，同版异值返回 conflict，调用方需隔离并核对权威数据。新版本用 [updateDocument](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/index/IndexWriter.html) 整份替换，保留版本、状态和数量。下架后不物理删除。提交成功再确认消息，I/O 异常停写，关闭未提交的写入器后重开核对并重放。
3. 顾客查询过滤 listed=true，下架即使还有 3 件也不可见。在架零库存是否展示另定，结算仍查权威库存。目录重开可见已提交值，已取得的旧搜索器仍需释放并重新获取，见上文刷新测试。

2026-12-29，macOS 26.5 arm64、OpenJDK 17.0.16、Maven 3.9.11、Lucene 9.12.3。依赖已缓存，在仓库根连续执行两次：

```sh
./mvnw -o -B -ntp -f labs/lucene-nrt-stock/pom.xml clean verify
```

初次下载依赖去掉 `-o`。空索引拒绝消息建档。权威版本 10 在架 7 件，下架版本 11 提交后关闭并重开文件索引，依次输入旧版本、重复下架、同版改状态和同版改数量。最后版本 12 正常重新上架。两次均通过原刷新和新增测试：

```text
reopen: stale replay conflict conflict; version=11 units=3 visible=0
relisted: version=12 units=5 visible=1
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
```

[官方写入测试](https://github.com/apache/lucene/blob/releases/lucene/9.12.3/lucene/core/src/test/org/apache/lucene/index/TestIndexWriter.java) · [库存展示选型](../../docs/scenarios/stock-display-out-of-order.md#lucene-stock)。仅测正常关闭重开，未联调源库、消息系统、冲突队列或异常断电恢复。
