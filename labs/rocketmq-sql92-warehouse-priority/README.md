# RocketMQ 5.x SQL92：东仓只收到优先级 7–10 的发货事件

## 解决什么问题，怎么使用

多个仓库的发货事件共用一个主题。统一审计消费者要看全部消息，东仓紧急任务处理器只需要自己的高优先级事件。Tag 适合单级分类，Broker 的 SQL92 属性过滤能同时检查仓库和数值范围，不必由东仓线程先收到所有事件再丢弃。

需要 JDK 21、Python 3.11+ 和 [Apache RocketMQ 5.5.1 二进制压缩包](https://rocketmq.apache.org/download/)，下载后请按官方 SHA-512 校验。示例使用经典 Remoting Java 客户端，不需要 Docker。

```sh
python3 -B labs/rocketmq-sql92-warehouse-priority/verify.py /path/to/rocketmq-all-5.5.1-bin-release
```

## 接入步骤

1. 在实验 Broker 配置 `enablePropertyFilter=true`。在真实服务中先确认版本、权限和属性过滤开关；示例不会连接已有 Broker，而是用同次生成的唯一集群名核对本地实例后才创建主题。
2. 生产端用 `putUserProperty("warehouse", "east")` 和 `putUserProperty("priority", "7")` 写消息属性。优先级由业务统一校验为数值文本；过滤表达式不会读取 JSON 消息体里同名字段。
3. 东仓独立消费者组通过 `MessageSelector.bySql("warehouse = 'east' AND priority BETWEEN 7 AND 10")` 订阅，审计消费者组订阅 `*`。同组不同实例必须使用一致的主题和过滤条件，改变范围应先计划新组或位点处理。
4. 记录期望应收到的业务 ID 以及被排除的样本。Broker 过滤不是业务权限、删除或幂等边界；想追溯全量要保留相应的独立消费者组。

## 如何核对

| 消息 | 仓库 | 优先级 | 东仓紧急组 |
| --- | --- | --- | --- |
| E7 | east | 7 | 收到 |
| E6 | east | 6 | 不收到 |
| W9 | west | 9 | 不收到 |
| ENO | east | 缺失 | 不收到 |
| E10 | east | 10 | 收到 |

真实 5.5.1 NameServer 和 Broker 联调，两独立业务消费组分别观察 5 条与 2 条。不测试云版 RocketMQ、gRPC SDK、重投幂等、多 Broker 或真实仓储系统。测试使用隔离的临时数据、日志和自建进程。

[Apache RocketMQ 消息过滤](https://rocketmq.apache.org/docs/featureBehavior/07messagefilter/) · [官方 SQL92 Consumer](https://github.com/apache/rocketmq/blob/rocketmq-all-5.5.1/example/src/main/java/org/apache/rocketmq/example/filter/SqlFilterConsumer.java)
