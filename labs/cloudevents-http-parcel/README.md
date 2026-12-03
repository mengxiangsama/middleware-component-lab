# CloudEvents Go SDK 发送统一的包裹扫描事件

仓库扫描服务要把同一个包裹事件发给多个 HTTP 接收方时，可以用 CloudEvents 统一事件标识、来源、类型和业务数据。接收方用同一个解码入口处理 structured 与 binary 两种 HTTP 绑定，并在交给业务逻辑前检查必需字段。

| HTTP 模式 | 事件元数据放在哪里 | HTTP 请求正文 |
| --- | --- | --- |
| structured | JSON 信封中的 `id`、`source`、`type`、`specversion` | 完整 JSON 事件，业务数据在 `data` 中。Content-Type 为 `application/cloudevents+json`。 |
| binary | HTTP 头 `ce-id`、`ce-source`、`ce-type`、`ce-specversion` | 包裹业务 JSON。本文示例的 Content-Type 为 `application/json`。 |

## 接入步骤

1. 发送端用 Go SDK 构造 CloudEvents 1.0 事件，设置 `id`、`source`、`type`，再用 `SetData` 写入包裹号和仓库。
2. 用 `ContextWithTarget` 指向接收地址。按接收方的绑定约定，在发送上下文使用 `WithEncodingStructured` 或 `WithEncodingBinary`，然后调用 SDK 客户端的 `Send`。两种发送格式沿用同一个事件标识及业务数据。
3. 接收端调用 `NewEventFromHTTPRequest` 解码，再用 `Validate` 检查 CloudEvents 上下文，并按应用要求验证 `parcel_id` 和 `warehouse`。[接收端代码](parcel.go)
4. 接收成功返回 HTTP `204`。验证失败返回 `400`。需要识别重复事件时，可以用 `source` 和 `id` 作为事件标识。

## 运行与验证

实验使用 Go 1.24 和官方 CloudEvents Go SDK v2.16.2。从仓库根目录运行。

```sh
go -C labs/cloudevents-http-parcel test -count=1 -v -timeout=25s
```

测试向本机临时 HTTP 服务发送同一个 `parcel-101` 事件。两种模式的接收结果均包含相同的 ID、来源、类型、规范版本和业务字段。实验核对 structured 信封与 binary 的头部和正文，并发送一条缺少 `ce-id` 的请求，验证接收服务返回 `400`，事件没有交给业务消费。

```text
structured: application/cloudevents+json, id/source/type/data in body, parcel=parcel-101
binary: application/json, ce-id/source/type/specversion headers, parcel=parcel-101
missing ce-id: HTTP 400, no parcel event accepted
```

## 官方资料

- [CloudEvents Go SDK v2.16.2 发行说明](https://github.com/cloudevents/sdk-go/releases/tag/v2.16.2)
- [CloudEvents HTTP Protocol Binding](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/bindings/http-protocol-binding.md)
- [CloudEvents 事件上下文规范](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md)
- [CloudEvents Go SDK HTTP 解码 API](https://pkg.go.dev/github.com/cloudevents/sdk-go/v2/protocol/http#NewEventFromHTTPRequest)
