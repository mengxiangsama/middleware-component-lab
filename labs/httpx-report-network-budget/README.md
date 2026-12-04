# HTTPX 发货报表下载：单次读取超时与总耗时

## 这个组件在项目中解决什么问题

报表服务持续每隔一小段时间发几个字节，下载器的 HTTPX 读取超时不会触发，但整个下载仍可能超出任务能等的时间。HTTPX 的 `read` 限制等待下一批数据的时间，`asyncio.timeout` 另限制从请求到读完响应体的异步预算。

预期是正常慢速传输可在仅有分段超时的情况下完成；打开总预算后，太慢的传输被截断，旧版报表仍然完整。

## 怎么使用

1. 使用 Python 3.11+。在虚拟环境安装固定依赖：`python -m pip install -r labs/httpx-report-network-budget/requirements.txt`。复用一个 `httpx.AsyncClient`，按网关环境设置 connect、read、write 和 pool 超时。
2. 在 [下载入口](download.py) 外层开启 `asyncio.timeout(total_seconds)`，覆盖发请求及消费整个响应流。用 `client.stream` 及 `aiter_bytes` 读到临时文件。连接内的 `httpx.ReadTimeout` 和总预算的 `TimeoutError` 分别计数，方便定位两类失败。
3. 响应体全部读取、成功关闭临时文件后才替换正式路径；失败时只删本轮临时文件。示例为小文件，所称预算指异步网络路径，不是对慢磁盘或其他同步阻塞调用的硬中断。

```sh
python3 -B labs/httpx-report-network-budget/verify.py
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、HTTPX 0.28.1、HTTP Core 1.0.9。 [验证脚本](verify.py) 启动真实回环 HTTP 服务，无公网请求。

| 模式 | 实测结果 |
| --- | --- |
| 每 150 ms 到一段，读取超时 600 ms，无总预算 | 下载总耗时超过 600 ms，仍完整收到 5 条运单 |
| 同样发送速度，加 350 ms 异步总预算 | `TimeoutError`；旧报表不变，没有临时文件 |
| 下一段超过 600 ms 才发送 | `httpx.ReadTimeout`；旧报表不变，没有临时文件 |

实验验证 HTTP/1.1 回环及小 CSV，不涵盖边缘代理或生产吞吐；真实文件完整性可以进一步核对可信摘要和业务记录。

- [HTTPX 超时官方说明](https://www.python-httpx.org/advanced/timeouts/) · [HTTPX 异步流示例](https://www.python-httpx.org/async/) · [0.28.1 官方配置源码](https://github.com/encode/httpx/blob/0.28.1/httpx/_config.py)
