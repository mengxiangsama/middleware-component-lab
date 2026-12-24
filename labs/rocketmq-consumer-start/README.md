# RocketMQ 新消费组会不会补历史？先核对实际起点

**解决什么问题？** 新上线的支付通知只该处理以后发生的订单；另一个核账任务要查旧订单。两者共用 Topic 时，若只看客户端的 LAST／FIRST 名字，可能对旧订单重复触发通知，或以为修改配置就能让已有组补历史。

**建议怎么使用？** 在线组用独立业务规则约束可处理范围，并用测试订单核对真实起点；回补组单独配置，默认只写对账结果，不触发发券、通知等在线副作用。已有消费组优先从 Broker 保存的队列位点恢复，改成 FIRST 不是回放命令。

## 最小接入

1. 发布端将实际订单号放在可对账的字段，同一 Topic 上用相同 `PAID` Tag。Remoting Java `DefaultMQPushConsumer` 在 `start()` 前通过 `setConsumeFromWhere` 设置起点。启动验收对每个队列都要看**首条真实业务 ID**和 Broker 位点，不要把 Group 名称是否新建当作证据。
2. 本实验显示：默认 Broker 上，队列从 0 开始且最早消息仍在内存时，查询从未提交过的消费位点，Broker 可能返回 0。客户端采用返回值；即使配了 `CONSUME_FROM_LAST_OFFSET`，也会读到既有消息。服务需要切点时由发布协议、账本或核对过的每队列边界明确标定，处理前验证。不要跨 Topic/队列/重建代次比较裸 offset，也不要把样本的固定数字 2 放进生产。
3. 已有组若想补历史，先核对日志保留范围与业务证据。优先用单独组做只读对账，再按原事件号幂等补差；无历史消息时用业务账本补。生产重置原组位点有重复处理或跳过订单的风险，不把改客户端选项或换 Topic 当重置。示例不做位点重置。

## 真实单 Broker 对照

使用隔离 Linux x86_64（只启用回环网卡）、Python 3、JDK 21、[RocketMQ 5.3.4 官方二进制](https://rocketmq.apache.org/release-notes/2025/11/26/5.3.4/)，不连接已有 NameServer：

```sh
python3 -B labs/rocketmq-consumer-start/verify.py /absolute/path/to/rocketmq-all-5.3.4-bin-release
```

[可运行 Java 代码](StartOffsets.java)先发 A、B，并确认队列可见末尾为 2，再启动在线组并发 C；新建核账组用 FIRST；最终让在线组正常关闭，保留原名改成 FIRST 后发 D。客户端内部的队列分配检查只用于测试同步，业务实现不依赖内部 API。例程仅记录内存中的订单号和候选效果，不发短信、不扣库存、不写积分到数据库。

官方资料：[消费位点管理](https://rocketmq.apache.org/docs/featureBehavior/09consumerprogress/) · [5.3.4 Remoting 客户端初始化](https://github.com/apache/rocketmq/blob/rocketmq-all-5.3.4/client/src/main/java/org/apache/rocketmq/client/impl/consumer/RebalancePushImpl.java) · [5.3.4 Broker 查询组位点](https://github.com/apache/rocketmq/blob/rocketmq-all-5.3.4/broker/src/main/java/org/apache/rocketmq/broker/processor/ConsumerManageProcessor.java)。

### 实测输出

2026-12-24 北京时间 04:00，OpenAI 托管 Linux x86_64，OpenJDK 21.0.13.1，RocketMQ 5.3.4 Broker、NameServer 与 Remoting Java 客户端。一个 Topic、一条队列、两个组；已有组复用 Broker 保存的位点。并未测试 gRPC/POP、服务商托管模式、消息保留后的首次消费、旧文件清理后的分支或外部业务入账。

```text
Offsets NEW LAST: [ORDER-OLD-A, ORDER-OLD-B, ORDER-LIVE-C]; live gate [ORDER-LIVE-C], broker next=3
Offsets NEW FIRST: [ORDER-OLD-A, ORDER-OLD-B, ORDER-LIVE-C]; broker next=3
Offsets EXISTING then FIRST: [ORDER-LIVE-D]; live next=4, rebuild next=3
```

<a id="same-group-tag-widen"></a>

## 老消费组扩大 Tag 后，为什么仍没收到旧的补录订单？

**解决什么问题？** 支付积分组原来只订阅 `PAID`，后来也要接 `RECOVERED`（补录成功的支付）。这只能扩大位点之后的可见范围，不会让老组补读此前被过滤、且已被提交位点跨过的订单。历史订单可能仍在队列，并未过期。

**怎么使用？** 用 `org.apache.rocketmq:rocketmq-client:5.3.4` 的 Remoting 客户端时，在启动前为同一个 Topic 配 `consumer.subscribe(topic, "PAID || RECOVERED")`。更新前确认老组和每条队列的进度，切换时避免同一组里同时跑不同订阅表达式。在线组核对新订单持续进入；需要补历史时，另建无业务副作用的对账组，核对实际读取范围及保留期，再与支付和奖励账本按稳定事件号比对。不要直接重置在线组位点，也不要让对账订阅直接发积分。已经过保留期就从业务账本回查。

同上依赖和隔离环境，执行：

```sh
python3 -B labs/rocketmq-consumer-start/verify.py /absolute/path/to/rocketmq-all-5.3.4-bin-release --tag-widen
```

| 阶段 | 一条合成队列上的结果 |
| --- | --- |
| 第一阶段发 A1(PAID)、B1(RECOVERED)、A2(PAID) | 原组只收到 A1、A2；Broker 确认其下一位点为 3，已越过 B1 的 1 |
| 完全停止旧实例，保留原组名，改订阅再发 B2(RECOVERED)、A3(PAID) | 原组只收到 B2、A3，位点到 5，没有补读 B1 |
| 独立只读核账组订阅 RECOVERED，验证实际起点 | 收到 B1、B2；原组位点仍为 5，证明 B1 没有消失 |

[Java 示例和断言](StartOffsets.java)只把 ID 写到内存。2026-12-24 北京时间 09:00，OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、RocketMQ 5.3.4，本地单 Broker、单 Queue、Remoting 有序监听。独立组首次起点以实测为准。未测多队列、混合订阅的滚动更新、阿里云 ONS/gRPC、真实补发或账本写入。

参考 [RocketMQ 消息过滤](https://rocketmq.apache.org/docs/featureBehavior/07messagefilter/)、[5.3.4 客户端拉取与位点](https://github.com/apache/rocketmq/blob/rocketmq-all-5.3.4/client/src/main/java/org/apache/rocketmq/client/impl/consumer/DefaultMQPushConsumerImpl.java)、[5.3.4 Broker 位点实现](https://github.com/apache/rocketmq/blob/rocketmq-all-5.3.4/broker/src/main/java/org/apache/rocketmq/broker/offset/ConsumerOffsetManager.java)及[阿里云订阅一致性指导](https://help.aliyun.com/zh/apsaramq-for-rocketmq/troubleshooting-of-inconsistent-subscription-relationships-in-rocketmq)。
