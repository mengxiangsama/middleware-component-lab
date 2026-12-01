# Kafka Share Group + Java 同分区发货任务与重新投递

## 在项目中解决什么问题

多个发货 Worker 从 Kafka 领取彼此独立的运单申请。某个 Worker 正在处理一条申请时，其他 Worker 可以继续领取同一分区中的其他申请。遇到暂时失败时，Worker 释放本条记录，让同组的某个成员重新领取。Share Group 给 Worker 分配记录并追踪逐条确认，Java `KafkaShareConsumer` 提供拉取、释放和确认 API。[Kafka Share Groups](https://kafka.apache.org/44/design/design/#share-groups) · [Java API](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaShareConsumer.html)

这个用法适合能独立处理并按业务键去重的任务。不同记录可以先后完成，例如 offset 1 在 offset 0 之前确认。

## 怎么使用

1. 准备支持 Share Groups 的 Broker 和 `org.apache.kafka:kafka-clients:4.4.0`。给协作的 Worker 使用同一个 `group.id`，分别设置 `client.id` 并订阅同一主题。实验创建单分区主题，并为新的共享组设置 `share.auto.offset.reset=earliest`，读取预先写入的两笔申请。[Maven 依赖](pom.xml) · [共享组配置](https://kafka.apache.org/44/configuration/group-configs/#share.auto.offset.reset)
2. 创建 `KafkaShareConsumer`，设置 `share.acknowledgement.mode=explicit`。本例同时设置 `share.acquire.mode=record_limit` 和 `max.poll.records=1`，每次只领取一条记录，便于观察先后的交接过程。[消费者配置](https://kafka.apache.org/44/configuration/consumer-configs/#share.acquire.mode)
3. 对处理成功的记录调用 `acknowledge(record, AcknowledgeType.ACCEPT)`。需要重新投递时用 `RELEASE`，把该记录交回共享组。用 `commitSync(Duration)` 发送确认，并检查返回的对应分区结果。实验同时核对重新收到的记录 ID、offset 和投递次数。[Java 实验](src/test/java/io/github/middlewarelab/kafkashare/ShareGroupDeliveryTest.java) · [确认 API](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaShareConsumer.html)

## 怎么运行

准备 JDK 17 和 Kafka 4.4.0 官方二进制包 `kafka_2.13-4.4.0.tgz`，按官方说明校验后解压。实验在本机环回地址运行单节点 KRaft 集群，使用端口 `19092` 与 `19093`，并把共享组状态主题的副本数和最小 ISR 均设为 1。[官方下载](https://kafka.apache.org/community/downloads/) · [Broker 配置](https://kafka.apache.org/44/configuration/broker-configs/) · [实验配置](server.properties)

在仓库根目录获取配置路径，在第一个终端从临时目录前台启动 Broker。把 `KAFKA_DIST` 改为解压后包含 `bin` 和 `libs` 的绝对路径。

```sh
export KAFKA_DIST=/absolute/path/kafka_2.13-4.4.0
repo_dir=$(pwd)
kafka_work_dir=$(mktemp -d)
cd "$kafka_work_dir"
export LOG_DIR="$kafka_work_dir/runtime-logs"
export KAFKA_HEAP_OPTS="-Xms128m -Xmx512m"
config="$repo_dir/labs/kafka-share-group/server.properties"
cluster_id=$("$KAFKA_DIST/bin/kafka-storage.sh" random-uuid)
"$KAFKA_DIST/bin/kafka-storage.sh" format --standalone -t "$cluster_id" -c "$config"
"$KAFKA_DIST/bin/kafka-server-start.sh" "$config"
```

看到 Broker 启动后，在第二个终端从仓库根目录运行。测试每次创建新的主题和共享组，适合在这套临时集群中重复执行。

```sh
./mvnw -B -ntp -f labs/kafka-share-group/pom.xml \
  -Dkafka.bootstrap.servers=127.0.0.1:19092 clean verify
```

## 怎么验证

| 步骤 | 验证结果 |
| --- | --- |
| A 领取订单 101 | 分区 0、offset 0、投递次数 1。 |
| A 保持占用，B 领取并接受订单 102 | B 同时在分区 0 拿到 offset 1、投递次数 1。 |
| A 提交 `RELEASE` 后让 B 拉取 | B 收到分区 0 的原 offset 0，订单仍是 101，投递次数为 2。 |
| B 对这次投递提交 `ACCEPT` | 三次确认的分区返回结果均成功。 |

2026-12-01 在 macOS 26.5 ARM64、OpenJDK 17.0.16 和 Apache Kafka 4.4.0 上实测。用本页的单节点配置启动，全部断言通过。首次投递次数为 1，释放后同一 offset 的投递次数为 2。

实验完成后在第一个终端按 `Ctrl+C` 关闭 Broker。测试覆盖释放后的重投和逐条确认，使用一个 Broker 和两个组内客户端。

## 官方资料

- [Kafka 4.4.0 源码与发布](https://github.com/apache/kafka/releases/tag/4.4.0) · [原生 KRaft 快速开始](https://kafka.apache.org/44/getting-started/quickstart/)
- [上游 ShareConsumer 投递测试](https://github.com/apache/kafka/blob/4.4.0/clients/clients-integration-tests/src/test/java/org/apache/kafka/clients/consumer/ShareConsumerDeliveryTest.java)
