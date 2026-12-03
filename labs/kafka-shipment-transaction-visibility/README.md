# Kafka 发货事务消息的消费可见性

发货服务可能先把通知交给 Kafka，再根据业务校验决定是否提交本轮发送。下游发货订阅使用 `read_committed` 时，只处理已提交的事务记录。排查生产端异常时，可以用独立的 `read_uncommitted` 读取同一分区，查看包括已中止事务在内的记录。

| 组件 | 在项目里的用法 |
| --- | --- |
| Kafka Java Producer | 用 `transactional.id` 打开发送事务，以发货单号作为消息键，按业务结果提交或中止事务。 |
| Kafka Broker | 维护事务日志及提交或中止标记，按消费者的隔离级别交付分区中的记录。 |
| Kafka Java Consumer | 下游应用可用 `read_committed` 读取已提交事务。实验另开一个 `read_uncommitted` 消费者检查两条写入记录。 |

## 接入步骤

1. 为发货事件创建 topic。在生产端配置 `bootstrap.servers` 和 `transactional.id`，调用 `initTransactions()` 初始化。同一时刻活跃的生产者使用各自的事务 ID。
2. 每轮先调用 `beginTransaction()`，再发送本轮的通知。发送成功后按业务判断调用 `commitTransaction()` 或 `abortTransaction()`。测试给 `shipment-101` 中止事务，给 `shipment-102` 提交事务。
3. 在业务消费者上配置 `isolation.level=read_committed`。验证程序为两个消费者分配同一个分区，从开头读取到分区末尾，并逐条核对消息键、正文和生产者返回的位点。
4. 单 broker 实验将 `transaction.state.log.replication.factor`、`transaction.state.log.min.isr` 和 `transaction.state.log.num.partitions` 都设为 1。客户端通过映射到本机的 `HOST` listener 连接，broker 在容器内部通过 `INTERNAL` listener 处理事务协调请求。

本例验证 Kafka 记录的事务可见性。消费消息后还要更新外部订单库时，可以用稳定的事件 ID 做幂等，并协调业务提交与消费位点。

## 运行与验证

需要 JDK 17 或更高版本、Python 3 和 Docker。从仓库根目录运行以下命令。

```sh
python3 labs/kafka-shipment-transaction-visibility/verify.py
```

脚本启动固定镜像摘要的 Apache Kafka 4.4.0 单 broker，使用官方 Java 客户端 4.4.0，测试后清理容器和临时编译目录。实测两条事务记录写入同一个分区，第一条位点为 0，第二条位点为 2。事务控制标记也会占用日志位点。

```text
aborted shipment-101 offset=0, committed shipment-102 offset=2
read_committed end=4 events=[Event[offset=2, key=shipment-102, value=carrier-booking-confirmed]]
read_uncommitted end=4 events=[Event[offset=0, key=shipment-101, value=carrier-booking-request], Event[offset=2, key=shipment-102, value=carrier-booking-confirmed]]
```

## 官方资料

- [Apache Kafka 4.4.0 发行说明](https://github.com/apache/kafka/releases/tag/4.4.0)
- [KafkaProducer 事务 API](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/producer/KafkaProducer.html)
- [Kafka Consumer 隔离级别](https://kafka.apache.org/44/configuration/consumer-configs/#isolation.level)
- [Kafka Broker 事务日志配置](https://kafka.apache.org/44/configuration/broker-configs/#transaction.state.log.replication.factor)
