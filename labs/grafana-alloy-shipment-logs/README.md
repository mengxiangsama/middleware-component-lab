# Grafana Alloy 采集发货应用日志

发货应用已经把接单和发货事件写到日志文件时，可以用 Grafana Alloy 持续采集，再通过 Loki 接口集中接收。排查发货问题时，可以先按服务和仓库缩小范围，再在日志正文中搜索发货单号。

| 组件 | 在项目里的用法 |
| --- | --- |
| 发货应用 | 将事件逐行追加到现有日志文件，每行以换行符结束。发货单号保留在日志正文。 |
| Grafana Alloy | `loki.source.file` 读取文件并标记服务和仓库，`loki.relabel` 移除本机绝对路径标签，`loki.write` 把日志发送到 Loki。 |
| Grafana Loki | 以服务和仓库标签选择日志流，供运维检索。实验中的本机接收器实现 Loki 的写入协议，用于检查实际发送的标签和正文。 |

## 接入步骤

1. 在 [shipment.alloy](shipment.alloy) 的 `loki.source.file` 中指定应用日志的绝对路径，本例通过 `ALLOY_LAB_LOG_PATH` 传入。给这个采集目标设置稳定的 `service` 和 `warehouse` 标签。
2. 使用 `forward_to` 将文件采集、标签处理和写入组件依次连接。示例按服务和仓库归类，移除了自动添加的 `filename` 标签。
3. 将 `loki.write` 的 URL 指向可访问的 Loki 写入地址 `/loki/api/v1/push`。对接已有集群时，可在相同的 `endpoint` 中配置该集群所需的身份认证和 TLS。保留 Alloy 的存储目录，使文件读到的位置可以在进程重启后继续使用。
4. 写入一条可辨识的业务日志，在 Loki 中用 `{service="shipment-worker", warehouse="wh-shanghai"}` 选定日志流，再按发货单号检索。

## 运行与验证

需要 Go 1.24 或更高版本。以下命令以 macOS ARM64 为例，校验 Grafana Alloy v1.22.0 的官方发行包。使用其他系统时，可下载对应的官方发行文件并将本机可执行文件的绝对路径传给 `ALLOY_BIN`。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  asset=alloy-darwin-arm64.zip
  release=https://github.com/grafana/alloy/releases/download/v1.22.0

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' f7d758226b3c6d3dc05623c2f805ae1c7910b8caa5ab6790c9234d663161b071 "$asset" |
      shasum -a 256 -c
    unzip -q "$asset" alloy-darwin-arm64
    chmod +x alloy-darwin-arm64
  )
  ALLOY_BIN="$runtime_dir/alloy-darwin-arm64" \
    go -C labs/grafana-alloy-shipment-logs test -count=1 -v -timeout=45s
)
```

测试从空日志和新存储目录启动 Alloy，等待本机 `/-/ready` 返回成功后追加第一行，收到这行再追加第二行。本机接收器通过 Snappy 和 Loki 的 `PushRequest` 解码器读取两个 HTTP 写入请求，逐次核对相同的服务和仓库标签以及完整正文。测试在回环接口上运行，并用 `--disable-reporting` 关闭 Alloy 使用情况上报。

```text
Alloy ready with an empty temporary log and new positions directory
Loki push {service="shipment-worker", warehouse="wh-shanghai"} event=shipment_received shipment_id=S101
Loki push {service="shipment-worker", warehouse="wh-shanghai"} event=shipment_dispatched shipment_id=S102
```

## 官方资料

- [Grafana Alloy v1.22.0 发行文件](https://github.com/grafana/alloy/releases/tag/v1.22.0)
- [Alloy 文件日志采集](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.file/)
- [Alloy 日志标签处理](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.relabel/)
- [Alloy 日志写入配置](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.write/)
- [Loki 日志写入 API](https://grafana.com/docs/loki/latest/reference/loki-http-api/#ingest-logs)
