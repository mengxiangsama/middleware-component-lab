# Undertow 把阻塞报表查询交给 Worker

发货服务的报表路径需要等待数据库或归档，轻量状态请求需要随时返回。Undertow 默认在 XNIO I/O 线程调用 HTTP handler。报表 handler 可以先 dispatch 到 Worker，再执行阻塞逻辑，I/O 线程继续处理其他连接。[Undertow 请求生命周期](https://undertow.io/undertow-docs/undertow-docs-2.1.0/undertow-request-lifecycle.html) · [Undertow 2.4.4.Final 源码](https://github.com/undertow-io/undertow/tree/2.4.4.Final)

| 组件 | 在这个场景中的分工 |
| --- | --- |
| Undertow `HttpHandler` | 按 URL 选 handler，通过 `isInIoThread()` 核对当前执行位置。 |
| XNIO I/O 线程 | 接收和处理其他连接上的短请求。 |
| XNIO Worker | 执行经 `exchange.dispatch(...)` 移交的阻塞报表逻辑。 |

## 怎么接入

1. 引入 `io.undertow:undertow-core:2.4.4.Final`，建立发货报表和轻量状态两个 HTTP handler。[实验 POM](pom.xml)
2. 报表 handler 通过 `exchange.dispatch(() -> generateReport(exchange))` 把任务交给 Worker。在回调中调用 JDBC 或其他需要等待的操作，然后写回响应。状态 handler 直接在 I/O 线程回复少量状态数据。[HttpServerExchange 源码](https://github.com/undertow-io/undertow/blob/2.4.4.Final/core/src/main/java/io/undertow/server/HttpServerExchange.java)
3. 用不同请求验证两条路径。实验用 `CountDownLatch` 控制报表等待，先阻住报表、再查询状态，最后释放报表。返回的调试响应头用于给测试核对实际执行线程。

## 怎么运行和验证

准备 JDK 21 和可下载 Maven 依赖的网络。从仓库根目录运行。[测试源文件](src/test/java/io/github/middlewarelab/undertow/ReportDispatchTest.java)

```sh
./mvnw -B -ntp -f labs/undertow-report-dispatch/pom.xml clean test
```

2026-12-03 在 macOS ARM64、Corretto 21.0.5、Undertow 2.4.4.Final 和 XNIO 3.8.16.Final 上运行两次。服务器绑定本机回环随机端口，配置 1 个 I/O 线程和 2 个 Worker。

| 阶段 | 真实 HTTP 结果 |
| --- | --- |
| 发出报表请求并等待它进入 Worker | 初始 handler 运行在 I/O 线程，dispatch 后进入 Worker，客户端仍未收到报表。 |
| 报表保持阻塞时请求状态 | 唯一 I/O 线程返回 HTTP 200 和 `ready`，报表请求仍在等待。 |
| 释放报表 | Worker 返回 HTTP 200 和 `east:42`。 |

对照测试在原 I/O 线程直接执行报表等待。此时状态请求超时，直到释放报表后该线程才可继续处理连接。
