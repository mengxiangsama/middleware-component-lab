# JDK HttpClient：按 Retry-After 等待，又不超出库存查询预算

## 这个组件在项目中解决什么问题

库存查询收到 429 或 503，服务端可能建议两秒后再来，也可能给出绝对时间。立刻重试会加剧限流；无限等待会拖长前台请求。需要同时满足“别在服务端建议时间前重试”和“整体预算内留够发下一次请求的时间”。

## 怎么使用

1. JDK HttpClient 发只读 GET，并在响应里读取 `Retry-After`。它可以是非负秒数，也可以是 HTTP 日期。演示解析常见的 RFC 1123 形式；若要完整兼容收到的 HTTP 日期，按规范再处理过时格式。日期用 UTC 计算，已过去的时间视为 0。
2. 先以单调时间扣掉已经耗费的总时间，再给下一次请求预留网络时间；若建议等待时间大于剩余可等时间，本次不重试。不要把服务端建议从 30 秒截断到 4 秒就发送。演示给决策 6 秒剩余、保留 2 秒请求预算，最多再发一次；实际应有截止时间和重试次数约束。
3. 只对明确允许的操作重试，非法或缺少头部时由已选定的退避策略处理，本例直接保留错误状态。不要将 `Retry-After` 当成可以安全重发有副作用请求的证明。

从仓库根目录运行，需 JDK 21：

```sh
java --add-modules jdk.httpserver labs/jdk-http-retry-after-budget/Verify.java
```

| 首次响应 | 实测决策及源站请求次数 |
| --- | --- |
| GET 429，`Retry-After: 2` | 计划等 2 秒，重试一次，最后 200 |
| GET 503，绝对日期在 3 秒后 | 计划等 3 秒，重试一次，最后 200 |
| GET 429，建议 30 秒或非法头 | 不重试，源站只有一次请求 |
| POST 429，即使建议 2 秒 | 不自动重试，源站只有一次请求 |

Debian 13 x86_64、OpenJDK 21.0.13.1。实测 HTTP 响应和请求次数；本机夹具用固定时钟与捕捉等待计划来加速验证，没有实际等待相应秒数、登记生产库存或模拟跨主机时钟。与 [Bucket4j 服务端给出头部](../bucket4j-http-quota/README.md)互补，本篇处理客户端决策。

参考：[RFC 9110 Retry-After](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3) · [JDK HttpResponse 官方 API](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpResponse.html) · [OpenJDK 上游接口](https://github.com/openjdk/jdk21u/blob/master/src/java.net.http/share/classes/java/net/http/HttpResponse.java)
