# Kafka：一个没结束的事务为何挡住同分区后续订单？

**解决什么问题？** 西仓主题分区已有更新写入，生产端也拿到了成功位点，但 `read_committed` 消费者还看不到它。不能仅凭“消费者没收到”断定生产失败并重发：同分区更早的一笔事务可能仍未结束，形成可见性边界。

**怎么使用？** 业务消费者保留 `isolation.level=read_committed`。从独立的诊断连接查询同分区的 `endOffsets`，分别使用 `read_committed` 与 `read_uncommitted`：前者返回当前最后稳定偏移量，后者返回高水位。用差异判断是否可能存在事务阻塞，再核对生产端事务的提交、中止与超时。不要把 `read_uncommitted` 的原始记录交给业务处理。

## 场景与最小接入步骤

1. 用真实 Kafka 的单节点 KRaft 创建 `order-updates` 两个分区，模拟西仓/东仓；示例显式选择分区，生产按业务分区规则写入。
2. 普通 Java 生产者向西仓写 `west-100`。事务生产者执行 `initTransactions()` 与 `beginTransaction()`，向同分区写入待审核的 `west-101`，故意不结束事务。随后普通生产者写入西仓的 `west-102` 和东仓的 `east-201`。等待发送回执确认这四条已获得具体位点。
3. 各建一个隔离级别不同的 Java 消费者，设置 `enable.auto.commit=false` 并分配这两个分区。对照 `consumer.endOffsets(partitions)` 与实际收到的事件，不通过反复调位点掩盖问题。
4. 让持有该事务的生产者中止事务，再用原来的 `read_committed` 消费者继续拉取。核对后来已写入的普通事件恢复可见、被中止的订单不交付。

## 运行

依赖 JDK 21、Python 3、curl、tar、sha512sum。脚本下载 [Apache Kafka 4.4.0](https://kafka.apache.org/44/getting-started/quickstart/)，核对官方 SHA-512 后解包，在回环地址启动临时 broker 并用同版原生 Java 客户端调用。不需 Maven 或 Docker。需允许下载 Kafka 官方压缩包并为其留出临时解包空间。

```sh
sh labs/kafka-open-transaction-visibility/verify.sh
```

| 观察步骤 | 西仓位点/事件 | 东仓 |
| --- | --- | --- |
| 事务未结束，`read_uncommitted` | 高水位 3，可读 0、1、2 | `east-201` 可读 |
| 事务未结束，`read_committed` | 最后稳定偏移量 1，只交付 `west-100`（位点 0） | `east-201` 可读 |
| 中止之后，继续 `read_committed` | 交付 `west-102`（位点 2），跳过 `west-101`，消费者位置到 4（包括事务控制记录） | 不重复交付 |

偏移量差不是待处理订单数，不能直接作为重发或补单依据。本例只测单 broker、两分区、一个打开后主动中止的 Kafka 事务和普通生产者；未模拟多副本故障、超时中止、消费组再均衡或外部数据库事务。

参见 [Kafka 消费者 isolation.level](https://kafka.apache.org/44/configuration/consumer-configs/#isolation.level)、[Apache Kafka 4.4.0 源码](https://github.com/apache/kafka/tree/4.4.0) 和 [基础篇：中止后隔离级别对照](../kafka-shipment-transaction-visibility/README.md)。
