# 对象存储

## Apache Tika

应用在保存发货凭证前可用 Tika 从输入流识别内容类型，再按业务许可格式和文件后缀判定。运行 [Apache Tika + Java 凭证实验](../../labs/tika-upload-content-type/README.md)，核对文件声明与实际类型不同的情况，以及读取和关闭输入流的边界。[Tika Java API](https://tika.apache.org/4.2.x/using-tika/java-api/index.html)

## Restic

仓库对账任务会反复覆盖同名 CSV 时，可用 Restic 保存每次已生成的快照，复核时把历史快照 ID 和最新快照分别恢复到新目录。运行 [Restic 对账文件恢复](../../labs/restic-shipment-report-restore/README.md)，核对两份文件内容、源文件及 `check --read-data` 的结果。[Restic 恢复](https://restic.readthedocs.io/en/stable/050_restore.html)

### 月结备份缺回执时不置为通过

[按快照 ID 恢复核对业务清单](../../labs/restic-freight-close-gate/README.md)：部分输入故障仍可能保存快照；恢复精确 ID 并核对两份文件，再记通过。 [复核时隔离上轮遗留的回执](../scenarios/shipment-reconciliation-freshness.md#restore-overlay)。

### 同一路径区分日报和月结保留策略

默认分组不区分标签。运行 [Restic 月结快照分组](../../labs/restic-shipment-retention-groups/README.md)，只预览保留候选并恢复月结核对。

## Apache PDFBox

物流对账可以从供应商的文本 PDF 中读取发票号、币种和运费合计。用 PDFBox 按页面位置整理文本，再按供应商固定字段校验内容，以 `BigDecimal` 读取金额。运行 [PDFBox 运费发票](../../labs/pdfbox-freight-invoice/README.md)，核对实际 PDF 的提取结果和重复金额被拒绝的情况。[PDFBox 文字提取](https://pdfbox.apache.org/3.0/faq.html#text-extraction)

## SeaweedFS

SeaweedFS 的 S3 网关按 bucket 和对象键管理文件，可用 S3 SDK 上传和读取。应用可把订单附件或报表放在对象存储中，在业务数据库保存对象键和上传状态。

- **接入**。应用配置 S3 endpoint、区域和服务端凭据。在本地回环地址运行 `weed mini` 时，使用临时数据目录。连接本实验的 SeaweedFS endpoint 时，AWS SDK for Go v2 使用 path-style 地址。
- **搭配 AWS SDK for Go v2**。服务端为特定对象生成短时预签名 URL，浏览器或普通 HTTP 客户端持 URL 直传。应用用 `HeadObject` 核对大小和元数据，再记录上传完成。该 URL 在有效期内可重复使用，完成状态可由业务记录去重。
- **验证**。运行 [SeaweedFS + AWS SDK 直传报表](../../labs/seaweedfs-s3-presign/README.md)，核对预签名上传、下载、内容摘要和对象键约束。
- 报表文件体积较大时，用 AWS SDK 发起 S3 分段上传，为每段保存分段号和 ETag，再按序完成。运行 [SeaweedFS + AWS SDK 分段上传](../../labs/seaweedfs-s3-multipart/README.md)，核对完成对象的字节数、摘要，以及取消后上传 ID 与对象的可见性。[S3 分段上传概览](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html)
- [发货导出完成回包丢失](../scenarios/shipment-header-pagination.md#multipart-completion)时，按任务与上传尝试核对原件，再从已核对的句柄交付。见[响应丢失、短读和等长错票实测](../../labs/seaweedfs-s3-multipart/README.md#multipart-completion)。
- [发货报表读取期间撤权与重授](../scenarios/shipment-export-filter.md#private-export)时，SQLite 在对象核对后决定能否发布，交付前再检查权限。见[SeaweedFS 联调](../../labs/seaweedfs-s3-multipart/README.md#private-export)。

[SeaweedFS S3 API](https://github.com/seaweedfs/seaweedfs/wiki/Amazon-S3-API) · [AWS SDK for Go v2 S3 示例](https://docs.aws.amazon.com/sdk-for-go/v2/developer-guide/go_s3_code_examples.html#s3_Scenario_PresignedUrl_go_topic)
