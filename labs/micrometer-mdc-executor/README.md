# Micrometer Context Propagation + Logback 关联异步发货日志

## 在项目中解决什么问题

发货接口接到请求后，把库存检查交给同一个后台线程池。请求编号保存在 SLF4J 的 MDC 中，Logback 记录订单日志。工作线程重新使用时，需要让它的日志带当前任务的请求号，并在任务完成或异常退出后恢复线程原有的 MDC。

Micrometer Context Propagation 在提交时捕获指定的 MDC 字段，任务执行时建立临时作用域。Logback 在记录事件时读取当前线程的字段，可用 `%X{shipmentRequestId}` 打印请求号。[Context Propagation 用途](https://docs.micrometer.io/context-propagation/reference/purpose.html) · [Logback MDC](https://logback.qos.ch/manual/mdc.html)

## 怎么使用

1. 项目引入 `io.micrometer:context-propagation:1.2.1`。示例用 Logback 1.5.38 作为 SLF4J 的实现。在请求入口把已有的请求号放入 `MDC.put("shipmentRequestId", requestId)`，处理完成后移除。
2. 使用 `Slf4jThreadLocalAccessor("shipmentRequestId")` 只登记需要跨线程传播的字段。把访问器放到应用初始化时创建的 `ContextRegistry`，再由 `ContextSnapshotFactory` 建立快照工厂。
3. 用 `ContextExecutorService.wrap(delegate, factory)` 包装现有 `ExecutorService`，需要携带请求号的任务从包装实例提交。检查后台真正写出的日志，核对任务结束后再提交一个独立任务的 MDC。[官方捕获与恢复示例](https://docs.micrometer.io/context-propagation/reference/usage.html) · [选定字段访问器](https://github.com/micrometer-metrics/context-propagation/blob/v1.2.1/context-propagation/src/main/java/io/micrometer/context/integration/Slf4jThreadLocalAccessor.java)

```java
var registry = new ContextRegistry()
        .registerThreadLocalAccessor(new Slf4jThreadLocalAccessor("shipmentRequestId"));
var snapshots = ContextSnapshotFactory.builder().contextRegistry(registry).build();
var contextualWorkers = ContextExecutorService.wrap(workers, snapshots);
contextualWorkers.submit(() -> logger.info("checking shipment stock"));
```

## 怎么运行和验证

准备 JDK 17，在仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/micrometer-mdc-executor/pom.xml clean test
```

真实 Logback appender 在工作线程中读取每个事件的 MDC。测试暂时拦住单线程池，先排入两个携带不同请求号的任务，再清除请求线程的字段并放行。后一个任务写完日志后故意抛出异常。工作线程原有的 `executionLayer=stock-pool` 在四条日志中都保留。

| 日志 | 实测的 `shipmentRequestId` |
| --- | --- |
| 直接提交的基线任务 | 无 |
| 包装提交的成功任务 | `shipment-101` |
| 包装提交且最终失败的任务 | `shipment-102` |
| 失败后直接提交的后续任务 | 无 |

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16、Micrometer Context Propagation 1.2.1 和 Logback 1.5.38 上实测。实验覆盖同进程的线程切换和一个已登记字段。服务间请求传播可参考 [OpenTelemetry Java 的 HTTP 链路](../otel-java-http-propagation/README.md)。[验证代码](src/test/java/io/github/middlewarelab/mdc/ShipmentLogContextTest.java)
