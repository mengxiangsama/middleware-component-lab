# Spring WebFlux 用 SSE 推送仓库导出进度

## 在项目中解决什么问题

仓库库存 CSV 导出由后台任务执行，页面通过一条 HTTP 连接接收读取库存、写入文件和完成等进度。Reactor Netty 承载 HTTP 连接，Spring WebFlux 把应用发布的进度流编码成 SSE。连接中断期间任务仍可推进，重连时应用按客户端上次收到的事件 ID 补发进度，之后继续推送新事件。

## 怎么接入

1. 导出任务把每一步进度写入当前任务的事件记录。每个任务有自己的递增事件 ID。[ExportProgress](src/main/java/io/github/middlewarelab/sse/ExportProgress.java) 用 Reactor 的 replay sink 保存三条示例事件，订阅时从同一个发布者读取历史及后续更新。[Reactor replay sink](https://projectreactor.io/docs/core/release/reference/coreFeatures/sinks.html)
2. [WebFlux 路由](src/main/java/io/github/middlewarelab/sse/ExportProgressRoute.java) 用 `GET /exports/{exportId}/events` 返回 `text/event-stream`，每条消息用 `ServerSentEvent` 设置 `id`、`event` 和 `data`。首次连接从任务的第一条事件开始。重连时读取请求头 `Last-Event-ID`，只返回 ID 大于该值的事件。[WebFlux 函数式路由](https://docs.spring.io/spring-framework/reference/web/webflux-functional.html) · [ServerSentEvent API](https://docs.spring.io/spring-framework/docs/current/javadoc-api/org/springframework/http/codec/ServerSentEvent.html)
3. 浏览器用 `EventSource` 监听 `progress`，用 `event.data` 更新页面。浏览器为同一个 `EventSource` 重连时会带上已收到的最后一个事件 ID，收到 `completed` 后页面可调用 `close()`。生产环境如果需要跨实例或重启后续传，应用要把进度写入共享持久存储，按任务 ID 和事件 ID 查询可重放的事件。[HTML SSE 重连规范](https://html.spec.whatwg.org/multipage/server-sent-events.html#the-last-event-id-header)

## 怎么运行和验证

使用 JDK 17，从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/webflux-export-progress-sse/pom.xml clean test
```

[HTTP 实验](src/test/java/io/github/middlewarelab/sse/ExportProgressHttpTest.java) 在本机回环地址用 Reactor Netty 启动真实 WebFlux 服务。客户端用 WebClient 解码 SSE，每次读取都有超时。测试在客户端确认收到指定事件后才推进导出状态。

| 操作 | 核对结果 |
| --- | --- |
| 任务运行中打开流 | 收到事件 `1 reading-stock`，客户端主动断开 |
| 断线期间写入 CSV，然后带 `Last-Event-ID: 1` 重连 | 先补发 `2 writing-csv`，事件 1 没有重复 |
| 客户端收到补发后才完成任务 | 同一条连接收到新事件 `3 completed`，随后流结束 |
| 请求无效游标或不存在的任务 | 分别返回 HTTP 400 和 404 |

在 JDK 17.0.16、Spring Framework 7.1.0、Reactor Netty 1.4.0 上实测通过。应用状态存放于当前 JVM 的内存中，实验验证回环 HTTP 上的客户端主动断开、带游标重连和后续推送。[Spring Framework 7.1.0](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0) · [Reactor Netty 1.4.0](https://github.com/reactor/reactor-netty/releases/tag/v1.4.0)
