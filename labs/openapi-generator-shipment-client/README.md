# OpenAPI Generator + Java 生成发货状态客户端

## 项目中解决什么问题

运营服务调用发货服务时，客户端需要按双方约定的路径发送请求，并读取运单状态和包裹数。OpenAPI Generator 可以在 Maven 构建时把接口契约生成 Java 客户端和响应类型，业务代码直接调用生成的方法。

## 怎么一起用

1. 在 `src/main/openapi/shipment.yaml` 声明 `GET /shipments/{shipmentId}/status`，给操作指定 `getShipmentStatus`，定义 HTTP 200 的 `ShipmentStatus` 和 HTTP 404 的 `ShipmentError`。
2. 用 `org.openapitools:openapi-generator-maven-plugin:7.28.0` 在 `generate-sources` 阶段生成代码，选 `generatorName=java` 和 `library=native`。生成的客户端用 JDK `HttpClient` 发送请求，Jackson 处理 JSON。
3. 用 `ApiClient.updateBaseUri(...)` 设置实际服务地址，再调用 `ShipmentsApi#getShipmentStatus`。成功时直接读取生成的 `ShipmentStatus`。404 时从 `ApiException` 取得状态码和响应体，再反序列化成生成的 `ShipmentError`。

客户端和模型由 Maven 在 `target/generated-sources/openapi` 下生成并编译。提交源文件时保留 OpenAPI 契约、构建配置和测试。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/openapi-generator-shipment-client/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、OpenAPI Generator 7.28.0 实测，Java 客户端成功请求了 JDK HTTP Server 的本机动态端口。

| 请求 | 实测结果 |
| --- | --- |
| `GET /shipments/SHIP-42/status` | HTTP 200，运单状态 `READY`，包裹数 2 |
| `GET /shipments/SHIP-404/status` | HTTP 404，错误码 `SHIPMENT_NOT_FOUND` |

参阅 [OpenAPI Generator 7.28.0 发布说明](https://github.com/OpenAPITools/openapi-generator/releases/tag/v7.28.0)、[Maven 插件配置](https://openapi-generator.tech/docs/plugins/) 和 [Java 客户端生成器](https://openapi-generator.tech/docs/generators/java/)。
