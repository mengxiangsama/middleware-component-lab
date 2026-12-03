# Pulsar Shared 重试主题与死信主题

发货服务收到订单事件后要匹配承运商。承运商接口短暂不可用时，应用可以稍后处理同一条消息。承运商代码一直无法识别时，把事件保留在独立的死信主题中，方便运营人员查订单、修正数据，再决定是否补发。这样发货订阅可以继续处理后续订单。

| 组件 | 在这个场景中的用途 |
| --- | --- |
| Apache Pulsar | 存储发货主主题、重试主题和死信主题的消息，并交付给各自的订阅。 |
| Pulsar Java 客户端 | 给发货消费者配置 `Shared` 订阅和重试上限。处理成功时确认消息，失败时调用 `reconsumeLater`。 |
| 死信消费者 | 用独立订阅读取失败事件。通过消息的原始主题、消息 ID 和订单键定位订单。 |

## 接入步骤

1. 发货生产者把事件写入主主题，使用发货单号作为消息键。
2. 发货消费者使用 `Shared` 订阅，打开 `enableRetry(true)`，通过 `DeadLetterPolicy` 指定重试主题、死信主题和 `maxRedeliverCount(2)`。本例的三个主题在隔离的 broker 上创建。
3. 业务处理成功后调用 `acknowledge`。失败时调用 `reconsumeLater`，客户端把重试次数存入消息属性 `RECONSUMETIMES`。两次重试仍失败时，客户端将消息写入死信主题。示例使用 200 毫秒的重试延迟，便于本地复跑。
4. 在发货生产者开始发消息前，为死信主题创建独立订阅。本例先启动 `shipment-investigators`，再启动发货订阅 `shipment-workers`。接入已有集群时，提前配置好主题权限和死信数据保留策略。

重试主题用消息属性保留重试次数。发货处理有写库或调用承运商等副作用时，应当按发货单号做幂等。修复并重放死信前，先核对订单状态和承运商处理结果。

## 运行与验证

需要 JDK 17 或更高版本和可用的 Docker。从仓库根目录运行以下命令。脚本等待隔离的 Pulsar standalone broker 就绪，执行 Maven 集成测试，并在退出时清理本次容器和临时编译目录。

```sh
sh labs/pulsar-shipment-dead-letter/verify.sh
```

broker 使用官方 5.0.1 镜像及固定摘要，Java 使用官方 `org.apache.pulsar:pulsar-client:4.0.14` 的 v4 API。脚本仅向本机回环地址发布 broker 端口，默认是 `16651`。如有本地端口占用，可用 `PULSAR_LAB_PORT=26651` 覆盖。

验证先发送承运商未知的 `shipment-101`。测试核对它从主主题收到一次，从重试主题收到两次，重试计数依次为 `1`、`2`。死信订阅收到消息后，核对原始主题、原始消息 ID、键和正文。随后发送承运商有效的 `shipment-102`，验证同一个发货订阅从主主题收到这条消息，并收到 broker 的确认回执。

```text
shipment-101 main delivery, carrier=UNKNOWN
shipment-101 retry number=1, carrier=UNKNOWN
shipment-101 retry number=2, carrier=UNKNOWN
shipment-101 dead letter preserved original topic, ID, key and payload
shipment-102 acknowledged from the main topic by shipment-workers
```

## 官方资料

- [Apache Pulsar 5.0.1 发行说明](https://github.com/apache/pulsar/releases/tag/v5.0.1)
- [Pulsar 重试主题](https://pulsar.apache.org/docs/5.0.x/concepts-messaging/#retry-letter-topic)
- [Pulsar 死信主题](https://pulsar.apache.org/docs/5.0.x/concepts-messaging/#dead-letter-topic)
- [Pulsar Java v4 客户端兼容性](https://pulsar.apache.org/docs/client-libraries/java/)
- [Pulsar Docker standalone](https://pulsar.apache.org/docs/5.0.x/getting-started-docker/)
