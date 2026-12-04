# aiohttp TraceConfig：分清运单请求是在排队，还是已到承运商

## 这个组件在项目中解决什么问题

同一个异步客户端既下载大报表又查询运单。报表响应头早就到了，但响应体没读完，连接还占着。随后运单查询提示连接超时，不能仅凭这个错误认定承运商接口慢：查询可能一直在本地等连接，源站根本没看到。

## 怎么使用

1. 为 `ClientSession` 配置 [TraceConfig](verify.py)，记录 `on_connection_queued_start/end`，再记录 `on_request_end` 或 `on_request_exception`。用 `trace_request_ctx` 传有限的业务分类，用单调时钟统计每段延迟；不要把订单号当作指标标签。
2. `ClientTimeout(connect=...)` 包括等池位的时间，不等同于新开 TCP 连接的时间。如果有排队开始但未成功拿连接，先核对客户端池的并发和流式响应释放情况。
3. 本例的 `on_request_end` 出现在下载完之前。还要单独在业务侧记录读完流、取消或关响应的结果。对报表使用 `async with` 保证释放；如果数据出口长期占池，可考虑为查询与报表使用不同 Session 并分别设限额。不能靠一味加大池掩盖上游或本机瓶颈。

仓库根目录运行，需 Python 3：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/aiohttp-shipment-queue-telemetry/requirements.txt
.venv/bin/python -B labs/aiohttp-shipment-queue-telemetry/verify.py
```

| 实验条件 | 实测 |
| --- | --- |
| 报表收到响应头和第一段，还没释放连接 | 客户端已触发 request_end，正文仍未结束 |
| 同池查询，只有一个池位，连接等待预算 150ms | 触发 queued_start 后超时，源站收到 0 次查询 |
| 下一次查询已经排队，放行报表最后一段 | 先拿到连接，再实际到源站一次，返回 `S-102 READY` |

Debian 13 x86_64、CPython 3.12.16、aiohttp 3.14.5。实测使用真回环 HTTP 和客户端连接池，门闩仅控制报表何时结束。未测试生产网络、TLS 或长时间连接回收。已有的 [HttpClient 5 路由连接池](../httpclient5-carrier-route-pool/README.md)侧重跨承运商分配连接，本篇侧重区分等待阶段。

参考：[aiohttp 官方追踪事件](https://docs.aiohttp.org/en/v3.14.5/tracing_reference.html) · [ClientTimeout 文档](https://docs.aiohttp.org/en/v3.14.5/client_reference.html#aiohttp.ClientTimeout) · [官方追踪测试](https://github.com/aio-libs/aiohttp/blob/v3.14.5/tests/test_tracing.py)
