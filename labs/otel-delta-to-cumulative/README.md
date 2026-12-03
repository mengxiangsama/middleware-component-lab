# OpenTelemetry Collector 将发货增量转为累计计数

发货服务每个周期只上报新发出的订单数时，两次连续上报可能是 2 单、3 单。需要累计计数的指标后端应收到 2 单、5 单。Collector 可以为同一个指标流保留状态，把增量转换为累计值，同时保留指标归属的仓库和每次上报的结束时间。

| 组件 | 在项目里的用法 |
| --- | --- |
| 应用的 OTLP 指标输出 | 每个周期发送一个单调 Sum，时间语义设置为 Delta，包含周期的起止时间和稳定的 `warehouse` 属性。 |
| Collector 的 `delta_to_cumulative` | 按指标流累计值，并让同一累计周期的点共用最初的开始时间。 |
| `otlp_http` 与指标后端 | 通过 OTLP HTTP 将累计计数发送至后端。实验使用本机接收器核对实际发出的 OTLP 数据。 |

## 接入步骤

1. 在 Collector Contrib 启用 [collector.yaml](collector.yaml) 中的 OTLP HTTP receiver、`delta_to_cumulative` processor 和 `otlp_http` exporter，将它们依次放入 `metrics` pipeline。
2. 让应用向 Collector 的 `/v1/metrics` 发送 Delta Sum，保留业务资源、采集作用域和仓库维度。本例使用同一个 `shipment.units` 指标、`shipment-worker` 服务和 `wh-shanghai` 仓库发送两次增量。
3. 将 exporter 的 `endpoint` 改为接收 OTLP 指标的后端基础地址。测试使用真实 OTLP 的 JSON Protobuf 编码，方便直接核对时间、属性和整数值。
4. 核对后端收到的语义为 Cumulative。连续窗口 `(T0, T1]`、`(T1, T2]` 的增量为 2 和 3，输出的窗口为 `(T0, T1]`、`(T0, T2]`，对应累计值为 2 和 5。

这个处理器在 Collector Contrib v0.166.0 中是 Alpha。累积状态位于单进程内存中。多实例接入时，同一指标流的连续点需要送到同一个处理实例。重启或超过 `max_stale` 后，先前的累计状态会失效。[官方处理器文档](https://raw.githubusercontent.com/open-telemetry/opentelemetry-collector-contrib/v0.166.0/processor/deltatocumulativeprocessor/README.md)

## 运行与验证

需要 Python 3 和 Collector Contrib v0.166.0。以下命令以 macOS ARM64 为例，校验并临时解压发行文件。从仓库根目录运行，或将其他平台的官方可执行文件路径传给同一个脚本。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  asset=otelcol-contrib_0.166.0_darwin_arm64.tar.gz
  release=https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v0.166.0

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' b7d9e47c0a09572eebc314ddebcea8773608bd3910d06164c57eb46bbc09adad "$asset" |
      shasum -a 256 -c
    tar -xzf "$asset" otelcol-contrib
  )
  python3 labs/otel-delta-to-cumulative/verify.py "$runtime_dir/otelcol-contrib"
)
```

脚本在回环接口启动 Collector 和 OTLP HTTP 接收器。Collector 就绪后，测试逐次发送两个真实的 OTLP 请求。接收器检查两个输出点的 Cumulative 语义、单调标志、整数累计值、原始结束时间、共同的开始时间和仓库属性。

```text
delta 2 (T0, T1] -> cumulative 2 (T0, T1] warehouse=wh-shanghai
delta 3 (T1, T2] -> cumulative 5 (T0, T2] warehouse=wh-shanghai
```

## 官方资料

- [Collector Contrib v0.166.0 发行文件](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0)
- [Collector OTLP HTTP exporter](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.166.0/exporter/otlphttpexporter/README.md)
- [OpenTelemetry 指标数据模型](https://opentelemetry.io/docs/specs/otel/metrics/data-model/)
- [OTLP HTTP JSON Protobuf 编码](https://opentelemetry.io/docs/specs/otlp/#json-protobuf-encoding)
