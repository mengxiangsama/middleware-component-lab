# sse-starlette：导出进度的断线游标过期时回到最新快照

## 这个组件在项目中解决什么问题

仓库导出页面断线后，带着收到的最后一个事件 ID=41 重连，但服务只保留了最近两条 43、44。直接补发这两条会跳过 42，页面不能把不完整历史误当连续进度。此时返回与 ID=44 同一版本的完整快照，让页面重置，再按新 ID 接增量。

## 怎么使用

1. 导出 Worker 更新任务状态、追加递增事件、裁掉超期历史。实验让 SQLite 在一次事务中处理三步。HTTP 端用同一读快照取得当前状态和事件范围，不能分别读取不同版本。
2. sse-starlette 的 `EventSourceResponse` 输出 `event`、`id` 和 JSON `data`。已给 `Last-Event-ID` 时，若它至少是“最老事件 ID−1”且不超过最新，就发送 ID 更大的事件。若太旧或是首次连接，则发送 `snapshot`，ID 与快照版本相同。未来游标报 400。
3. 客户端收到 `snapshot` 时**替换**当前进度状态，不将其混入旧增量；后续 `progress` 按 ID 应用。实验每次响应在发送当前批次后结束，下一次请求手动带游标；持续连接的生产服务还需接上实时源，避免在历史查询与订阅之间再丢一段。

在仓库根目录运行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/sse-starlette-progress-resync/requirements.txt
.venv/bin/python -B labs/sse-starlette-progress-resync/verify.py
```

| 回环 HTTP 请求 | 实测 |
| --- | --- |
| 客户端 ID=42，服务保留范围 43–44 | 补发 43 写出、44 上传 |
| 客户端 ID=41 或没有游标 | 仅收到快照 44（上传中） |
| 发布 45 后带快照 ID=44 来读 | 仅收到 45（已完成） |
| 客户端 ID=99，无该版本 | HTTP 400 |

Debian 13 x86_64、CPython 3.12.16、sse-starlette 3.4.8、Uvicorn 0.52.1、SQLite 3.53.1。实测真实 SSE 帧和本地持久状态变化；不是浏览器自动重连测试，也不含多任务授权、跨实例接管或持续订阅。正常游标下边补发边接实时流，可参考[已有 Spring WebFlux 实验](../webflux-export-progress-sse/README.md)。

参考：[sse-starlette 上游文档和示例](https://github.com/sysid/sse-starlette) · [WHATWG Last-Event-ID](https://html.spec.whatwg.org/multipage/server-sent-events.html#the-last-event-id-header)
