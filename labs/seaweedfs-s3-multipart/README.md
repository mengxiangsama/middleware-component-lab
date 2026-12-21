# SeaweedFS + AWS SDK 分段上传发货对账文件

**解决什么业务问题？** 发货对账文件分段上传时，服务要区分仍在暂存、已完成和已取消，防止把错版报表发给仓库。

**建议怎么使用？** 大文件需要分段重试时，先按下文记录每段回执。完成响应不明时，查[原件核对与交付](#multipart-completion)。读取期间换了权限或上传尝试，查[SQLite 条件发布与下载复核](#private-export)。

## 在项目中解决什么问题

发货服务会把大型对账文件交给对象存储。分段上传允许服务单独重传出错的部分，所有分段完成后再发布整个对象。SeaweedFS 提供 S3 接口和本地存储，AWS SDK for Go v2 负责发起、上传、完成和取消，业务服务可以用对象键与上传 ID 记录进度。[SeaweedFS 分段上传 API](https://github.com/seaweedfs/seaweedfs/wiki/Amazon-S3-API#multipart-upload-operations) · [Amazon S3 分段上传流程](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html)

## 两个组件怎么一起用

1. 为 AWS SDK 设置 SeaweedFS 的 `BaseEndpoint` 与 `UsePathStyle: true`，使用目标 bucket 的访问凭据。调用 `CreateMultipartUpload`，记录返回的 `UploadId`。[SeaweedFS 快速开始](https://github.com/seaweedfs/seaweedfs/wiki/Quick-Start-with-weed-mini) · [AWS SDK for Go v2 的 S3 示例](https://docs.aws.amazon.com/sdk-for-go/v2/developer-guide/go_s3_code_examples.html)
2. 每次用同一个 `UploadId` 和对应的 `PartNumber` 调用 `UploadPart`。记录返回的 `ETag`，再按分段号顺序传给 `CompleteMultipartUpload`。按 S3 约定，非最后一段至少是 5 MiB。本例用 5 MiB 的第一段和 1 KiB 的尾段。完成后下载对象，按原始字节流核对总长度和 SHA-256。[S3 分段大小](https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html) · [CompleteMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html)
3. 如果任务确定取消，使用原 `UploadId` 调用 `AbortMultipartUpload`。实验在另一个对象键上传首段，用 `ListParts` 查到暂存记录，随后取消并检查该上传 ID 与对象都不可查询。[AbortMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_AbortMultipartUpload.html)

## 怎么运行和验证

准备 Go 1.24+ 和 SeaweedFS 4.56 的官方 `weed`。macOS ARM64 使用发布页的 `darwin_arm64.tar.gz`，SHA-256 为 `46186e35caa72780d563b6f1f6bdb56d4fc0d4f0d6d2fa62085baca29a3e3f62`。解包后在仓库根目录运行以下命令。测试启动本机回环的 `weed mini`，用临时数据目录和临时凭据，退出时清理进程和数据。[SeaweedFS 4.56 发布包及摘要](https://github.com/seaweedfs/seaweedfs/releases/expanded_assets/4.56)

```sh
cd labs/seaweedfs-s3-multipart
WEED_BINARY=/absolute/path/to/weed go test -count=1 -v -timeout=60s ./...
```

2026-12-03 在 macOS 26.5 ARM64、Go 1.24.2、SeaweedFS 4.56 和 AWS SDK for Go v2 S3 模块 1.95.0 上完成两次独立验证。

| 阶段 | 实测结果 |
| --- | --- |
| 完成两段并下载 | 第一段 5,242,880 字节，尾段 1,024 字节，完整对象 5,243,904 字节，SHA-256 与原始内容一致。 |
| 另一上传首段完成后取消 | 取消前 `ListParts` 返回一段，取消后为 HTTP 404 `NoSuchUpload`。取消前后的 `HeadObject` 均为 HTTP 404。 |
| 查询 bucket | `ListObjectsV2` 只列出完成的对象，`ListMultipartUploads` 没有未完成的上传。 |

完整对象的 SHA-256 是 `d2c58bbad64fa846f829d238f810d4f446e4a2e26becf45851cbc350dfbe425e`。

<a id="multipart-completion"></a>

## 分段上传点了完成，没收到响应，还能把发货报表交给仓库吗？

**解决什么业务问题？** 50 万票的运费 CSV 已经分两段传完。导出服务等不到完成回包，随后查上传 ID 又报 `NoSuchUpload`。若直接重做，可能用新数据覆盖原件。若只看文件大小和运费合计，可能把两票费用对调的文件交出去。

**建议怎么使用？** 上传前先冻结原件和任务清单。完成结果不明时，只读核对该次尝试的确切对象。匹配就用刚核对过的那份字节，读不全则暂缓，确认不符则隔离。这个办法需要能重读整个对象，也要为每个并发下载预留一份临时磁盘空间。小文件可以直接用[同库冻结与发布](../../docs/scenarios/shipment-header-pagination.md#frozen-xlsx-retry)。接收供应商上传的表格时，另看[导入续传](../../docs/scenarios/shipment-file-import.md#byte-resume)。

### 接到导出服务

1. **生成端**在创建上传前保存 [Export 清单](verify_export.go)。用服务端生成的任务号、尝试号、私有 bucket 和本次独占的 key，另存非空原文件的字节数与完整 SHA-256。使用简短的 ASCII 标识。清单保存在可信业务记录里，从原件计算，不从待核对的对象反推。限制单文件大小和并发数。这里从一份已生成的 CSV 开始，假定行内容在导出时已经核对。
2. **上传端**用 `Export.Begin` 创建分段上传，在元数据中带上 `export-job` 与 `export-attempt`。保存上传 ID、各段编号与 ETag，按上文的顺序完成。每次新尝试分配新 key，不让晚到的旧尝试覆盖新文件。正常走 SDK 的完成结果，HTTP 200 头也可能跟着错误正文。段 ETag 用于组装，整件另核摘要。
3. **恢复端**从任务记录读取原清单，给单次核对设超时，调用 `file, err := job.OpenVerified(ctx, sdk, privateDir)`。函数只发起一次 GET 操作，使用该响应的元数据、长度和正文。在私有目录创建临时文件，打开后立即移除文件名，按流写入，最多读预期长度加一字节。核对通过才从头返回句柄。适用于允许删除已打开文件的本机文件系统。应用要在使用后调用 `file.Close()`。不要先向用户写响应正文，也不要核对完再按 key 发起第二次 GET。
4. **交付端**在业务库中按任务、当前尝试和待核状态条件更新，旧尝试不得修改新版本。下载前[复查访问权限](../../docs/scenarios/shipment-export-filter.md#export-grant-epoch)，以后重新下载仍要从可信清单复核。示例允许并发核对，返回两个独立句柄。这项测试只核对对象。单机发布去重和授权另见[SQLite 与 SeaweedFS 联调](#private-export)，通知仍需应用处理。

| 核对结果 | 接下来怎么做 |
| --- | --- |
| 匹配且业务上仍可交付 | 读取返回的句柄。只证明读到的内容符合清单，不能反推哪次请求使对象生效 |
| 404、超时、缺少长度或正文中断 | 保留待核。确认凭据与 key 后对原件有限退避重查。若仍有分段，先对照本地分段回执和原任务状态，不自动取消、重建或重发完成请求 |
| `errors.Is(err, ErrConflict)` | 已读到的任务、尝试、已知长度或内容和清单不符，停止交付，保存证据查版本。需要重新上传时由业务确认后另开尝试 |
| 拒绝访问、磁盘或配置错误 | 暂停并修复权限、私有目录或空间问题。无法确认结果时转人工核对，禁止把读取失败登记成已取消 |

### 复现和核对

按上文准备 Go 1.24+ 与官方 SeaweedFS 4.56，在仓库根目录执行。把路径换成已核对发布摘要的 `weed` 绝对路径。测试使用[回环实例和临时凭据](seaweed_fixture_test.go)，禁用 SDK 自动重试。普通运行不要求竞态检测工具链。

```sh
cd labs/seaweedfs-s3-multipart
WEED_BINARY=/absolute/path/to/weed go test -run '^TestExportCompletionUnknown$' -count=1 -v -timeout=65s ./...
WEED_BINARY=/absolute/path/to/weed go test -count=1 -v -timeout=60s ./...
```

**2026-12-21 实测**　macOS 26.5 arm64、Go 1.24.2、SeaweedFS 4.56、AWS SDK for Go v2 核心 1.41.0、S3 1.95.0。[恢复测试](verify_export_test.go)和[正常完成、取消回归](multipart_test.go)均通过。分段上传、完成、查询、取回和同键替换都使用真实单节点。故障由测试客户端注入，未切断系统网络。

| 操作 | 观测结果 |
| --- | --- |
| 两段已传，还没完成 | GET 为 404，`ListParts` 仍有两段，不返回文件 |
| 服务端返回完成响应，客户端读完后丢弃 | SDK 收到错误。已没有未完成上传，原 ID 的 `ListParts` 返回 `NoSuchUpload`。主动取消的旧例也得到此错误，但那边没有对象 |
| 将真实 GET 截到 1,024 字节，或隐藏长度 | 两次均不返回句柄，保留待核。随后两个并发读取均得到原件 |
| 保持内容不变，分别改清单的任务、尝试、预期长度、摘要 | 四次均拒绝交付 |
| 先拿到通过核验的句柄，再用同一个 key 替换对象，把前两票的 120 和 90 分对调 | 任务、尝试、长度不变，总额仍为 500,208 分。新读取因摘要不符被拒，先前的句柄逐字节等于原件 |

核对日志中的 `500000 rows, 5500015 bytes` 与摘要 `35b648a79abfb39e5629fa6ef88e1789e100ad853da974f3ff6f9e92b3127fbb`。示例使用合成 CSV，未联调上游 MySQL 或 XLSX 生成、跨区域恢复、对象锁、实际断电、下载网关或 Amazon S3 服务。

官方资料见 [SeaweedFS S3 操作表](https://github.com/seaweedfs/seaweedfs/wiki/Amazon-S3-API)、[完成请求的响应语义](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html)、[GetObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html) 和 [AWS SDK for Go 示例](https://docs.aws.amazon.com/sdk-for-go/v2/developer-guide/go_s3_code_examples.html)。

<a id="private-export"></a>

## 大报表还在读取，店铺权限撤回又重授，能把旧文件发给同一个人吗？

**解决什么业务问题？** 仓库员工申请导出发货明细。报表分段上传后，后台要读回整件才能确认发布。若这期间员工已调离店铺，旧任务就不能发布。已发布的文件也要在交付前再查一次权限。即便员工后来调回原店，也只允许用新授权申请新任务。

**建议怎么使用？** 单机服务已有私有对象存储、能整件重读且有足够临时盘时，用 SQLite 记录授权代号和任务清单，用 SeaweedFS 保存分段上传的 CSV。应用在读取对象前和交付前分别查库。小报表可直接在 [MySQL 保存私有文件](../mysql-shipment-header-page/README.md#export-grant-epoch)，省掉跨存储核对。只关心上传有没有成功时，见[完成响应丢失](#multipart-completion)。

### 从申请到下载

1. **任务登记**　按 [delivery.sql](delivery.sql) 初始化本机 SQLite 文件。通过 go-sqlite3 打开，每个连接启用 `_foreign_keys=on`，测试另设 `_busy_timeout=3000`。授权服务在 `shop_access` 保存租户、账号、店铺、授权代号和有效状态。所有影响访问范围的变更都必须同时推进代号。保留授权行，禁止以旧代号重建。示例的 `SetActive` 用期望代号处理停用或恢复，初始授权和其他角色变更由应用负责。
2. **冻结原件**　从可信会话确定 `Scope`，在生成前读取有效代号。以全局唯一任务号、这个代号、固定的 bucket、原件长度与 SHA-256 调用 [Gate.Register](delivery.go)。任务号只允许 1 到 100 个英文字母、数字、下划线或连字符。相同任务与清单重试不重置进度。换范围、换摘要、换代号均不能复用同号。使用只允许服务端写入的专用对象前缀。
3. **分段上传**　用 `Pending` 取得指定尝试的清单。对象键为 `exports/任务号/尝试号.csv`。复用 [Begin 与 OpenVerified](verify_export.go)，按[上传示例](delivery_test.go)上传。应用另存上传 ID 和每段回执。只有业务决定废弃未发布的旧尝试时才用 `Supersede` 推进编号，重复推进旧编号不会再加一。原件变动需新任务。
4. **发布**　`Publish` 在数据库事务外读回并核对整件。随后一条条件更新同时核对授权、原清单、尝试和待发布状态。只有 `true, nil` 表示本次改变了发布状态，`false, nil` 表示同一尝试已发布。提交回包不明时可按原任务和尝试重查或重试。发布记录不赋予下载权限。
5. **下载**　服务只接收任务标识，从认证上下文重新取得范围。调用 `OpenForDelivery`，第一次查询通过后再取对象。完整核对后用新的 SQLite 语句确认授权与清单仍匹配，成功才返回句柄。调用方读完关闭。不可将读事务跨越 GET，也不要绕过服务发放静态直链。

### 失败和恢复

| 现象 | 服务端动作 |
| --- | --- |
| `ErrUnavailable` | 不交付。检查是否已撤权、换代、尝试过期或任务尚未发布。重新授权后新建任务，不把旧任务迁到新代号 |
| 锁等待超时、数据库或对象读取失败 | 暂停交付，按原标识有限退避重试，从头核对权限。数据库故障不能回退到上次允许结果 |
| `ErrConflict` | 记录和隔离不符的原件，核查权威清单。发布行保留，下载依然拒绝。不要用新文件的摘要反写旧任务 |
| 撤权后对象仍在 | 业务入口立即按代号判定。清理要另查对象归属、在用状态和保留期，不能把删除对象作为撤权机制 |

**保障止于最后一次数据库复核。** 已经交出的句柄仍能读，最后一次查询与发送首字节之间也有窗口。每次发布核验与下载都要整件读取、落到私有临时目录，需限制文件大小和并发。单库授权更新和发布写入按 SQLite 写事务串行，上传和业务库之间没有分布式事务。数据库回档、外部撤权尚未同步和存量签名链接都需要另行处理。

### 运行与结果

按上文准备官方 SeaweedFS 4.56 和 Go 1.24+，另需启用 cgo 和可用的 C 编译器。依赖版本见 [go.mod](go.mod)。在仓库根目录运行，替换为实际二进制路径。默认不带 `exportgate` 的测试只覆盖原有分段生命周期及原件核对。

```sh
cd labs/seaweedfs-s3-multipart
WEED_BINARY=/absolute/path/to/weed go test -tags exportgate -run '^TestPrivateExportGate$' -count=1 -v -timeout=90s ./...
WEED_BINARY=/absolute/path/to/weed go test -race -tags exportgate -count=1 -v -timeout=150s ./...
```

**2026-12-21 实测**　macOS 26.5 arm64、Go 1.24.2、SeaweedFS 4.56、AWS SDK for Go v2 S3 1.95.0、go-sqlite3 1.14.33、SQLite 3.51.1。[真实联调断言](delivery_test.go)暂停客户端读取真实 GET 的第一批字节，在另一连接提交变更，再继续读。每份合成报表有 50 万票，共 5,500,015 字节。

| 检查 | 结果 |
| --- | --- |
| `report` 尝试 1 读取中换成尝试 2 | 旧尝试不能发布。两个发布者同时读完尝试 2，仅一个更新状态。换连接池重试仍是尝试 2、已发布 |
| 错租户、错账号、错店铺或直接请求对象 | 三种其他范围均有自身授权，仍拿不到这份文件。匿名 GET 返回 403 |
| 下载中关闭该请求使用的数据库连接池 | 返回数据库错误，没有交付句柄 |
| `late` 正在核验发布，同时读取已发布的 `report`，此时从代号 1 撤权到 2，再恢复到 3 | `late` 仍未发布，`report` 留有历史发布记录，两条在途操作都被拒绝。之前已交出的句柄仍读到原内容 |
| 在代号 3 申请 `fresh`，之后把对象等长替换 | 新任务先正常交付，旧任务仍被拒绝。替换后重新下载报内容冲突，历史发布记录不变 |

仅联调本机 SQLite、单节点 S3 接口和服务端文件句柄。未接真实用户身份、线上 HTTP 下载网关、跨机共享库、XLSX 生成、通知或对象回收。官方资料见 [SQLite 隔离](https://www.sqlite.org/isolation.html)、[条件更新](https://www.sqlite.org/lang_update.html)、[UPSERT](https://www.sqlite.org/lang_upsert.html)、[go-sqlite3 连接参数](https://github.com/mattn/go-sqlite3/blob/v1.14.33/README.md) 和 [SeaweedFS S3 操作](https://github.com/seaweedfs/seaweedfs/wiki/Amazon-S3-API)。
