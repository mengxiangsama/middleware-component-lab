# OpenTelemetry Java SDK：短时发货任务退出前先结束 Span 再导出

**解决什么问题：**对账任务只跑几秒，批量处理器尚未到定时刷出时刻，进程就可能结束。记录了 Span 不代表它已经结束或导出。预期先结束业务 Span，有限等待 SDK 主动刷新，再正常关闭该进程自己创建的 Provider。

**怎么使用：**业务阶段在 `finally` 等可靠路径调用 `span.end()`；需要在退出前诊断时用 `forceFlush()` 并检查其完成状态。最后结束仍在进行的 Span、调用 `shutdown()` 等待有限时间，并记清超时。库或 Web 请求不能每次关掉整个应用共用的 SDK。

1. 准备 JDK 21、curl，仓库根运行 `sh labs/otel-shipment-export-flush/verify.sh`。下载隔离的 OpenTelemetry Java SDK 1.68.0。
2. 真实 `BatchSpanProcessor` 设定长定时周期，内存接收器最初为 0。主动刷出只能看到已结束的 load 和 pack，未结束的 dispatch 不导出。
3. 后来结束 dispatch 并执行 shutdown，接收端最终收到三条，导出器也被关闭。实际部署需要另外检查 Collector/后端是否收到与持久化；SDK 返回成功不能代替远端回执。

Debian 13 / OpenJDK 21.0.13.1 / OpenTelemetry Java 1.68.0；只验证 SDK 和本地接收函数、正常关闭路径。不测试 OTLP 网络、强杀、积压丢弃或 exporter 请求重试。

[OpenTelemetry Trace SDK ForceFlush](https://opentelemetry.io/docs/specs/otel/trace/sdk/#forceflush) · [v1.68.0 BatchSpanProcessor 实现](https://github.com/open-telemetry/opentelemetry-java/blob/v1.68.0/sdk/trace/src/main/java/io/opentelemetry/sdk/trace/export/BatchSpanProcessor.java)
