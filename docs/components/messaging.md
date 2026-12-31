# 消息队列与事件流

本页收录消息队列与事件流组件的典型用法、接入步骤和投递边界。仓库附 RabbitMQ、ActiveMQ Artemis、RocketMQ、Kafka、Core NATS 和 NATS JetStream 的可运行实验。

## CloudEvents

仓库通过 HTTP 把包裹状态发给处理服务时，可以约定 CloudEvents 的事件 ID、来源和类型。structured 模式将事件信封放在 JSON 正文，binary 模式用 `ce-*` 请求头携带元数据。运行 [CloudEvents Go SDK 包裹事件](../../labs/cloudevents-http-parcel/README.md)，核对真实 HTTP 上传输的布局、等价事件及缺失字段返回的状态。[CloudEvents HTTP Binding](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/bindings/http-protocol-binding.md)

## Jackson 3

库存数量必须是整数时，运行 [Jackson 严格数量](../../labs/jackson-stock-quantity-coercion/README.md)，区分默认数字强制转换、业务拒绝及合法的零库存。货号被隐式转成字符串时查[文本货号校验](../scenarios/stock-display-out-of-order.md#text-sku)。同一快照给出两个件数或货号时，先看[库存展示与错误售罄](../scenarios/stock-display-out-of-order.md#stock-json)。

旧新两个 JSON 名称若写入同一运单字段，应先核对精确字符串，再绑定业务对象。运行 [Jackson 3 发货 ID 双写校验](../../labs/jackson-shipment-alias-conflict/README.md)，反转冲突顺序并区分完全相同的重复键。

打包和承运交接消息共用 Topic 时，可以约定同一个 `eventType` 字段，在 Java 中为每个名称登记一个 record。运行 [Jackson 3 发货事件类型](../../labs/jackson-shipment-event-types/README.md)，核对同批消息按类型读取、生产端将事件名写入 JSON，以及未登记或缺失类型被拒绝。[Jackson 类型注解](https://github.com/FasterXML/jackson-annotations/wiki/Jackson-Annotations#type-handling)

## Vert.x Event Bus

发货入口可用 Vert.x 本地 Event Bus 向库存核验的 worker verticle 发送请求，阻塞式库存读取在 worker 线程执行。运行 [Vert.x 发货资格检查](../../labs/vertx-shipment-eligibility/README.md)，核对正常回复、业务拒绝、无效件数和卸载后的 `NO_HANDLERS`。[Vert.x Worker Verticles](https://vertx.io/docs/vertx-core/java/#worker_verticles)

## Spring Integration

多包裹运单会收到交错、重复的扫码消息时，可用 Spring Integration 的 `DirectChannel` 把消息交给 Aggregator。按运单号分组，等收到的不同包裹 ID 覆盖应扫清单再发齐件消息。运行 [Spring Integration 包裹扫描聚合](../../labs/spring-integration-shipment-aggregator/README.md)，核对两个运单独立聚合及重复、迟到或错单时的行为。[Spring Integration Aggregator](https://docs.spring.io/spring-integration/reference/aggregator.html)

## RabbitMQ

- **适用与代价**｜适合按路由键或广播规则分发任务和业务事件。AMQP 0-9-1 的 Exchange 根据 Binding 将消息投到 Queue。独立订阅各用一个队列，多个 worker 共享任务队列。队列类型、绑定和死信路由需要维护。需复制的工作队列可评估 quorum queue。 [队列](https://www.rabbitmq.com/docs/queues) · [Quorum Queue](https://www.rabbitmq.com/docs/quorum-queues)
- **接入用法**｜工作队列用默认 Exchange 将任务发至指定 Queue，多个 worker 消费同一 Queue。广播可为每个订阅声明独立 Queue 并绑定 fanout Exchange。按键分发时可声明 direct 或 topic Exchange，例如把 `shipper` 队列绑定到 `order.paid`。Java 客户端通过 `basicPublish` 发布，使用 `basicConsume` 接收，处理完成后调用 `basicAck`。暂时失败走有限重试，永久失败按死信策略隔离。 [工作队列示例](https://www.rabbitmq.com/tutorials/tutorial-two-java) · [Topic 路由示例](https://www.rabbitmq.com/tutorials/tutorial-five-java)
- **确认与重试**｜Publisher Confirm 反映 Broker 侧接收结果。即使无队列匹配，发布也可能收到 confirm。要求至少匹配一条路由时，应处理 `mandatory` 返回。消费侧在业务提交后手动 ACK，按错误类型设计有限重试和 Dead Letter Exchange。设置 prefetch 限制未确认消息数，并核对所用队列类型的死信投递保证。 [确认机制](https://www.rabbitmq.com/docs/confirms) · [死信交换机](https://www.rabbitmq.com/docs/dlx)
- **顺序与重放**｜队列按 FIFO 入队和出队。多消费者、优先级和重投都会影响实际处理顺序。需要顺序时核对单活消费者和应用内处理并发。普通队列 ACK 后无法作为历史日志重读，需要从历史位点重放时评估 RabbitMQ Streams 及其保留策略。 [队列顺序](https://www.rabbitmq.com/docs/queues#message-ordering) · [Streams](https://www.rabbitmq.com/docs/streams)
- **验证**｜发布到未绑定的路由键应告警。消费者提交后断线使消息重投时，同一事件只产生一次业务写入。让死信目标暂时不可用，检查原消息的去向及恢复结果。

运行 [RabbitMQ + Java 发布确认](../../labs/rabbitmq-publisher-confirms/README.md)。用 `confirmSelect` 开启确认，用 `mandatory=true` 发布并监听返回。分别核对匹配路由时的入队结果，以及未匹配路由时的 ACK、`312 NO_ROUTE` 和原始消息标识。

快慢 Worker 共用工作队列时，可用每消费者的 `basicQos(1)` 限制同时未确认的任务。运行 [RabbitMQ 发货预取实验](../../labs/rabbitmq-worker-prefetch/README.md)，核对慢任务未确认时其他任务仍能被快 Worker 处理，以及随后 ACK 如何推进数量。

订单和发货服务共用 Broker 时，用 vhost 和资源权限分别授权。运行 [RabbitMQ vhost 与 Java 权限实验](../../labs/rabbitmq-shipment-permissions/README.md)，比较允许的交换机发布、队列消费和拒绝的操作。[权限说明](https://www.rabbitmq.com/docs/access-control)

## Apache ActiveMQ Artemis

发布端可以给重发使用同一业务 ID，Artemis 按地址及缓存容量去重。运行 [Artemis 发布去重缓存](../../labs/artemis-shipment-duplicate-cache/README.md)，核对持久重启和逐出后的不同结果。

Artemis 是消息 Broker。生产者发到地址，Broker 按路由类型把消息交给绑定的队列。接入任务队列时，先创建 `ANYCAST` 地址及其队列，然后用 [Jakarta JMS](#jakarta-jms) 客户端连接 Broker 进行事务消费。按源地址设置投递上限、重投间隔和死信地址，确认死信地址已有绑定队列。[地址模型](https://artemis.apache.org/components/artemis/documentation/latest/address-model.html) · [重投与死信](https://artemis.apache.org/components/artemis/documentation/latest/undelivered-messages.html)

运行 [订单消息死信实验](../../labs/artemis-jms-dead-letter/README.md)，在真实 Broker 上核对重投计数、原始消息属性和正常订单提交。

## Jakarta JMS

Jakarta Messaging（JMS）是 Java 消息客户端规范。应用由 Broker 提供的 `ConnectionFactory` 创建上下文，选择队列、发送消息和接收消息。选择 `SESSION_TRANSACTED` 后，客户端通过提交或回滚结束本次消息事务。示例使用 [Apache ActiveMQ Artemis](#apache-activemq-artemis) 按源地址执行重投和死信规则。[Jakarta Messaging 3.1](https://jakarta.ee/specifications/messaging/3.1/)

同一 ANYCAST 队列的 Worker 只处理部分发货属性时，可用 Jakarta Messaging selector。运行 [Apache Artemis 发货属性实验](../../labs/artemis-shipment-selector/README.md)，核对东仓加急 Worker 只消费符合条件的任务，其他消息留给后续消费者。[Artemis 消费者过滤](https://artemis.apache.org/components/artemis/documentation/latest/address-model.html)

### 同队列投递延时提货提醒

提货提醒到期才需要交付时，用 Jakarta JMS `setDeliveryDelay` 设置延迟，再将生产者延迟恢复为零发送即时任务。运行 [Artemis + Jakarta JMS 延时投递](../../labs/artemis-scheduled-shipment-delivery/README.md)，对照 Broker 调度记录、到期前查询和实际接收顺序。[Artemis 调度消息](https://artemis.apache.org/components/artemis/documentation/latest/scheduled-messages.html)

若客户已改约或取走商品，延时消息到达时还要查预约当前版本。[门店提货提醒](../scenarios/pickup-reminder.md)比较单库扫描与延时触发加补扫。见[Artemis 与 H2 联调](../../labs/artemis-scheduled-shipment-delivery/README.md#pickup-inbox)。 若停机跨过提醒时间，见[持久队列重启与补扫后去重](../scenarios/pickup-reminder.md#pickup-restart)。漏发积压时，按[提醒截止时间分批补信](../scenarios/pickup-reminder.md#pickup-backlog)，消息晚到再按预约版本查重。

## Apache RocketMQ

[订单到期延时检查、MySQL 扫描补漏](../scenarios/order-unpaid-timeout.md)：RocketMQ 5.3.4 DELAY Topic 只做唤醒，MySQL 决定是否关单。[真实联调](../../labs/rocketmq-mysql-order-timeout/README.md)核对重复投递、503 回滚后重试与完全缺失消息。

本仓库的 NameServer 和 Broker 使用 [Compose 镜像 `apache/rocketmq:5.5.0`](../../compose.yaml)，Java 客户端使用 [`org.apache.rocketmq:rocketmq-client:5.5.1`](../../pom.xml)，通过 Remoting 连接 NameServer 和 Broker。以下清单以这组版本为准。 [5.5.0 与 5.5.1 发布记录](https://github.com/apache/rocketmq/releases)

| 功能 | 教程状态 | 用法与官方资料 |
| --- | --- | --- |
| 普通消息 | 待补 | 用 `DefaultMQProducer` 发布可独立处理的事件，由消费组订阅。 [普通消息](https://rocketmq.apache.org/docs/featureBehavior/01normalmessage/) |
| 顺序消息 | 已有教程 | Remoting 客户端将同一业务键路由到同一队列，消费端在队列内串行处理。 [订单顺序消息](#订单顺序消息) |
| 延时或定时消息 | 已有教程 | 到期后触发订单支付状态检查。 [订单定时消息](#订单定时消息) |
| 事务消息 | 已有教程 | 半消息、本地事务和回查协调订单落库与消息发布。 [订单事务消息](#订单事务消息) |
| Tag 订阅过滤 | 已有教程 | 按消息 Tag 精确匹配，可订阅一个 Tag、多个 Tag 或全部消息。 [订单事件 Tag 订阅过滤](#订单事件-tag-订阅过滤) |
| SQL92 属性过滤 | 已有教程 | 启用 Broker 属性过滤后按业务属性组合筛选。 [RocketMQ 东仓优先任务实测](../../labs/rocketmq-sql92-warehouse-priority/README.md) · [消息过滤](https://rocketmq.apache.org/docs/featureBehavior/07messagefilter/) |
| SQL92 与 JSON 消息体 | 已有教程 | [消息体与属性对照](../../labs/rocketmq-sql92-body-vs-properties/README.md)验证只有属性参加 Broker SQL 筛选，Canal 风格 body 只是合成数据。 |
| 消费重试与死信 | 待补 | 根据消费方式配置重试次数和间隔，检查重试耗尽后的死信。 [消费重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/) |
| 消费进度与重放 | 待补 | 在仍保留的消息范围内重置消费位点，用独立消费组验证重放。 [消费进度](https://rocketmq.apache.org/docs/featureBehavior/09consumerprogress/) |

### 订单事件 Tag 订阅过滤

**适用场景**　支付、发货和退款事件共用一个订单主题时，财务服务只需接收支付和退款事件。生产端为每条消息设置一个稳定的事件类型 Tag，Broker 按订阅表达式过滤。Tag 适合按单个分类字段精确匹配。需要组合多个业务属性时，可使用 SQL92 属性过滤。

**接入步骤**　从仓库根目录执行。使用 NameServer 和 Broker 5.5.0、Java Remoting 客户端 5.5.1。需 Java 17+、Docker Compose，以及空闲的本地端口 9876、10909、10911 和 10912。选用尚未使用的 Compose 项目名，本例用 `middleware-daily-tags`。

```bash
export ROCKETMQ_TAG_PROJECT=middleware-daily-tags
docker compose -p "$ROCKETMQ_TAG_PROJECT" up -d
docker compose -p "$ROCKETMQ_TAG_PROJECT" ps -a
```

确认 Broker 为 `healthy`，`topic-init` 以状态码 0 退出。创建普通消息主题，使用一个读队列和一个写队列，便于核对位点。重跑时生成新的主题，测试会据此生成新消费组。

```bash
export ROCKETMQ_TAG_TOPIC="order-tag-$(date +%s)"
docker compose -p "$ROCKETMQ_TAG_PROJECT" exec -T broker sh mqadmin updateTopic \
  -n namesrv:9876 -b 127.0.0.1:10911 -t "$ROCKETMQ_TAG_TOPIC" \
  -r 1 -w 1 -a +message.type=NORMAL
```

[实验代码](../../src/test/java/io/github/rocketmqtx/OrderTagFilterLabTest.java)用 `new Message(topic, tag, body)` 设置 Tag 并发送。全量对照组用 `subscribe(topic, "*")`，财务组用 `subscribe(topic, "PAID || REFUNDED")`。单个 Tag 可直接用 `subscribe(topic, "PAID")`。同一消费组内所有实例应使用一致的主题和表达式，需要不同筛选条件的服务使用独立消费组。 [RocketMQ 5.x 消息过滤与订阅一致性](https://rocketmq.apache.org/docs/featureBehavior/07messagefilter/) · [5.5.1 Remoting Tag 示例](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.1/example/src/main/java/org/apache/rocketmq/example/filter/TagFilterConsumer.java) · [5.5.0 updateTopic 参数](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.0/tools/src/main/java/org/apache/rocketmq/tools/command/topic/UpdateTopicSubCommand.java)

**验证方法**　创建主题应返回 `success`。在保留主题变量的终端执行测试，确认运行了 1 项测试且跳过数为 0。

```bash
./mvnw -B -Dmaven.repo.local=target/maven-repository \
  -Drocketmq.log.root=target/rocketmq-logs -Dtest=OrderTagFilterLabTest test
```

预期三条消息均返回 `SEND_OK`。全量组收到 `PAID`、`SHIPPED`、`REFUNDED`，财务组只收到 `PAID` 和 `REFUNDED`。测试对照两个消费回调的 Tag 集合，并在财务组收到两个匹配事件后继续观察 2 秒，检查是否出现额外投递。

2026-11-23 实测环境为 macOS 26.5 arm64、OpenJDK 17.0.16、Maven 3.9.11、Docker Engine 27.3.1 和 Compose 2.30.3。按上方命令使用独立项目 `middleware-daily-tags-87apx3pr`，创建主题 `order-tag-1795405482` 并执行测试。Broker 健康，`topic-init` 以状态码 0 退出，主题创建成功，1 项测试通过且无跳过。三次发送均返回 `SEND_OK`，全量组收到位点 0、1、2 的事件，财务组收到位点 0 的 `PAID` 和位点 2 的 `REFUNDED`，观察窗口内没有额外投递。

完成后用 `docker compose -p "$ROCKETMQ_TAG_PROJECT" down -v` 清理本教程专用项目的容器、网络和数据卷。

### 订单顺序消息

**适用场景**　下游订单状态投影需依次处理同一笔订单的 `CREATED → PAID → SHIPPED`，不同订单可以并行。上游先按业务顺序串行发送，同一订单的上一条收到 `SEND_OK` 后再发下一条。多实例同时发布同一订单时，需要先在上游协调发送顺序。

**接入步骤**　使用上述服务端和 Remoting 客户端版本。从仓库根目录执行，需 Java 17+、Docker Compose，以及可用的本地端口 9876、10909、10911 和 10912。以下命令创建一个新的实验主题，配置两个读队列和两个写队列。

```bash
docker compose -p middleware-daily-fifo up -d
docker compose -p middleware-daily-fifo ps -a
```

确认 Broker 为 `healthy`、`topic-init` 以状态码 0 退出，再创建主题。

```bash
export ROCKETMQ_FIFO_TOPIC="order-fifo-$(date +%s)"
docker compose -p middleware-daily-fifo exec -T broker sh mqadmin updateTopic \
  -n namesrv:9876 -b 127.0.0.1:10911 -t "$ROCKETMQ_FIFO_TOPIC" \
  -r 2 -w 2 -a +message.type=NORMAL
```

创建主题应返回 `success`。 [5.5.0 的 updateTopic 参数](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.0/tools/src/main/java/org/apache/rocketmq/tools/command/topic/UpdateTopicSubCommand.java)

[实验代码](../../src/test/java/io/github/rocketmqtx/OrderFifoLabTest.java)交错发送订单 1001 与 1002 的事件。发送端用 `DefaultMQProducer.send(message, selector, orderId)`，对候选队列排序后按订单号取模。消费组从首个可用位点开始，通过 `DefaultMQPushConsumer` 的 `MessageListenerOrderly` 在回调内顺序处理同一队列的消息，处理完成才返回 `SUCCESS`。主题使用 `NORMAL`，顺序来自生产者选队列和消费者按队列串行处理。 [队列顺序用法](https://rocketmq.apache.org/docs/4.x/producer/03message2/) · [5.5.1 生产者示例](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.1/example/src/main/java/org/apache/rocketmq/example/ordermessage/Producer.java) · [5.5.1 消费者示例](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.1/example/src/main/java/org/apache/rocketmq/example/ordermessage/Consumer.java)

**顺序边界**　同一订单保持在同一队列时，下游按该队列的存储顺序处理。跨队列的日志可交错，扩缩队列或路由变化可能让取模重新映射。生产遇到失败或结果不明时应暂停推进同一订单并核对发送状态。消费端在回调内完成业务写入，避免把同一队列的事件异步并行处理。临时失败可返回 `SUSPEND_CURRENT_QUEUE_A_MOMENT` 让当前队列稍后重试，同队列的其他订单也可能等待。用订单 ID 与事件序号作为幂等键，处理重投。

使用 RocketMQ 5.x gRPC Java SDK `rocketmq-client-java` 时，创建 `message.type=FIFO` 的主题，并在消息上用 `setMessageGroup(orderId)` 声明消息组。该接口的顺序范围是同一消息组。当前 Compose 实验走 Remoting 队列机制。 [5.x 消息组与 FIFO 主题](https://rocketmq.apache.org/docs/featureBehavior/03fifomessage/)

**验证方法**　沿用刚设置的主题环境变量执行。重跑时先创建新主题，确保位点从 0 开始。

```bash
./mvnw -B -Dmaven.repo.local=target/maven-repository \
  -Drocketmq.log.root=target/rocketmq-logs -Dtest=OrderFifoLabTest test
```

预期 6 条发送均返回 `SEND_OK`。测试按订单检查消费回调收到的事件顺序、队列号和位点。订单 1001 在队列 1，订单 1002 在队列 0，每笔都依次收到 `CREATED`、`PAID`、`SHIPPED`，各自的位点为 0、1、2。

2026-11-20 实测环境为 macOS arm64、OpenJDK 17.0.16、Maven 3.9.11、Docker Engine 27.3.1 和 Compose 2.30.3。按上方命令启动服务、创建主题并运行测试，`topic-init` 以状态码 0 退出，6 条发送均成功，1 项测试通过。消费日志中，订单 1001 在队列 1，订单 1002 在队列 0，两笔订单的位点均为 0、1、2，对应创建、支付和发货。

实验完成后可用 `docker compose -p middleware-daily-fifo down -v` 删除本教程专用的 Compose 服务和数据卷。

### 订单定时消息

**适用场景**　订单创建后，在付款截止时间触发一次支付状态检查。消息携带订单 ID，消费者收到后重新读取订单，只有仍待支付且已到期时才执行关单。用带状态条件的原子更新处理支付与关单的竞争，并让重复投递安全地重试。投递时间用于触发检查，消费积压或重试会使实际处理变晚。

**接入步骤**　使用 NameServer 和 Broker 5.5.0 及 Java Remoting 客户端 5.5.1。从仓库根目录执行，需 Java 17+、Docker Compose，以及可用的本地端口 9876、10909、10911 和 10912。客户端和 Broker 的时钟需同步。

```bash
docker compose -p middleware-daily-delay up -d
docker compose -p middleware-daily-delay ps -a
```

确认 Broker 为 `healthy`、`topic-init` 以状态码 0 退出，再创建一个新的 `DELAY` 主题。重跑时重新执行以下命令，使用新的主题和消费组。

```bash
export ROCKETMQ_DELAY_TOPIC="order-delay-$(date +%s)"
docker compose -p middleware-daily-delay exec -T broker sh mqadmin updateTopic \
  -n namesrv:9876 -b 127.0.0.1:10911 -t "$ROCKETMQ_DELAY_TOPIC" \
  -r 1 -w 1 -a +message.type=DELAY
```

[实验代码](../../src/test/java/io/github/rocketmqtx/OrderDelayLabTest.java)用 `DefaultMQProducer` 发送订单 1001 的 `CHECK_PAYMENT_TIMEOUT`，用 `Message#setDeliverTimeMs` 写入 Unix 毫秒时间戳，目标时间取约 10 秒后的整秒。消费者使用 `DefaultMQPushConsumer` 记录实际回调时间。 [定时消息](https://rocketmq.apache.org/docs/featureBehavior/02delaymessage/) · [5.5.1 Remoting Message API](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.1/common/src/main/java/org/apache/rocketmq/common/message/Message.java) · [5.5.0 updateTopic 参数](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.0/tools/src/main/java/org/apache/rocketmq/tools/command/topic/UpdateTopicSubCommand.java)

Broker 5.5.0 默认开启时间轮，粒度为 1 秒，最多可定时到 Broker 当前时间之后 3 天，超过上限会拒绝发送。已过去的时间戳会走即时投递。旧式的 `setDelayTimeLevel(3)` 按 Broker 的延时等级配置指定相对延时，默认是 10 秒。每条消息只选一种方式，Broker 在设置了延时等级时会清除定时时间戳。 [5.5.0 Broker 定时处理](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.0/broker/src/main/java/org/apache/rocketmq/broker/util/HookUtils.java) · [5.5.0 Broker 存储配置](https://raw.githubusercontent.com/apache/rocketmq/refs/tags/rocketmq-all-5.5.0/store/src/main/java/org/apache/rocketmq/store/config/MessageStoreConfig.java) · [延时等级](https://rocketmq.apache.org/docs/4.x/producer/04message3/)

**验证方法**　创建主题应返回 `success`。在设置了主题变量的同一终端运行测试。

```bash
./mvnw -B -Dmaven.repo.local=target/maven-repository \
  -Drocketmq.log.root=target/rocketmq-logs -Dtest=OrderDelayLabTest test
```

预期发送在目标时间之前返回 `SEND_OK`，消费回调在目标时间到达后才收到订单 1001 的检查事件。测试在发送成功后最多等待 45 秒，断言订单 ID、事件内容，以及目标主题的 Broker 存储时间和消费回调时间均已达到计划时间。即使消费组启动偏慢，Broker 存储时间也能检出消息提前写入目标主题的情况。本实验验证消息触发，业务关单由消费应用实现。

2026-11-20 实测环境为 macOS 26.5 arm64、OpenJDK 17.0.16、Maven 3.9.11、Docker Engine 27.3.1 和 Compose 2.30.3。按上方命令启动服务、创建主题并运行测试，`topic-init` 以状态码 0 退出，主题创建成功，1 项测试通过。日志中的时间均为 UTC，发送于 `10:12:17.606721Z` 返回 `SEND_OK`，计划时间为 `10:12:27Z`。Broker 于 `10:12:27.116Z` 写入目标主题，消费者于 `10:12:27.139543Z` 收到订单 1001 的检查事件。

实验完成后可用 `docker compose -p middleware-daily-delay down -v` 删除本教程专用的 Compose 服务和数据卷。

### 订单事务消息

需要在本地订单事务提交后可靠地发布事件时，使用 `TransactionMQProducer.sendMessageInTransaction` 先发半消息，再由事务监听器执行本地事务。结果未知时由 Broker 回查，消费端只看到提交后的消息。回查应读取可跨重启查询的事务结果，消费端仍需独立处理重试和幂等。 [Remoting 事务监听器](https://rocketmq.apache.org/docs/4.x/producer/06message5/) · [事务回查与限制](https://rocketmq.apache.org/docs/featureBehavior/04transactionmessage/)

使用上述版本，按 [仓库事务消息实验](../../README.md#run-locally) 启动 Java 应用和 Compose，分别发送 `COMMIT`、`ROLLBACK`、`UNKNOWN` 请求。用订单 ID 关联 HTTP 查询和日志，核对已提交订单被消费、回滚订单查询返回 404、未知结果经回查确认提交后再消费。

### 扩大同组 Tag 与历史补查

[RocketMQ 原组扩大 Tag 不补旧单](../scenarios/paid-order-reward.md#rocketmq-tag-widen)：原组继续接新事件，保留的旧消息由隔离核账组验证，不改在线位点。

## Apache Kafka

- **适用与代价**｜适合多个独立消费者需要长时间读取同一事件流，或需要处理积压和历史回放的场景。Topic 由多个分区组成，各 Consumer Group 独立保存进度，常规消费组以分区分配并发。分区规划、热点键、重平衡和保留存储需要评估。 [Kafka 设计](https://kafka.apache.org/43/design/design/)
- **接入用法**｜创建带分区和保留配置的 Topic，例如 `orders`。生产端用 `KafkaProducer.send` 发送带键的 `ProducerRecord` 并检查异步返回。常规消费组用 `subscribe` 和 `poll` 拉取，采用手动提交方案时关闭自动提交，在处理持久化后提交下一条待读位点。历史回放可用独立消费组或从指定分区位点读取。 [快速开始](https://kafka.apache.org/quickstart/) · [Producer API](https://kafka.apache.org/43/javadoc/org/apache/kafka/clients/producer/KafkaProducer.html) · [Consumer API](https://kafka.apache.org/43/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html)
- **顺序与重放**｜日志内顺序以分区为边界。用稳定的业务键和分区策略映射同一实体，扩分区时验证映射变化。消费后数据仍受保留策略约束。启用日志压缩（log compaction）的 Topic 可能只保留某个键的较新记录，需检查能否满足全量历史重建。 [分区、消费者进度与日志压缩](https://kafka.apache.org/43/design/design/)
- **确认与重试**｜写入端核对 `acks`、复制与幂等配置。消费写外部库时，在业务提交后推进已连续处理的位点。提交间隙出现崩溃会重复处理。毒消息可由应用或框架按规则转入隔离 Topic，此举可能让后续消息先完成。Kafka 事务可原子提交 Kafka 输出与输入位点，下游以 `read_committed` 读取时可跳过已中止事务。外部写入需另有幂等或原子协调。 [投递语义和事务](https://kafka.apache.org/43/design/design/#message-delivery-semantics)
- **验证**｜消费写库后、提交位点前终止进程，重平衡后检查重复写入。用同一业务键测试扩分区和重试 Topic 对顺序的影响。在保留窗口内以独立消费组重建读模型并对账。

### 发货事件的位点恢复与独立重放

消费者处理发货事件后提交下一条记录的 offset。同组消费者重启时使用已提交的位点继续读取，独立重建消费者用 `assign` 和 `seek` 定点读取。运行 [Kafka Java Client + KRaft 实验](../../labs/kafka-offset-replay/README.md)，核对正常恢复和历史重放的订单号，以及原消费组位点是否变化。

配置化接入文件等外部系统时，参见 [Kafka Connect FileStream](data-pipelines.md#搭配-kafka-传输文件并按位点续跑)，用 Source、Kafka Topic 和 Sink 连通两份发货文件并验证重启续跑。

### Kafka Streams

订单确认与承运商运单从不同 Topic 到达时，可以按订单号将两个 `KStream` 在事件时间窗口内联结。用 grace 允许一段晚到时间，在 `TopologyTestDriver` 中推进其他记录的事件时间，核对相同运单的关联输出和已有状态是否还在。运行 [Kafka Streams 运单关联](../../labs/kafka-streams-shipment-join/README.md)。[Kafka Streams 测试](https://kafka.apache.org/44/streams/developer-guide/testing/) · [JoinWindows](https://kafka.apache.org/44/javadoc/org/apache/kafka/streams/kstream/JoinWindows.html)

### 搭配 Spring Kafka 把失败记录转入死信主题

有限次重试后，Spring Kafka `DefaultErrorHandler` 使用 `DeadLetterPublishingRecoverer` 记录原主题、分区和位点，并将失败记录送进死信主题。运行 [Spring Kafka 发货死信实验](../../labs/spring-kafka-shipment-dlt/README.md)，核对实际的监听次数、死信内容、同分区后续记录和重启后的提交位点。

### 共享消费组逐条确认

彼此独立的发货任务可以用 `KafkaShareConsumer` 配合 Share Group。多个成员从同一分区领取不同记录，并各自提交 `ACCEPT`。处理暂时失败时用 `RELEASE` 让该记录重新可领取。运行 [Kafka Share Group + Java](../../labs/kafka-share-group/README.md)，核对 B 在 A 占用 offset 0 时仍可处理 offset 1，以及 offset 0 释放后的第二次投递。[Kafka 4.4 Java API](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaShareConsumer.html)

### 事务未结束时的分区可见性

打开的事务会挡住 `read_committed` 对同分区后续事件的交付，其他分区可继续。运行 [Kafka 最后稳定偏移量](../../labs/kafka-open-transaction-visibility/README.md)，比较高水位、稳定偏移及中止后交付的真实事件。

### Kafka 事务提交和中止后的消费可见性

生产者可对 Kafka 消息开启事务并选择提交或中止。发货消费者使用 `read_committed` 时，已中止事务的数据不会交付给应用。运行 [Kafka + Java 事务可见性](../../labs/kafka-shipment-transaction-visibility/README.md)，让两种隔离级别都读到同一分区末尾，比较业务消息键和所处位点。[Kafka 消费者隔离级别](https://kafka.apache.org/44/configuration/consumer-configs/#isolation.level)

### 暂停单个异常分区

一个仓处理失败时暂停该分区，继续轮询其他分区；只有连续完成后的位点才可提交。运行 [Kafka 发货分区暂停](../../labs/kafka-warehouse-partition-pause/README.md)，核对真实 Broker 中跨分区进度与恢复。

**Spring Kafka 混合批次**：运行 [同一 poll 内的分区进度和所有权接续](../../labs/spring-kafka-mixed-poll-failure/README.md)，验证东仓已拉取未应用的记录按旧位点重读，健康西仓无需回放。


## Apache Pulsar

- **适用与代价**｜适合同时需要多租户、多个独立订阅及按订阅分摊工作。以 Tenant 和 Namespace 组织 Topic 与策略，Subscription 记录独立消费进度。Broker 与 BookKeeper 分开扩容，部署和故障定位涉及更多组件。 [架构](https://pulsar.apache.org/docs/concepts-architecture-overview/) · [消息与订阅](https://pulsar.apache.org/docs/concepts-messaging/)
- **接入用法**｜以常规持久 Topic 和 v4 Java API 为例，指定 `persistent://tenant/namespace/orders` 和 Schema 创建 producer，设置消息键并 `send`。使用 `subscriptionName` 和订阅类型创建 consumer，`receive` 后成功调用 `acknowledge`，可重试失败调用 `negativeAcknowledge` 或按策略延迟重投。只读历史可使用 `Reader` 指定起始 Message ID，读取范围取决于实际保留数据。 [Java 客户端示例](https://pulsar.apache.org/docs/client-libraries/java-use/) · [Java API 选型](https://pulsar.apache.org/docs/client-libraries/java/)
- **顺序与确认**｜Shared 分散任务，Key_Shared 将相同键的消息路由给相应消费者。选用 Key_Shared 时关闭普通批处理或使用按键批处理，Shared 和 Key_Shared 采用单条确认。按订阅类型核对 nack、ACK 超时、重投和死信支持。失败重投可能改变处理顺序。 [订阅与重投](https://pulsar.apache.org/docs/concepts-messaging/)
- **保留与事务**｜要重放已确认数据，应配置保留并验证订阅位点能否回退到需要的历史。未确认消息的过期配置与已确认消息的保留策略分别管理。Pulsar 事务可协调自身的写入和确认，调用外部系统时需设计应用级恢复。 [保留与过期](https://pulsar.apache.org/docs/concepts-messaging/#message-retention-and-expiry) · [事务](https://pulsar.apache.org/docs/txn-why/)
- **验证**｜以同一业务键验证 consumer 增减、批处理及 nack 后的处理结果。确认过期消息如何影响订阅积压，以及延迟发现故障后是否还有足够历史恢复。

### 搭配 Java 按订单键分发发货事件

生产者用订单号设置消息键。两个 Java 消费者打开同一个 `Key_Shared` 订阅，在本例分别声明不重叠的哈希范围，消费后逐条确认。运行 [Pulsar Key_Shared 发货实验](../../labs/pulsar-key-shared/README.md)，核对每个订单的创建、支付和发货是否由同一个消费者按序收到。[Pulsar 4.0 Key_Shared 说明](https://pulsar.apache.org/docs/4.0.x/concepts-messaging/#key_shared)

消费者数量需要随故障或扩缩容变化时，可以用 `AUTO_SPLIT` 让 Broker 管理键的分配。运行 [消费者掉线接手](../../labs/pulsar-key-shared/README.md#auto_split-消费者接手)，核对 A 未确认就退出时 B 收到同一 Message ID，以及其确认后的同键下一条消息。处理写入时按业务事件 ID 去重。

### Shared 订阅的重试与死信

发货服务用 `Shared` 订阅分摊消费任务时，可以配合 `enableRetry(true)`、`DeadLetterPolicy` 和 `reconsumeLater`，让客户端把重试次数保存在重试消息里。运行 [Pulsar + Java 发货死信实验](../../labs/pulsar-shipment-dead-letter/README.md)，核对重试计数、原始消息元数据和后续正常事件的确认。[Pulsar 重试主题](https://pulsar.apache.org/docs/5.0.x/concepts-messaging/#retry-letter-topic)

## NSQ

承运商暂时失败时，发货消费者可用 `REQ` 将事件放回 nsqd 并设置延迟，用 `FIN` 确认已处理事件。运行 [NSQ + Go 延迟发货重投](../../labs/nsq-shipment-requeue/README.md)，核对延迟队列里有失败单的同时另一单先完成，以及原单重投后队列清空。[NSQ REQ 协议](https://nsq.io/clients/tcp_protocol_spec.html#req)

## ZeroMQ

仓库多个在线屏幕需要接收各自的即时通知时，可使用 JeroMQ 的 `XPUB` 和 `SUB`。发布端读取订阅帧，收到约定的两个前缀后先发主题帧再发业务数据。运行 [ZeroMQ 仓库订阅](../../labs/zeromq-warehouse-subscription/README.md)，用实际 TCP 核对两个前缀分别收到的内容。[ZeroMQ 发布订阅](https://rfc.zeromq.org/spec/29/)

## Core NATS

Core NATS 在在线客户端之间按 subject 路由消息。请求应答包含一个应答地址，处理方可以将结果发到该地址。同一队列组让多个在线实例分担请求。调用端设定等待预算，并根据 `ErrNoResponders` 或 `ErrTimeout` 记录不同的故障信号。[请求应答](https://docs.nats.io/learn/core-nats/request-reply/) · [队列组](https://docs.nats.io/learn/core-nats/queue-groups/)

运行 [Core NATS + Go 库存查询](../../labs/nats-core-request-reply/README.md)，核对队列组实际投递、退出订阅后的接手、无订阅和有订阅但无应答。需要保存消息、在恢复后继续消费时，可使用 [NATS JetStream](#nats-jetstream)。查到零、缺货号或旧应答迟到时，见[商品页库存判断](../scenarios/inventory-read-availability.md#stock-reply)。

### 用 NKeys 验证库存 Worker 的连接身份

将用户 NKey 公钥加入 NATS Broker 配置，Go Worker 连接时通过 SDK 签署质询。运行 [NATS NKeys + Go](../../labs/nats-nkey-stock-auth/README.md)，核对库存消息发布、无凭据和密钥不匹配时的连接结果。 [NATS NKey 认证](https://docs.nats.io/learn/security/authentication-basics#other-ways-a-user-entry-can-authenticate)

### 下线前排空 Java 订阅回调

给 Dispatcher 下线留出排空时间；若回调把业务交给执行器，还需另等应用任务。运行 [Core NATS 排空](../../labs/nats-dispatcher-drain/README.md)，对照直接关闭、同步回调和异步交接。

## NATS JetStream

查单回执已经入流却拿不到 PubAck 时，见[按发布前保存的条件补绑](../scenarios/carrier-create-unknown.md#lost-puback)。本次发布只允许写在指定末序号之后的第一位，另一票抢先时不能按流尾猜测归属。 可同名重建时，另查[带流代号的查单回执恢复](../scenarios/carrier-create-unknown.md#stream-generation)，不能把重复的序号当作原流证据。 消费端采用不同物理流名时，见[按原流入箱并确认](../scenarios/carrier-create-unknown.md#qualified-intake)。

[快递复查回执存好后尚未发送就退出](../scenarios/carrier-create-unknown.md#saved-before-send)，用 SQLite 固定原文、编号与预期位置，JetStream 条件发布后核实原位，见[双进程恢复和超时证据](../../labs/python-carrier-create-unknown/README.md#saved-before-send)。

[运单复查回执首次收件前中断](../scenarios/carrier-create-unknown.md#receipt-redelivery)可用持久消费者重投已发布的回执。[JetStream 与 SQLite 联调](../../labs/python-carrier-create-unknown/README.md#receipt-redelivery)验证先保存收件和关联，再逐条确认。同一引用的运单冲突仍要核查。若正文指向别票，见[保留错票原文后让后续回执继续](../scenarios/carrier-create-unknown.md#wrong-ticket)。

若甲票缺主单且占住唯一待确认名额，见[带代号的 JetStream 回执隔离](../scenarios/carrier-create-unknown.md#malformed-receipt)。确认消息后仍需查甲票，乙票可独立收件。

[装箱增量收到两份件数](../scenarios/shipment-outbox-event.md#delta-review)时，JetStream 待确认数为零仍可能有争议。先查收件与核定记录，再推进累计。

[发货 Outbox 与消费 Inbox](../scenarios/shipment-outbox-event.md)：MySQL 短租约发送与事务判重，核对 PubAck 未更新时重发及 Broker 去重窗口外的消息。见 [联调示例](../../labs/nats-mysql-shipment-outbox/README.md)。 另见[两个必达下游分别入账后归档](../scenarios/shipment-outbox-event.md#retire-all-projections)。 计费分库见[按原回执补登记](../scenarios/shipment-outbox-event.md#retire-split-billing)。 [改址后的提醒](../scenarios/shipment-address-snapshot.md#destination-jetstream-wakeup)只带发货号和版本，由 MySQL 核对当前地址。

[发货待发事件按票退避](../scenarios/shipment-outbox-event.md#publisher-retry-schedule)：某仓主题无流时，只推迟这一票；其他仓继续投递，修好后以原事件号补发。

[发布后被保留上限淘汰](../scenarios/shipment-outbox-event.md#receipt-retirement)时，从保留的 SQL 正文补发，核对业务 Inbox 才归档。

[关单告警处理器离线](../scenarios/order-unpaid-timeout.md#advisory-store)时，预建文件流留存耗尽事件。确认仍是原流才能按序号查证。需要保留处理进度时，[在 MySQL 写工单后再确认](../scenarios/order-unpaid-timeout.md#incident-ticket)。同号异文阻塞消费时可选[保留冲突原文后继续投递](../scenarios/order-unpaid-timeout.md#ticket-conflict)。[缺少事件 ID 或正文损坏](../scenarios/order-unpaid-timeout.md#unidentified-alert)时，流名不复用可按归档位置留证，见[重投与积压恢复实测](../../labs/nats-mysql-order-timeout/README.md#unidentified-alert)。[原消息缺失与独立补扫实测](../../labs/nats-mysql-order-timeout/README.md#advisory-store)。

[告警归档同名重建](../scenarios/order-unpaid-timeout.md#archive-generation)时，复用消费者名可能让旧确认跳过新消息。见[按代绑定及迟到确认对照](../../labs/nats-mysql-order-timeout/README.md#archive-generation)。

[到期唤醒 + 独立补扫](../scenarios/order-unpaid-timeout.md)：JetStream 单次排程负责发唤醒，MySQL 事务决定是否关单。见 [真实 Broker + MySQL 联调](../../labs/nats-mysql-order-timeout/README.md)。[关单提醒目标与正文不符](../scenarios/order-unpaid-timeout.md#wakeup-identity)时，拒绝这条提醒，由订单表独立补扫。

[下架补投与库存显示](../../labs/mysql-redis-stock-view/README.md#jetstream-delist-recovery)：单 Broker 停机时保留 MySQL 待发，恢复后发布下架；Redis 按业务版本挡重投与旧事件。

长任务发 in_progress 延长等待，提交结果后才做最终 ACK。[实测：等待重投和续期](../../labs/nats-jetstream-ack-progress-export/README.md)。

在线库存查询可用 [Core NATS 的请求应答](#core-nats)。需要保存订单事件或跟踪消费进度时，可用 JetStream 的 Stream 和 Consumer。

- **适用与代价**｜适合已有 NATS Subject 路由、还需要持久化消息和按需重放的服务。Stream 接收匹配 Subject 的消息，具有状态的 Consumer 保存消费进度。不同业务使用各自的 Consumer，处理相同任务的一组 worker 可共享 durable pull consumer。需要给 Stream 设置保留、存储与复制边界。 [JetStream 概念](https://docs.nats.io/concepts/jetstream) · [Pull Consumer](https://docs.nats.io/learn/jetstream/pull-consumers)
- **接入用法**｜启用 JetStream，创建匹配 `orders.*` 的 Stream，用 JetStream 客户端向 `orders.paid` 发布并检查 PubAck。创建持久 pull consumer，按需拉取，成功显式 ACK，短暂失败可 NAK 并延迟重投。回放时创建有指定起点的 consumer，并确认保留策略仍包含所需记录。 [第一个 Stream](https://docs.nats.io/learn/jetstream/your-first-stream) · [Pull Consumer](https://docs.nats.io/learn/jetstream/pull-consumers)
- **确认与重投**｜PubAck 表示服务端已把消息存入 Stream，持久化程度由 Stream 存储与复制设置决定。用 `AckWait` 和最大投递次数管理投递预算，到达上限后可根据 advisory 追踪失败记录。发布去重取决于消息 ID 和窗口，消费业务副作用另行验证。 [发布](https://docs.nats.io/learn/jetstream/publishing) · [确认与重投](https://docs.nats.io/learn/jetstream/acknowledgment)
- **顺序与重放**｜Stream 序列可用于顺序读取，多个 worker 并行完成和超时重投会改变业务处理顺序。按保留策略确定可回放范围。Limits 受时间、消息数和大小等上限约束，WorkQueue 在确认后删除已处理消息。 [顺序读取](https://docs.nats.io/learn/jetstream/ordered-consumer) · [保留策略](https://docs.nats.io/learn/jetstream/retention-policies)
- **验证**｜模拟 worker 卡顿超过 ACK 时限及迟到 ACK，检查重复执行与停机后的进度恢复。让固定错误的消息达到投递上限，确认能追踪并修复。用实际保留配置验证可重放窗口。

### 共享拉取消费者按条业务确认

多个 Worker 可以乱序完成业务，同一个 pull consumer 不应让后到确认顺带确认没完成的更早消息。运行 [逐条发货确认](../../labs/nats-jetstream-pull-ack-scope/README.md) 对照消费者 pending、重投和业务件数。

### 搭配 Go 验证发货发布去重窗口

发货事件在写入 Stream 后丢失确认时，发布者可沿用原 `Nats-Msg-Id` 重试。运行 [NATS JetStream 发布去重实验](../../labs/nats-jetstream-publish-dedup/README.md)，核对去重期间返回原序号和内容，以及窗口过后服务端接受新的记录。需要防止消费副作用重复时，再在业务存储中保存稳定事件 ID。 商品下架则可用[MySQL、JetStream 与 Redis 联调](../../labs/mysql-redis-stock-view/README.md#jetstream-lost-puback)核对发布确认未到、窗口外复投和按库存业务版本判旧。若重复确认可能指向另一份正文，先[核对下架原文，再标记已发](../scenarios/stock-display-out-of-order.md#stock-publish-tcp)。[JetStream 去重](https://docs.nats.io/using-nats/developer/develop_jetstream/model_deep_dive#message-deduplication) [同流不同主题共用运单号会漏撤销](../scenarios/shipment-outbox-event.md#subject-collision)。

### 搭配 SQLite 防止重投导致积分重复入账

单号还未登记时可[先隔离再确认](../scenarios/shipment-scan-admission.md#callback-handoff)。运单快照写库失败或提交后漏确认，见[JetStream 重投与 SQLite 版本复核](../scenarios/shipment-scan-admission.md#callback-redelivery)。

订单支付事件可能在积分事务已提交、ACK 未发出时被重投。[原联调实验](../../labs/nats-jetstream-sqlite/README.md)按事件号去重。生产者重发换号时，改用[按订单入账](../scenarios/paid-order-reward.md)，在 SQLite 同一事务核对原奖励，写余额或保留冲突记录，提交后再确认。若一条消息写了两个会员号，先[隔离坏消息并按原流序号恢复](../scenarios/paid-order-reward.md#reward-quarantine)。[更正发布实测](../../labs/nats-jetstream-sqlite/README.md#reward-quarantine)区分发布去重号和业务事件号。错过投递上限通知时，可用[已确认的发布范围核查积分账本](../scenarios/paid-order-reward.md#reward-audit)，区分已有流水、换号未绑定和快照中未见入账。确认状态须另查。若[流与账本全匹配仍有人没收到](../scenarios/paid-order-reward.md#reward-manifest)，对照[独立应奖清单与发布号冲突实测](../../labs/nats-jetstream-sqlite/README.md#reward-manifest)。

[积分消息过期后查漏](../scenarios/paid-order-reward.md#reward-archive)要在淘汰前封存原文。用[独立回执复查](../../labs/nats-jetstream-sqlite/README.md#reward-archive)，区分本批没看到和发过但尚未入账。 确认重复发布是否指向上批，查[逐条批号与积分混批](../scenarios/paid-order-reward.md#reward-batch)。不同批次穿插时查[交错核账](../scenarios/paid-order-reward.md#interleaved)。同号的发布确认可能返回旧序号，查[逐笔回执与正文核对](../scenarios/paid-order-reward.md#publication-receipt)。

### 搭配 Go 条件更新批次进度

多个 Worker 维护同一个批次计数时，用 JetStream KV 保存数值和 revision。Go 客户端读出旧值和 revision，计算新值后调用 `Update`。遇到确定的版本冲突时重新读取、重新计算并在限定次数内重试。[运行双连接联调实验](../../labs/nats-kv-cas/README.md) · [固定小批次：用同一 KV 记录分片回执和累计行数](../../labs/nats-kv-cas/README.md#receipted-progress) · [NATS KV 语义](https://docs.nats.io/nats-concepts/jetstream/key-value-store)

## Eclipse Mosquitto

Mosquitto 提供 MQTT 发布订阅。设备端通过 Paho 用固定 Client ID 建立持久会话并订阅设备主题。客户端短时离线期间，Broker 可为该会话排队匹配的 QoS 1 消息。设备重连时检查 `session_present` 决定是否重新订阅。[Mosquitto 配置手册](https://mosquitto.org/man/mosquitto-conf-5.html) · [Paho 客户端](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)

运行 [Mosquitto + Paho MQTT 离线指令](../../labs/mosquitto-offline-qos1/README.md)，核对离线发布、重新连接和清理会话三步。

多台扫码枪同时重连看[分批轮询与超时退避](../scenarios/terminal-disconnect-status.md#fleet)。终端已上线却停止应答时，查[周期探活与维护优先](../scenarios/terminal-disconnect-status.md#periodic)。终端意外掉线时，可在连接前配置 MQTT 遗嘱。Mosquitto 按连接关闭原因决定是否发布状态消息。运行 [Mosquitto + Paho MQTT 5 遗嘱](../../labs/mosquitto-warehouse-last-will/README.md)，用实际监控订阅区分异常断开和正常 `DISCONNECT`。[MQTT 5.0 规范](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html) · [终端离线后新监控仍显示在线](../scenarios/terminal-disconnect-status.md) 新旧连接交接时看[按代次隔离遗嘱](../scenarios/terminal-disconnect-status.md#overlap)。 同号重连见[短断告警和会话恢复](../scenarios/terminal-disconnect-status.md#resume)。服务重启后核对[历史在线与当前探活](../scenarios/terminal-disconnect-status.md#restart)。延迟未到已报警时核对[会话是否先到期](../scenarios/terminal-disconnect-status.md#early-expiry)。

### 用保留消息提供当前仓库状态

新订阅者只需要当前库位时，可用 retained 快照并约定失效时间。运行 [Mosquitto MQTT 5 仓库最新状态](../../labs/mosquitto-warehouse-retained-state/README.md)，用真实订阅核对覆盖、清空和过期。

### 用共享订阅给索引 Worker 分工

索引 Worker 共用共享订阅组，监控保留普通订阅。[共享发货事件](../../labs/mosquitto-shared-shipment-indexers/README.md)对照两种接收与成员退出后的真实 MQTT 投递。

[Redis Stream 多消费组确认和清理](../scenarios/shipment-outbox-event.md#redis-all-groups-ack)：仓库确认后计费仍能消费，按组落库才确认。

[RocketMQ 新组和既有组的消费起点](../scenarios/paid-order-reward.md#rocketmq-first-offset)：LAST 不能保证不读历史，FIRST 不等于重置已提交的位点。
