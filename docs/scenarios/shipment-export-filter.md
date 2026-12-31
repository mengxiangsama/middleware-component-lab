# 发货导出为空：先验证排除名单和渠道筛选

**解决什么业务问题？** 仓库确认有发货单，导出非主播且排除指定渠道却是空表。先区分 SQL 成功但返回 0 行，与 SQL/参数绑定失败；不能用同一个结论处理两种症状。

仍在生成文件且页面已关闭时，查[后台导出并发](#export-worker)。已有对账文件，下载时要区分[服务端单次读取遇换版](#single-download-version)、[客户端断线续传](#pinned-download)和[仓库日账少票、串票或旧版迟到](#daily-statement)。票数和金额都对但仓名仍旧时，查[仓库档案重算](#warehouse-refresh)。

**建议怎么使用？** 成功但 0 条时，在同一批有权限的发货单上分三段数：基础条件 → 非主播 → 渠道。用同租户的 `NOT EXISTS` 排除已知主播，同时明确会员为空不属于已知普通会员。商品缺失和渠道为空应显示各自的待识别原因；只有经过业务和权限明确允许时，才把未知渠道送进普通导出。

| 方案 | 适用条件和取舍 |
| --- | --- |
| 相关 NOT EXISTS + 明确未知规则 | 推荐。排除表里混有 NULL 或重复成员也不会吞掉普通会员；仍须显式判断外层身份空值。 |
| 过滤两侧空值的 NOT IN | 可以保留既有查询形式，但每处分支须维护相同的 NULL 策略；漏一次或中间映射允许空值就会变结果。 |
| SQL 执行前绑定异常 | 先核对最终 MyBatis BoundSql 的参数映射顺序、JDBC 占位符及插件改写。用合成或已脱敏参数核对，不把客服请求值、运单号或手机号写进公共日志。[实际 MyBatis＋Connector/J＋MySQL](../../labs/mysql-shipment-header-page/README.md#mybatis-export-binding)已复现 SQL 注释占位符的绑定失败，以及权限不足时成功返回零行；仍不代表线上错误原因已定位。 |

在导出服务先验证筛选枚举，再用已认证的租户与授权范围进 Mapper；把普通导出和内部待核对分开。不要为了让行重新出现就把渠道过滤盲移进 LEFT JOIN 的 ON：这样可能把被禁止的渠道伪装成未连接，尤其不能用于权限限制。多明细或分页还需确认导出一行代表发货单还是包裹；参见[发货单分页](shipment-header-pagination.md)。

<a id="mybatis-export-binding"></a>

### MyBatis 提示参数下标越界

先在隔离夹具核对 SQL 模板和 BoundSql：SQL 注释里不能放绑定模板；授权 ID 列表为空不要直接跳过权限谓词。持续保留正常返回零行、鉴权拒绝与系统故障的区别。[真实 XML 运行命令、两种预处理对照和结果](../../labs/mysql-shipment-header-page/README.md#mybatis-export-binding)。

[真实 MySQL 运行与结果](../../labs/mysql-shipment-header-page/README.md#发货导出为空时核对排除条件) · [按原因分类的参数化 SQL](../../labs/mysql-shipment-header-page/export-scope.sql)。隔离样本，不是生产 Mapper 的故障结论。

<a id="exact-channel-selected-export"></a>

### 发货导出指定渠道又勾选部分发货单，为什么不能只按勾选 ID 查？

**推荐取交集，不替换条件。** 在导出服务单独校验精确渠道和导出模式，服务端从身份建立租户和可导出范围；MyBatis 把精确渠道等值条件与勾选 ID 分别追加到查询，MySQL 同时应用原有渠道排除、租户和权限条件。选择「仅导出勾选」却没勾选时，界面提示选择，查询兜底返回空；不要回退为全部。选择「按筛选结果导出」才省略勾选条件。

若界面选择的是业务分组，不要把分组编号当渠道编号。先确认分组映射，再用服务端维护的渠道集合取交集；这里未验证分组模式。[真实输出、接入步骤和运行命令](../../labs/mysql-shipment-header-page/README.md#exact-channel-selected-export) · [MyBatis Mapper](../../labs/mysql-shipment-header-page/ShipmentExportMapper.xml) · [双模式回归断言](../../labs/mysql-shipment-header-page/VerifyMapper.java)。

<a id="export-grant-epoch"></a>

### 异步发货导出排队时被撤权，先查当前授权再发布和交付

如果业务要求撤权提交后不能用旧链接下载，推荐把授权代号记到导出任务：生成只取经过认证的租户和店铺，发布持授权行锁核对当前代号，下载再核对发起人、租户、店铺和代号，不公开产物。重新授权只让新任务可交付；空但有权限的文件和无权查看要区分。小文件可先用同库私有产物。若文件已写入私有对象存储，另看[单机 SQLite 授权与读取后复核](#private-export)。已经发出去的字节无法收回。

[MySQL＋回环 HTTP 实测、最小命令和边界](../../labs/mysql-shipment-header-page/README.md#export-grant-epoch) · [建表](../../labs/mysql-shipment-header-page/export-grant.sql) · [完整断言](../../labs/mysql-shipment-header-page/verify_export_grant.py)。

<a id="private-export"></a>

### 私有对象已经上传，读取中撤权又恢复，旧发货报表还能发吗？

**旧任务保持不可交付。** 认证通过的同一账号也可能已换过授权代号。小文件用[同库 MySQL 和 HTTP 检查](#export-grant-epoch)。已有私有对象存储、可接受单机 SQLite 及整件核对时，把报表存入 SeaweedFS，业务库只记授权与任务清单。若只问分段完成是否成功，见[原件核对](shipment-header-pagination.md#multipart-completion)。

- 在生成前取得租户、账号、店铺和授权代号。按[表结构](../../labs/seaweedfs-s3-multipart/delivery.sql)保存范围，用 [Gate](../../labs/seaweedfs-s3-multipart/delivery.go) 登记原件。每次尝试使用独立对象键。发布端核对整件后在同一条更新中检查当前授权与尝试，重复发布只一次改变状态。
- 下载时查授权、[读取并核对私有对象](../../labs/seaweedfs-s3-multipart/verify_export.go)、再查授权，复核后只交付刚读到的句柄。撤权和重授各推进一次代号，数据库故障或原件不符都不交付。最后核验之后仍有发送窗口，无法收回已给出的句柄或字节。
- 在 `labs/seaweedfs-s3-multipart` 指定 `WEED_BINARY`，启用 cgo，运行 `go test -tags exportgate -run '^TestPrivateExportGate$' -count=1 -v -timeout=90s ./...`。见[依赖、接入和输出](../../labs/seaweedfs-s3-multipart/README.md#private-export)与[真实竞争断言](../../labs/seaweedfs-s3-multipart/delivery_test.go)。
- 2026-12-21，macOS arm64、Go 1.24.2、SeaweedFS 4.56、AWS SDK S3 1.95.0、go-sqlite3 1.14.33、SQLite 3.51.1。实测 50 万票合成 CSV。两次读取过程中撤权再重授，旧任务发布和下载均被拦截，重新申请后可交付。仅验证本机服务端入口，未联调身份平台、实际用户下载或跨机容灾。

<a id="single-download-version"></a>

## 对账 CSV 下载跨换版时，能先读旧文件版本再重新打开当前路径吗？

**不能。** 即使两版字节一样多，第二次打开可能读到新文件而响应头还写旧版。生成端写新文件完成后才切换别名，读取端把版本、长度和正文固定在同一个已打开的 Java NIO 通道。不能改写已发布的原文件。如果挂载无法保证原子切换，使用不可变版本地址，不退回删除再复制。

[接入、运行与 JDK 回环结果](../../labs/jdk-nio-report-snapshot/README.md) · [实测源码](../../labs/jdk-nio-report-snapshot/Verify.java)。旧头配新正文时仍可能 HTTP 200；单句柄旧请求读 1,200 分，新请求读新版 8,500 与 0 分。未验代理、对象存储和重启持久化。

<a id="pinned-download"></a>
## 发货对账 CSV 下载中断，怎样确保续传拿到原件？

**解决什么业务问题？** 运费从 120 分变成 920 分仍占三个字节。续传的 206 即使起点、长度和版本都对，也无法证明本机留下的第一票没变。同一地址还可能已重算，直接返回另一版 200。

**建议怎么使用？** 要交付指定版本时，按授权任务留存成品长度和整份摘要。Go 下载端只往临时候选拼接，完整核对后在支持硬链接的本机目录发布。同名同内容可重用，异版冲突保留胜者。省带宽的代价是额外的本地复制与核验。小文件可用空前缀整份下载。服务端跨换版的单次读取见[单句柄交付](#single-download-version)，原任务如何生成见[冻结导出](shipment-header-pagination.md#frozen-xlsx-retry)。

- 在[重新核对下载授权](#export-grant-epoch)后接入。用[HTTP 范围请求](../../labs/go-http-range-report-download/report.go)传输，[DownloadPinned](../../labs/go-http-range-report-download/pinned.go)核对可信任务清单。尾段截断时保留原前缀，整份不符可从零重下。换版 200 或 416 先查原件，不能视作成功。
- 仓库根运行 `go -C labs/go-http-range-report-download test -count=1 -v`。见[接入及关键输出](../../labs/go-http-range-report-download/README.md#pinned-download)和[金额、重试及并发断言](../../labs/go-http-range-report-download/pinned_test.go)。
- 2026-12-20，macOS arm64、APFS、Go 1.24.2。只看头部会拼成 1,010 分。核对原件后，39 字节前缀加 16 字节尾段交付 210 分。另验短读、同版 200、旧头新正文、并发和重复请求。只测回环 HTTP 和本机文件，未接对象存储、真实鉴权或跨机发布。Java 服务端和 MySQL 授权各自独立验证。

<a id="settlement-replace"></a>
## 运单对账表转换中断，怎样让上一版继续可查？

供应商 CSV 已经核准、单机单写者、报表能放入内存时，用 [replace_with_validated](../../labs/arrow-csv-settlement-parquet/verify.py) 接在校验与下载服务之间。调用时传入[独立核准的 expected_rows](#settlement-count)。PyArrow 固定运单文本与两位金额，行数通过后写同目录临时文件。DuckDB 从文件读回，逐票比较运单号、金额和出现次数，通过后才替换正式路径。失败保留原版并报告本批失败，不能把旧表当本次成功。若源文件也可能错，先按[日账清单](#daily-statement)核对。

2026-12-25 在 Mac 上用 PyArrow 26.0.1 和 DuckDB 1.4.4 实测写入超限、注入错票及重跑。[运行脚本](../../labs/arrow-csv-settlement-parquet/verify.sh) · [结果与限制](../../labs/arrow-csv-settlement-parquet/README.md#settlement-replace)。未验证多写者版本裁决或对象存储。

<a id="daily-statement"></a>
## 发货日账下载成功却少了一票，重算后的旧文件还会覆盖新版吗？

**解决什么业务问题？** HTTP 200、表头正确，仍可能少票。两票运费互换，连行数和总额都对。对账表重算后还要防止慢下载把账退回旧版。

**建议怎么使用？** 已有独立封账清单，单机收取不超过 1 MiB 的日账时，用 curl 全量下载并核对仓库、业务日与修订号，Python 按单号逐笔核对整数分。同仓同日在本机锁内比较版本，用硬链接一次创建新版本文件。所有写者都必须遵守发布后不再改写的约定。代价是整表核对和保留历史版本。要交付字节完全相同的大文件，选[指定原件续传](#pinned-download)。看板长期零差异要另查[任务时效和缺报](shipment-reconciliation-freshness.md)。

- 任务端在上游封账后调用 [receive](../../labs/curl-shipment-report-safe-refresh/daily.py)，读取端带批准版本调用同文件的 `current`。只有明确批准零票才能接收仅含表头的文件。单用[传输和格式检查](../../labs/curl-shipment-report-safe-refresh/refresh.py)不能保证业务齐全。
- 网络下载不持锁。落地前复查，迟到旧版拒绝，同版内容一致才复用。锁忙限次退避，冲突需核账。进程退出后，正式链接未建就重下，已建则核对成品，旧账不得冒充新账。
- Python 3.11+、curl 8.4.0+、支持进程锁与硬链接的本地目录。从仓库根运行 `python3 -B labs/curl-shipment-report-safe-refresh/verify_daily.py`。见[接入、输出及官方资料](../../labs/curl-shipment-report-safe-refresh/README.md#daily-statement)与[回环 HTTP、文件及进程断言](../../labs/curl-shipment-report-safe-refresh/verify_daily.py)。
- 2026-12-22，macOS 26.5 arm64、APFS、Python 3.13.7、curl 8.7.1。实测两票互换仍合计 210 分但被拒收，迟到第 2 版未覆盖第 10 版，发布前后中断重试分别下载 1 次、0 次。未验证真实授权与封账来源、断电或跨机共享存储。

<a id="warehouse-refresh"></a>
## 运费对账表重新导出，怎么还显示已撤销的仓库？

要按当前档案重算时，优先从原始费用明细重新关联。若只能复用上次导出，确认商家、仓库和费用明细仍完整，先移除原来派生的仓名和匹配标志，再按商家与仓库的联合键做多对一左关联。档案缺失仍保留运费，重复档案阻断出表。若要复原发货时的仓名，应另存当时的快照，不能拿当前名称覆盖历史。

[Polars 接入与实测](../../labs/polars-shipment-join-cardinality/README.md#warehouse-refresh) · [关联函数](../../labs/polars-shipment-join-cardinality/reconciliation.py) · [重跑验证](../../labs/polars-shipment-join-cardinality/verify_refresh.py) · [单元测试](../../labs/polars-shipment-join-cardinality/test_reconciliation.py)。安装依赖后执行 `python3 -B labs/polars-shipment-join-cardinality/verify_refresh.py`。2026-12-24，Polars 2.2.0 实测撤档、改名和补档，3 笔合计仍为 1330 分。关联无法发现原费用表本身少票或重复，需另做[逐票核账](#daily-statement)。

<a id="sqlite-same-time-revision"></a>

## 导出并不为空，但作废运单为什么又出来了？

离线 SQLite 缓存允许同包裹同毫秒有多个修订时，不用 MAX 时间配未聚合状态。按账户和业务截止取候选，每个包裹用「有效时间、来源修订」取最新**状态**后再筛可交接。没有可信修订次序的冲突不应自动放行。

[SQLite 实测与命令](../../labs/sqlite-shipment-export-revision/README.md) · [导出 SQL](../../labs/sqlite-shipment-export-revision/export.sql) · [表定义](../../labs/sqlite-shipment-export-revision/schema.sql) · [运行断言](../../labs/sqlite-shipment-export-revision/verify.py)。实测 P1 作废后不再输出、P2 使用新文本号；与上文 MySQL 渠道和权限问题独立，不是实际承运商交接或历史快照。

<a id="shipment-zip-directory"></a>

## ZIP 里的发货表都读到了，为什么还不能发布？

Java 下载端如果需要正式 ZIP，别把流式读完成员当成归档完整。先在目标目录暂存，用 ZipFile 再打开，并按独立清单核对成员清单和内容，通过才原子换版。清单字段异常时查[行数误收](#manifest-rows)，重复上传看[并发入库防重](#zip-receipt)。已有 Python 链路可复用[成员核对](../../labs/python-zip-shipment-members/README.md)；需要端到端确认下载的是原成品时还应按[原对象整份核对](#pinned-download)比对可信摘要。

[接入与命令](../../labs/jdk-shipment-zip-directory/README.md) · [Java 校验断言](../../labs/jdk-shipment-zip-directory/Verify.java)。2026-12-21 OpenJDK 21 Linux 实测：两张 CSV 可流式读取但 ZIP 缺中央目录，另测多交和金额更改均保留旧版；仅合格归档换到 900/400 分。无实际 HTTP、掉电或并发发布验证。

<a id="sqlite-published-read-version"></a>

## 发货报表已经切到第 8 版，下载为什么还是第 7 版运单？

**固定请求使用的 SQLite 快照。** 先把新报告建成单独文件并逐票校验，只切报告指针，不覆盖正在读取的数据库。每个导出请求只查一次指针，使用该版本的只读连接直到完成；不能拿最新指针给旧连接的结果贴版本。旧文件至少保留到旧请求全部结束。

[接入与运行](../../labs/sqlite-shipment-snapshot-switch/README.md) · [实测代码](../../labs/sqlite-shipment-snapshot-switch/verify.py)。SQLite 3.55.0 双连接实测：旧读 7/000042，新读 8/000088，都是 200 分；等量错单的新候选被拒，8 继续可下载。仅验证单机文件与读连接，不含真实 API 或故障后持久化。

<a id="jdk-forced-stop-pending"></a>

## 发货导出已经受理，强停后查询为什么一直没结果？

JDK 线程池的 `shutdownNow()` 会返回未启动的队列任务，并不自动完成对应 Future。先有限等待正常排空；不得不强停时按稳定业务号处理每个被取出的任务，同时核实已启动任务是否交付或留下副作用。若要跨进程恢复，用持久任务与租约，不把 Future 当对外回执。

[接入与运行](../../labs/jdk-bounded-order-export/README.md#forced-stop-pending) · [JDK 真线程池断言](../../labs/jdk-bounded-order-export/VerifyForcedStop.java)。实测线程池终止后 B 仍卡等待，显式取消后才结束；已运行 A 是响应中断失败，正常排空则两项都完成。未验证真实重启续跑、文件交付或强停外部资源。

<a id="sqlite-retirement-before-open"></a>

## 请求已经选中旧版 SQLite 报表，打开前被清理怎么办？

全局短锁内完成选版和该版读锁预约；再打开 SQLite 文件。清理器只移除符合保留政策且能独占的旧版。新指针仍可发布，旧请求读完释放锁后才允许删除。按原任务下载若已退休，返回原件不可用，不换成当前版。

[依赖、锁顺序与结果](../../labs/sqlite-shipment-snapshot-switch/README.md#retirement-before-open) · [真实 SQLite 与 Linux flock](../../labs/sqlite-shipment-snapshot-switch/verify_retirement.py)。漏掉预约时确定性复现打开失败；修正后旧请求读 7/000042，新请求读 8/000088，保留清理互斥。单机测试，未实现 HTTP 或保留政策。

<a id="export-worker"></a>

## 发货报表页面关掉后，怎么让旧导出继续、又不挤爆写盘线程？

单进程 Python 服务若要立即结束等待，同时限制同步导出数，让应用任务组负责写文件。请求仅提交和等结果。同一授权快照的重试复用任务，满额时拒绝其他任务，写完或失败后再放行。

允许请求等到写完时，直接用 [AnyIO 默认等待](../../labs/anyio-export-thread-limit/verify.py) 更简单。只开弃等会让旧线程继续，实际并发可能越限。若文件已生成，改看[断点续传](#pinned-download)。Java 服务停机清队列另看[未启动任务](#jdk-forced-stop-pending)。

2026-12-26，AnyIO 4.14.2、asyncio 单进程实测。直接弃等峰值 2，[后台任务](../../labs/anyio-export-thread-limit/verify_waiter.py)峰值 1，目标文件冲突后下一任务仍可写。未验 HTTP 断线或跨进程恢复。[接入、命令与结果](../../labs/anyio-export-thread-limit/README.md#export-worker)

<a id="full-download"></a>
## 整份下载发货报表只收到一票，能覆盖上次的文件吗？

拒绝局部内容。小报表可整份重试时，在导出任务完成后、对账导入前，用 HTTPX 下载到同目录临时文件。只接收没有 Content-Range 的 200 原始表示，再按任务版本核对可信摘要和字节数。全部匹配才替换。旧文件保留时仍要把本次任务标为失败，避免误用昨天的运费。

大文件需要续传时查[固定版本续传](#pinned-download)，允许按范围拼接并承担进度管理成本。没有独立清单时先补上游版本与摘要，单看状态和长度发现不了等长改价。若源文件本身漏单，回查导出筛选和分页。

[下载代码](../../labs/httpx-report-network-budget/download.py) · [回环测试](../../labs/httpx-report-network-budget/verify.py) · [接入、命令与 2026-12-28 HTTPX 0.28.1 验证证据](../../labs/httpx-report-network-budget/README.md#full-download)

<a id="versioned-download"></a>
## 运费重算后，迟到的旧下载会覆盖新报表吗？

会。即使两版都经过[整份核验](#full-download)，最后写入同一路径的也可能是旧版。若能控制读取端，按租户、业务日和报表范围隔离目录，让任务服务分配递增版本。用 [HTTPX 下载并按版发布](../../labs/httpx-report-network-budget/download.py)，所有下载结束后再选最高已发布版。需要指定版本就只认该版本成功，不能自动降级。若必须固定路径，应由单一发布者串行核对版本，示例未实现该协调服务。

同版同内容重用，异内容冲突需暂停核账。失败重试沿用原清单。代价是多份文件占用空间，目录需要支持硬链接。2026-12-28 在 macOS arm64 以 HTTPX 0.28.1 [回环实测](../../labs/httpx-report-network-budget/verify_versions.py)，第 9 版晚于第 10 版完成仍选中运费 920 分，冲突和损坏响应未覆盖成品。[命令、输出及边界](../../labs/httpx-report-network-budget/README.md#versions)。未验跨机或对象存储。

<a id="manifest-rows"></a>
### 发货 ZIP 的清单行数能重复或写成 true 吗？

按整数契约接收时，两种都拒收。ZIP 成员唯一仍可能有同名 JSON 字段。在入库前用 [Python 导入函数](../../labs/python-zip-shipment-members/verify.py) 查重、检查整数类型并逐票核对，要求上游更正后重传。要证明文件来自指定来源，还需独立的可信凭据。2026-12-29，CPython 3.13.7 本地 ZIP [回归](../../labs/python-zip-shipment-members/verify_contract.py) 验证拒收后更正得到 000021 共 2 件，见[命令与输出](../../labs/python-zip-shipment-members/README.md#manifest-rows)。未验证数据库并发防重。

<a id="settlement-count"></a>
### 运单对账 CSV 只有表头，可以清空上一版吗？

仅同批独立清单确认零单才允许换版。否则保持上版并标明本批失败。用[发布函数](../../labs/arrow-csv-settlement-parquet/verify.py)先比行数再逐票核对落盘结果，同数错票仍需[源明细对账](#daily-statement)。2026-12-30，PyArrow 26.0.1 与 DuckDB 1.4.4 本机联调，少行保留原 15.20，确认零行重放后再发布得到 16.20。见[运行脚本](../../labs/arrow-csv-settlement-parquet/verify.sh)和[命令及证据](../../labs/arrow-csv-settlement-parquet/README.md#expected-rows)。限单机单写者，未接真实供应商封账。

<a id="zip-receipt"></a>
## 同一发货 ZIP 并发入库，换批号再传会重复吗？

**解决什么业务问题？** 供应商没有收到回执又上传，另一批还夹带已收运单。只核对票数和总件数会漏掉两票互换件数的变更。

**建议怎么使用？** 单来源、运单号不复用、单机小批量时，先用[成员和逐票读取](../../labs/python-zip-shipment-members/verify.py)验证文件，再用 [SQLite 回执和运单唯一约束](../../labs/python-zip-shipment-members/receive.py)整批入库。相同内容换行序可重试，同批改变逐票件数或跨批重票均拒收。只验文件可停在[清单校验](#manifest-rows)。多承运商复用编号时看[同号运单按承运商区分](#carrier-receipt)。

[接入步骤与结果](../../labs/python-zip-shipment-members/README.md#zip-receipt) · [双连接测试](../../labs/python-zip-shipment-members/verify_receive.py)。2026-12-31 本机 CPython 3.13.7、SQLite 3.50.4 实测，未接真实供应商或跨机写入。

<a id="carrier-receipt"></a>
## 不同快递公司运单号相同被去重，怎样分别入库？

**解决什么业务问题？** 两家公司都传 A 批的 000021。按运单号全局防重会误拒第二家，单按批号查回执也会把两份文件混在一起。

**建议怎么使用？** 同一个本机库接收多家公司时，由已授权的接收任务确定承运商，先[核对压缩包清单](../../labs/python-zip-shipment-members/verify.py)，再用 [SQLite 复合主键和外键](../../labs/python-zip-shipment-members/receive.py)隔离回执与运单。每家独立库可继续用[单来源方案](#zip-receipt)。同一家循环使用运单号时还需独立的运单身份。

[接入、命令与输出](../../labs/python-zip-shipment-members/README.md#carrier-receipt) · [四连接竞争测试](../../labs/python-zip-shipment-members/verify_carrier.py)。2026-12-31 本机 CPython 3.13.7、SQLite 3.50.4 实测。未接真实身份系统或跨机数据库。
