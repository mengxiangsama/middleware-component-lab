# WireMock + Java HttpClient 运单申请重试

## 在项目中解决什么问题

发货服务调用承运商的 `POST /waybills` 申请运单。接口暂时返回 `503` 时，客户端按约定重试一次，并继续携带原来的幂等键和订单内容。用 WireMock 在本地重现失败、恢复和参数错误，再核对 Java 客户端实际发出的请求。

## 怎么使用

1. 在测试依赖中加入 `org.wiremock:wiremock:3.13.2`。启动绑定到 `127.0.0.1` 的 WireMock 服务，让它选择可用端口，测试结束后关闭。把动态分配的基地址交给发货客户端。[Maven 依赖](pom.xml) · [Java 启动方式](https://wiremock.org/docs/java-usage/)
2. 为 `POST /waybills` 按方法和路径匹配预设响应。用 Scenario 让初始状态返回 `503` 并切换状态，下一次匹配同一接口时返回 `201` 和运单号 `WB-101`。[请求匹配](https://wiremock.org/docs/request-matching/) · [场景状态](https://wiremock.org/docs/stateful-behaviour/)
3. 让 Java `HttpClient` 发送实际 HTTP 请求，每次请求设为 5 秒超时。第一次得到 `503` 时复用同一请求，只重试一次。其他响应交给调用方处理。[发货客户端](src/main/java/io/github/middlewarelab/wiremock/ShipmentClient.java)
4. 从 WireMock 的请求日志核对全部调用。检查收到的请求数量、方法和路径，并逐次核对 JSON `{"shipmentId":"shipment-101"}` 和请求头 `Idempotency-Key: shipment-101`。[集成测试](src/test/java/io/github/middlewarelab/wiremock/ShipmentClientTest.java) · [请求日志](https://wiremock.org/docs/verifying/)

写接口的自动重试依赖承运商支持同一幂等键的重放语义。这个实验验证发货客户端按约定传递请求和处理响应。承运商如何保存幂等键以及重放时是否复用原运单，需对其测试环境另做验证。[HTTP 重试语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2)

## 怎么运行和验证

准备 JDK 17，从仓库根目录运行。JUnit 会启动本地 WireMock HTTP 监听器并运行以下场景。

```sh
./mvnw -B -ntp -f labs/wiremock-shipment-retry/pom.xml clean verify
```

| WireMock 响应顺序 | 实际 HTTP 请求数 | 客户端结果 |
| --- | --- | --- |
| `503 → 201` | 2 | 收到 `WB-101`，两次请求的幂等键和请求体相同。 |
| `400` | 1 | 将参数错误交给调用方。 |
| `503 → 503` | 2 | 一次重试仍失败，停止发送并返回最后一次响应。 |

2026-12-01 在 macOS 26.5 ARM64、OpenJDK 17.0.16 和 WireMock 3.13.2 上实测，3 项测试通过。每个场景均从实际请求日志核对了调用次数、原始 JSON 和幂等键。

## 官方资料

- [WireMock 3.13.2 发行记录](https://github.com/wiremock/wiremock/releases/tag/3.13.2) · [上游 Scenario 集成测试](https://github.com/wiremock/wiremock/blob/3.13.2/src/test/java/com/github/tomakehurst/wiremock/ScenarioAcceptanceTest.java)
