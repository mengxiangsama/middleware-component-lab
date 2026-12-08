# Canal Protobuf → RocketMQ → 发货件数：一条变更带两行，重投不漏也不多算

## 解决什么业务问题？

一次写入两条发货 Outbox，分别是 3 件和 4 件。Canal 的一条变更记录可以携带两行，同一个 binlog 文件/位置不区分这两行。若按位置判重，会漏掉第二行；若按 Broker 消息 ID 判重，改成新消息重发会重复加。期望投递失败和重投后，两条明细一共只记 7 件。

## 建议怎么使用？

已有 Canal → RocketMQ 且使用 Protobuf 时，**逐条读取 `RowData`，以 Outbox 行的稳定 `event_id` 判重，登记事件与业务入账同事务，提交后才回消费成功。** 源端位点、Broker 消费组进度、业务已入账是三件事。只需要单库发货并允许轮询时，可选 [MySQL Outbox 轮询与发送确认](../nats-mysql-shipment-outbox/README.md) 的思路；已有 RocketMQ 不代表换成其它 Broker 的例程可以直接复用。按原生 binlog 做独立 CDC 时，见 [提交位点恢复例程](../mysql-binlog-shipment-outbox/README.md)，它不验证 Broker。

1. **发货服务 / 建表**：和业务写入同事务插入不可变的 Outbox，给每条事件自己的稳定 ID。若多个源不保证 ID 全局唯一，应把稳定来源标识也放进业务去重键。不能直接用订单号替代多条事件 ID。
2. **Canal / RocketMQ**：接入相同的库表、Topic 及实际消息格式。二进制试验对应官方 MQ 的非 raw-entry 序列化分支、`canal.mq.flatMessage=false`；不要把这套解析直接用到 flat JSON。分开检查源端事件是否进 Broker、目标消费组是否收到，以及目标数据库事务是否提交。
3. **Java 消费入口**：按 [Replay.java](Replay.java) 解外层 Canal 包，遍历 Entry 内的每条 RowData，取实际字段并验证表和事件类型。目标事务先按事件 ID 插入 Inbox，只有插入新行才增加发货件数；重投同 ID 同件数不加，同 ID 改件数则回滚并转异常核查，不静默放行。试验只支持不可变 Outbox 的 INSERT，不适用于拿唯一键覆盖可变行状态。
4. **确认与排查**：数据库提交前失败就不要报消费成功；提交后确认不确定，允许重投，按业务 ID 安全复用已提交结果。Broker 没消息时先对源端 Outbox、库表过滤、Canal 发布及位点；Broker 有消息则核对对应消费组、重试和目标事务。先只读核查，不用重置位点代替定位。坏数据的重试上限、死信和人工处置在生产接入另验。

## 运行与核对

从仓库根运行；非 root 的 Linux x86_64、JDK 21、Python 3、curl、unzip、sha256sum、sha512sum。为了不暴露 Broker 的额外监听端口，要求仅有 lo 的隔离网络环境；若隔离环境不能访问依赖源，可先准备已经核对的 RocketMQ 5.3.4 发行包及 [5 个已固定的 JAR](maven-artifacts.txt)，再通过 `LAB_ROCKETMQ_HOME`、`LAB_CANAL_REPLAY_DEPS` 指向绝对路径。脚本不修改这些预置产物，也不访问正式 Broker。临时命名服务、Broker、SQLite 数据和可选下载均隔离。

```sh
sh labs/canal-rocketmq-shipment-replay/verify.sh
```

**2026-12-09，托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / Canal 1.1.8 正式发布的序列化和反序列化类 / RocketMQ 5.3.4 Remoting / SQLite JDBC 3.51.2.0（库 3.51.2）。**

- 真实序列化器把同一 Entry 中的两行编码。构造时的批次 ID 为 41 与 99，在这条 MQ 非 raw-entry 分支下，两份载荷字节一致，反解批次 ID 均为 0；不是所有 Canal 模式都不传批次 ID。
- RocketMQ Broker 实际接收并重投，程序按重投计数断言。第一次在写入首行后回滚，独立连接读到 0 行 0 件；重投提交后故意再请求重试，独立连接读到 2 行 7 件；再重投、以新消息重新发布，各加 0。额外在本机直接调用同一个消费事务，先写新事件再碰到原事件改件数，整笔回滚后仍 2 行 7 件。
- **没有** 启动 Canal Server、真实 MySQL binlog、验证 Canal 源位点提交、RocketMQ 组位点持久化/重启、死信耗尽、云版 ONS 或外部发货。只能把结论用于该消费段的验证，不视为完整 CDC 联调；SQLite 正式事务并不证明 MySQL 下游兼容。

参考 [Canal MQ 配置](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart)、[1.1.8 序列化源码](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/core/src/main/java/com/alibaba/otter/canal/connector/core/util/CanalMessageSerializerUtil.java)、[消息 Entry 与 RowData](https://github.com/alibaba/canal/wiki/Developer-Guide-en)、[RocketMQ 进度](https://rocketmq.apache.org/docs/featureBehavior/09consumerprogress/)及[消费重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。
