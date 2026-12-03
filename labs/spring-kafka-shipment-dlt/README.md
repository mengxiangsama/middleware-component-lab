# Spring Kafka + Kafka 隔离无法处理的发货事件

## 在项目中解决什么问题

发货事件按 Kafka 分区送到发货服务。遇到错误承运商编码时，消费者可以有限次重试，随后把仍失败的事件送到单独的死信主题（DLT）。同一分区后面的正常订单可以继续处理，排查人员也能按原主题、分区和位点找到失败记录。[Spring Kafka 异常处理](https://docs.spring.io/spring-kafka/reference/kafka/annotation-error-handling.html)

## 两个组件怎么一起用

1. 在 Kafka 建立 `shipment-events` 和 `shipment-events.DLT`。本例让两个主题各有一个分区。在 `DeadLetterPublishingRecoverer` 中显式选择 DLT 的同号分区，部署时要按主主题的分区数准备死信主题。[Spring Kafka 死信发布](https://docs.spring.io/spring-kafka/reference/kafka/annotation-error-handling.html#dead-letters)
2. 项目引入 Maven 依赖 `org.springframework.kafka:spring-kafka`，本例使用 4.2.0。配置按记录确认的单记录监听器，把 `DefaultErrorHandler` 安装到容器，传入 `new FixedBackOff(100L, 2L)`。可重试异常的首次执行失败后，再间隔 100 毫秒重试两次。次数耗尽后，`DeadLetterPublishingRecoverer` 用 `KafkaTemplate` 发布原消息，并写入原主题、分区、位点和异常信息等标头。设置 `setFailIfSendResultIsError(true)` 让发布失败时恢复流程抛出异常。[监听容器错误处理](https://docs.spring.io/spring-kafka/reference/kafka/annotation-error-handling.html)
3. 排查时用 DLT 标头定位原事件，结合异常信息修正数据或程序，然后按订单事件 ID 做幂等处理再回放。阻塞重试占用对应消费线程，重试时长要与消息延迟要求配合。[Kafka 消费者配置](https://kafka.apache.org/44/configuration/consumer-configs/)

[测试代码](src/test/java/io/github/middlewarelab/kafkadlt/ShipmentDeadLetterTest.java)把两份事件先后写进同一分区。监听器看到 `carrier=UNKNOWN` 就抛出异常，看到 `carrier=STANDARD` 则记录已处理结果。测试从 broker 查询消费组已提交的下一位点，关闭第一个监听容器，再启动同一消费组的新容器验证续读。最后从 DLT 读回实际发布的记录。[Kafka 位点提交](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html)

## 怎么运行和验证

准备 Java 17、Python 3 和 Docker。脚本使用仓库自带的 Maven Wrapper，在临时回环端口启动按摘要固定的 Apache Kafka 4.4.0。脚本结束时关闭临时 Kafka 容器并清理 Maven 测试输出。[Kafka 快速开始](https://kafka.apache.org/44/getting-started/quickstart/) · [Apache Kafka 镜像](https://hub.docker.com/r/apache/kafka)

```sh
python3 -B -u labs/spring-kafka-shipment-dlt/verify.py
```

2026-12-03 实测通过。环境为 macOS 26.5 ARM64、Java 17.0.16、Python 3.13.7、Maven 3.9.11、Docker Engine 27.3.1、Spring Kafka 4.2.0 和 Apache Kafka 4.4.0。

| 验证步骤 | 实测结果 |
| --- | --- |
| 消费同一分区位点 0 的订单 `shipment-101` | 监听器执行三次，均报告不支持的承运服务。 |
| 从 `shipment-events.DLT` 读取实际消息 | 只有一条记录，键为 `shipment-101`，值为 `carrier=UNKNOWN`，原主题是 `shipment-events`，原分区与位点都是 `0`。 |
| 消费同一分区位点 1 的订单 `shipment-102` | 监听器成功处理该记录，值是 `carrier=STANDARD`。 |
| 查询提交位点，关闭并重建同一消费组的消费者 | Kafka 记录 `shipping-worker` 的下一位点为 `2`。新容器只收到位点 `2` 的 `shipment-103`。 |

在本例的确认模式下，写入死信和提交源位点是分开的动作。进程在两步之间退出时，源事件可能再次投递。处理死信或回放时，可用原主题、分区、位点作为去重依据。[Kafka 投递语义](https://kafka.apache.org/44/design/design/#message-delivery-semantics)

[Spring Kafka 4.2.0](https://github.com/spring-projects/spring-kafka/releases/tag/v4.2.0) · [Apache Kafka 4.4.0](https://github.com/apache/kafka/releases/tag/4.4.0)
