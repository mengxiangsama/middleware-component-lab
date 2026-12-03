# Apache Artemis + Jakarta Messaging 按发货属性选择消息

## 在项目中解决什么问题

同一队列里有东仓、西仓和普通发货任务。东仓加急 Worker 只负责东仓的 EXPRESS 运单。用 Jakarta Messaging 的消息属性表达承运等级与仓库，用消费者 selector 让 Artemis 只向该 Worker 投递同时匹配两项条件的消息。其余任务留在共享队列，交给能够处理它们的消费者。[Artemis 消费者过滤](https://artemis.apache.org/components/artemis/documentation/latest/address-model.html)

## 怎么使用

1. Java 项目加入 `org.apache.artemis:artemis-jakarta-client:2.57.0`。实验用 `artemis-server` 搭建同进程的真实 Broker 及一条没有队列过滤条件的 ANYCAST 队列。[Artemis 客户端依赖](https://artemis.apache.org/components/artemis/documentation/latest/client-classpath)
2. 生产者在发送前给消息设置 `carrier` 和 `warehouse` 字符串属性。消费者用 `createConsumer(queue, "carrier = 'EXPRESS' AND warehouse = 'east'")` 订阅同一队列。路由字段由双方约定，订单详情继续放在消息正文。[Artemis 过滤表达式](https://artemis.apache.org/components/artemis/documentation/latest/filter-expressions) · [Jakarta Messaging 规范](https://jakarta.ee/specifications/messaging/3.1/)
3. 核对加急 Worker 收到的订单及属性，然后通过可以处理未匹配记录的 Worker 复读队列。生产中如果两个 Worker 的选择条件互相覆盖，同一 ANYCAST 队列仍是竞争消费。按业务角色明确筛选范围。

```java
message.setStringProperty("carrier", "EXPRESS");
message.setStringProperty("warehouse", "east");
producer.send(queue, message);
var consumer = context.createConsumer(queue, "carrier = 'EXPRESS' AND warehouse = 'east'");
```

## 怎么运行和验证

准备 JDK 17，在仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/artemis-shipment-selector/pom.xml clean test
```

测试启动真实嵌入式 Artemis，经 JVM 内连接发送四条消息。预先发送的三条分别是东仓普通件、西仓加急件、正文含有 EXPRESS 但没填 `carrier` 属性的东仓件。最后发送属性匹配的 `shipment-104`。

| 消费阶段 | 实测结果 |
| --- | --- |
| 东仓加急 selector | 收到 `shipment-104`，属性是 `EXPRESS` 和 `east`，有界等待期间没有第二条匹配消息。 |
| 无选择器的消费者 | 收到另外三条，含正文写了 EXPRESS 的 `shipment-103`，随后队列取空。 |

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16 与 Apache Artemis 2.57.0 上实测。范围为一条本地 ANYCAST 队列与 Jakarta Messaging 消费者属性筛选。[运行代码](src/test/java/io/github/middlewarelab/artemisselector/ShipmentSelectorTest.java) · [Artemis 2.57.0 发布说明](https://artemis.apache.org/components/artemis/download/release-notes-2.57.0)
