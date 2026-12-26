# 商品批量改名后，为什么搜旧词还会返回新标题？

**解决什么业务问题？** 运营把商品 101 从 `USB charger` 改成 `compact adapter`，搜 `charger` 却还能看到 101 的新标题。修复时既要去掉误命中，又要保留确实叫 `desk charger` 的 102，并且下一批导入不能再写坏索引。

**建议怎么使用？** 新搜索正确但导出仍旧时先查[列表游标](#fresh-export)。如果商品主表在 SQLite，先查主表、真实 `MATCH` 结果和导入 SQL。使用外部内容 FTS5 时，行号来自索引，显示的标题来自主表。确认是替换式写入漏删旧词后，先让所有导入路径按稳定商品 ID 做 UPSERT，再从核实过的主表重建索引并核对。只改以后的写法无法清理历史残留。若主表也回到旧值，先看[来源版本与删除记录](#source-revision)。

## 先确定搜索语义

| 业务要求 | 选择和代价 | 已验证范围 |
| --- | --- | --- |
| 标题加权后仍有描述命中 | [Tantivy 单词限定标题](#title-scope)，放弃描述召回 | 2026-12-26，Python 绑定 0.27.0 本地索引 |
| 调价后标题消失或筛价与排序不符 | Lucene 按 SKU 重建整份商品文档。需能取得同版标题与价格 | [字段丢失、恢复和重放](#price-document) |
| 本地目录按词或短语搜，商品改名与索引一起提交 | SQLite FTS5 外部内容表加触发器。查询用索引，需要维护写入路径和存量一致性 | [初始化和普通改名](../../labs/sqlite-fts5-product-index/README.md)于 2026-12-03 在 SQLite 3.50.4 实测。2026-12-15 用同版本复跑，并验证[替换误命中、纠正和恢复](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair) |
| 小目录按字面找标题里的连续字符 | 用 `instr(title, ?) > 0` 直接查主表，省去同步，代价是扫描和区分大小写。切换查询语义前要让调用方知情 | [同次对照](../../labs/sqlite-fts5-product-index/verify_import.py)中，搜「充电器」能找到「轻便充电器」。默认 FTS5 短语查询在这条样本上无命中。2026-12-17 在 SQLite 3.50.4 单独复跑，未和 Lucene 联调 |
| 同一类目的一件商品有不同叫法 | Lucene 在查询时展开等价短语。需有一致分词和可靠类目，另行验收别名 | [中文别名、误命中与撤回](#category-aliases) |
| 商品与包装同时有不同叫法 | Lucene 在已选类目内展开指定商品和紧邻包装。前提是所有组合都等价，其他商品仍按原包装词查询。 | [双组查询与局部撤回](#product-package-aliases) |
| 九种商品和包装搭配里只批准三种互认 | 在选定类目内，仅对清单中的完整问法展开。换索引前逐条重验。 | [部分组合与误召回](#selected-aliases) |
| 普通装、旅行装、充电器各有独立等价问法 | Lucene 按组展开，整版切换，需逐组维护并核对货号。 | [多组清单与局部撤回](#grouped-aliases) |
| 按价格继续浏览首次命中的所有商品 | 单机 Lucene 固定读者，以价格和唯一 SKU 续页。新搜索才看到新价格 | [命中数、改价翻页和游标过期](#lucene-pages) · [两个买家共用副本的截止时间与回收](#lucene-shared-expiry) |
| 商品搜索进程退出，仍要续看首屏时的价格 | 同机保留已提交的 Lucene 目录和服务端游标。需要额外磁盘，不适合强制实时撤价 | [重启与重投第二页](#lucene-restart-pages) |
| Java 本地目录按中文词组查标题，同时按完整 SKU 定位 | Lucene SmartCN 短语与 SKU 精确字段分开。更换索引端分词需按完整目录重建和验收 | [中文分词切换与回退](#analyzer-cutover)、[卡片正确但误召回](#postings-check)、[单机重启选版](#restart-selection)、[同机多进程发布](#local-publishers) |
| 独立站内搜索，还要过滤类目、可售状态和[价格排序](#strict-price-order) | [Meilisearch 商品列表](../../labs/meilisearch-storefront/README.md)按 SKU 异步写入，等任务成功后查。需另行处理源库同步和索引延迟 | 1.58.0 于 2026-11-24 验证筛选、排序和缺货更新。未与此 SQLite 库联调，也未验证替换导入修复 |

**先区分症状。** 同样的商品有多种写法，先看[按类目展开别名](#category-aliases)。旧词命中已改名的商品，要检查写入与索引一致性。只有中文片段搜不到，先比较完整标题、分词和子串语义。若错的是下架后的可售状态，另查[库存展示防乱序](stock-display-out-of-order.md)。

## 从导入到验收

以下三步适用于 SQLite FTS5，Java 分词切换见[Lucene 方案](#analyzer-cutover)。

1. 现有表为 `products(id INTEGER PRIMARY KEY, title TEXT NOT NULL)`。首次接入用[建表与触发器](../../labs/sqlite-fts5-product-index/index.sql)关联主键与索引行号，回填历史行。商品导入使用 [import_titles](../../labs/sqlite-fts5-product-index/product_titles.py)，有冲突时更新主表。触发器先移除旧词再写新词，整批一起提交。每个 ID 在批内只出现一次时，紧接着重放相同批次不会再次写入。
2. 搜索框走同一模块的 `search_titles`，默认把输入作为短语。对照主表与新旧词命中的 ID，运行[带外部内容核对的检查](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)。发现不一致时暂停使用可疑结果，保留原库和导入记录，核实数据源、触发器和所有写入端。
3. 确认主表可信且修好写入后，在维护窗口调用 `rebuild_index`。提交前执行 `rank=1` 检查。遇到写入竞争或提交繁忙，先确认已退出本次事务，待冲突解除后有界重试。重新连接再查主表和新旧词，均符合预期后开放搜索。

在仓库根用 Python 3.11+ 和启用了 FTS5 的 SQLite 运行。两条命令分别用隔离的临时文件库验证[历史回填与改名回滚](../../labs/sqlite-fts5-product-index/verify.py)和[替换导入与修复](../../labs/sqlite-fts5-product-index/verify_import.py)。

```sh
python3 -B labs/sqlite-fts5-product-index/verify.py
python3 -B labs/sqlite-fts5-product-index/verify_import.py
```

[完整断言](../../labs/sqlite-fts5-product-index/verify_import.py)让 101 从 `compact adapter` 再改成 `bright lamp`，证明只改写法仍残留 `charger`。最终 `charger=[102]`、`lamp=[101]`、`adapter=[]`，主表不变。[实测输出与官方说明](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)记录 macOS ARM64、Python 3.13.7 与 SQLite 3.50.4。

以上接口假定商品 ID 固定、导入有序。同批多行同 ID 按输入顺序更新，旧批次晚到可能改回旧标题。需要版本判断时用下节独立入口。

<a id="source-revision"></a>

## 商品改名又被旧批次改回，删除的商品也重新出现了怎么办？

**解决什么业务问题？** 101 已经从 `compact adapter` 改成 `bright lamp`。迟到的旧文件又把主表改成了 `compact adapter`，此时索引和主表完全一致。重建只会继续索引旧标题。

**建议怎么使用？** 先比对权威来源、主表和搜索结果。若主表已是新标题、只有旧词误命中，按上面的索引修复流程处理。若主表本身退回旧值，先从可信快照恢复。在单一来源能给每件商品提供递增版本、事件带完整标题的前提下，改用版本导入。若所有写入端都能保证有序，原 UPSERT 的维护成本更低。不同渠道各自编号时要先确定仲裁规则。能按商品指定供稿方时见[多供应商标题切换](#supplier-authority)。

1. 在导入入口停写并核对全量快照和历史删除记录。已启用单源版本的旧库先[核对现有数据并升级](#version-guards)。用[版本表](../../labs/sqlite-fts5-product-index/versions.sql)保存每件商品最后接受的版本。删除时保留版本和空标题，防止旧改名把它重新插入。普通空标题不能触发删除。
2. 业务批次调用 [import_versioned_titles](../../labs/sqlite-fts5-product-index/versioned_titles.py)，由同一事务更新版本、主表和 [FTS5 触发器](../../labs/sqlite-fts5-product-index/index.sql)维护的索引。旧版跳过，同版同文重放，同版冲突整批回滚。写入繁忙后整批重试并重读版本。读者若仍在旧快照中，要结束读事务再查。
3. 仓库根运行 `python3 -B labs/sqlite-fts5-product-index/verify_versions.py`。核对 `lamp=[101]`、`charger=[102]`，以及删除后旧批次没有恢复 101，更高版本明确恢复才搜到 `camera=[101]`。见[业务断言](../../labs/sqlite-fts5-product-index/verify_versions.py)、[版本、命令与输出](../../labs/sqlite-fts5-product-index/README.md#source-revision)和 [Mac 固定版本复跑脚本](../../labs/sqlite-fts5-product-index/verify_macos.sh)。

2026-12-15，SQLite 3.50.4、3.51.3 分别验证回滚日志模式的版本导入与提交竞争。最终脚本的多连接 WAL 测试在 3.51.3 通过。未验跨设备复制、来源版本生成、删除记录清理、大目录在线重建。

<a id="version-guards"></a>

## 已有版本表，为什么旧程序还会把删掉的商品重新导入？

**解决什么业务问题？** 版本表仍写着新标题或删除记录，主表却被旧工具的普通 UPSERT 改回去。此时 FTS5 与主表一致，重建仍会显示错误商品。若主表正确、只有旧词误命中，回到[索引修复](#从导入到验收)。

**建议怎么使用？** 同一台机器上多条写入路径共用单源目录时，停掉旧任务，备份后按[当前来源快照核对和升级](../../labs/sqlite-fts5-product-index/README.md#version-guards)。[当前普通入口](../../labs/sqlite-fts5-product-index/product_titles.py)取得写锁后拒绝混用。[单源初始化和增量入口](../../labs/sqlite-fts5-product-index/versioned_titles.py)用三个持久触发器检查旧程序直接写入的商品行。合法改名、删除或恢复先推进来源版本。提交繁忙先回滚再有界重试，基线不符先查来源。多家各自编号时看[供稿归属](#supplier-authority)。

在仓库根用 Python 3.11+、启用 FTS5 的 SQLite 运行 `python3 -B labs/sqlite-fts5-product-index/verify_cutover.py`。2026-12-19 在 Mac arm64 用 SQLite 3.50.4 和 3.51.3 [实测切换、回滚与重开](../../labs/sqlite-fts5-product-index/verify_cutover.py)。旧库改错后仍搜到 101 的旧标题和已删 103，升级拒绝。核实修复后只搜到新版 `lamp=[101]`，`camera=[]`。提交遇忙不留半套触发器。3.50.4 另验[旧进程跨切换继续写入](../../labs/sqlite-fts5-product-index/README.md#version-guards)，两次违规写均失败。限离线切换、默认启用触发器的本地小目录，不能阻止直接改版本表或禁用触发器。

<a id="supplier-authority"></a>

## 多个供应商各自从 1 编号，切换供稿方后搜索标题该听谁的？

**解决什么业务问题？** 商品 101 的标题已决定从甲的 `USB charger` 换成乙的 `compact adapter`。甲的第 900 版与乙的第 1 版没有共同的时间顺序。直接取最大编号会让乙的标题无法上线，主表和索引却仍能通过一致性检查。

**建议怎么使用？** 对能明确选择一家供稿方的小型目录，按商品和供应商分别保存最新完整标题或删除状态，只有当前供稿方更新搜索。切换需确认双方内容。若上游已统一版本，采用[单源版本导入](#source-revision)更简单。没有可信归属或公共顺序时先保留争议数据，不能自动认定哪家最新。

1. 停掉旧写入，核实商品映射和来源全量快照。用[供稿状态与归属表](../../labs/sqlite-fts5-product-index/supplier_titles.sql)和[初始化、导入与切换](../../labs/sqlite-fts5-product-index/supplier_titles.py)建立独立的多源目录。导入端按可信来源分批，复用[版本校验](../../labs/sqlite-fts5-product-index/versioned_titles.py)、[写事务与搜索](../../labs/sqlite-fts5-product-index/product_titles.py)和[FTS5 触发器](../../labs/sqlite-fts5-product-index/index.sql)。供应商身份和审批权限由业务服务核实。
2. 候选改名不影响现有搜索。保存 `preview` 的原始审核内容，审批通过后调用 `transfer`。写事务中重核归属代次、双方版本和标题，任一变化就拒绝旧审批。当前供稿方删除时保留删除版本，不自动回退到候选。提交繁忙回滚后用原审批有限重试，结果未知先重新核对。
3. 运行 `python3 -B labs/sqlite-fts5-product-index/verify_suppliers.py`。见[业务断言](../../labs/sqlite-fts5-product-index/verify_suppliers.py)、[Mac 固定版本脚本](../../labs/sqlite-fts5-product-index/verify_macos.sh)和[接入代码、查询与输出](../../labs/sqlite-fts5-product-index/README.md#supplier-authority)。

2026-12-16，Mac ARM64、SQLite 3.50.4 和 3.51.3。切换后 `adapter=[101]`、`charger=[102]`，甲的第 901 版不能覆盖乙。验证了删除后重建、同名升版、切走再切回、整批回滚和提交繁忙。限本地文件库和合成数据，未实测供应商接口、审批系统或跨机同步。

<a id="supplier-guards"></a>

## 已经切换供应商，旧程序还能把商品标题写回去怎么办？

**解决什么业务问题？** 商品归乙供稿后，旧连接直接改回甲的标题，主表与搜索结果一起错，索引检查却能通过。若只是甲继续正常投稿，先核对[供稿归属和审批代次](#supplier-authority)。若只有一套来源编号，选择[单源保护](#version-guards)。

**建议怎么使用？** 共用 SQLite 文件的多源目录应先停旧写入、备份，用各家最新完整状态和审批记录离线核对，再用[升级入口与四个触发器](../../labs/sqlite-fts5-product-index/supplier_titles.py)约束商品表。新库初始化自动安装。已有 ID 的替换写、错供稿改名、改号、无删除依据的下架或旧标题复活会被拒绝。正常导入和交接先维护供稿状态，再同步主表和 FTS5。没有可信快照时暂停升级，仅重建索引无法纠正供稿归属。不能据此鉴别供应商身份。

运行 `python3 -B labs/sqlite-fts5-product-index/verify_supplier_guards.py`，见[独立连接断言](../../labs/sqlite-fts5-product-index/verify_supplier_guards.py)和[输入、失败处理与实测输出](../../labs/sqlite-fts5-product-index/README.md#supplier-guards)。2026-12-23，Mac arm64、SQLite 3.50.4。新库和旧库升级后，递归触发器开、关各拦截 10 种旧写，`adapter=[101]`、`charger=[102]`。升级提交繁忙回滚到 0 条保护，重试为 4 条。当前供稿方仍可删除并重新上架。限同机合成数据，未测在线迁移、改表权限或外部审批服务。

<a id="category-aliases"></a>

## 搜「充电宝」怎样同时找到「移动电源」，又不把保护套一起带出来？

**解决什么业务问题？** 用户选中充电设备类目，搜索「快充充电宝套装」。同款可能写「快充移动电源套装」或「快充PowerBank套装」。需要保留快充、套装和词序，保护套类目的同名商品不能混入。输入精确 SKU 时，`0007` 和 `7` 仍各指一件。

**建议怎么使用？** 如果索引已有 SmartCN 标题、精确类目和 SKU 字段，只在指定类目查询时展开已核准的别名。用同一读者核对完整 SKU 集合，规则可撤回，无需改写这份索引。若缺类目字段或写入分词不同，先[补数据与重建](#analyzer-cutover)。仅有英文 USB C 和 Type C 两种短语时可看[原始英文实验](../../labs/lucene-query-synonyms/src/test/java/io/github/middlewarelab/lucenesynonyms/QuerySynonymsTest.java)。若输入只是任意片段，先考虑上方的子串查询。

1. 使用 JDK 21、[Lucene 依赖](../../labs/lucene-query-synonyms/pom.xml)和固定的 `IndexSearcher`。在商品查询服务中调用 [TitleAliases](../../labs/lucene-query-synonyms/src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java)。`title` 先检查原分词位置，再对指定类目展开短语，按精确类目过滤。`sku` 单独走精确查询。类目来自可信的商品数据。
2. 搜「快充充电，宝套装」时，直接展开会跨过逗号留下的位置间隔，误命中三件连续标题。示例拒绝带位置间隔的查询，调用方应提示改写。连续短语不保证整条标题相等，不能靠词距替代类目。
3. 同一实例串行发布。验收用业务确认的完整命中集，多读一条检查多余结果。坏规则保留原版，同号同正文重试不重复切换，同号改正文被拒。撤回提交下一版，已有查询仍可按原规则执行。见[同号竞争、撤回及误命中对照](../../labs/lucene-query-synonyms/src/test/java/io/github/middlewarelab/lucenesynonyms/TitleAliasesTest.java)。

在仓库根执行下方命令，核对[接入示例和输出](../../labs/lucene-query-synonyms/README.md#category-aliases)。

```sh
./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test
```

2026-12-18 在 macOS arm64、OpenJDK 21.0.5、Maven 3.9.11、Lucene 10.6.0 实测。11 件合成商品中，单搜「充电宝」「移动电源」或「powerbank」各命中同 7 件。加上前缀「快充」和后缀「套装」后，启用前各命中一件，启用后都命中 `[0007, 7, P3]`，撤回后「快充移动电源套装」恢复为 `[7]`。另复跑同版英文短语实验。上述单组示例限单实例内存规则和最多 6 个分析后词项。重启需重新发布，未验跨机同步、热换读者或真实商品召回率。

<a id="product-package-aliases"></a>

## 搜「快充充电宝套装」如何也找到「快充移动电源组合装」？

**解决什么业务问题？** 商品名和包装名分别有三种写法，用户只输入其中一种组合。只展开商品名会漏掉其他包装。全类目都展开「套装、组合装、Kit」又会把不等价的「充电器 Kit」带进「充电器套装」的结果。

**建议怎么使用？** 如果运营确认指定商品的九种组合都等价，且包装紧跟商品名，用 [TitleAliases.publishPair](../../labs/lucene-query-synonyms/src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java)。把商品名与包装的完整短语写进同一份查询词典。单搜包装和其他商品沿用原词。只有商品名变化时选[单组规则](#category-aliases)。仅部分组合等价时看[完整问法清单](#selected-aliases)。任意词序、跨品牌消歧或输入要按任意子串匹配时，不能直接套用。

1. 商品检索服务复用 SmartCN 标题、精确类目和 SKU 的固定索引。用 `title` 做短语查询，`sku` 仍查原号。单搜「套装」不扩成 Kit。中间插入「旅行」不触发包装替换。连写 `PowerBankKit` 是一个词，不能保证命中有空格的标题。
2. 发布时逐一核对全部组合的 SKU 集合，另加真实连写、无结果和相邻商品对照。分词后词项跨组重叠、超过 6 个词项或结果不符均保留旧版。相同版号与两组原文重放不重复切换，变化后递增一版。仅撤回包装就用下一版 `publish` 重新发布商品名，全部撤回才用 `disable`。已构造的查询仍读旧规则。
3. 用 JDK 21 和 [Lucene 10.6.0 依赖](../../labs/lucene-query-synonyms/pom.xml)，在仓库根运行 `./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml -Dtest=PairedAliasesTest clean test`，核对 [5 项测试及样本](../../labs/lucene-query-synonyms/src/test/java/io/github/middlewarelab/lucenesynonyms/PairedAliasesTest.java)与[接入代码及实际输出](../../labs/lucene-query-synonyms/README.md#product-package-aliases)。

2026-12-18，macOS arm64、Corretto 21.0.5、Maven 3.9.11、Lucene 10.6.0。20 件合成商品、同一内存索引。启用前各命中 1 件，只启用商品名各 3 件，成对启用后九种问法各命中同九件。「快充充电器套装」从全类目扩展时的两件恢复为仅 `charger`。同版竞争只发布一套。未验重启恢复、跨机同步、真实流量召回率或排序。

<a id="selected-aliases"></a>

## 商品名和包装有九种搭配，只批准其中三种互认，怎么搜？

**解决什么业务问题？** 搜「快充充电宝套装」要同时找到「快充移动电源组合装」和「快充PowerBank Kit」。只替换商品名同样返回三件，却多出 B1、C1，漏掉 B2、C3。若把两组别名两两组合，全部九件都会出现。

**建议怎么使用？** 如果运营能列清一个类目下的等价问法和各自应命中的原始 SKU，就在查询入口使用 [TitleAliases.publishSelection](../../labs/lucene-query-synonyms/src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java)。先核对每句，再核对合并结果和不应扩大的问法。清单外仍走普通短语搜索。同一类目有多个互不相通的清单时，改用[分组发布](#grouped-aliases)。若所有搭配等价，选[两组展开](#product-package-aliases)。若无法确定等价范围，先保留原词查询。

1. 在已有 SmartCN 标题索引上按类目绑定查询服务。三个原始问法各自命中 0007、B2、C3，发布后搜其中任一个都应命中这三件。「快充充电宝组合装」仍只命中 7。验收比较完整货号，保留前导零。
2. 在仓库根用 JDK 21 按[依赖](../../labs/lucene-query-synonyms/pom.xml)运行 `./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml -Dtest=SelectedAliasesTest clean test`。查看[五项测试](../../labs/lucene-query-synonyms/src/test/java/io/github/middlewarelab/lucenesynonyms/SelectedAliasesTest.java)和[接入代码、输出、官方资料](../../labs/lucene-query-synonyms/README.md#selected-aliases)。
3. 同版同内容可重试，撤一条用下一版完整清单。换索引先用 `recheckSelection` 核对候选目录。若混入保护套，保留旧服务，修正归类后重验。完整问法限制的是触发展开，标题仍可包含其他词。

2026-12-18，macOS arm64、JDK 21.0.5、Lucene 10.6.0，实测单 JVM 内存索引 20 件及增加一件后的切换、版本竞争和撤回。未验多组并存、跨机发布、重启恢复或线上相关性。

<a id="grouped-aliases"></a>

## 旅行装上了新别名，为什么普通装搜不到了，合在一起又搜错款？

**同一类目有多组互不相通的问法时，按组构造短语查询，整版发布。** 先后提交两份[单组清单](#selected-aliases)，后一份会替换前一份。把两组并成一组，普通装与旅行装都会命中五件。只有商品名和包装的任意搭配都成立，才选[组合展开](#product-package-aliases)。若同一货号真的要同时属于两组，先明确商品关系和检索规则，本例会拒绝。

1. 在已有 SmartCN 标题和精确类目、货号字段的查询服务中，调用 [TitleAliases.publishSelections](../../labs/lucene-query-synonyms/src/main/java/io/github/middlewarelab/lucenesynonyms/TitleAliases.java)。提供组名、每句原始输入与原词应命中的完整 SKU 集合，另给不应扩大的对照。清单外保留普通短语搜索。
2. 只撤旅行装就用下一版提交其余两组。已生成的旧查询仍用旧规则。换索引先用 `recheckSelection` 核对全部组，哪怕只少了一个旅行装货号也要停下核对。商品能否展示或下单仍须单独校验。
3. 用 JDK 21 从仓库根执行 `./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml -Dtest=GroupedAliasesTest clean test`。见[接入和实际输出](../../labs/lucene-query-synonyms/README.md#grouped-aliases)及[六项断言](../../labs/lucene-query-synonyms/src/test/java/io/github/middlewarelab/lucenesynonyms/GroupedAliasesTest.java)。

2026-12-20 在 macOS arm64 用 Lucene 10.6.0 实测。普通装、旅行装、充电器分别命中 3、2、2 件，撤回旅行装后分别是 3、1、2 件。仅验单 JVM 内存索引与显式切换。未验跨机同步、重启恢复或线上相关性。

<a id="analyzer-cutover"></a>

## 中文商品换分词后只搜到新款，怎样避免老款漏搜和回退后已删商品重现？

**先检查写入和查询是否用同一套规则。** 标题相同，只给新商品改用 SmartCN，按单字和按词查询可能各漏一部分。Java 单机服务若能拿到完整商品快照，且能同时保留两个目录，建议在新目录全量重建，验收后一起切换读者和查询分析器。代价是额外空间与验收时间。只查完整 SKU 直接用精确字段；想找任意字符片段，优先比较上方的主表子串方案。主表本身被旧批次覆盖时先查[来源版本](#source-revision)。

1. **同步与发布**　在 [TitleCatalog](../../labs/lucene-smartcn-catalog-title/TitleCatalog.java) 中接收权威目录版本和每件商品的完整标题。`build` 把 SKU 原样保存，标题按目标规则索引。`install` 对照提交元数据、每个 SKU、展示标题、[倒排词项与位置](#postings-check)和已知短语命中集，切换前再核对源快照和发布代次。单看文档数会漏掉重复 SKU 顶替其他商品的问题。
2. **查询与恢复**　在一次 `read` 内做短语和精确查询。规则切换时，在途请求可用旧视图完成。源数据推进后拒绝让新请求读过时目录，期间应提示暂不可用。旧计划不能重复切换，结果不明时先核对 `serving`。要回退规则，必须用最新数据上的旧规则目录。
3. **验收**　仓库根运行[验证入口](../../labs/lucene-smartcn-catalog-title/verify.sh)。见[依赖和接入代码](../../labs/lucene-smartcn-catalog-title/README.md#analyzer-cutover)、[分词与 SKU 对照](../../labs/lucene-smartcn-catalog-title/Verify.java)、[磁盘切换与回退](../../labs/lucene-smartcn-catalog-title/VerifyCutover.java)。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh --cutover
```

2026-12-17 在 macOS arm64、JDK 21.0.5、Lucene 10.6.0 实测。混写时标准分词只找到老 SKU，SmartCN 只找到新 SKU。全量重建后 14 件商品中「苹果手机」命中 12 件，「三星手机」只命中改名的 `000123-3`。精确 SKU 保留前导零，回退规则后已删的 `000123-2` 仍然查不到。这组测试限单 JVM 和合成目录，未测多机追平和生产分词效果。

<a id="postings-check"></a>
## 商品改名后卡片和 SKU 都对，抽查也通过，为什么旧词还能搜到它？

**建议怎么使用？** 单机 Lucene 小目录在切换和重启时，用可信商品快照逐件核对真正可搜的词和位置。比如 `007` 改名为「旅行背包」，`009` 仍叫「蓝牙耳机」。验收应当分别只命中 `007`、`009`，不能要求旧词全站零命中。两件商品搜反时，两个结果数甚至都正确。

- 如果所有老款都在换词典后漏搜，先查[索引和查询规则是否一致](#analyzer-cutover)。此处针对展示字段已更新、少数商品写入的检索内容却有误。抽查业务短语成本低，能发现规则不合预期，无法排除未抽到的商品串词。SQLite FTS5 的[替换与重建](../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)走另一条修复路径。
- 在 [TitleCatalog.View.validate](../../labs/lucene-smartcn-catalog-title/TitleCatalog.java) 里先按完整货号定位唯一商品，校对展示编号与标题，再用目标分词器重算快照标题。逐段排除已删文档，按商品核对 SKU、词项、次数和位置。保留业务短语抽查，避免写入与验收共用同一条错误规则时一起通过。
- 热切换和 [CatalogRelease](../../labs/lucene-smartcn-catalog-title/CatalogRelease.java) 发布都在替换前拒绝异常。只有源快照仍一致，旧的健康视图才可继续服务。若 [CURRENT](#restart-selection) 已经指向坏目录，重启和同号重放均拒绝。固定最新快照和获批分词规则，在全新目录重建，按[同机发布锁](#local-publishers)发布下一版。竞争失败先重读指针和源版本，不能覆盖赢家。

从仓库根目录用 JDK 21、curl 和 SHA-256 工具运行 `sh labs/lucene-smartcn-catalog-title/verify.sh --postings`。[脚本](../../labs/lucene-smartcn-catalog-title/verify.sh)拉取并校验 Lucene 10.6.0。[故障样例](../../labs/lucene-smartcn-catalog-title/VerifyPostings.java)应输出九次 `PASS blocked`，新进程确认 `旅行背包=[007], 蓝牙耳机=[009], 7=0, gone=0`。见 [2026-12-22 本机实测、配置和开销](../../labs/lucene-smartcn-catalog-title/README.md#postings-check)。全量校验占用内存并延长启动与发布耗时，未验证大目录时延或跨机一致性。

<a id="restart-selection"></a>

## 商品搜索发布到一半进程退出，重启后怎样避免已删商品重新出现？

**解决什么业务问题？** 新分词索引已经提交，但发布者没有收到成功回执。磁盘上还留着改名前的目录。服务需要知道哪版可以开放搜索，重复发布也不能把新结果覆盖掉。这里的删除指从可搜索快照移除 SKU。如果下架后仍可搜索，只是页面又显示有货，应查[库存展示防乱序](stock-display-out-of-order.md)。

**建议怎么使用？** 单机且可以暂停源数据变化时，让唯一发布者把发布号、完整商品快照版本、规则和目录名一起写入 `CURRENT`。启动只打开记录指定的目录，再用独立的最新快照、已知中文短语和精确 SKU 验收。代价是保留多份目录和启动时全量核对。只做进程内热切换可用[上一节](#analyzer-cutover)。若权威商品标题本身已回退，先查[导入批次](#source-revision)。

1. [构建任务](../../labs/lucene-smartcn-catalog-title/TitleCatalog.java)每次生成独立目录。[发布与启动入口](../../labs/lucene-smartcn-catalog-title/CatalogRelease.java)在验收后原子替换指针。替换前退出仍选原发布，替换后回执丢失可按同一请求重试。旧号或同号不同目录会被拒绝。
2. 服务启动先 `recover` 后接流量。索引中的源版本落后、短语不符或指针丢失时保持未就绪。指针缺失要人工核对发布记录。指针可信而索引损坏时，按最新数据重建、递增发布号，再重启核对。
3. 在仓库根运行 `sh labs/lucene-smartcn-catalog-title/verify.sh --restart`。见[依赖、接入代码和实测输出](../../labs/lucene-smartcn-catalog-title/README.md#restart-selection)、[分进程脚本](../../labs/lucene-smartcn-catalog-title/verify.sh)与[中断及故障断言](../../labs/lucene-smartcn-catalog-title/VerifyRestart.java)。

2026-12-17，macOS arm64、JDK 21.0.5、Lucene 10.6.0。替换前后强停分别恢复第 2 版标准分词、第 3 版 SmartCN。换入标错分词的索引被拦截，重建第 4 版后「苹果手机」只命中 `000123-1`，「三星手机」只命中改名的 `000123-3`，已删除的 `000123-2` 仍查不到。这组重启用例只测单机串行与小目录，未测掉电、多节点、并发发布或全量回档。

<a id="local-publishers"></a>
## 两个进程同时发布商品索引，会不会都成功，最后又换回旧分词？

**解决什么业务问题？** 定时重建和人工重试都看到第 1 版，各自准备发布第 2 版。一个目录采用 SmartCN，另一个采用标准分词。每次都原子替换 `CURRENT`，仍可能让慢任务覆盖先发布的目录。商品已经改名或删除时，还得防止旧快照重新上线。

**建议怎么使用？** 如果所有发布任务在同一台机器、同一个本地目录内运行，让初始化、升级和重试共用根目录的 `publish.lock`。同一时刻只允许一个发布者检查并替换指针。若调度层已保证唯一发布者，沿用[重启选版流程](#restart-selection)即可。只切换同一 JVM 的查询视图，参考[进程内热切换](#analyzer-cutover)。多台机器各自持有本地锁无法协调发布。

1. 用 [TitleCatalog.build](../../labs/lucene-smartcn-catalog-title/TitleCatalog.java) 在独立目录建索引。审批时记录发布号、商品快照版本、分词规则和目录名，保留不可变候选与原始请求。同一发布号的选择须由业务审批，抢到锁不代表获准变更。
2. 让发布任务调用 [CatalogRelease.publish](../../labs/lucene-smartcn-catalog-title/CatalogRelease.java)。取得锁后重读 `CURRENT`，再从权威来源取最新完整商品快照，核对每个 SKU、标题、分词和探测查询。数据必须保持稳定直到替换完成。验证占用锁的时间越长，其他发布者越容易遇到忙。
3. 锁忙时保留原请求，退避后有限重试。若另一个目录已占用同号，停止重试并核对审批。不要自动递增发布号。收到结果前进程退出时，先核对当前指针和实际命中，再决定是否重试。锁文件可以留下，不要手动删除。
4. 重启使用 `recover` 验收当前发布，再开放搜索。已打开的读者不会自动跟随指针。若仍读到删除前的源版本，先保持未就绪，再从最新快照重建。

使用 JDK 21、curl、SHA-256 工具、支持文件锁和原子替换的本地文件系统，在仓库根运行以下命令。

```sh
sh labs/lucene-smartcn-catalog-title/verify.sh --publishers
```

2026-12-17 在 macOS arm64、OpenJDK 21.0.5、Lucene 10.6.0 上[实测多个 JVM 竞争](../../labs/lucene-smartcn-catalog-title/VerifyPublishers.java)。未加锁时第 2 版被同号覆盖。共用锁时只有 SmartCN 请求切换成功。下一次发布被强停后按原请求接续，第 3 版改回标准分词，精确 SKU 保留前导零，已删除的 `000123-2` 仍无命中。见[接入代码、输出和边界](../../labs/lucene-smartcn-catalog-title/README.md#local-publishers)与[运行脚本](../../labs/lucene-smartcn-catalog-title/verify.sh)。未验证网络盘、跨机选主、断电持久性或源数据与指针同时回退。

<a id="mysql-title-projection"></a>

## MySQL 商品已删，Meilisearch 不应被晚来的改名信号复活

旧信号只用来唤醒，不作为当前文档内容。由一个串行发布者重读 MySQL 的标题版本或删除标记，等索引任务成功才记录实际应用的版本。失败或没记下成功回执时从源表重扫：商品已删就发删除，不重放旧改名内容。小型本地目录若能和 FTS5 同事务，仍优先用前面的同库方案。

[运行与效果](../../labs/meilisearch-storefront/README.md#mysql-title-projection) · [表结构](../../labs/meilisearch-storefront/mysql-projection.sql) · [事务、索引补扫和实测](../../labs/meilisearch-storefront/verify_mysql_projection.py) · [运行脚本](../../labs/meilisearch-storefront/verify-mysql-projection.sh) · [搜索任务和原回归](../../labs/meilisearch-storefront/verify.py)。两套真实引擎验证任务失败及进度未写时恢复，不等同于外部消息、真实断网与多发布者联调。

<a id="mysql-title-worker-crash"></a>

### 单个索引发布进程被强停，重启按源库当前版本补齐

**解决什么？** 改名已经可搜索，发布进程却来不及保存进度。如果重启照抄旧文档，会覆盖之后的删除或更正。

**怎么用？** MySQL 保留源版本与应用进度，Meilisearch 按固定 SKU 主键替换或删除。单发布者确认任务成功才推进实际提交的版本；重启从差额重读，不从旧消息复制标题或删除操作。

[运行与边界](../../labs/meilisearch-storefront/README.md#mysql-title-worker-crash) · [真实双引擎与强停验收](../../labs/meilisearch-storefront/verify_projection_crash.py)。已验应用进度提交前/后强停：同版只留一个商品、旧改名不盖新版删除、已确认不多发任务。不含结果未知的在途请求与多发布者。

<a id="strict-price-order"></a>
## 搜索选了低价优先，为什么便宜的商品还排在后面？

先看便宜商品是否靠拼写容错命中。Meilisearch 默认先比较拼写错误数，适合更看重文本匹配的推荐列表。若用户要求严格按价格排，在索引配置里将 `sort` 移至排名首位，并把价格和唯一货号设为可排序字段。列表请求按价格、货号依次排序。这样会让便宜的错拼款超过精确匹配。配置变更要等异步任务成功，回退按保存的原规则恢复。

2026-12-24，Meilisearch 1.58.0 本机实测。仓库根运行 `python3 -B labs/meilisearch-storefront/verify_price_sort.py --meilisearch /absolute/path/to/meilisearch`。升序时 39 元错拼款从末位移至首位，149 元两款按货号排列，恢复原规则后顺序还原。仅验静态翻页，调价中续页见下方 Lucene 方案。[配置与输出](../../labs/meilisearch-storefront/README.md#strict-price-order) · [服务与过滤](../../labs/meilisearch-storefront/verify.py) · [排序对照](../../labs/meilisearch-storefront/verify_price_sort.py)

<a id="lucene-pages"></a>

## 商品按价格翻页，为什么涨价的重复、降价的漏掉？

**解决什么业务问题？** 买家想看完首次搜索的所有结果。第一屏 A、B，翻页前 A 涨价、C 降价，旧游标加新索引却返回 D、A。总数一直是四件，仍漏了 C。

**建议怎么使用？** 已用单机 Lucene 且能短时保留旧价格时，在列表接口按会话持有同一个搜索器。固定查询、类目和每页条数，按价格（分）升序、唯一 SKU 升序排列。每页多取一件，只有多出时才以最后一件**已展示商品**的完整排序结果继续。旧会话第二页仍是 C、D。新搜索才按 C、B、D、A 返回。

- 老会话可重发原游标。换条件或到期时从头搜，及时释放旧读者。必须即时展示改价或下架时，提示刷新并重查，结算另验价格和库存。
- 命中数下限只能显示「至少」。需要确数时用同一查询、同一读者计数。若只需继续翻，不必每页做精确统计。小份固定文件另见 [SQLite 搜索导出](#bounded-search-export)。
- JDK 21，在仓库根运行 `sh labs/lucene-match-count-threshold/verify.sh`。[接入、输出和边界](../../labs/lucene-match-count-threshold/README.md#lucene-pages) · [计数](../../labs/lucene-match-count-threshold/Verify.java) · [固定读者和错误对照](../../labs/lucene-match-count-threshold/SearchPages.java)。2026-12-22 用 Lucene 10.6.0 实测命中下限 1001、精确数 2205，另验改价、同价 45 页、满末页、重试、过期与回收。只覆盖单进程，未验跨机故障转移。

<a id="lucene-restart-pages"></a>
## 搜索服务刚重启，顾客能从第二屏继续看改价前的商品吗？

**解决什么业务问题？** 买家已看 A、B。C 降价后排到了 B 前面，A 涨价后移到了末尾。原搜索进程已经退出，内存里保留的读者也丢了。直接拿上次位置去查最新索引会漏掉 C。

**建议怎么使用？** 如果业务允许短时旧价，且同机新进程还能读取私有磁盘，发布时复制一份已提交的索引。第一屏就查副本，返回前保存下一页边界。读者始终在同一个进程时用[内存会话](#lucene-pages)更省磁盘。必须即时撤价或下架时从头刷新。下单另查当前价格和库存。小份固定导出可[一次冻结结果](#bounded-search-export)。

- [发布副本与保存游标](../../labs/lucene-match-count-threshold/SavedPages.java)按版本共享只读目录，按会话保存查询、用户、权限版本、截止时间和排序位置。[查询与排序](../../labs/lucene-match-count-threshold/SearchPages.java)仍按价格、唯一 SKU 续读。回复丢失可重试原页，不延长截止时间。
- 目录缺失、提交 ID 不符、权限版本变化或达到期限时要求重搜。即使都叫 `segments_1` 而且都命中六件，也不能据此认定是同一版。并发重试写出的页边界必须一致。文件冲突时保留原件并核查。
- 运行 `sh labs/lucene-match-count-threshold/verify.sh --restart`。见[依赖、接入与结果表](../../labs/lucene-match-count-threshold/README.md#lucene-restart-pages)、[进程退出与错误目录断言](../../labs/lucene-match-count-threshold/VerifyRestart.java)和[启动脚本](../../labs/lucene-match-count-threshold/verify.sh)。2026-12-23 在 macOS arm64、JDK 21.0.5、Lucene 10.6.0 实测。三个 JVM 先后读到 A、B → C、D → E、F，第二页响应丢失后重查仍是 C、D。原索引已合段并回收旧提交。
- 仅验同机进程重启和本地文件副本。未验证跨机接管、磁盘丢失、断电或真实鉴权。没有保存副本时，只有原游标无法重建已回收的结果。

<a id="lucene-shared-expiry"></a>
## 旧价搜索副本多人共用，如何回收才不会打断其他人？

**解决什么业务问题？** 甲的会话到期时，乙还在看同一版商品。到旧版下线的那一刻，乙的下一页可能仍在查。需要分别判断谁还能看、现在能否删。

**建议怎么使用？** 单机、低并发且允许短时旧价时，为每版设统一期限，各会话取自身与版本截止时间的较早值。甲到期只拒绝甲。整版到期，即使数据还在也不返回过期页。只需同进程续读时用[内存会话](#lucene-pages)更简单。必须即时撤价时重搜，结算另核现价。

- 发布端在[同机副本](#lucene-restart-pages)基础上保存可信版本记录。把[首次和后续查询](../../labs/lucene-match-count-threshold/SavedPages.java)接到[共享版本管理](../../labs/lucene-match-count-threshold/RetainedCatalog.java)，清理进程也用这把本机锁。会话结束不立即释放整版磁盘，同锁请求抢锁失败后需另行重试。
- 已有回收任务遇锁忙就稍后再试。到期取锁后先原子改名，使旧版退出服务。按原 ID 复查退役目录再清除，重跑不影响新版。两份同号目录、清单损坏、未知索引文件或链接要保留核查。
- 运行 `sh labs/lucene-match-count-threshold/verify.sh --retention`。见[接入与五行输出](../../labs/lucene-match-count-threshold/README.md#lucene-shared-expiry)、[跨进程竞争断言](../../labs/lucene-match-count-threshold/VerifyRetention.java)和[运行脚本](../../labs/lucene-match-count-threshold/verify.sh)。
- 2026-12-23 在 macOS arm64、JDK 21.0.5、Lucene 10.6.0 实测。甲第 10 秒到期时乙仍见 C、D。第 60 秒另一个 JVM 回收遇忙，读完到期的页面也被拒。退役后模拟部分文件已删，重新清理后新版仍见 C、A。时钟可控，未验证跨机共享盘回收、掉电、真实鉴权、自动调度或客户端收包时间。

<a id="bounded-search-export"></a>

## 搜索结果导出时商品还在改名，怎么保证不重不漏？

实时浏览可以接受页面变化，运营导出则必须来自同一次查询。小份导出在 SQLite FTS5 一次读齐 ID 和标题，再退出读事务慢慢写出；超过上限就拒绝整份，不发半截，也不在下载期间占住旧 WAL 快照。需要原文件续传时应保留导出产物；超限离线方案待验证。

[接入、命令及实测](../../labs/sqlite-fts5-product-index/README.md#bounded-search-export) · [取数代码](../../labs/sqlite-fts5-product-index/search_export.py) · [验证脚本](../../labs/sqlite-fts5-product-index/verify_export.py)。SQLite 3.55.0 实测改名和新增后，实时续页变成 101/103/104，固定导出保留 101/102/103 原标题。旧读事务退出后成功回收 WAL；未验实际文件或网络传输。

<a id="literal-export"></a>

## 商品页搜 C++ 只有两行，导出怎么有五行？

小目录要求保留大小写、加号或中文片段时，列表和导出都传 `substring=True`，用主表扫描换取连续字符匹配。按词搜则两端都用默认 FTS5 短语。先核对同一批数据的命中 ID，再决定是否查索引或并发改名。不同请求没有共享快照。

2026-12-24，SQLite 3.50.4 和 3.51.3 实测短语命中 1–5，字面只取 4、5，限一行时整份拒绝。改名后重查变为 1、5。只验证取数，未实现原文件续传。[接入和输出](../../labs/sqlite-fts5-product-index/README.md#literal-export) · [验证代码](../../labs/sqlite-fts5-product-index/verify_literal_export.py)

<a id="price-document"></a>
## 商品降价后搜不到标题，或者排第一却筛不出来

先在同一个搜索器里按标题、价格区间及两者组合查询。若只更新排序列，区间和卡片仍可能读旧价。若只用价格字段替换整份文档，标题会丢失。收到调价事件后按 SKU 取权威完整快照，由同一个构造器写入标题及三种价格字段。拿不到同版数据就暂缓更新。只在翻页时重漏另查[搜索续页](#lucene-pages)。

[可运行示例](../../labs/lucene-price-representation-update/Verify.java) · [依赖、命令与逐阶段证据](../../labs/lucene-price-representation-update/README.md#title-repair)。2026-12-25，Lucene 9.12.3 单进程实测，恢复后搜 `charger` 且限定 300 分以内，只命中 000042。重复替换没有重复结果，改名涨价后旧词不再命中。未验证分布式同步。

<a id="title-scope"></a>
## 商品改名后旧词仍能搜到，是描述命中还是搜索器没换？

先在同一新版索引上分别查询标题和两个字段。运营限定英文单词查标题时用 [title_term](../../labs/tantivy-product-relevance/verify.py)。希望通过材质描述找商品时保留双字段加权，标题权重再高也不会排除仅描述命中的商品。商品改名提交后 reload 并重新获取搜索器，避免一直查旧快照。

2026-12-26，Tantivy Python 0.27.0 实测，改名后旧搜索器按标题查 steel 仍有 1 条，新搜索器按标题查为 0 条，搜两个字段为 2 条。相同更新再做一次也没有重复商品。[命令、输入与证据](../../labs/tantivy-product-relevance/README.md#title-scope) · [改名与回归](../../labs/tantivy-product-relevance/verify_scope.py)。没有验证中文分词、跨进程更新或线上服务。

<a id="fresh-export"></a>

## 商品已改名，新搜索正确，为什么导出还在用旧标题？

**建议** 在本机 SQLite 文件的导出入口，使用[独立只读连接](../../labs/sqlite-fts5-product-index/search_export.py)一次取齐有上限的结果。即使 `in_transaction=False`，列表没读完的 SELECT 也能让同一连接的下一次查询沿用旧快照。新连接的 FTS5 搜索正确时，先排查游标，避免无谓重建索引。

已有确定空闲的专用连接可沿用 capture_titles。希望导出与打开列表那一刻完全一致时，应保留原始结果，重新查询可能看到更新。超限拒绝整次导出，缩小范围后重试。独立连接不会替列表释放 WAL，列表仍须自行关闭游标。

从仓库根运行 `python3 -B labs/sqlite-fts5-product-index/verify_fresh_export.py`。核对旧列表仍含 102，新导出已去掉 102 并含 100、104。[测试](../../labs/sqlite-fts5-product-index/verify_fresh_export.py) · [接入和输出](../../labs/sqlite-fts5-product-index/README.md#fresh-export)。2026-12-26，Python 3.13.7、SQLite 3.50.4，本机 WAL 多连接，未验证跨机读副本。
