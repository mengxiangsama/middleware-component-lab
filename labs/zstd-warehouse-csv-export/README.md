# Zstandard + Go：流式压缩与校验仓库 CSV

仓库每天要给对账系统发送发货记录。Go 可以逐块读取导出的 CSV，用 klauspost/compress 将它压缩成 `.csv.zst`，同时计算原始 CSV 的 SHA-256。接收端边解压边解析 CSV，对照发件方提供的记录数和摘要，确认当前文件可用于对账。

## 接入导出任务

1. 将导出的 CSV 作为 `io.Reader`、目标文件作为 `io.Writer` 传入 [`CompressCSV`](export.go)。方法流式写入 Zstandard 数据，成功关闭压缩器后返回原始 CSV 的 SHA-256。
2. 随压缩文件交付导出任务记录的数据行数和摘要。调用方负责关闭目标文件，再将压缩文件发布给接收端。
3. 接收端调用 [`VerifyCSV`](export.go)，传入压缩文件及清单中的记录数、SHA-256。方法检查表头、逐条解析 CSV 记录并读取完整的压缩流，再核对记录数和摘要。表头之外每条 CSV 记录计为一行，带引号字段里的换行仍属于同一条记录。

## 本地验证

需要 Go 1.25 或以上。实测使用 Go 1.26.11 和 `klauspost/compress` v1.20.5。测试在临时目录生成真实 CSV 和 Zstandard 文件，完成后自动删除。

```bash
cd labs/zstd-warehouse-csv-export
go test -count=1 -v ./...
```

| 检查 | 实测结果 |
| --- | --- |
| 512 条合成发货记录，其中一条备注带引号、逗号和换行 | 原始 CSV 31,792 字节，压缩后 579 字节，解压后读取到 512 条记录 |
| 原始 CSV 与解压 CSV 的 SHA-256 | 均为 `4c275da5ae0bf3f29bf7198583fd82449ffe449a345a7f7339745dddf188754d` |
| 截断 Zstandard 文件末尾两个字节 | 解压返回 `unexpected EOF` |
| 给完整文件传入错误的 SHA-256 或记录数 | 两种情况均校验失败 |

样本里的仓库、状态和大部分备注是重复文本，实际文件的大小取决于导出内容。

## 官方参考

- [klauspost/compress v1.20.5 Zstandard API](https://pkg.go.dev/github.com/klauspost/compress@v1.20.5/zstd)
- [Go encoding/csv](https://pkg.go.dev/encoding/csv)
- [Zstandard 格式与校验字段](https://www.rfc-editor.org/rfc/rfc8878.html#section-3.1.1)
