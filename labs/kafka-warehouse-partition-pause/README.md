# Kafka Java Consumer：暂停慢分区，不阻塞其他仓

## 解决什么问题，怎么使用

一个消费者负责两个仓的库存预留事件。东仓第 0 分区的某次写入失败，需要稍后重试；西仓第 1 分区仍能处理自己的事件。试验中的目标是暂停出错分区，继续轮询其他分区，而且提交位点不能跨过失败消息。

准备 JDK 21、Python 3.11+ 和校验过 SHA-512 的 [Apache Kafka 4.4.0 二进制发行包](https://kafka.apache.org/downloads/)。不需要 Docker 或 Maven。脚本用发行包客户端 JAR 和临时单节点 KRaft，以回环地址创建隔离的主题与组：

```sh
python3 -B labs/kafka-warehouse-partition-pause/verify.py /path/to/kafka_2.13-4.4.0
```

## 接入步骤

1. 关闭 `enable.auto.commit`。按分区追踪最后一个连续处理成功的位点；提交值是「下一条要读的位点」，不是最后成功的位点本身。
2. 业务写入失败时，在消费者线程把位置设回第一个未成功位点，再暂停该分区。不能把一次 `poll` 已返回的同分区后续消息当作完成，也不能让失败记录之前有缺口却提交更高位点。示例设置每次最多返回一条来确定时序。
3. 消费者继续轮询，按处理完成的分区调用 `commitSync(Map)`。重试条件满足后恢复失败分区，从待处理位点继续，并按实际业务主键做幂等。不把 `pause` 当作重试队列、已提交状态或跨进程锁。
4. 本例为固定分区 `assign`。用组管理 `subscribe` 时，还要维护重平衡期间的分区所有权和在途任务，重新建立暂停状态，并按时 `poll`；不要在任意线程并发操作同一个 KafkaConsumer。

## 如何核对

Broker 中真实有两个分区。P0 第一条返回后模拟业务失败，暂停期间 P1 连续处理两条并提交到 2，P0 没有提交位点。恢复后 P0 重读 0、1，再提交到 2。新消费者用同一组读取从 2 开始。脚本核对其独立集群 ID，结束后只关本轮进程并清理临时数据。

只验证单节点消息、消费状态和位点；失败是应用夹具模拟，没有接库存数据库、真实宕机、组重平衡或事务消费。

[Kafka 4.4 Consumer](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html) · [官方 Consumer 源码与示例](https://github.com/apache/kafka/blob/4.4.0/clients/src/main/java/org/apache/kafka/clients/consumer/KafkaConsumer.java)
