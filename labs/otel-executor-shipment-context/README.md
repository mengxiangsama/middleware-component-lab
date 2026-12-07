# OpenTelemetry：Java 线程池怎样延续各自的发货链路？

**解决什么问题？** 接单线程把两笔发货任务交给同一个工作线程。没有传播时，工作线程上的新 Span 会成为另一条 trace 的根；若错误地重复使用第一笔请求的上下文，又可能把第二笔串到第一笔。工作线程复用不应改变任务的父链路。

**怎么使用？** 持有一个底层执行器，在手动埋点接入时用 `Context.taskWrapping(executor)` 包装它。把任务提交到包装后的执行器，捕获的应是每次提交时当前的 Context。创建子 Span 后用 try-with-resources 关闭 Scope，并在 finally 中结束 Span。

## 数据如何流转

接单线程建 `accept-000031` / `accept-000032`，在各自 Scope 内提交。工作线程只建实作 Span。在同一线程复用时，包装器对各任务装载相应父上下文，并在任务结束或失败时恢复先前状态。

```java
ExecutorService wrapped = Context.taskWrapping(rawExecutor);
try (Scope scope = acceptedShipmentSpan.makeCurrent()) {
    wrapped.submit(() -> {
        Span work = tracer.spanBuilder("prepare-label").startSpan();
        try (Scope current = work.makeCurrent()) {
            // 发货准备；不在这里存储需要回传的凭据或敏感载荷。
        } finally {
            work.end();
        }
    });
}
```

本例做的是同一进程内的执行器传播，不会通过 HTTP、消息头或跨主机自动传播。使用 Java agent 或框架时先确认它是否已经插桩该执行器，避免重复包裹。真正的 Span 名称和属性不要直接添加敏感或高基数业务数据；演示中的编号只是定位合成记录。

## 实际运行

准备 JDK 21 和 curl。脚本从 Maven Central 临时下载 OpenTelemetry Java 1.68.0 的 API、上下文、SDK 和测试导出器。实际运行 SDK、创建真实 Span，由内存导出器检查层级，无需 Collector 或 Docker。

```sh
sh labs/otel-executor-shipment-context/verify.sh
```

- 原始执行器上的任务与提交者不同 trace，没有父 Span。
- 两个包装任务各自拥有正确的父 Span ID 和 Trace ID；第二笔失败也不串到第一笔。
- 再提交不带上下文的探针，验证同一个线程没有留下上一笔 Scope。

这是本地 JDK 执行器与手动 SDK 用法，不测试生产框架、自定义上下文存储或自动插桩。参见 [OpenTelemetry Java Context](https://opentelemetry.io/docs/languages/java/api/#context)、[Context.taskWrapping 源码](https://github.com/open-telemetry/opentelemetry-java/blob/v1.68.0/context/src/main/java/io/opentelemetry/context/Context.java) 与 [HTTP 跨进程传播篇](../otel-java-http-propagation/README.md)。
