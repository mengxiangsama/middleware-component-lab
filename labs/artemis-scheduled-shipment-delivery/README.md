# Apache Artemis + Jakarta JMS 延迟发送提货提醒

订单服务要安排稍后发送提货预约提醒，同时继续处理已经可以发货的任务。Java 生产者用 Jakarta JMS 指定消息的最早投递时间，Artemis 把提醒暂存在调度区。消费者在同一个队列里可以先收到后来发送的即时发货任务，到期后再收到提醒。

## 怎样接入

1. 应用引入 `org.apache.artemis:artemis-jakarta-client:2.57.0`。在 Broker 配置 `ANYCAST` 地址和队列，创建 `JMSContext`、生产者及消费者。
2. 发送预约提醒前对生产者调用 `setDeliveryDelay(5000)`，然后发送消息。这个值以毫秒为单位，并会应用到同一生产者接下来的消息。用同一个生产者发即时任务时，先调用 `setDeliveryDelay(0)`。
3. 消费者按业务消息处理。应用可通过发送消息的 `JMSDeliveryTime` 核对最早投递时间，Artemis 也记录对应的队列调度时间。实际到达时间取决于 Broker 和消费者的运行状态。

## 运行验证

在仓库根目录使用 JDK 17 运行。测试启动 Artemis 2.57.0 内存 Broker，经进程内连接收发真实 JMS 消息。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test
```

| 时序 | 实测结果 |
| --- | --- |
| 先发送 `SHIP-101` 的提货提醒，再发送 `SHIP-202` 的即时发货任务 | 消费者先收到 `dispatch:SHIP-202` |
| 提醒到期前 | Broker 队列中有 1 条待调度消息，其调度时间与提醒的 `JMSDeliveryTime` 一致。短等待内消费者返回空 |
| 到期后 | 消费者收到 `remind-pickup:SHIP-101`，接收时间不早于调度时间，待调度消息数变为 0 |

测试验证投递顺序、调度时间和消息身份。实验范围是单次内存 Broker 启动期间的投递。

## 官方资料

- [Apache Artemis 2.57.0](https://artemis.apache.org/components/artemis/download/) · [定时消息](https://artemis.apache.org/components/artemis/documentation/latest/scheduled-messages.html) · [进程内嵌入 Artemis](https://artemis.apache.org/components/artemis/documentation/latest/embedding-artemis.html)
- [Jakarta Messaging 投递延迟](https://jakarta.ee/specifications/messaging/3.1/jakarta-messaging-spec-3.1.html#message-delivery-delay)
