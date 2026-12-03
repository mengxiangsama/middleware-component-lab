# Go HTTP：仓库对账报表断点续传

对账任务下载发货 CSV 时，连接中断后可以保留已经收下的字节，并向服务端请求剩余部分。同一下载地址可能因为报表重算而提供新版本。客户端用 `Range` 指定续传偏移，用 `If-Range` 携带旧文件的强 ETag，让服务器按文件版本决定续传或重新下载。

## 接入项目

1. 报表生成时计算交付文件字节的 SHA-256，将加引号的摘要用作强 ETag。同一个请求使用同一版本的文件和 ETag。用 [`ServeReport`](report.go) 把文件交给 Go 标准库的 `http.ServeContent`，由它处理字节范围。
2. 初次下载用普通 GET。需要续传时保存已成功落盘的字节数和该响应的强 ETag。调用 [`FetchTail`](report.go) 发送 `Range: bytes=N-`，以及包含该 ETag 的 `If-Range`。
3. 收到 `206` 时，示例校验 ETag、`Content-Range` 和剩余长度。核对通过后，把响应体追加到已有文件。收到 `200` 时，将完整响应写入另一个临时文件，下载完成后再替换旧文件。收到 `416` 时，可用响应中的文件总长度检查续传偏移。
4. 如果交付的是 [Zstandard 压缩的 CSV](../zstd-warehouse-csv-export/README.md)，对实际交付的压缩文件生成 ETag，保存的续传偏移按压缩后的字节数计算。

## 本地验证

实测使用 Go 1.24.2。测试建立回环 HTTP 服务并读取两版临时 CSV，结束后自动移除文件。

```bash
go -C labs/go-http-range-report-download test -count=1 -v
```

| 检查 | 实测结果 |
| --- | --- |
| 保存第一版前 29 字节后续传 | HTTP 206，`Content-Range: bytes 29-54/55`。只下载余下 26 字节，拼接后逐字节匹配原始 CSV |
| 用旧 ETag 请求已经重算的报表 | HTTP 200，返回完整的 71 字节和新的强 ETag |
| 当前偏移超出文件长度 | HTTP 416，`Content-Range: bytes */71` |
| 上游返回从第 28 字节开始的 206，手里的偏移是 29 | 客户端拒绝该响应，保留现有内容 |

## 官方参考

- [Go net/http ServeContent](https://pkg.go.dev/net/http#ServeContent)
- [RFC 9110 字节范围](https://www.rfc-editor.org/rfc/rfc9110.html#section-14)
- [RFC 9110 If-Range](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.5)
