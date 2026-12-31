# 商城 SKU 补价格时，推荐页最低价为什么变成 0 元？

**解决什么业务问题？** 老 SKU 扩字段后默认商城价 0、默认上架。一旦提前关联到 SPU，即使另一件实际卖 ¥19.99，推荐页只按上架算最低价也会显示 ¥0。

**建议怎么使用？** 将「价格已确认发布」与「是否上架」分开。MySQL 只对关联到该 SPU、仍上架、已发布的 SKU 取 `MIN`。有意发布的零价可保留（前提是产品规则允许）；完全没有可显示价格时保留 `NULL`，接口不要转成零。若查库已正确，但清缓存后旧价又出现，见[按列表版本缓存](#price-cache)。

| 方案 | 适用与取舍 | 证据 |
| --- | --- | --- |
| 只按上架取最低价，或过滤所有 0 | 前者会混入未定价 SKU；后者只适用于确认禁用零价的系统，但仍不能代替发布状态 | [反例实测](../../labs/mysql-sku-price-publication/README.md) |
| 离线仓库整版计价 | 终端保留完整价表，接受离线期间无法获得新价 | [LMDB 原子切换与旧版拒绝](#offline-release) |
| 发布标志 + 版本化回填 + 已发布集合取最低价 | 对已有零价默认的表，不用先区分零的来源就能让未完成的行不参加展示；须安排旧价确认和读写切换 | [MySQL 实测与命令](../../labs/mysql-sku-price-publication/README.md) · [测试代码与查询](../../labs/mysql-sku-price-publication/verify_price.py) |
| 列表发布版本 + Caffeine 本地缓存 | 多次读同一份公开列表，所有写入都能推进版本。减少重复聚合，写者会争用版本行 | [迟到回填、版本丢失与并发改价](#price-cache) |
| 按 SKU 批量缓存，补价时复核版本 | 每页商品组合多变，仍要整页同版。命中项能复用，缺项批量查，需额外读版本并在缺失时争锁 | [Caffeine + H2 切版与回滚](#bulk-price-version) |
| 限时公开价按来源截止缓存 | 截止前承诺不变，展示单项即可。回源完成和交付时均须验证，过期时暂不展示 | [Caffeine 与回环 HTTP](#timed-price) |
| 使用可空的新商城价，并发布时联合校验上架 | 新表或能改读写契约时可避免用 0 作占位符；仍要定义草稿、版本与权威价格 | 本例未验证可空字段迁移，不能假定旧客户端能读空 |

接入位置：发布服务把 SPU 关联、商城价、上架状态和版本一笔写入；回填仅填「仍待确认且版本未变」的 SKU；推荐列表从已发布集合取价。排队回填影响 0 行就重新读版本，不能盲换版本强写。商品报价与库存结算是不同检查；会员券排序见[列表按当前访客报价](box-list-price-view.md)。

`sh labs/mysql-sku-price-publication/verify.sh` 在 MySQL 8.0.46 真实扩列和行锁等待中复现：¥19.99 不被占位 0 压低，明确发布的 ¥0 保留，未定价为 NULL，旧回填无法覆盖更新价 ¥17.49。无生产价格迁移、MyBatis/DTO 映射、缓存或结算联调。

<a id="nullable-price-page"></a>

## 价格升序翻页，真正的 0 元在前、未定价在最后

先聚合，再按「是否无价 → 实际价格 → SPU ID」排序。用带类型的游标分别处理有价和无价，别把空价转成零或用一个普通的价格区间跨过去。要求跨页一致时固定报价版本；同一实时 SQL 无法约束两次请求之间的发布顺序。

[SQL、运行命令及前后对照](../../labs/mysql-sku-price-publication/README.md#nullable-price-page) · [可运行代码](../../labs/mysql-sku-price-publication/verify_page.py)。MySQL 8.0.46 实测真正零价和无价分别保留、同价不丢、续页跨进无价区；发布变价后的实时游标可能重漏，同一只读快照保持原结果。未验分布式快照、真实 API 或性能。

<a id="nullable-price-dto"></a>

## 推荐接口区分真正免费和未定价

**建议**：MySQL 返回可空 DECIMAL，Java 用可空 BigDecimal，不将 NULL 读成基础类型零。展示 DTO 单独表达 `UNPRICED` 与 `PRICED`；若 API 约定显式 null，独立保护该字段免被全局非空过滤。已有客户端不应直接换金额字段类型。

[接入、命令及验证范围](../../labs/mysql-sku-price-publication/README.md#nullable-price-dto) · [聚合 SQL](../../labs/mysql-sku-price-publication/display-price.sql) · [Java/Jackson 代码](../../labs/mysql-sku-price-publication/PriceResponse.java)。真实 MySQL 8.0.46、Connector/J 8.4.0、Jackson 3.3.0 验证 ¥19.99、免费 ¥0.00 和未定价 null；价格发布提交后才可见，下架恢复未定价。未验 HTTP、现有 MyBatis/前端映射或缓存。

<a id="offline-release"></a>
## 离线仓库重连后，旧价表晚到又把价格改回去了

只有需要离线整版查价时才考虑本地 LMDB。终端导入器在写事务内先核对版本再切换，读端一次业务固定一份快照。低版拒绝，同版逐项比对，缺项、重复或同号异价保留原价。若是在线列表回填旧值，改查[版本缓存](#price-cache)。本地副本不能替中心确认成交价。

[接入及输出](../../labs/lmdb-warehouse-price-generation/README.md#offline-release) · [导入器](../../labs/lmdb-warehouse-price-generation/publish.h) · [并发和重传](../../labs/lmdb-warehouse-price-generation/verify_release.c) · [原快照示例](../../labs/lmdb-warehouse-price-generation/verify.c)。获取 LMDB 0.9.36 源码后执行 `sh labs/lmdb-warehouse-price-generation/verify.sh /path/to/lmdb`。2026-12-24 本机实测 v11 残留键冲突时仍读 v10，两线程导入 v12 和 v13 后重开读 v13。仅验证两个固定货号，未联调中央发布服务。

<a id="restored-quote"></a>

### 售后终端恢复整库后，价签金额都对，能直接开退货单吗？

**业务指定必须用本单批准版时，先从备份之外取得有效批准清单。** 旧库的生效指针和明细可能一起回退。即使两项价格碰巧相同，旧版也不能证明本次计价依据。仅要求显示最近一次完整快照时，可沿用[普通整版读取](#offline-release)。按原订单实付退款时，应回查订单结算明细，不用今天的价表推算。

在 [approved_for_quote](../../labs/lmdb-warehouse-price-generation/publish.h) 核准版号及两项整数分，同一读事务内取价。缺批准、版号不同或金额不符就暂停。补齐经批准的整包后重新开读事务，不能沿用旧快照或缓存上次通过的判断。

[执行步骤和输出](../../labs/lmdb-warehouse-price-generation/README.md#restored-quote) · [回档断言](../../labs/lmdb-warehouse-price-generation/verify_release.c) · [验证脚本](../../labs/lmdb-warehouse-price-generation/verify.sh)。2026-12-25 本机 LMDB 0.9.36 实测 v9 备份和未获本单批准的 v15 均被挡住，恢复 v14 后可计价。仅验证固定双货号，外部批准确认为测试输入。

<a id="missing-active"></a>
## 仓库离线价格明细仍在，为什么重启后又接受了旧包？

如果当前版指针丢失，把终端当作新库会放过从未写入本机的低版本。LMDB 导入器在同一写事务中检查专用价库，缺指针且非空时停止导入。暂停新计价，按独立批准清单核对全部明细后再恢复指针。整库回档仍需外部版本依据。

2026-12-24 本机实测 LMDB 0.9.36。运行 `sh labs/lmdb-warehouse-price-generation/verify.sh /path/to/lmdb`。删除指针后 v8、v14 都被拒绝，v13 明细未变。按测试清单恢复并重开后，v8 被拒、v13 重放、v14 生效。未验证真实审批或断电。[命令和验证](../../labs/lmdb-warehouse-price-generation/README.md#missing-active) · [导入器](../../labs/lmdb-warehouse-price-generation/publish.h) · [恢复断言](../../labs/lmdb-warehouse-price-generation/verify_release.c)

<a id="price-cache"></a>
## 商城刚改价，清完推荐页缓存怎么又变成了未定价？

**解决什么问题？** 商品从无价变为 17.49 元。清掉缓存、新查询填入 17.49 后，早先开始的查询才返回，覆盖同一个键。下架时也可能把已撤下的价格填回来。

**建议怎么使用？** 如果直接聚合能满足请求量，沿用[已发布最低价查询](../../labs/mysql-sku-price-publication/display-price.sql)。若同一份公开列表被反复读取、聚合开销明显，而且每次请求可以读主库的一行版本，则按列表发布版本缓存。每个请求以首次读到的已提交版本为准。在途请求可以完成旧版，新请求不能命中旧版。

1. 发布服务在一个 InnoDB 事务中同时修改 SKU 和[列表版本](../../labs/mysql-sku-price-publication/generation.sql)。单条 SKU 的版本用来拒绝过期编辑。不同 SKU 可以同时为第 1 版，取全表最大值会漏掉发布。
2. 推荐服务在同一个可重复读事务中先读版本，命中 Caffeine 就跳过聚合，未命中才在同一连接取价。事务提交后只按读到的版本缓存不可变结果。[读取与发布代码](../../labs/mysql-sku-price-publication/PriceCache.java)复用[可空价格 DTO](../../labs/mysql-sku-price-publication/PriceResponse.java)，下架后无价仍为显式 null，合法零价仍为 0.00。
3. 所有影响价格和展示范围的写入都得一并推进版本。做不到时优先直接查库。版本行不可用时暂停读写并核账，不用旧缓存兜底。会员价还要区分[访客和权益](box-list-price-view.md)，结算时另行核价。

在非 root 的 macOS arm64 上准备 JDK 21、Python 3 和 pip、curl、tar、shasum 及下载网络，从仓库根执行[脚本](../../labs/mysql-sku-price-publication/verify.sh)。

```sh
sh labs/mysql-sku-price-publication/verify.sh --cache
```

**2026-12-16 实测**　MySQL 8.0.46、Connector/J 8.4.0、Caffeine 3.3.1、Jackson 3.3.0。旧请求晚填 null 后，新请求仍命中 17.49。两个发布者同时修改不同 SKU，第二个在列表版本行上等待。两笔提交后列表从第 5 版升至第 7 版，两处改价都保留。见[测试数据与启动方式](../../labs/mysql-sku-price-publication/verify_dto.py)、[并发断言](../../labs/mysql-sku-price-publication/VerifyPriceCache.java)及[完整输出、回滚与恢复边界](../../labs/mysql-sku-price-publication/README.md#price-cache)。仅覆盖单 JVM、单主库和固定公开列表，未验多实例、读副本、回档、真实客户端或结算。

<a id="atomic-spu-move"></a>

## 批量迁移 SKU 时一起发布关联、价格和列表版本

两个 SPU 的 SKU 互换且改价时，逐件提交会在中间暴露错误最低价。后台发布入口把同一批写入放在一个 InnoDB 事务内，按预期版本更新 SKU；任何一行冲突都回滚，全部成功才推进列表版本。推荐服务从同一个快照读取价格与版号，结算仍须另行核价。

[实测、接入和命令](../../labs/mysql-sku-price-publication/README.md#atomic-spu-move) · [运行脚本](../../labs/mysql-sku-price-publication/verify-batch.sh) · [测试代码](../../labs/mysql-sku-price-publication/verify_batch.py)。MySQL 8.0.46 验证逐件发布短暂显示 20.00/7.00，整批发布从 5.00/7.00 直接切到 8.00/9.00，第二行过期整批回滚且旧号重放不升版。未验证多写者、大批量和生产缓存。

<a id="staged-listing-release"></a>

## SKU 分批写完，怎样让推荐价格整版切换？

**写到不对外的完整草稿，核对预期行数及精确内容，然后只切换一个公开版号。** 页面按同一版查关联与最低价；少行、等量错 SKU 或另一发布抢先改基线都不能切。小批优先用[原表一个事务](#atomic-spu-move)，不用复制全量目录。

[分批、封版、切换和核对命令](../../labs/mysql-sku-price-publication/README.md#staged-listing-release) · [DDL](../../labs/mysql-sku-price-publication/staged-release.sql) · [业务入口](../../labs/mysql-sku-price-publication/staged_release.py) · [MySQL 联调断言](../../labs/mysql-sku-price-publication/verify_staged_release.py)。MySQL 8.0.46 实测旧 500/700 分，不暴露草稿；新 800/900 分、NULL 与 0 一次可见。指针真实争锁、回滚与旧读视图已验；未验发布流水线、线上缓存、历史清理或规模性能。

<a id="negative-price-cache"></a>

## 报价 503 被缓存成无价，恢复后为什么正常零元也不显示？

**只缓存明确的缺价结论，别缓存上游故障。** 对已有 JVM 本地缓存的公开价格查询，成功金额包括 0，专用报价接口确认无价才用短期限缓存，503/超时保持暂不可用。读取缺价不续期。发布后若不能容忍短暂无价，使用[版本隔离](#price-cache)或不缓存缺价。

2026-12-19 真实 Caffeine 3.3.1 与回环 HTTP 两次对照：把 503 误记为空会挡住随后真实 ¥0.00；正确路径下次回源回到零元；确认 404 期满后回源 ¥17.49。未验生产接口、跨节点或并发发布。[依赖、接入、运行](../../labs/caffeine-public-price-negative-cache/README.md) · [回环 HTTP 与缓存断言](../../labs/caffeine-public-price-negative-cache/Verify.java)。

<a id="price-inflight-rollback"></a>
## 回源期间墙钟回拨，已过期的促销价或缺价还在展示

若请求前时钟可信、报价承诺截止前不变，用[请求前后两次采样](../../labs/caffeine-public-price-negative-cache/TimedPrice.java)。从发请求前算起扣除单调耗时，再与响应时墙钟算出的剩余寿命取小值。到期就暂不展示，不能当成免费或未定价。若起始时钟不可信，先核实时间来源。允许提前撤价时另查[发布版本](#price-cache)。

[运行与证据](../../labs/caffeine-public-price-negative-cache/README.md#price-inflight-rollback) · [回归脚本](../../labs/caffeine-public-price-negative-cache/verify.sh)。2026-12-25 OpenJDK 25、Caffeine 3.3.1 和回环 HTTP 实测，注入请求中回拨，过期价和过期缺价均被拒，真实零元到期后可重新取价。未验跨节点时钟同步。

<a id="timed-price"></a>
## 限时商品价已经过期，为什么缓存查不到，列表却刚拿到了旧价？

**解决什么业务问题？** 公开促销价在 HTTP 回源期间到期，或选中缓存值后在组装列表时到期。即使过期条目已不可查，也要阻止这次请求展示旧金额。价格到期表示需要重新确认，不能据此宣布未定价或免费。

**建议怎么使用？** 只要报价端承诺截止前有效，商品服务可以按 SKU 缓存。加载完成时拒绝迟到结果，交付列表项时再次核对绝对截止和本地剩余寿命。任一到期就报暂不可用。旧请求只条件删除自己读到的值，新请求可正常回源。明确缺价也受来源截止约束，普通 404 不算缺价。若允许提前撤价，需[按发布版本读取](#price-cache)。若只是覆盖写后沿用旧寿命，查[单条报价更新](../../labs/caffeine-quote-validity/README.md)。[结算重新核价](#checkout-price-read-view)另行处理。

- 运行 `sh labs/caffeine-public-price-negative-cache/verify.sh`。[依赖、接入与逐步核对](../../labs/caffeine-public-price-negative-cache/README.md#timed-price) · [加载和交付检查](../../labs/caffeine-public-price-negative-cache/TimedPrice.java) · [运行脚本](../../labs/caffeine-public-price-negative-cache/verify.sh)。
- 2026-12-22，macOS arm64、JDK 21.0.5、Caffeine 3.3.1 与回环 HTTP 实测。对照首次返回 1290 分，随即查缓存却未命中。双重检查拦住迟到价，下次查到有效 0 分。旧线程恢复时拒交过期的 0 分，保留并发装入的 1749 分。只验单 JVM 服务端交付前的检查，未验浏览器展示和多节点同步。

<a id="checkout-price-read-view"></a>

## 下单锁到了新价格版本，金额为什么还是旧的？

MySQL REPEATABLE READ 的普通 SELECT 可继续读旧快照，锁定读取的却是最新状态。一张报价不能用新版本号配旧价。原地更新价时，发布端先锁版本根行，同一事务切换；确认端也先锁该根行并锁读必要明细，核对已确认的版本和金额。不一致就重新报价。

[接入](../../labs/mysql-sku-price-read-view/README.md) · [DDL](../../labs/mysql-sku-price-read-view/schema.sql) · [真实 MySQL 双连接断言](../../labs/mysql-sku-price-read-view/check.py) · [运行](../../labs/mysql-sku-price-read-view/verify.sh)。反例把版本 2 标成 ¥12；旧版与拼版均不落确认，正确版本 2 为 ¥15。本实验不含实际结算或锁超时。

若顾客已受理但回包丢失，再下单前先区分原请求重试：[Java + MySQL 调价与原单回执](checkout-stock-reservation.md#sku-reprice-replay)核对同键只扣一次库存。

<a id="sku-price-edit-intent"></a>

## 运营只改备注，不传价格为什么会把已发布价清空？

如果这条编辑接口支持撤价，未传表示保留、JSON null 表示撤价、合法整数 0 表示明确零价；先查路径是否存在，再看原类型，不能用一个可空数字兼任。按 SKU 锁定读并核对预期版本，旧请求不会覆盖新版。撤价后读端仍[区分未定价与零](#nullable-price-dto)。

[接入及命令](../../labs/mysql-sku-price-edit/README.md) · [JSON 路径及类型 SQL](../../labs/mysql-sku-price-edit/decode.sql) · [MySQL 事务和断言](../../labs/mysql-sku-price-edit/check.py) · [启动](../../labs/mysql-sku-price-edit/verify.sh)。2026-12-21 实测备注保留 1299 分，随后撤价为 NULL，设置后为 0；旧版本及坏值不能覆盖。未接运营 HTTP、缓存或权限系统。

<a id="bulk-price-version"></a>
## 商品列表只发一次批量明细查询，为什么 A 还是旧价，B 已是新价？

**解决什么业务问题？** 页面复用已缓存的 A，只查漏掉的 B。两件同批涨价后，按 SKU 缓存能拼出旧 A=4900 分和新 B=6200 分。数据库从没发布过这个组合。

**建议怎么使用？** 公开商品列表每次选的 SKU 不同、部分命中多且要求同版时，按[库代次](#price-generation)、目录版本和 SKU 批量取价。先读权威版本，缺项查询前再加锁核对。版号变化时放弃全部旧命中，整页最多重试一次。所有改价都要在同一事务先锁定并递增目录版本。无法统一写入口或改价频繁时优先直接读一致快照。固定列表重复聚合看[整页缓存](#price-cache)，确认下单需[另行核价](#checkout-price-read-view)。

- [列表入口与批量加载](../../labs/caffeine-bulk-product-prices/src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePage.java) · [建表、改价、竞争与恢复](../../labs/caffeine-bulk-product-prices/src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java) · [依赖与结果表](../../labs/caffeine-bulk-product-prices/README.md#bulk-price-version)。从仓库根执行 `./mvnw -B -ntp -f labs/caffeine-bulk-product-prices/pom.xml clean test`。
- 2026-12-22 在 macOS 26.5 arm64 用 OpenJDK 17.0.16、21.0.5，Caffeine 3.3.1 和 H2 2.5.252 实测。读者等待发布事务，提交后为 5900、6200，回滚后为 4900、5200。连续两次切版时停显，新请求恢复。撤价、合法零分和缺行可区分。版本丢失或明细查询失败不交付半页。
- 每次都需读版本，批量补价会争同一行锁。仅验单目录、单 JVM、多连接与合成数据，未验跨分片、多个应用进程或生产列表。访客权益不同要另看[会员价与排序](box-list-price-view.md)。

<a id="refresh-source-version"></a>

## 最新报价已读到，下一次缓存刷新为什么降回旧价？

**解决什么问题？** 刷新读到落后副本，正常返回的 ¥149 覆盖已知新版 ¥219。用返回是否成功做门禁还不够。

**建议怎么使用？** 对同一范围验证发布代次：低版或同版内容冲突拒绝刷新，不延长旧值的缓存期限；过期冷读必须走权威端或验证可信的版本下限。业务绝对截止还要独立校验。 [Caffeine 实测](../../labs/caffeine-quote-refresh-version/README.md) · [最小 loader](../../labs/caffeine-quote-refresh-version/Verify.java)。只测单 JVM 和模拟来源，不代表复制、并发发布或锁价。

<a id="tracking-reconnect"></a>

## Valkey 已改价，追踪连接断过以后为什么还命中旧价？

**解决什么问题？** 断线期间没有失效推送，重连也不补过去的通知。若本地值留存，Valkey 为 ¥219 时应用仍可能命中 ¥199。

**建议怎么使用？** 发现失效通道断开就停止本地命中并清空关联缓存，重新启用追踪后再回填；恢复前按业务要求直读或标不可用。 [Valkey RESP3 实测](../../labs/valkey-tracking-reconnect-price/README.md) · [实际断线及 push 断言](../../labs/valkey-tracking-reconnect-price/check.py)。只测单节点、明确断线和顺序恢复；不保证网络静默失联检测、并发回填或生产驱动。

<a id="price-generation"></a>
## 价库切换后也叫第 1 版，商品列表还能用旧缓存吗？

切库时若保留 Caffeine，先给替换库分配从未用过的代次。列表服务用代次、版号和 SKU 取价，补价前在同一连接锁定并复核前两项。有变化就丢弃整页再试一次。无法保证代次唯一时，停用旧缓存并直接查可信库的一致快照。

[接入、命令和实测](../../labs/caffeine-bulk-product-prices/README.md#price-generation) · [批量读取](../../labs/caffeine-bulk-product-prices/src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePage.java) · [切库断言](../../labs/caffeine-bulk-product-prices/src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java)。2026-12-26，Caffeine 3.3.1 与 H2 2.5.252 双内存库实测，未演练生产灾备。

<a id="map-full"></a>

## 仓库终端价库映射满了，退货能先用新价吗？

若要求按新批准版开单，先停该版计价。LMDB 写入报 `MDB_MAP_FULL` 时，[导入器](../../labs/lmdb-warehouse-price-generation/publish.h) 中止事务。旧快照可展示，不能据此批准新单。若业务允许旧版，仍须[按该单的批准清单核对](#restored-quote)。

单进程排空读写事务，确认空间预算再增大映射，重发完整批准包。若其他版本抢先生效，遵循[版本裁决](#offline-release)，拒绝低版，隔离同版异价。新读事务核对通过后再恢复计价。

2026-12-26，LMDB 0.9.36 单进程实测，v695 失败时 v694 完整，扩容后 v695 生效一次，重开核准。未验磁盘写满。[构建命令与证据](../../labs/lmdb-warehouse-price-generation/README.md#map-full) · [容量断言](../../labs/lmdb-warehouse-price-generation/verify_capacity.c)

<a id="price-key"></a>
## 商城列表按小写 SKU 查得到记录，为什么缓存页却漏价？

数据库可能忽略大小写，而 Java 缓存按字符串精确匹配。目录要求使用原始编号时，让批量查询同时返回请求编号和库内编号，逐对比较。不一致就拒绝整页，核对商品主数据后用正确编号重试。不能把错误当成撤价或免费。若业务允许别名，应先用权威映射统一编号，避免擅自转换大小写合并不同商品。

[加载器](../../labs/caffeine-bulk-product-prices/src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePage.java) · [混合请求与恢复断言](../../labs/caffeine-bulk-product-prices/src/test/java/io/github/middlewarelab/caffeinebulk/PublishedPricePageTest.java) · [接入、命令和联测证据](../../labs/caffeine-bulk-product-prices/README.md#price-key)

<a id="map-resized"></a>
## 仓库价库扩容后另一进程读不到新价

**解决什么业务问题？** 导入端已切换新版，退货开单进程却在开启读事务时收到 MDB_MAP_RESIZED。沿用上次查价可能按旧版退款。

**建议怎么使用？** 同机共享 LMDB 目录时，在退货计价入口暂停放行，确认本进程所有事务和映射引用已释放，再[采用已提交的映射大小](../../labs/lmdb-warehouse-price-generation/verify_resize.c)，新开事务[核对批准版和每件商品分值](../../labs/lmdb-warehouse-price-generation/publish.h)。仅核价成功才能继续。无法排空时停单并受控重启后复核。写端容量不足另看[导入扩容](#map-full)。

2026-12-31，LMDB 0.9.36 在 macOS arm64 两个单线程进程实测，旧版和一分钱差异均拦截。[构建命令和输出](../../labs/lmdb-warehouse-price-generation/README.md#map-resized)。未验多线程协调或真实退款。
