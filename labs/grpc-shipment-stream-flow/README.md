# gRPC + Java 按客户端处理进度接收发货流

仓库服务通过 gRPC 返回一批发货更新。客户端收到一条就要先写入本地处理队列，再接下一条。Java gRPC 客户端可以关闭自动请求模式，通过 `request(n)` 指定下一批允许交给 `onNext` 的消息数量。[gRPC 流控](https://grpc.io/docs/guides/flow-control/) · [ClientCallStreamObserver](https://grpc.github.io/grpc-java/javadoc/io/grpc/stub/ClientCallStreamObserver.html)

| 组件 | 分工 |
| --- | --- |
| Protocol Buffers | 定义按仓库查询的请求，以及返回持续消息的服务端流。 |
| gRPC 服务端 | 提交发货记录给网络传输层，并标记发送结束。 |
| gRPC Java 客户端 | 为入站消息提供配额，在完成当前记录的消费后请求更多。 |

## 怎么接入

1. 在 [Proto 文件](src/test/proto/warehouse_updates.proto) 定义一个请求、多个响应的 RPC，用 Maven 在测试编译期生成客户端和服务端代码。
2. 客户端实现 `ClientResponseObserver`。在 `beforeStart` 中保存回传的 `ClientCallStreamObserver`，调用 `disableAutoRequestWithInitial(1)`，允许第一条响应进入 `onNext`。
3. 本地处理允许接收后续记录时调用 `request(1)`。实验由测试线程提供下一条配额。应用接收数量由入站流控约束，服务端写入和传输缓冲有各自的边界。[gRPC Java 1.86.0](https://github.com/grpc/grpc-java/releases/tag/v1.86.0)

## 怎么运行和验证

准备 JDK 17、Maven Wrapper 和可下载依赖的网络，从仓库根目录运行。测试在本机随机回环端口启动真实 Netty gRPC 服务端和客户端。[验证步骤](src/test/java/io/github/middlewarelab/grpcflow/ShipmentFlowControlTest.java)

```sh
./mvnw -B -ntp -f labs/grpc-shipment-stream-flow/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16、gRPC Java 1.86.0 和 Protobuf 4.33.0 上实测。

| 阶段 | 实测结果 |
| --- | --- |
| 服务端提交三条消息，客户端初始额度为 1 | 应用只收到 `SHIP-101`。 |
| 客户端第一次调用 `request(1)` | 应用收到 `SHIP-102`，第三条继续等待。 |
| 客户端第二次调用 `request(1)` | 应用收到 `SHIP-103`，随后收到完成通知。 |

保留客户端自动请求的对照会在测试尚未申请下一条时收到第二条，手动配额断言按预期失败。
