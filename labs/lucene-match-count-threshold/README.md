# 商品搜索显示「至少 1001 件」，改价后怎么继续翻页？

**解决什么业务问题？** 用户按价格从低到高找商品。刚看过的 A 涨价后又出现在第二页，没看过的 C 降价后却消失了。即使前后都命中四件，总数也查不出这次重复和遗漏。

**建议怎么使用？** Java 服务已经用 Lucene，且用户希望看完首次搜索的结果时，短时保留当次搜索的读者。按价格和唯一 SKU 排序，每次多取一件判断能否继续。需要看到最新价格时重新搜索，结算前另查权威价格、库存和可售状态。

## 先区分总数与下一页

| 页面要回答的问题 | 应该读什么 | 代价或限制 |
| --- | --- | --- |
| 搜到多少件？ | 看 `totalHits.relation()`。仅 `EQUAL_TO` 显示确数，`GREATER_THAN_OR_EQUAL_TO` 显示「至少 X 件」 | 下限不代表最后一页，具体值随查询和索引变化 |
| 业务必须给精确数吗？ | 用同一 `IndexSearcher` 和同一查询（含过滤条件）调用 `count(query)` | 需要额外统计。精确数也不能让两次查询自动共享快照 |
| 还能继续看吗？ | 按同一排序取 `pageSize + 1` 件，只有多出一件才给续页游标 | 适合向后翻页。最后一页恰好装满也能停，不提供任意跳页 |

[Verify.java](Verify.java) 用 2400 件合成商品验证第一、二行。2026-12-08 在 Debian 13、JDK 21.0.13.1、Lucene 10.6.0 实测，搜 scanner 取 5 条得到下限 1001，同一读者精确计数 2205。shelf 精确命中 195。参见 [TopScoreDocCollector](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/TopScoreDocCollector.java)。下方分页使用另一份独立数据。

<a id="lucene-pages"></a>

## 在商品列表接口接入续页

[SearchPages.java](SearchPages.java) 的 `repricing` 同时跑错误和正确路径。价格以分为单位，标题用已规范化的单个词项 `scanner`，类目为 `tools`。故意先写 C 后写 B，两件都卖 200 分。

1. **写索引**　`put` 按全局唯一 SKU 替换整条文档。价格既存排序用的数值 DocValues，又存展示字段。SKU 保存原文，另按字节序排序。同一 SKU 只能有一份有效文档，所有价格使用相同币种与口径。
2. **首次请求**　用服务持有的 `SearcherManager` 创建一个 `Session`，取得一次搜索器。固定标题、类目、排序和页大小（1 至 100）。调用 `page(null)`，每页两件时查出 A、B、C，只展示 A 和 B。保存 **B 的完整 FieldDoc**，用 C 作游标会跳过 C。
3. **下一页**　调用同一会话的 `page(first.next())`。内部用 `searchAfter` 取得下一批，从同一读者取展示值。索引提交改价并刷新后，新会话看到新价格，旧会话按原顺序继续。只有 `hasNext()` 为真才继续，空游标作为输入会从头开始。
4. **重试和回收**　读取不推进共享位置。响应丢失可重放原游标，页面按请求替换，避免把两次响应都追加。单会话的读、过期检查和关闭串行。读失败时丢弃本次未完成的页，仍有效才重试。结束调用 `close()`，服务端还要定期调用 `expireIfDue()` 并移除过期会话，限制活跃数和保留时长，防止滞留旧索引段。

应用层只向客户端返回不透明句柄，在服务端绑定用户、权限、会话和游标。换搜索条件或排序要从头开始。权限变更、会话丢失、进程重启或已过期都应重新校验并明确要求重搜，不能把原游标交给最新读者。样例用内存对象表示句柄，未实现 HTTP、鉴权、跨节点续页或自动定时回收。

若必须立刻隐藏下架商品或刷新价格，放弃原快照并提示用户刷新。下单仍需另验当前状态。若目标是一次性导出 SQLite 中少量结果，见[冻结整批 ID 与标题](../../docs/scenarios/product-title-search.md#bounded-search-export)，可尽早释放读事务。

## 运行与核对

准备 JDK 21、sh、curl、`sha256sum` 或 `shasum`，在仓库根运行。[脚本](verify.sh)从 Maven Central 下载 Lucene 10.6.0 的 core 与 analysis-common，核对 SHA-256 后用 Java 源文件模式运行，退出清理临时副本。

```sh
sh labs/lucene-match-count-threshold/verify.sh
```

离线时将 `lucene-core-10.6.0.jar` 和 `lucene-analysis-common-10.6.0.jar` 放在同一目录，例如仓库外的 `../jars`，再运行 `LUCENE_JARS=../jars sh labs/lucene-match-count-threshold/verify.sh`。脚本只复制这两个文件。校验失败应换用正确版本再试。

**2026-12-22 实测**　macOS 26.5 arm64、Amazon Corretto 21.0.5、Lucene 10.6.0。联网下载和本地 JAR 两条路径均退出 0。核对以下输出，任一业务断言不符时进程失败。

```text
page=5; at least 1001 scanner hits; same reader count=2205
small shelf result relation=EQUAL_TO, count=195
mixed=[A@100, B@200] -> [D@400, A@500] duplicate=A missing=C
fresh=[C@50, B@200] -> [D@400, A@500]
pinned=[A@100, B@200] -> [C@200, D@400] hasNext=false retry=OK parallelRetries=2
cross-category=rejected expired=restart oldReaderRefs=0
abandoned=evicted releases=1
empty=0 tied=2205 pages=45 ordered=P10000..P12204
```

- `mixed` 故意把旧游标交给新读者。A 从 100 涨到 500，C 从 200 降到 50，二者跨过了原分页边界。其他数据或合并后的文档编号可能产生不同错误。
- `fresh` 从第一页重开。`pinned` 保持首次顺序和价格，第二页满两件就结束。两个线程各自重试同一游标，都得到 C 和 D。另一类目无法复用该游标。
- 用可控单调时钟推进到固定 60 秒期限，临界点前仍可读，到点拒绝并释放旧读者。访客不再请求时手动触发两次回收，只释放一次。实际接入可用 `System::nanoTime`，时限按资源预算确定。
- 另验空结果、只有一件和 2205 件同价商品。后者逆序写入，每页 49 件，逐项断言 45 页的货号及价格。真实单进程内存索引，禁用段合并以固定反例。未测生产数据、性能、分片、真实结算或搜索服务故障转移。

[场景选型](../../docs/scenarios/product-title-search.md#lucene-pages) · [IndexSearcher API](https://lucene.apache.org/core/10_6_0/core/org/apache/lucene/search/IndexSearcher.html) · [TotalHits](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/TotalHits.java) · [读者引用管理](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/ReferenceManager.java) · [官方分页测试](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/test/org/apache/lucene/search/TestSearchAfter.java)
