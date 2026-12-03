# Spring HTTP Service Client + Jackson 查询发货轨迹

订单服务要查物流状态时，可以把承运商接口定义成 Java 接口。Spring 根据注解生成客户端代理，负责构造 HTTP 请求，Jackson 把承运商返回的 JSON 转成业务对象。调用处可以区分运单没有轨迹和承运商服务暂时不可用。

## 怎样接入

1. 引入 Spring Framework 7.1.0 的 `spring-web` 和 `spring-context`，以及 Jackson 3 的 `jackson-databind`。本例直接使用 Spring Framework。
2. 在 [ShipmentTrackingClient](src/main/java/io/github/middlewarelab/tracking/ShipmentTrackingClient.java) 上用 `@HttpExchange` 声明公共路径和期望响应类型，用 `@GetExchange` 声明查询方法。三个参数通过 `@PathVariable`、`@RequestParam` 和 `@RequestHeader` 分别写到运单路径、仓库查询参数和请求追踪头。
3. 通过 [ShipmentTrackingClients](src/main/java/io/github/middlewarelab/tracking/ShipmentTrackingClients.java) 用配置里的承运商地址构建 `RestClient`。先设连接和读取超时，再由 `RestClientAdapter` 和 `HttpServiceProxyFactory` 生成代理。应用启动时创建客户端，订单服务复用后调用 `lookup(shipmentId, warehouse, requestId)`。
4. 按本例承运商的 API 约定，`defaultStatusHandler` 只把 404 转为 `TrackingNotFoundException`，业务可据此显示暂无轨迹。503 保留 Spring 默认异常、HTTP 状态和响应体，可交给调用方执行暂不可用的处理策略。

## 运行验证

在仓库根目录用 JDK 17 执行。测试通过真实 HTTP 访问测试内启动的本机承运商服务，使用随机端口。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/spring-http-service-client-shipment/pom.xml clean test
```

| 承运商返回 | 实测结果 |
| --- | --- |
| 200 | 服务端收到 `GET /api/tracking/SHIP-101?warehouse=east`、`X-Request-Id: REQ-101` 和 `Accept: application/json`，客户端取得 `TrackingStatus[shipmentId=SHIP-101, warehouse=east, state=IN_TRANSIT]` |
| 404 | 抛出 `TrackingNotFoundException`，保留 `/api/tracking/SHIP-404?warehouse=east` 对应的请求 URI |
| 503 | 抛出 `HttpServerErrorException.ServiceUnavailable`，状态为 503，响应体为 `carrier unavailable` |

## 官方资料

- [Spring Framework 7.1.0](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0) · [Spring Framework JDK 支持范围](https://github.com/spring-projects/spring-framework/wiki/Spring-Framework-Versions#jdk-version-range)
- [HTTP Service Client](https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-http-interface) · [RestClient 错误处理](https://docs.spring.io/spring-framework/reference/integration/rest-clients.html#rest-restclient-error-handling)
- [Jackson Databind 官方仓库](https://github.com/FasterXML/jackson-databind)
