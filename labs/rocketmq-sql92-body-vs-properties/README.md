# RocketMQ SQL92：消息体里有这个字段，Broker 也可能筛不到

## 解决什么问题，怎么使用

Canal 风格的发货变更 JSON 里有 `warehouse=east`、`priority=7`，但 RocketMQ 的 SQL92 订阅仍不匹配。Broker 筛选消息属性，不解析 JSON 业务字段。生产者确实写入属性，或消费侧收到后解码，再按业务字段判断；只切换 JSON 格式不能实现 Broker 筛选。

准备 JDK 21、Python 3.11+、curl、unzip 和 SHA-512 校验工具。在仓库根目录运行：

```sh
sh labs/rocketmq-sql92-body-vs-properties/verify.sh
```

脚本下载 Apache RocketMQ 5.5.1 公开发行包并校验 SHA-512，用独立回环 NameServer、Broker 和两个 Remoting 消费组。不依赖 Docker，也不连接实际 Canal 或托管 RocketMQ。

## 在哪里接入

1. 在隔离 Broker 打开属性过滤，并建立两个独立测试组：一个订阅全部，另一个用 `MessageSelector.bySql("warehouse = 'east' AND priority BETWEEN 7 AND 10")`。同一组的不同消费者不要使用不一致的订阅。示例所有消息 tag 都为 `canal`，排除 tag 差异。
2. 代码示例只对有预期属性的变更调用 `putUserProperty`。业务字段仍保留在 JSON。诊断时先在全量组记录测试消息标识、收到的属性与消息体，再核对真正进入筛选组的标识。不直接改线上订阅或消费位点。
3. 上游 Canal 1.1.8 的普通与 `flatMessage` 路径创建含配置 tag 和序列化 body 的消息，源码没有将任意表字段映射成同名属性。若实际部署有自定义生产者，按实际发送结果核对。不方便加属性时可让消费者解码过滤；需要 Broker 侧路由则设计明确带属性的新消息路径及幂等策略。端口不能代表实际 SDK 或协议。

## 如何核对

| 标识（tag 相同） | JSON 字段 | MQ 用户属性 | SQL92 组 |
| --- | --- | --- | --- |
| A | east / 7 | 无 | 不收 |
| B | east / 7 | east / 7 | 收 |
| C | east / 7 | west / 9 | 不收 |
| D | west / 9 | east / 9 | 收 |

无条件组实际收到 A、B、C、D 并核对各消息 body 与属性；SQL92 只收 B、D。这里只测自建 RocketMQ 5.5.1 Remoting、合成 Canal 风格 JSON 和单队列。未执行 Canal、MySQL、阿里云 RocketMQ、gRPC 或真实生产消息。

[RocketMQ 官方消息过滤](https://rocketmq.apache.org/docs/featureBehavior/07messagefilter/) · [Apache RocketMQ 5.5.1](https://github.com/apache/rocketmq/tree/rocketmq-all-5.5.1) · [Canal 1.1.8 生产者实现](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/rocketmq-connector/src/main/java/com/alibaba/otter/canal/connector/rocketmq/producer/CanalRocketMQProducer.java#L210-L288)
