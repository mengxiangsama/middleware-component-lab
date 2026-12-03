# OpenTelemetry Collector 尾采样保留错误链路

发货服务接单成功，承运商调用却在子跨度报错时，排障需要看到整条链路，包括成功的入口跨度。把应用的跨度发给 OpenTelemetry Collector Contrib，由 `tail_sampling` 按 Trace ID 收集并判定。只要同一条链路中有跨度标记为 `ERROR`，这条链路已收集的成功和失败跨度一起进入导出端。健康请求多时，这种策略可以减少链路存储量。

| 组件 | 在项目中的分工 |
| --- | --- |
| OpenTelemetry SDK 或自动插桩 | 跨服务传播 Trace Context，记录错误状态并通过 OTLP 上报跨度。 |
| Collector Contrib | 接收不同批次的跨度，按 Trace ID 暂存，用 `status_code` 策略决定整条链路是否保留。 |
| `debug` exporter / Grafana Tempo | 实验用 `debug` 打印保留的跨度。接入 Tempo 后，可根据 Trace ID 查询采样结果。 |

## 接入步骤

1. 在应用中启用 OTLP 导出，把 OTLP/HTTP traces 发到 Collector 的 `/v1/traces`。跨服务使用同一个 Trace ID，子跨度指向调用链上的父跨度。可先运行 [Java HTTP 链路传播](../otel-java-http-propagation/README.md)。
2. 确保应用标记业务上要排查的失败。Java 手动埋点可在失败的跨度结束前调用 `span.setStatus(StatusCode.ERROR)`。对于需要由 Collector 决定去留的流量，上游 SDK 需记录和上报相应跨度，应用侧已舍弃的跨度无法在 Collector 恢复。
3. 在 traces pipeline 中启用 `tail_sampling`。本例设置 `sampling_strategy: trace-complete`、`decision_wait: 4s`、`num_traces: 100`，并用一条 `status_code` 策略匹配 `ERROR`。[Collector 实验配置](collector.yaml)
4. 项目使用 Tempo 时，将 traces pipeline 的导出端换为 `otlp_grpc/tempo`，`endpoint` 填写 Tempo 的 OTLP/gRPC 接收地址。链路的服务名、父子关系和错误跨度可在 Tempo 一起查询。[Collector 转发到 Tempo](../otel-collector-tempo/README.md)

## 运行与验证

准备 Python 3.8+ 和 Collector Contrib v0.166.0。从发行页下载适合当前系统的归档并按对应文件的 SHA-256 校验。以下是 macOS ARM64 的下载与校验命令，在用于存放工具的目录执行。[官方发行页](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0)

```sh
release=https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v0.166.0
archive=otelcol-contrib_0.166.0_darwin_arm64.tar.gz
curl -fLO "$release/$archive"
curl -fLO "$release/$archive.sha256"
printf '%s  %s\n' "$(cat "$archive.sha256")" "$archive" | shasum -a 256 -c -
tar -xzf "$archive"
./otelcol-contrib --version
```

在仓库根目录执行验证。已将 `otelcol-contrib` 加入 `PATH` 时可以省略 `--collector` 参数。

```sh
python3 labs/otel-tail-sampling-errors/verify.py --collector /path/to/otelcol-contrib
```

脚本在两个随机回环端口启动 Collector 和内部指标接口，通过三次独立的 OTLP/HTTP 请求发送三个跨度，最后关闭进程。顺序为成功的发货根跨度、独立的健康请求、同一发货链路的错误子跨度。最后一个跨度在采样等待窗口关闭前送达。

2026-12-03 在 macOS ARM64 实测 Collector Contrib 0.166.0。OTLP 接收三个跨度。内部指标 `otelcol_processor_tail_sampling_global_count_traces_sampled` 给出一次 `sampled` 和一次 `not_sampled`。Debug exporter 只输出两个跨度，成功的发货根跨度和承运商错误子跨度使用同一个 Trace ID，子跨度的 Parent ID 与根跨度 ID 一致。健康请求的 Trace ID 未出现在输出中。

在自己的应用里试用时，从仓库根目录单独启动 Collector。对于读取标准 OpenTelemetry 环境变量的应用，将 `OTEL_EXPORTER_OTLP_TRACES_PROTOCOL` 设为 `http/protobuf`，将 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` 设为 `http://127.0.0.1:14318/v1/traces`。Collector 的 `/metrics` 在 `18888` 端口。[OTLP 导出端环境变量](https://opentelemetry.io/docs/languages/sdk-configuration/otlp-exporter/)

```sh
LAB_OTLP_HTTP_ENDPOINT=127.0.0.1:14318 LAB_METRICS_PORT=18888 \
  /path/to/otelcol-contrib --config labs/otel-tail-sampling-errors/collector.yaml
```

## 多实例和容量

多实例部署时，同一 Trace ID 的跨度需路由到同一台采样 Collector。可用前置 Collector 的 `load_balancing` exporter 按 `routing_key: traceID` 路由，再由后置 Collector 决定是否采样。结合长请求、SDK 批量发送延迟和流量峰值配置 `decision_wait` 与 `num_traces`，并关注缓冲区过早淘汰。迟到的跨度可能无法改变既有采样决定。实验验证范围是单进程、错误保留策略和本地 debug 导出。[Collector Contrib v0.166.0 负载均衡 exporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/v0.166.0/exporter/loadbalancingexporter)

## 官方资料

- [Collector Contrib v0.166.0 尾采样策略与多实例部署](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/v0.166.0/processor/tailsamplingprocessor)
- [Collector Contrib v0.166.0 尾采样指标说明](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.166.0/processor/tailsamplingprocessor/documentation.md#otelcol_processor_tail_sampling_global_count_traces_sampled)
- [Collector 内部遥测配置](https://opentelemetry.io/docs/collector/internal-telemetry/) · [Java Span API](https://opentelemetry.io/docs/languages/java/api/#span)
