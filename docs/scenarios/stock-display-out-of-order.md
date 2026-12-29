# 商品下架后，旧库存消息不能让页面恢复可售

**解决什么业务问题？** 搜索结果重新出现已下架商品时，先看[索引版本与刷新](#lucene-stock)。商品下架后，Redis 收到更旧的「在售、库存 5」。它不能覆盖已收到的下架状态，也不能在缓存键消失后让商品重新显示成可售。

**建议怎么使用？** 已有 Redis 和库存事件时，在 MySQL 同事务记录带版本的状态/库存快照，Redis 用 Lua 确保状态和数量整份更新。缓存缺失只读主库回填，加载标识和版本下限拦截迟到回填；热键只在主库回填时重设有效期，以便漏掉下架消息后仍能重新核对。如果不能接受异步延迟，敏感读取直接查主库；能不能下单始终由权威库存决定。

| 方案 | 何时选 | 当前证据 |
| --- | --- | --- |
| MySQL 主库直查 | 流量可由主库承受，不能接受异步等待 | 联调验证权威库回读最新提交状态；未独立压测纯直读 |
| [SQLite 专用读连接](#sqlite-reader) | 仅限本地库存看板，导出时也要看到新提交 | 验证未读完游标与独立轮询，不涉及下架事件 |
| MySQL Outbox + Redis Lua | 商品页依赖缓存且已有状态事件，允许事件送达前的延迟 | [真实 MySQL + Redis 示例](../../labs/mysql-redis-stock-view/README.md)，另验[未收到下架消息时的过期恢复](../../labs/mysql-redis-stock-view/README.md#missed-delist)，未连接消息中间件 |
| MySQL Outbox + JetStream + Redis | 已用 JetStream 且希望代理中断后补投下架，仍允许中断时短暂看旧值 | [三组件实测](../../labs/mysql-redis-stock-view/README.md#jetstream-delist-recovery)：待发保留、真实重投、迟到旧库存不复活；非集群故障切换 |
| Memcached CAS | 已有 Memcached，防写者覆盖已有键，或[空键竞争回填](#refill-race) | [Memcached 1.6.46 独立实测](../../labs/memcached-cas-stock/README.md)；CAS 不懂事件业务版本，不作为乱序联调证据 |

## 最小接入与证据

后台变更 → MySQL 状态、版本和待发记录同一事务写入 → 消费者对 SKU 用 [Redis Lua](../../labs/mysql-redis-stock-view/stock_view.lua) 做版本核对 → 商品页只展示确认过的状态。消息旧版跳过，同版异内容对账；回填标识改掉或 SQL 快照低于已见版本就重试，不直接展示被拒的快照。

```sh
sh labs/mysql-redis-stock-view/verify.sh
```

2026-12-09 在托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46、Redis 7.4.12 通过：下架挡住旧库存；删键后旧消息不建键；在途回填读到旧值被挡，重读后才显示重新上架 2 件；旧加载标识不能覆盖新键；来源回滚不产生可读事件。未验证实际 Broker、生产商城、延迟上界或跨库；防超卖见[下单抢库存](checkout-stock-reservation.md)。

**如果下架消息一直没到**：不能只防乱序，旧热键会继续显示可售。用[固定过期后回主库](../../labs/mysql-redis-stock-view/README.md#missed-delist)，Redis 命中与异步库存更新都不延期。真实 TTL 到期后，旧消息不建键，下一次回填才见到下架。此项不证明真实 Broker 无漏发或任何生产延迟上界，不能替代交易校验。

<a id="stock-json"></a>
## 一条库存消息里同时写了 7 件和 0 件，应该展示售罄吗？

**拒绝整条快照，保留上次确认值并标记待核。** 在库存消费者接收原始 JSON 时，用独立 Jackson 解析器检测重复字段。若先转成普通 Map，重复信息可能已经丢失。先确认[货号是原始文本](#text-sku)。只有单一货号匹配、数量合法的快照才进入后续版本检查。单独的整数 0 可以表示售罄。上次确认值仅供展示，下单仍查权威库存。

[接入与实测](../../labs/jackson-stock-quantity-coercion/README.md#stock-json) · [解析及断言](../../labs/jackson-stock-quantity-coercion/Verify.java) · [执行脚本](../../labs/jackson-stock-quantity-coercion/verify.sh)。2026-12-25 本机 Jackson 3.3.0 验证坏输入保留 7 件，随后合法 0 件生效。两条各自合法的消息乱序仍按本页版本方案处理。本例未接消息队列或展示缓存。

<a id="sqlite-stock-switch"></a>
## 门店库存快照已经换库，看板仍显示旧数

先区分原库提交和整份文件切换。同一 SQLite 文件内补货可用下方专用读连接。若本地发布者用软链接切换到另一份完整库存，旧库的版本信号无法代表新库。把链接路径传给[看板轮询器](../../labs/sqlite-inventory-cache-data-version/watcher.py)，每轮解析目标，变化时重建只读连接和缓存。每版必须有独立文件名。断链或缺表显示不可用，修正链接再轮询。

[接入与输出](../../labs/sqlite-inventory-cache-data-version/README.md#sqlite-stock-switch) · [切库和恢复断言](../../labs/sqlite-inventory-cache-data-version/verify_replace.py)。2026-12-24 SQLite 3.50.4 实测 4 件切到 0 件、断链、缺表、恢复到 9 件和回切。未验多发布者或防降版，不能代替下单时的权威库存校验。

<a id="sqlite-reader"></a>
## 门店导出盘点表时，看板为什么一直是旧库存？

同一台机器上，补货已提交，看板直到导出结束才更新。先查导出和看板有没有共用 SQLite 连接。即便 `in_transaction=False`，没取完的结果仍可能保留旧快照。数据量小、偶尔看一次，单独打开短连接直查即可。频繁轮询且能容忍一个刷新周期时，让看板独占只读连接，在该连接比较变更标记。导出保留它自己的快照。

[接入与核对](../../labs/sqlite-inventory-cache-data-version/README.md#sqlite-reader) · [专用连接](../../labs/sqlite-inventory-cache-data-version/watcher.py) · [标记与读数](../../labs/sqlite-inventory-cache-data-version/verify.py) · [并行持有游标的验证](../../labs/sqlite-inventory-cache-data-version/verify_cursor.py)。运行 `python3 -B labs/sqlite-inventory-cache-data-version/verify_cursor.py`。2026-12-24，SQLite 3.50.4 WAL，导出未结束时共用连接仍为 4，独立看板读到 8。删除记录后显示缺行，重新插入 0 才显示零。只验证本地数量展示，不判断商品上下架，也不解决跨机器消息乱序。

<a id="jetstream-delist-recovery"></a>

**如果 Broker 停机时已经下架**：优先从提交的 MySQL Outbox 找未发布事件。核验 JetStream PubAck 后标记已发，重复确认须[核对原文](#stock-publish-tcp)；Redis 确认写入或明确判旧后再确认消费。Broker 恢复后按业务版本补投旧记录，不因为消息有新序号就覆盖下架。维持固定 TTL 和主库回源作为并行兜底，仍不能用缓存判断交易资格。[MySQL + JetStream + Redis 实测与命令](../../labs/mysql-redis-stock-view/README.md#jetstream-delist-recovery)。

## 多仓库存为什么不能用一个最大版本挡旧消息？

同一 SKU 的多个仓分别产生版本时，晚送达的西仓版本 3 可能仍是西仓最新，不应与东仓版本 9007199254740994 比大小。库存服务按 SKU 和仓提供绝对快照，消费者在一个 Redis 键内比较**该仓**旧版本，并原子更新仓库存与总数；页面用主库作为缺失时的降级，不能把单仓事件视为全量目录。上架状态继续使用自己的权威版本。

[MySQL＋Redis 多仓联调](../../labs/mysql-redis-stock-view/README.md#warehouse-vector) · [Lua](../../labs/mysql-redis-stock-view/warehouse_event.lua)。运行 `sh labs/mysql-redis-stock-view/verify.sh --warehouse-vector`。2026-12-11 实测两个固定仓的热键、版本大整数、重放、零量及删键后拒绝只建一仓；该热键例程不覆盖异步回填；消息代理或跨仓调拨仍未实测。若能由一个权威聚合器发布同一 SKU 的一致全量快照，也可沿用单一版本，不能混用两种版本口径。

**多仓冷键回填期间收到新事件**：除了按仓比较，还要让加载记录保存每仓已见版本。东仓已经是新版，但西仓仍比已收到的版本旧时，别发布两仓的混合旧快照。重查主库，所有仓达到下限且加载标识仍匹配，才一次发布总库存。[两阶段回填证据](../../labs/mysql-redis-stock-view/README.md#warehouse-refill) · [双库运行代码](../../labs/mysql-redis-stock-view/verify_warehouse_refill.py)。运行 `sh labs/mysql-redis-stock-view/verify.sh --warehouse-refill`；实测真实 MySQL＋Redis、旧标识拒绝和西仓落后时重查，仍不是 Broker、调拨或实际请求拥塞联调。

<a id="warehouse-repair"></a>

## Redis 多仓总数还在，西仓数量却丢了，能否继续显示或让东仓更新？

**先停用这份展示量。** 如果主库能承受流量，一次查齐两仓最直接。商品页需要恢复缓存时，事件和读请求都要校验两仓版本、数量、合计与到期时间。残缺时事件返回 `INCOMPLETE`，保留事件待重试。读端在 Lua 内重新检查再启动回填，避免迟到的修复请求删掉刚恢复的值。按新的加载标识从 MySQL 主库重新取数，任何一个仓低于期间已见版本都要重查。次数用尽或主库缺仓就返回库存暂不可确认，不能当成零库存，也不要显示被拒的结果。

[运行与结果](../../labs/mysql-redis-stock-view/README.md#warehouse-repair) · [表结构](../../labs/mysql-redis-stock-view/warehouse-schema.sql) · [事件与修复 Lua](../../labs/mysql-redis-stock-view/warehouse_event.lua) · [商品页读法](../../labs/mysql-redis-stock-view/warehouse_reader.py) · [真实字段到期与竞争断言](../../labs/mysql-redis-stock-view/verify_warehouse_repair.py) · [启动脚本](../../labs/mysql-redis-stock-view/verify.sh)

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-repair
```

2026-12-17 在 macOS arm64 联调 MySQL 8.0.46、Redis 7.4.12。让西仓数量字段单独过期，东仓事件不再误报成功。两个读者得到同一加载标识，西仓归零后拒绝回填旧合计 7，重查才发布 4。缺仓与两仓全零分别验证。仅限固定两仓的商品页展示。完整但陈旧的快照另查[旧 RDB 恢复](#rdb-old-stock-recovery)，整笔调拨查[调拨一致性](#warehouse-transfer)。没有验证消息代理确认、动态仓或下单扣减。

<a id="jetstream-lost-puback"></a>

## JetStream 已保存下架事件，但 Worker 没收到发布确认

Outbox 保留原记录与事件 ID；下一 Worker 同 ID、同内容复投，收到有效发布确认才标记已发，重复确认先核对原消息。在 Broker 去重窗口里可能直接返回原序号，窗口过后同一事件仍会以新序号投递。Redis 必须继续按业务版本和内容区分重放、过期和冲突；固定 TTL 不续期。不是靠 Broker 序号防旧库存，也不是消费 ACK 超时。

[MySQL＋JetStream＋Redis 实测与命令](../../labs/mysql-redis-stock-view/README.md#jetstream-lost-puback) · [运行代码](../../labs/mysql-redis-stock-view/verify_jetstream.py)。回环实测独立连接收到了真实 PubAck 但不交给发布 Worker，窗口前后复投均不改变已下架结果；未模拟 TCP 断链或集群失败。

<a id="rdb-old-stock-recovery"></a>

## Redis 恢复了旧 RDB，没到期的商品又显示能买

Redis 的业务版本也会随 RDB 回退；此前成功处理过下架，不代表恢复后能靠同一键继续挡旧消息。受控恢复先阻断旧缓存读取，把新缓存代号保存在 Redis 之外，切到新前缀后只读主库回填。[MySQL＋Redis RDB 恢复实测](../../labs/mysql-redis-stock-view/README.md#rdb-old-stock-recovery)验证旧快照会再显示 3 件，更新代号后新读恢复下架；不是多实例在线切换、Sentinel/Cluster 切换或下单超卖验证。

<a id="warehouse-transfer"></a>

## 同一笔跨仓调拨为啥让页面库存短时跳高或跳低？

若两仓必须在同一提交点完成，逐仓事件即使用独立版本也不能保证合计的一致性。同一 MySQL 事务扣/加两仓并保存 SKU 完整展示快照，由 Redis 单键原子替换一版。不是让两个独立仓自行使用全局版号；真正的跨库、在途库存和实际物流也不能直接套用。

[MySQL＋Redis 实测](../../labs/mysql-redis-stock-view/README.md#warehouse-transfer) · [建表](../../labs/mysql-redis-stock-view/transfer-schema.sql) · [断言](../../labs/mysql-redis-stock-view/verify_transfer.py)：7＋3 调拨到 3＋7，拆两条先后会看到 6 或 14；整版保住 10，乱序和竞争时不改回旧仓分配。

<a id="stock-publish-tcp"></a>
## 下架发布时断线，或同一消息 ID 指向另一份库存

**解决什么业务问题？** MySQL 已下架，重试却收到重复确认，页面还显示在售 7 件。

**建议怎么使用？** 有 JetStream 时，用原 ID、原正文补发。遇到重复确认，先按序号取回消息并核对主题、ID 和正文。未送达会新增一条，已保存且内容一致只需补记成功。内容不同或无法读回时保留待发。只需最终刷新时可用固定 TTL 加主库回源。购买资格仍查权威状态。

若错误快照已经入缓存，先暂停普通发布器，敏感读取转主库。在锁内确认状态未变后，发布更高版本的权威快照。旧事件再来会被拒绝。原冲突仍需隔离或人工裁决才能恢复常规调度。

运行 `sh labs/mysql-redis-stock-view/verify.sh --jetstream-tcp`。2026-12-16 在 macOS arm64 联调 MySQL 8.0.46、JetStream 2.15.3、Redis 7.4.12，验证存入前后两次真实回环断线、同号异内容拒绝误记、升版纠正及旧事件重放。未验证多发布者自动隔离或集群切换。

[步骤和输出](../../labs/mysql-redis-stock-view/README.md#stock-publish-tcp) · [运行入口](../../labs/mysql-redis-stock-view/verify.sh) · [发布器](../../labs/mysql-redis-stock-view/verify_jetstream.py) · [断线测试](../../labs/mysql-redis-stock-view/verify_disconnect.py) · [库存事务](../../labs/mysql-redis-stock-view/verify.py) · [发布表](../../labs/mysql-redis-stock-view/jetstream-relay.sql) · [缓存判旧](../../labs/mysql-redis-stock-view/stock_view.lua)

<a id="warehouse-roster-switch"></a>

## 仓库加入或退出可售范围，商品页应该读哪一版总库存？

可售仓清单和数量一起发布到 MySQL。每个新页面请求读主库版号，再查只属于该版的 Redis 合计；旧请求晚回填也写旧键。缺仓数量属于未确认，合法库存 0 要由完整清单核对。

[运行与实测](../../labs/mysql-redis-stock-view/README.md#warehouse-roster-switch) · [表结构](../../labs/mysql-redis-stock-view/warehouse-roster.sql) · [发布及读取](../../labs/mysql-redis-stock-view/roster_view.py) · [换仓、回滚、回填和零库存断言](../../labs/mysql-redis-stock-view/verify_roster.py)。MySQL + Redis 验证东/西仓 10 切到西/北仓 5，迟到的旧版不写坏新版；未验结算和线上吞吐。

<a id="warehouse-version-retention"></a>

## 旧仓库版本能删了，怎么办才不被迟到回填重新建出来？

**建议：** 新请求先从 MySQL 主库取得活动版号，只读该版缓存。需要主动回收时，Redis 先原子提高最低可缓存版号并删除本次旧键，Lua 读写都检查它；接着在 MySQL 删除确认不再活动的版本。不使用 Lua 的路径不能同时写这套键。仅靠固定 TTL 也能最终收敛，但无法保证旧键删完不再被慢请求建回来。

1. 在回收 Worker 锁 SKU 版本根行，用主库当前活动版核对边界，不删当前版。Redis 最低版号不随展示键过期，也不能由读者用手上旧版初始化。[Lua](../../labs/mysql-redis-stock-view/roster_retention.lua)把检查、写入或推进边界放到同一次执行，旧请求即使已算出原合计也不能越过门禁。
2. MySQL 同一事务删旧版本的仓数量和仓集合。[回收代码](../../labs/mysql-redis-stock-view/roster_retention.py)先立 Redis 门禁再删 SQL；SQL 回滚不降低 Redis 门禁，按原版本重试即可。版号 3 仍可读完整的零库存。已经拿到 RR 快照的旧请求能结束，但不再回填；没拿到旧快照又找不到行时，按当前版重试或返回库存未确认，不能当零。持有历史报告或需要长期读老版本时，应先有留存约定，本例不提供通用版本回收策略。
3. 最低版号缺失时不读不写 Redis，只回源；恢复后由主库活动版重新建门禁。旧 RDB 可能连最低版号一起回滚，须先切独立代号或阻断旧缓存，见[旧 RDB 恢复](#rdb-old-stock-recovery)，不是本轮失键测试。

```sh
sh labs/mysql-redis-stock-view/verify.sh --warehouse-retention
```

[MySQL＋Redis 实测与范围](../../labs/mysql-redis-stock-view/README.md#warehouse-version-retention) · [验证脚本](../../labs/mysql-redis-stock-view/verify_retention.py)。例程按 SKU 逐版回收，未验集群、跨区域、Redis 回档与 SQL 删除同时发生、长读吞吐或下单扣减。

<a id="refill-race"></a>
## 库存展示键失效，两个任务都查了库存，还要再减一次吗？

不要重放扣减。已有 Memcached 且能接受短时旧值时，在展示层收到 `cas NOT_FOUND` 后，回源取已包含本次扣减的完整数量，调用 [refill](../../labs/memcached-cas-stock/verify.py)。`add` 返回 `NOT_STORED` 就重新读键。再次缺失时限次回源，仍失败显示未知，不能用零代替。

2026-12-25，Memcached 1.6.46 双连接实测，先写 8 时迟到的 9 无法覆盖，反过来先写 9 时更新的 8 也无法纠正。[构建命令](../../labs/memcached-cas-stock/build-and-verify.sh) · [两种顺序与恢复证据](../../labs/memcached-cas-stock/README.md#refill-race)。数量来自固定输入，未接 MySQL。下架后不能接受旧值时，敏感读直接查主库。异步展示需要防乱序时比较上面的 MySQL Outbox + Redis Lua 方案，承担事件投递与版本管理成本。

<a id="dictionary-replay"></a>
## 库存消息缺字典，找回字典后还能补放吗？

本地看板接收每仓每 SKU 的完整快照时，按消息指定的 Zstandard 字典解码，再由 SQLite 比较库存版本。下架也保留版本。旧字典可以承载更新的库存，不能拿字典编号排序。没有权威基线时暂停展示并回源，库存增减量不能直接跳过中间版本。

[接入、命令和证据](../../labs/zstd-stock-event-dictionary/README.md#dictionary-replay) · [消费入口](../../labs/zstd-stock-event-dictionary/replay.py) · [字典轮换与争写](../../labs/zstd-stock-event-dictionary/verify.py)。2026-12-26，Zstandard 1.5.7 与 SQLite 3.50.4 本地文件联调，未接消息队列或 Redis。共享页面缓存仍按本页主库与 Redis 方案选型。

<a id="stock-row"></a>
## 库存看板切库后数量是文字，或同一 SKU 出现两行

单仓每个 SKU 一条整数余额时，在 StockWatcher.poll 切换缓存前拒绝重复余额和非整数。异常时显示不可用并告警。缺行显示未找到，零库存显示售罄。分仓或批次明细先按业务范围汇总，不能任选首行。可控写端优先约束唯一键与数量类型，读端检查用于防止历史库或外部快照结构漂移。

[读取逻辑](../../labs/sqlite-inventory-cache-data-version/verify.py) · [切库回归](../../labs/sqlite-inventory-cache-data-version/verify_replace.py) · [接入与 SQLite 3.50.4 实测](../../labs/sqlite-inventory-cache-data-version/README.md#stock-row)

<a id="lucene-stock"></a>
## 搜索服务重开索引后，旧库存消息让已下架商品重新出现怎么办？

本机 Lucene 串行写入时，用[带版本的下架文档](../../labs/lucene-nrt-stock/src/test/java/io/github/middlewarelab/lucene/StockVersionTest.java)保留判断依据，展示查询过滤下架状态。若只是旧读者还看到之前的库存，检查[搜索器刷新与提交](../../labs/lucene-nrt-stock/src/test/java/io/github/middlewarelab/lucene/InventoryRefreshTest.java)。若读的是 Redis 缓存，改看本页主库回填路径。

[操作步骤、命令与证据](../../labs/lucene-nrt-stock/README.md#delist)（2026-12-29，Lucene 9.12.3）。重开后旧消息和同版冲突均未恢复展示，更新版本才重新上架。未验多写者或消息系统联调。

<a id="text-sku"></a>
### 数字货号把同名文本 SKU 误改为售罄怎么办？

要求文本货号时，在绑定原始消息时拒绝数字与布尔值，再比较货号并检查版本。旧展示保留待核，合法文本货号仍允许整数 0。2026-12-30，Jackson 3.3.0 实测原逻辑误收三种类型，修复后均保留 7 件。见[配置与证据](../../labs/jackson-stock-quantity-coercion/README.md#text-sku)、[解析与断言](../../labs/jackson-stock-quantity-coercion/Verify.java)和[运行脚本](../../labs/jackson-stock-quantity-coercion/verify.sh)。仅验 JVM 内快照，消息隔离与回查另行接入。
