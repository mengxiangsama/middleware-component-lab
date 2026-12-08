# OpenTelemetry Java ParentBased：有 Trace ID，但下游没有导出跨度

## 这个组件在项目中解决什么问题

发货接口日志明明带了 Trace ID，查询链路却看不到仓库子跨度。上游传来的 W3C Trace Context 可以合法地带着未采样标记；下游使用默认类的 ParentBased 策略时，会尊重上游决定。关联 ID 正确和产生可供导出的跨度是两件事。

## 怎么使用

1. 先确认 `traceparent` 能成功提取，并区分 Trace ID、父跨度标识和已采样标记。示例 SDK 显式用 `Sampler.parentBased(Sampler.alwaysOn())`：AlwaysOn 是没有父跨度时的根策略，不是覆盖所有远端父决定。
2. 通过测试采样和不采样两条合成链路，分别检查 `Span.isRecording()`、Trace ID 一致性和导出器实际收到的项。如果要调整采样，从受控入口统一配置与容量预算入手；不要为了“找回链路”就随意丢弃远端父上下文另起根，那会改变关联。Collector 的尾采样也不能恢复 SDK 从未发出的跨度。
3. [实验](Verify.java)使用 Java SDK 的同步处理器和独立内存导出器，不需要 Collector 或网络监听。需 JDK 21、curl 和 sha256sum。

```sh
sh labs/otel-java-parent-sampling-warehouse/verify.sh
```

Debian 13 x86_64 / OpenJDK 21.0.13.1 / OpenTelemetry Java 1.68.0 实跑：合成远端标记 00，有有效 Trace ID，但子跨度不记录、不导出；标记 01，保持 Trace ID 与 parent span ID 并导出；无父对照被记录但另有 Trace ID。只验证本机 SDK，不推断生产采样比例、远程采集器或真实丢失原因。

[OpenTelemetry ParentBased 规范](https://opentelemetry.io/docs/specs/otel/trace/sdk/#parentbased) · [Java 1.68.0 Sampler](https://github.com/open-telemetry/opentelemetry-java/blob/v1.68.0/sdk/trace/src/main/java/io/opentelemetry/sdk/trace/samplers/Sampler.java) · [W3C Trace Flags](https://www.w3.org/TR/trace-context/#trace-flags)
