# 检索、分析与缓存

这里记录检索、分析与缓存组件的常用接入和操作。接口、命令和行为以实际部署版本的官方文档为准。

[商品标题搜索与批量导入纠错](../scenarios/product-title-search.md)比较 SQLite 按词搜索、主表子串、Lucene 中文短语和 Meilisearch 筛选。新搜索正确但导出仍旧，查[列表游标保留的快照](../scenarios/product-title-search.md#fresh-export)。改名后搜旧词仍有结果，可先查[外部内容索引一致性](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)。主表也被旧批次改回时，查[来源版本与删除记录](../scenarios/product-title-search.md#source-revision)。已启用版本仍被改回时，查[旧导入入口和触发器](../scenarios/product-title-search.md#version-guards)。多家供应商各自编号时，先核实[商品供稿归属](../scenarios/product-title-search.md#supplier-authority)，再查[切换前后实际搜索结果](../../labs/sqlite-fts5-product-index/README.md#supplier-authority)。旧工具直接写回多源商品表时，见[离线核对和旧写入拦截](../scenarios/product-title-search.md#supplier-guards)。

[商品边改名边导出](../scenarios/product-title-search.md#bounded-search-export)时，小份结果先冻结 ID 和标题，再退出 SQLite 读事务写出。

## Elasticsearch

- 常见用途包括全文检索、相关性排序和聚合筛选。创建索引时给全文字段配置 `text` 与分词器，给精确匹配或聚合字段配置 `keyword`。
- 客户端配置集群地址及认证后，使用 `PUT /{index}/_doc/{id}` 按固定 ID 写入或替换文档，用 `_update` 局部更新，使用 `_bulk` 批量操作。搜索用 `_search` 与 `match`、过滤条件或聚合。深分页可使用 PIT 和 `search_after`，带回上一页最后一条的排序值，结束后关闭 PIT。
- 写入与搜索可见之间隔着 refresh。批量响应按条检查状态，区分可重试故障和映射错误。使用并发控制时要区分 Elasticsearch 的 `if_seq_no` / `if_primary_term` 与外部版本。
- 验证刷新前后能否搜索到新文档、批量写入部分失败、并发更新版本冲突，以及 PIT 分页期间并发写入对结果的影响。[Mapping](https://www.elastic.co/docs/manage-data/data-store/mapping) · [近实时搜索](https://www.elastic.co/docs/manage-data/data-store/near-real-time-search) · [Bulk API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-bulk) · [分页](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/paginate-search-results)

商品同步任务使用固定 SKU 写入，同批有部分失败时，根据 `items` 找出失败记录，修正后单独补写。运行 [Elasticsearch + Python 商品批量索引](../../labs/elasticsearch-bulk-retry/README.md)，核对两次搜索和已成功文档的版本。

### 重建商品索引后切换读写别名

商品搜索与同步服务共用稳定别名时，可以先建新 Mapping，复制并追平数据，然后在一个 `_aliases` 请求中移除旧指向并添加新版写索引。运行 [Elasticsearch 商品读写别名](../../labs/elasticsearch-index-alias/README.md)，核对新版 keyword 搜索、同别名继续写入以及直接查看旧索引的商品值。[Elasticsearch Alias API](https://www.elastic.co/docs/manage-data/data-store/aliases)

## Tantivy

Python 应用可以直接维护 Tantivy 商品索引，并在查询时给标题和描述设置权重。运行 [Tantivy 商品相关性](../../labs/tantivy-product-relevance/README.md)，用同一个关键词对照两类字段权重带来的排名变化及描述高亮片段。若要排除仅描述命中的商品，查[限定标题与刷新搜索器](../scenarios/product-title-search.md#title-scope)。[Tantivy Python](https://github.com/quickwit-oss/tantivy-py)

## Apache Lucene

[商品涨价后翻页重复、降价漏货](../scenarios/product-title-search.md#lucene-pages)时，固定 Lucene 读者和价格、SKU 排序，多查一件判断是否继续。运行[计数与续页对照](../../labs/lucene-match-count-threshold/README.md#lucene-pages)，区分命中下限与确数，核对改价前后货号和过期释放。若进程退出后仍要继续，见[同机恢复原结果](../scenarios/product-title-search.md#lucene-restart-pages)与[旧提交回收后的副本验证](../../labs/lucene-match-count-threshold/README.md#lucene-restart-pages)。

[多人共用旧价搜索副本](../scenarios/product-title-search.md#lucene-shared-expiry)时，区分会话截止、版本下线和实际释放磁盘。见[同机 JVM 竞争与清理重试](../../labs/lucene-match-count-threshold/README.md#lucene-shared-expiry)。

Apache Lucene 是 Java 搜索库。应用直接管理索引目录、写入和搜索视图，适合把查询嵌入同一个进程。SKU 用 `StringField` 保存完整标识，用同一个精确词项查询和替换文档。用 `SearcherManager` 管理搜索器引用与刷新，用 `commit()` 建立新的提交点。[SearcherManager](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/search/SearcherManager.html)

下架后收到旧库存消息先查[索引版本](../scenarios/stock-display-out-of-order.md#lucene-stock)。运行 [Lucene + Java 库存索引实验](../../labs/lucene-nrt-stock/README.md)，同时对照旧搜索器、刷新后的新搜索器和按目录打开的读者。需要检查搜索服务的导出快照时，可继续看 [OpenSearch PIT](#opensearch)。

### 同步商品价格的三种索引表示

同一价格若同时写入 DocValues、Point、StoredField，只更新排序列会造成筛选和展示不同步。运行 [Lucene 价格字段更新](../../labs/lucene-price-representation-update/README.md)，对照完整文档替换。[调价后搜不到标题](../scenarios/product-title-search.md#price-document)时还要查替换文档是否保留标题。


### 在搜索时展开商品同义短语

中文商品标题可用 SmartCN 按词索引，并确保查询端用兼容分词；SKU 则按完整字符串匹配。运行 [Lucene 中文标题和 SKU](../../labs/lucene-smartcn-catalog-title/README.md)，核对分析规则一致与误用时的命中差异。若老款或新款漏搜，按[商品快照重建并切换分词](../scenarios/product-title-search.md#analyzer-cutover)，回退规则仍保留最新目录的删除和改名。切换时进程退出，按[单机重启选版](../scenarios/product-title-search.md#restart-selection)核对已发布目录，见[替换指针前后的查询结果](../../labs/lucene-smartcn-catalog-title/README.md#restart-selection)。定时重建与人工重试可能同时写同一指针时，按[同机多个发布进程](../scenarios/product-title-search.md#local-publishers)核对同号冲突、持锁退出及重试。 若卡片已改名、抽查通过却仍搜到旧词，见[逐件核对词项与位置](../scenarios/product-title-search.md#postings-check)和[发布及重启实测](../../labs/lucene-smartcn-catalog-title/README.md#postings-check)。

中文商品同类目有多种叫法时，先看[查询别名与撤回](../scenarios/product-title-search.md#category-aliases)。[充电宝和移动电源对照](../../labs/lucene-query-synonyms/README.md#category-aliases)还验证了分词间隔、保护套误命中和同版冲突。

[商品与包装都有别名](../scenarios/product-title-search.md#product-package-aliases)时，仅对指定商品展开紧邻的包装词。[20 件商品实测](../../labs/lucene-query-synonyms/README.md#product-package-aliases)对比单组、成对展开及包装别名误伤同类其他商品，并核对撤回后的查询。

[只批准部分商品与包装组合](../scenarios/product-title-search.md#selected-aliases)时，按完整输入决定是否展开。[逐条验货号与换索引重验](../../labs/lucene-query-synonyms/README.md#selected-aliases)对比同样命中三件却有两件不同的结果，并复现误收保护套。

同类目的普通装和旅行装需要各自召回时，见[多组商品别名与局部撤回](../scenarios/product-title-search.md#grouped-aliases)。[Lucene 实测与输出](../../labs/lucene-query-synonyms/README.md#grouped-aliases)对比第二份清单覆盖第一份和合并后两边都搜出五件。

商品名称有多种常用写法时，索引保留原始词项和位置，查询分析器用 `SynonymGraphFilter` 产生两条等价路径。运行 [Lucene + Java 同义短语实验](../../labs/lucene-query-synonyms/README.md)，用同一索引检索 `USB C charger` 和 `type c charger`，核对两种标题都会命中，同时排除词之间夹有 `fast` 的第三个标题。[SynonymGraphFilter](https://lucene.apache.org/core/10_6_0/analysis/common/org/apache/lucene/analysis/synonym/SynonymGraphFilter.html)

## scikit-learn

用字符 TF-IDF 做中文商品近似匹配，可将不熟悉的标题和跨类目同名标题送人工。运行 [类目预览](../../labs/sklearn-catalog-category-review/README.md)，核对候选来源和两个不同类别的分差，避免把相似度当发布决策。

如需保存运营选中的类目，先核对预览时的商品与类目版本。参见 [商品类目预览与人工确认](../scenarios/catalog-category-approval.md)，包含 scikit-learn 候选联调 MySQL。

评估[标题推荐的阈值与人工复核量](../scenarios/catalog-category-approval.md#category-policy-holdout)时按商品族隔离校准和留出，门禁未通过不放行。标题只改大小写或全半角时，先查[三组样本是否重名](../scenarios/catalog-category-approval.md#title-leakage)。

## OpenSearch

- 用于全文检索和日志查询。客户应用连接集群后，先建索引和 mapping，写入样本文档，再经查询 API 验证分词、过滤和排序。用索引别名提供稳定查询入口。深分页可以使用 PIT 和 `search_after`。
- refresh 推进索引可见性。用同一个 `_aliases` 请求移除旧指向并添加新指向，可原子切换别名。别名切换只更新索引指向，重建期间的数据变更仍需要追平。别名关联多个索引时，写入需指定写索引。
- 验证 refresh 前后查询，确认切换期间写请求的目标索引。迁移时单独测试实际版本的客户端、映射、插件与查询兼容性。[刷新](https://docs.opensearch.org/latest/api-reference/index-apis/refresh/) · [索引别名](https://docs.opensearch.org/latest/im-plugin/index-alias/) · [分页](https://docs.opensearch.org/latest/search-plugins/searching-data/paginate/)

运行 [OpenSearch + Python PIT 分页](../../labs/opensearch-pit-pagination/README.md)。按时间和唯一订单号排序，在两页之间写入并刷新订单，对比快照和最新查询，然后关闭 PIT。Java 应用直接管理本机索引时，可运行 [Lucene 刷新与提交实验](../../labs/lucene-nrt-stock/README.md)。

## Meilisearch

- Meilisearch 提供文档全文搜索、结构化过滤和可选的查询排序。适合商品列表按名称搜索、按库存和类目筛选。权威源在 MySQL 时另见[索引任务失败与最新版本补扫](../scenarios/product-title-search.md#mysql-title-projection)。 [进度提交前后强停](../scenarios/product-title-search.md#mysql-title-worker-crash)区分需要补扫和无需发新任务。
- 商品应用按 SKU 写入 JSON 文档。为索引声明 `searchableAttributes`、`filterableAttributes` 和 `sortableAttributes`，并检查建索引、配置和文档写入的异步任务状态。查询端通过 `q`、`filter` 和 `sort` 组合搜索。 [搜索 API](https://www.meilisearch.com/docs/reference/api/search/search-with-post) · [任务状态](https://www.meilisearch.com/docs/reference/api/async-task-management/get-task)
- 运行 [商品搜索实验](../../labs/meilisearch-storefront/README.md)，核对配置与写入任务成功、缺货或非目标类目的商品被过滤，以及两个在售商品按请求的价格顺序返回。将一个商品更新为缺货，再检查同一查询返回的 SKU。 [容错命中时严格按价格排](../scenarios/product-title-search.md#strict-price-order)。

## Redis

[优惠券短期预留与原回执](../scenarios/coupon-claim-quota.md#redis-quota-single-write)：Lua 的后续命令报错不会撤回前一步。用[写前检查和单次多字段 HSET](../../labs/redis-coupon-single-write/README.md)避免错类型导致余量和回执只改了一半。[跨账户同号](../scenarios/coupon-claim-quota.md#redis-account)需核对回执归属。切代时[先冻结旧代额度](../scenarios/coupon-claim-quota.md#redis-freeze)再[逐笔核对发券和作废记录](../scenarios/coupon-claim-quota.md#redis-reconcile)。

[单 SKU Redis 限额与回执](../scenarios/checkout-stock-reservation.md#redis-quota-exec-errors)：处理 EXEC 部分成功，用单条 HSET 同写两项。

[活动展示缓存](../scenarios/coupon-claim-quota.md#promotion-cache-absttl)恢复时保留绝对毫秒截止，不让旧展示在截止后仍显示可领。[双 Redis 实测](../../labs/redis-promotion-cache-absttl/README.md)。

[奖励榜按资格取交集](../../labs/redis-award-eligibility-intersection/README.md)：Set 只过滤不加分，同版已封的空名单与缺键分别处理。人数没变也可能换人，确认席位前查[独立明细与 SQLite 唯一回执](../scenarios/leaderboard-award-cutoff.md#filtered-release)。需要继续发积分时查[名册封存、缓存重建和 PostgreSQL 逐人入账](../scenarios/leaderboard-award-cutoff.md#filtered-wallet)。

业务问题入口：[Redis 挂了要重新登录吗](../scenarios/login-session-availability.md)，区分暂时不可用、会话丢失、恢复与退出重试。连接仍在却收不到回复时，见[鉴权读取超时与会话查空](../scenarios/login-session-availability.md#read-timeout)。退出后若 Redis 从旧 RDB 恢复，见[只保留仍有效的登录](../scenarios/login-session-availability.md#stale-rdb)和[同机 SQLite 核对实测](../../labs/redis-session-outage/README.md#stale-rdb)。退出已经成功却在切主后重新生效时，先看[异步复制漏掉删除](../scenarios/login-session-availability.md#sentinel-failover)及[三哨兵与 HTTP 联调](../../labs/redis-session-outage/README.md#sentinel-failover)。

[三个哨兵只剩一个，登录还能用吗](../scenarios/login-session-availability.md#sentinel-quorum)区分故障判定和选举多数。[停主、恢复第二票与退出重试](../../labs/redis-session-outage/README.md#sentinel-quorum)同时核对客户端连接和两个设备的会话。

[登录活动滑动续期](../scenarios/login-session-availability.md#sliding-session)在同一 Redis 命令内校验并延长存在的会话，不迟到重建。

[单 SKU 临时配额与取消终态](../scenarios/checkout-stock-reservation.md#redis-quota-cancel-round)：退还原数量并保存终态，重复取消和跨轮旧请求不改余额；不代替订单库存。

[商品库存展示防乱序](../scenarios/stock-display-out-of-order.md)：MySQL 完整状态事件、Redis Lua 单键版本检查，未命中走主库；[热键到期后回源](../../labs/mysql-redis-stock-view/README.md#missed-delist)可处理漏掉下架消息的读侧恢复，区分展示和下单扣减。[JetStream 停机后补投下架](../../labs/mysql-redis-stock-view/README.md#jetstream-delist-recovery)另验热键和冷键都不被旧事件回建；[发布确认没到时复投](../../labs/mysql-redis-stock-view/README.md#jetstream-lost-puback)验证 Broker 去重窗口内外仍由 Redis 核对业务版本。[下架发布断线与撞号](../scenarios/stock-display-out-of-order.md#stock-publish-tcp)演示同号异内容先入缓存时如何升版纠正；[恢复旧 RDB 后的代号切换](../../labs/mysql-redis-stock-view/README.md#rdb-old-stock-recovery)验证持久化回退时不能只信旧键版本；[同库跨仓调拨](../../labs/mysql-redis-stock-view/README.md#warehouse-transfer)对照分仓消息和整版发布。

多仓库存哈希仍有合计却少了某仓数量时，参见[单字段过期、并发修复与回填重试](../scenarios/stock-display-out-of-order.md#warehouse-repair)。

[新增可售仓或撤销旧仓](../scenarios/stock-display-out-of-order.md#warehouse-roster-switch)时，从主库读整版，再按版号缓存总数。[旧版回收门禁](../scenarios/stock-display-out-of-order.md#warehouse-version-retention)阻止慢请求重新建旧缓存。

仓库的 Maven 依赖和 Compose 未固定 Redis 服务端或客户端版本。本节以 Redis Open Source 7.4.2 和同版本的 `redis-cli` 为例。大部分示例使用 Docker 镜像 `redis:7.4.2`，RDB、AOF、主从复制和键空间通知实验使用源码构建。 [Redis 7.4.2 官方发布记录](https://github.com/redis/redis/releases/tag/7.4.2)

| 功能 | 教程状态 | 用法 |
| --- | --- | --- |
| 字符串与计数 | 已有教程 | [用 `SET`、`GET` 和 `INCR` 累计页面访问次数](#字符串页面访问计数)。 |
| 哈希 | 已有教程 | [按 SKU 保存和更新购物车商品数量](#哈希购物车数量更新)。 |
| 列表 | 已有教程 | [按入队顺序领取任务、确认成功并手动重入队](#列表任务领取与确认)。 |
| 集合 | 已有教程 | [按用户 ID 去重、判断成员关系并查询名单交集](#集合成员与交集)。 |
| 有序集合 | 已有教程 | [更新积分并查询排行榜和个人名次](#有序集合积分排行) · [实测奖励分界同分](../../labs/redis-award-cutoff-ties/README.md)。 |
| Bitmap | 已有教程 | [记录每日签到并统计连续签到人数](#bitmap-每日签到与交集)。 |
| 地理空间索引 | 已有教程 | [按距离查找附近门店并更新门店坐标](#地理空间索引查询附近门店)。 |
| HyperLogLog | 已有教程 | [估算单日及跨日独立访客](#hyperloglog-独立访客估算)。 |
| 键过期 | 已有教程 | [为商品缓存设置 TTL 并在覆盖时保留过期时间](#键过期与缓存更新)。 |
| 内存淘汰 | 已有教程 | [对比写入被拒与带 TTL 的缓存键被淘汰](#缓存内存上限与键淘汰)。 |
| Streams 消费组确认与接管 | 已有教程 | [跟踪已投递消息并接管退出消费者留下的消息](#streams-消费组确认与接管)。 |
| Streams 历史读取与裁剪 | 已有教程 | [按 ID 分页读取历史并验证裁剪边界](#streams-历史读取与裁剪)。 |
| 发布订阅 | 已有教程 | [广播缓存失效通知并验证断线期间的消息不会重放](#发布订阅与缓存失效通知)。 |
| 键空间通知 | 已有教程 | [订阅商品缓存键过期通知，核对两种频道的消息内容](#键空间通知与缓存过期观察)。 |
| 事务与乐观锁 | 已有教程 | [检测并发库存变更并重试预留事务](#事务与乐观锁)。 |
| Lua 脚本 | 已有教程 | [原子检查并更新固定窗口限流计数](#lua-固定窗口限流)。 |
| Redis Functions | 已有教程 | [注册函数库并原子扣减单件库存](#redis-functions-单件库存扣减)。 |
| RDB 快照 | 已有教程 | [保存库存快照并验证重启后的恢复边界](#rdb-快照与重启恢复)。 |
| AOF 持久化 | 已有教程 | [记录库存写入并在启动时重放增量日志](#aof-写入日志与重启恢复)。 |
| AOF 确认门槛 | 已有教程 | [订单回执的主副 fsync 确认](../../labs/redis-receipt-aof-quorum/README.md)，区别副本已经读到与副本已落盘。 [同号重试和重启](../scenarios/order-receipt-durability.md) |
| 主从复制 | 已有教程 | [将库存读模型复制到只读副本](#主从复制与副本只读验证)。 |
| Sentinel 高可用 | 待补 | 监控非集群部署的主从节点，并在主节点故障时协调切换。 |
| Cluster 分片 | 待补 | 按哈希槽在多个主节点间分布键，由支持 Cluster 的客户端处理重定向。 |

[Redis 数据结构](https://redis.io/docs/latest/develop/data-types/) · [Redis 复制](https://redis.io/docs/latest/operate/oss_and_stack/management/replication/) · [键淘汰](https://redis.io/docs/latest/develop/reference/eviction/)

### 字符串页面访问计数

**适用场景**　多个应用实例为同一商品页面累计访问次数。每次计入一次访问时执行一条 `INCR`，Redis 原子完成读取、加一和写回，避免客户端分别执行 `GET` 和 `SET` 时覆盖其他连接的增量。同一请求重复执行会再次加一，需要按请求去重时应另行记录请求 ID。计数值须为十进制 64 位有符号整数。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 中的服务端与同版本的 `redis-cli`，容器不映射宿主机端口。若服务仍在启动，重试 `PING` 直至返回 `PONG`。

```bash
redis_counter_lab=$(docker run -d --rm --network none redis:7.4.2)
docker exec "$redis_counter_lab" redis-server --version
docker exec "$redis_counter_lab" redis-cli --version
docker exec "$redis_counter_lab" redis-cli PING
```

**验证方法**　每条 `redis-cli` 命令都打开一个独立连接。新页面的计数键不存在，首次 `INCR` 按初值 0 计算。已有历史计数的页面可在启用计数前用 `SET` 写入基数。普通 `SET` 会覆盖已有值，应避免在计数期间用它初始化同一个键。

```bash
docker exec "$redis_counter_lab" redis-cli INCR lab:views:sku42
docker exec "$redis_counter_lab" redis-cli INCR lab:views:sku42
docker exec "$redis_counter_lab" redis-cli GET lab:views:sku42
docker exec "$redis_counter_lab" redis-cli SET lab:views:sku43 10
docker exec "$redis_counter_lab" redis-cli INCR lab:views:sku43
docker exec "$redis_counter_lab" redis-cli GET lab:views:sku43
```

前两次自增依次返回 `1` 和 `2`，读取结果为 `2`。初始化历史计数返回 `OK`，再自增和读取均得到 `11`。

```bash
docker exec "$redis_counter_lab" redis-cli SET lab:views:invalid unknown
docker exec "$redis_counter_lab" redis-cli INCR lab:views:invalid
docker exec "$redis_counter_lab" redis-cli GET lab:views:invalid
docker exec "$redis_counter_lab" redis-cli SET lab:views:max 9223372036854775807
docker exec "$redis_counter_lab" redis-cli INCR lab:views:max
docker exec "$redis_counter_lab" redis-cli GET lab:views:max
docker stop "$redis_counter_lab"
```

两次 `SET` 均返回 `OK`。非整数字符串和整数溢出分别触发 `ERR value is not an integer or out of range` 和 `ERR increment or decrement would overflow`，随后的读取仍分别得到 `unknown` 和 `9223372036854775807`。停止实验容器后，Docker 通过 `--rm` 清理容器和匿名卷。

2026-11-23 在 macOS 26.5 arm64、Docker Engine 27.3.1 和 Bash 3.2.57 上运行了以上三段命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。新键两次自增返回 `1` 和 `2`，读取为 `2`。历史计数从 `10` 增至 `11`，读取为 `11`。两种边界输入均返回上述错误，随后读取的值与写入值一致。用 `docker container inspect` 和 `docker volume inspect` 确认实验容器与匿名卷已删除。

**官方文档**　以下三个命令自 Redis 1.0.0 起可用，示例仅使用 Redis 7.4.2 支持的基本语法。 [SET](https://redis.io/docs/latest/commands/set/) · [GET](https://redis.io/docs/latest/commands/get/) · [INCR](https://redis.io/docs/latest/commands/incr/)

### 列表任务领取与确认

**适用场景**　已有 Redis 的小型后台任务队列，例如生成缩略图。生产者按入队顺序追加任务，消费者领取时把任务移入处理中列表，成功后再确认。每条任务使用唯一 ID，同一任务的业务处理需要幂等。多个消费者可以按入队顺序领取，但完成顺序取决于各自的处理时间。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 镜像和镜像内同版本的 `redis-cli`，无需映射宿主机端口。若服务仍在启动，重试 `PING` 直至返回 `"PONG"`。

```bash
redis_list_lab=$(docker run -d --rm redis:7.4.2)
list_cli() {
  docker exec "$redis_list_lab" redis-cli --json "$@"
}
docker exec "$redis_list_lab" redis-server --version
docker exec "$redis_list_lab" redis-cli --version
list_cli PING
```

`RPUSH` 从待处理列表尾部入队，`BLMOVE LEFT RIGHT` 原子地从待处理列表头部取走一项并追加到处理中列表尾部。`BLMOVE` 的最后一个参数是等待秒数。成功处理后，用 `LREM` 的正数参数 `1` 从表头开始移除首个匹配的任务 ID。两个键使用共同的 `{thumbnails}` 哈希标签，以满足 Redis Cluster 对多键操作的同槽要求。

```bash
ready='lab:{thumbnails}:ready'
processing='lab:{thumbnails}:processing'
list_cli RPUSH "$ready" job-101 job-102
list_cli BLMOVE "$ready" "$processing" LEFT RIGHT 1
list_cli LRANGE "$processing" 0 -1
# 模拟 job-101 处理成功
list_cli LREM "$processing" 1 job-101
```

**验证方法**　在同一终端领取第二项，模拟消费者领取后退出，跳过确认。确认原消费者已经停止后，由操作者用 `LMOVE` 将本例唯一一项未确认任务移回待处理列表。再次领取并确认，最后检查空队列的等待超时和处理中列表。

```bash
list_cli BLMOVE "$ready" "$processing" LEFT RIGHT 1
list_cli LRANGE "$processing" 0 -1
list_cli LMOVE "$processing" "$ready" LEFT RIGHT
list_cli LRANGE "$ready" 0 -1
list_cli BLMOVE "$ready" "$processing" LEFT RIGHT 1
list_cli LREM "$processing" 1 job-102
list_cli BLMOVE "$ready" "$processing" LEFT RIGHT 1
list_cli LRANGE "$processing" 0 -1
```

| 操作 | 预期结果 |
| --- | --- |
| 入队并确认首项 | `RPUSH` 返回 `2`，首次领取返回 `"job-101"`，处理中列表返回 `["job-101"]`，确认返回 `1`。 |
| 中断后重入队 | 第二次领取返回 `"job-102"`，未确认时处理中列表仍有 `["job-102"]`。`LMOVE` 返回 `"job-102"`，待处理列表显示 `["job-102"]`。 |
| 重领、确认并检查队列 | 重领返回 `"job-102"`，确认返回 `1`。再领取等待约一秒后返回 `null`，处理中列表返回 `[]`。 |

列表不会自动记录领取时间或重投。多消费者自动恢复需要跟踪任务归属和超时，协调确认与回收，避免把仍在执行的任务移回队列。若需要按消费者追踪未确认消息并按空闲时间接管，可参考 [Streams 消费组确认与接管](#streams-消费组确认与接管)。

完成后停止容器，`--rm` 会自动清理容器和匿名卷。

```bash
docker stop "$redis_list_lab"
```

2026-11-23 在 macOS 26.5 arm64、Docker Engine 27.3.1 上运行上述命令。服务端与客户端均报告 7.4.2，`PING` 返回 `"PONG"`。依次领到 `job-101` 和 `job-102`，跳过第二项的确认后仍可在处理中列表查到它。手动移回、重新领取并确认后，空队列的 `BLMOVE` 返回 `null`，处理中列表返回 `[]`。停止后确认实验容器已自动删除。

**官方文档**　`LMOVE` 和 `BLMOVE` 自 Redis 6.2 提供。 [RPUSH](https://redis.io/docs/latest/commands/rpush/) · [LMOVE](https://redis.io/docs/latest/commands/lmove/) · [BLMOVE](https://redis.io/docs/latest/commands/blmove/) · [LREM](https://redis.io/docs/latest/commands/lrem/) · [LRANGE](https://redis.io/docs/latest/commands/lrange/) · [Redis 7.4.2 列表命令测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/type/list.tcl)

### 地理空间索引查询附近门店

**适用场景**　按用户坐标筛选一定半径内的自提门店，再按距离排序。门店有稳定 ID，坐标使用同一坐标系，业务接受基于球面距离的筛选。步行距离或预计到店时间还需要路线计算。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 镜像内的 Redis 服务端和同版本 `redis-cli`，无需映射宿主机端口。等 `PING` 返回 `"PONG"` 后继续，若服务仍在启动可稍后重试。

```bash
redis_geo_lab=$(docker run -d --rm redis:7.4.2)
redis_geo_cli() {
  docker exec "$redis_geo_lab" redis-cli --json "$@"
}
docker exec "$redis_geo_lab" redis-server --version
docker exec "$redis_geo_lab" redis-cli --version
redis_geo_cli PING
```

以经度、纬度、门店 ID 的顺序写入三条测试数据。用用户的经纬度作为圆心，查询 2 公里内的门店。`ASC` 按距离从近到远排序，`WITHDIST` 返回以公里为单位的距离。只取最近一项时用 `ASC COUNT 1`。如果加上 `ANY`，服务端可能提前结束搜索，结果可能漏掉更近的门店。

```bash
redis_geo_cli GEOADD stores:geo 121.480 31.230 store-a 121.490 31.230 store-b 121.550 31.230 store-c
redis_geo_cli GEOSEARCH stores:geo FROMLONLAT 121.475 31.230 BYRADIUS 2 km ASC WITHDIST
redis_geo_cli GEOSEARCH stores:geo FROMLONLAT 121.475 31.230 BYRADIUS 2 km ASC COUNT 1
```

模拟 `store-a` 搬迁。`XX` 只更新已有成员，`CH` 让返回值计入坐标发生变化的成员。用相同的圆心和半径再查一次。

```bash
redis_geo_cli GEOADD stores:geo XX CH 121.530 31.230 store-a
redis_geo_cli GEOSEARCH stores:geo FROMLONLAT 121.475 31.230 BYRADIUS 2 km ASC WITHDIST
```

**验证方法**　核对命令返回值、门店顺序和距离。

| 操作 | 预期结果 |
| --- | --- |
| 写入并查询半径内门店 | `GEOADD` 返回 `3`。查询依次返回 `store-a`（约 0.48 公里）、`store-b`（约 1.43 公里）。 |
| 只取最近一项 | 返回 `["store-a"]`。 |
| 搬迁后按原条件查询 | 更新返回 `1`，随后查询仅返回 `store-b`。 |

完成后停止容器，`--rm` 会自动删除实验容器和匿名卷。

```bash
docker stop "$redis_geo_lab"
```

2026-11-23 在 macOS 26.5 arm64、Docker Engine 27.3.1 上运行上述命令。服务端和客户端均报告 7.4.2，`PING` 返回 `"PONG"`。初次搜索返回 `[["store-a","0.4756"],["store-b","1.4267"]]`，限量查询返回 `["store-a"]`。更新返回 `1`，再次搜索仅返回 `[["store-b","1.4267"]]`。停止后确认容器已自动删除。

**官方文档**　`GEOADD` 自 Redis 3.2 提供，`NX`、`XX`、`CH` 自 6.2 提供，`GEOSEARCH` 自 6.2 提供。 [GEOADD](https://redis.io/docs/latest/commands/geoadd/) · [GEOSEARCH](https://redis.io/docs/latest/commands/geosearch/) · [Redis 7.4.2 地理空间命令测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/geo.tcl)

### Bitmap 每日签到与交集

**适用场景**　每天用一张位图记录用户是否签到，查询单个用户的签到状态、当日人数和连续两天都签到的人数。Redis 在字符串中保存位图。每个用户需要跨日使用同一个稳定、稠密的非负整数偏移。写入很大的偏移会分配中间字节，稀疏的大 ID 应先映射到稠密编号。整张位图的计数和交集需要扫描字节，数据量大时应评估命令耗时。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 内的 Redis 服务端和同版本 `redis-cli`，无需映射宿主机端口。若刚启动时连接失败，重试 `PING` 直至返回 `PONG`，再写入两天的签到数据。每次 `SETBIT` 返回写入前的位值，下面四次都应返回 `0`。

```bash
redis_bitmap_lab=$(docker run -d --rm redis:7.4.2)
docker exec "$redis_bitmap_lab" redis-server --version
docker exec "$redis_bitmap_lab" redis-cli --version

bitmap_cli() {
  docker exec "$redis_bitmap_lab" redis-cli --raw "$@"
}

bitmap_cli PING
day1='lab:{checkin}:2026-11-21'
day2='lab:{checkin}:2026-11-22'
both='lab:{checkin}:both'
bitmap_cli SETBIT "$day1" 2 1
bitmap_cli SETBIT "$day1" 7 1
bitmap_cli SETBIT "$day2" 2 1
bitmap_cli SETBIT "$day2" 9 1
```

**验证方法**　在同一终端继续执行。Redis Cluster 中，`BITOP` 的源键和目标键必须位于同一哈希槽，本例用共同的 `{checkin}` 哈希标签。交集写入独立的目标键，保留两个日期的原始记录。

```bash
bitmap_cli SETBIT "$day1" 2 1
bitmap_cli GETBIT "$day1" 2
bitmap_cli GETBIT "$day1" 9
bitmap_cli BITCOUNT "$day1"
bitmap_cli BITCOUNT "$day2"
bitmap_cli BITOP AND "$both" "$day1" "$day2"
bitmap_cli BITCOUNT "$both"
bitmap_cli GETBIT "$both" 2
bitmap_cli GETBIT "$both" 9
docker stop "$redis_bitmap_lab"
```

重复签到返回旧值 `1`。第一天的两个位查询依次返回 `1` 和 `0`，两天各有 2 人签到。第二天写入了偏移 9，长度为 2 字节。求交集时第一天的位图补零到相同长度，`BITOP AND` 返回结果的字节数 `2`。随后 `BITCOUNT` 返回人数 `1`，目标位图在偏移 2 和 9 的查询分别返回 `1` 和 `0`。停止容器后，`--rm` 会清理容器和匿名卷。

2026-11-22 在 macOS 26.5 arm64、Docker Engine 27.3.1 和 Bash 3.2.57 上执行了上述命令并逐项核对返回值。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。首次写入均返回 0，重复签到返回 1，两日人数均为 2。交集长 2 字节，计数为 1，仅偏移 2 对应的用户两天都签到了。执行 `docker container inspect "$redis_bitmap_lab"` 确认停止后容器已删除。

**官方文档**　[Redis Bitmap](https://redis.io/docs/latest/develop/data-types/strings/bitmaps/) · [SETBIT](https://redis.io/docs/latest/commands/setbit/) · [GETBIT](https://redis.io/docs/latest/commands/getbit/) · [BITCOUNT](https://redis.io/docs/latest/commands/bitcount/) · [BITOP](https://redis.io/docs/latest/commands/bitop/) · [Redis 7.4.2 位操作测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/bitops.tcl) · [Redis Cluster 哈希标签](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/#hash-tags)

### 集合成员与交集

**适用场景**　活动系统用用户 ID 记录报名名单和资格名单。Redis Set 保存无序、不重复的成员，适合需要判定单个用户是否报名，或找出同时报名且具备资格的用户。单次报名查询用 `SISMEMBER`，名单规模可控时用 `SINTER` 批量取交集。交集会返回全部匹配的成员，大名单需要评估计算和响应开销。在 Redis Cluster 上执行多键交集时，各键必须位于同一哈希槽，本例用相同的 `{spring-sale}` 哈希标签。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。启动独立的 Redis Open Source 7.4.2 容器，使用容器内同版本的 `redis-cli`，无需映射端口。若刚启动时连接失败，稍后重试 `PING`，直到返回 `PONG`。

```bash
redis_set_lab=$(docker run -d --rm redis:7.4.2)
docker exec "$redis_set_lab" redis-server --version
docker exec "$redis_set_lab" redis-cli --version

set_cli() {
  docker exec "$redis_set_lab" redis-cli --raw "$@"
}

set_cli PING
set_cli SADD 'lab:{spring-sale}:registered' u101 u102 u104
set_cli SADD 'lab:{spring-sale}:eligible' u102 u103 u104
```

两次 `SADD` 各返回 `3`，表示各新增三名用户。

**验证方法**　在同一终端依次运行下面的命令。对交集结果排序仅用于核对输出，因为 Redis Set 无固定返回顺序。最后停止容器，由 `--rm` 清理容器及其匿名卷。

```bash
set_cli SADD 'lab:{spring-sale}:registered' u102
set_cli SISMEMBER 'lab:{spring-sale}:registered' u102
set_cli SISMEMBER 'lab:{spring-sale}:registered' u103
set_cli SINTER 'lab:{spring-sale}:registered' 'lab:{spring-sale}:eligible' | LC_ALL=C sort
docker stop "$redis_set_lab"
```

重复报名返回 `0`，因为没有新增成员。两次成员查询依次返回 `1`、`0`，分别表示已报名和未报名。交集结果应逐行输出 `u102`、`u104`。

2026-11-21 在 macOS 26.5 arm64、Docker Engine 27.3.1 和 Bash 3.2.57 上运行了上述命令。服务端与客户端均报告 7.4.2，启动后 `PING` 返回 `PONG`。两份名单各新增 3 人，重复添加返回 `0`，成员查询返回 `1`、`0`，排序后的交集为 `u102`、`u104`。停止后通过 `docker container inspect "$redis_set_lab"` 确认容器已删除。

**官方文档**　[Redis Sets](https://redis.io/docs/latest/develop/data-types/sets/) · [SADD](https://redis.io/docs/latest/commands/sadd/) · [SISMEMBER](https://redis.io/docs/latest/commands/sismember/) · [SINTER](https://redis.io/docs/latest/commands/sinter/) · [Redis 7.4.2 集合测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/type/set.tcl) · [Redis Cluster 哈希标签](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/#hash-tags)

### Lua 固定窗口限流

**适用场景**　多个应用实例共享某个用户在同一 API 上的请求额度。窗口从首个请求开始，本例允许 10 秒内通过 2 次。脚本在 Redis 内一次完成读取、限额判断和更新，其他请求无法插入这些操作之间。窗口交界处可能短时间内通过两批请求，适合允许这种突发流量的接口。每个用户和接口组合使用独立的计数键，所有实例使用相同的限额和窗口，计数键由脚本独占。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 启动独立容器，服务端与 `redis-cli` 均为 7.4.2，无需映射宿主机端口。若刚启动时连接失败，稍后重试 `PING`，直到返回 `PONG`。

```bash
redis_rate_lab=$(docker run -d --rm redis:7.4.2)
docker exec "$redis_rate_lab" redis-server --version
docker exec "$redis_rate_lab" redis-cli --version
docker exec "$redis_rate_lab" redis-cli PING
```

`EVAL` 后的 `1` 表示传入一个键，脚本通过 `KEYS[1]` 访问该键。`ARGV[1]` 和 `ARGV[2]` 分别接收限额和窗口秒数，调用方传入已校验的正整数。首次调用用 `SET ... EX` 一次写入计数及其过期时间，窗口内的 `INCR` 保留原过期时间。返回 `1` 表示放行，`0` 表示拒绝。

```bash
rate_script=$(cat <<'LUA'
local key = KEYS[1]
local count = redis.call('GET', key)

if not count then
    redis.call('SET', key, '1', 'EX', ARGV[2])
    return 1
end
if tonumber(count) >= tonumber(ARGV[1]) then
    return 0
end
redis.call('INCR', key)
return 1
LUA
)
rate_key=lab:rate:checkout:user42

rate_request() {
  docker exec "$redis_rate_lab" redis-cli EVAL "$rate_script" 1 "$rate_key" 2 10
}
```

**验证方法**　在同一终端连续运行下面整段命令，避免在前三次调用之间因手工停顿跨过窗口。`EXPIRETIME` 返回绝对过期时间，可检查第二次放行和第三次拒绝是否延长了窗口。

```bash
rate_request
docker exec "$redis_rate_lab" redis-cli EXPIRETIME "$rate_key"
sleep 2
rate_request
rate_request
docker exec "$redis_rate_lab" redis-cli GET "$rate_key"
docker exec "$redis_rate_lab" redis-cli EXPIRETIME "$rate_key"
sleep 10
docker exec "$redis_rate_lab" redis-cli EXPIRETIME "$rate_key"
rate_request
docker exec "$redis_rate_lab" redis-cli GET "$rate_key"
docker stop "$redis_rate_lab"
```

前三次调用依次返回 `1`、`1`、`0`。两次读取的过期时间是同一个正整数，拒绝后的计数为 `2`。等待后，`EXPIRETIME` 返回 `-2`，表示键已过期。再调用一次返回 `1`，新窗口的计数为 `1`。`docker stop` 触发 `--rm` 清理容器和匿名卷。

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上用 Bash 运行了上述三段命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。前三次调用返回 `1`、`1`、`0`，两次过期时间均为 `1795171902`，计数为 `2`。等待后读到 `-2`，再调用返回 `1`，计数从 `1` 开始。停止后用 `docker container inspect "$redis_rate_lab"` 确认容器已删除。

**官方文档**　Lua 文档说明了脚本的原子执行，Redis 7.4.2 的仓库测试覆盖了 `KEYS` 和 `ARGV` 的传参及脚本内调用命令。 [Lua 脚本](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [EVAL](https://redis.io/docs/latest/commands/eval/) · [INCR 限流示例](https://redis.io/docs/latest/commands/incr/) · [SET](https://redis.io/docs/latest/commands/set/) · [EXPIRETIME](https://redis.io/docs/latest/commands/expiretime/) · [7.4.2 版脚本测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/scripting.tcl)

### Redis Functions 单件库存扣减

**适用场景**　多个应用实例需要共用一条扣减规则，每次为同一 SKU 扣减一件库存。把 Lua 函数随服务端部署，调用方只传函数名和库存键。Redis 原子执行库存检查与扣减，其他客户端无法在这两步之间修改库存。库存键应由业务初始化为非负整数字符串，并由同一库存模型管理。函数执行期间会阻塞其他命令，适合这种执行时间短的逻辑。请求超时后直接重试可能重复扣减，业务需要按订单或请求 ID 做幂等控制。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 的服务端和同版本 `redis-cli`。以 `--network none` 启动单节点实验，后续用 `docker exec` 从容器内连接。若服务仍在启动，稍后重试 `PING`，直到返回 `PONG`。

```bash
redis_function_lab=$(docker run -d --rm --network none redis:7.4.2)
docker exec "$redis_function_lab" redis-server --version
docker exec "$redis_function_lab" redis-cli --version
docker exec "$redis_function_lab" redis-cli PING
```

首行声明 Lua 引擎和库名，`redis.register_function` 注册可调用的函数名。`redis-cli -x` 从标准输入读取库源码，作为 `FUNCTION LOAD` 的最后一个参数。加载成功返回 `inventory_lab`。

```bash
docker exec -i "$redis_function_lab" redis-cli -x FUNCTION LOAD <<'LUA'
#!lua name=inventory_lab
redis.register_function('reserve_one', function(keys, args)
    local stock = redis.call('GET', keys[1])
    if not stock or tonumber(stock) <= 0 then
        return -1
    end
    return redis.call('DECR', keys[1])
end)
LUA
```

**验证方法**　先确认库里注册了 `reserve_one`，再把样例 SKU 的库存设为 2。每条 `redis-cli` 命令使用新的连接。`FCALL` 中的 `1` 声明传入一个键，函数用 `keys[1]` 读取它，本例没有额外参数。

```bash
docker exec "$redis_function_lab" redis-cli FUNCTION LIST LIBRARYNAME inventory_lab
docker exec "$redis_function_lab" redis-cli SET lab:stock:sku42 2
docker exec "$redis_function_lab" redis-cli FCALL reserve_one 1 lab:stock:sku42
docker exec "$redis_function_lab" redis-cli FCALL reserve_one 1 lab:stock:sku42
docker exec "$redis_function_lab" redis-cli FCALL reserve_one 1 lab:stock:sku42
docker exec "$redis_function_lab" redis-cli GET lab:stock:sku42
docker exec "$redis_function_lab" redis-cli FCALL reserve_one 1 lab:stock:missing
docker exec "$redis_function_lab" redis-cli EXISTS lab:stock:missing
docker stop "$redis_function_lab"
```

`FUNCTION LIST` 应列出库 `inventory_lab`、引擎 `LUA` 和函数 `reserve_one`。`SET` 返回 `OK`。前三次扣减依次返回 `1`、`0`、`-1`，其中 `0` 表示成功扣完最后一件，`-1` 表示无库存。读取 SKU 的余量为 `0`。缺失的库存键也返回 `-1`，随后 `EXISTS` 返回 `0`，表示调用未创建键。停止容器后，`--rm` 清理容器和匿名卷。

2026-11-23 在 macOS 26.5 arm64、Docker Engine 27.3.1 和 Bash 3.2.57 上运行了以上三段命令。服务端与客户端均报告 7.4.2，`PING` 返回 `PONG`。加载返回 `inventory_lab`，列表显示 `LUA` 和 `reserve_one`。扣减结果依次为 `1`、`0`、`-1`，余量为 `0`。缺失键返回 `-1`，`EXISTS` 返回 `0`。停止后用 `docker container inspect` 和 `docker volume inspect` 确认实验容器与匿名卷均已删除。

**官方文档**　`FUNCTION LOAD`、`FUNCTION LIST` 和 `FCALL` 自 Redis 7.0 起可用，7.4.2 版上游测试包含函数库加载和跨连接调用使用的 API。 [Redis Functions](https://redis.io/docs/latest/develop/programmability/functions-intro/) · [FUNCTION LOAD](https://redis.io/docs/latest/commands/function-load/) · [FUNCTION LIST](https://redis.io/docs/latest/commands/function-list/) · [FCALL](https://redis.io/docs/latest/commands/fcall/) · [Redis 7.4.2 函数测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/functions.tcl)

### 哈希购物车数量更新

**适用场景**　购物车条目较少，应用需要按 SKU 设置或增减数量，也需要一次读取整车。每个购物车用一个 Redis Hash，字段名是 SKU，字段值是数量。`HINCRBY` 在服务端原子增减单个字段，适合并发修改同一 SKU。它允许负数，也会在重复请求时重复累加。需要数量下限或请求幂等时，应用须在写入流程中另外处理这些约束。`HGETALL` 的开销随字段数线性增长，适合这里的小购物车。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。用 `redis:7.4.2` 启动独立容器，服务端与 `redis-cli` 均为 7.4.2，无需映射宿主机端口。若刚启动时连接失败，稍后重试 `PING`，直到返回 `PONG`。

```bash
redis_cart_lab=$(docker run -d --rm redis:7.4.2)
docker exec "$redis_cart_lab" redis-server --version
docker exec "$redis_cart_lab" redis-cli --version
docker exec "$redis_cart_lab" redis-cli PING
```

初始化两个 SKU，将键盘数量覆盖为 3，再移出一件。给尚未出现的集线器增加 1 件，最后读取整车。

```bash
docker exec "$redis_cart_lab" redis-cli HSET lab:cart:42 sku:keyboard 2 sku:mouse 1
docker exec "$redis_cart_lab" redis-cli HSET lab:cart:42 sku:keyboard 3
docker exec "$redis_cart_lab" redis-cli HINCRBY lab:cart:42 sku:keyboard -1
docker exec "$redis_cart_lab" redis-cli HINCRBY lab:cart:42 sku:hub 1
docker exec "$redis_cart_lab" redis-cli HGETALL lab:cart:42
```

**验证方法**　按执行顺序核对结果。`HGETALL` 按字段与值配对检查，字段顺序可以不同。

| 操作 | 预期结果 |
| --- | --- |
| 初始化两个 SKU | `HSET` 返回 `2`，表示新增两个字段。 |
| 覆盖键盘数量 | `HSET` 返回 `0`，表示没有新增字段。 |
| 键盘减 1 | `HINCRBY` 返回更新后的数量 `2`。 |
| 添加集线器 | 缺失字段从 `0` 起算，`HINCRBY` 返回 `1`。 |
| 读取整车 | `sku:keyboard` 为 `2`，`sku:mouse` 和 `sku:hub` 均为 `1`。 |

验证后停止容器，`--rm` 会自动删除容器和匿名卷。

```bash
docker stop "$redis_cart_lab"
```

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上用 Bash 运行了上述命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。两次 `HSET` 分别返回 `2` 和 `0`，两次 `HINCRBY` 分别返回 `2` 和 `1`。`HGETALL` 返回键盘 2 件、鼠标 1 件、集线器 1 件。停止后用 `docker container inspect "$redis_cart_lab"` 确认容器已删除。

**官方文档**　`HINCRBY` 支持有符号 64 位整数，7.4.2 标签下的官方测试覆盖 `HSET` 新增与覆盖、`HINCRBY` 增减和 `HGETALL` 读取。 [Redis Hash](https://redis.io/docs/latest/develop/data-types/hashes/) · [HSET](https://redis.io/docs/latest/commands/hset/) · [HINCRBY](https://redis.io/docs/latest/commands/hincrby/) · [HGETALL](https://redis.io/docs/latest/commands/hgetall/) · [7.4.2 版哈希测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/type/hash.tcl)

### 修改限时购物车条目时保留字段期限

活动条目有独立 TTL 时，Redis 8 的 `HSETEX FXX KEEPTTL` 可保留期限并拒绝重建到期字段。运行 [Redis Hash 字段过期](../../labs/redis-cart-field-expiry/README.md)，对照普通 HSET、数值增减与原绝对期限。


### 同 SKU 新预留拒绝旧请求

旧页面移除商品时看[按预留编号和版本删除](../scenarios/cart-hold-quantity.md#remove-hold)。字段存在和期限没变，不能证明还是同一次预留。运行 [Redis 预留身份校验](../../labs/redis-cart-hold-identity/README.md)，用真实 7.4.2 对照迟到请求、当前数量和截止时间。 [改量版本类型和上限](../scenarios/cart-hold-quantity.md#revision-limit)覆盖独立键与 Hash 的到顶处理。断线时查[改量结果未知](../scenarios/cart-hold-quantity.md#watch-unknown)。

[限时购物车改数量](../scenarios/cart-hold-quantity.md)进一步区分两台设备编辑同一预留的情况。[同一预留并发修改](../../labs/redis-cart-hold-identity/README.md#edit-revision)对照只比 ID 与同时比较版本，核对重试、原截止和过期后重加。实际占库存时看[改量回执与展示修复](../scenarios/cart-hold-quantity.md#stock-receipt)，只把 Redis 当展示层，字段过期后由库存服务核对归还。 [不同 SKU 的 WATCH 冲突](../../labs/redis-cart-hold-identity/README.md#watch-scope)区分 Hash 字段与独立键。

### HyperLogLog 独立访客估算

若看板要显示未登录次数和精确的区间登录人数，见 [MySQL 首页访问统计](../scenarios/visit-pv-uv.md)；本节 HLL 只给稳定 ID 的人数近似值。

**适用场景**　活动看板需要统计每日和跨日独立访客，允许结果有统计误差。每天使用一个键，用同一种稳定的访客 ID 上报，跨日汇总时取并集。Redis HyperLogLog 每个键的结构最多约 12 KB，标准误差为 0.81%，实际误差会波动。需要保留成员名单或得到精确人数时，使用 Set 或从原始事件去重。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。启动独立的 `redis:7.4.2` 容器，无需映射端口。确认服务端和 `redis-cli` 均为 7.4.2，等 `PING` 返回 `PONG` 后继续。

```bash
redis_uv_lab=$(docker run -d --rm redis:7.4.2)
docker exec "$redis_uv_lab" redis-server --version
docker exec "$redis_uv_lab" redis-cli --version
docker exec "$redis_uv_lab" redis-cli PING
```

第一天记录 alice、bob 和 carol，随后重放同一批访客。第二天记录 bob、carol 和 dave。用 `PFCOUNT` 分别查询单日和跨日访客，再用 `PFMERGE` 把两天的并集保存到新键。

```bash
docker exec "$redis_uv_lab" redis-cli PFADD lab:uv:day1 alice bob carol
docker exec "$redis_uv_lab" redis-cli PFADD lab:uv:day1 alice bob carol
docker exec "$redis_uv_lab" redis-cli PFADD lab:uv:day2 bob carol dave
docker exec "$redis_uv_lab" redis-cli PFCOUNT lab:uv:day1
docker exec "$redis_uv_lab" redis-cli PFCOUNT lab:uv:day2
docker exec "$redis_uv_lab" redis-cli PFCOUNT lab:uv:day1 lab:uv:day2
docker exec "$redis_uv_lab" redis-cli PFMERGE lab:uv:total lab:uv:day1 lab:uv:day2
docker exec "$redis_uv_lab" redis-cli PFCOUNT lab:uv:total
```

**验证方法**　按顺序核对这组固定输入的结果。跨日并集只计一次同时出现在两天的 bob 和 carol。

| 操作 | 预期结果 |
| --- | --- |
| 第一天写入、重放，第二天写入 | 依次返回 `1`、`0`、`1`。`PFADD` 的返回值表示内部状态是否改变。 |
| 分别查询两个单日键 | 均返回 `3`。 |
| 同时查询两个单日键 | 返回 `4`。 |
| 合并并查询汇总键 | 依次返回 `OK`、`4`。 |

验证后停止容器，`--rm` 会自动删除容器和匿名卷。

```bash
docker stop "$redis_uv_lab"
```

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上用 Bash 运行了上述全部命令。服务端与客户端均报告 7.4.2，`PING` 返回 `PONG`。重复写入返回 0，每天均估算出 3 位访客，两种跨日查询均得到 4。停止后用 `docker container inspect "$redis_uv_lab"` 确认容器已删除。

**官方文档**　以下三个命令从 Redis 2.8.9 起可用。7.4.2 标签下的官方测试覆盖重复写入、基数估算和合并。 [HyperLogLog](https://redis.io/docs/latest/develop/data-types/probabilistic/hyperloglogs/) · [PFADD](https://redis.io/docs/latest/commands/pfadd/) · [PFCOUNT](https://redis.io/docs/latest/commands/pfcount/) · [PFMERGE](https://redis.io/docs/latest/commands/pfmerge/) · [7.4.2 版 HyperLogLog 测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/hyperloglog.tcl)

### 有序集合积分排行

[分数和名单一起回档](../scenarios/leaderboard-award-cutoff.md#award-archive)时需比对独立原件。[审批和资格同时漏人](../scenarios/leaderboard-award-cutoff.md#recheck-ties)时按封榜分数重算。结算奖励时如果同分并列或按数值 ID 决定席位，不能直接把 Redis 的元素序号当业务名次。见 [实测分界](../../labs/redis-award-cutoff-ties/README.md)。要核对名额上限、重复确认和删榜后查回执，见[排行榜奖励场景](../scenarios/leaderboard-award-cutoff.md)。若审批后缓存丢失，可[按封榜记录重建](../scenarios/leaderboard-award-cutoff.md#durable-closure)。已发布的资格可接[独立的 PostgreSQL 奖励积分账](../scenarios/leaderboard-award-cutoff.md#points-wallet)。 [两期审批号串用](../scenarios/leaderboard-award-cutoff.md#history-guard)要先核对结榜库，重建缓存无法修复审批。同分先达者优先时，见[按计分流水定席和断点补发](../scenarios/leaderboard-award-cutoff.md#first-to-score)。 [跨页并列与预算检查](../scenarios/leaderboard-award-cutoff.md#paged-cutoff)。 [分页名单持久审批](../scenarios/leaderboard-award-cutoff.md#paged-approval)。 删榜后可从独立审批[恢复整批资格](../scenarios/leaderboard-award-cutoff.md#paged-publication)。 同库发分见[整批入账](../scenarios/leaderboard-award-cutoff.md#paged-points)。

**适用场景**　活动积分榜需要按分数取前几名，也需要按用户查询名次。用用户 ID 作为有序集合的成员，积分作为分值。重复提交同一加分事件会重复累加，应用应按事件 ID 去重。如果业务规定同分时按达成时间排序，需要另外设计排序规则。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。用 `redis:7.4.2` 镜像内同版本的服务端和 `redis-cli`，容器无需映射端口。启动后确认两者均为 7.4.2，并等待 `PING` 返回 `PONG`。

```bash
redis_rank_lab=$(docker run -d --rm redis:7.4.2)
docker exec "$redis_rank_lab" redis-server --version
docker exec "$redis_rank_lab" redis-cli --version
docker exec "$redis_rank_lab" redis-cli PING
```

用 `ZADD` 写入三个成员的初始积分。用 `ZRANGE ... REV WITHSCORES` 查前两名，区间的下标从 0 开始，且包含结束位置。积分相同时，`REV` 按成员字符串的逆字典序返回。随后用 `ZINCRBY` 给 alice 加 15 分，再查榜单和个人名次。

```bash
docker exec "$redis_rank_lab" redis-cli --json ZADD lab:leaderboard 90 alice 100 bob 100 carol
docker exec "$redis_rank_lab" redis-cli --json ZRANGE lab:leaderboard 0 1 REV WITHSCORES
docker exec "$redis_rank_lab" redis-cli --json ZINCRBY lab:leaderboard 15 alice
docker exec "$redis_rank_lab" redis-cli --json ZRANGE lab:leaderboard 0 1 REV WITHSCORES
docker exec "$redis_rank_lab" redis-cli --json ZREVRANK lab:leaderboard alice
docker exec "$redis_rank_lab" redis-cli --json ZREVRANK lab:leaderboard dave
```

**验证方法**　按顺序核对下表。将 `ZREVRANK` 返回的下标加 1 即可得到面向用户展示的名次，缺少成员时按未上榜处理。

| 操作 | 预期结果 |
| --- | --- |
| 初始化 | `3`，表示新增三个成员 |
| 查询前两名 | `[["carol",100],["bob",100]]` |
| alice 加分 | `105`，表示更新后的积分 |
| 再查前两名 | `[["alice",105],["carol",100]]` |
| 查询 alice 和 dave 的名次 | 分别返回 `0` 和 `null` |

验证结束后停止容器，`--rm` 会自动清理容器和匿名卷。

```bash
docker stop "$redis_rank_lab"
```

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上用 Bash 运行上述命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。初次查询中同为 100 分的 carol 排在 bob 前面。alice 加分后以 105 分升至榜首，个人名次查询返回下标 0，dave 返回 `null`。停止后确认容器已自动删除。

**官方文档**　[有序集合](https://redis.io/docs/latest/develop/data-types/sorted-sets/) · [ZADD](https://redis.io/docs/latest/commands/zadd/) · [ZINCRBY](https://redis.io/docs/latest/commands/zincrby/) · [ZRANGE](https://redis.io/docs/latest/commands/zrange/) · [ZREVRANK](https://redis.io/docs/latest/commands/zrevrank/)。这些命令均适用于 7.4.2，其中 `ZRANGE` 的 `REV` 选项从 6.2 起可用。

### 键过期与缓存更新

**适用场景**　商品详情以数据库为准，Redis 缓存允许短期陈旧。首次写缓存时设置 TTL，读到缺失时由应用查数据库并回填。如果更新缓存值时仍须沿用原来的失效时间，用 `SET ... XX KEEPTTL` 更新已有键。若键在更新前已过期，`XX` 会阻止这次写入重新建键。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。使用 `redis:7.4.2` 镜像内的 Redis 服务端和 `redis-cli`，容器不映射宿主机端口。确认两者版本均为 7.4.2，且 `PING` 返回 `"PONG"` 后继续。若刚启动时连接失败，稍后重试 `PING`。

```bash
redis_ttl_lab=$(docker run -d --rm redis:7.4.2)
redis_ttl_cli() {
  docker exec "$redis_ttl_lab" redis-cli --json "$@"
}
docker exec "$redis_ttl_lab" redis-server --version
docker exec "$redis_ttl_lab" redis-cli --version
redis_ttl_cli PING
```

把下面整段复制到同一终端运行。先观察普通 `SET` 覆盖带 TTL 的键时如何清除过期时间。再重新为缓存设定 TTL，更新值时保留原过期时间。最后用 `EXPIRE` 缩短等待时间，验证缓存缺失和条件更新。

```bash
redis_ttl_cli SET cache:product:1001 v1 EX 60
redis_ttl_cli TTL cache:product:1001
redis_ttl_cli SET cache:product:1001 v2
redis_ttl_cli TTL cache:product:1001

redis_ttl_cli SET cache:product:1001 v1 EX 60
redis_ttl_cli SET cache:product:1001 v2 XX KEEPTTL
redis_ttl_cli GET cache:product:1001
redis_ttl_cli TTL cache:product:1001

redis_ttl_cli EXPIRE cache:product:1001 2
sleep 3
redis_ttl_cli GET cache:product:1001
redis_ttl_cli SET cache:product:1001 v3 XX KEEPTTL
redis_ttl_cli TTL cache:product:1001
```

**验证方法**　按下表核对返回值。正数 TTL 会随命令执行时间变化。

| 操作 | 预期结果 |
| --- | --- |
| 写入并设置 TTL，随后普通覆盖 | 两次 `SET` 均返回 `"OK"`，两次 `TTL` 分别返回不超过 60 的正数和 `-1`。 |
| 重新设置 TTL 后更新已有键 | 两次 `SET` 均返回 `"OK"`，`GET` 返回 `"v2"`，`TTL` 仍为不超过 60 的正数。 |
| 缩短 TTL 后等待过期 | `EXPIRE` 返回 `1`。等待后 `GET` 和条件 `SET` 均返回 `null`，`TTL` 返回 `-2`，表示键不存在。 |

验证完毕后用 `docker stop "$redis_ttl_lab"` 停止实验容器。启动时的 `--rm` 会删除容器和匿名卷。

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上用 Bash 执行上述命令。服务端和客户端均报告 7.4.2，`PING` 返回 `"PONG"`。三次 `TTL` 查询依次返回 60、-1 和 60，保留 TTL 的更新后读到 `"v2"`。缩短 TTL 后等待 3 秒，读取和条件更新均返回 `null`，TTL 返回 -2。停止后确认容器已自动删除。

**官方文档**　`SET` 文档列出 `EX`、`XX` 和 `KEEPTTL` 的语法，其中 `KEEPTTL` 自 6.0.0 起可用。7.4.2 版过期测试包含 TTL 和过期行为的断言。 [SET](https://redis.io/docs/latest/commands/set/) · [TTL](https://redis.io/docs/latest/commands/ttl/) · [EXPIRE](https://redis.io/docs/latest/commands/expire/) · [GET](https://redis.io/docs/latest/commands/get/) · [7.4.2 版过期测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/expire.tcl)

### 缓存内存上限与键淘汰

**适用场景**　商品详情可以从源库重建，缓存达到内存上限时可以腾出空间继续写入。对缓存键都设置 TTL 时，可用 `volatile-lru` 从带 TTL 的键中近似按最近最少使用淘汰。无 TTL 的键不参与这种淘汰。如果没有可淘汰的键，仍可能拒绝写入。需要保留现有键并让应用处理写入失败时，可以选择 `noeviction`。`maxmemory` 是 Redis 的淘汰阈值，给容器或主机分配内存时还要为 Redis 的其他开销留出余量。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。用 `redis:7.4.2` 启动独立容器，使用镜像内同版本的服务端和 `redis-cli`。重试 `PING` 直到返回 `PONG`。本例需要执行 `CONFIG SET` 的权限，配置即时生效，仅用于这个实验实例。

```bash
redis_eviction_lab=$(docker run -d --rm --network none redis:7.4.2)
redis_eviction_cli() { docker exec "$redis_eviction_lab" redis-cli "$@"; }
docker exec "$redis_eviction_lab" redis-server --version
redis_eviction_cli --version
redis_eviction_cli PING
```

**验证方法**　先写入无 TTL 的店铺标记以及带一小时 TTL 的商品缓存。用 `SETRANGE` 把商品缓存扩到 4 MiB，返回的新长度为 `4194304`。随后将上限降到 3 MiB，以便在同一份数据上对比两种策略。

```bash
redis_eviction_cli SET lab:shop:region east
redis_eviction_cli SET lab:cache:sku42 x EX 3600
redis_eviction_cli SETRANGE lab:cache:sku42 4194303 x
redis_eviction_cli CONFIG SET maxmemory-policy noeviction maxmemory 3145728
redis_eviction_cli SET lab:cache:sku43 fresh EX 3600
redis_eviction_cli TTL lab:cache:sku42
redis_eviction_cli TTL lab:cache:sku43
redis_eviction_cli INFO stats | grep -E '^(evicted_keys|expired_keys):'
```

`noeviction` 下写入返回 `OOM`。旧缓存的 TTL 为正数，新缓存的 TTL 查询返回 `-2`，表示键不存在。淘汰和过期计数均为 `0`。

```bash
redis_eviction_cli CONFIG SET maxmemory-policy volatile-lru
redis_eviction_cli SET lab:cache:sku43 fresh EX 3600
redis_eviction_cli TTL lab:cache:sku42
redis_eviction_cli GET lab:cache:sku43
redis_eviction_cli GET lab:shop:region
redis_eviction_cli INFO stats | grep -E '^(evicted_keys|expired_keys):'
docker stop "$redis_eviction_lab"
```

切换策略后写入返回 `OK`，旧缓存是唯一带 TTL 的淘汰候选，它的 TTL 查询现在返回 `-2`。新缓存值为 `fresh`，无 TTL 的店铺标记仍为 `east`。`evicted_keys` 增至 `1`，`expired_keys` 仍为 `0`，说明旧键因内存压力被移除。停止容器后 Docker 会自动清理容器和匿名卷。

2026-11-23 在 macOS 26.5 arm64、Docker Engine 27.3.1 和 Bash 3.2.57 上执行了以上三段命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。第一次写入得到 `OOM`，旧缓存 TTL 为 `3600`，新缓存键不存在，淘汰和过期计数均为 `0`。切换策略后写入成功，旧缓存的 TTL 查询为 `-2`，新缓存和店铺标记分别读到 `fresh` 和 `east`，淘汰计数为 `1`，过期计数为 `0`。用 `docker container inspect` 和 `docker volume inspect` 确认实验容器和匿名卷均已清理。

**官方文档**　策略以 [Redis 7.4.2 配置文件](https://raw.githubusercontent.com/redis/redis/7.4.2/redis.conf)为准，选键和监测方式见[键淘汰](https://redis.io/docs/latest/develop/reference/eviction/)。示例中的命令参数见 [SET](https://redis.io/docs/latest/commands/set/)、[SETRANGE](https://redis.io/docs/latest/commands/setrange/)、[CONFIG SET](https://redis.io/docs/latest/commands/config-set/)、[TTL](https://redis.io/docs/latest/commands/ttl/) 和 [INFO](https://redis.io/docs/latest/commands/info/)。

### Streams 消费组确认与接管

**适用场景**　多个发货 worker 共用一个消费组。某个 worker 领取订单后退出，其他 worker 需要重新处理这条已投递但未确认的事件。前提是事件仍保留在 Stream 中，且业务允许重投。用稳定的业务事件 ID 做幂等，业务写入成功后再确认。生产环境的接管阈值应覆盖正常处理耗时，因为接管时原 worker 仍可能在处理。

**接入步骤**　需要 Docker 和可运行 Bash 或 Zsh 的终端。启动一个不映射宿主机端口的独立容器，使用容器内的客户端。等待 `PING` 返回 `PONG` 后执行后续步骤。

```bash
redis_lab=$(docker run -d --rm redis:7.4.2)
redis_lab_cli() {
  docker exec "$redis_lab" redis-cli --json "$@"
}
docker exec "$redis_lab" redis-server --version
docker exec "$redis_lab" redis-cli --version
redis_lab_cli PING
```

先以 `0-0` 建组，让消费组从流的开头读取。`MKSTREAM` 会在键不存在时创建空 Stream。worker-a 用 `>` 读取尚未投递给该组的消息，省略 ACK 以模拟退出。worker-b 先读取新消息，再用 `XAUTOCLAIM` 接管待确认消息。`1000` 是最短空闲毫秒数，`0-0` 是扫描起点。

```bash
redis_lab_cli XGROUP CREATE orders shipping 0-0 MKSTREAM
order_event_id=$(docker exec "$redis_lab" redis-cli --raw XADD orders '*' orderId 1001)
redis_lab_cli XREADGROUP GROUP shipping worker-a COUNT 1 STREAMS orders '>'
redis_lab_cli XPENDING orders shipping - + 10
redis_lab_cli XREADGROUP GROUP shipping worker-b COUNT 1 STREAMS orders '>'

sleep 2
redis_lab_cli XAUTOCLAIM orders shipping worker-b 1000 0-0 COUNT 10
redis_lab_cli XPENDING orders shipping - + 10
redis_lab_cli XACK orders shipping "$order_event_id"
redis_lab_cli XPENDING orders shipping
redis_lab_cli XRANGE orders "$order_event_id" "$order_event_id"
```

**验证方法**　按顺序核对输出，同一条消息的 ID 应始终与 `order_event_id` 一致。

| 操作 | 预期结果 |
| --- | --- |
| worker-a 读取并退出 | 读到 `orderId=1001`，第一条 `XPENDING` 明细显示归 worker-a，投递次数为 1。 |
| worker-b 读取新消息 | 返回 `null`。消息已投递给该组，仍留在待确认列表。 |
| worker-b 接管 | 返回游标 `0-0`、原消息的 ID 和字段，以及空的已删除 ID 列表。第二条 `XPENDING` 明细显示归 worker-b，投递次数为 2。 |
| 确认后检查 | `XACK` 返回 `1`，`XPENDING` 摘要首项为 `0`，`XRANGE` 仍能读到原消息。 |

[发货任务超时重领](../scenarios/shipment-task-lease-recovery.md)说明 Redis 消息确认与 PostgreSQL 状态回写的不同边界。 缺发货资料需要等再试时，见[MySQL 持久退避与到期补扫](../scenarios/shipment-task-lease-recovery.md#due-retry)，不靠 Redis PEL 决定业务时机。

[Redis Streams 接管后的确认保护](../../labs/redis-stream-owner-ack-guard/README.md)补充实测旧 XACK 能移除新 owner 的待确认项；[与 PostgreSQL 联调](../../labs/redis-postgres-shipment-lease/README.md#stream-db-lock)验证写库失败不确认、提交后漏 ACK 的接管恢复。另见[场景选型](../scenarios/shipment-task-lease-recovery.md#stream-db-lock)。[Worker 强停后接手](../scenarios/shipment-task-lease-recovery.md#worker-exit)还需核对原任务和数据库代数，见[三个中断时点](../../labs/redis-postgres-shipment-lease/README.md#worker-exit)。若写入端还活着却等不到回包，见[发货提交断流后查库再确认](../scenarios/shipment-task-lease-recovery.md#commit-link)。

批量接管时用返回的游标继续扫描，遇到 `0-0` 时本轮扫描结束。下一轮可再次从 `0-0` 开始，检查后来达到空闲阈值的消息。Redis 7.4 的 `XAUTOCLAIM` 还会返回扫描到的已删除消息 ID，并移除它们在待确认列表中的引用。设置裁剪策略时要留出足够时间完成重投。

若正文已经被裁掉，不从 pending 推断任务结果；见 [Redis＋MySQL 发货唤醒补扫](../../labs/redis-mysql-shipment-trim-recovery/README.md)。重启重建时另见[按代分流与消费组起点](../../labs/redis-mysql-shipment-trim-recovery/README.md#restart-generation)。旧 RDB 带回已确认提醒又漏掉新任务时，见[发货恢复选型](../scenarios/shipment-task-lease-recovery.md#rdb-rollback)及[重复恢复实测](../../labs/redis-mysql-shipment-trim-recovery/README.md#rdb-rollback)。正常回放原 AOF 则见[待确认恢复仍要补扫](../scenarios/shipment-task-lease-recovery.md#aof-pel-restart)。

2026-11-20 实测环境为 macOS 26.5 arm64 和 Docker Engine 27.3.1。运行上方命令，服务端和客户端均报告 7.4.2，建组返回 `OK`。订单 1001 的消息在待确认列表中从 worker-a 转到 worker-b，投递次数从 1 增至 2。worker-b 尝试读新消息时返回 `null`，接管返回 `0-0` 和空的已删除 ID 列表。确认返回 `1`，待确认数降至 0，原消息仍可读。

**官方文档**　下列命令文档中的参数和返回结构适用于本例的 7.4.2。 [Streams](https://redis.io/docs/latest/develop/data-types/streams/) · [XGROUP CREATE](https://redis.io/docs/latest/commands/xgroup-create/) · [XADD](https://redis.io/docs/latest/commands/xadd/) · [XREADGROUP](https://redis.io/docs/latest/commands/xreadgroup/) · [XPENDING](https://redis.io/docs/latest/commands/xpending/) · [XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [XACK](https://redis.io/docs/latest/commands/xack/) · [XRANGE](https://redis.io/docs/latest/commands/xrange/)

完成后停止容器，`--rm` 会删除该实验容器和匿名卷。

```bash
docker stop "$redis_lab"
```

### Streams 历史读取与裁剪

**适用场景**　订单事件排查工具需要按 ID 分页查看近期记录，服务也需要定期清理超出保留范围的历史。适用于允许旧事件退出回放窗口的 Stream。若同一 Stream 还有消费组，应在裁剪前确认所有相关消费组都已处理待删除的事件。Redis 7.4 的裁剪可以删除尚未确认的消息正文，影响后续重投。

**接入步骤**　需要 Docker 和 Bash 或 Zsh。用独立容器运行 Redis Open Source 7.4.2 和容器内的同版本 `redis-cli`，无需映射端口。确认 `PING` 返回 `PONG` 后再写入数据。

```bash
redis_history_lab=$(docker run -d --rm redis:7.4.2)
redis_history_cli() {
  docker exec "$redis_history_lab" redis-cli --json "$@"
}
docker exec "$redis_history_lab" redis-server --version
docker exec "$redis_history_lab" redis-cli --version
redis_history_cli PING
```

写入四条带固定 ID 的测试事件，让前三条记录共享同一毫秒值。第一页最多读两条，取其最后一条的完整 ID `1000-1`，加上 `(` 作为第二页的排他起点。`-` 和 `+` 分别代表最小和最大 ID。

```bash
redis_history_cli XADD order-history 1000-0 orderId 1001
redis_history_cli XADD order-history 1000-1 orderId 1002
redis_history_cli XADD order-history 1000-2 orderId 1003
redis_history_cli XADD order-history 1001-0 orderId 1004
redis_history_cli XRANGE order-history - + COUNT 2
redis_history_cli XRANGE order-history '(1000-1' + COUNT 2
```

用 `MINID = 1000-2` 精确删除 ID 小于阈值的记录，阈值本身仍保留。若保留策略按条数制定，可用 `MAXLEN =` 保留最近的指定条数。本例先验证 ID 边界，再把剩余记录裁剪到一条。

```bash
redis_history_cli XTRIM order-history MINID = 1000-2
redis_history_cli XRANGE order-history - +
redis_history_cli XTRIM order-history MAXLEN = 1
redis_history_cli XRANGE order-history - +
```

**验证方法**　逐步核对 ID 和删除数量。

| 操作 | 预期结果 |
| --- | --- |
| 分页 | 第一页为 `1000-0`、`1000-1`，第二页为 `1000-2`、`1001-0`。即便下一条与游标处于同一毫秒，也能继续读取。 |
| 按 ID 裁剪 | `XTRIM` 返回 `2`，剩余 `1000-2`、`1001-0`。 |
| 按长度裁剪 | `XTRIM` 返回 `1`，仅剩 `1001-0`。 |

分页期间若有并发追加或裁剪，每页读到的是执行当时仍保留的记录。需要完整回放时，应保证回放结束前所需记录仍在保留范围内。允许暂时多保留一些记录时，可以考虑用 `~` 做近似裁剪。

2026-11-20 在 macOS 26.5 arm64 和 Docker Engine 27.3.1 上运行本节命令。服务端与客户端均报告 7.4.2，`PING` 返回 `PONG`。两页各返回两条记录，第二页从同一毫秒下的 `1000-2` 开始。两次裁剪分别删除 2 条和 1 条，按 ID 裁剪后阈值仍可读，按长度裁剪后仅剩 `1001-0`。停止后容器已自动删除。

**官方文档**　命令历史和 7.4.2 源码可用于核对本例中的参数。 [XADD](https://redis.io/docs/latest/commands/xadd/) · [XRANGE](https://redis.io/docs/latest/commands/xrange/) · [XTRIM](https://redis.io/docs/latest/commands/xtrim/) · [7.4.2 XTRIM 命令定义](https://raw.githubusercontent.com/redis/redis/7.4.2/src/commands/xtrim.json)

完成后停止容器，`--rm` 会删除该实验容器和匿名卷。

```bash
docker stop "$redis_history_lab"
```

### 等库存和通知组都确认再裁剪

Redis 8.2 及以上可显式选择 `ACKED`，等待已有消费组全部确认；`KEEPREF` 仍可能只留没有正文的待确认引用，`DELREF` 会一起清掉正文与引用。运行 [Redis Streams 多组确认裁剪](../../labs/redis-stream-trim-acks/README.md)，用真实 Redis 8.4.9 核对两个组进度不同时的删除条数、待确认列表和重读正文。

### 区分未投递与待确认

订单通知按组观察 lag 与 pending，NULL 保留为未知，并核对建组起点。运行 [Redis Streams 组积压](../../labs/redis-stream-group-lag/README.md)，用 Redis 7.4.2 核对投递、确认和尾部建组的不同结果。

### 发布订阅与缓存失效通知

需要验证多台应用收到改价通知后的本地缓存行为时，运行 [Redis Pub/Sub + Caffeine 联调](../../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并)。两个订阅者各清除同一个商品键，并合并各自的并发回源。

**适用场景**　多个应用实例各自维护进程内的商品缓存。源数据更新后，向在线实例广播商品标识，订阅端收到通知后删除对应的本地缓存，下次读取时重新加载。Redis Pub/Sub 是至多一次投递，适合能用 TTL、重连后清理缓存等措施兜底的通知。需要追踪处理结果或恢复离线期间的消息时，可使用 [Streams 消费组](#streams-消费组确认与接管)。

**接入步骤**　需要 Docker 和两个终端。本例用 `redis:7.4.2` 镜像，服务端和 `redis-cli` 均为 7.4.2。容器不映射宿主机端口。先在终端 A 启动独立实例，确认两个版本输出和 `PONG`。若服务还在启动，稍后重试 `PING`。

```bash
docker run -d --rm --name redis-pubsub-lab redis:7.4.2
docker exec redis-pubsub-lab redis-server --version
docker exec redis-pubsub-lab redis-cli --version
docker exec redis-pubsub-lab redis-cli PING
```

在 A 启动订阅，等到客户端显示 `subscribe`、频道名和订阅数 1。

```bash
docker exec -it redis-pubsub-lab redis-cli SUBSCRIBE lab:cache:invalidate
```

在终端 B 发布第一条通知。观察 A 收到消息后，在 A 按 Ctrl+C 结束订阅，再在 B 发布第二条通知。

```bash
# A 在线
docker exec redis-pubsub-lab redis-cli PUBLISH lab:cache:invalidate product:1001
# A 退出后
docker exec redis-pubsub-lab redis-cli PUBLISH lab:cache:invalidate product:1002
```

在 A 重新运行订阅命令，等到订阅确认，再在 B 发布第三条通知。

```bash
docker exec redis-pubsub-lab redis-cli PUBLISH lab:cache:invalidate product:1003
```

**验证方法**　分别核对发布返回值和订阅端输出。`PUBLISH` 在本实验的单机实例上返回服务端发往的客户端数，订阅端的缓存处理结果需要由应用自行记录。

| 阶段 | B 的 `PUBLISH` 返回值 | A 的订阅输出 |
| --- | --- | --- |
| 在线 | 1 | 收到 `message`、频道名和 `product:1001`。 |
| 退出后 | 0 | 此时没有订阅连接。 |
| 重新订阅并发布 | 1 | 先看到订阅确认，随后收到 `product:1003`，期间没有收到 `product:1002`。 |

在 A 按 Ctrl+C 退出，在 B 执行 `docker stop redis-pubsub-lab`。启动时指定的 `--rm` 会自动删除容器。

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上运行上述命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。三次 `PUBLISH` 依次返回 1、0、1，两次 `SUBSCRIBE` 均返回订阅确认，订阅端依次收到 `product:1001` 和 `product:1003`。停止后确认容器已自动删除。

**官方文档**　命令文档列出语法和返回值，Redis 7.4.2 的官方测试包含订阅确认及有无订阅者时的发布断言。 [Redis Pub/Sub](https://redis.io/docs/latest/develop/pubsub/) · [SUBSCRIBE](https://redis.io/docs/latest/commands/subscribe/) · [PUBLISH](https://redis.io/docs/latest/commands/publish/) · [7.4.2 版发布订阅测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/pubsub.tcl)

### 键空间通知与缓存过期观察

**适用场景**　调试商品缓存时，可以订阅 Redis 自动产生的过期通知，观察某个商品键何时被移除，或记录本实例被过期清理的键名。Redis 在访问过期键或后台扫描并删除过期键时产生 `expired`，通知可能晚于 TTL 归零。通知通过 Pub/Sub 投递，断线期间的事件无法重放。需要可靠关单或精确调度时，使用有持久化和补偿机制的任务方案。

**接入步骤**　需要 Bash、C 编译器、GNU Make 和两个终端。解压 [Redis 7.4.2 官方源码](https://codeload.github.com/redis/redis/tar.gz/refs/tags/7.4.2)，从包含 `redis-7.4.2/` 的目录在终端 A 执行。服务端和客户端均应显示 7.4.2。实例仅监听临时目录内的 Unix Socket。

```bash
make -C redis-7.4.2/src -j8 MALLOC=libc redis-server redis-cli
redis_bin=$(cd redis-7.4.2/src && pwd)
"$redis_bin/redis-server" --version
"$redis_bin/redis-cli" --version
lab_dir=$(mktemp -d /tmp/redis-notify.XXXXXX)
lab_cli() { "$redis_bin/redis-cli" -s "$lab_dir/redis.sock" "$@"; }

"$redis_bin/redis-server" --port 0 --unixsocket "$lab_dir/redis.sock" \
  --dir "$lab_dir" --save "" --appendonly no \
  --notify-keyspace-events KEx --logfile "$lab_dir/redis.log" &
redis_pid=$!
lab_cli PING
```

收到 `PONG` 后继续。若首次连接失败，稍后重试 `lab_cli PING`。通知默认关闭，启动参数中的 `K` 启用按键订阅的频道，`E` 启用按事件订阅的频道，`x` 只启用过期事件。

**验证方法**　先在终端 A 运行 `declare -p redis_bin lab_dir`，将两行变量定义复制到终端 B 执行，以便两个客户端连接同一个 Socket。然后在终端 A 执行下列订阅命令，等待两条 `subscribe` 确认。

```bash
lab_cli --csv SUBSCRIBE '__keyspace@0__:lab:product:42' '__keyevent@0__:expired'
```

在终端 B 写入一个 2 秒后过期的键，预期返回 `OK`。

```bash
"$redis_bin/redis-cli" -s "$lab_dir/redis.sock" SET lab:product:42 cached EX 2
```

等待终端 A 出现以下两条消息。按键订阅收到事件名，按事件订阅收到键名。频道名中的 `0` 对应本例使用的数据库。

```text
"message","__keyspace@0__:lab:product:42","expired"
"message","__keyevent@0__:expired","lab:product:42"
```

在终端 B 查询该键，预期返回 `(integer) 0`。

```bash
"$redis_bin/redis-cli" -s "$lab_dir/redis.sock" EXISTS lab:product:42
```

在终端 A 按 Ctrl-C 退出订阅，再清理临时实例。

```bash
lab_cli SHUTDOWN NOSAVE
wait "$redis_pid"
rm -r "$lab_dir"
```

**实测记录**　在 macOS 26.5（arm64）用 Apple Clang 21.0.0 和 GNU Make 3.81 执行上述 `make` 命令。两端版本均为 7.4.2，`PING` 返回 `PONG`。用两个独立客户端执行 `SUBSCRIBE` 和 `SET ... EX 2`，收到两条订阅确认后写入返回 `OK`。在查询键之前收到上面列出的两条过期消息，随后 `EXISTS` 返回 0。`SHUTDOWN NOSAVE` 后服务端以状态码 0 退出。

**官方文档**　[Redis 键空间通知](https://redis.io/docs/latest/develop/pubsub/keyspace-notifications/)说明频道、消息和过期时机。[Redis 7.4.2 配置文件](https://github.com/redis/redis/blob/7.4.2/redis.conf#L1880-L1930)列出本版本支持的标志。

### 事务与乐观锁

**适用场景**　预留商品时，应用先检查可用库存，再扣减可用量并增加预留量。两个键都保存在同一个 Redis 实例中，库存冲突较少，应用可以在冲突后重新读取再作决定。示例使用初始化为整数且不会过期的两个测试键。

**接入步骤**　需要 Docker 和两个运行 Bash 或 Zsh 的终端。使用 Redis Open Source 7.4.2 和镜像内同版本的 `redis-cli`，无需映射端口。在终端 A 启动容器，确认 `PING` 返回 `PONG`，将容器 ID 记下来供终端 B 使用。

```bash
redis_tx_lab=$(docker run -d --rm redis:7.4.2)
echo "$redis_tx_lab"
docker exec "$redis_tx_lab" redis-server --version
docker exec "$redis_tx_lab" redis-cli --version
docker exec "$redis_tx_lab" redis-cli PING
```

初始化库存和预留量，再打开交互式客户端。

```bash
docker exec "$redis_tx_lab" redis-cli MSET stock:sku-42 5 reserved:sku-42 0
docker exec -it "$redis_tx_lab" redis-cli --json
```

在 A 的 `redis-cli` 提示符下逐条输入以下命令。先用 `WATCH` 监视可用库存，再用 `GET` 读取。确认库存至少为 2 后再开启事务。两条写命令返回 `"QUEUED"` 后，保留当前连接。

```text
WATCH stock:sku-42
GET stock:sku-42
MULTI
DECRBY stock:sku-42 2
INCRBY reserved:sku-42 2
```

在终端 B 将变量值换成 A 打印的容器 ID，通过另一条连接模拟补货。

```bash
redis_tx_lab=replace-with-container-id
docker exec "$redis_tx_lab" redis-cli --json INCR stock:sku-42
```

回到 A 的同一个 `redis-cli` 会话，先提交并查询两个值。监视状态会在 `EXEC` 后清除，因此重试时要重新执行 `WATCH`，并用新库存检查是否还够预留 2 件。

```text
EXEC
MGET stock:sku-42 reserved:sku-42
WATCH stock:sku-42
GET stock:sku-42
MULTI
DECRBY stock:sku-42 2
INCRBY reserved:sku-42 2
EXEC
MGET stock:sku-42 reserved:sku-42
```

**验证方法**　对照两次提交及各自的查询结果。

| 操作 | 预期结果 |
| --- | --- |
| 首次读取与补货 | A 的 `GET` 返回 `"5"`，B 的 `INCR` 返回 `6`。 |
| 冲突时提交 | `EXEC` 返回 `null`，`MGET` 返回 `["6","0"]`，两条预留命令都未执行。 |
| 读取新库存并重试 | `GET` 返回 `"6"`，`EXEC` 返回 `[4,2]`，`MGET` 返回 `["4","2"]`。 |

应用需要在同一条连接完成从 `WATCH` 到 `EXEC` 的操作。遇到冲突时限制重试次数，每次重新检查业务条件。若读到库存不足且尚未执行 `MULTI`，可用 `UNWATCH` 清除监视。提交成功时也要检查返回数组中的每条回复，运行时出错的命令不会让其他已执行的命令回滚。

在 A 的客户端输入 `QUIT` 退出，再停止容器。启动时指定的 `--rm` 会删除容器和匿名卷。

```bash
docker stop "$redis_tx_lab"
```

2026-11-20 在 macOS 26.5 arm64、Docker Engine 27.3.1 上运行上述命令。服务端和客户端均报告 7.4.2，`PING` 返回 `PONG`。补货后首次提交返回 `null`，库存和预留量为 6 和 0。重试返回 `[4,2]`，查询确认库存为 4、预留量为 2。停止后确认实验容器已自动删除。

**官方文档**　命令文档和 7.4.2 版事务测试可用于核对命令语法及提交结果。 [Redis 事务](https://redis.io/docs/latest/develop/using-commands/transactions/) · [WATCH](https://redis.io/docs/latest/commands/watch/) · [MULTI](https://redis.io/docs/latest/commands/multi/) · [EXEC](https://redis.io/docs/latest/commands/exec/) · [7.4.2 版事务测试](https://raw.githubusercontent.com/redis/redis/7.4.2/tests/unit/multi.tcl)

### RDB 快照与重启恢复

**适用场景**　为可从订单流水重建的库存读模型保留一个时间点的副本，以便实例重启后快速恢复。仅启用 RDB 时，恢复的数据取决于最后一份成功写入磁盘的快照，之后已确认的写入可能丢失。适用于业务能接受这一恢复点、或能从原始记录补齐差额的场景。示例用同步 `SAVE` 固定快照时点，它会阻塞其他客户端，在线服务通常用后台快照 `BGSAVE`。

**接入步骤**　需要 Bash、C 编译器、GNU Make 和 Redis Open Source 7.4.2 源码。解压官方源码后，在包含 `redis-7.4.2/` 的目录执行以下命令。本例将数据和日志写入同一个临时目录，仅通过 Unix Socket 连接。启动参数关闭自动快照和 AOF，以便单独观察手动快照的效果。

```bash
make -C redis-7.4.2/src -j8 MALLOC=libc redis-server redis-cli
redis_bin=$(cd redis-7.4.2/src && pwd)
"$redis_bin/redis-server" --version
"$redis_bin/redis-cli" --version
lab_dir=$(mktemp -d /tmp/redis-rdb.XXXXXX)
rdb_cli() { "$redis_bin/redis-cli" -s "$lab_dir/redis.sock" "$@"; }
start_redis() {
  "$redis_bin/redis-server" --port 0 --unixsocket "$lab_dir/redis.sock" \
    --dir "$lab_dir" --dbfilename dump.rdb --save "" --appendonly no \
    --logfile "$lab_dir/redis.log" &
  redis_pid=$!
}

start_redis
rdb_cli PING
```

两个版本输出均应包含 `7.4.2`。服务刚启动时，重试 `rdb_cli PING` 直至返回 `PONG`。

**验证方法**　先写入库存并保存快照，再扣减一件。`SET` 和 `SAVE` 应各返回 `OK`，`test -s` 退出状态为 0，表示快照文件非空。扣减和随后的读取各返回 `9`。

```bash
rdb_cli SET lab:stock:sku42 10
rdb_cli SAVE
test -s "$lab_dir/dump.rdb"
rdb_cli DECR lab:stock:sku42
rdb_cli GET lab:stock:sku42
```

用 `SHUTDOWN NOSAVE` 跳过退出时的保存，等待进程退出后使用同一目录启动。若尚未就绪，重试 `PING`，直到返回 `PONG`，再读取库存和检查加载日志。

```bash
rdb_cli SHUTDOWN NOSAVE
wait "$redis_pid"
start_redis
rdb_cli PING
```

```bash
rdb_cli GET lab:stock:sku42
grep -F 'Done loading RDB, keys loaded: 1' "$lab_dir/redis.log"
rdb_cli SHUTDOWN NOSAVE
wait "$redis_pid"
rm -r "$lab_dir"
test ! -e "$lab_dir"
```

库存恢复为 `10`，日志显示从 RDB 加载了 1 个键。最后停掉实验实例并删除其临时目录。

2026-11-23 在 macOS 26.5 arm64、Bash 3.2.57 上用官方 7.4.2 源码编译并运行了上述实验。服务端和客户端版本均为 7.4.2，两次启动均收到 `PONG`。`SAVE` 返回 `OK` 并生成非空的 `dump.rdb`，重启前读取为 `9`，重启后读取为 `10`，日志显示加载 1 个键且无过期键。最后一次 `wait` 和临时目录删除检查均通过。

**官方文档**　持久化指南解释快照与恢复边界，7.4.2 的配置文件包含本例使用的启动配置。 [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) · [SAVE](https://redis.io/docs/latest/commands/save/) · [SHUTDOWN](https://redis.io/docs/latest/commands/shutdown/) · [7.4.2 配置文件](https://raw.githubusercontent.com/redis/redis/7.4.2/redis.conf) · [7.4.2 源码归档](https://codeload.github.com/redis/redis/tar.gz/refs/tags/7.4.2)

### AOF 写入日志与重启恢复

**适用场景**　库存读模型频繁更新，希望实例重启后恢复最近的写入。AOF 持续记录修改数据的操作，启动时加载基准文件并重放增量日志。默认的 `appendfsync everysec` 通常每秒同步一次，故障时可能丢失约一秒的写入。`always` 更频繁地同步，代价是写入延迟和吞吐。本例用 `always` 观察正常重启恢复，适用于能接受同步写入开销的本地演练。

**接入步骤**　需要 Bash、C 编译器、GNU Make 和 Redis Open Source 7.4.2。解压[官方源码](https://codeload.github.com/redis/redis/tar.gz/refs/tags/7.4.2)后，在包含 `redis-7.4.2/` 的目录运行以下命令。实验使用独立临时目录和 Unix Socket，关闭自动 RDB 快照，保留 AOF 默认的 RDB 格式基准文件。

```bash
make -C redis-7.4.2/src -j8 MALLOC=libc redis-server redis-cli
redis_bin=$(cd redis-7.4.2/src && pwd)
"$redis_bin/redis-server" --version
"$redis_bin/redis-cli" --version
lab_dir=$(mktemp -d /tmp/redis-aof.XXXXXX)
aof_cli() { "$redis_bin/redis-cli" -s "$lab_dir/redis.sock" "$@"; }
start_redis() {
  "$redis_bin/redis-server" --port 0 --unixsocket "$lab_dir/redis.sock" \
    --dir "$lab_dir" --save "" --appendonly yes --appendfsync always \
    --appenddirname appendonlydir --logfile "$lab_dir/redis.log" &
  redis_pid=$!
}

start_redis
```

服务端和客户端的版本输出应包含 `7.4.2`。运行 `aof_cli PING`，等到返回 `PONG` 后继续。

**验证方法**　先写入库存 10，再扣减一件。预期 `SET` 返回 `OK`，`DECR` 返回 `9`，`INFO persistence` 显示 `aof_enabled:1` 和 `aof_last_write_status:ok`。清单应列出基准文件和增量文件。两项 `test` 均应以状态码 0 退出，表示增量日志非空且没有独立的 `dump.rdb` 快照。

```bash
aof_cli SET lab:stock:sku42 10
aof_cli DECR lab:stock:sku42
aof_cli INFO persistence | grep -E '^(aof_enabled|aof_last_write_status):'
cat "$lab_dir/appendonlydir/appendonly.aof.manifest"
test -s "$lab_dir/appendonlydir/appendonly.aof.1.incr.aof"
test ! -e "$lab_dir/dump.rdb"
```

用 `SHUTDOWN NOSAVE` 正常停机并跳过退出时的独立 RDB 快照。保留整个数据目录，再次启动 Redis。

```bash
aof_cli SHUTDOWN NOSAVE
wait "$redis_pid"
start_redis
```

再次运行 `aof_cli PING`，等到返回 `PONG`。库存应为 `9`，日志应显示从增量文件加载数据。实验结束后关闭实例并删除临时目录。

```bash
aof_cli GET lab:stock:sku42
grep -F 'DB loaded from incr file appendonly.aof.1.incr.aof' "$lab_dir/redis.log"
aof_cli SHUTDOWN NOSAVE
wait "$redis_pid"
rm -r "$lab_dir"
test ! -e "$lab_dir"
```

2026-11-23 在 macOS 26.5 arm64、Bash 3.2.57 上用官方源码执行了上述构建、写入和重启步骤。服务端和客户端均为 7.4.2，两次启动均返回 `PONG`。`SET` 返回 `OK`，扣减和重启后读取均返回 `9`。`INFO persistence` 的两个字段与预期一致，清单列出基准文件和增量文件。增量日志非空，独立的 `dump.rdb` 未生成，重启日志确认加载了增量文件。最后一次退出和临时目录删除检查均通过。

**官方文档**　[Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) · [7.4.2 配置文件](https://raw.githubusercontent.com/redis/redis/7.4.2/redis.conf) · [INFO](https://redis.io/docs/latest/commands/info/) · [SHUTDOWN](https://redis.io/docs/latest/commands/shutdown/)

### 主从复制与副本只读验证

**适用场景**　库存展示页可以从副本读取数据，扣减库存和需要立即读到最新结果的操作走主节点。Redis 默认异步复制，副本读数可能短时滞后，故障时也可能丢失主节点已经确认的写入。需要自动故障转移时，还需配置 Sentinel 或 Cluster。

**接入步骤**　需要 Bash、C 编译器、GNU Make 和空闲的本地 TCP 端口 `16379`。解压 [Redis 7.4.2 官方源码](https://codeload.github.com/redis/redis/tar.gz/refs/tags/7.4.2)，从包含 `redis-7.4.2/` 的目录运行以下命令。两个实例使用独立临时目录，主节点只监听回环地址，副本只通过 Unix Socket 接收客户端连接。以下命令在同一个 Bash 会话执行。

```bash
make -C redis-7.4.2/src -j8 MALLOC=libc redis-server redis-cli
redis_bin=$(cd redis-7.4.2/src && pwd)
"$redis_bin/redis-server" --version
"$redis_bin/redis-cli" --version
lab_dir=$(mktemp -d /tmp/redis-repl.XXXXXX)
mkdir "$lab_dir/primary" "$lab_dir/replica"

primary_cli() { "$redis_bin/redis-cli" -s "$lab_dir/primary.sock" "$@"; }
replica_cli() { "$redis_bin/redis-cli" -s "$lab_dir/replica.sock" "$@"; }

"$redis_bin/redis-server" --bind 127.0.0.1 --port 16379 \
  --unixsocket "$lab_dir/primary.sock" --dir "$lab_dir/primary" \
  --save "" --appendonly no --logfile "$lab_dir/primary.log" &
primary_pid=$!
```

服务端和客户端都应显示 7.4.2。运行 `primary_cli PING`，等到返回 `PONG` 后先在主节点写入库存，预期返回 `OK`，然后启动副本。用 `--replicaof` 指定主节点的地址和端口。

```bash
primary_cli SET lab:stock:sku42 10
"$redis_bin/redis-server" --port 0 \
  --unixsocket "$lab_dir/replica.sock" --dir "$lab_dir/replica" \
  --save "" --appendonly no --logfile "$lab_dir/replica.log" \
  --replicaof 127.0.0.1 16379 --replica-read-only yes &
replica_pid=$!
```

**验证方法**　重复运行以下两条命令，直到看到 `master_link_status:up`、`master_sync_in_progress:0` 和库存 `10`。如果一直不满足，查看 `"$lab_dir/replica.log"` 检查连接或同步错误。Redis 7.4.2 的复制信息仍使用 `role:slave` 和 `slave_read_only:1` 表示只读副本。

```bash
replica_cli INFO replication | grep -E '^(role|master_link_status|master_sync_in_progress|slave_read_only):'
replica_cli GET lab:stock:sku42
```

在主节点扣减一件，预期返回 `9`。重复读取副本直到返回 `9`，确认首次同步完成后主节点的写入仍会传播。随后直接向副本写入，预期返回 `READONLY` 错误，两个节点的库存都仍为 `9`。

```bash
primary_cli DECR lab:stock:sku42
replica_cli GET lab:stock:sku42
replica_cli SET lab:stock:sku42 99
primary_cli GET lab:stock:sku42
replica_cli GET lab:stock:sku42
```

结束后关闭副本和主节点，清理实验目录。

```bash
replica_cli SHUTDOWN NOSAVE
wait "$replica_pid"
primary_cli SHUTDOWN NOSAVE
wait "$primary_pid"
rm -r "$lab_dir"
test ! -e "$lab_dir"
```

2026-11-23 在 macOS 26.5（arm64）、Bash 3.2.57 上执行了上述命令。用 `make -C redis-7.4.2/src -j8 MALLOC=libc redis-server redis-cli` 构建的两个二进制均报告 7.4.2。主节点 `PING` 返回 `PONG`，写入返回 `OK`。副本的 `INFO replication` 显示连接正常、同步结束及只读状态，首次读取返回 `10`。主节点执行 `DECR` 后，副本读取返回 `9`。副本执行 `SET` 返回 `READONLY`，两端重读均为 `9`。两个实例正常退出，临时目录删除检查通过。

**官方文档**　[Redis 复制](https://redis.io/docs/latest/operate/oss_and_stack/management/replication/) · [Redis 7.4.2 配置文件](https://raw.githubusercontent.com/redis/redis/7.4.2/redis.conf) · [INFO](https://redis.io/docs/latest/commands/info/)

## Redisson

- Redisson 是面向 Redis 或 Valkey 的 Java 客户端，提供分布式对象和同步原语。为实际部署拓扑创建并复用 `RedissonClient`，使用 `getBucket`、`getMap` 或 `getLock`，退出时调用 `shutdown`。[Redisson 接入](https://redisson.pro/docs/getting-started/) · [分布式对象](https://redisson.pro/docs/data-and-services/objects/) · [集合](https://redisson.pro/docs/data-and-services/collections/)
- `tryLock` 要明确等待时间和租约，确认取得锁后执行操作，并在 `finally` 中释放。释放时若已失去所有权，`unlock` 会报错。未显式指定租约的常规用法依赖 watchdog 续租，显式租约到期会释放。进程长暂停或网络异常可能让旧持有者失锁后继续执行。
- `RFencedLock` 可以取回 fencing token。资源端要随写入原子校验并记录已接受的最大 token，拒绝较小 token。验证持锁进程暂停超过租约、新持有者提交后旧进程恢复、续租失败和主从切换。[锁和 fencing](https://redisson.pro/docs/data-and-services/locks-and-synchronizers/#lock-reliability-and-fencing)

### 搭配 Valkey 共享报价接口额度

多个报价服务实例共用同一个供应商额度时，可让它们连接到同一 Valkey 并使用同名 `RRateLimiter`。配置 `RateType.OVERALL`，在发出请求前用 `tryAcquire()` 申请许可。运行 [Redisson + Valkey 跨 JVM 验证](../../labs/redisson-shared-rate/README.md)，核对两个独立 JVM 取用两份额度后，第三次申请被拒绝。[RRateLimiter](https://redisson.pro/docs/data-and-services/objects/#ratelimiter)

同时约束总量和每店次数时，先后申请两个许可会白扣。若普通店查价时需要[为签约店留出两次](../scenarios/quote-request-quota.md#reserved-shop)，看[固定窗保底和换版实测](../../labs/redisson-shared-rate/README.md#reserved-shop)。[跨整分钟还要限次](../scenarios/quote-request-quota.md#rolling-quota)时核对[逐笔到期](../../labs/redisson-shared-rate/README.md#rolling-quota)。若多家店都签了保底，见[连续窗口逐店预留和等待时间](../scenarios/quote-request-quota.md#rolling-reserved)。按[报价场景](../scenarios/quote-request-quota.md)选型，或直接核对[固定窗口内的两级计数](../../labs/redisson-shared-rate/README.md#account-and-shop)。门店用满却再次放行时，查[计数字段缺失和换版](../scenarios/quote-request-quota.md#counter-integrity)，对照[Valkey 校验与恢复实测](../../labs/redisson-shared-rate/README.md#counter-integrity)。若[本地扣两次、上游收到三次](../scenarios/quote-request-quota.md#outbound-attempt)，还要看[授权后断连重发的对照](../../labs/redisson-shared-rate/README.md#outbound-attempt)。若客户端只发一次却主备各计一次，查[代理切备与重新领额](../scenarios/quote-request-quota.md#proxy-attempt)。

### 拒绝过期持锁者扣库存

发货 Worker 持锁时可能暂停到租约过期，让另一实例接管。用 Valkey 上的同名 `RFencedLock` 为两次获取锁生成递增令牌，在 JDBC 条件更新中比较并写入库存表的 `last_fence`。运行 [Redisson + Valkey + JDBC 库存实验](../../labs/redisson-fenced-inventory/README.md)，核对后来的 Worker 更新 1 行，恢复后的旧 Worker 即使余量足够也更新 0 行。[Redisson Fenced Lock](https://redisson.pro/docs/data-and-services/locks-and-synchronizers/#fenced-lock)

## Lettuce

- Lettuce 是 Java Redis 命令客户端，提供同步、异步和响应式 API。单节点可用 `RedisClient`，集群用 `RedisClusterClient`。通过 `connect()` 取得连接，先验证 `PING`、`SET` 和 `GET`，退出时关闭连接与客户端。
- 同步调用等待返回值，异步调用用 `RedisFuture` 处理完成和错误，响应式调用通过 Reactor 组合并订阅结果。耗时和阻塞操作应离开 Netty 事件循环。普通命令可复用连接，`BLPOP` 或 `MULTI` / `EXEC` 用独占连接，避免干扰同一连接上的其他调用。
- 验证阻塞命令和事务连接隔离、断线重连、命令超时及异步错误传播。客户端超时后，服务端命令仍可能已经执行。[连接](https://redis.github.io/lettuce/user-guide/connecting-redis/) · [异步 API](https://redis.github.io/lettuce/user-guide/async-api/) · [响应式 API](https://redis.github.io/lettuce/user-guide/reactive-api/) · [连接池](https://redis.github.io/lettuce/advanced-usage/connection-pooling/)

## Valkey

[Valkey 有序集合的精确流水游标](../scenarios/commission-settlement-replay.md#valkey-exact-posting-cursor)：分数不能无损存放所有长整数，需要时改用等分数的成员字典序范围。

[价格追踪失联与重新预热](../../labs/valkey-tracking-reconnect-price/README.md)：失效推送不补发，重连先清缓存再开启追踪。

- Valkey 提供共享内存键值服务。用支持目标拓扑的客户端或 `valkey-cli` 连到测试实例，从 `PING`、`SET`、`GET` 和 `TTL` 验证基本读写和过期，再测试应用实际使用的脚本、数据类型和命令。[命令参考](https://valkey.io/commands/)
- Redis 迁移到 Valkey 前按版本核对 RESP、命令、脚本、模块及 RDB/AOF 格式。异步复制切换时有数据丢失窗口，验证存量键值、TTL、持久化恢复和故障转移后的读写。[Valkey 迁移指南](https://valkey.io/topics/migration/) · [Valkey 复制](https://valkey.io/topics/replication/)

### 库存已扣，消息还没确认

[预留消息未读即裁剪](../scenarios/checkout-stock-reservation.md#trim-reconciliation)时，库存端可先存申请，后按缺少的回执补扫。对照[待处理为零仍漏扣与发送前强停](../../labs/valkey-stream-stock-reclaim/README.md#trim-reconciliation)。 回执不符时先[隔离两边货号](../scenarios/checkout-stock-reservation.md#held-skus)，再补其他商品。

[异步库存预留接管](../scenarios/checkout-stock-reservation.md#worker-recovery)按预留号核对 SKU、数量和业务结果，再校验当前持有者。见 [Valkey Streams + SQLite 强停实测](../../labs/valkey-stream-stock-reclaim/README.md#worker-recovery)。

### 按分数截榜并保留并列

[分档奖励中断续发](../scenarios/leaderboard-award-cutoff.md#tier-wallet)用 Redis 复核冻结榜、SQLite 保存审批、PostgreSQL 核对个人余额。[按档发不同积分](../scenarios/leaderboard-award-cutoff.md#graded-wallet)还要按各档实际人数核对总额。

同分时有序集合的默认成员顺序未必等于业务 ID 顺序。运行 [Valkey 仓库排行榜](../../labs/valkey-warehouse-leaderboard-ties/README.md)，核对固定 K 名与末位同分全部展示的差别。[结榜名单确认](../scenarios/leaderboard-award-cutoff.md)另验 Valkey 与 SQLite 联调，覆盖[封榜后迟到加分与审批恢复](../scenarios/leaderboard-award-cutoff.md#durable-closure)。奖励按不同分值计算时，见[前三档全员入围](../scenarios/leaderboard-award-cutoff.md#score-tiers)。

### 搭配 Lettuce 跟踪商品价格

对读多写少的价格键，[Lettuce](#lettuce) 可用专用 RESP3 连接启用 `CLIENT TRACKING ON`，在本地缓存读到的价格。另一连接改价后，Valkey 向读端推送该键失效。用 [Valkey 客户端价格缓存实验](../../labs/valkey-client-cache/README.md) 核对命中时 `GET` 次数是否保持不变，以及失效是否只让改价的键重新加载。

## Hazelcast

Hazelcast `IMap` 通过键分区。服务成员加入同一集群后，通过同一个逻辑 Map 查询和写入，分区归属与副本由集群管理。集群健康且有可用备份成员时，同步写入会等待副本确认。主成员退出后，持有存活副本的成员可以接手分区。[Java 内嵌集群](https://docs.hazelcast.com/hazelcast/5.7/getting-started/get-started-java) · [同步备份](https://docs.hazelcast.com/hazelcast/5.7/data-structures/backing-up-maps)

运行 [Hazelcast IMap + Java](../../labs/hazelcast-imap-backup/README.md)，对照订单状态更新、B 的备份数量与 A 终止后的分区归属。若服务仍用各 JVM 独立的本地缓存，可另做 [Caffeine + Redis 失效实验](../../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并)。

### 客户端 Near Cache 库存失效

库存客户端重复查询同一个 SKU 时，可配置 Near Cache 减少访问集群。成员写入后通过失效消息清除相应的客户端条目，下一次读取再取新值。运行 [Hazelcast Near Cache 实验](../../labs/hazelcast-near-cache-invalidation/README.md)，核对两次命中、两次未命中以及异步失效前后的库存。[Hazelcast Near Cache](https://docs.hazelcast.com/hazelcast/5.7/cluster-performance/near-cache)

## Memcached

服务副本可从同一个 Memcached 读取库存展示缓存，库存扣减由数据库处理。后台更新一个已有缓存键时，用 `gets` 读取值和 CAS 标识，`cas` 检查该版本后再写。应用收到 `EXISTS` 时重新读取并有限重试，键消失后用完整快照尝试 [add 回填](../scenarios/stock-display-out-of-order.md#refill-race)，失败时重读，不再扣一次。旧值先写入仍可能胜出。运行 [Memcached CAS 库存展示实验](../../labs/memcached-cas-stock/README.md)，比较两个连接的写入结果和最后库存值。[Memcached 文本协议](https://docs.memcached.org/protocols/basic/)

### 核对活动缓存的 30 天边界

Memcached 过期参数超过 30 天按 Unix 秒解释。运行 [活动缓存过期实验](../../labs/memcached-coupon-expiry/README.md)，实测 45 天相对秒写入后立即未命中，以及绝对截止的剩余 TTL。[停领时旧回填写回](../scenarios/coupon-claim-quota.md#campaign-cache)另用活动版本隔离文案，领取事务复核当前状态。 [Memcached 与 MySQL 联调](../scenarios/coupon-claim-quota.md#cached-lifecycle)另验重开保留总量和旧文案隔离。 [旧稿不得重开活动](../scenarios/coupon-claim-quota.md#publish-review)。

### 区分回填占位与真实售罄

Meta get 返回 W/Z 与空占位；只有有效值才能用于展示。运行 [库存回填](../../labs/memcached-stock-meta-recache/README.md)，核对条件写与真实 0。

## Python functools.lru_cache

[同仓报价冷加载](../../labs/functools-warehouse-quote-cold-load/README.md)核对缓存线程安全与加载是否只一次，以及不同仓区能否并行。

## Caffeine

[报价刷新拒绝落后副本](../../labs/caffeine-quote-refresh-version/README.md)：比较报价版，旧版或同版冲突不刷新缓存寿命，冷读走权威端。

[报价缺失短缓存](../../labs/caffeine-public-price-negative-cache/README.md)：确认无价与 HTTP 503 分开，有效 0 分不当缺价。 对[限时公开价](../scenarios/catalog-sku-price-publication.md#timed-price)，先查首次回源或已命中请求是否跨过截止点。 [请求中回拨与剩余寿命](../scenarios/catalog-sku-price-publication.md#price-inflight-rollback)。

推荐页清缓存后又显示旧价时，先查[列表发布版本和慢查询回填](../scenarios/catalog-sku-price-publication.md#price-cache)。[MySQL 与 Caffeine 联调](../../labs/mysql-sku-price-publication/README.md#price-cache)按同一快照的版本保存聚合，缓存命中仍需读主库的版本行。

报价有效时间逐条不同时，运行 [Caffeine 单条报价有效期](../../labs/caffeine-quote-validity/README.md)，对照覆盖旧期限，以及读取不会延长上游报价。

共享异步加载不意味着共享调用超时。运行 [Caffeine 报价等待隔离](../../labs/caffeine-async-caller-timeout/README.md)，核对一个请求超时后另一个仍能收到报价。另见[列表报价 503 后重查](../scenarios/box-list-price-view.md#java-quote)。

- JVM 应用接入 Caffeine 后，用 `Caffeine.newBuilder()` 指定容量或权重上限与过期策略。使用 `Cache.get(key, loader)` 按需加载，或者用 `build(loader)` 创建 `LoadingCache`。显式失效用 `invalidate`。
- 缓存属于单个 JVM，实例重启后会冷启动。各实例分别淘汰和失效，可能读到不同版本。测试并发加载、加载异常和容量淘汰，用可控 `Ticker` 检验过期行为。[Caffeine 加载方式](https://github.com/ben-manes/caffeine/wiki/Population) · [淘汰策略](https://github.com/ben-manes/caffeine/wiki/Eviction)

原生异步刷新示例使用 `com.github.ben-manes.caffeine:caffeine:3.2.3`。Spring Cache 组合实验由 Spring Boot 3.5.16 管理依赖，使用 Caffeine 3.2.4。两者都使用 JVM 内嵌缓存。[Caffeine 官方功能概览](https://github.com/ben-manes/caffeine/wiki)

| 功能 | 状态 |
| --- | --- |
| 手动加载、自动加载与异步加载 | 待补 |
| 按容量或权重淘汰 | 本机实测 · [按商品快照正文权重淘汰](../../labs/caffeine-weighted-product-cache/README.md) |
| 按写入或访问时间过期 | 待补 |
| 读取触发的异步刷新 | 已有教程 · [热点商品详情异步刷新](#热点商品详情异步刷新) |
| 列表批量加载缺失键 | 联调实测 · [Caffeine + JDBC 批量加载价格](../../labs/caffeine-bulk-product-prices/README.md) |
| 事务提交后按商品 ID 失效 | 联调实测 · [搭配 Spring Cache 处理商品改价](#搭配-spring-cache-处理商品改价) |
| 弱引用键、弱引用或软引用值 | 待补 |
| 移除与淘汰通知 | 本机实测 · [核对超预算导致的 SIZE 移除](../../labs/caffeine-weighted-product-cache/README.md) |
| 命中、加载和淘汰统计 | 待补 |

### 按快照正文总权重淘汰

商品快照体积差异大时，在每个 JVM 内配置 `maximumWeight` 与 `weigher`，以约定的正文大小衡量预算。用不可变快照替换原值触发重新计权，收集 `SIZE` 移除通知并读当前 `weightedSize`。运行 [Caffeine 商品缓存权重实验](../../labs/caffeine-weighted-product-cache/README.md)，核对正文预算和增长时的淘汰结果。这个权重模型仅计算 UTF-8 正文，实际堆占用还包括其他对象。[Caffeine 淘汰策略](https://github.com/ben-manes/caffeine/wiki/Eviction)

### 批量加载商品列表缺失的价格

商品列表收集页面 SKU 后可一次调用 `LoadingCache.getAll`。实现 `CacheLoader.loadAll`，用 JDBC 参数绑定把缺失键送进同一条查询。运行 [Caffeine + H2 批量加载价格](../../labs/caffeine-bulk-product-prices/README.md)，核对重复键、部分命中、无记录和全部命中时的 SQL 参数。[Caffeine Loading](https://github.com/ben-manes/caffeine/wiki/Population#loading)

大小写不同导致列表漏价时查[请求与返回键核对](../scenarios/catalog-sku-price-publication.md#price-key)。同批改价时，缓存中的 A 和数据库补查的 B 可能来自不同版本。看[商城列表批量查价](../scenarios/catalog-sku-price-publication.md#bulk-price-version)和[版本冲突、撤价与查询失败实测](../../labs/caffeine-bulk-product-prices/README.md#bulk-price-version)。 [不同价库版号相同](../scenarios/catalog-sku-price-publication.md#price-generation)时还需检查库代次。

### 热点商品详情异步刷新

商品详情在单个 JVM 中频繁读取、回源耗时且业务允许短暂读旧值时，可以用 `LoadingCache` 配合 `refreshAfterWrite`。写入达到刷新间隔后，下一次读取才触发刷新。刷新进行中仍可返回旧值，成功后替换为新值，失败则保留旧值并记录异常。需要限制未刷新条目的保留时间时，可同时配置 `expireAfterWrite`。条目过期后，再次读取按缺失条目加载。

需要 JDK 17、`curl` 和访问 Maven Central 的网络。在仓库根目录运行以下命令。示例使用可推进的 `Ticker` 和手动执行的任务队列，精确控制每次读取和刷新发生的顺序。实际应用可使用默认时钟，并按回源负载配置执行器。

```bash
(
  set -eu
  work_dir=$(mktemp -d)
  trap 'rm -rf "$work_dir"' EXIT
  curl -fsSL -o "$work_dir/caffeine.jar" \
    https://repo.maven.apache.org/maven2/com/github/ben-manes/caffeine/caffeine/3.2.3/caffeine-3.2.3.jar

  cat > "$work_dir/RefreshDemo.java" <<'JAVA'
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.LoadingCache;
import java.time.Duration;
import java.util.ArrayDeque;
import java.util.Queue;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

class RefreshDemo {
    public static void main(String[] args) {
        AtomicLong now = new AtomicLong();
        Queue<Runnable> tasks = new ArrayDeque<>();
        AtomicReference<String> source = new AtomicReference<>("price-v1");
        LoadingCache<String, String> products = Caffeine.newBuilder()
                .maximumSize(100)
                .refreshAfterWrite(Duration.ofMinutes(1))
                .expireAfterWrite(Duration.ofMinutes(5))
                .ticker(now::get)
                .executor(tasks::add)
                .build(key -> source.get());

        String sku = "sku-101";
        expect("initial", "price-v1", products.get(sku));
        runTasks(tasks);
        source.set("price-v2");
        now.addAndGet(Duration.ofSeconds(30).toNanos());
        expect("before refresh interval", "price-v1", products.get(sku));
        runTasks(tasks);

        now.addAndGet(Duration.ofSeconds(31).toNanos());
        runTasks(tasks);
        expect("before triggering read", "price-v1", products.asMap().entrySet()
                .iterator().next().getValue());
        expect("triggering read", "price-v1", products.get(sku));
        runTasks(tasks);
        expect("after refresh", "price-v2", products.get(sku));
    }

    private static void runTasks(Queue<Runnable> tasks) {
        Runnable task;
        while ((task = tasks.poll()) != null) {
            task.run();
        }
    }

    private static void expect(String step, String expected, String actual) {
        if (!expected.equals(actual)) {
            throw new AssertionError(step + ": expected " + expected + ", got " + actual);
        }
        System.out.println(step + ": " + actual);
    }
}
JAVA

  java --class-path "$work_dir/caffeine.jar" "$work_dir/RefreshDemo.java"
)
```

在 macOS arm64、OpenJDK 17.0.16 和 Caffeine 3.2.3 下执行上述命令，实际输出与下列预期一致。第 61 秒先执行任务队列，再用视图遍历检查旧值，随后用 `get` 触发刷新。再次执行任务队列后，`get` 返回新值。

```text
initial: price-v1
before refresh interval: price-v1
before triggering read: price-v1
triggering read: price-v1
after refresh: price-v2
```

- [Caffeine 官方刷新文档](https://github.com/ben-manes/caffeine/wiki/Refresh)
- [Caffeine v3.2.3 配置 API 源码](https://github.com/ben-manes/caffeine/blob/v3.2.3/caffeine/src/main/java/com/github/benmanes/caffeine/cache/Caffeine.java)
- [Caffeine v3.2.3 发布记录](https://github.com/ben-manes/caffeine/releases/tag/v3.2.3)

如果详情页可展示暂时的旧预计送达时间，运行 [Caffeine + HTTP 热点刷新实验](../../labs/caffeine-refresh-http/README.md)，核对慢回源期间有多少并发读及实际下游次数，并检查刷新失败、硬过期和恢复时的行为。

### 搭配 Spring Cache 处理商品改价

商品详情走 [Spring Cache](#spring-cache) 和 Caffeine 读取缓存，数据库负责保存价格。改价事务提交后清掉对应商品键，再访问时查库并回填。用 [商品改价缓存实验](../../labs/spring-cache-caffeine/README.md) 核对命中、单键失效和回滚。

部署多个实例时，可通过 [Redis Pub/Sub 广播失效](../../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并)。每个订阅者收到商品 ID 后清理本机条目，用 `@Cacheable(sync = true)` 合并同实例、同商品的并发加载。

## Spring Cache

Spring Cache 是 Spring Framework 的方法级缓存抽象。应用用 `@EnableCaching` 启用，再接一个具体的 `CacheManager`。读方法可用 `@Cacheable`，写成功后用 `@CacheEvict` 清除相同的键。需要本机热点缓存时可选 Caffeine，接入步骤见 [商品改价组合](#搭配-spring-cache-处理商品改价)。[Spring Cache 注解说明](https://docs.spring.io/spring-framework/reference/6.2/integration/cache/annotations.html)

## Spring Session

相关场景：[登录会话故障与恢复](../scenarios/login-session-availability.md)。[Servlet 过滤器故障联调](../../labs/spring-session-redis-filter-outage/README.md)用真实 Spring Session 和 Redis 核对停库的 503 与恢复；下方历史 Boot/Security 例程仅验证正常共享。

Spring Session 让 Servlet 应用把 `HttpSession` 存到共享 Redis。各实例配置相同 Redis 数据库及命名空间，并使用兼容的会话序列化。浏览器通过同一服务入口转发 `SESSION` Cookie，登录身份和短时草稿可随会话在实例间读取。运行 [Spring Session + Redis](../../labs/spring-session-redis/README.md)，检查跨实例读写和退出后旧 Cookie 的响应。[Redis 会话指南](https://docs.spring.io/spring-session/reference/guides/boot-redis.html)

## Go singleflight

[单价响应过大](../scenarios/box-list-price-view.md#quote-size)时先限制解码字节数。同一 Go 进程里多个请求同时遇到商品缓存未命中时，可以用 `singleflight.Group` 按商品键合并在途查询。用 `DoChan` 等待共享结果，各调用方可以按自己的上下文停止等待，共享 HTTP 查询使用独立的超时。运行 [Go singleflight + HTTP 价格服务](../../labs/go-singleflight-price/README.md)，核对首个调用取消后其他请求仍收到结果，以及后续请求重新查询上游。[Go 包文档](https://pkg.go.dev/golang.org/x/sync@v0.19.0/singleflight) · [旧查价入口拒绝会员档](../scenarios/box-list-price-view.md#legacy-quote-scope) · [重复字段与多对象报价](../scenarios/box-list-price-view.md#quote-body) · [回包串货号](../scenarios/box-list-price-view.md#sku-echo)

同一商品的报价按身份或币种不同，就不能只按商品键合并。参见[游客与会员并发报价隔离](../scenarios/box-list-price-view.md#scoped-price-flight)，同报价范围仍可减少在途上游请求。

<a id="go-card-feed"></a>
## Go encoding/json

[同评级涨跌榜的卡价来源校验](../scenarios/card-grade-return.md#intake-contract)在写入前区分挂牌和成交，保留美元缺价与真实零。若同一记录有两份价格或状态，运行[重复字段与更正重读示例](../../labs/go-card-feed-intake/README.md#duplicate-fields)，核对整页拒绝和更正后的分类。单页实验仅用 Go 回环 HTTP 和标准库解析。多页重叠时，见[同评级入榜与冲突处理](../scenarios/card-grade-return.md#page-replay)和[Go、PyMySQL、MySQL 联调](../../labs/mysql-card-grade-return/README.md#page-replay)。 输出与独立标签按事件号关联见[Go 到 RapidFuzz 的整页核对](../scenarios/card-grade-return.md#catalog-identity)。

[卡价和实付运费不能混用](../scenarios/card-grade-return.md#paid-freight)：保留行情候选，另验同笔账单，再算含运费到手价。[Go 回环对照](../../labs/go-card-feed-intake/README.md#paid-freight)。

## RoaringBitmap

[回流定向发券](../scenarios/coupon-claim-quota.md#targeted-audience)按无符号 64 位会员号筛选候选，MySQL 负责撤回复核和额度。若退出使旧批次失效，需[一并冻结版本](../scenarios/coupon-claim-quota.md#consent-generation)。若同意来自异步消息，[先核对每位会员的授权序号](../scenarios/coupon-claim-quota.md#consent-events)，不能只按当前位图发券。对[连续但可能少了末条退出](../scenarios/coupon-claim-quota.md#consent-tail)的会员，圈选和新发都要核对独立观测。

[回流券候选人数相同却换人](../scenarios/coupon-claim-quota.md#approved-members)时可在输出前核对批准名单。还要检查排除依据时查[冻结明细](../scenarios/coupon-claim-quota.md#frozen-flags)。优惠券活动需要将回访与同意名单取交集，再剔除退款、测试和人工名单时，可用 Java RoaringBitmap 保存精确的整数集合。各输入共用同一稳定编号映射。运行 [RoaringBitmap 优惠券人群实验](../../labs/roaring-bitmap-coupon-audience/README.md)，检查重复编号去重、交集和差集，最后将名单序列化再恢复。[RoaringBitmap Java](https://github.com/RoaringBitmap/RoaringBitmap)

## H3

[配送半径内不能漏单](../scenarios/shipment-dispatch-radius.md)时，小批量逐单计算球面距离。退回后旧列表误领看[保留领取版本](../scenarios/shipment-dispatch-radius.md#preview-claim)。改址或领取后看[按批更新配送预览](../scenarios/shipment-dispatch-radius.md#radius-changes)。反复查询同批运单看[SciPy 三维索引与 H3 复核](../scenarios/shipment-dispatch-radius.md#radius-index)。需要让配送员领取整批时看[H3 与 SQLite 竞争验证](../scenarios/shipment-dispatch-radius.md#batch-claim)。[整批退回后重新领取](../scenarios/shipment-dispatch-radius.md#batch-release)需刷新候选版本。[取货确认和退回](../scenarios/shipment-dispatch-radius.md#pickup)由同库唯一终态裁决。只需局部候选时，可以用 H3 把经纬度映射到固定分辨率的网格，在中心格和邻格内找候选，再按原始坐标的球面距离筛选。运行 [H3 配送点归组](../../labs/h3-shipment-neighborhood/README.md)，核对分桶、一圈候选和距离剔除。[H3 GridDisk](https://h3geo.org/docs/api/traversal/#griddisk)

## ClickHouse

[跨片库存分段时固定来源水位](../../labs/clickhouse-distributed-product-final/README.md#segmented-watermark)：在段间推进批次时仍核对同一历史范围，不拼接不同版本。

[当前运单号显式清空](../../labs/clickhouse-versioned-shipments/README.md#tracking-clear)：用整条最新修订防止 argMax 跳过 NULL 后带回旧号。

[受影响桶精确 UV 重建](../../labs/clickhouse-visit-pv-uv/README.md#uv-bucket-rebuild)：纠错后保留无变化的状态、替换旧新作用域，再合并同版本区间集合。

**箱子访问和实付**：两侧聚合后再按箱子和日期合并；没有可验证的访问范围时保留未知。见 [旧查询误报 0 与覆盖校验](../../labs/clickhouse-box-visit-sales/README.md)，ClickHouse 22.8.5.29 实测。

**箱子分类历史**：区分按当前目录和按下单时分类；区间遗漏/重叠单列对账，不先筛历史版本。见 [分类切换与旧版本复活对照](../../labs/clickhouse-box-category-as-of/README.md)，ClickHouse 22.8.5.29 实测。

### 卡价四位小数与旧数据回填

[卡价精度场景](../scenarios/card-price-precision.md)先对照 MySQL 源和 ClickHouse 本地表，再区分独立变动额、端点精度和展示。[双库例程](../../labs/mysql-clickhouse-card-price/README.md)在 22.8 验证扩列不会恢复旧数据的小数位。写入成功仍少一位、重复或错位时，见[候选表预检与核账](../scenarios/card-price-precision.md#checked-backfill)。 源还在变时，见[提交修订号分批追平](../scenarios/card-price-precision.md#online-catchup)。

### 首页访问次数与登录人数

[已确认埋点改日期、页面或撤销](../../labs/clickhouse-visit-pv-uv/README.md#revision-rollup)：ClickHouse 22.8 实测物化增量不反算旧桶。同一事件同版本内容有歧义时，先[检查整批明细并保留旧看板](../scenarios/visit-pv-uv.md#revision-conflict)，通过后再按事件取最新事实并筛选。

[首页缺一天能补零吗？](../scenarios/visit-pv-uv.md#coverage-gate) 输入来源有独立清单时，先用 [ClickHouse 逐版本对账](../../labs/clickhouse-visit-pv-uv/README.md#coverage-gate)排除缺失、替换和多收。仅检查冲突或总行数会漏掉等量替换。上游是 MySQL 时见[独立封账和双库核对](../scenarios/visit-pv-uv.md#mysql-source-seal)。

埋点已经在 ClickHouse 时，用明细区分登录/未登录次数，按看板选择的日期区间重新算精确登录人数。[运行示例](../../labs/clickhouse-visit-pv-uv/README.md)验证跨日、匿名、重投和旧版 22.8 日期汇总标签；[场景页](../scenarios/visit-pv-uv.md)对比 MySQL 与 Redis HLL。
[首页滑屏人数与阈值](../scenarios/visit-pv-uv.md#screen-depth)：屏序号与回执身份分开，第 N 屏有记录与最深达到 N 分开。

[同名功能排序或合并](../scenarios/visit-pv-uv.md#function-scope)：ClickHouse 22.8 按入口、功能号和动作区分埋点；等价确认后才重算合并登录人数。

### 保留运单粒度再算重试率

[ClickHouse 状态数组展开](../../labs/clickhouse-shipment-array-grain/README.md)对照事件数和运单数，保留未上报的运单作分母。

- 用于明细扫描、报表和聚合查询。连接测试实例后创建 `MergeTree` 系列表，按常用过滤条件选择 `ORDER BY` 排序键，用 `INSERT` 批量写入样本，再用 `GROUP BY` 与聚合函数校验结果。排序键允许重复值。
- `ReplacingMergeTree` 在后台合并时按排序键处理重复记录，查询可能看到合并前的多版本数据。需要当前版本时明确查询口径及对应成本，并区分业务去重与插入批次重试去重。
- 追加同排序键的多版本与删除标记，比较普通查询和 `FINAL` 的结果及开销。不同数据批次用样本校验插入重试和回填的结果。[排序键](https://clickhouse.com/docs/concepts/best-practices/choosing-a-primary-key) · [ReplacingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree) · [去重策略](https://clickhouse.com/docs/concepts/features/operations/insert/deduplication)

- **按版本对账**。运行 [ClickHouse + chDB 发货金额](../../labs/clickhouse-versioned-shipments/README.md)，重放同一更正并迟到旧版本，在后台合并前后对照 `FINAL`、明细行数和金额。如果发货金额同版不一致，用[追加明细拦截出账](../../labs/clickhouse-versioned-shipments/README.md#amount-conflict-gate)，不要先去重删掉原始差异。
- **商品下架和重新上架**。运行 [ClickHouse 商品版本与下架](../../labs/clickhouse-catalog-delisting-order/README.md)，核对先选最大版本再过滤，以及 PREWHERE 错误复活迟到旧版。

- **跨分片的商品当前版本**。[两片库存核对](../scenarios/clickhouse-product-current-version.md)对照可变排序键和跨片旧版本。物化视图写入报错时，见[两片查漏与补写重试](../scenarios/clickhouse-product-current-version.md#projection-repair)。[同版冲突留存](../scenarios/clickhouse-product-current-version.md#retained-stock-evidence)用普通表保留原始事件，物化视图写替换表，防止物理合并后漏报争议。见[运行证据](../../labs/clickhouse-distributed-product-final/README.md#retained-stock-evidence)。两片在线但报表账号查少时，核对[查询限额和独立版本清单](../scenarios/clickhouse-product-current-version.md#report-limits)。未接 DTS。

### 保留价格窗口边界之外的前值

报表若计算和上一笔的差值，应补入开始前的最新价后再用窗口函数，外层只展示区间内的记录。运行 [ClickHouse 四位小数价差](../../labs/clickhouse-price-window-predecessor/README.md)，核对第一笔、同毫秒排序和真实零变化。

- **按历史报价计算发货成本**。先用供应商和货品匹配，再用 `ASOF LEFT JOIN` 取不晚于发货时间的最近一条生效成本。运行 [ClickHouse ASOF JOIN 发货成本](../../labs/clickhouse-asof-shipment-cost/README.md)，核对历史价、未来价排除、缺少成本和真实零价。[ClickHouse ASOF JOIN](https://clickhouse.com/docs/reference/statements/select/join#asof-join-usage)
- **箱子订单按最近详情归因**。按店铺、箱子与可信会员，用 ASOF LEFT JOIN 为付款找最近的合格详情，金额保留一单一次。见[关联、歧义和午夜边界实测](../scenarios/box-visit-sales-scope.md#paid-view-attribution)。 另见[跨日覆盖和报告换版](../scenarios/box-visit-sales-scope.md#closed-attribution-report)。[核对后仍有同版写入](../scenarios/box-visit-sales-scope.md#checked-attribution)时，可用[查询外部表](../../labs/clickhouse-box-visit-attribution/README.md#checked-attribution)只计算已核对的行。
- **增量汇总**。物化视图对新写入批次计算聚合状态，目标表用 `AggregatingMergeTree` 保存。查询用 `...Merge` 函数合并同组的状态。[ClickHouse + chDB 支付实验](../../labs/clickhouse-payment-rollup/README.md)验证旧数据回填、跨批次去重和按北京时间分日。会重投、改日或更正买家时，见[支付日报重建与换表恢复](../scenarios/daily-sales-day-boundary.md#payment-rebuild)。若到达的历史可能不全，先[按独立封账清单识别漏日和等额错单](../scenarios/daily-sales-day-boundary.md#payment-coverage)。 [同机两个发布进程争锁与恢复](../scenarios/daily-sales-day-boundary.md#host-publishers)另验晚到旧批。

## pgvector

商品业务数据已经在 PostgreSQL 时，可用 pgvector 在同一查询中筛选在售门店、仓库，再按余弦距离给候选排序。运行 [pgvector 相似商品实验](../../labs/pgvector-product-search/README.md)，核对三个距离为零的越范围候选从结果排除，以及同距离时按 SKU 排序。[pgvector 查询](https://github.com/pgvector/pgvector/tree/v0.8.7#querying)

## DuckDB

[分仓运费 Parquet 必填列](../scenarios/shipment-file-import.md#parquet-required-fees)：并表前逐个核验，即使空分片也要保留应有字段。

[承运商运费表重排对账](../../labs/duckdb-freight-positional-join/README.md)：POSITIONAL JOIN 总额不变仍会错归仓，先核对账户和文本运单再拼费用。有费用行号时看[同票多项与冲销](../scenarios/shipment-reconciliation-freshness.md#billing-lines)，逐项去重并按原费限制累计冲销。 [先查金额和表头](../scenarios/shipment-reconciliation-freshness.md#freight-cents)。

[实测：CSV 拒绝表与批次清单](../../labs/duckdb-shipment-csv-rejects/README.md)：容错读到部分数据不等于业务通过，要同时验证坏行、字段规则和批次计数。若总数正确却换单或错仓，查[发货 CSV 逐票核对](../scenarios/shipment-file-import.md#csv-manifest)及[同版换序和回滚实测](../../labs/duckdb-shipment-csv-rejects/README.md#csv-manifest)。

[发货报表只有表头](../scenarios/shipment-file-import.md#csv-zero-release)时，用独立封账依据区分漏传和零票。见[按版本回执取数及进程退出恢复](../../labs/duckdb-shipment-csv-rejects/README.md#zero-release)。

DuckDB 是嵌入式分析数据库，可用 SQL 直接读取 Parquet 等文件。Python 项目安装 `duckdb` 后调用 `duckdb.connect()`，将文件路径作为 `read_parquet` 的参数。使用分区目录时按同一列筛选，并在查询计划中观察读取了多少文件。[DuckDB Parquet 文档](https://duckdb.org/docs/stable/data/parquet/overview.html)

[DuckDB + Parquet 订单实验](../../labs/duckdb-parquet-report/README.md)写出两个日期的文件，验证指定日期的订单汇总和分区筛选。重导后旧文件仍在时用[整日版本发布](../scenarios/daily-sales-day-boundary.md#order-reexport)。多笔订单互换日期时按[批准清单核对两日明细](../scenarios/daily-sales-day-boundary.md#order-moves)。一单改归另一天时[同事务发布两日](../scenarios/daily-sales-day-boundary.md#order-move)。清空最后一单时[单独保留零单版号](../scenarios/daily-sales-day-boundary.md#order-empty)。

旧版订单导出缺少新版字段时，可以用 `union_by_name = true` 按列名合并，再用 `COUNT(字段)` 揭示实际覆盖率。运行 [订单结构合并实验](../../labs/duckdb-parquet-schema/README.md)，核对换序、新增列、显式 0 和 `NULL` 对报表的影响。

[Parquet 运费同名列的元、分换算](../scenarios/shipment-file-import.md#parquet-fee-unit)需要可信版次映射，不能仅按列名合计。[类型检查及真实文件对照](../../labs/duckdb-parquet-schema/README.md#fee-unit-contract)。

**首访和回流两列合报**　在 MySQL 同一快照取数，再按[发布号保存会员判断](../scenarios/dormant-user-return-payment.md#paired-release)。补录另发新版，旧版可查。只看当前结果可省去归档。

**注册第 30 天的回访人数**　[两端文件交接](../scenarios/signup-cohort-retention.md#two-source-retention)区分未交和已交零行，按指定版本检查两端齐套后再去重。见 [DuckDB 与 Parquet 实测](../../labs/duckdb-cohort-retention/README.md#evidence)。若补交改变了同日数字，按[留存发布号](../scenarios/signup-cohort-retention.md#published-retention)复核原来的分母和文件清单。注册日更正、补人或撤人后，按[注册快照版本](../scenarios/signup-cohort-retention.md#signup-version)比对同一批访问下的留存。两端账号可能重号时，按[来源和本地号查会员](../scenarios/signup-cohort-retention.md#account-map)，见[映射与旧报复核](../../labs/duckdb-cohort-retention/README.md#account-map)。 同日换绑时，查[按访问时点认定会员](../scenarios/signup-cohort-retention.md#visit-time-owner)和[错算一半的实测](../../labs/duckdb-cohort-retention/README.md#visit-time-owner)。

[按观察日切换留存来源](../scenarios/signup-cohort-retention.md#source-calendar)在导入、人数统计和发布清单中核对同一份有效期表。见[停采网页残留与三端去重实测](../../labs/duckdb-cohort-retention/README.md#source-calendar)。

**同一会员跨渠道付款时的总人数**：运行 [DuckDB 渠道去重汇总](../../labs/duckdb-distinct-buyer-rollup/README.md)，用 `GROUPING SETS` 分别按渠道和全站去重，用 `GROUPING_ID` 区分未知渠道及总计。同日退款的时间可能早于原单时，见[七日净买家发布条件](../scenarios/daily-sales-day-boundary.md#same-day-clock)。复核次日才入账的退款见[截止日冲突](../scenarios/daily-sales-day-boundary.md#cutoff-audit)。需要延长退款观察期时见[跨日时间核对](../scenarios/daily-sales-day-boundary.md#cross-day-clock)。

[销售看板的七日买家与复购](../scenarios/daily-sales-day-boundary.md#rolling-buyers)还要向前读取六天。同日多单与跨日购买分开统计，见[缺报、补交与改付款人实测](../../labs/duckdb-distinct-buyer-rollup/README.md#rolling-buyers)。退清的订单是否还算复购，见[按退款截止日核对](../scenarios/daily-sales-day-boundary.md#net-rolling-buyers)。

**历史补录后首付日期变化**：见[首次付费统计与补录场景](../scenarios/first-payment-cohort.md)；其中 MySQL 补录重算与 DuckDB 口径示例分别实测。

**首付按历史和产品分别算**　付款改归属前先查[独立审批清单](../scenarios/first-payment-cohort.md#owner-approval)。　海外源先查[夏令时回拨封批](../scenarios/first-payment-cohort.md#payment-fold)。　运行 [DuckDB 首付口径](../../labs/duckdb-first-payment-scopes/README.md)，核对先算完整历史、后筛报表日期，以及同日注册的独立统计。补录后又撤销时，按[封存批次复核两版首付](../scenarios/first-payment-cohort.md#void-as-of)。外键通过但品类或会员不对时，查[首付作废配对和旧库复核](../scenarios/first-payment-cohort.md#void-keys)。补录会员资料时让[注册日与付款使用同一批号](../scenarios/first-payment-cohort.md#signup-history)，保留旧版人数。会员发生[合并或拆回](../scenarios/first-payment-cohort.md#identity-history)时，先按所查批次映射全部原付款，再计算首付，见[六版核对](../../labs/duckdb-first-payment-scopes/README.md#identity-history)。若只有一笔付款挂错账号，见[按付款号纠正首付归属](../scenarios/first-payment-cohort.md#payment-owner)和[八批复核](../../labs/duckdb-first-payment-scopes/README.md#payment-owner)。 [全站新增按首笔品类对账](../scenarios/first-payment-cohort.md#first-product-tie)。 人数不变也可[逐人对比首付归属](../scenarios/first-payment-cohort.md#first-changes)。

**最新修订明确清空字段**：用 `arg_max_null` 保留当前状态的 NULL，并用修订号区分未上报。运行 [DuckDB 运单修订](../../labs/duckdb-shipment-cleared-label/README.md) 对照普通聚合回填旧号的结果。

### 增量事件中缺键不等于清空

[发货列表如何区分全量和增量](../scenarios/shipment-header-pagination.md#tracking-patches)取决于来源约定。增量字段只在键出现时更新。[发货 PATCH](../../labs/duckdb-shipment-patch-presence/README.md)对照缺键、显式清空与替换。若同一条报文写了两个号码，见[重复键拒收、旧表核查与重传](../../labs/duckdb-shipment-patch-presence/README.md#duplicate-tracking)。

### 按业务列名导入对账记录

`INSERT BY NAME` 对照列名而不是位置，仍要校验必填列与金额/件数单位。[实测：调整列顺序的运单暂存表](../../labs/duckdb-shipment-insert-names/README.md)。

## RapidFuzz

[固定尾号渠道](../scenarios/card-grade-return.md#title-number)先查卖家标题与标签卡号。文本相似度适合整理候选，不能替代目录身份。运行 [RapidFuzz 球星卡候选](../../labs/rapidfuzz-card-catalog-gate/README.md)，核对三个满分命中、精确版本和评级先决条件，以及未确认不挂成交价。 另查[同评级低分别名与整页挂价](../scenarios/card-grade-return.md#catalog-identity)，同身份双 ID 不能靠分数裁决。关联前先检查[同一成交号的评级标签冲突](../scenarios/card-grade-return.md#tag-conflict)。

### 日末卡价与报价缺口

[日末卡价场景](../scenarios/card-price-as-of-day.md)区分当日报价、沿用旧价、实为零元和从未有报价。[22.8 单节点例程](../../labs/clickhouse-card-closing-price/README.md)通过事件日界和接收截止取同一笔报价，暴露实际报价时间；[两版快照](../../labs/clickhouse-card-closing-price/README.md#late-quote-snapshot)实测哪些沿用日期被修订及原报表如何保留。 有同额漏卡或写入超时风险时，按[独立范围与审核稿复核](../scenarios/card-price-as-of-day.md#checked-publication)。见[隔离实例与恢复断言](../../labs/clickhouse-card-closing-price/README.md#checked-publication)。

[同号报价金额冲突](../scenarios/card-price-as-of-day.md#conflicting-quote)时不要让 `argMax` 在同一身份上任意选价；先核对来源，再发布新版。[主备报价与价龄](../scenarios/card-price-as-of-day.md#preferred-quote-source)展示主源何时可切备源。
