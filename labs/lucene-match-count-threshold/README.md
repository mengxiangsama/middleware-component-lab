# Lucene：商品列表的“至少命中”不能显示成精确总数

**解决什么问题：**商品搜索要很快返回前几条。Lucene 的普通 TopDocs 查询在命中很多时，可能只报告命中数下限。后台如果把下限直接当商品总数，会少算候选；翻页 UI 也不能据此判断最后一页。

**怎么使用：**先读 `totalHits.relation()`。等于 `EQUAL_TO` 才把 `value()` 当精确值；`GREATER_THAN_OR_EQUAL_TO` 显示“至少 X 条”。统计确实需要精确值时，用同一个 `IndexSearcher` 快照与同一 Query 执行 `count(query)`，不把不同快照的数字和结果拼在一起。

1. 准备 JDK 21 和 curl，仓库根运行 `sh labs/lucene-match-count-threshold/verify.sh`。脚本临时下载 Lucene 10.6.0。
2. 构建本机内存索引，共 2400 项。搜索 scanner 取前 5 条，`totalHits` 是下限（本例 1001）；同一 reader 准确数 2205。另一词 shelf 的关系为精确等于，195 条。
3. 需要“还有下一页”时用符合业务的翻页查询，不以命中数下限硬算页数。若精确统计不影响决策，可以不在每次搜索时另跑 count。

Debian 13 / JDK 21.0.13.1 / Lucene 10.6.0。真 Lucene 内存索引，合成标题和单一 reader；不复现 Elasticsearch 分片的配置、性能、生产数据或售罄状态。

[Lucene 10.6.0 IndexSearcher 源码与 API 注释](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/IndexSearcher.java) · [TopScoreDocCollector](https://github.com/apache/lucene/blob/releases/lucene/10.6.0/lucene/core/src/java/org/apache/lucene/search/TopScoreDocCollector.java)
