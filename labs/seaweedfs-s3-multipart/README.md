# SeaweedFS + AWS SDK 分段上传发货对账文件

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
