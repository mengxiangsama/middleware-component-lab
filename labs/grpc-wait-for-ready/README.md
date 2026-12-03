# gRPC Java Wait-for-Ready 在发货服务重启时等待查询

订单服务通过 gRPC 读取发货状态。一次滚动重启期间，发货后端可能暂时连不上。对可以短暂等待的查询，客户端启用 Wait-for-Ready，把尚未送达的 RPC 保留到连接恢复。给这次 RPC 设置 deadline，可以限制连接等待和服务处理合计占用的时间。

| 组件 | 在项目中的分工 |
| --- | --- |
| Protocol Buffers | 定义 `GetShipment` 的请求订单号和响应状态，生成 Java 消息与 Stub。[发货查询协议](src/test/proto/shipment.proto) |
| gRPC Java / Netty | 建立 HTTP/2 连接、报告通道状态，并根据 Stub 的 Wait-for-Ready 和 deadline 设置决定挂起或结束 RPC。 |

## 接入步骤

1. 在项目里引入 `grpc-stub`、`grpc-protobuf` 和适合的传输依赖。本实验用 `grpc-netty-shaded`，由 Maven 生成客户端和服务端代码。[实验 POM](pom.xml)
2. 复用指向发货服务的 `ManagedChannel`。业务调用按需要从 Stub 派生新配置。实验中通道已处于 `TRANSIENT_FAILURE` 时，默认 RPC 返回 `UNAVAILABLE`。启用 Wait-for-Ready 的调用会等待可用连接，预算用完时返回 `DEADLINE_EXCEEDED`。[Wait-for-Ready 行为](https://grpc.io/docs/guides/wait-for-ready/)
3. 根据接口延迟预算为单次读取设置 deadline。应用处理连接状态以外的 RPC 错误时，仍要依据服务返回码和业务语义决定如何处理。[gRPC deadline](https://grpc.io/docs/guides/deadlines/)

```java
var shipment = ShipmentQueryGrpc.newBlockingStub(channel)
        .withWaitForReady()
        .withDeadlineAfter(3, TimeUnit.SECONDS)
        .getShipment(ShipmentRequest.newBuilder().setOrderId("order-101").build());
```

## 运行与验证

需要 JDK 17+ 及可下载 Maven 依赖的网络。从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/grpc-wait-for-ready/pom.xml clean test
```

测试启动真实的 Netty gRPC 服务和客户端，监听地址均为 `127.0.0.1`，端口由系统动态分配。第一个用例读到订单的旧状态后停止服务，确认客户端通道进入 `TRANSIENT_FAILURE`，再比较两个调用。第二个用例使用独立通道与端口，始终不启动后端。

| 场景 | 验证结果 |
| --- | --- |
| 后端停止，默认调用有 5 秒预算 | 返回 `UNAVAILABLE`，早于 deadline。 |
| Wait-for-Ready 使用 8 秒预算 | 请求在后端启动前已经发起，前 150 毫秒保持等待。服务在原端口恢复后，原请求收到 `order-101` 的新状态 `SHIPPED`，恢复后的服务只接收一次请求。 |
| Wait-for-Ready 使用 500 毫秒预算，后端一直缺席 | 返回 `DEADLINE_EXCEEDED`，用时接近预算。 |

2026-12-03 在 macOS ARM64、JDK 17.0.16、gRPC Java 1.86.0 和 Protobuf Java 4.33.0 下，两次干净检出中的 2 项测试均通过。两次默认调用都在 1 毫秒以内返回，等待重启的调用分别用时 865 和 879 毫秒，后端一直缺席的调用分别在 518 和 507 毫秒到达 deadline。

实验使用回环明文连接，并禁用 RPC 重试，验证尚未送达的查询如何等待连接恢复。耗时受连接重拨和机器调度影响。[测试代码](src/test/java/io/github/middlewarelab/grpcready/WaitForReadyTest.java)

## 官方资料

- [gRPC Java v1.86.0 官方发行版](https://github.com/grpc/grpc-java/releases/tag/v1.86.0) · [Java Stub 设置](https://grpc.github.io/grpc-java/javadoc/io/grpc/stub/AbstractStub.html)
- [gRPC 通道连接状态](https://github.com/grpc/grpc/blob/master/doc/connectivity-semantics-and-api.md) · [Wait-for-Ready 规范](https://github.com/grpc/grpc/blob/master/doc/wait-for-ready.md)
