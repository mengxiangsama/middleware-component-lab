# HTTPX 发货报表下载：单次读取超时与总耗时

## 这个组件在项目中解决什么问题

报表服务持续每隔一小段时间发几个字节，下载器的 HTTPX 读取超时不会触发，但整个下载仍可能超出任务能等的时间。HTTPX 的 `read` 限制等待下一批数据的时间，`asyncio.timeout` 另限制从请求到读完响应体的异步预算。

预期是正常慢速传输可在仅有分段超时的情况下完成；打开总预算后，太慢的传输被截断，旧版报表仍然完整。

## 怎么使用

1. 使用 Python 3.11+。在虚拟环境安装固定依赖：`python -m pip install -r labs/httpx-report-network-budget/requirements.txt`。复用一个 `httpx.AsyncClient`，按网关环境设置 connect、read、write 和 pool 超时。
2. 在 [下载入口](download.py) 外层开启 `asyncio.timeout(total_seconds)`，覆盖发请求及消费整个响应流。用 `client.stream` 及 `aiter_raw` 读到临时文件。连接内的 `httpx.ReadTimeout` 和总预算的 `TimeoutError` 分别计数，方便定位两类失败。
3. [整份核验](#full-download)通过、成功关闭临时文件后才替换正式路径；失败时只删本轮临时文件。示例为小文件，所称预算指异步网络路径，不是对慢磁盘或其他同步阻塞调用的硬中断。

```sh
python3 -B labs/httpx-report-network-budget/verify.py
```

## 怎么核对结果

2026-12-04 原版验证，Debian 13 x86_64 云电脑、CPython 3.12.16、HTTPX 0.28.1、HTTP Core 1.0.9。 [验证脚本](verify.py) 启动真实回环 HTTP 服务，无公网请求。

| 模式 | 实测结果 |
| --- | --- |
| 每 150 ms 到一段，读取超时 600 ms，无总预算 | 下载总耗时超过 600 ms，仍完整收到 5 条运单 |
| 同样发送速度，加 350 ms 异步总预算 | `TimeoutError`；旧报表不变，没有临时文件 |
| 下一段超过 600 ms 才发送 | `httpx.ReadTimeout`；旧报表不变，没有临时文件 |

实验验证 HTTP/1.1 回环及小 CSV，不涵盖边缘代理或生产吞吐；新版另核对可信摘要，业务记录是否齐全仍需上游核账。

- [HTTPX 超时官方说明](https://www.python-httpx.org/advanced/timeouts/) · [HTTPX 异步流示例](https://www.python-httpx.org/async/) · [0.28.1 官方配置源码](https://github.com/encode/httpx/blob/0.28.1/httpx/_config.py)

<a id="full-download"></a>
## 整份报表下载后如何保护上次的对账文件？

[发货导出场景](../../docs/scenarios/shipment-export-filter.md#full-download)中，旧实现仅用 raise_for_status() 检查状态。实测 206 只含表头和 S-101 仍会替换旧文件。新版要求任务服务先提供绑定本次导出版本的可信清单，包含原始 CSV 的正字节数和小写 64 位十六进制 SHA-256。不要从待核验的下载响应临时生成预期值。

在异步任务中复用客户端，目标目录须已存在。调用方需新增两个必填参数。

~~~python
await download_report(client, url, destination, total_seconds=30,
                      expected_size=manifest["bytes"], expected_sha256=manifest["sha256"])
~~~

请求 identity 编码，拒绝非 200、带 Content-Range 或非 identity 编码的响应。逐块计算摘要，超长提前终止，读完再检查长度及摘要。网络超时可对同一版本有限退避重试。内容不符时先核对版本与来源，禁止继续导入。重复下载同版本结果一致。多个任务共用目标时需另行串行化并检查版本，单次替换不能阻止旧任务晚到覆盖。

2026-12-28，macOS 26.5 arm64，CPython 3.13.7，HTTPX 0.28.1、httpcore 1.0.9。按上方命令连续运行三次，真实回环 HTTP/1.1 均输出：

~~~text
rejected=7 previous=kept retry=5 shipments replay=same
read timeout only: complete, exact CSV
whole-body budget: timeout, old CSV preserved
single chunk stalls: ReadTimeout, old CSV preserved
~~~

七项分别为 206、204、200 携带范围头、短文件、运费 120 等长改为 920、追加重复行和声明 gzip。每次均断言旧文件字节不变、无残留 .part。完整响应重试及重放都逐字节匹配五票。清单来自测试基准，未验证清单服务、生产鉴权、对象存储、并发写入或断电恢复。

[HTTPX 状态判断](https://raw.githubusercontent.com/encode/httpx/0.28.1/httpx/_models.py) · [异步流](https://raw.githubusercontent.com/encode/httpx/0.28.1/docs/async.md) · [上游测试](https://raw.githubusercontent.com/encode/httpx/0.28.1/tests/models/test_responses.py) · [HTTP 语义](https://www.rfc-editor.org/rfc/rfc9110.html)
