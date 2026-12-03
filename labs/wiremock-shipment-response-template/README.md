# WireMock 用响应模板模拟不同运单的承运商报价

发货服务查询承运商时，需要用不同的运单编号和服务级别验证调用方是否正确处理 JSON 返回值。WireMock 的响应模板可以从请求路径及查询参数取得这些值，让多条测试请求复用同一条匹配规则和同一份模板。

| 组件 | 在项目中的分工 |
| --- | --- |
| WireMock 请求匹配 | 识别报价路径，限制运单编号和服务级别的取值。 |
| WireMock 响应模板 | 用 Handlebars 从当前请求中读取匹配到的值，渲染报价 JSON。 |
| Java `HttpClient` | 向本地测试端口发送实际 HTTP 请求，读取状态和 JSON。 |

## 接入步骤

1. 用 `urlPathTemplate` 匹配 `GET /carrier/shipments/{shipmentId}/quote`。给 `shipmentId` 配置数字编号格式，用 `havingExactly` 要求 `service` 恰好出现一次，值为 `STANDARD` 或 `EXPRESS`。[WireMock 请求匹配](https://wiremock.org/docs/request-matching/)
2. 为这条规则添加 `response-template`。模板保持为固定的测试配置，请求参数经匹配后仅作为渲染数据。模板用 `request.path.shipmentId` 读取命名路径变量，用 `request.query.service.[0]` 读取查询值。比较服务级别时用索引后的字符串作为 `eq` 的输入。[WireMock 响应模板](https://wiremock.org/docs/response-templating/) · [实验代码](src/test/java/io/github/middlewarelab/wiremocktemplate/ShipmentResponseTemplateTest.java)
3. 用同一个本地服务查询不同运单，再核对 JSON 和请求日志。模板里的 120 和 45 分钟是用于验证客户端的固定测试数据。

模板的核心内容如下。

```handlebars
{
  "shipmentId": "{{request.path.shipmentId}}",
  "service": "{{request.query.service.[0]}}",
  "etaMinutes": {{#if (eq request.query.service.[0] 'EXPRESS')}}45{{else}}120{{/if}}
}
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络，从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/wiremock-shipment-response-template/pom.xml clean test
```

测试启动只绑定 `127.0.0.1` 的 WireMock 动态端口，注册一条匹配规则，实际发送三次请求并核对每次调用的日志。测试结束后关闭本地服务。

| 请求 | 实测响应 |
| --- | --- |
| `shipment-101`，`service=STANDARD` | HTTP 200 和对应的运单编号、`STANDARD`、`etaMinutes=120`。 |
| `shipment-202`，`service=EXPRESS` | HTTP 200 和对应的运单编号、`EXPRESS`、`etaMinutes=45`。 |
| `shipment-202`，`service=OTHER&service=EXPRESS` | HTTP 404。两个 `service` 值未匹配单值规则。 |

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 WireMock 3.13.2 上实测，1 项测试通过。两条成功响应均是 JSON，请求日志恰好三条，其中一条未匹配。实验验证的是本地 HTTP 模板及客户端收到的返回格式。

## 官方资料

- [WireMock 3.13.2 发行版](https://github.com/wiremock/wiremock/releases/tag/3.13.2) · [请求日志和验证](https://wiremock.org/docs/verifying/)
