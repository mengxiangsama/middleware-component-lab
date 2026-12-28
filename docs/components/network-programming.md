# 网络编程

[承运商下单应答丢失](../scenarios/carrier-create-unknown.md)：真实回环 HTTP 客户端和本地 SQLite 联动，按原单查找，不凭 HTTP 状态判断运单结果；同一引用查出不同运单时，[先持久化回执再恢复冲突处理](../scenarios/carrier-create-unknown.md#receipt-inbox)，不用重新请求来猜测丢失的内容。 若首次入库前停机，先确认上游是否保留副本，再选[持久消息重投或暂停复核](../scenarios/carrier-create-unknown.md#receipt-redelivery)。消息已发布却写了另一票的引用时，见[错票隔离的条件](../scenarios/carrier-create-unknown.md#wrong-ticket)。

## Netty

[WebSocket 实验 POM](../../labs/netty-websocket/pom.xml) 固定使用 `io.netty:netty-codec-http:4.2.21.Final`，其传递依赖提供同版本的 NIO 传输和 `netty-handler`。服务端在 JVM 内运行，仓库没有 Netty 服务镜像。WebSocket 回显实验使用 JDK 自带的 `java.net.http.WebSocket` 做集成测试，客户端随 JDK 提供。读空闲实验直接向嵌入式 Channel 注入入站消息，无需运行客户端或服务端进程。[Netty 4.2.21.Final 发布记录](https://netty.io/news/2026/11/16/4-2-21-Final.html)

| 主要功能 | 教程状态 |
| --- | --- |
| NIO 服务端引导、EventLoop 和 Channel Pipeline | 待补 · [WebSocket 回显实验](../../labs/netty-websocket/README.md#服务端怎样处理消息)展示 Pipeline 的用法 |
| HTTP 编解码、WebSocket 握手、控制帧及消息聚合 | 已有教程 · [WebSocket 回显实验](../../labs/netty-websocket/README.md) |
| 读空闲事件与连接关闭 | 已有教程 · [读空闲时回收长连接](#读空闲时回收长连接) |
| 写空闲与双向空闲事件、应用层心跳 | 待补 |
| TCP 自定义协议的帧边界与编解码 | 已有教程 · [发货终端长度字段分帧](../../labs/netty-length-field-framing/README.md) |
| ByteBuf 池化与引用计数 | 已有教程 · [异步交接发货帧](../../labs/netty-retained-frame-worker/README.md) |
| 写缓冲水位线与背压 | 已有教程 · [Node.js 发货导出](../../labs/node-stream-export-backpressure/README.md) |
| TLS 握手与加密 | 待补 |

### 读空闲时回收长连接

适用于客户端承诺定期发送业务消息或心跳的长连接。例如设备按固定周期上报，网络断开后服务端可能仍持有连接，读空闲事件可触发回收。阈值要覆盖正常上报间隔和抖动。客户端允许长时间静默时，需要先约定心跳或调整回收策略，否则正常连接也会被关闭。

使用 Java 17+ 和仓库 Maven Wrapper。[可运行示例](../../labs/netty-websocket/src/test/java/io/github/nettylab/ReadIdleTimeoutTest.java) 复用 WebSocket 实验的依赖，在每个待监测的连接 Pipeline 中依次添加两个处理器。

```java
channel.pipeline().addLast(new IdleStateHandler(10, 0, 0), new CloseOnReadIdle());
```

三个参数分别是读、写和双向空闲秒数，`0` 关闭对应检测。每个连接创建自己的 `IdleStateHandler`，完成一次入站读取后重新计算读空闲时间。`CloseOnReadIdle` 在 `userEventTriggered` 收到 `READER_IDLE` 时调用 `ctx.close()`，其他事件继续向下传播。将检测器放在可能消费入站消息的处理器之前，可以把这些入站消息也计入读活动。本例直接关闭 Channel。协议需要先发送关闭帧时，应由协议处理器执行关闭流程。

从仓库根目录运行实验。测试冻结 `EmbeddedChannel` 的 EventLoop 时钟，每次推进后显式执行到期的调度任务，无需等待真实时间。

```bash
./mvnw -B -Dmaven.repo.local="$PWD/target/netty-maven-cache" -f labs/netty-websocket/pom.xml clean verify
```

| 模拟时间 | 操作与预期结果 |
| --- | --- |
| 第 6 秒 | 注入一次入站消息，下游收到原消息。 |
| 第 10 秒 | 初始检查点到达，距上次读取只有 4 秒，连接仍活跃。 |
| 第 16 秒 | 距上次读取已满 10 秒，触发读空闲事件，连接关闭。 |

2026-11-23 在 macOS arm64、OpenJDK 17.0.16 上执行上述命令。测试确认第 6 秒的消息到达下游，第 10 秒连接仍活跃，第 16 秒连接已关闭。原有 WebSocket 回显测试也通过。

官方资料

- [Netty 4.2 IdleStateHandler API](https://netty.io/4.2/api/io/netty/handler/timeout/IdleStateHandler.html)
- [Netty 4.2 EmbeddedChannel API](https://netty.io/4.2/api/io/netty/channel/embedded/EmbeddedChannel.html)
- [Netty 4.2.21.Final IdleStateHandler 源码](https://github.com/netty/netty/blob/netty-4.2.21.Final/handler/src/main/java/io/netty/handler/timeout/IdleStateHandler.java)

### 用长度字段拆分发货终端的 TCP 消息

终端先写四字节正文长度，再发送 UTF-8 数据。服务端将 `LengthFieldBasedFrameDecoder` 放在业务处理器前，先拼出完整消息，再用 `LengthFieldPrepender` 编码回复。运行 [Netty TCP 分帧](../../labs/netty-length-field-framing/README.md)，核对一条半包、两条合并、上限正文和超长声明导致的单连接关闭。[Netty 解码器](https://netty.io/4.2/api/io/netty/handler/codec/LengthFieldBasedFrameDecoder.html)

### 交给工作线程时保留入站 ByteBuf

`SimpleChannelInboundHandler` 返回后 Netty 释放入站引用。异步处理前可用 `retainedSlice()` 保留一份，任务完成时释放。运行 [Netty 发货帧线程交接](../../labs/netty-retained-frame-worker/README.md)，核对 worker 读取、正常完成及线程池拒绝时的引用计数。[Netty 引用计数](https://netty.io/wiki/reference-counted-objects.html)

**导出写缓冲水位**：运行 [Netty 写水位与恢复](../../labs/netty-export-write-watermark/README.md)，观察子连接排队后暂停生成、刷新后恢复、真实客户端数据顺序。

## Undertow

当 HTTP 报表需要等待数据库时，可用 `HttpServerExchange.dispatch(...)` 把任务交给 XNIO Worker，留出 I/O 线程处理状态等短请求。运行 [Undertow + XNIO 报表实验](../../labs/undertow-report-dispatch/README.md)，保持报表阻塞，同时在真实 HTTP 请求中核对状态响应和执行线程。[Undertow 请求生命周期](https://undertow.io/undertow-docs/undertow-docs-2.1.0/undertow-request-lifecycle.html)

## Helidon SE

使用 Helidon SE WebServer 处理会等待外部结果的请求时，可以用 `Thread.currentThread().isVirtual()` 在测试中核对处理器的实际执行线程。运行 [Helidon SE 发货请求](../../labs/helidon-virtual-shipment-requests/README.md)，让承运商请求等待，并在释放前用另一个真实 HTTP 请求查询服务状态。[Helidon WebServer](https://helidon.io/docs/v4/se/webserver/webserver)

## Aeron

同机进程或应用模块要快速交接发货信号时，用 Aeron MediaDriver 为 `aeron:ipc` 管理共享日志缓冲区。发布端处理 `offer()` 的返回码，订阅端通过 `poll()` 推进读取位置。运行 [Aeron + Java IPC 背压实验](../../labs/aeron-ipc-back-pressure/README.md)，让订阅暂停到发布受拒，再恢复读取并重试同一条记录。[Aeron 发布与订阅](https://aeron.io/docs/aeron/publications-subscriptions/)

## gRPC

gRPC 通过远程方法连接服务。用 [Protocol Buffers](#protocol-buffers) 定义服务和消息，在 Java 构建中生成两端接口。客户端从 Channel 创建 Stub，并为 RPC 指定截止时间。服务处理方法在当前 gRPC Context 中继续发起调用时，下游使用剩余预算。[gRPC Java 接入示例](https://grpc.io/docs/languages/java/basics/) · [截止时间传播](https://grpc.io/docs/guides/deadlines/)

运行 [订单查询调用库存实验](../../labs/grpc-deadline/README.md)，用两个本机服务验证完整响应、下游收到的截止时间和客户端超时。

[Python gRPC 运费预览](../../labs/grpc-python-freight-cancel/README.md)：手动传剩余预算和提前取消，核对下游确实停止计算。成功应答还要[区分未报价与免运费](../scenarios/carrier-create-unknown.md#preview-cents)。

### 搭配 grpc_health_probe 检查库存服务

用 `grpc-services` 注册标准 Health 服务，把 `readiness` 关联到依赖是否可用，把 `liveness` 关联到进程能否继续运行。运行 [gRPC Java + grpc_health_probe](../../labs/grpc-health-probe/README.md) 核对启动、依赖故障和恢复时的探针结果。需要部署时，参照 [Kubernetes 探针](release-tools.md#kubernetes-probes) 填写数字端口和健康服务名。

发货服务重启时，调用方可给允许等待的读请求开启 Wait-for-Ready，并为整次 RPC 设置截止时间。运行 [gRPC Wait-for-Ready 实验](../../labs/grpc-wait-for-ready/README.md)，核对连接处于 `TRANSIENT_FAILURE` 时默认调用的状态，以及后端恢复或持续缺席时待处理请求的结果。[gRPC Wait-for-Ready](https://grpc.io/docs/guides/wait-for-ready/)

### 按客户端需求接收服务端流

当发货流的消费端每次只想处理一条记录时，用 `ClientResponseObserver` 在 `beforeStart` 关闭自动入站请求并设初始配额，按应用处理进度调用 `request(1)`。运行 [gRPC 发货流控](../../labs/grpc-shipment-stream-flow/README.md)，核对服务端已提交三条后应用回调收到的顺序和数量。[gRPC 流控](https://grpc.io/docs/guides/flow-control/)

### 用服务反射验证本地发货查询

调试本机 gRPC 服务时，可以在 Java 服务注册 Reflection，由 `grpcurl` 查询服务和消息描述，再调用只读的运单状态方法。运行 [gRPC Reflection 发货查询](../../labs/grpc-shipment-reflection/README.md)，核对没有本地 `.proto` 时的服务发现、实际应答及关闭反射时的行为。[gRPC Reflection](https://grpc.io/docs/guides/reflection/)

## Eclipse Jetty

仓库后台可用 Jetty 嵌入 Jakarta Servlet，从 multipart 表单提取仓区字段与发货 CSV。用 Servlet 的 multipart 配置在解析阶段限制单文件和整体请求。运行 [Jetty 接收发货清单](../../labs/jetty-shipment-multipart/README.md)，核对边界字节、超限响应、接收记录和临时目录。 [Jetty Servlet 接入](https://jetty.org/docs/jetty/12.1/programming-guide/server/http.html#handler-use-servlet-context)

**滚动发布排空**：运行 [Jetty 对账请求排空](../../labs/jetty-reconcile-graceful-drain/README.md)，核对新请求不进入业务处理，旧请求完成响应后再停止。

## Armeria

仓库服务可以在同一 Armeria 监听端口保留 HTTP 运维路由，并注册以 Protobuf 定义的 gRPC 运单查询。运行 [Armeria HTTP 与 gRPC 同端口](../../labs/armeria-http-grpc-shipment/README.md)，用两个客户端核对 HTTP 200、gRPC 运单状态和 `NOT_FOUND`。 [Armeria gRPC](https://armeria.dev/docs/server/grpc/)

## MCP Java SDK

内部助手或客服工具可以经 MCP 发现仓库查询工具，再按定义提交 SKU。将 Java 工具注册到 SDK 并由 Tomcat 承载 `/mcp`，客户端依次发现服务、列工具和调用只读查询。运行 [MCP Java SDK + Tomcat](../../labs/mcp-java-warehouse-stock/README.md)，核对有效库存、零库存、未知 SKU 和错误参数。 [MCP Java SDK](https://java.sdk.modelcontextprotocol.io/2.2.0/)

## Protocol Buffers

Protocol Buffers 用 `.proto` 定义可跨语言生成代码的消息结构。消息字段按数字编号识别。接入时先定义请求与返回类型，再用 `protoc` 生成对应语言的消息。如果还要通过 [gRPC](#grpc) 调用服务，在 `.proto` 声明服务，并用对应的 gRPC 插件生成 Stub。[Proto3 指南](https://protobuf.dev/programming-guides/proto3/) · [实验接口](../../labs/grpc-deadline/src/test/proto/order_inventory.proto)

**未知字段与中转**：运行 [Java Protobuf 二进制与 JSON](../../labs/protobuf-json-forwarding/README.md)，区分线级保留、ProtoJSON 拒绝和选择忽略后的信息损失。

## Protocol Buffers FieldMask

局部更新时，用字段掩码表示允许修改的字段，[库存 FieldMask 例程](../../labs/protobuf-stock-field-mask/README.md)验证正文未编码的零、空列表的替换和白名单拒绝。

## Buf CLI

发布前可用 Buf 比较当前 `.proto` 和已发布版本。`buf breaking` 的 `FILE` 类别覆盖更严格的生成代码兼容性，`WIRE` 检查二进制编码兼容性。运行 [Buf CLI + Protocol Buffers](../../labs/buf-protobuf-breaking/README.md)，验证新增可选字段、复用已发布标签并更改类型，以及同标签重命名的不同结果。[规则类别](https://buf.build/docs/breaking/rules/)

## OpenAPI Generator

物流接口已发布 OpenAPI 契约时，可以由 Maven 插件在构建期生成 Java 客户端和响应模型。运行 [OpenAPI Generator 运单查询](../../labs/openapi-generator-shipment-client/README.md)，用生成的 Client 请求真实本机 HTTP 服务，核对业务字段和 404 错误。[OpenAPI Generator Maven 插件](https://openapi-generator.tech/docs/plugins/)

## TypeSpec

物流查询接口可以用 TypeSpec 声明路径、参数和响应模型，再由 OpenAPI emitter 生成契约给服务端、客户端和文档使用。运行 [TypeSpec + OpenAPI 运单契约](../../labs/typespec-shipment-openapi/README.md)，核对必填运单号、可选查询与轨迹字段，以及 200 和 404 对应的 JSON Schema。[TypeSpec OpenAPI emitter](https://typespec.io/docs/emitters/openapi3/openapi/)

## AnyIO

[发货导出断开等待后限制并发](../scenarios/shipment-export-filter.md#export-worker)用应用任务组持有名额，同号复用结果。

异步服务调用同步报表代码时，可以用 AnyIO 工作线程和共享容量预算。运行 [AnyIO 导出线程配额](../../labs/anyio-export-thread-limit/README.md)，对照等待取消和真实线程结束的区别。

## Node.js Worker Threads

当下载服务要解析并核对仓库清单时，可将字节交给 Worker 处理。使用独占缓冲区可移交所有权；主线程还要用原字节时可复制。运行 [Worker Threads 发货清单字节移交](../../labs/node-worker-shipment-bytes/README.md) 核对发送端视图、Worker 校验结果与错误回传。

### 区分事件循环和 libuv 线程池

异步 CPU 操作和文件读取可能共用 libuv 池；独立 Worker 的同步实现能在此实验中分开两者。运行 [Node.js libuv 线程池](../../labs/node-inventory-libuv-contention/README.md) 核对业务结果。


## Node.js fetch

收到响应头不代表正文已经读完；端到端超时应覆盖读取正文。[实测：发货回执正文迟到](../../labs/node-fetch-shipment-body-deadline/README.md)。

## Node.js JSON.parse

[发货列表跨页合并](../scenarios/shipment-header-pagination.md#order-id-pages)要先检查编号是否碰撞。对外传 Java 64 位标识符宜使用十进制字符串，不要经 JavaScript Number。运行 [Java 到 Node.js 的订单号示例](../../labs/node-json-java-order-id/README.md)，对照原始 JSON、映射冲突和迁移适配。

[MySQL＋Jackson＋Node 箱子点击联调](../../labs/mysql-jackson-box-drilldown/README.md)验证两个相邻 ID 的请求分别命中真实数据库两行。

## Node.js events.once

同一生产回调可能紧接着发出两类确认；先安装两个监听，再启动作业。[等齐发货确认](../../labs/node-shipment-event-once/README.md)对照错过事件、结果校验和取消清理。

## Node.js FileHandle

Linux 追加模式忽略定位；补写固定字段用非追加句柄和字节偏移。[发货报表补总数](../../labs/node-fs-shipment-header-offset/README.md)对照尾追加、错误字符偏移和明细保持。

## Node.js Streams

写文件或向下游发送变慢时，按写侧背压信号推进读取，避免在内存排队整份报表。[发货导出背压](../../labs/node-stream-export-backpressure/README.md)对照写入暂停前后的内部队列和失败传播。

## Node.js TextDecoderStream

按原始字节接收发货清单，在 JSON 分行前用 TextDecoderStream 缓冲跨块字符，启用 fatal 并等待流结束。运行 [Node.js 运单 UTF-8 解码流](../../labs/node-shipment-utf8-stream/README.md)，核对分块中文、截断拒绝及原批次保留。

## Node.js HTTP/2

服务下线时发送 GOAWAY，让旧流继续读取，并将新流交给新会话。[库存响应排空](../../labs/node-http2-warehouse-goaway/README.md)实际对照新会话先完成和旧响应完整收尾。

## RxJava

仓库导出任务可以通过 `Flowable` 向多个页面发送进度快照。页面适配层有能力刷新时再请求下一条，`onBackpressureLatest()` 为各订阅保留最新的待交付值。运行 [RxJava 导出进度](../../labs/rxjava-latest-export-progress/README.md)，核对快慢订阅、最后一条和取消。 [Flowable API](https://github.com/ReactiveX/RxJava/blob/v3.1.12/src/main/java/io/reactivex/rxjava3/core/Flowable.java#L12820-L12856)

## Project Reactor

跨调度器记录报价编号，用 [Reactor 请求上下文](../../labs/reactor-carrier-request-context/README.md)核对订阅隔离和 contextWrite 的方向。

仓库报价需要并发查询又要按输入顺序输出时，可用 `flatMapSequential` 限制提前订阅的数量、暂存后返回顺序不同的结果。运行 [Project Reactor 报价顺序](../../labs/reactor-warehouse-quote-order/README.md)，对照 `flatMap` 与 `flatMapSequential` 实际订阅及输出的顺序。[Project Reactor Flux](https://projectreactor.io/docs/core/release/api/reactor/core/publisher/Flux.html)

## 区分单次读取与整份报表预算

[发货报表整份下载](../scenarios/shipment-export-filter.md#full-download)先核对状态、长度与摘要。并行重算还要[分版本发布](../scenarios/shipment-export-filter.md#versioned-download)。HTTPX 的读取超时不会限制多个正常小分片的累计耗时。运行 [HTTPX 发货报表下载](../../labs/httpx-report-network-budget/README.md)，在回环 HTTP 流上对照单次静默与整体到期，并核对旧报表不被截断下载覆盖。

### 限制下载后的解码体大小

压缩长度与交给业务的字节数不能混用。运行 [HTTPX 发货解码体预算](../../labs/httpx-shipment-decoded-budget/README.md)，区分传输字节、解码后体积与客户端内存约束。

### 核对运单写请求的重定向

客户端收到 302 或 307 时，最终状态成功不能证明面单服务收到原 POST。用 [HTTPX 运单重定向实验](../../labs/httpx-shipment-redirect-contract/README.md) 核对默认不跟随、同源方法和正文变化，以及跨源不带授权头但仍发正文。写请求先保留不跟随，再独立核对迁移目标。

## aiohttp

连接池用尽时，查询可能还没到上游，已有响应也可能只读到头而没有读完正文。[aiohttp 运单查询追踪](../../labs/aiohttp-shipment-queue-telemetry/README.md)对照实际连接占用和源站调用。

## HTTPX 环境代理

[仓库服务合成回环路由](../../labs/httpx-warehouse-proxy-environment/README.md)实测相同状态码下，继承代理与直达源站的业务数据不同。

## FastAPI 与 HTTPX

[FastAPI 公开响应边界](../../labs/fastapi-carrier-response-boundary/README.md)实测普通返回经模型过滤、直接响应不经过以及手动验证路径。

Python 运单接口可以通过 FastAPI 的 lifespan 管理每个服务进程的 `httpx.AsyncClient`，重复请求共用连接池，应用退出时统一关闭客户端。运行 [FastAPI + HTTPX 仓库查询](../../labs/fastapi-httpx-lifespan/README.md)，核对回环上游的实际 TCP 复用、错误响应和应用关闭后连接状态。[FastAPI Lifespan](https://fastapi.tiangolo.com/advanced/events/) · [HTTPX Clients](https://www.python-httpx.org/advanced/clients/)

## Fastify

运单查询可以在 Fastify 路由中定义请求参数 Schema 以及各状态的响应 Schema。用真实请求核对 400 校验、404 业务错误和 200 公开字段。运行 [Fastify 运单查询 Schema](../../labs/fastify-shipment-response-schema/README.md)，对照数据库对象与 HTTP 返回。[Fastify 校验与序列化](https://fastify.dev/docs/latest/Reference/Validation-and-Serialization/)

## Spring WebFlux

导出任务可以给每次进度更新分配递增事件 ID，用 `Flux<ServerSentEvent<...>>` 写到 HTTP 响应。客户端重连携带 `Last-Event-ID` 时，应用读取保存的历史并从该 ID 之后补发，同时继续推送新的更新。运行 [Spring WebFlux 导出 SSE](../../labs/webflux-export-progress-sse/README.md)，核对实际断开、重连、历史补发及完成关闭。[Spring WebFlux SSE](https://docs.spring.io/spring-framework/reference/web/webflux/controller/ann-methods/return-types.html)

## sse-starlette

导出历史有保留上限时，过期游标不能假装还能连续补发。[SSE 进度重同步](../../labs/sse-starlette-progress-resync/README.md)用 HTTP 实测过期回快照、快照后的增量与未来游标拒绝。

## Spring MVC

上传发货 Excel 时，先按请求合同检查实际文件数，再调用导入服务。参考 [Spring multipart 解析、POI 与 MySQL 实测](../../labs/poi-shipment-literal-id/README.md#multipart-single-workbook)：本例以嵌入式 Servlet 验证单文件合同，不是 Spring MVC 控制器路径。

一个 HTTP 地址需要同时服务使用旧字段和新字段的客户端时，用 Spring MVC 版本条件映射控制器方法。Spring Boot 可以用 `spring.mvc.apiversion` 读取请求头并设置默认版本。运行 [Spring MVC + Spring Boot 4 订单 API](../../labs/spring-mvc-api-version/README.md)，核对两个 JSON 版本和无效版本的 HTTP 400。[Spring MVC 版本配置](https://docs.spring.io/spring-framework/reference/7.1/web/webmvc/mvc-config/api-version.html)

## Go net/url

报表筛选缺失时允许查合计，收到无效值则不应回退。[发货筛选验收](../../labs/go-shipment-query-parse/README.md)用真实 HTTP 对照 `ParseQuery` 的错误处理、加号和重复值。

## Go net/http

服务端可用 `http.ServeContent` 交付按版本固定的报表。客户端将已保存字节数和原响应的强 ETag 分别放进 `Range` 和 `If-Range`，再根据响应续传或重新下载。运行 [Go 对账报表续传](../../labs/go-http-range-report-download/README.md)，核对 206、200、416，以及 206 返回错误起点时的处理。 [Go ServeContent](https://pkg.go.dev/net/http#ServeContent)。仓库要保留[指定版本的对账原件](../scenarios/shipment-export-filter.md#pinned-download)时，还需[核对完整字节再发布](../../labs/go-http-range-report-download/README.md#pinned-download)。

## Go errgroup

Go 报价服务并行访问多个仓库时，可以用 `errgroup.WithContext` 将同一业务请求的 HTTP 调用绑定到派生上下文。运行 [Go errgroup 并查仓库报价](../../labs/go-errgroup-warehouse-cancel/README.md)，实测第一处失败后另一端观察到连接上的请求取消，以及两端都成功的返回结果。拆单结算时还要区分缺价和合法零元，见[两仓运费必须齐全与调用端断开](../scenarios/carrier-quote-deadline.md#required-quotes)。有反向代理时，再看[Node.js fetch 取消能否经 NGINX 传到两仓](../scenarios/carrier-quote-deadline.md#proxy-abort)。[errgroup 文档](https://pkg.go.dev/golang.org/x/sync/errgroup)

同一条 HTTP/2 连接同时跑两笔结算时，看[按询价取消并保留另一笔合计](../scenarios/carrier-quote-deadline.md#http2-isolation)和[两跳 TLS 连接数及金额断言](../../labs/go-errgroup-warehouse-cancel/README.md#http2-isolation)。中间还有 Go 网关时，见[代理取消与超时归因](../scenarios/carrier-quote-deadline.md#http2-proxy)和[三跳 TLS 接入与断流结果](../../labs/go-errgroup-warehouse-cancel/README.md#http2-proxy)。

### 让只读库存探针复用 HTTP 连接

Go HTTP/1.1 探针在确认支持 HEAD 后可只读头部；GET 则在业务和字节预算内读完再关闭。运行 [Go HTTP 连接复用](../../labs/go-http-inventory-connection-reuse/README.md) 核对业务结果。

## Apache HttpClient 5

报价服务共用一个客户端时，可以用 `PoolingHttpClientConnectionManager` 设置全局连接额度和每个承运商路由的上限。运行 [HttpClient 5 承运商路由连接池](../../labs/httpclient5-carrier-route-pool/README.md)，核对东仓占用与等待、西仓先响应、东仓恢复后继续处理。[Apache HttpClient 连接管理](https://hc.apache.org/httpcomponents-client-5.6.x/connection-management.html)。同号在 503 后重发或排队后还要等连接时，查[结算运费询价](../scenarios/carrier-quote-deadline.md#pooled-quote)和[有界线程池与路由连接池联调](../../labs/resilience4j-thread-pool-shipments/README.md#apache-transport)。允许重试的只读询价见[租到连接后再检查取消和额度](../scenarios/carrier-quote-deadline.md#budgeted-retry)。

[按次付费的查价接口](../scenarios/quote-request-quota.md#outbound-attempt)还要检查领额后的 HTTP 重试与跳转。见 [Redisson、Valkey 和 HttpClient 5 实收次数对照](../../labs/redisson-shared-rate/README.md#outbound-attempt)。

如果等的是应用的工作队列，查[结算页运费询价](../scenarios/carrier-quote-deadline.md)。其中按承运商隔离任务，出队时复核截止时间。

## Retrofit

对账任务要随着响应到达逐步处理 CSV 时，可以用 Retrofit 声明 HTTP 接口，再用 `@Streaming` 把底层 OkHttp 响应体交给文件写入或解析流程。运行 [Retrofit 发货 CSV](../../labs/retrofit-shipment-streaming/README.md)，核对最后一行仍未发送时的读取差异和文件摘要。 [Retrofit 3.0.0](https://github.com/square/retrofit/releases/tag/3.0.0)

## OkHttp

商品服务读取价格时，可将 OkHttp 磁盘缓存和定价接口的 `ETag` 配合使用。过期的响应有标签时，客户端可用 `If-None-Match` 检查版本。运行 [OkHttp 商品价重新验证](../../labs/okhttp-product-cache-revalidation/README.md)，用真实本机 HTTP 核对源站 304、客户端读取缓存价格和改价后的缓存更新。[OkHttp 缓存](https://github.com/square/okhttp/blob/parent-5.5.1/docs/features/caching.md)

## curl

批处理用 curl 下载发货报表，先查退出码、HTTP 状态和 CSV 格式。[传输错误保留旧表](../../labs/curl-shipment-report-safe-refresh/README.md)仍可能接受少票的 200。若是每日运费对账，再按[仓库日账与重算版本](../scenarios/shipment-export-filter.md#daily-statement)逐票验收，见[回环 HTTP 与多进程发布](../../labs/curl-shipment-report-safe-refresh/README.md#daily-statement)。

## Spring HTTP Service Client

Java 发货服务可用 `@GetExchange` 等注解定义承运商接口，由 `HttpServiceProxyFactory` 和 `RestClientAdapter` 创建代理并映射 JSON。运行 [Spring HTTP 声明式物流客户端](../../labs/spring-http-service-client-shipment/README.md)，验证真实请求路径、查询和请求头，对照 404 的业务异常与 503 的 HTTP 响应信息。[Spring HTTP Interface](https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-http-interface)

## Spring for GraphQL

GraphQL 客户端可按需选择发货订单及关联仓库字段。用 `@QueryMapping` 查询订单，再用 `@BatchMapping` 批量解析本次请求里的仓库。运行 [Spring for GraphQL + H2](../../labs/spring-graphql-batch-orders/README.md)，根据真实 H2 统计验证只请求订单时查仓库 0 次，带仓库字段时查 1 次。[Spring for GraphQL 请求执行](https://docs.spring.io/spring-graphql/reference/request-execution.html)
