# Kafka Streams 按事件时间关联订单和运单

## 在项目中解决什么问题

订单服务确认订单后，仓库服务可能几分钟后才拿到运单号。Kafka 保存两边各自发布的事件，Kafka Streams 按订单号关联两条消息，并把包含订单状态和运单号的结果写回 Kafka。运营看板或履约对账服务可以消费结果主题。

仓库事件可能因积压或重试晚到。这里的业务规则是运单创建时间介于订单确认时刻和确认后 5 分钟之间，另外给在窗口内发生的运单事件留 2 分钟宽限。窗口按事件时间计算，与程序实际等待的时长无关。[Kafka Streams 时间语义](https://kafka.apache.org/44/streams/core-concepts/)、[JoinWindows](https://kafka.apache.org/44/javadoc/org/apache/kafka/streams/kstream/JoinWindows.html)

## 怎么接入

1. 在 Java 服务中引入 [POM](pom.xml) 里的 `org.apache.kafka:kafka-streams:4.4.0`。订单服务写入 `orders-confirmed`，仓库服务写入 `shipments-booked`。两个主题都以 `orderId` 为 key，并使用相同的分区数和分区策略，使相同订单号进入同一个 Streams task。消息时间戳应来自业务事件发生时间。若业务时间在消息内容里，可以配置 `TimestampExtractor`。[输入分区要求](https://kafka.apache.org/44/streams/developer-guide/dsl-api/#join-co-partitioning-requirements)、[TimestampExtractor](https://kafka.apache.org/44/javadoc/org/apache/kafka/streams/processor/TimestampExtractor.html)
2. 用 [ShipmentEventJoin](src/main/java/io/github/middlewarelab/kstreams/ShipmentEventJoin.java) 建立拓扑。它用 `KStream.join` 做内连接，`JoinWindows.ofTimeDifferenceAndGrace(5 分钟, 2 分钟).before(Duration.ZERO)` 定义订单之前可匹配 0 分钟、之后可匹配 5 分钟。Kafka Streams 的窗口状态保存待匹配事件。本例指定内存窗口存储，存储保留期由窗口宽度和宽限期共同确定。[KStream.join](https://kafka.apache.org/44/javadoc/org/apache/kafka/streams/kstream/KStream.html)、[窗口存储配置](https://kafka.apache.org/44/javadoc/org/apache/kafka/streams/state/BuiltInDslStoreSuppliers.InMemoryDslStoreSuppliers.html)
3. 部署时给 `KafkaStreams` 配置 Broker 地址和应用 ID，构造实例时传入 `ShipmentEventJoin.build()` 返回的拓扑，启动后它会把匹配结果写入 `shipment-reconciliation`。消费端从该主题读取结果。示例用字符串展示字段，接入实际项目时可用对应的消息结构和 Serde。[运行 Kafka Streams 应用](https://kafka.apache.org/44/streams/developer-guide/running-app/)

## 怎么运行和验证

准备 JDK 17。首次运行需要 Maven 下载依赖。从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/kafka-streams-shipment-join/pom.xml clean test
```

[JUnit 测试](src/test/java/io/github/middlewarelab/kstreams/ShipmentEventJoinTest.java)用 Kafka 官方 `TopologyTestDriver` 在进程内运行同一个拓扑、查询实际窗口存储并检查输出。每轮先输入 10:00 确认的 `order-101`，再输入另一笔订单推进同一订单输入流的事件时间，最后输入事件时间仍为 10:04 的 `order-101` 运单。时间在测试中固定，以北京时间展示。[TopologyTestDriver](https://kafka.apache.org/44/streams/developer-guide/testing/)

| 先到的另一笔订单 | 后到的运单 | 核对结果 |
| --- | --- | --- |
| 10:06 确认 | 10:04 创建 | 窗口状态仍有 `order-101`，输出 1 条 `order-101 → confirmed\|tracking-101`，结果时间为 10:04 |
| 10:08 确认 | 10:04 创建 | 原订单窗口状态已过期，对账主题输出 0 条 |

用 Apache Kafka Streams 4.4.0 和 OpenJDK 17.0.16 实测通过。测试覆盖单分区输入、两种乱序及窗口状态，没有启动 Kafka Broker，无需等待真实时间。[Apache Kafka 4.4.0 发布说明](https://kafka.apache.org/blog/2026/10/22/apache-kafka-4.4.0-release-announcement/)、[JDK 支持](https://kafka.apache.org/44/operations/java-version/)
