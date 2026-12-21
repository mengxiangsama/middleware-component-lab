# SeaweedFS + AWS SDK 分段上传发货对账文件

**解决什么业务问题？** 发货对账文件分段上传时，服务要区分仍在暂存、已完成和已取消，防止把错版报表发给仓库。

**建议怎么使用？** 大文件需要分段重试时，先按下文记录每段回执。完成响应不明时，查[原件核对与交付](#multipart-completion)。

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
4. **交付端**在业务库中按任务、当前尝试和待核状态条件更新，旧尝试不得修改新版本。下载前[复查访问权限](../../docs/scenarios/shipment-export-filter.md#export-grant-epoch)，以后重新下载仍要从可信清单复核。示例允许并发核对，返回两个独立句柄。发布记录去重、通知和授权属于应用集成步骤，本次没有联调这些步骤。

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
