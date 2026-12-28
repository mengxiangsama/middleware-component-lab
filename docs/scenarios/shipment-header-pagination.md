# 发货单分页与运单明细

**解决什么业务问题？** 仓库列表一行代表一张发货单，一单可以没有运单，也可以有多条运单。先连明细再分页，会让同一张单占掉多个名额，甚至把一单的运单拆到两页；费用也可能重复累计。

发货列表在 Node 合并后少单时，查[订单号精度和重页冲突](#order-id-pages)。每行是一次跨仓扫码时，查[同刻续页与截止精度](#scan-cutoff)。本地压缩中断或重跑抢同名文件，看[发货归档发布](#gzip-publish)。成品已分段上传但不确定能否交付，先看[完成响应丢失](#multipart-completion)。只想核对撤销后为什么仍有旧运单号，先看[全量与增量如何取当前值](#tracking-patches)。

**建议怎么使用？** MySQL 8.0/InnoDB 先选满足仓区、权限和查询条件的发货单，再按创建时间和发货单 ID 分页，最后只为当页补齐运单。总数与费用从同一批符合条件的发货单计算；按某个运单号找单但仍要看完整明细时，用 `EXISTS` 筛单，不要在展开运单的连接上过滤。

| 方案 | 适用条件与取舍 |
| --- | --- |
| 同一条 SQL 先分页再展开 | 需要列表、总数、费用来自同一次读取。只部署 MySQL；SQL 输出可超过一页的单数，服务按发货单 ID 组装。下方示例已实测。 |
| 查当页单据后批量查运单 | 现有 Mapper 更适合拆查时可用，一页一次批查，避免 N+1；计算总数也用同一筛选，若要求同视图，在同一连接上以 REPEATABLE READ 事务做非锁定一致性读。[拆查一致性已实测](../../labs/mysql-shipment-header-page/README.md#split-snapshot)，未验证实际 Mapper 接入。 |
| 从运单页分页 | 若页面或导出合同本来就是一行一个包裹，可以按包裹分页；不能沿用发货单数量和费用的口径。 |
| 小单接口要求每张发货单返回一个 JSON 明细数组 | [完整窗口聚合](#ordered-json-details)按原始行号返回，保留空单与同 SKU 原行。大单用明细续查，不用此法。 |

接入列表接口/Mapper：参数化仓区、日期、状态、运单号和页大小，权限谓词落在发货单候选集；返回发货单列表和全筛选范围的总数、费用。不要让分页插件重新给外层 SQL 加 LIMIT，也不要直接把重复出现的总费用逐行相加。排序相同创建时间时用唯一 ID 保证单次查询的顺序；跨请求的 OFFSET 仍会因新增、删除而漂移，深页或实时变化时对比游标或快照，不能把本例当成跨页冻结方案。

**分页与运单实测入口：** [运行与结果](../../labs/mysql-shipment-header-page/README.md) · [参数化 SQL](../../labs/mysql-shipment-header-page/page.sql)。验证的是真实 MySQL 中的发货单行数、费用与按运单筛单，不是承运商调用、奖品估值、线上 Mapper 或大表压测。

## 按奖品价值范围筛单

价值与运费不是同一个字段。先问清页面要的是**发货时价值**还是**当前估值**，以及哪一列才是本单实际件数。要可追溯的历史查询，用发货行锁定的单价 × 本行件数；要看现在值多少，按本行 SKU 查当前价后乘件数。两种口径分别显示，不拿当前价补历史缺口。零价是已知的 0；选定口径有行缺价时，该单价值标记“待核对”，不参与数字区间。没有符合业务条件的明细也不冒充零元单。

在发货列表 Mapper 内，先按有权限的发货单及有效行聚合出价值和缺价件数，再用同一结果筛选、计数、显示，最后分页。实库请把仓区/权限等候选过滤推到聚合前，本例是隔离无权限数据，未验证执行计划；如果还要返回所有运单，沿用上面的分页后补齐方式，不要把运单连接到奖品行上再 SUM。

[价值筛选实测与运行命令](../../labs/mysql-shipment-header-page/README.md#按奖品价值查发货单) · [参数化价值 SQL](../../labs/mysql-shipment-header-page/value-page.sql)（仅 MySQL 与合成数据，不定义线上奖品估值或有效行规则）。

## 一次响应的总数、单据和明细为什么对不上？

已拆为 count、分页和按当页 ID 批查的服务，遇到写入时，单独的 `READ COMMITTED` 事务也可能读出 写入前的总数 2 张和写入后的列表 3 张。若不能合成一条 SQL，三次普通读用同一物理连接和同一 `REPEATABLE READ` 一致性快照；请求结束立即退出事务，不跨用户翻页。

执行 `sh labs/mysql-shipment-header-page/verify.sh --snapshot`。真实 MySQL 8.0.46 两连接对照，计数后新增一张、列表后改运单：快照固定为 2 张/¥12/运单 B，事务后刷新得 3 张/¥19/B-new。查 [运行与边界](../../labs/mysql-shipment-header-page/README.md#split-snapshot) 或 [双连接脚本](../../labs/mysql-shipment-header-page/verify_snapshot.py)；未实测 Spring/MyBatis 插件或线上连接池。

**另一类问题：** 一个包裹装了商城原订单的哪些商品、如何防止同 SKU 串行价或发超，见[商城拆包与原订单行分配](shipment-order-line-allocation.md)。

<a id="xlsx-detail-keyset"></a>

## 主表分页了，为什么一张发货单仍能撑大发货 XLSX 导出？

主单页只限制单数，SXSSF 只限制最近保留的写入行；两者都不限制 `subFetcher` 一次取回的明细数量。明细量可能倾斜时，推荐在导出 Worker 按账户和父单分组，用唯一明细 ID 循环续查，写完一批即释放，不按 SKU 去重。小且有可靠上限的订单可继续一次批查；只加一次 LIMIT 会漏掉余下的明细。要求同一时点的文件用短时一致性快照，长作业优先评估固定发布版本。所有批次完成后才发布文件，失败不交付半成品。

[MySQL + Connector/J + POI 实测、命令和边界](../../labs/mysql-poi-shipment-detail-export/README.md) · [读取明细与写入 XLSX 的完整 Java 示例](../../labs/mysql-poi-shipment-detail-export/Export.java)。

<a id="xlsx-parent-pages"></a>

## 发货明细都查完了，为什么 Excel 只有前十张主单，或单数正确而总额错误？

先问要当前页还是筛选范围内全部发货单。只下载当前页可以查一次主单。要全部时，短作业推荐在导出 Worker 用 MySQL 同一只读快照，按账户和主单号翻页，每单重新按明细 ID 续查，POI 负责顺序写 XLSX。只有主单第一页时，再大的写入窗口也补不回后续单据。若文件为空先查[筛选与权限](shipment-export-filter.md)，上传已有表时漏行另查[导入范围](shipment-file-import.md#short-sheet-range)。

在 macOS arm64 用 JDK 21、Python 3 和 pip、curl 运行。脚本准备回环 MySQL、Connector/J 8.4.0 和 POI 6.0.0，见[启动脚本](../../labs/mysql-poi-shipment-detail-export/verify.sh)、[建表与数据](../../labs/mysql-poi-shipment-detail-export/verify.py)、[两层游标与写出](../../labs/mysql-poi-shipment-detail-export/Export.java)、[并发提交与读回断言](../../labs/mysql-poi-shipment-detail-export/PageChecks.java)。

```sh
sh labs/mysql-poi-shipment-detail-export/verify.sh
```

[2026-12-17 本机 MySQL 8.0.46 + POI 实测和接入步骤](../../labs/mysql-poi-shipment-detail-export/README.md#parent-pages)中，只查一页会漏掉后 10 张。查完 20 张后，`READ COMMITTED` 仍会把旧价和新价拼成 12,325 分。用 `REPEATABLE READ` 同一连接读到 11,443 分，另一次在第二页注入异常，没有交付半份文件。从头重跑读到新版本 12,425 分。验收需逐行核对主单和明细号，包括空单和不同单的相同行号。原样重下要保留成品或冻结版本，该 MySQL 示例未验多 Worker 唯一发布、超大文件分表与跨进程续跑。

<a id="xlsx-rollover"></a>

## 发货明细超过 Excel 单表上限，怎样分表并核对长运单号？

先确认导出端已查全、下游会遍历所有工作表。若需要一个 XLSX，推荐在导出 Worker 把顺序读取的运单逐行交给 POI SXSSF。每张表留一行表头，写满 1,048,575 条后**有下一条才换表**。只重置表内行号，保留上游游标，运单号从头到尾传文本。窗口控制可访问的行数，无法增加表容量。

- 只查出前十张单，先修[主单和明细分页](#xlsx-parent-pages)。确定不会超限可以用[单表写出](../../labs/apache-poi-shipment-export/README.md)。下游只读首表时先协商分文件与清单，库内尚无该交付实测。
- 输入是一行一条运单，不能据此逐行累加主单运费。若要求同一主单绝不跨表，看[按整单提前换表](#xlsx-whole-shipment)。
- 使用支持硬链接的本机目录，先写临时文件，全部成功并关闭后才创建最终文件名。第二张表失败则从同一数据版本整份重做。两个写者竞争同名路径时仅一份成功，冲突后核对任务和摘要。要原样重下需保留成品，另见[小批冻结](#frozen-xlsx-retry)。

[依赖](../../labs/apache-poi-shipment-export/pom.xml) · [写入和发布](../../labs/apache-poi-shipment-export/src/main/java/io/github/middlewarelab/poishipment/ShipmentSheet.java) · [逐格读回与竞争测试](../../labs/apache-poi-shipment-export/src/test/java/io/github/middlewarelab/poishipment/ShipmentRolloverTest.java) · [命令、关键输出和官方资料](../../labs/apache-poi-shipment-export/README.md#xlsx-rollover)

```sh
./mvnw -B -ntp -f labs/apache-poi-shipment-export/pom.xml -Dshipment.full=true -DargLine=-Xmx384m clean test
```

2026-12-18，macOS arm64、JDK 21.0.5、POI 6.0.0。恰好满表时只有一张，多两条时读回 1,048,575 + 2 条，逐行核对 20 位运单号、仓库和包裹数。小样本另验第二张表中断后重试、两个线程竞争和重复发布不覆盖。本节只测本机 POI 文件读写，未测对象存储或桌面 Excel。接入数据库见[百万运单同一快照](#waybill-snapshot)。

<a id="xlsx-whole-shipment"></a>

## 页尾只剩一行，下一张发货单有两票，怎么让两票始终在同一张表？

**解决什么业务问题？** 仓库按页签分派复核。把第一票塞进上一页，另一票放在下一页，两组人会各自以为这单只有一票。验收要按主单核对页签和明细，光看总行数发现不了拆单。

**建议怎么使用？** 本机门店以一个 SQLite 文件为准、能接受页尾留空时，选择 [SQLite WAL + POI 整组写出](../../labs/apache-poi-shipment-export/README.md#xlsx-whole-shipment)。导出 Worker 在同一读事务、同一账户内统计每单票数，再按主单和明细 ID 递增写出。没有运单的主单占一行。放不下整单就提前换表，**一单超过 1,048,575 条时整份拒发**，需先协商拆单或其他交付格式。

- 允许拆单时用[逐行换表](#xlsx-rollover)，不用预先统计。来源是 MySQL 且按票对账时看[同一快照与文件摘要](#waybill-snapshot)，它不保证整单同表。跨库冻结与整组交付的组合仍未验证。
- 写到半途发现错票或孤立运单就丢弃本次临时文件。重新生成会取新快照。并发同名只保留先发布的文件，无法据此判定哪个业务版本更新。需要原样重下时看[保留原件](#frozen-xlsx-retry)。

[依赖](../../labs/apache-poi-shipment-export/pom.xml) · [分组查询和发布](../../labs/apache-poi-shipment-export/src/main/java/io/github/middlewarelab/poishipment/GroupedShipmentExport.java) · [造数、换号与读回断言](../../labs/apache-poi-shipment-export/src/test/java/io/github/middlewarelab/poishipment/GroupedShipmentExportTest.java)。2026-12-20 在 macOS arm64、JDK 21.0.5、SQLite 3.53.4、Xerial JDBC 3.53.4.0 和 POI 6.0.0 联调。真实 XLSX 第一表 1,048,574 行明细，第二表是另一主单的完整 2 行。两张各有表头。单组超限时没有第二份成品。只测本机文件和合成数据。

<a id="waybill-snapshot"></a>

## 百万运单导出时别人换了单，总行数、包裹数都对，如何避免交付混版文件？

**一行一票且需对账时**，建议在导出 Worker 用同一账户、同一 InnoDB 只读连接和同一 `REPEATABLE READ` 事务。先按 ID 顺序流式计算运单号、仓库和包裹数的摘要，再按 `(account_id, id)` 每批最多取 4,096 票。只用上批末尾实际 ID 续查，换表时不重置数据库游标。POI SXSSF 负责分表写入，事务结束后逐表读回，比对有序摘要、行数和总件数。匹配后才用本机硬链接发布，同名目标不覆盖。

- 两次读库、一次读回会增加耗时。输入已固定只需拆表时可用[单独的 POI 方案](#xlsx-rollover)。需要空主单或单级费用时看[两层游标](#xlsx-parent-pages)。长作业需要评估留存可重读版本，重试要求原件时另看[小批冻结](#frozen-xlsx-retry)。
- [建表、换单、故障及独立期望值](../../labs/mysql-poi-shipment-detail-export/SnapshotChecks.java) · [数据库连接](../../labs/mysql-poi-shipment-detail-export/Export.java) · [游标、摘要和发布](../../labs/mysql-poi-shipment-detail-export/SnapshotExport.java) · [分表写入](../../labs/apache-poi-shipment-export/src/main/java/io/github/middlewarelab/poishipment/ShipmentSheet.java) · [流式读回](../../labs/apache-poi-shipment-export/src/main/java/io/github/middlewarelab/poishipment/ShipmentReader.java)
- [启动脚本](../../labs/mysql-poi-shipment-detail-export/verify.sh) · [临时实例入口](../../labs/mysql-poi-shipment-detail-export/verify.py) · [依赖、证据和限制](../../labs/mysql-poi-shipment-detail-export/README.md#waybill-snapshot)

```sh
sh labs/mysql-poi-shipment-detail-export/verify.sh --snapshot
```

2026-12-18，macOS arm64、JDK 21.0.5、MySQL 8.0.46、Connector/J 8.4.0、POI 6.0.0 联调。1,048,577 票、2,621,442 件。另一连接更正首票仓库并等量替换末尾一票，`READ COMMITTED` 保留旧首票却读到新尾部，校验阻止交付。同一快照读出 1,048,575 + 2 票，保留原来两条尾记录。更正后在第二表首行写完时中断，没有新成品或暂存目录。从头重试读到新版本，旧成品摘要不变。未验证多库、对象存储、生产权限或按主单整组换表。

<a id="frozen-xlsx-selection"></a>

## 同一个发货导出任务重试，但勾选的单变了，能复用旧任务吗？

**只在请求范围相同才复用。** 请求入口先校验仓区权限，把「全部」和「仅勾选」区别保存，勾选 ID 排序去重。用任务号在同一个 MySQL 事务登记仓区和规范化后的请求，冻结有权限仓区内命中的发货行。若同号请求只是顺序不同或重复勾选，返回原任务；换了集合或改成全部则返回冲突，让用户发起新任务。空勾选不能变成全量。

小批量可同库保存冻结行和 XLSX 原件，导出 Worker 不回查活数据。[运行、回读及版本](../../labs/mysql-shipment-header-page/README.md#frozen-xlsx-selection) · [建表](../../labs/mysql-shipment-header-page/frozen-export.sql) · [真库等待与原件回读](../../labs/mysql-shipment-header-page/verify_frozen_export.py)。本轮仓区是唯一授权维度，不代表已联调[渠道或租户筛选](shipment-export-filter.md#exact-channel-selected-export)；真实下载仍需核对[当前授权](shipment-export-filter.md#export-grant-epoch)。

<a id="frozen-xlsx-retry"></a>

## 导出 Worker 重启或重复执行，怎样让原任务下载同一份 Excel？

**建议：** 小批且需要原样复核时，接单先在短事务冻结**发货单和明细值**，不只留 ID；成功发布后按原任务读取已交付文件的字节，不重新查询或生成。只想下载最新数据则提交新任务。无需跨任务复核时，同连接的一次性快照更简单；大文件另用冻结版本和[带摘要的对象存储](#multipart-completion)，不能把这个小文件方案直接放大。已生成的对账 CSV 在传输时中断，另看[按原件清单恢复下载](shipment-export-filter.md#pinned-download)。

1. 下载业务授权通过后，服务端以唯一导出编号登记完整范围和过滤条件。同号同条件查旧任务，同号换条件拒绝。示例条件只有仓区；生产还应冻结租户、筛选和模板版本，但下载时仍要重新查当前权限。
2. MySQL 在同一事务短读主单和明细并固化成行，包含没有明细的单。事务提交后才让 Worker 按原号读行，不能重新连回实时单据。示例用 openpyxl 写 XLSX，ID 按文本保存；限制 5,000 行和 1 MiB。超限不截断、不留半份快照。
3. Worker 可重做尚未完成的文件。发布时按任务锁定，只允许第一份文件提交，在同一行写入文件和 SHA-256；另一个 Worker 不覆盖。失败或发布未提交时不可下载，提交后断线就按原编号查并返回成品。任务早于新数据，原件仍应不变，不能因为总行数相同就认定复核成功。

```sh
python3 -m pip install openpyxl==3.1.5  # 在实验虚拟环境中安装
sh labs/mysql-shipment-header-page/verify.sh --frozen-export
```

[建表](../../labs/mysql-shipment-header-page/frozen-export.sql) · [冻结、发布与并发核对](../../labs/mysql-shipment-header-page/verify_frozen_export.py) · [实测环境和业务结果](../../labs/mysql-shipment-header-page/README.md#frozen-xlsx-retry)。这是同库小报表，未测试线上下载接口与鉴权、对象存储、多库、存档期限或分页大报表吞吐。

<a id="multipart-completion"></a>

## 发货报表分段传完，完成请求超时，该重传还是交付？

**建议先查原件。** 当 CSV 已经生成、允许整份重读且临时盘足够时，把任务号、尝试号、唯一对象键、长度和原件 SHA-256 先保存在业务端。SeaweedFS 保存分段和成品，Go 服务用 AWS SDK 查询并交付。小文件可用[同库冻结](#frozen-xlsx-retry)，省掉对象存储与单独核对。源数据还在变化时，先处理[导出快照](#waybill-snapshot)。

- 在 Worker 调用 [Export.Begin](../../labs/seaweedfs-s3-multipart/verify_export.go) 后保存上传 ID 和分段回执。完成回包丢失时，用同一清单调用 `OpenVerified`。完成和取消后都可能查不到上传 ID，不能据此重建或判成失败。
- 404、短读或长度未知时不交付，原键有限重查。任务、尝试或原件内容不符时隔离核查。通过后只从已核对的句柄交付，避免同名换版。业务库仍要校验当前尝试和[下载权限](shipment-export-filter.md#export-grant-epoch)。客户已下载一半见[原件续传](shipment-export-filter.md#pinned-download)。
- Go 1.24+，在 `labs/seaweedfs-s3-multipart` 目录指定 `WEED_BINARY`，运行 `go test -run '^TestExportCompletionUnknown$' -count=1 -v -timeout=65s ./...`。见[依赖与输出](../../labs/seaweedfs-s3-multipart/README.md#multipart-completion)、[恢复断言](../../labs/seaweedfs-s3-multipart/verify_export_test.go)和[正常完成与取消](../../labs/seaweedfs-s3-multipart/multipart_test.go)。
- 2026-12-21，macOS arm64、Go 1.24.2、SeaweedFS 4.56 和 AWS SDK S3 1.95.0 实测。客户端丢弃真实完成响应，仍可核对 50 万票、5,500,015 字节。交换两票运费后总额不变，新读被拒，已核验的句柄仍读到原版。这项测试仅覆盖单节点合成 CSV 与客户端故障注入，未验跨区断电或 XLSX 按行续写。另验[单机条件发布、撤权与交付](shipment-export-filter.md#private-export)。

<a id="sqlite-handoff-snapshot"></a>

## 本地交接备份时另一人换了一张单，怎样让清单和文件对上？

**解决什么问题？** 备份前后都为两张、200 分，第二张却从 `000042` 换成 `000088`。库能打开、单数和金额仍对，也不能说明交接的是原来那版。

**建议怎么使用？** 本地 SQLite WAL 工具在**同一只读事务**内读定版本和清单、逐页备份，再重开目标核对摘要；源版已经变化时不冒充旧版。此处备份的是 SQLite 文件，不是 MySQL 查询或 Excel 导出。

[最小结构、接入和运行](../../labs/sqlite-online-shipment-backup/README.md#pinned-handoff) · [复制与重核](../../labs/sqlite-online-shipment-backup/handoff_backup.py) · [真实提交与中断对照](../../labs/sqlite-online-shipment-backup/test_handoff_backup.py)。SQLite 3.55.0 实测未固定快照读到换单后版本、固定快照保留原单；未验远端发布或整机掉电。

<a id="filelock-channel-owner"></a>

## 发货报表还没生成完，另一个 JVM 却拿到了本机文件锁？

**解决什么问题？** 诊断代码又打开同一锁文件，关了自己的通道。报表线程未结束，在某些平台上操作系统锁却已释放。

**建议怎么使用？** 单机合作任务，每个锁文件在同一 JVM 只由一个通道管理；进度读写用不同文件，不测 `isValid()` 当作跨进程凭据。[接入和运行](../../labs/jdk-filelock-shipment-report/README.md#single-channel-lifetime) · [真实两 JVM 实验](../../labs/jdk-filelock-shipment-report/Verify.java)。Linux/JDK 21 对照中，唯一通道直到释放才允许第二个 JVM 写报表；额外只读通道一关闭，第二个 JVM 就能提前写出 7 件。未验跨主机、网络盘或报表发布。

<a id="mysql-hikari-named-lock"></a>

## 报表失败后归还连接，后面的作业为何还拿不到锁？

**先确认用的是 MySQL 命名锁，不是事务行锁。** HikariCP 归还 JDBC 句柄不等于关闭物理会话。单个 MySQL 实例内可用命名锁按仓库和日期互斥，但要在同一连接上获取、处理事务并精确释放，再归还。另用业务主键防重复发布。单机不共享数据库时可选文件锁；跨数据库服务器不使用这个锁替代分布式任务协议。

2026-12-18 真实 MySQL 8.0.46/HikariCP 7.1.0 实测：回滚、提交和归还后独立会话仍拿不到；同会话重入后仅释放一次也不行。修正后失败不留行或锁，另一连接产出且只产出一行 ¥12.50。[依赖、运行命令、边界](../../labs/mysql-hikari-report-named-lock/README.md) · [事务及锁断言](../../labs/mysql-hikari-report-named-lock/Verify.java) · [隔离启动器](../../labs/mysql-hikari-report-named-lock/verify.py) · [脚本](../../labs/mysql-hikari-report-named-lock/verify.sh)。

<a id="tracking-patches"></a>

## 撤掉旧面单后只改了备注，为什么导出又出现旧号？

**先问每条记录是完整状态还是只发改动。** 若只查一单且业务库已有可信当前值，直接读权威行。需要从一批历史事件还原发货列表时，先按来源协议还原每票的当前值，再用于筛选或导出。创建请求没有回包时应去[查原承运引用](carrier-create-unknown.md)。

| 来源与取舍 | 接入与实测 |
| --- | --- |
| 只发改动，缺字段保留原值，明确 null 撤号 | DuckDB 先保留字段存在性，再按运单字段最后一次出现的修订取值。必须有完整历史或可靠基线。见[增量方案](../../labs/duckdb-shipment-patch-presence/README.md#duplicate-tracking)、[入库](../../labs/duckdb-shipment-patch-presence/ingest.py)、[约束](../../labs/duckdb-shipment-patch-presence/schema.sql)、[查询](../../labs/duckdb-shipment-patch-presence/project.sql)和[批次验证](../../labs/duckdb-shipment-patch-presence/verify_batch.py)。 |
| 每版都给出当前值，允许空号 | 本地核对可用 DuckDB 的 `arg_max_null`，保留最新空值与修订号。只能判断当前无号，不能凭空值推断撤号原因。见[全量方案](../../labs/duckdb-shipment-cleared-label/README.md)、[查询](../../labs/duckdb-shipment-cleared-label/project.sql)和[核对程序](../../labs/duckdb-shipment-cleared-label/verify.py)。 |
| 已有 ClickHouse 且状态和单号需要对应同一版 | 使用[完整修订的整行聚合](#clickhouse-current-tracking)，对最新同版冲突停止出号。 |

**冲突如何恢复？** 同一增量里两次写 `tracking`，不要挑第一项或最后一项。新批拒绝并暂停交付，旧表含重复顶层键时显示 `DUPLICATE_KEYS` 并隐藏号码。同单同版重传按原文核对，异文整批回滚。查明来源再重交，不能把回滚前的旧列表作为本次成功结果。

仓库根执行下列命令。2026-12-19 在 macOS arm64、CPython 3.13.7、DuckDB 1.4.4 分别实测。增量撤号后迟到旧版仍为 `CLEARED`，两连接争写时失败方另一单也回滚。全量 A 的最新号为空，B 为 `000052`，C 无历史。只验证本地数据，未调用承运商或生成 Excel。

```sh
sh labs/duckdb-shipment-patch-presence/verify.sh
sh labs/duckdb-shipment-cleared-label/verify.sh
```

<a id="clickhouse-current-tracking"></a>

## 当前快递单号明确清空，ClickHouse 导出为何仍显示旧号？

**从同一最新修订读取整行。** 对完整快照，用 `argMax(tuple(状态, 运单号), revision)`，保留 Tuple 内的 NULL；不能从旧版本向当前字段补值。先核对同版内容，最新修订冲突时不给具体单号。[局部更新](#tracking-patches)里的字段省略不等于撤销，不能直接交给这条全量快照 SQL。

2026-12-19 在 ClickHouse 22.8.5.29 实测：标量聚合把已撤销的 000042 带回；整行聚合返回 NULL，门店 8 的 000099 不变。冲突保持未知，新核准版才显示 000088。[接入与运行](../../labs/clickhouse-versioned-shipments/README.md#tracking-clear) · [SQL](../../labs/clickhouse-versioned-shipments/current-tracking.sql) · [断言](../../labs/clickhouse-versioned-shipments/verify_tracking.py)。

<a id="ordered-json-details"></a>

## 一张单只回一行，但明细 JSON 为什么只剩首条或出现 [null]？

如果小单明细要由 MySQL 组装，先取当页主单，再按租户与主单取真实有效明细。按原行号设置有序全帧，取一份完整数组，以主单左连接结果。缺明细才补 `[]`。默认排序帧取得第一条时只会看见首件；直接聚合空单的补位行则会多出 JSON null。

[运行与边界](../../labs/mysql-shipment-json-details/README.md) · [分页与聚合 SQL](../../labs/mysql-shipment-json-details/page.sql) · [真实 MySQL 断言](../../labs/mysql-shipment-json-details/check.py) · [启动脚本](../../labs/mysql-shipment-json-details/verify.sh)。101 的 3 行合计 1000 分、102 空但保留单据；没有对生产大单和驱动映射做容量验证。

<a id="csv-tracking-actions"></a>

## 运单增量 CSV 里的空格子，是不改还是清空？

不要把动作藏在是否给空字符串加引号里。CSV 明确传 KEEP、CLEAR、SET，全部检查后才应用；空动作、重复包裹及 CLEAR 还带号码都不能发布。JSON 增量的字段存在性规则仍见[改动和全量的区别](#tracking-patches)，不能直接套进 CSV 空字段。

[两版 CPython 实测与命令](../../labs/python-csv-tracking-actions/README.md) · [程序断言](../../labs/python-csv-tracking-actions/verify.py)：3.12.16 和 3.13.5 的 QUOTE_NOTNULL 读法不同，明确动作两版结果一致。仅本地合成文件与候选状态，不接生产更新。

<a id="tracking-null-jdbc"></a>

## 运单号明确清空两次，为什么只应发一次变更通知？

调用端先区分缺字段和显式清空。MySQL 锁定同一发货单，分别处理修订顺序和内容变化：新修订即使仍为空也要推进，只有从旧号变成空时才同事务写待发记录。不要用 `<> NULL` 判断清空，也不要按驱动返回的更新行数决定是否通知。

[接入及命令](../../labs/mysql-callback-upsert/README.md#tracking-null-jdbc) · [MySQL＋Connector/J 实测](../../labs/mysql-callback-upsert/VerifyTrackingJdbc.java)。先清空的修订 8 留一条待发，第二次清空推进到 9 不再发，迟到旧号没有恢复。未发送外部消息。

<a id="long-shipment-note"></a>

## 发货 XLSX 行数正确，为什么少了长备注的尾字？

**解决什么问题？** openpyxl 对单格超长文本可能直接截断，保存成功和行数正确不能证明原备注完整。

**建议怎么使用？** 小文件必须自包含时，主表保留每单一行，把超长或换行过多的备注分段放到独立明细页，按原单号与段号拼回。重新打开候选逐段核对，少一段就不替换旧文件。不能改表结构时，拒绝超长或另交可核验的原文字段，不静默裁剪。

[接入与实测](../../labs/openpyxl-shipment-note-handoff/README.md) · [生成、回读和失败对照](../../labs/openpyxl-shipment-note-handoff/verify.py)。openpyxl 3.1.5 实测直接写入丢尾字；分段保留中文尾字和边界表情，故障回读保住旧文件。只验单发布者和合成小表。

即使只有几百个字，每格超过 253 个换行符也要拆分。导出时同时核对 UTF-16 单元数和 LF 数，回读候选再次检查 LF，失败保留旧版。2026-12-28，macOS arm64、openpyxl 3.1.5 [实写回读 253、254、507 次换行](../../labs/openpyxl-shipment-note-handoff/README.md#line-feeds)，未验桌面 Excel 显示。

<a id="scan-cutoff"></a>
## 发货扫码明细导出时，同一瞬间漏一票，截止前也少一票

若每行是一次扫码，按绝对时间和唯一事件号排序，续查时带回两项。保留原始精度，固定同一个排他截止点。若每行是发货主单，仍用上方先分页再展开的方案。活跃数据需额外固定快照，游标不能找回已越过的迟到记录。

2026-12-25，H2 2.5.252 内存库、OpenJDK 25 实测。跨时区同刻两票分两页取全，截止前 1 纳秒保留，恰好截止排除。[JDBC 示例](../../labs/h2-warehouse-scan-offset/Verify.java) · [运行脚本](../../labs/h2-warehouse-scan-offset/verify.sh) · [条件、输出与重试](../../labs/h2-warehouse-scan-offset/README.md#scan-cutoff)

<a id="patch-keys"></a>
## 运单只关自提，怎么保留备注并防止同一字段写两遍？

在运单明细编辑接口，先从原始 JSON 检查重复键，再用 Pydantic 严格校验。即使值相同也拒绝整次修改，避免不同解析器各取一值。只提交显式字段，没传备注就保留，明确传 null 才清空。若上游已转字典，这一步应移到首次解析处。数据库修订和通知另看本页运单号清空案例。

[接入、运行与实测](../../labs/pydantic-shipment-field-patch/README.md#patch-keys) · [请求校验与回归](../../labs/pydantic-shipment-field-patch/verify.py)。2026-12-26，Pydantic 2.13.4 本地内存实测，未联调写库。

<a id="gzip-publish"></a>

## 发货清单压缩中断，为什么还能解压却少了一单？

**让下游只读取正式文件名，压缩和关闭都成功后再创建这个名字。** 源文件读到一半抛错时，gzip 退出上下文仍可能给已写入的前半份清单补上合法尾部。即便解压通过，也要按封存批次核对单号和行数。

本地不可覆盖的交付目录可用[同文件系统硬链接](../../labs/python-reproducible-gzip-export/archive.py)。两个任务竞争时，后发布者遇到同名冲突，先比对原批次及内容再决定是否算重传。允许替换的最新快照才考虑原子替换。对象存储另走[分段完成核实](#multipart-completion)。

[故障与竞争测试](../../labs/python-reproducible-gzip-export/test_archive.py) · [命令和实测结果](../../labs/python-reproducible-gzip-export/README.md#gzip-publish)。2026-12-28，CPython 3.13.7、zlib 1.2.12，注入读错后重试得到两单，两个线程只发布一个完整成品。未验断电持久性、真实仓库交接或源清单本身漏行。

<a id="order-id-pages"></a>
## 原始响应有两单，为什么发货列表只剩一单？

先对比原始 JSON 和 Node 索引。Java 长订单号经普通 Number 解析可能碰撞。新接口由 Java 用十进制字符串传输，旧数字接口只在保留原始响应文本且支持源文本解析时适配。已舍入的数据需重新拉取。

只有同一固定快照中每单一行总件数时，才按精确订单号合并。相同件数重放无影响，件数冲突整页拒绝，保留旧索引和游标，核实后重试。拆包明细需按业务明细键处理。若查询阶段已经少单，先检查本页的主表分页方案。

[Java 输出](../../labs/node-json-java-order-id/Orders.java) · [Node 合并入口](../../labs/node-json-java-order-id/orders.mjs) · [验证脚本](../../labs/node-json-java-order-id/verify.mjs) · [命令和实测](../../labs/node-json-java-order-id/README.md#order-id-pages)
