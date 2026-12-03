# Apache HttpClient 5 按承运商路由限制连接池

报价服务共用一个 HTTP 客户端调用多家承运商。东仓上游变慢、连接一直被占用时，西仓上游仍要能接到请求。Apache HttpClient 5 连接池同时配置全局上限和每个路由上限，应用可以留出其他路由可用的容量。

| 组件 | 在项目中的用法 |
| --- | --- |
| 物流报价服务 | 复用一个 `CloseableHttpClient` 执行上游调用，设置连接申请等待和响应超时。 |
| PoolingHttpClientConnectionManager | 设置 `maxConnTotal` 与 `maxConnPerRoute`，并通过 `getStats(route)` 观察已租用、空闲和等待连接。 |
| 承运商 HTTP 端点 | 分别用独立的主机或端口标识。本例两个回环端口代表不同承运商，同一上游里的不同 URL 路径共享路由。 |

## 接入步骤

1. 引入 [`org.apache.httpcomponents.client5:httpclient5:5.6.5`](pom.xml)，用 `PoolingHttpClientConnectionManagerBuilder` 设置全局 2 和每路由 1。
2. 配置 `RequestConfig.setConnectionRequestTimeout` 作为等待连接的上限，再用 `setResponseTimeout` 限制等待响应。沿用持久连接时，通过响应处理器消费实体，调用完成后连接可以归还池。
3. 对照端点和 `HttpRoute` 查看连接指标。调整时同时考虑多个慢路由加起来可能占满全局额度的情况。

## 运行与验证

从仓库根目录用 JDK 17 运行。

```sh
./mvnw -B -ntp -f labs/httpclient5-carrier-route-pool/pom.xml clean test
```

[实验](src/test/java/io/github/middlewarelab/httpclientpool/CarrierRoutePoolTest.java) 启动两个本机 HTTP 服务。东仓端点暂停第一笔，测试等待连接管理器实际显示 1 条已租用和 1 条等待。西仓随后完成请求，此时东仓第二笔尚未抵达。放开东仓后，两笔请求依次返回 `east-1` 和 `east-2`，等待数回到 0。

## 官方资料

- [Apache HttpClient 5.6 连接管理](https://hc.apache.org/httpcomponents-client-5.6.x/connection-management.html)
- [PoolingHttpClientConnectionManager API](https://hc.apache.org/httpcomponents-client-5.6.x/current/httpclient5/apidocs/org/apache/hc/client5/http/impl/io/PoolingHttpClientConnectionManager.html)
