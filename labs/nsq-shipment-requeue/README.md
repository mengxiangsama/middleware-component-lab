# NSQ 延迟重试发货消息

发货消费者提交运单时，承运商接口可能暂时不可用。可以把当前消息交回 NSQ 等待下一次投递，让同一个发货消费者在等待期间处理其他订单。本例模拟 `shipment-101` 第一次调用失败、第二次成功，并在其等待期间确认 `shipment-102`。

| 组件 | 在项目里的用法 |
| --- | --- |
| `nsqd` | 接收发货消息，保存等待重投的消息，通过 TCP 向订阅者投递。HTTP 统计接口用于观察队列状态。 |
| `go-nsq` | 生产者向 `shipment-events` 发布消息，消费者在 `shipment-worker` channel 上处理消息。 |
| 发货业务 | 对暂时失败的消息调用 `RequeueWithoutBackoff`，让这条消息延迟重投。处理成功后调用 `Finish`。 |

## 接入步骤

1. 生产端发布包含发货单号的事件。订阅端连接 `nsqd`，指定 topic 和 channel。验证使用一个消费者，`MaxInFlight=1`。
2. 需要根据业务结果决定如何响应时，先调用 `DisableAutoResponse`。承运商接口暂时失败时，调用 `RequeueWithoutBackoff(3 * time.Second)` 发送 `REQ`，使当前消息延迟重投。这个方法保留消费端处理其他消息的能力。
3. 从 `Message.Attempts` 读取投递次数。示例把客户端上限设为两次投递，把客户端重投延迟上限设为 3 秒。第二次收到 `shipment-101` 并处理成功后，调用 `Finish` 发送 `FIN`。
4. 以发货单号作为幂等键，避免重新投递时重复创建运单。持续失败的消息可以交给应用的失败处理逻辑，记录到数据库或单独的人工处理队列。

## 运行与验证

需要 Go 1.24 或更高版本。下面以 macOS ARM64 为例，校验 NSQ v1.3.0 发行包，再用 go-nsq v1.1.0 运行集成测试。其他平台可从官方安装页选用对应版本，将 `nsqd` 的绝对路径传给 `NSQD_BIN`。

```sh
(
  set -eu
  runtime_dir=$(mktemp -d)
  trap 'find "$runtime_dir" -depth -delete' EXIT
  dist=nsq-1.3.0.darwin-arm64.go1.21.5
  asset="$dist.tar.gz"
  release=https://github.com/nsqio/nsq/releases/download/v1.3.0

  curl -fsSL "$release/$asset" -o "$runtime_dir/$asset"
  (
    cd "$runtime_dir"
    printf '%s  %s\n' 267f72b83f8fd385032047329018e8781c2bfe20d0a1e667c5c4312e4608cd23 "$asset" |
      shasum -a 256 -c
    tar -xzf "$asset" --strip-components 2 "$dist/bin/nsqd"
  )
  NSQD_BIN="$runtime_dir/nsqd" go -C labs/nsq-shipment-requeue test -count=1 -v -timeout=40s
)
```

测试启动一个独立的 `nsqd`，TCP 和 HTTP 都使用本机回环接口上的临时端口。收到第一次 `REQ` 后，测试通过 `/stats` 等到延迟队列记录一条消息，再发布 `shipment-102`。正常单完成时，broker 仍记录一条延迟消息。随后收到重投的 `shipment-101`，它的消息 ID 和正文保持一致。两次 `FIN` 后，broker 统计显示两条消息、一条重投，待处理和处理中的消息都已清空。

```text
REQ shipment-101 carrier=STANDARD attempts=1
broker deferred=1 requeued=1
FIN shipment-102 carrier=STANDARD attempts=1
broker deferred=1 after the healthy FIN
FIN shipment-101 carrier=STANDARD attempts=2
broker messages=2 requeued=1 deferred=0 in_flight=0 depth=0 timeouts=0
```

## 官方资料

- [NSQ v1.3.0 发行文件](https://github.com/nsqio/nsq/releases/tag/v1.3.0)
- [NSQ TCP 协议的 REQ 和 FIN](https://nsq.io/clients/tcp_protocol_spec.html#req)
- [nsqd HTTP API 和统计项](https://nsq.io/components/nsqd.html)
- [go-nsq 消息响应 API](https://pkg.go.dev/github.com/nsqio/go-nsq@v1.1.0#Message)
