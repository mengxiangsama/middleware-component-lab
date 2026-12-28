# 中间件组件目录

先按组件找用途、适用场景、最小接入步骤和官方资料。需要多组件配合时，打开对应的「搭配」条目，查看要解决的问题、组件分工、数据流、对接配置和结果验证。表中标为「可运行」的条目附本仓库实验，标为「联调实测」的组合已运行真实组件并核对输出。

## 支付接入

| 组件 | 常见用法 |
| --- | --- |
| [支付宝 EasySDK](https://github.com/alipay/alipay-easysdk) | App Pay 请求签名与每单有效期；[部分退款按原号验签查单](../../labs/alipay-easysdk-partial-refund/README.md)（真实 SDK＋本地回环桩） · [退款证据与 MySQL 台账联调](../../labs/mysql-partial-refund-budget/README.md#dispatch-alipay)。[回调验签与 MySQL 订单核对](../../labs/mysql-payment-notify-idempotency/README.md#signed-notify-order-match)（合成签名） · **支付串离线实测** · [支付串参数与签名](../../labs/alipay-easysdk-app-timeout/README.md) · [查单、关单及迟到回调边界](../scenarios/payment-notify-idempotency.md#alipay-app-orderstring)。 |

## 消息

| 组件 | 常见用法 |
| --- | --- |
| [RabbitMQ](messaging.md#rabbitmq) | 工作队列、Exchange 路由、发布确认、消费 ACK 和 vhost 权限。**联调实测** · [发布确认和无路由返回](../../labs/rabbitmq-publisher-confirms/README.md) · [发布和消费权限隔离](../../labs/rabbitmq-shipment-permissions/README.md) · [用预取预算协调快慢 Worker](../../labs/rabbitmq-worker-prefetch/README.md)。 |
| [Apache ActiveMQ Artemis](messaging.md#apache-activemq-artemis) | 地址、队列、投递与死信。**联调实测** · [搭配 Jakarta JMS 隔离坏消息](../../labs/artemis-jms-dead-letter/README.md) · [按仓库和承运类型消费](../../labs/artemis-shipment-selector/README.md) · [同队列调度延时提货提醒](../../labs/artemis-scheduled-shipment-delivery/README.md)。 |
| [Jakarta JMS](messaging.md#jakarta-jms) | Java 消息发送、消费、确认与事务 API。**联调实测** · [用事务回滚触发重投](../../labs/artemis-jms-dead-letter/README.md)。 |
| [Apache RocketMQ](messaging.md#apache-rocketmq) | 普通、顺序、定时、事务消息，以及重试和死信 |
| [Kafka 最后稳定偏移量](messaging.md#事务未结束时的分区可见性) | 诊断同分区消费者暂时看不到已写事件。**联调实测** · [打开事务与后续订单](../../labs/kafka-open-transaction-visibility/README.md)。 |
| [Apache Kafka](messaging.md#apache-kafka) | 分区事件流、消费组、位点提交和历史回放。**联调实测** · [Java Client 位点恢复与独立重放](../../labs/kafka-offset-replay/README.md) · [共享消费组的逐条确认与重投](../../labs/kafka-share-group/README.md) · [对照已提交和已中止事务的消费可见性](../../labs/kafka-shipment-transaction-visibility/README.md)。 |
| [CloudEvents](messaging.md#cloudevents) | 事件统一元数据和 HTTP structured、binary 内容模式。**联调实测** · [用 Go SDK 发送和接收包裹事件](../../labs/cloudevents-http-parcel/README.md)。 |
| [Jackson 3](messaging.md#jackson-3) | JSON 映射、Java record 与命名事件类型。**本机实测** · [区分打包和承运交接事件](../../labs/jackson-shipment-event-types/README.md) · [拒绝库存件数的隐式强制转换](../../labs/jackson-stock-quantity-coercion/README.md) · [长箱子编号往返](../../labs/mysql-jackson-box-drilldown/README.md)。 |
| [Vert.x Event Bus](messaging.md#vertx-event-bus) | Java 应用内地址、worker 和请求应答。**本机实测** · [发货库存核验及接收者下线](../../labs/vertx-shipment-eligibility/README.md)。 |
| [Spring Integration](messaging.md#spring-integration) | Java 应用内消息通道、消息分组与结果聚合。**联调实测** · [按运单合并包裹扫码事件](../../labs/spring-integration-shipment-aggregator/README.md)。 |
| [Kafka Streams](messaging.md#kafka-streams) | 键控事件流、时间窗关联与本地状态。**本机实测** · [按宽限窗口关联订单和晚到运单](../../labs/kafka-streams-shipment-join/README.md)。 |
| [Spring Kafka](messaging.md#搭配-spring-kafka-把失败记录转入死信主题) | Java 监听容器、记录确认和消费错误处理。**联调实测** · [搭配 Kafka 隔离重试耗尽的订单](../../labs/spring-kafka-shipment-dlt/README.md)。 |
| [Apache Pulsar](messaging.md#apache-pulsar) | 持久主题、订阅模式、确认和重投递。**联调实测** · [搭配 Java 按订单键分发事件](../../labs/pulsar-key-shared/README.md) · [消费者掉线后的接手](../../labs/pulsar-key-shared/README.md#auto_split-消费者接手) · [有限重试与发货死信](../../labs/pulsar-shipment-dead-letter/README.md)。 |
| [NSQ](messaging.md#nsq) | 通过 topic/channel 投递、显式延迟重投和 TCP 确认。**联调实测** · [延迟重试一笔发货并继续处理下一笔](../../labs/nsq-shipment-requeue/README.md)。 |
| [ZeroMQ](messaging.md#zeromq) | 套接字消息模式、发布订阅与主题前缀。**联调实测** · [用 XPUB 确认仓库前缀再通知](../../labs/zeromq-warehouse-subscription/README.md)。 |
| [Core NATS 下线](messaging.md#下线前排空-java-订阅回调) | 客户端排空与应用任务是两步。**联调实测** · [Java Dispatcher 与线程池](../../labs/nats-dispatcher-drain/README.md)。 |
| [Core NATS](messaging.md#core-nats) | Subject、请求应答和在线队列组。**联调实测** · [搭配 Go 区分库存服务无订阅者与应答超时](../../labs/nats-core-request-reply/README.md) · [用 NKeys 认证库存事件 Worker](../../labs/nats-nkey-stock-auth/README.md)。[库存缺字段与晚到应答](../scenarios/inventory-read-availability.md#stock-reply) |
| [NATS JetStream 逐条确认](messaging.md#共享拉取消费者按条业务确认) | 共享 durable pull 的 AckAll 与 AckExplicit。**联调实测** · [发货 Worker 确认范围](../../labs/nats-jetstream-pull-ack-scope/README.md)。 |
| [NATS JetStream](messaging.md#nats-jetstream) | Subject 过滤、Stream 保留、持久 Consumer、ACK 和键值桶。**联调实测** · [搭配 SQLite 防止积分重复入账](../../labs/nats-jetstream-sqlite/README.md) · [搭配 Go 更新带版本的批次进度](../../labs/nats-kv-cas/README.md) · [重发同一发布 ID 的去重窗口](../../labs/nats-jetstream-publish-dedup/README.md) · [长任务 ACK 续期与完成](../../labs/nats-jetstream-ack-progress-export/README.md)。 · [发货和撤销撞号](../scenarios/shipment-outbox-event.md#subject-collision) |
| [Mosquitto MQTT 5 保留状态](messaging.md#用保留消息提供当前仓库状态) | 新订阅快照、清空与过期。**联调实测** · [仓库大屏状态验证](../../labs/mosquitto-warehouse-retained-state/README.md)。 |
| [Eclipse Mosquitto](messaging.md#eclipse-mosquitto) | MQTT Broker、主题、QoS 和客户端会话。**联调实测** · [搭配 Paho 恢复离线指令](../../labs/mosquitto-offline-qos1/README.md) · [用 MQTT 5 遗嘱区分意外断开与维护](../../labs/mosquitto-warehouse-last-will/README.md) · [分配索引任务并保留全量监控](../../labs/mosquitto-shared-shipment-indexers/README.md)。 · [终端离线后新监控仍显示在线](../scenarios/terminal-disconnect-status.md) |

**可运行** · [RocketMQ 事务消息实验](../../README.md#run-locally)，包含提交、回滚、事务回查和消费去重。 [RocketMQ 延时与定时消息实验](messaging.md#订单定时消息)核对订单到期检查事件的投递时间。 [RocketMQ 顺序消息实验](messaging.md#订单顺序消息)按订单核对创建、支付和发货的事件序列。

## 应用模块化

| 组件 | 常见用法 |
| --- | --- |
| [Spring Modulith](application-modularity.md#spring-modulith) | 应用内模块边界和事件投递。**可运行** · [模块结构校验](application-modularity.md#在测试中校验订单与积分模块边界)。 |
| [Apache Pekko Typed](application-modularity.md#apache-pekko-typed) | Actor 信箱、类型化消息与进程内状态。**联调实测** · [按运单预约箱位并观察 Actor 停止](../../labs/pekko-shipment-reservation/README.md)。 |
| [Wasmtime](application-modularity.md#wasmtime) | WebAssembly 宿主、模块复用与 fuel 执行限制。**本机实测** · [搭配 Python 运行发货报价规则](../../labs/wasmtime-shipment-rule/README.md)。 |
| [CEL Java](application-modularity.md#cel-java) | 类型化业务表达式、检查、编译与执行。**本机实测** · [根据仓库和包裹条件判断是否可走当日达](../../labs/cel-java-shipment-routing/README.md)。 |
| [JDK BigDecimal](application-modularity.md#jdk-bigdecimal) | 十进制列表价格、有效价与来源。**本机实测** · [区分游客无券与会员零价](../../labs/jdk-box-list-pricing/README.md)。 |
| [JDK 不可变集合快照](application-modularity.md#jdk-不可变集合快照) | 逐层冻结类目规则，隔离待提交草稿和已发布版本。**本机实测** · [保留旧预览必填字段](../../labs/jdk-category-preview-snapshot/README.md)。 |
| [ArchUnit](application-modularity.md#archunit) | 分析 Java 编译类并校验包依赖与分层。**本机实测** · [检查发货应用层绕过领域端口的调用](../../labs/archunit-shipment-layering/README.md)。 |
| [jte](application-modularity.md#jte) | Java 类型化 HTML 模板、构建时生成与上下文转义。**本机实测** · [预编译发货邮件模板](../../labs/jte-shipment-email/README.md)。 |
| [Eclipse Parsson](application-modularity.md#eclipse-parsson) | Jakarta JSON Processing 实现、JSON 对象和 Merge Patch。**本机实测** · [保留或删除运单备注并替换数组](../../labs/parsson-shipment-merge-patch/README.md)。 |
| [ICU4J](application-modularity.md#icu4j) | Java 国际化、语言排序规则。**本机实测** · [按拼音和 ID 为中文仓库稳定分页](../../labs/icu4j-warehouse-pinyin/README.md) · [面单标题按字素限制 UTF-8 字节](../../labs/icu4j-shipment-label-byte-limit/README.md) · [仓库盘点保留旧清单](../scenarios/warehouse-name-pagination.md#retained-directory)。 · [制单仓名同名](../scenarios/shipment-label-title.md) |
| [Guice](application-modularity.md#guice) | Java 依赖注入、模块与 MapBinder 策略表。**本机实测** · [按履约方式选择发货处理策略](../../labs/guice-fulfillment-mapbinder/README.md)。 |
| [MapStruct](application-modularity.md#mapstruct) | 编译时生成映射代码，支持现有对象和字段白名单更新。**本机实测** · [运单 PATCH 保留未修改字段](../../labs/mapstruct-shipment-patch/README.md)。 |
| [Hibernate Validator](application-modularity.md#hibernate-validator) | Jakarta Validation 实现、分组与嵌套级联。**本机实测** · [按创建和部分修改校验运单参数](../../labs/hibernate-validator-shipment-request/README.md)。 |

## 网络编程

| 组件 | 常见用法 |
| --- | --- |
| [Netty](network-programming.md#netty) | Java 异步网络编程、协议编解码及长连接管理。**可运行** · [WebSocket 回显](../../labs/netty-websocket/README.md)、[读空闲时回收长连接](network-programming.md#读空闲时回收长连接) · [按长度拆分 TCP 帧](../../labs/netty-length-field-framing/README.md) · [ByteBuf 交接给工作线程](../../labs/netty-retained-frame-worker/README.md)。 |
| [Aeron](network-programming.md#aeron) | 低延迟 UDP 与 IPC 消息传输，发布端可根据返回码响应背压。**本机实测** · [暂停与恢复发货信号消费](../../labs/aeron-ipc-back-pressure/README.md)。 |
| [Undertow](network-programming.md#undertow) | HTTP handler、I/O 线程与阻塞任务调度。**联调实测** · [把慢报表交给 XNIO Worker](../../labs/undertow-report-dispatch/README.md)。 |
| [Helidon SE](network-programming.md#helidon-se) | Java HTTP 服务、路由和虚拟线程处理。**联调实测** · [核对发货状态和承运商请求的虚拟线程](../../labs/helidon-virtual-shipment-requests/README.md)。 |
| [AnyIO](network-programming.md#anyio) | 异步应用、同步工作线程和容量预算。**本机实测** · [核对导出线程的取消与配额](../../labs/anyio-export-thread-limit/README.md)。 |
| [Node.js libuv 线程池](network-programming.md#区分事件循环和-libuv-线程池) | 区分事件循环可用与文件任务排队。**实测** · [例程](../../labs/node-inventory-libuv-contention/README.md)。 |
| [Node.js Worker Threads](network-programming.md#nodejs-worker-threads) | CPU 任务与跨线程数据移交。**本机实测** · [移交发货清单字节并核对结果](../../labs/node-worker-shipment-bytes/README.md)。 |
| [Node.js JSON.parse](network-programming.md#nodejs-jsonparse) | 数字精度、源文本 reviver 与接口迁移。**本机实测** · [从 Java 保留长订单号](../../labs/node-json-java-order-id/README.md)。 |
| [Node.js events.once](network-programming.md#nodejs-eventsonce) | 进程内一次性事件、同步发送时序及取消。**本机实测** · [等齐两种发货确认](../../labs/node-shipment-event-once/README.md)。 |
| [Node.js FileHandle](network-programming.md#nodejs-filehandle) | 固定宽度头、按字节写入、追加模式。**本机实测** · [发货报表补总数](../../labs/node-fs-shipment-header-offset/README.md)。 |
| [Node.js Streams](network-programming.md#nodejs-streams) | 流量控制、写侧水位和失败传递。**本机实测** · [发货导出减速不丢数据](../../labs/node-stream-export-backpressure/README.md)。 |
| [Node.js TextDecoderStream](network-programming.md#nodejs-textdecoderstream) | 把分块字节流严格解码为文本。**本机实测** · [导入 UTF-8 运单清单](../../labs/node-shipment-utf8-stream/README.md)。 |
| [Node.js HTTP/2](network-programming.md#nodejs-http2) | GOAWAY、在途流与会话切换。**联调实测** · [滚动发布保留旧库存响应](../../labs/node-http2-warehouse-goaway/README.md)。 |
| [RxJava](network-programming.md#rxjava) | Java 响应式流、按需请求和背压策略。**本机实测** · [慢订阅者只接收最新待显示的导出进度](../../labs/rxjava-latest-export-progress/README.md)。 |
| [Project Reactor](network-programming.md#project-reactor) | 响应式流组合、并发订阅与输出顺序。**本机实测** · [并行查询后按仓库顺序返回报价](../../labs/reactor-warehouse-quote-order/README.md) · [同一工作线程隔离两个报价上下文](../../labs/reactor-carrier-request-context/README.md)。 |
| [Eclipse Jetty](network-programming.md#eclipse-jetty) | Java HTTP 服务器、Servlet 及 multipart 上传。**联调实测** · [接收发货 CSV 和仓区并限制大小](../../labs/jetty-shipment-multipart/README.md)。 |
| [Armeria](network-programming.md#armeria) | Java 异步 HTTP 和 gRPC 服务，支持同端口监听。**联调实测** · [HTTP 运维状态与 gRPC 运单查询](../../labs/armeria-http-grpc-shipment/README.md)。 |
| [MCP Java SDK](network-programming.md#mcp-java-sdk) | 工具发现、参数及结果结构、HTTP 传输。**联调实测** · [搭配 Tomcat 提供只读仓库查询](../../labs/mcp-java-warehouse-stock/README.md)。 |
| [gRPC](network-programming.md#grpc) | 服务间调用、状态码、截止时间、取消与健康检查。**联调实测** · [订单查询的两跳超时](../../labs/grpc-deadline/README.md) · [标准 Health 服务的就绪与存活](../../labs/grpc-health-probe/README.md) · [短暂不可用时等待后端恢复](../../labs/grpc-wait-for-ready/README.md) · [按客户端配额接收发货消息流](../../labs/grpc-shipment-stream-flow/README.md) · [搭配 grpcurl 检查本地反射和方法调用](../../labs/grpc-shipment-reflection/README.md)。 |
| [Protocol Buffers](network-programming.md#protocol-buffers) | 消息结构定义、序列化及代码生成。**联调实测** · [生成订单与库存的 RPC 接口](../../labs/grpc-deadline/README.md)。 |
| [Protocol Buffers FieldMask](network-programming.md#protocol-buffers-fieldmask) | 指定局部更新字段和重复字段策略。**本机实测** · [显式置零和替换仓库列表](../../labs/protobuf-stock-field-mask/README.md)。 |
| [Buf CLI](network-programming.md#buf-cli) | 检查 Protobuf 规范、编译和协议变更。**实测** · [核对订单事件的字段类型与重命名](../../labs/buf-protobuf-breaking/README.md)。 |
| [OpenAPI Generator](network-programming.md#openapi-generator) | 使用 OpenAPI 契约构建类型化客户端。**联调实测** · [Maven 生成 Java 运单查询 Client](../../labs/openapi-generator-shipment-client/README.md)。 |
| [TypeSpec](network-programming.md#typespec) | 声明式 HTTP 接口类型与 OpenAPI 生成。**实测** · [检查物流查询接口契约](../../labs/typespec-shipment-openapi/README.md)。 |
| [HTTPX 流式下载](network-programming.md#区分单次读取与整份报表预算) | 单次读取超时和异步总预算。**联调实测** · [真实 HTTP 报表下载超时](../../labs/httpx-report-network-budget/README.md)。 |
| [HTTPX 解码体预算](network-programming.md#限制下载后的解码体大小) | gzip 传输体与业务读到的字节。**联调实测** · [报表拒绝超出导入预算](../../labs/httpx-shipment-decoded-budget/README.md)。 |
| [HTTPX 写请求重定向](network-programming.md#核对运单写请求的重定向) | 302/307 方法、请求正文与授权头。**联调实测** · [运单提交的两跳行为](../../labs/httpx-shipment-redirect-contract/README.md)。 |
| [aiohttp](network-programming.md#aiohttp) | 异步 HTTP 与连接池追踪。**联调实测** · [区分本地排队和运单上游处理](../../labs/aiohttp-shipment-queue-telemetry/README.md)。 |
| [FastAPI 与 HTTPX](network-programming.md#fastapi-与-httpx) | Python HTTP 路由、应用生命周期和异步客户端。**联调实测** · [复用与关闭仓库查询连接](../../labs/fastapi-httpx-lifespan/README.md)。 |
| [Fastify](network-programming.md#fastify) | Node.js HTTP 路由、参数校验和按状态序列化。**联调实测** · [核对运单查询参数与公开字段](../../labs/fastify-shipment-response-schema/README.md)。 |
| [Spring WebFlux](network-programming.md#spring-webflux) | 响应式 HTTP、SSE 与事件流。**联调实测** · [从 Last-Event-ID 继续接收导出进度](../../labs/webflux-export-progress-sse/README.md)。 |
| [sse-starlette](network-programming.md#sse-starlette) | Python SSE 帧、游标与快照重同步。**联调实测** · [导出游标过期后恢复进度](../../labs/sse-starlette-progress-resync/README.md)。 |
| [Spring MVC](network-programming.md#spring-mvc) | HTTP 请求映射、响应序列化和 API 版本。**联调实测** · [搭配 Spring Boot 4 在同一订单地址提供两个版本](../../labs/spring-mvc-api-version/README.md)。 |
| [Go net/http](network-programming.md#go-nethttp) | HTTP 服务和客户端，支持按字节范围发送文件。**联调实测** · [带强 ETag 续传对账 CSV](../../labs/go-http-range-report-download/README.md)。 |
| [Go errgroup](network-programming.md#go-errgroup) | Go 并行任务同步、首个错误传播及上下文取消。**联调实测** · [并查仓库报价时取消失效查询](../../labs/go-errgroup-warehouse-cancel/README.md)。 |
| [Go net/url](network-programming.md#go-neturl) | URL 编码、严格解析与单值筛选。**联调实测** · [发货参数验收](../../labs/go-shipment-query-parse/README.md)。 |
| [Go HTTP 连接复用](network-programming.md#让只读库存探针复用-http-连接) | 先核对响应体是否完整消费。**实测** · [例程](../../labs/go-http-inventory-connection-reuse/README.md)。 |
| [Apache HttpClient 5](network-programming.md#apache-httpclient-5) | HTTP 连接复用、总量与路由额度。**联调实测** · [核对不同承运商的申请和等待](../../labs/httpclient5-carrier-route-pool/README.md)。 |
| [Retrofit](network-programming.md#retrofit) | Java 声明式 HTTP 接口、响应转换和流式下载。**联调实测** · [搭配 OkHttp 下载发货 CSV](../../labs/retrofit-shipment-streaming/README.md)。 |
| [OkHttp](network-programming.md#okhttp) | Java HTTP 客户端、连接池与响应缓存。**联调实测** · [搭配 ETag 重新验证商品价](../../labs/okhttp-product-cache-revalidation/README.md)。 |
| [curl](network-programming.md#curl) | HTTP 命令行、传输结果与响应状态。**联调实测** · [失败时保留旧对账 CSV](../../labs/curl-shipment-report-safe-refresh/README.md)。 |
| [Spring HTTP Service Client](network-programming.md#spring-http-service-client) | 声明式接口定义出站 HTTP 请求，支持 `RestClient` 和响应映射。**联调实测** · [查询运单并区分 404、503](../../labs/spring-http-service-client-shipment/README.md)。 |
| [Spring for GraphQL](network-programming.md#spring-for-graphql) | Schema、字段映射和批量加载。**联调实测** · [搭配 Spring Boot 4 和 H2 批量查发货仓库](../../labs/spring-graphql-batch-orders/README.md)。 |

## 搜索、缓存与分析

| 组件 | 常见用法 |
| --- | --- |
| [Elasticsearch（ES）](search-cache.md#elasticsearch) | Mapping、全文检索、聚合、批量写入和分页。**联调实测** · [商品批量索引与失败补写](../../labs/elasticsearch-bulk-retry/README.md) · [重建后原子切换商品读写别名](../../labs/elasticsearch-index-alias/README.md)。 |
| [Tantivy](search-cache.md#tantivy) | 嵌入式全文索引、字段权重及高亮片段。**本机实测** · [Python 商品搜索调节排名](../../labs/tantivy-product-relevance/README.md)。 |
| [Lucene 价格更新](search-cache.md#同步商品价格的三种索引表示) | 同步排序、范围过滤和展示。**本机实测** · [价格一致性](../../labs/lucene-price-representation-update/README.md)。 |
| [Apache Lucene](search-cache.md#apache-lucene) | Java 嵌入式索引、近实时刷新、同义词分析。**本机实测** · [库存更新时管理新旧搜索视图](../../labs/lucene-nrt-stock/README.md) · [按同义短语搜索商品](../../labs/lucene-query-synonyms/README.md) · [区分命中数下限与精确结果](../../labs/lucene-match-count-threshold/README.md) · [搜索进程重启后续页](../scenarios/product-title-search.md#lucene-restart-pages) · [共享旧版的回收](../scenarios/product-title-search.md#lucene-shared-expiry)。 |
| [scikit-learn](search-cache.md#scikit-learn) | 文本向量与相似度基线。**本机实测** · [中文商品类目预览及复核分流](../../labs/sklearn-catalog-category-review/README.md)。 |
| [OpenSearch](search-cache.md#opensearch) | 索引管理、检索、聚合与批量操作。**联调实测** · [搭配 Python 用 PIT 导出订单](../../labs/opensearch-pit-pagination/README.md)。 |
| [Meilisearch](search-cache.md#meilisearch) | 全文检索、异步索引、过滤和排序。**联调实测** · [商品搜索、库存过滤与价格排序](../../labs/meilisearch-storefront/README.md)。 · [低价款排在最后](../scenarios/product-title-search.md#strict-price-order) |
| [Redis](search-cache.md#redis) | 键值缓存、计数、集合、排行、Streams、事务和 Functions。**联调实测** · [广播 Caffeine 失效](../../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并)。 · [订单回执主副确认](../scenarios/order-receipt-durability.md) |
| [Redis Sorted Set](search-cache.md#有序集合积分排行) | 分数索引与排行。**联调实测** · [分界分同分的奖励策略](../../labs/redis-award-cutoff-ties/README.md) · [先到分者优先与补发](../scenarios/leaderboard-award-cutoff.md#first-to-score)。 · [跨页并列](../scenarios/leaderboard-award-cutoff.md#paged-cutoff) |
| [Redis 预留身份](search-cache.md#同-sku-新预留拒绝旧请求) | [限时购物车改数量](../scenarios/cart-hold-quantity.md)时核对预留 ID、版本与期限。**单机实测** · [新旧预留及多端竞争](../../labs/redis-cart-hold-identity/README.md#edit-revision)。 |
| [Redis Hash 字段过期](search-cache.md#修改限时购物车条目时保留字段期限) | 和普通货品混放时保留活动截止。**联调实测** · [购物车字段期限](../../labs/redis-cart-field-expiry/README.md)。 |
| [Redis Streams 组积压](search-cache.md#区分未投递与待确认) | 消费组 lag、pending 和起始位点。**联调实测** · [核对订单通知积压](../../labs/redis-stream-group-lag/README.md)。 |
| [Redis Streams 消费者退役](../../labs/redis-stream-consumer-retirement/README.md) | 先接管再移除旧消费者，核对待确认清除与实际库内发货件数。**Redis + SQLite 实测**。 |
| [Redisson](search-cache.md#redisson) | Java 分布式集合、锁、信号量和限流。**联调实测** · [搭配 Valkey 共享报价服务额度](../../labs/redisson-shared-rate/README.md) · [拒绝过期持锁者扣库存](../../labs/redisson-fenced-inventory/README.md)。 |
| [Lettuce](search-cache.md#lettuce) | Java 同步、异步和 Reactive Redis 命令。**联调实测** · [RESP3 价格缓存与失效](../../labs/valkey-client-cache/README.md)。 |
| [Valkey Streams](search-cache.md) | [库存预留回执冲突与补扫](../scenarios/checkout-stock-reservation.md#held-skus) · [Valkey 与 SQLite 联调](../../labs/valkey-stream-stock-reclaim/README.md#held-skus) |
| [Valkey Sorted Set 并列](search-cache.md#按分数截榜并保留并列) | 排行截止和同分业务排序。**联调实测** · [核对仓库榜单名次](../../labs/valkey-warehouse-leaderboard-ties/README.md)。[分档奖励](../scenarios/leaderboard-award-cutoff.md#score-tiers) |
| [Valkey](search-cache.md#valkey) | 键值与数据结构命令、过期和故障转移。**联调实测** · [搭配 Lettuce 按键推送失效](../../labs/valkey-client-cache/README.md)。 |
| [Hazelcast](search-cache.md#hazelcast) | Java 分布式内存数据和分区备份。**联调实测** · [搭配 Java 验证订单状态同步备份与接管](../../labs/hazelcast-imap-backup/README.md) · [成员写入后使客户端近缓存失效](../../labs/hazelcast-near-cache-invalidation/README.md)。 |
| [Memcached](search-cache.md#memcached) | 共享键值缓存、TTL 与 CAS 条件更新。**联调实测** · [库存展示值并发更新与冲突重试](../../labs/memcached-cas-stock/README.md)。 · [停领与旧稿冲突](../scenarios/coupon-claim-quota.md#publish-review) |
| [Memcached Meta 回填](search-cache.md#区分回填占位与真实售罄) | 冷缓存回填归属与 CAS。**联调实测** · [库存回填](../../labs/memcached-stock-meta-recache/README.md)。 |
| [Memcached 过期参数](search-cache.md#核对活动缓存的-30-天边界) | 30 天边界、Unix 截止时间和即时回读。**联调实测** · [45 天活动缓存](../../labs/memcached-coupon-expiry/README.md)。 |
| [Caffeine](search-cache.md#caffeine) | JVM 进程内缓存、加载和淘汰。**可运行** · [异步刷新](search-cache.md#热点商品详情异步刷新) · [按商品快照权重淘汰](../../labs/caffeine-weighted-product-cache/README.md)。**联调实测** · [搭配 Spring Cache 处理商品改价](search-cache.md#搭配-spring-cache-处理商品改价) · [Redis 广播失效](../../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并) · [真实 HTTP 慢刷新、失败和硬过期](../../labs/caffeine-refresh-http/README.md) · [聚合列表未命中 SKU 后批量查价](../../labs/caffeine-bulk-product-prices/README.md) · [按单条报价有效期缓存](../../labs/caffeine-quote-validity/README.md)。 · [回源期间回拨](../scenarios/catalog-sku-price-publication.md#price-inflight-rollback) |
| [Spring Cache](search-cache.md#spring-cache) | 用注解声明读取、写入和失效策略。**联调实测** · [搭配 Caffeine 处理商品改价](search-cache.md#搭配-spring-cache-处理商品改价)。 |
| [Spring Session](search-cache.md#spring-session) | 在多个 Servlet 应用实例间共享会话。**联调实测** · [搭配 Redis 跨实例登录、编辑草稿并退出](../../labs/spring-session-redis/README.md) · [停库时不清 Cookie](../../labs/spring-session-redis-filter-outage/README.md)。 |
| [Go singleflight](search-cache.md#go-singleflight) | 合并同键的在途调用。**联调实测** · [搭配 Go HTTP 客户端合并热点商品回源](../../labs/go-singleflight-price/README.md)。 · [游客查价误用会员档](../scenarios/box-list-price-view.md#legacy-quote-scope) |
| [Go encoding/json](search-cache.md#go-card-feed) | [卡价入榜前校验](../scenarios/card-grade-return.md#duplicate-fields)，识别重复状态、重复价格与整页覆盖。[回环 HTTP 实测](../../labs/go-card-feed-intake/README.md#duplicate-fields) · [对账确认实付运费](../../labs/go-card-feed-intake/README.md#paid-freight) |
| [pgvector](search-cache.md#pgvector) | PostgreSQL 向量字段、距离函数及索引。**联调实测** · [按门店与仓库过滤后推荐相似商品](../../labs/pgvector-product-search/README.md)。 |
| [RoaringBitmap](search-cache.md#roaringbitmap) | Java 压缩整数集合、交并差和序列化。**本机实测** · [合并优惠券发放名单](../../labs/roaring-bitmap-coupon-audience/README.md)。 |
| [H3](search-cache.md#h3) | 六边形空间索引、邻格遍历和球面距离。**本机实测** · [仓库配送点分桶与邻区候选](../../labs/h3-shipment-neighborhood/README.md)。 |
| [ClickHouse 日末卡价](search-cache.md#日末卡价与报价缺口) | 当天无新报价时区分沿用、实为零元和无报价。**22.8 实测** · [最小例程](../../labs/clickhouse-card-closing-price/README.md) |
| [ClickHouse 卡价定点精度](search-cache.md#卡价四位小数与旧数据回填) | 对照 MySQL 来源，区分扩列和回填。**双库实测** · [小表回填](../../labs/mysql-clickhouse-card-price/README.md)。 |
| [ClickHouse 访问看板](search-cache.md#首页访问次数与登录人数) | 匿名只算次数，区间人数精确去重。**旧版 Server 与新嵌入引擎各自实测** · [可运行 SQL](../../labs/clickhouse-visit-pv-uv/README.md) · [备选方案](../scenarios/visit-pv-uv.md)。 |
| [ClickHouse 运单粒度](search-cache.md#保留运单粒度再算重试率) | 空状态数组与重复事件。**联调实测** · [按运单统计重试和无事件](../../labs/clickhouse-shipment-array-grain/README.md)。 |
| [ClickHouse 价格前值](search-cache.md#保留价格窗口边界之外的前值) | 四位小数的前值、真实零与无记录。**联调实测** · [价格变化窗口](../../labs/clickhouse-price-window-predecessor/README.md)。 |
| [ClickHouse](search-cache.md#clickhouse) | 列式存储、批量写入和分析聚合。**联调实测** · [用 chDB 验证支付增量汇总](../../labs/clickhouse-payment-rollup/README.md) · [按版本对账发货金额](../../labs/clickhouse-versioned-shipments/README.md) · [按照发货时间匹配历史供货成本](../../labs/clickhouse-asof-shipment-cost/README.md)。 |
| [DuckDB PATCH](search-cache.md#增量事件中缺键不等于清空) | 保留 JSON 字段存在性与独立修订。**本机实测** · [增量发货运单](../../labs/duckdb-shipment-patch-presence/README.md)。 |
| [DuckDB](search-cache.md#duckdb) | 嵌入式分析 SQL、CSV 与 Parquet 查询。**联调实测** · [按 Parquet 日期分区核对订单](../../labs/duckdb-parquet-report/README.md) · [合并改版前后的订单结构](../../labs/duckdb-parquet-schema/README.md) · [同名金额列先统一为分](../../labs/duckdb-parquet-schema/README.md#fee-unit-contract) · [保留当前修订的明确空值](../../labs/duckdb-shipment-cleared-label/README.md) · [拒绝不完整的发货 CSV](../../labs/duckdb-shipment-csv-rejects/README.md) · [批准文件换件封账](../scenarios/shipment-file-import.md#approved-parquet-bytes) · [按原费行对账](../scenarios/shipment-reconciliation-freshness.md#billing-lines)。[同日退款时间核对](../scenarios/daily-sales-day-boundary.md#same-day-clock) · [单票运费原文核对](../scenarios/shipment-reconciliation-freshness.md#freight-cents) · [并列首付归属](../scenarios/first-payment-cohort.md#first-product-tie) |
| [RapidFuzz](search-cache.md#rapidfuzz) | 文本候选评分与目录身份校验。**本机实测** · [避免同编号不同变体串价格](../../labs/rapidfuzz-card-catalog-gate/README.md) · [成交标签冲突](../scenarios/card-grade-return.md#tag-conflict) |

运行 [Redis 键过期与缓存更新](search-cache.md#键过期与缓存更新)，检查覆盖写入后的 TTL。运行 [Redis 键空间通知](search-cache.md#键空间通知与缓存过期观察)，对照按键和按事件订阅的消息内容。试跑 [Redis Streams 消费组接管](search-cache.md#streams-消费组确认与接管)，核对归属和投递次数；[接管返回空批](../scenarios/shipment-task-lease-recovery.md#claim-cursor)时按返回游标继续。用两个 `redis-cli` 连接复现 [Redis 事务与乐观锁](search-cache.md#事务与乐观锁)的提交冲突和重试。运行 [Redis Functions 单件库存扣减](search-cache.md#redis-functions-单件库存扣减)，从独立连接调用已注册的函数并核对库存余量。

运行 [Redis RDB 快照与重启恢复](search-cache.md#rdb-快照与重启恢复)，核对重启后恢复到哪一次写入。运行 [Redis AOF 写入日志与重启恢复](search-cache.md#aof-写入日志与重启恢复)，通过清单和启动日志核对增量写入的恢复。

## 任务调度

| 组件 | 常见用法 |
| --- | --- |
| [XXL-JOB](scheduling.md#xxl-job) | 执行器注册、Cron、路由、分片广播和失败重试 |
| [PowerJob](scheduling.md#powerjob) | Worker 接入、单机或广播执行、Map/MapReduce 和工作流 |
| [JDK FileLock](scheduling.md#jdk-filelock) | 同机 Java 作业的线程与进程协调。**本机实测** · [发货对账互斥](../../labs/jdk-filelock-shipment-report/README.md)。 |
| [Linux flock](scheduling.md#linux-flock) | 同机任务协调、非阻塞竞争和进程退出释放。**本机实测** · [阻止仓库对账重叠](../../labs/python-flock-warehouse-reconcile/README.md) · [防止无关子进程继承锁](../../labs/flock-reconcile-child-inheritance/README.md)。 |
| [ShedLock](scheduling.md#shedlock) | 协调多个 Spring 实例上的同名定时任务。**联调实测** · [搭配 JDBC 共享日报任务锁](../../labs/shedlock-jdbc/README.md)。 |
| [JDK YearMonth](scheduling.md#jdk-yearmonth) | 按业务月份计算结算日。**本机实测** · [短月不改变下期固定结算日](../../labs/jdk-monthly-settlement-anchor/README.md)。 |
| [JDK ScheduledThreadPoolExecutor](scheduling.md#jdk-scheduledthreadpoolexecutor) | 单进程延时队列及取消策略。**本机实测** · [替换本机订单超时检查](../../labs/jdk-scheduler-replace-timeout/README.md) · [周期轮询暂时异常](../../labs/jdk-periodic-inventory-poll-failure/README.md) · [停机前取消尚未到期的延时补发](../../labs/jdk-delayed-shipment-shutdown/README.md)。 |
| [cron-utils](scheduling.md#cron-utils) | Java cron 方言校验和指定时区下的触发预览。**本机实测** · [预览仓库日报跨夏令时的运行时间](../../labs/cron-utils-warehouse-schedule-preview/README.md)。 |
| [Go time.Ticker](scheduling.md#go-timeticker) | Go 本地定时轮询及取消。**本机实测** · [发货对账关停不发半成品](../../labs/go-shipment-ticker-stop/README.md)。 |
| [gocron](scheduling.md#gocron) | Go 周期任务、单实例模式与调度状态。**本机实测** · [库存快照忙时跳过重叠触发](../../labs/gocron-inventory-snapshot-singleton/README.md)。 |
| [APScheduler](scheduling.md#apscheduler) | Python 任务调度、迟到宽限与积压合并。**本机实测** · [一次或逐期补跑仓库对账](../../labs/apscheduler-reconciliation-coalescing/README.md)。[按班查缺](../scenarios/shipment-reconciliation-freshness.md#shift-recovery) |
| [Quartz](scheduling.md#quartz) | Job 与 Trigger、持久化和 misfire。**可运行** · [按 JobKey 串行执行对账任务](scheduling.md#按-jobkey-串行执行对账任务)。**联调实测** · [恢复错过的触发](scheduling.md#搭配-spring-boot-用-jdbc-恢复错过的触发) · [用 JDBC 保存和恢复任务游标](../../labs/quartz-jdbc/README.md#重启后继续处理下一批) · [按仓库时区排除停业日](../../labs/quartz-holiday-calendar/README.md) · [MySQL JDBCJobStore 关单强停后恢复](../scenarios/order-unpaid-timeout.md#quartz-jdbc-close-recovery)。 |
| [JobRunr](scheduling.md#jobrunr) | 持久化后台方法调用，由独立 Worker 领取并更新状态。**联调实测** · [搭配 H2 接手待执行发货任务](../../labs/jobrunr-persistent-shipment-job/README.md)。 |
| [Temporal](scheduling.md#temporal) | Workflow、Activity、重试、Signal 和 Query。**联调实测** · [搭配 Go 和 HTTP 库存服务验证重试](../../labs/temporal-activity-retry/README.md) · [通过 Signal 放行指定发货单](../../labs/temporal-shipment-approval-signal/README.md)。 |
| [LiteFlow](scheduling.md#liteflow) | Java 业务流程节点、条件与分支规则。**本机实测** · [按履约方式分流并跟踪实际节点](../../labs/liteflow-shipment-routing/README.md)。 |
| [Spring Batch](scheduling.md#spring-batch) | Java 批处理、分批提交、作业元数据与续跑。**联调实测** · [搭配 H2 恢复发货 CSV 导入](../../labs/spring-batch-chunk-restart/README.md) · [按仓库并行执行汇总](../../labs/spring-batch-warehouse-partitions/README.md)。 |
| [ElasticJob](scheduling.md#elasticjob) | 注册中心、作业分片、分片执行和故障转移 |
| [Apache DolphinScheduler](scheduling.md#apache-dolphinscheduler) | DAG、定时发布、失败重跑和补数据 |

## 数据库连接与访问

| 组件 | 常见用法 |
| --- | --- |
| [HikariCP](database-connectivity.md#hikaricp) | JDBC 连接复用、获取超时和池状态。**联调实测** · [搭配 H2 验证连接池耗尽](../../labs/hikaricp-pool/README.md) · [用 Micrometer 导出排队及归还指标](../../labs/hikaricp-prometheus-pool-metrics/README.md) · [还连接时验证回滚和默认状态](../../labs/hikaricp-transaction-cleanup/README.md)。 |
| [Druid](database-connectivity.md#druid) | JDBC 连接池和 SQL 执行统计。**联调实测** · [搭配 MySQL 核对发货查询与慢查询](../../labs/druid-mysql-stat/README.md)。 |
| [PgBouncer](database-connectivity.md#pgbouncer) | 在多个应用客户端之间按事务复用 PostgreSQL 后端连接。**联调实测** · [发货事务排队和提交后复用](../../labs/pgbouncer-transaction-pool/README.md)。 |
| [ProxySQL](database-connectivity.md#proxysql) | MySQL 主机组、连接复用、查询路由与统计。**联调实测** · [发货事务占用和释放连接](../../labs/proxysql-mysql-multiplexing/README.md)。 |
| [MyBatis](database-connectivity.md#mybatis) | Java Mapper、参数绑定和结果映射。**联调实测** · [搭配 H2 验证库存条件扣减](../../labs/mybatis-stock-update/README.md)。 |
| [MyBatis-Plus](database-connectivity.md#mybatis-plus) | `BaseMapper`、乐观锁、租户隔离和雪花 ID。**联调实测** · [拦截过期商品修改](../../labs/mybatis-plus-optimistic-lock/README.md) · [搭配 Spring Boot 4 和 H2 隔离租户订单并生成主键](../../labs/mybatis-plus-tenant-id/README.md) · [按事务批量导入库存](../../labs/mybatis-plus-batch-stock-import/README.md) · [按员工仓库权限过滤发货单](../../labs/mybatis-plus-warehouse-row-permission/README.md) · [活动查空不退化成浏览](../../labs/mybatis-plus-activity-candidates/README.md)。 |
| [jOOQ](database-connectivity.md#jooq) | Java SQL DSL、数据库方言和游标分页。**联调实测** · [搭配 H2 对照订单翻页中的并发插入](../../labs/jooq-seek-pagination/README.md) · [一条查询返回发货单与嵌套明细](../../labs/jooq-shipment-multiset/README.md)。 |
| [Hibernate Envers](database-connectivity.md#hibernate-envers) | Hibernate 实体修订、历史快照和事务审计。**联调实测** · [搭配 H2 查询已提交的库存历史](../../labs/envers-stock-history/README.md)。 |
| [Hibernate ORM](database-connectivity.md#hibernate-orm) | Java 实体映射、关联加载和事务会话。**联调实测** · [用 HQL 一次读取发货单及明细](../../labs/hibernate-shipment-fetch-plan/README.md)。 |
| [Jdbi](database-connectivity.md#jdbi) | JDBC 封装、命名参数、SQL Object 和作用域事务。**联调实测** · [用同一 Handle 写订单和审计](../../labs/jdbi-order-transaction/README.md)。 |
| [Apache ShardingSphere-JDBC](database-connectivity.md#apache-shardingsphere-jdbc) | JDBC 逻辑表、SQL 路由和结果合并。**联调实测** · [搭配 MySQL 验证按订单号和按状态查询的分表范围](../../labs/shardingsphere-mysql-orders/README.md)。 |
| [Spring R2DBC](database-connectivity.md#spring-r2dbc) | 响应式关系库访问、SQL 参数绑定和单库事务。**联调实测** · [搭配 H2 验证库存与订单回滚](../../labs/spring-r2dbc-stock-transaction/README.md)。 |
| [H2](database-connectivity.md#h2) | 嵌入式 SQL、内存和文件数据库。**联调实测** · [搭配 Spring Batch 保存导入检查点](../../labs/spring-batch-chunk-restart/README.md) · [让内存测试夹具跨 JDBC 重连](../../labs/h2-shipment-fixture-lifetime/README.md) · [部分退款按付款限额与零分验收](../scenarios/partial-refund-budget.md#h2-shared-payment)。 · [退款迁移后查缺行](../scenarios/partial-refund-budget.md#split-identity) |
| [PostgreSQL 批量 UPSERT](database-connectivity.md#按业务键合并批量库存版本) | 先合并同键版本再更新，防止重放倒灌。**联调实测** · [库存版本回填](../../labs/postgres-stock-batch-revision-merge/README.md)。 |
| [PostgreSQL NOT VALID](database-connectivity.md#先约束新件数再验证历史) | 先应用新写入约束，再验证已修复的历史。**本机实测** · [发货件数约束](../../labs/postgres-shipment-check-not-valid/README.md)。 |
| [Litestream](database-connectivity.md#litestream) | SQLite 快照与 WAL 变更复制。**联调实测** · [移开原库后用文件副本恢复发货订单](../../labs/litestream-sqlite-restore/README.md)。 |
| [Python sqlite3 导入事务](database-connectivity.md#避免驱动提交半个发货批次) | 分离初始化脚本和业务事务。**本机实测** · [对照意外提交与完整回滚](../../labs/sqlite-python-shipment-script-transaction/README.md)。 |
| [SQLite STRICT ANY](database-connectivity.md#区分普通-any严格-any-与文本身份) | 按业务身份约束存储类型。**本机实测** · [保留文本运单号](../../labs/sqlite-strict-any-shipment-identity/README.md)。 |
| [SQLite RETURNING](database-connectivity.md#核对触发器计算后的发货事件字段) | 用返回的主键重查最终字段。**本机实测** · [发货件数与待发事件](../../labs/sqlite-returning-trigger-outbox/README.md) · [换规格重传原票](../scenarios/shipment-outbox-event.md#producer-replay)。 |
| [SQLite UPSERT 保留明细](database-connectivity.md#更新运单时不要级联清空包裹) | 对照替换删除与原地更新。**本机实测** · [保留包裹与件数](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md)。 |
| [SQLite 外键](database-connectivity.md#在提交时检查运单与包裹的外键) | 按连接生效、延迟约束与历史检查。**本机实测** · [验证运单包裹导入](../../labs/sqlite-shipment-foreign-keys/README.md)。 |
| [SQLite 递归 CTE](database-connectivity.md#审计商品类目父级与循环) | 类目父链遍历与发布检查。**本机实测** · [区分丢父级、循环和深度受限](../../labs/sqlite-category-path-audit/README.md)。 |
| [SQLite 部分唯一索引](database-connectivity.md#按有效状态限制唯一运单) | 状态限定的唯一约束与 UPSERT。**本机实测** · [有效运单唯一与取消后重建](../../labs/sqlite-shipment-active-unique/README.md)。 |
| [SQLite data_version](database-connectivity.md#sqlite) | 本地连接间变更探测。**本机实测** · [库存读缓存刷新](../../labs/sqlite-inventory-cache-data-version/README.md)。[导出期间刷新库存](../scenarios/stock-display-out-of-order.md#sqlite-reader) · [库存快照切换](../scenarios/stock-display-out-of-order.md#sqlite-stock-switch) |
| [SQLite Online Backup](database-connectivity.md#用-online-backup-复制写入中的数据库) | 在线快照及恢复核对。**本机实测** · [区分主文件复制与 WAL 逻辑快照](../../labs/sqlite-online-shipment-backup/README.md)。 |
| [SQLite](database-connectivity.md#sqlite) | 本地文件库、事务、WAL 与 FTS5。[支付库升级前查缺单](../scenarios/payment-notify-idempotency.md#order-manifest-upgrade)。**联调实测** · [搭配 JDBC 在写入期间保持报表快照](../../labs/sqlite-wal-snapshot/README.md) · [为已有商品表补齐并维护全文索引](../../labs/sqlite-fts5-product-index/README.md)。 · [商品标题按字面导出](../scenarios/product-title-search.md#literal-export) · [百人以上奖励审批](../scenarios/leaderboard-award-cutoff.md#paged-approval) · [批量资格恢复](../scenarios/leaderboard-award-cutoff.md#paged-publication) · [整批积分到账](../scenarios/leaderboard-award-cutoff.md#paged-points) |
| [PGlite](database-connectivity.md#pglite) | 嵌入式 WebAssembly PostgreSQL、事务与查询订阅。**本机实测** · [用 Live Query 更新发货列表](../../labs/pglite-live-shipment-list/README.md)。 |
| [SQLAlchemy](database-connectivity.md#sqlalchemy) | Python ORM、Session 和对象版本校验。**联调实测** · [搭配 SQLite 拒绝过期库存更新](../../labs/sqlalchemy-stock-version/README.md)。 |
| [Drizzle ORM](database-connectivity.md#drizzle-orm) | TypeScript 表结构、字段投影和数据库事务。**联调实测** · [搭配 SQLite 提交库存预留与审计](../../labs/drizzle-sqlite-inventory-audit/README.md)。 |
| [Badger](database-connectivity.md#badger) | Go 嵌入式键值库、逐项 TTL 和事务读取。**本机实测** · [报价重启后沿用原有效期](../../labs/badger-carrier-quote-ttl/README.md)。 |
| [bbolt](database-connectivity.md#bbolt) | Go 嵌入式键值数据库、读事务快照和有序游标。**本机实测** · [按租户续读发货记录](../../labs/bbolt-tenant-shipment-scan/README.md)。 |
| [RocksDB](database-connectivity.md#rocksdb) | 嵌入式键值存储、WAL 和原子写入批次。**本机实测** · [一批提交发货累计量和位点](../../labs/rocksdb-shipment-checkpoint/README.md)。 |
| [LMDB](database-connectivity.md#lmdb) | 本地映射型键值库、读快照与单写事务。**本机实测** · [切换仓库售后价格版本](../../labs/lmdb-warehouse-price-generation/README.md)。[旧价包晚到](../scenarios/catalog-sku-price-publication.md#offline-release) · [价库丢失生效指针](../scenarios/catalog-sku-price-publication.md#missing-active) |
| [Apache TinkerPop TinkerGraph](database-connectivity.md#apache-tinkerpop-tinkergraph) | 进程内属性图与 Gremlin 遍历。**本机实测** · [仓配线路按方向、状态和跳数查询](../../labs/tinkergraph-warehouse-lanes/README.md)。 |
| [MySQL JSON_TABLE](database-connectivity.md#mysql-json_table) | JSON 数组转 SQL 行、字段存在检查及金额转换。**联调实测** · [拆分并汇总物流费用](../../labs/mysql-json-table-shipment-fees/README.md)。 |
| [MySQL InnoDB](database-connectivity.md#mysql-innodb) | 行级锁、事务、复合索引和唯一键补写。**联调实测** · [搭配 JDBC 领取发货任务](../../labs/mysql-skip-locked/README.md) · [Worker 续租跨期拒绝](../scenarios/shipment-task-lease-recovery.md#mysql-lease-renew) · [发货流水索引](../../labs/mysql-shipment-index/README.md) · [运费补写、审计与关联签收单](../../labs/mysql-callback-upsert/README.md) · [运费补录用普通 INSERT 精确重放](../../labs/mysql-freight-replay-strict/README.md) · [限品优惠券门槛](../scenarios/coupon-scoped-threshold.md) · [限品范围不拼接 CSV](../../labs/mysql-coupon-scope/README.md#scope-concat) · [会员价排序后分页](../scenarios/box-list-price-view.md#mysql-price-page) · [改价后安全重刷续页](../scenarios/box-list-price-view.md#versioned-price-cursor) · [埋点重投按原键核对](../scenarios/visit-pv-uv.md#retry-current-read) · [手工补发积分与流水对账](../scenarios/loyalty-grant-reconciliation.md) · [补发审批换版](../scenarios/loyalty-grant-reconciliation.md#approved-revision) · [已发布商城最低价与回填](../scenarios/catalog-sku-price-publication.md) · [Java 接口保留无价而非免费](../scenarios/catalog-sku-price-publication.md#nullable-price-dto) · [活动文案权威版本](../scenarios/localized-promotion-template.md#release-authority)。 |
| [MySQL 事件时间规范化](../../labs/mysql-visit-epoch-units/README.md) | 按来源格式校验秒与毫秒，统一为整数毫秒后按北京时间统计；异常批次不发布。**MySQL 8.0 实测**。 |
| [MySQL 跨年销售周报](../../labs/mysql-sales-iso-week/README.md) | 北京时间自然周键、周内付款人数去重与缺日阻断。**MySQL 8.0 实测**。 |
| [Apache Cassandra](database-connectivity.md#apache-cassandra) | 按分区查询、复制一致性与条件写入。**联调实测** · [两人同时预占最后一件库存](../../labs/cassandra-single-unit-lwt/README.md)。 |
| [Psycopg 3](database-connectivity.md#psycopg-3) | Python PostgreSQL 客户端、Pipeline 批次及同步边界。**联调实测** · [发货写入失败按组回滚并恢复](../../labs/psycopg-pipeline-shipment-batches/README.md)。 |
| [PostgreSQL](database-connectivity.md#postgresql) | 事务通知、独立监听连接与[发货待办补扫和回执核查](../scenarios/shipment-outbox-event.md#postgres-batch-review)。[月台预约与改期](../scenarios/dock-slot-booking.md)。**联调实测** · [搭配 JDBC 唤醒发货工作者](../../labs/postgres-listen-notify/README.md) · [在数据库按商家限制订单读写](../../labs/postgresql-rls-store-orders/README.md)。 |
| [PostgreSQL Serializable](database-connectivity.md#保护至少一座接单月台) | 跨行约束、序列化失败和完整重试。**联调实测** · [不能关最后一个月台](../../labs/postgres-last-dock-serializable/README.md)。 |
| [PostgreSQL 发货任务租约](database-connectivity.md#领取任务后拒绝旧代完成回执) | 跳过占用、原子领取、回执代数。**联调实测** · [发货任务补领与拒绝旧回执](../../labs/postgres-shipment-lease-claim/README.md)。 |
| [PostgreSQL 行锁超时](database-connectivity.md#扣库存等锁超时后回滚整笔) | 语句预算、SQLSTATE、事务和业务重试。**联调实测** · [库存及流水核对](../../labs/postgres-stock-lock-timeout/README.md)。 |
| [PostgreSQL 并发唯一索引](database-connectivity.md#复核并发建立的运单唯一索引) | 识别失败后的无效索引及验证重建。**联调实测** · [商家内运单唯一](../../labs/postgres-concurrent-shipment-index/README.md)。 |

## 数据同步与处理

[SQL 数据同步操作](data-pipelines.md#sql-数据同步)包含首次全量、后续增量和源目标校验。SQL 结构版本管理可查看下表的 Flyway 与 Liquibase。

| 组件 | 常见用法 |
| --- | --- |
| [MySQL Replication](data-pipelines.md#mysql-replication) | 原生主从复制、binlog、GTID、延迟和状态检查 |
| [PostgreSQL Logical Replication](data-pipelines.md#postgresql-logical-replication) | Publication、Subscription、行标识、复制槽和 WAL。**联调实测** · [订单表初始复制、增量与暂停恢复](../../labs/postgres-logical-replication/README.md)。 |
| [Canal](data-pipelines.md#canal) | MySQL binlog 订阅、获取批次与确认；[MQ Protobuf 发货重投](../../labs/canal-rocketmq-shipment-replay/README.md)验证编解码和消费重投；[真实 MySQL 源联调](../../labs/canal-rocketmq-shipment-replay/README.md#real-source)另测多行与回滚；[文件位点续读](../../labs/canal-rocketmq-shipment-replay/README.md#source-restart)另测只重启 Canal · [注册发券多行与重投](../scenarios/signup-coupon-cdc.md) |
| [阿里云 DTS](data-pipelines.md#阿里云-dts) | 托管迁移、全量和增量同步、订阅与任务监控 |
| [Apache Flink](data-pipelines.md#apache-flink) | DataStream 或 SQL、事件时间、窗口和状态恢复。**可运行** · [付款窗口与迟到输出](../../labs/flink-event-time/README.md)。 |
| [Flink CDC](data-pipelines.md#flink-cdc) | 数据库快照、增量捕获、Schema 演进和 Pipeline |
| [Debezium](data-pipelines.md#debezium) | 数据库连接器、变更事件、快照和 offset 恢复。**联调实测** · [搭配 PostgreSQL 读取订单 CDC](../../labs/debezium-postgres-events/README.md) · [路由发货事务 Outbox 事件](../../labs/debezium-postgres-outbox/README.md)。 |
| [MongoDB Change Stream](data-pipelines.md#mongodb-change-stream) | 订阅集合变更、持久化恢复令牌、重启续读。**联调实测** · [恢复订单看板消费者](../../labs/mongodb-change-stream-resume/README.md)。 |
| [Apache Kafka Connect](data-pipelines.md#apache-kafka-connect) | Source/Sink 插件、Worker、REST 与位点管理。**联调实测** · [搭配 Kafka 传输追加文件并续跑](../../labs/kafka-connect-filestream/README.md)。 |
| [xxHash](data-pipelines.md#xxhash) | 非加密流式指纹与固定字节序。**本机实测** · [不同分块核对同一发货清单](../../labs/xxhash-shipment-stream/README.md)。 |
| [fxamacker/cbor](data-pipelines.md#fxamackercbor) | Go CBOR 编解码、确定性和严格字段校验。**本机实测** · [为库存快照生成稳定内容指纹](../../labs/cbor-stock-fingerprint/README.md)。 |
| [Apache Avro](data-pipelines.md#apache-avro) | 事件 Schema、二进制编码与逻辑类型。**本机实测** · [以 decimal 精确传递发货费用](../../labs/avro-shipment-fee-decimal/README.md)。 |
| [Avro 字段别名](data-pipelines.md#分步迁移运单字段名) | reader 别名、双向兼容及空默认值风险。**本机实测** · [运单字段滚动迁移](../../labs/avro-shipment-field-rename/README.md)。 |
| [Apicurio Registry](data-pipelines.md#apicurio-registry) | 消息 Schema 登记、版本与兼容性。**联调实测** · [搭配 Avro 检查订单事件的演进](../../labs/apicurio-avro-compatibility/README.md)。 |
| [Redpanda Connect](data-pipelines.md#redpanda-connect) | 数据管道、Bloblang 转换与错误分流。**联调实测** · [隔离无效发货事件](../../labs/redpanda-connect-shipment-quarantine/README.md)。 |
| [JSONata](data-pipelines.md#jsonata) | JSON 查询、字段映射、格式转换和断言。**本机实测** · [Node.js 统一承运商状态回调](../../labs/jsonata-carrier-webhook/README.md)。 |
| [Java JAXP](data-pipelines.md#java-jaxp) | XML 结构、约束与协议命名空间校验。**本机实测** · [校验承运商发货清单](../../labs/jaxp-carrier-manifest-schema/README.md)。 |
| [NetworkNT JSON Schema](data-pipelines.md#networknt-json-schema) | Java JSON 实例校验、条件字段和错误位置。**本机实测** · [发布订单事件前验证配送地址](../../labs/json-schema-order-validation/README.md)。 |
| [Python jsonschema](data-pipelines.md#python-jsonschema) | Draft 2020-12 契约组合与未知字段约束。**本机实测** · [组合仓库发货事件契约](../../labs/jsonschema-warehouse-event-compose/README.md) · [实测启用扫码时间格式校验](../../labs/jsonschema-shipment-timestamp/README.md)。 |
| [Pydantic](data-pipelines.md#pydantic) | 数据模型、字段别名和显式冲突校验。**本机实测** · [迁移承运商运单字段](../../labs/pydantic-shipment-alias-migration/README.md)。 |
| [Apache Arrow](data-pipelines.md#apache-arrow) | 列式内存结构、记录批次和进程间数据交换。**联调实测** · [搭配 DuckDB 查询发货流](../../labs/arrow-duckdb-shipment-stream/README.md) · [首行缺字段也保留对账列](../../labs/arrow-parquet-late-fee/README.md)。 |
| [Python heapq](data-pipelines.md#python-heapq) | 堆及有序多路归并。**本机实测** · [合并发货 CSV 并验证交付](../../labs/python-heapq-shipment-export/README.md)。 |
| [Python zoneinfo 重复小时](data-pipelines.md#分开回拨时重复的发货小时) | UTC 聚合键、本地偏移显示。**本机实测** · [发货小时桶](../../labs/zoneinfo-shipment-repeated-hour/README.md)。 |
| [Python zoneinfo](data-pipelines.md#python-zoneinfo) | IANA 时区、当地业务日与 UTC 查询边界。**联调实测** · [搭配 SQLite 核对跨时区发货日报](../../labs/zoneinfo-shipment-day/README.md) · [月台时区升级](../scenarios/dock-slot-booking.md#zone-upgrade) |
| [pandas](data-pipelines.md#pandas) | 表连接、分组与时间窗口。**本机实测** · [区分首日消费和累计 LTV](../../labs/pandas-cohort-day-window/README.md) · [按下单时间核对已生效报价](../../labs/pandas-effective-price-at-order/README.md) · [订单满件价撤档](../scenarios/order-price-reconciliation.md#tier-pricing) · [订单撤价复核](../scenarios/order-price-reconciliation.md#withdrawal) · [区分仓库未上报、金额未知与真实零](../../labs/pandas-warehouse-coverage/README.md)。 · [组合支付漏零额行](../scenarios/order-price-reconciliation.md#full-payment-lines) |
| [Polars](data-pipelines.md#polars) | Python LazyFrame、列式扫描、筛选下推和时区处理。**本机实测** · [按北京时间统计各仓周运费](../../labs/polars-shipment-weekly/README.md) · [校验仓库档案关联基数](../../labs/polars-shipment-join-cardinality/README.md)。[运费对账重算](../scenarios/shipment-export-filter.md#warehouse-refresh) |
| [dbt Core](data-pipelines.md#dbt-core) | SQL 模型、增量构建和数据测试。**联调实测** · [搭配 DuckDB 按修订号更新发货费用](../../labs/dbt-duckdb-shipment-revisions/README.md)。 |
| [SQLGlot](data-pipelines.md#sqlglot) | Python SQL 解析、方言转换和生成。**联调实测** · [把 SQLite 发货日报迁移到 DuckDB 并比对结果](../../labs/sqlglot-shipment-report/README.md)。 |
| [Apache Calcite](data-pipelines.md#apache-calcite) | SQL 解析、优化、适配器及过滤下推。**本机实测** · [Java 发货数据源部分下推条件](../../labs/calcite-shipment-filter-pushdown/README.md)。 |
| [QuestDB](data-pipelines.md#questdb) | 时序数据、ILP 写入、指定时间戳和 SQL 窗口。**联调实测** · [乱序发货上报与分钟汇总](../../labs/questdb-shipment-event-time/README.md)。 |
| [Node.js Intl.Collator](data-pipelines.md#nodejs-intlcollator) | 展示自然排序与可续读的二级键。**本机实测** · [SKU 游标分页](../../labs/node-sku-collation-cursor/README.md)。 |
| [NumPy](data-pipelines.md#numpy) | 数组计算、整数类型和边界验证。**本机实测** · [防止盘点金额乘积回绕](../../labs/numpy-inventory-cent-overflow/README.md) · [同库存索引逐事件累加](../../labs/numpy-repeated-stock-index/README.md)。 |
| [JDK DecimalFormat](data-pipelines.md#jdk-decimalformat) | 本地化数值解析与精确金额。**本机实测** · [运费格式校验](../../labs/jdk-localized-freight-decimal/README.md)。 |
| [JavaMoney / Moneta](data-pipelines.md#javamoney-与-moneta) | Java 币种金额、精确累加及舍入。**本机实测** · [在发货单据层汇总和舍入费用](../../labs/javamoney-shipment-invoice-rounding/README.md)。 |
| [shopspring/decimal](data-pipelines.md#shopspringdecimal) | Go 十进制定点数、商与余数和金额舍入。**本机实测** · [整单优惠精确分摊到商品行](../../labs/go-decimal-invoice-discount/README.md)。 |
| [Python decimal](data-pipelines.md#python-decimal) | 局部精度与按笔取整。**本机实测** · [佣金按已入账金额汇总](../../labs/python-decimal-referral-credit/README.md)。 · [佣金冲回丢分](../scenarios/commission-settlement-replay.md#exact-credit-total) |
| [Python JSON](data-pipelines.md#python-json) | 按标准 JSON 输出看板数据。**联调实测** · [零、无请求和非有限值](../../labs/python-json-warehouse-nonfinite/README.md)。 |
| [JDK BigDecimal](data-pipelines.md#jdk-bigdecimal) | 定点精度、金额同值比较。**本机实测** · [核对付款回调重投与冲突](../../labs/jdk-decimal-callback-replay/README.md)。 |
| [JDK BigInteger](data-pipelines.md#jdk-biginteger) | 无溢出整数运算和分币退款。**本机实测** · [商品行部分退款守住总额](../../labs/jdk-biginteger-partial-refund/README.md)。 |
| [JDK DateTimeFormatter](data-pipelines.md#jdk-datetimeformatter) | 业务日期严格解析和日历年格式。**本机实测** · [验证闰日和年末文件名](../../labs/jdk-strict-settlement-date/README.md)。 |
| [Apache Commons CSV](data-pipelines.md#apache-commons-csv) | CSV 表头、转义与记录解析。**本机实测** · [搭配 Commons IO 读取带 BOM 的发货费用文件](../../labs/commons-csv-shipment-import/README.md)。 |
| [jsoup](data-pipelines.md#jsoup) | HTML 解析、CSS 选择器及标签属性许可清单。**本机实测** · [导入供应商商品目录](../../labs/jsoup-supplier-catalog/README.md)。 |
| [Woodstox](data-pipelines.md#woodstox) | StAX 游标、XML 命名空间与错误位置。**本机实测** · [按批暂存仓库发货清单](../../labs/woodstox-shipment-manifest/README.md)。 |
| [lxml XSLT](data-pipelines.md#lxml-xslt) | XML 命名空间、样式表和键匹配。**本机实测** · [按仓库统一承运商状态](../../labs/lxml-carrier-xslt-routing/README.md)。 |
| [GNU comm](data-pipelines.md#gnu-comm) | 检查排序，将两份文本清单分为差集和交集。**本机实测** · [运单漏扫与重复扫描对账](../../labs/gnu-comm-shipment-reconcile/README.md)。 |
| [GNU sort](data-pipelines.md#gnu-sort) | 验证分片顺序并按同一比较条件合并。**本机实测** · [仓库发货分片](../../labs/gnu-sort-shipment-merge-check/README.md)。 |
| [Python Counter](data-pipelines.md#python-counter) | 保留分组统计的正负差。**本机实测** · [仓库盘盈盘亏](../../labs/python-counter-inventory-balance/README.md)。 |
| [Python csv](data-pipelines.md#python-csv) | CSV 表头、行宽和父子明细合同。**本机实测** · [发货批次校验](../../labs/python-csv-shipment-schema-gate/README.md)。 |
| [Python gzip](data-pipelines.md#python-gzip) | 流式压缩、可控头和 CRC 校验。**本机实测** · [复现发货 CSV 压缩摘要](../../labs/python-reproducible-gzip-export/README.md)。 |
| [JDK Properties](data-pipelines.md#jdk-properties) | 按明确字符集读取配置并处理文件头。**本机实测** · [中文面单配置](../../labs/jdk-properties-shipment-charset/README.md) · [活动模板与请求时窗](../scenarios/localized-promotion-template.md#request-window) |
| [Python ElementTree](data-pipelines.md#python-elementtree) | XML 流式事件、移除完成节点。**本机实测** · [发货 XML 整批验收](../../labs/python-elementtree-shipment-detach/README.md)。 |
| [Java StAX](data-pipelines.md#java-stax) | XML 流式读取、文本节点和命名空间。**本机实测** · [运单文本完整性](../../labs/jdk-stax-shipment-tracking/README.md)。 |
| [JDK ZIP](data-pipelines.md#jdk-zip) | 归档结构及逐表业务核对。**本机实测** · [发货 ZIP 尾部截断](../../labs/jdk-shipment-zip-directory/README.md)。 |
| [Python zipfile](data-pipelines.md#python-zipfile) | 归档成员清单和同名冲突。**本机实测** · [发货 ZIP 入口验收](../../labs/python-zip-shipment-members/README.md)。 |
| [Go bufio.Scanner](data-pipelines.md#go-bufioscanner) | 逐行读取、行大小上限与整份验收。**本机实测** · [发货文件拒绝部分结果](../../labs/go-scanner-shipment-report/README.md)。 |
| [Go CSV](data-pipelines.md#go-encodingcsv) | 延迟消费的记录所有权。**本机实测** · [批量保留发货明细](../../labs/go-csv-shipment-row-reuse/README.md)。 |
| [Zstandard](data-pipelines.md#zstandard) | 流式压缩、解压和帧校验。**本机实测** · [用 Go 压缩并核对仓库 CSV](../../labs/zstd-warehouse-csv-export/README.md) · [给小库存事件训练字典](../../labs/zstd-stock-event-dictionary/README.md)。 · [CLI 解压失败时保留旧表](../../labs/zstd-warehouse-frame-boundaries/README.md#cli-publication-gate) |
| [openpyxl](data-pipelines.md#openpyxl) | Python XLSX 读写、单元格类型及只读导入。**本机实测** · [保留发货表的文本 ID](../../labs/openpyxl-shipment-text-ids/README.md) · [跨工作簿日期系统导入](../../labs/openpyxl-warehouse-date-epoch/README.md) · [重扫错误的使用范围](../../labs/openpyxl-shipment-dimension/README.md) · [按真实合并范围读运单](../../labs/openpyxl-shipment-merged-waybill/README.md) · [发货表隐藏行列](../scenarios/shipment-file-import.md#visible-detail) · [发货时间误作零点](../scenarios/shipment-file-import.md#dispatch-seconds) |
| [openpyxl 发货长备注](../../labs/openpyxl-shipment-note-handoff/README.md) | [发货备注](../scenarios/shipment-header-pagination.md#long-shipment-note)按字数和换行数拆段，回读失败保留旧文件。**openpyxl 3.1.5 实测**。 |
| [Apache POI](data-pipelines.md#apache-poi) | Java 读写 Office 文件，SXSSF 支持按窗口流式写出 XLSX。**本机实测** · [逐行导出发货明细并读回](../../labs/apache-poi-shipment-export/README.md)。 |
| [Delta Lake 与 delta-rs](data-pipelines.md#delta-lake-与-delta-rs) | 表事务日志、按键合并和版本读取。**联调实测** · [搭配 PyArrow 验证发货批次重放](../../labs/delta-rs-shipment-merge/README.md)。 |
| [PyArrow Hive 分区](data-pipelines.md#按字符串保留仓库分区键) | 显式分区类型、目录筛选与缺键处理。**本机实测** · [仓库编码和对账金额](../../labs/arrow-hive-warehouse-key/README.md)。 |
| [Apache Iceberg](data-pipelines.md#apache-iceberg) | 表快照、数据文件管理和历史读取。**联调实测** · [搭配 PyIceberg 复算结账和当前金额](../../labs/iceberg-shipment-snapshots/README.md)。 |
| [Apache SeaTunnel](data-pipelines.md#apache-seatunnel) | Source、Transform、Sink 数据集成任务 |
| [Apache Camel](data-pipelines.md#apache-camel) | 应用间消息路由、协议连接和异常处理。**联调实测** · [搭配 File 和 HTTP 导入 CSV](../../labs/camel-file-http-import/README.md) · [用 JDBC 仓库跨重启去重](../../labs/camel-jdbc-event-dedup/README.md)。 |
| [Apache MINA SSHD 与 SFTP](data-pipelines.md#apache-mina-sshd-与-sftp) | Java SFTP、主机密钥核验和文件交付。**联调实测** · [传完后发布对账 CSV](../../labs/sftp-staged-upload/README.md)。 |
| [Flyway](release-tools.md#flyway) | 版本化 SQL、迁移记录与校验和。**可运行** · [订单表版本化迁移与校验](release-tools.md#订单表版本化迁移与校验)。**联调实测** · [搭配 Spring Boot 自动迁移](release-tools.md#搭配-spring-boot-启动时迁移) · [按校验和重跑报表视图](../../labs/flyway-repeatable-report-view/README.md)。 |
| [Goose](release-tools.md#goose) | SQL 迁移版本、事务和进度记录。**联调实测** · [搭配 SQLite 回滚失败的发货变更](../../labs/goose-shipment-migration/README.md)。 |
| [Liquibase](release-tools.md#liquibase) | Changelog、SQL 预览、结构变更与版本标签回退。**联调实测** · [搭配 H2 回退订单表](../../labs/liquibase-rollback/README.md) · [显式选择 demo 后执行样例数据迁移](../../labs/liquibase-demo-context/README.md)。 |

## 分布式日志

| 组件 | 常见用法 |
| --- | --- |
| [Node.js AsyncLocalStorage](distributed-logging.md#nodejs-asynclocalstorage) | 异步请求作用域和日志字段关联。**联调实测** · [避免承运商回调日志串请求号](../../labs/node-async-context-carrier/README.md)。 |
| [Zap](distributed-logging.md#zap) | Go 结构化日志、输出 Core 和消息采样。**本机实测** · [对承运商重复超时做窗口采样](../../labs/zap-carrier-log-sampling/README.md)。 |
| [Logback](distributed-logging.md#logback) | Java 日志输出、异步队列和过载丢弃。**联调实测** · [慢下游时核对 INFO、WARN 与写入顺序](../../labs/logback-async-overload/README.md)。 |
| [Python 日志队列](distributed-logging.md#python-日志队列) | 跨进程日志、单写入轮转。**本机实测** · [归档回查发货请求号](../../labs/python-logging-worker-rotation/README.md)。 |
| [logrotate](distributed-logging.md#logrotate) | 外部日志轮转、归档及应用写入端重开。**联调实测** · [发货日志轮转](../../labs/logrotate-shipment-file-reopen/README.md)。 |
| [Micrometer Context Propagation](distributed-logging.md#micrometer-context-propagation) | 快照捕获、线程池任务装饰和上下文恢复。**联调实测** · [搭配 Logback 保留异步日志的请求号](../../labs/micrometer-mdc-executor/README.md)。 |
| [Fluent Bit](distributed-logging.md#fluent-bit) | 采集和转发日志。**可运行** · [合并 Java 异常堆栈](distributed-logging.md#合并-java-异常堆栈)。**联调实测** · [搭配 Loki 查完整异常](distributed-logging.md#搭配-loki-集中检索完整堆栈)。 |
| [Logstash](distributed-logging.md#logstash) | Input、Filter、Output，日志解析、字段处理与持久队列 |
| [Vector](distributed-logging.md#vector) | 日志输入、VRL 变换与路由。**联调实测** · [将允许字段转发到 HTTP 接收端](../../labs/vector-log-routing/README.md)。 |
| [Grafana Alloy](distributed-logging.md#grafana-alloy) | 组件式采集、本地文件跟踪和 Loki 日志转发。**联调实测** · [用 Loki 写入协议验证发货日志](../../labs/grafana-alloy-shipment-logs/README.md)。 |
| [Grafana Loki](distributed-logging.md#grafana-loki) | 集中存储、按标签和正文查日志。**联调实测** · [搭配 Fluent Bit 采集 Java 堆栈](distributed-logging.md#搭配-loki-集中检索完整堆栈) · [将坏 JSON 留在日志诊断而非指标](../../labs/loki-shipment-json-errors/README.md)。 |
| [Kibana](observability-tools.md#kibana) | Elasticsearch Data View、Discover 与 KQL |

## 优雅上线、灰度发布与探针

| 组件 | 常见用法 |
| --- | --- |
| [Kubernetes Deployment](release-tools.md#kubernetes-deployment) | 分批替换 Pod、滚动状态与修订回滚 |
| [Kubernetes Probes](release-tools.md#kubernetes-probes) | 启动、就绪与存活检查，及对应的摘流或重启。 [gRPC 接入示例](../../labs/grpc-health-probe/README.md#搭配-kubernetes-探针) |
| [Spring Boot](release-tools.md#spring-boot) | 应用启动、自动配置和数据源。**联调实测** · [搭配 Flyway 升级订单表](release-tools.md#搭配-spring-boot-启动时迁移) · [搭配 Quartz 重启补跑](scheduling.md#搭配-spring-boot-用-jdbc-恢复错过的触发)。 |
| [Spring Boot Actuator](release-tools.md#spring-boot-actuator) | 健康探针、应用信息与 JVM 指标。**可运行** · [HTTP 探针](release-tools.md#搭配-kubernetes-使用-http-探针) · [导出 JVM 指标](release-tools.md#搭配-prometheus-采集应用指标)。**联调实测** · [导出发货业务耗时](../../labs/micrometer-actuator-timer/README.md) · [就绪摘流和在途请求排空](../../labs/spring-boot-shipment-drain/README.md) · [只在就绪组检查必需的库存服务](../../labs/actuator-warehouse-readiness/README.md)。 |
| [Grafana k6](release-tools.md#grafana-k6) | 用脚本发送请求、统计指标，并按阈值给出退出状态。**联调实测** · [搭配 HTTP 库存 API 做发布门禁](../../labs/k6-http-release-gate/README.md)。 |
| [Argo Rollouts](release-tools.md#argo-rollouts) | 灰度权重、观察与自动分析、晋级或中止 |
| [Micronaut](release-tools.md#micronaut) | 类型化配置、编译期依赖注入及按名称创建 Bean。**本机实测** · [按承运商生成报价客户端](../../labs/micronaut-carrier-quote-config/README.md)。 |
| [fsnotify](release-tools.md#fsnotify) | Go 本地文件系统通知与目录监听。**联调实测** · [原子替换发货 Worker 配置并保留最后有效值](../../labs/fsnotify-worker-config-reload/README.md)。 |
| [Apache Commons Configuration](release-tools.md#apache-commons-configuration) | Java 配置组合、覆盖顺序、变量展开及类型读取。**本机实测** · [按仓区覆盖发货 Worker 配置](../../labs/commons-configuration-warehouse-overrides/README.md)。 |
| [Python ConfigParser](../../labs/configparser-picker-required-layer/README.md) | **本机实测** · [隔离仓区必填层与旧配额](../scenarios/warehouse-quota-reload.md)。 |
| [PyYAML](release-tools.md#pyyaml) | YAML 映射解析与严格配置子集。**本机实测** · [在覆盖前拒绝重复仓库额度](../../labs/pyyaml-warehouse-quota/README.md) · [隔离来自同一锚点的仓级规则](../../labs/pyyaml-warehouse-runtime-isolation/README.md) · [两仓文件整版切换](../scenarios/warehouse-quota-reload.md#yaml-file-release)。 · [单仓超限整批拒绝](../scenarios/warehouse-quota-reload.md#single-file-capacity) |
| [Python tomllib](release-tools.md#coupon-toml) | [限品券预览与整分门槛](../scenarios/coupon-scoped-threshold.md#scoped-preview)，单进程文件重载实测。 |
| [SnakeYAML Engine](release-tools.md#snakeyaml-engine) | Java YAML Core Schema 与路由字段类型。**本机实测** · [保留文本线路号及开关类型](../../labs/snakeyaml-warehouse-route-types/README.md)。 |
| [Pydantic Settings](release-tools.md#pydantic-settings) | Python 配置来源、优先级、嵌套字段与启动校验。**本机实测** · [合并发货 Worker 的 `.env`、环境变量和挂载凭据](../../labs/pydantic-settings-shipment-worker/README.md)。 |
| [OpenFeature 与 flagd](release-tools.md#openfeature-与-flagd) | 类型化功能开关、请求上下文、规则求值和默认值。**联调实测** · [搭配 Go 按门店灰度运费预估](../../labs/openfeature-flagd/README.md)。 |

## 容器构建

| 组件 | 常见用法 |
| --- | --- |
| [Distribution](docker-build.md) | OCI 镜像仓库。**本机实测** · [发布标签指向报告与镜像平台核对](../scenarios/registry-image-platform.md#artifact-review)。 |
| [Docker BuildKit](docker-build.md#docker-buildkit) | Dockerfile、JAR 打包、构建上下文、多阶段构建和镜像检查 |
| [Jib Maven](docker-build.md#jib-maven) | 从 Maven 导出分层 OCI 镜像。**联调实测** · [核对只改 Java 源码时的层摘要](../../labs/jib-java-layered-tar/README.md)。 |
| [Docker Compose](docker-build.md#docker-compose) | 多容器启动、健康检查、依赖顺序和日志 |

## 对象存储

| 组件 | 常见用法 |
| --- | --- |
| [SeaweedFS](object-storage.md#seaweedfs) | S3 对象、bucket 和元数据。**联调实测** · [搭配 AWS SDK 直传报表](../../labs/seaweedfs-s3-presign/README.md) · [大型对账文件分段上传和取消](../../labs/seaweedfs-s3-multipart/README.md)。 |
| [Restic](object-storage.md#restic) | 文件备份快照、按版本恢复和仓库校验。**实测** · [恢复历史与当前发货对账文件](../../labs/restic-shipment-report-restore/README.md) · [按报表标签预览保留结果](../../labs/restic-shipment-retention-groups/README.md)。 · [月结重验混入旧回执](../scenarios/shipment-reconciliation-freshness.md#restore-overlay) |
| [Apache PDFBox](object-storage.md#apache-pdfbox) | PDF 读取、文字位置排序和字段提取。**本机实测** · [核对运费发票号、币种和金额](../../labs/pdfbox-freight-invoice/README.md)。 |
| [Apache Tika](object-storage.md#apache-tika) | 识别内容类型和提取文档信息。**本机实测** · [保存发货凭证前核对 MIME 与后缀](../../labs/tika-upload-content-type/README.md)。 |

## 制品与持续交付

| 组件 | 常见用法 |
| --- | --- |
| [Picocli](delivery-tools.md#picocli) | Java 命令行、参数分组、互斥校验和退出状态。**本机实测** · [验证发货对账命令的仓区范围](../../labs/picocli-shipment-reconciliation-scope/README.md)。 |
| [Java NIO Files](delivery-tools.md#java-nio-files) | 本机临时文件和不可覆盖交付。**本机实测** · [核对报表首个发布者](../../labs/jdk-nio-first-publisher/README.md) · [下载跨换版时固定同一文件](../../labs/jdk-nio-report-snapshot/README.md)。 |
| [JDK ServiceLoader](delivery-tools.md#jdk-serviceloader) | 在最终构件发现服务实现。**本机实测** · [承运商适配器单包重复资源合并](../../labs/jdk-serviceloader-carrier-packaging/README.md)。 |
| [JDK ProcessBuilder](delivery-tools.md#jdk-processbuilder) | 子进程日志和业务结果分别接收。**本机实测** · [发货导出管道](../../labs/jdk-shipment-process-pipes/README.md)。 |
| [Python subprocess](delivery-tools.md#python-subprocess) | 本机命令驱动、进程组和超时。**本机实测** · [限制发货导出子进程时间](../../labs/python-subprocess-export-timeout/README.md)。 |
| [Git gitattributes](delivery-tools.md#git-gitattributes) | 控制脚本在工作区的行尾。**本机实测** · [LF 入口的跨平台检出](../../labs/git-shell-checkout-line-endings/README.md)。 |
| [GNU du](delivery-tools.md#gnu-du) | 查看报表工作区实际分配与逻辑长度。**本机实测** · [稀疏文件及硬链接清理](../../labs/gnu-du-report-staging-bytes/README.md)。 |
| [GNU timeout](delivery-tools.md#gnu-timeout) | 命令时间预算、退出码和产物验收。**本机实测** · [发货报表发布门禁](../../labs/gnu-timeout-shipment-publish-gate/README.md)。 |
| [GNU findutils](delivery-tools.md#gnu-findutils) | 无歧义文件名、子进程退出状态与批次发布。**本机实测** · [发货分片门禁](../../labs/findutils-shipment-batch-gate/README.md)。 |
| [GNU Make](delivery-tools.md#gnu-make) | 失败目标清理与安全发布报表。**本机实测** · [发货报表失败和重试](../../labs/gnu-make-shipment-failed-target/README.md)。 |
| [Go Task](delivery-tools.md#go-task) | Taskfile 依赖编排、共享步骤和退出状态。**本机实测** · [并行生成出入库汇总并组装清单](../../labs/taskfile-warehouse-reports/README.md)。 |
| [OpenTofu](delivery-tools.md#opentofu) | 声明式基础设施配置、计划和状态地址迁移。**本机实测** · [用 moved 重命名仓库对账资源](../../labs/opentofu-warehouse-resource-move/README.md)。 |
| [Helm](delivery-tools.md#helm) | Chart 渲染、values、安装、升级与回滚。**可运行** · [用 Schema 校验环境覆盖参数](delivery-tools.md#用-schema-校验环境覆盖参数) · [保留显式 false](../../labs/helm-explicit-false-switch/README.md)。 |
| [CUE](delivery-tools.md#cue) | 声明式数据约束、跨字段检查和配置计算。**实测** · [发布前校验应用数据库连接预算](../../labs/cue-database-budget/README.md)。 |
| [uv](delivery-tools.md#uv) | Python 项目依赖组、锁文件检查和环境同步。**本机实测** · [区分库存 Worker 的运行和测试依赖](../../labs/uv-warehouse-dependency-groups/README.md)。 |
| [pip 摘要校验](delivery-tools.md#pip-摘要校验) | 锁定 wheel 文件、离线安装与摘要拒绝。**本机实测** · [仓库规则包只装批准构建](../../labs/pip-wheel-hash-warehouse-rules/README.md)。 |
| [Maven Resources Plugin](delivery-tools.md#maven-resources-plugin) | 构建占位符与运行时配置边界。**实测** · [保留发货仓库运行时占位符](../../labs/maven-resource-delimiters/README.md)。 |
| [Maven Enforcer](delivery-tools.md#maven-enforcer) | Maven 阶段校验和依赖图版本收敛。**实测** · [发现直接依赖与 Commons Text 的版本冲突](../../labs/maven-enforcer-dependency-convergence/README.md)。 |
| [jq](delivery-tools.md#jq) | 可执行的 JSON 校验和 CI 退出码。**本机实测** · [防止空实例门禁误放行](../../labs/jq-warehouse-rollout-gate/README.md) · [保持仓区显式关闭](../../labs/jq-warehouse-scan-overrides/README.md)。 · [发货 JSON 逐票核对](../../labs/jq-shipment-manifest-keys/README.md) |
| [Git bundle](delivery-tools.md#git-bundle) | 离线传输对象、校验增量前置与发布快进。**本机实测** · [发货契约离线增量](../../labs/git-bundle-shipment-contract/README.md)。 |
| [Git archive](delivery-tools.md#git-archive) | 从审核提交生成交付包并校验文件。**本机实测** · [发货接口交付包](../../labs/git-archive-shipment-contract/README.md)。 |
| [Git 发布祖先检查](delivery-tools.md#git-发布祖先检查) | 祖先退出码与浅克隆缺历史。**本机实测** · [发布门禁](../../labs/git-shallow-release-ancestry/README.md)。 |
| [Git bisect](delivery-tools.md#git-bisect) | 提交二分与自动测试回归。**本机实测** · [找出优惠券满额回归](../../labs/git-bisect-coupon-boundary/README.md)。 |
| [Kustomize](delivery-tools.md#kustomize) | 复用 Kubernetes 基础清单，按环境设置差异。**联调实测** · [预发与生产 overlay 渲染和校验](../../labs/kustomize-overlays/README.md) · [配置更改跟随名字与 Pod 模板](../../labs/kustomize-carrier-config-rollout/README.md)。 |
| [goleak](delivery-tools.md#goleak) | Go 测试中的 goroutine 残留检测与栈定位。**本机实测** · [检查库存 Worker 取消和退出](../../labs/goleak-stock-worker-shutdown/README.md)。 |
| [Hypothesis](delivery-tools.md#hypothesis) | Python 生成测试数据和操作序列，缩短失败用例。**本机实测** · [搭配 unittest 验证发货库存状态](../../labs/hypothesis-stock-state-machine/README.md)。 |
| [Conftest](delivery-tools.md#conftest) | 用 Rego 校验配置清单和跨资源关系。**实测** · [核对 Service 与同命名空间 Pod 标签](../../labs/conftest-service-deployment-selector/README.md)。 |
| [kubeconform](delivery-tools.md#kubeconform) | 以目标 Kubernetes 版本的 Schema 校验清单。**联调实测** · [拦截错误副本字段](../../labs/kustomize-overlays/README.md#验证方法)。 |
| [Harbor](delivery-tools.md#harbor) | 镜像推拉、Digest、机器人账号与扫描 |
| [Syft](delivery-tools.md#syft) | 生成软件物料清单，记录包标识、版本和来源。**本机实测** · [按 npm 锁文件对比发布依赖](../../labs/syft-service-sbom/README.md)。 |
| [Cosign](delivery-tools.md#cosign) | 签名及验证制品、摘要清单与签名包。**本机实测** · [签名并核对发布文件清单](../../labs/cosign-release-manifest/README.md)。 |
| [Argo CD](delivery-tools.md#argo-cd) | Git 同步、资源健康、漂移和自动同步 |

## 全链路灰度路由

| 组件 | 常见用法 |
| --- | --- |
| [Istio](traffic-routing.md#istio) | HTTP Header、版本 subset、权重和默认路由 |
| [Apache Dubbo](traffic-routing.md#apache-dubbo) | Triple RPC、Tag Router、请求标签与 Provider 分组。**联调实测** · [搭配 Java 接口直连运费服务](../../labs/dubbo-triple-shipment-quote/README.md)。 |
| [Envoy](traffic-routing.md#envoy) | HTTP 路由、Cluster 与请求加权。**联调实测** · [稳定版与灰度版的加权流量](../../labs/envoy-shipment-canary/README.md)。 |
| [HAProxy](traffic-routing.md#haproxy) | HTTP 反向代理、规则与 stick table。**联调实测** · [报价接口按认证商户限流](../../labs/haproxy-merchant-rate/README.md) · [库存只读备节点的健康切换](../../labs/haproxy-stock-read-failover/README.md)。 |
| [Traefik](traffic-routing.md#traefik) | HTTP 路由、动态配置和转发中间件。**联调实测** · [发货与退货按路径分流](../../labs/traefik-shipment-route/README.md)。 |
| [Spring Cloud Gateway](traffic-routing.md#spring-cloud-gateway) | 入口 Header 匹配、灰度路由与默认稳定路由。**联调实测** · [转发到灰度和稳定 HTTP 上游](../../labs/spring-cloud-gateway/README.md)。 |
| [NGINX](traffic-routing.md#nginx) | HTTP 反向代理、按路径路由、WebSocket 升级和响应缓冲。**联调实测** · [代理 SSE 订单进度](../../labs/nginx-sse/README.md) · [重载后摘除 WebSocket 后端](../../labs/nginx-netty-websocket/README.md) · [合并公有商品缓存的并发回源](../../labs/nginx-product-cache-lock/README.md)。 |
| [NGINX 读库存回退](traffic-routing.md#给只读库存查询设置有界的备用尝试) | 显式指定 HTTP 503 切换和总次数。**联调实测** · [两上游读库存](../../labs/nginx-stock-read-fallback/README.md)。 |
| [NGINX 重载验收](traffic-routing.md#重载后确认发货规则真正切换) | 检查监听绑定、错误日志及业务版本。**本机实测** · [发货入口配置切换](../../labs/nginx-shipment-reload-confirmation/README.md)。 |
| [NGINX 旧缓存回退](traffic-routing.md#公开介绍可以陈旧库存必须实时) | 按路由隔离公开内容和库存错误。**联调实测** · [上游 503 与恢复](../../labs/nginx-catalog-stale-stock/README.md)。 |
| [NGINX 旧缓存宽限](traffic-routing.md#给公开介绍设置有限的回退宽限) | 对照 503 与上游断开时宽限期内外的响应。**联调实测** · [有限旧缓存](../../labs/nginx-catalog-stale-deadline/README.md)。 |
| [HAProxy 队列与后端超时](traffic-routing.md#区分队列到期与后端等待) | 用源站调用确认代理阶段。**联调实测** · [库存查询超时](../../labs/haproxy-inventory-queue-budget/README.md)。 |
| [OpenSSL 中间证书](traffic-routing.md#实际握手验证中间证书是否发送) | 离线验证和真实握手分开。**实测** · [例程](../../labs/openssl-label-gateway-chain/README.md) · [退役客户端证书吊销](../../labs/openssl-scanner-client-revocation/README.md) · [预警中间证书早于叶子过期](../../labs/openssl-intermediate-expiry-window/README.md)。 |
| [OpenSSL](traffic-routing.md#openssl) | TLS 探测、主机名核对及证书有效期预警。**联调实测** · [核对网关选中的实际证书](../../labs/openssl-sni-hostname-expiry/README.md)。 |
| [Caddy](traffic-routing.md#caddy) | HTTPS 入口、反向代理与主动健康检查。**联调实测** · [搭配 Python 提供本地 HTTPS 商品 API](../../labs/caddy-tls-proxy/README.md) · [通过就绪探针切到备用实例并回切](../../labs/caddy-active-health/README.md) · [静态报表预压缩版本](../../labs/caddy-shipment-precompressed/README.md) · [发货子路径保留或去掉前缀](../../labs/caddy-shipment-path-contract/README.md)。 |

## 服务治理与可观测性

| 组件 | 常见用法 |
| --- | --- |
| [JDK Flight Recorder](observability-tools.md#jdk-flight-recorder) | JVM 事件录制、等待线程、调用栈与时长分析。**本机实测** · [定位发货确认锁竞争](../../labs/jfr-shipment-lock/README.md) · [记录发货导出的业务阶段](../../labs/jfr-shipment-export-phases/README.md) · [诊断 Java 21 虚拟线程固定](../../labs/jfr-virtual-shipment-pinning/README.md)。 |
| [JDK ThreadMXBean](observability-tools.md#jdk-threadmxbean) | 平台线程及同步器的等待环诊断。**本机实测** · [定位 ReentrantLock 相互等待](../../labs/jdk-order-stock-lock-cycle/README.md)。 |
| [HdrHistogram](observability-tools.md#hdrhistogram) | 合并各实例的延迟分布并计算百分位。**本机实测** · [避免平均两个 P95](../../labs/hdrhistogram-replica-percentile/README.md)。 |
| [Linux RLIMIT_NOFILE](observability-tools.md#linux-rlimit_nofile) | 进程文件描述符上限、EMFILE 与排查。**本机实测** · [限制报表分片打开数](../../labs/linux-fd-warehouse-batch-budget/README.md)。 |
| [Dapr](service-tools.md#dapr) | Sidecar API、可插拔状态存储和 ETag 乐观并发。**联调实测** · [带版本保存库存状态](../../labs/dapr-state-etag/README.md)。 |
| [CoreDNS](service-tools.md#coredns) | DNS zone 匹配、条件转发和本地权威解析。**联调实测** · [按发货与退货域转发](../../labs/coredns-conditional-forwarding/README.md)。 |
| [Node.js DNS](service-tools.md#nodejs-dns) | 真实 DNS 查询、正缓存与 TTL 边界。**联调实测** · [切换库存服务地址](../../labs/node-dns-stock-ttl/README.md)。 |
| [Consul](service-tools.md#consul) | 服务注册、HTTP 健康检查和服务发现。**联调实测** · [发现可用的门店查询实例](../../labs/consul-health-discovery/README.md)。 |
| [Nacos](service-tools.md#nacos) | 服务发现、实例元数据、配置监听与配置灰度。**联调实测** · [按服务在线更新每分钟接单上限](../../labs/nacos-order-config/README.md)。 |
| [Sentinel](service-tools.md#sentinel) | 流控、熔断和系统保护。**可运行** · [按商品 ID 限制库存查询](service-tools.md#按商品-id-限制库存查询)。 |
| [Bucket4j](service-tools.md#bucket4j) | Java 令牌桶、独立额度和重新放行时间。**联调实测** · [搭配 Java HTTP 验证门店查价限流](../../labs/bucket4j-http-quota/README.md)。 |
| [etcd 路由条件写](service-tools.md#用-modrevision-挡住迟到的打包路由更新) | 对照键版本重用、修改修订与真实条件写。**联调实测** · [打包路由](../../labs/etcd-packing-route-mod-revision/README.md)。 |
| [etcd](service-tools.md#etcd) | 键值读写、事务、Watch、租约与任务选主。**联调实测** · [租约过期后的接手与写入保护](../../labs/etcd-leader-election/README.md) · [从压缩历史恢复 Worker 列表](../../labs/etcd-watch-compaction/README.md)。 |
| [ZooKeeper](service-tools.md#zookeeper) | znode、会话、版本与 Watch。**联调实测** · [搭配 Curator 监听门店配置](../../labs/curator-zookeeper-cache/README.md)。 |
| [Apache Curator](service-tools.md#apache-curator) | ZooKeeper Java 客户端、会话管理和常用协调组件。**联调实测** · [CuratorCache 单节点快照](../../labs/curator-zookeeper-cache/README.md) · [仓库级互斥与日结去重](../../labs/curator-warehouse-mutex/README.md)。 |
| [Go x/time/rate](service-tools.md#go-rate) | Go 进程内令牌桶、预约时刻和取消归还。**本机实测** · [承运商询价额度预约](../../labs/go-rate-carrier-reservations/README.md)。 |
| [Failsafe](service-tools.md#failsafe) | JVM 重试、超时与策略组合。**本机实测** · [区分整笔询价与单次查询的时间预算](../../labs/failsafe-carrier-time-budget/README.md)。 |
| [Resilience4j](service-tools.md#resilience4j) | Java 调用侧熔断、限流、并发隔离与异步超时。**可运行** · [按异常类型有限重试](service-tools.md#按异常类型有限重试)。**联调实测** · [搭配 Java HttpClient 保护库存查询](../../labs/resilience4j-inventory/README.md) · [按承运商隔离报价请求](../../labs/resilience4j-shipping-bulkheads/README.md) · [用有界线程池处理阻塞报价](../../labs/resilience4j-thread-pool-shipments/README.md)。 |
| [Python asyncio.Queue](service-tools.md#python-asyncioqueue) | 有界队列、任务确认与业务提交。**本机实测** · [队列排空不代表对账成功](../../labs/asyncio-shipment-queue-ack/README.md)。 |
| [Python asyncio.TaskGroup](service-tools.md#python-asynciotaskgroup) | 同一业务批次的协程异常与清理。**本机实测** · [仓库导出整组失败](../../labs/python-taskgroup-warehouse-export/README.md)。 |
| [JDK SubmissionPublisher](service-tools.md#jdk-submissionpublisher) | 区分订阅者独立缓冲、局部丢失和业务确认。**本机实测** · [库存视图广播](../../labs/jdk-submissionpublisher-partial-delivery/README.md)。 |
| [JDK Semaphore](service-tools.md#jdk-semaphore) | 本机资源许可与公平性。**本机实测** · [导出快路径与队列](../../labs/jdk-fair-export-semaphore/README.md)。 |
| [JDK ThreadPoolExecutor](service-tools.md#jdk-threadpoolexecutor) | 有界线程池及拒绝策略。**本机实测** · [订单导出满载与停机拒绝](../../labs/jdk-bounded-order-export/README.md)。 |
| [JDK CompletableFuture](service-tools.md#jdk-completablefuture) | 在途结果共享及调用方等待边界。**本机实测** · [热点报价超时隔离](../../labs/jdk-shared-quote-deadline/README.md)。 |
| [Spring Framework 事务重试](service-tools.md#spring-framework-事务重试) | 指定可重试异常、尝试上限和事务代理次序。**联调实测** · [搭配 JDBC 与 H2 验证每次尝试的事务结果](../../labs/spring-transactional-shipment-retry/README.md)。 |
| [Spring JDBC 事务规则](service-tools.md#spring-jdbc-事务规则) | 指定异常与代理边界上的提交或回滚。**联调实测** · [受检异常与发货两表完整性](../../labs/spring-jdbc-checked-rollback/README.md) · [下单 1205 的返回边界](../../labs/spring-mysql-checkout-lock-return/README.md) · [箱子发布和奖品事务边界](../scenarios/box-gift-transaction-boundary.md)。 |
| [Spring Framework 并发限制](service-tools.md#spring-framework-并发限制) | 在代理方法上限制正在执行的调用数。**联调实测** · [核对拒绝与真实下游请求](../../labs/spring-concurrency-limit/README.md)。 |
| [Toxiproxy](service-tools.md#toxiproxy) | 用 TCP 代理注入延迟等网络异常。**联调实测** · [搭配 Java HttpClient 验证超时和恢复](../../labs/toxiproxy-http-timeout/README.md)。 |
| [WireMock](service-tools.md#wiremock) | 模拟 HTTP 依赖、按状态切换响应、核对实际请求。**联调实测** · [搭配 Java HttpClient 验证运单重试](../../labs/wiremock-shipment-retry/README.md) · [用响应模板返还不同运单的预计时间](../../labs/wiremock-shipment-response-template/README.md)。 |
| [JDK HttpClient 面单下载](service-tools.md#把业务时限覆盖到读完整份面单) | 区分响应头到达与完整内容可用。**联调实测** · [下载与内容校验](../../labs/jdk-http-label-body-budget/README.md)。 |
| [JDK HttpClient](service-tools.md#jdk-httpclient) | HTTP 状态、Retry-After 与重试预算。**联调实测** · [库存只读查询的有限重试](../../labs/jdk-http-retry-after-budget/README.md) · [保留承运商查询版本前缀](../../labs/jdk-uri-shipment-endpoint/README.md) · [同批发货表原件重放](../../labs/jdk-http-shipment-upload-replay/README.md)。 |
| [Awaitility](service-tools.md#awaitility) | 测试中的有界条件轮询与终态提前失败。**本机实测** · [检查异步面单的结果和拒绝原因](../../labs/awaitility-shipment-eventually/README.md)。 |
| [Apache Seata](service-tools.md#apache-seata) | AT、TCC、Saga、XA 与全局事务协调。**联调实测** · [搭配 PostgreSQL 验证订单和库存两库提交与回滚](../../labs/seata-at-jdbc/README.md)。 |
| [Open Policy Agent](service-tools.md#open-policy-agent) | 用 Rego 对请求做策略决策，由应用执行结果。**联调实测** · [搭配 Python 网关按仓库授权查运单](../../labs/opa-shipment-authorization/README.md)。 |
| [SpiceDB](service-tools.md#spicedb) | 关系授权、权限表达式与一致性检查。**联调实测** · [通过团队授权和撤销仓库权限](../../labs/spicedb-warehouse-permissions/README.md)。 |
| [JDK Mac](service-tools.md#jdk-mac) | HMAC 与回调原文校验。**本机实测** · [验证发货回调原始字节](../../labs/jdk-mac-shipment-callback/README.md)。 |
| [JDK StampedLock](service-tools.md#jdk-stampedlock) | 乐观读、读锁回退与多字段快照。**本机实测** · [读取库存可售与预留量](../../labs/jdk-stamped-stock-snapshot/README.md)。 |
| [PyJWT](service-tools.md#pyjwt) | JWT 验签、权限检查和公钥滚动轮换。**本机实测** · [仓库订单查询的新旧公钥](../../labs/pyjwt-warehouse-key-rotation/README.md)。 |
| [Spring Security](service-tools.md#spring-security) | 应用认证、授权与 Spring 方法代理。**本机实测** · [在方法入口核对发货权限和仓库](../../labs/spring-security-warehouse-method/README.md)。 |
| [OpenBao](service-tools.md#openbao) | 短期数据库凭据、租约和权限策略。**联调实测** · [搭配 PostgreSQL 给发货看板签发只读账号](../../labs/openbao-postgres-credentials/README.md)。 |
| [OpenTelemetry 执行器 Context](service-tools.md#将链路上下文传入复用的-java-线程) | 每次提交捕获父链路，任务结束恢复。**本机实测** · [发货线程池](../../labs/otel-executor-shipment-context/README.md)。 |
| [OpenTelemetry](service-tools.md#opentelemetry) | Java Agent、追踪、指标、日志与 OTLP 导出。**联调实测** · [Java HTTP 调用传播 Trace Context](../../labs/otel-java-http-propagation/README.md) · [Collector 搭配 Tempo 转发 trace](../../labs/otel-collector-tempo/README.md) · [保留出错发货的整条链路](../../labs/otel-tail-sampling-errors/README.md) · [将发货指标增量转换为累计值](../../labs/otel-delta-to-cumulative/README.md) · [用 Span Links 关联同一批发货的多个生产 trace](../../labs/otel-shipment-batch-span-links/README.md) · [对账任务退出前刷新已结束 Span](../../labs/otel-shipment-export-flush/README.md)。 |
| [Dropwizard Metrics](service-tools.md#dropwizard-metrics) | Java 应用计数、分布快照和时间窗样本。**本机实测** · [计算最近装箱批次件数分布](../../labs/dropwizard-rolling-packing-metrics/README.md)。 |
| [Micrometer](service-tools.md#micrometer) | 在 Java 中记录计数、耗时和分布。**联调实测** · [搭配 Actuator 与 Prometheus 查看发货耗时](../../labs/micrometer-actuator-timer/README.md) · [限制一个指标的标签值数量](../../labs/micrometer-prometheus-tag-budget/README.md)。 |
| [Prometheus 记录规则](service-tools.md#记录按请求量加权的发货成功率) | 按仓先汇总分子和分母，再计算比例。**本机实测** · [发货成功率](../../labs/prometheus-shipment-success-recording/README.md) · [防止实例消失后比率误升](../../labs/prometheus-shipment-ratio-coverage/README.md) · [失败数一直为零](../scenarios/shipment-success-ratio.md#counter-freeze) · [缩容后显示满分](../scenarios/shipment-success-ratio.md#roster-window)。 |
| [Prometheus](service-tools.md#prometheus) | 抓取指标、PromQL、记录规则和告警。[订单实例消失与恢复](../scenarios/order-service-monitoring.md)。**联调实测** · [抓取应用业务指标并查询耗时桶](../../labs/micrometer-actuator-timer/README.md) · [用 Go Client 导出原生与经典直方图](../../labs/prometheus-go-native-quote-histogram/README.md)。**可运行** · [测试订单服务抓取失败告警](service-tools.md#测试订单服务抓取失败告警)，含 [pending 状态与等待重置验证](../../labs/prometheus-rules/README.md)。 |
| [Prometheus Python Client](observability-tools.md#prometheus-python-client) | 多进程聚合、Counter 与存活 Gauge。**联调实测** · [清理已退出的发货 Worker 指标](../../labs/prometheus-python-multiprocess-workers/README.md)。 · [退出后在途清理](../scenarios/shipment-success-ratio.md#worker-exit) |
| [JDK AtomicLong](observability-tools.md#jdk-atomiclong) | 本机原子计数和区间增量边界。**本机实测** · [避免采样清零丢失发货计数](../../labs/jdk-atomic-warehouse-counts/README.md)。 |
| [VictoriaMetrics](observability-tools.md#victoriametrics) | 时序存储、Prometheus 兼容读写与 MetricsQL。**联调实测** · [按实例处理发货计数器重置再汇总](../../labs/victoriametrics-shipment-counter/README.md)。 |
| [Telegraf](observability-tools.md#telegraf) | 指标采集、StatsD 聚合和 Influx 行协议。**联调实测** · [按仓区汇总发货计数](../../labs/telegraf-statsd-warehouse-counts/README.md)。 |
| [Prometheus Pushgateway](observability-tools.md#prometheus-pushgateway) | 短命批任务推送、分组指标覆盖及下线清理。**实测** · [按仓库暴露对账结果](../../labs/prometheus-pushgateway-warehouse-batch/README.md) · [排班换版后区分旧零与缺报](../scenarios/shipment-reconciliation-freshness.md#schedule-handover)。 |
| [Blackbox Exporter](observability-tools.md#blackbox-exporter) | HTTP 等协议的外部探测与状态诊断。**联调实测** · [搭配 Prometheus 验证就绪、失败与恢复](../../labs/prometheus-blackbox-http/README.md)。 |
| [Alertmanager](observability-tools.md#alertmanager) | 告警路由、分组、抑制、静默与通知。**联调实测** · [搭配 Prometheus 合并订单告警](../../labs/alertmanager-webhook/README.md) · [抑制只应用在有明确同仓标签时](../../labs/alertmanager-warehouse-inhibition/README.md)。 |
| [Grafana](observability-tools.md#grafana) | 数据源、Explore 和仪表盘 |
| [Grafana Tempo](observability-tools.md#grafana-tempo) | OTLP 链路存储、Trace ID 与 TraceQL 查询。**联调实测** · [按 Trace ID 查下单链路](../../labs/otel-collector-tempo/README.md)。 |
