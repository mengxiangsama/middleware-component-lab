# Go HTTP：仓库对账报表断点续传

对账任务下载发货 CSV 时，连接中断后可以保留已经收下的字节，并向服务端请求剩余部分。同一下载地址可能因为报表重算而提供新版本。客户端用 `Range` 指定续传偏移，用 `If-Range` 携带旧文件的强 ETag，让服务器按文件版本决定续传或重新下载。要交付指定任务的原件，先看[断线后核对成品与并发发布](#pinned-download)。

## 接入项目

1. 报表生成时计算交付文件字节的 SHA-256，将加引号的摘要用作强 ETag。同一个请求使用同一版本的文件和 ETag。用 [`ServeReport`](report.go) 把文件交给 Go 标准库的 `http.ServeContent`，由它处理字节范围。
2. 初次下载用普通 GET。需要续传时保存已成功落盘的字节数和该响应的强 ETag。调用 [`FetchTail`](report.go) 发送 `Range: bytes=N-`，以及包含该 ETag 的 `If-Range`。
3. `FetchTail` 只检查传输头。206 的 ETag、范围和剩余长度核对通过后，仍要完整读完并核对拼接后的文件。200 可能带来另一版整份响应，不能追加或直接覆盖原件。416 提供的总长可用来核对偏移。调用者负责关闭成功响应的正文。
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

<a id="pinned-download"></a>
## 续传返回 206，为什么仓库对账仍会多出 800 分？

**解决什么业务问题？** 下载发货 CSV 时留下 39 字节。第一票的 120 分在本地变成了 920 分，文件长度没变。服务器从正确位置补回第二票的 90 分。即使 ETag、范围和总长都对，直接拼接还是会把 210 分报成 1,010 分。

**建议怎么使用？** 下载指定任务的原件时，让发布端留存可信的成品长度和完整字节的 SHA-256。使用 [DownloadPinned](pinned.go) 在最终文件出现前复核整份内容。小文件直接整份下载更简单。大文件续传可节省带宽，但本例需要复制前缀、留出一份完整文件的空间并重读核验。只关心最新版本时，可以重新取得授权和新清单，另存到新任务的路径。

### 在下载 Worker 中接入

1. 生成端冻结实际交付的字节，将任务、版本、长度、摘要绑定。服务端 [ServeReport](report.go) 的强 ETag 约定为加双引号的小写十六进制摘要。读取时用同一份不可变文件。正在换版时服务端还要[固定一次读取](../../docs/scenarios/shipment-export-filter.md#single-download-version)。
2. 下载端每次先验证当前权限，包括本地重试。清单须来自可信的任务记录，不能用这次下载响应自己声明的摘要作依据。把已持久化的、对应原任务的前缀文件只读交给下载函数。没有可靠前缀就传空路径。示例只接收非空文件、已知长度、无透明压缩的单段响应，使用带截止时间的上下文或客户端。
3. 前缀、目标和同目录候选放在应用独占的可信本地目录。目标按任务和版本固定，发布后不改写、不删除。目标文件系统须支持创建硬链接。候选关闭后重读长度和摘要，再用 `os.Link` 发布到尚不存在的目标名。同名已存在时重验内容，同版成功，异版报 `ErrConflict`。不回退到覆盖式改名。

```go
// 接入片段。digest 是任务清单中已解码的 [32]byte，size 为 int64。
want := reportdownload.Manifest{Size: size, SHA256: digest}
err := reportdownload.DownloadPinned(ctx, client, url, partialPath, finalPath, want)
```

| 下载结果 | 如何恢复 |
| --- | --- |
| 206 | 核对唯一 ETag、起止位置、总长和剩余长度。只往新候选写前缀和响应体。尾段截断会失败，原前缀不变，网络恢复后可重试。 |
| 200 | 服务器可能忽略范围，也可能地址已换版。只接收匹配清单的完整响应，从零写入。版本不符时找回指定原件，不能借新版完成旧任务。 |
| 416 | 保留前缀，检查版本、总长度和偏移。前缀已等于清单长度时直接在本地核对完整内容，不能只看长度就交付。 |
| `ErrIntegrity` | 前缀或尾段可能已损坏，确认清单仍有效后传空前缀整份重下。保留原文件供核查。 |
| 同名冲突或结果不明 | 异版冲突先核对任务与路径。发布后清理失败也可能返回错误，按原清单重试会先核对已存在的成品，不要先删目标。 |

本例从已有前缀起步，失败时不保存本次新收到的半段。调用者管理前缀留存和重试次数。没有验证断电持久性、进程强停后的候选清理、跨机共享盘、对象存储、代理或真实鉴权。强停后须核对成品及遗留候选归属。清单证明字节一致，源报表业务数据是否正确还需[和导出快照核账](../../docs/scenarios/shipment-header-pagination.md#waybill-snapshot)。

### 复现和核对

从仓库根运行。Go 1.24.2，无第三方依赖。竞态检测需要支持的平台和 C 工具链。

```sh
go -C labs/go-http-range-report-download test -count=1 -v
go -C labs/go-http-range-report-download test -race -count=10 -timeout=80s ./...
go -C labs/go-http-range-report-download vet ./...
```

2026-12-20 北京时间，macOS 26.5 arm64、APFS、Go 1.24.2。原有[范围测试](report_test.go)和新增[回环 HTTP 与本机文件断言](pinned_test.go)通过，竞态检测十轮及 vet 通过。关键输出如下。

```text
CONTROL HTTP 206 header checks pass, 55 bytes, wrong fee=1010 instead of 210
rejected bad prefix, bad tail, short body, new version, stale header, duplicate ETag and 416; partial preserved
retry: HTTP 206 prefix=39 tail=16, published 210 cents; replay without request
same-version 200 uses only the full body; fresh GET bypasses a damaged prefix
complete local copy verified, different destination version refused without overwrite
different=false accepted=2 conflicts=0, one verified file
different=true accepted=1 conflicts=1, one verified file
```

测试逐字节检查两票成品、失败后的前缀和目录。同一进程中两个下载协程都到达服务后才放行，同版都成功，异版只有一个成功，胜者顺序不固定。临时副本只看长度时错误前缀被接纳，改用覆盖式改名时一个调用者成功后读到另一版，两项均触发断言。

[Go 1.24.2 范围实现](https://github.com/golang/go/blob/go1.24.2/src/net/http/fs.go) · [上游 HTTP 测试](https://github.com/golang/go/blob/go1.24.2/src/net/http/fs_test.go) · [按指定长度复制](https://pkg.go.dev/io#CopyN) · [创建硬链接](https://pkg.go.dev/os#Link) · [If-Range 语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.5)
