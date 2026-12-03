# Spring Integration Aggregator 汇总运单的包裹扫描

## 项目中解决什么问题

同一张运单的多个包裹可能分开扫描。仓库只有在清单中的包裹全部扫到后，才应发出一次“运单齐件”消息。Spring Integration 的 Aggregator 按运单分组保存进度，可以用实际扫到的包裹编号决定是否齐件。

## 怎么一起用

1. 引入 `org.springframework.integration:spring-integration-core:7.2.0`。每条扫描消息带有运单号和包裹编号，示例的运单清单由服务端提供。
2. 用 `DirectChannel` 接收扫描。先将不在该运单清单中的包裹送到丢弃通道。Aggregator 的 `correlationStrategy` 用运单号分组，`SimpleMessageStore` 保存分组进度。
3. `releaseStrategy` 对组里的包裹编号去重，集合等于预计清单时才放行。`outputProcessor` 向完成队列发出一条 `ShipmentReady`，其中包含运单号和排序后的唯一包裹编号。
4. `expireGroupsUponCompletion(false)` 让内存存储保留已完成标记，同一运单再有补发扫描时进入丢弃通道。单进程实验的未完成组和完成标记随应用上下文结束而释放。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/spring-integration-shipment-aggregator/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、Spring Integration 7.2.0 实测两个测试通过。

- 交错发送运单 42 的 `A-2`、运单 43 的 `B-1` 和重复的 `A-2`，完成队列仍为空。
- 发送 `42/A-1` 后只输出运单 42 的 `[A-1, A-2]`。它后续重复到达的 `A-2` 进入丢弃通道。收到 `43/B-2` 后才输出运单 43 的 `[B-1, B-2]`。
- 把 `B-2` 错报到运单 42 时，扫描进入丢弃通道，运单 42 仍不齐件。

参阅 [Spring Integration 7.2.0 发布说明](https://github.com/spring-projects/spring-integration/releases/tag/v7.2.0)、[Aggregator 文档](https://docs.spring.io/spring-integration/reference/aggregator.html) 和 [Java DSL AggregatorSpec](https://docs.spring.io/spring-integration/api/org/springframework/integration/dsl/AggregatorSpec.html)。
