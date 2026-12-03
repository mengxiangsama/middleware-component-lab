# Armeria 在同一端口承载 HTTP 状态页和 gRPC 运单查询

## 在项目中解决什么问题

仓库服务已有 HTTP 运维地址，另一个内部服务希望用类型明确的 RPC 查询运单状态。Armeria 可以在一个监听端口保留原有 HTTP 路由，同时注册 gRPC 服务。运维工具仍使用 HTTP 请求，新调用方用 Protobuf 生成的客户端发起 gRPC 查询。[Armeria 服务端](https://armeria.dev/docs/server/basics/) · [Armeria gRPC](https://armeria.dev/docs/server/grpc/)

## 怎么接入

1. 引入 [POM](pom.xml) 里的 `com.linecorp.armeria:armeria-grpc:1.43.1`。在 [Protobuf 定义](src/main/proto/shipment_query.proto) 里声明 `GetShipment`，由 Maven 生成请求、响应和客户端。实现只读查询，根据运单 ID 返回状态，查无此单时返回 gRPC `NOT_FOUND`。[gRPC 服务定义](https://armeria.dev/docs/server/grpc/)
2. [ShipmentGateway](src/main/java/io/github/middlewarelab/armeria/ShipmentGateway.java) 用同一个 `Server.builder()` 注册 `GET /ops/status` 和 `GrpcService`。本实验绑定环回地址，选一个临时明文端口，HTTP 路由走 HTTP/1.1，gRPC 走 HTTP/2。部署时可以配置 TLS 监听，并确保代理有可用的 gRPC HTTP/2 路径。[监听端口](https://armeria.dev/docs/server/basics/)
3. 调用方分别用普通 HTTP 客户端请求 `/ops/status`，用生成的 `ShipmentQuery` 客户端调用 RPC。测试中 `h1c://` 和 `gproto+h2c://` 使用同一个主机和端口。[Armeria gRPC 客户端](https://armeria.dev/docs/client/grpc/)

## 怎么运行和验证

本实验使用 JDK 17。从仓库根目录运行，Maven 会按平台取得代码生成器并编译 Protobuf 文件。[Armeria 的 Java 环境要求](https://armeria.dev/docs/setup/#requirements)

```sh
./mvnw -B -ntp -f labs/armeria-http-grpc-shipment/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/armeria/ShipmentGatewayHttpTest.java) 在本机启动真实 Armeria 监听，用两种协议的客户端发送请求，结束后关闭客户端连接和服务器。

| 请求 | 核对结果 |
| --- | --- |
| HTTP/1.1 `GET /ops/status` | HTTP 200，响应为 `ok` |
| 同一端口用 gRPC 查询 `shipment-101` | 运单号为 `shipment-101`，状态为 `packed` |
| 同一端口用 gRPC 查询未知运单 | gRPC `NOT_FOUND` |

在 macOS ARM64、JDK 17.0.16 和 Armeria 1.43.1 上实测通过。[Armeria 1.43.1 发布记录](https://github.com/line/armeria/releases/tag/armeria-1.43.1)
