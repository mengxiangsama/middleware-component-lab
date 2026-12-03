# gRPC Java + grpcurl 发现并查询运单服务

## 项目中解决什么问题

联调环境需要确认 gRPC 端口部署了哪个运单接口，以当前服务的契约测试一次查询。启用 gRPC Server Reflection 后，`grpcurl` 可以从运行中的服务器获取服务、方法和消息描述，用 JSON 构造 gRPC 请求。排查人员只需连接地址和工具即可发现接口，也能核对部署版本支持的字段。

## 怎么一起用

1. 用项目的 `shipment_status.proto` 生成 Java 服务定义，实现只读 `GetStatus`。Maven 配置使用 gRPC Java 1.86.0 和 Protobuf 4.33.0。
2. 在需要提供反射的服务实例引入 `io.grpc:grpc-services:1.86.0`，向同一个服务器注册 `ProtoReflectionServiceV1.newInstance()` 和业务服务。示例监听 `127.0.0.1`，客户端通过本机明文 HTTP/2 连接。反射会提供部署接口的描述，是否启用可以按环境决定。
3. 使用官方发布的 `grpcurl` 1.9.4。通过 `list` 查服务，`describe` 查方法和消息，再执行实际 RPC。下面的客户端命令可在没有 `.proto` 或描述符文件的目录运行。 [grpcurl 安装及用法](https://github.com/fullstorydev/grpcurl#installation) · [1.9.4 发布及校验和](https://github.com/fullstorydev/grpcurl/releases/tag/v1.9.4)

## 运行与验证

将 `grpcurl` 放在 `PATH`，或在跑测试时用 `GRPCURL` 指定它的绝对路径。在仓库根目录使用 JDK 17 执行，测试自己申请空闲本机端口，并在结束后关闭服务。

```bash
./mvnw -B -ntp -f labs/grpc-shipment-reflection/pom.xml clean test
```

也可以手动启动，下面以 50051 端口为例。

```bash
./mvnw -B -ntp -f labs/grpc-shipment-reflection/pom.xml compile exec:java -Dexec.args=50051
```

看到 `Listening on 127.0.0.1:50051` 后，在另一个终端执行。

```bash
grpcurl -plaintext 127.0.0.1:50051 list
grpcurl -plaintext 127.0.0.1:50051 describe middlewarelab.shipment.v1.ShipmentStatusService
grpcurl -plaintext -d '{"shipment_id":"SHP-42"}' 127.0.0.1:50051 middlewarelab.shipment.v1.ShipmentStatusService/GetStatus
```

查询结果如下。按 Ctrl+C 停止服务器。

```json
{
  "shipment_id": "SHP-42",
  "status": "READY"
}
```

在 macOS ARM64、OpenJDK 17.0.16、gRPC Java 1.86.0 和 grpcurl 1.9.4 实测两项通过。开启反射时从空的客户端目录列出运单服务、查到 `GetStatus` 并取得 `READY`。关闭反射时 `grpcurl list` 明确报服务器不支持反射，同一实例仍能响应已生成 Java stub 发出的查询。

参阅 [gRPC Server Reflection 指南](https://grpc.io/docs/guides/reflection/)、[gRPC Java 反射示例](https://github.com/grpc/grpc-java/tree/v1.86.0/examples/example-reflection) 和 [gRPC Java 1.86.0 发布说明](https://github.com/grpc/grpc-java/releases/tag/v1.86.0)。
