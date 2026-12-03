# OpenTelemetry 用 Span Links 关联多条发货消息

发货消费者一次拉取多条消息时，这些消息可能来自不同的生产请求和不同的 trace。消费者可以为这一次批处理创建单独的 Span，再把每条消息可用的生产端上下文加为 Link。排查一批发货时，便能从批处理关联到多条生产链路。

| 组件 | 在项目中的用法 |
| --- | --- |
| 发货消息生产者 | 创建 `PRODUCER` Span，将 W3C `traceparent` 写进每条消息的头部。 |
| 批处理消费者 | 按消息提取 SpanContext，用 `addLink` 收集有效来源，再开启 `CONSUMER` Span 并记录批次大小。 |
| OpenTelemetry SDK | 导出 Span。示例用测试导出器检查 Trace ID、Parent Span ID 和 Link 内容。 |

## 接入步骤

1. 使用 [OpenTelemetry Java SDK 1.68.0](pom.xml)，在生产端执行 `W3CTraceContextPropagator.inject`，把传播字段存入消息头。这个示例用 Map 模拟消息头。
2. 批任务逐条调用 `extract`。有效上下文使用 `SpanBuilder.addLink` 关联。发货记录内容仍可进入正常处理，即使它没有可关联的 SpanContext。
3. 对本次批次用 `setNoParent()` 创建一个新 trace。运行时可按项目需要配置导出器，将 Span 连同 Links 发送到链路后端。

## 运行与验证

从仓库根目录用 JDK 17 运行。

```sh
./mvnw -B -ntp -f labs/otel-shipment-batch-span-links/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/otellinks/ShipmentBatchLinksTest.java) 使用真实的 OpenTelemetry SDK 创建两个来自不同 trace 的发货事件生产 Span，随后模拟收到三个消息。第三条消息没有 `traceparent`。实际导出的消费 Span 有自己的 Trace ID、空父级和两条 Links。两条 Link 的 Span ID 与生产端一致，且保留 `S101` 和 `S102`，第三条没有产生 Link。

## 官方资料

- [OpenTelemetry Trace 数据模型中的 Links](https://opentelemetry.io/docs/specs/otel/trace/data-model/#links)
- [OpenTelemetry Java Propagators](https://opentelemetry.io/docs/languages/java/api/#context-propagation)
