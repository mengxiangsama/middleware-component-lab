# Spring Kafka：同一批 East 失败，West 仍能提交

## 解决什么问题，怎么使用

同一消费者一次轮询带回东仓 E0、E1 和西仓 W0、W1。东仓 E0 写库存失败时，E1 已被拉到内存，但不能越过 E0 生效；西仓两条不依赖东仓，可以继续确认。让 Spring Kafka 容器仅暂停东仓，在消费线程内把它的位置重置到失败记录，只提交西仓。

需要 JDK 21、Python 3.11+、支持并行下载的 curl、tar 和 SHA-512 校验工具。在仓库根目录运行：

```sh
sh labs/spring-kafka-mixed-poll-failure/verify.sh
```

脚本隔离下载 Apache Kafka 4.4.0 与 Spring Kafka 4.2.0，在本机回环上启动实际的单节点 KRaft；验证完删除发行包、依赖、日志及数据目录，不用 Docker。

## 在哪里接入

1. 容器消费明确关闭自动提交。批监听器按分区处理本次返回的记录；同分区只允许连续成功。示例 Spring 容器使用手动模式，**不**同时调用整个批次的 `acknowledge()`；只在消费线程调用 `commitSync(Map)`，携带实际成功分区的下一位点。若应用已由容器事务或异步确认管理位点，不直接套用本例的手动写法。
2. 东仓失败：本 poll 已交付的东仓后续记录只是缓存在内存，不再运行业务。用 `consumer.seek(east, failedOffset)`，并请求容器 `pausePartition(east)`；暂停在轮询边界生效，不会撤回已交付记录。西仓仍按自己的成功进度提交。
3. `nack(sleep)` 在 Spring Kafka 会暂停这个监听器已分配的所有分区，不能当作仅暂停一个分区。此例验证的是分区暂停模式，不是 `nack` 性能对比。
4. 停旧消费者后，让同组新成员接手并用已提交位点恢复。旧对象的暂停不是持久状态；如业务希望东仓继续挂起，应由自己的重试状态在新 owner 上重建。对实际库存写入还要用稳定业务 ID 幂等，位点不能替代业务事务。

## 如何核对

| 阶段 | 实际断言 |
| --- | --- |
| 旧监听器一次收到两仓四条 | 东仓从 E0 失败，E1 不执行；只应用 W0、W1 |
| 旧监听器仍在线、东仓已暂停 | Broker 记录下一位点东仓 0、西仓 2 |
| 关闭旧监听器，同组新成员接手 | 只重读 E0、E1，提交后两仓下一位点都为 2 |

业务失败及应用动作是隔离夹具；broker、Spring 监听器、拉取、交接和位点是真实的。未测试两成员同时争抢、合作重平衡、分布式锁或库存数据库。

[Spring Kafka 逐分区暂停](https://docs.spring.io/spring-kafka/reference/4.0/kafka/pause-resume-partitions.html) · [监听容器与确认](https://docs.spring.io/spring-kafka/reference/kafka/receiving-messages/message-listener-container.html) · [Kafka 4.4 Consumer 位点](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html) · [Spring Kafka 4.2.0 源码](https://github.com/spring-projects/spring-kafka/tree/v4.2.0)
