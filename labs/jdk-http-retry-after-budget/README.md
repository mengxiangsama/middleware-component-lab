# JDK HttpClient：按 Retry-After 等待，又不超出库存查询预算

## 这个组件在项目中解决什么问题

库存查询收到 429 或 503，服务端可能建议两秒后再来，也可能给出绝对时间。立刻重试会加剧限流；无限等待会拖长前台请求。需要同时满足“别在服务端建议时间前重试”和“整体预算内留够发下一次请求的时间”。

## 怎么使用

1. JDK HttpClient 发只读 GET，并在响应里读取 `Retry-After`。先排除[多条等待建议](#ambiguous-retry)。它可以是非负秒数，也可以是 HTTP 日期。演示解析常见的 RFC 1123 形式；若要完整兼容收到的 HTTP 日期，按规范再处理过时格式。日期用 UTC 计算，已过去的时间视为 0。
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

<a id="origin-clock"></a>

## 询价收到日期格式的 Retry-After，本机快 90 秒也别提前重发

**解决什么问题？** 只读运费询价返回 429，服务端让稍后再查。它用 HTTP 日期而非秒数。本机快 90 秒时，用「目标日期减本机时钟」会把仍需等待的请求当成可以立即发。

**怎么用？** 不允许补查的承运商仍只发一次。若合同允许、响应未经过会缓存或改写日期的代理、且已确认同一可信源生成 `Date` 与 `Retry-After`，应用可用两个服务端日期相减，收到响应后从头按这段时长等待。这可能比必要时间更长，但不因本机时钟快而提前。无可信日期就不自动补查；整秒格式不依赖 `Date`。两份头、非法值、负差值不自行猜。继续使用同一个单调时钟总截止，先留出末次调用预算，等待超预算时直接返回暂不可查，而不是缩短等待。真实出站还要重领额度、核对报价内容及换线路规则；造成下单的请求不走这个入口。

```sh
java --add-modules jdk.httpserver labs/jdk-http-retry-after-budget/VerifyClockSkew.java
```

[最小代码和回环测例](VerifyClockSkew.java) 只需 Java 21，使用标准库 HttpClient 与真实回环源站。2026-12-23 托管 Debian 13 x86_64 / OpenJDK 21.0.13.1：给对照组注入本机快 90 秒，直减为负；按同源日期仍等待 1–2 秒，第二次拿到 SKU-42 的 1850 分。500 毫秒预算或不信任日期时都只发一次；原等待预算例程也通过。未测真实代理、系统时钟校准、供应商、生产额度系统或慢响应体。 [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3) · [JDK HttpClient](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpClient.html)。

<a id="ambiguous-retry"></a>

## 限流响应里同时有 0 秒和 30 秒，怎样避免提前再打库存服务？

建议在[只读库存查询](../../docs/scenarios/inventory-read-availability.md#ambiguous-retry)的重试决策处检查全部值。[Verify.plan](Verify.java) 用 `allValues`，恰有一个值才继续解析。重复但相同也拒绝，这是本例的保守策略。单行 `0, 30` 无法解析为单个秒数或日期，也拒绝。不能简单按逗号拆分，合法日期也含逗号。

请求失败时不更新库存缓存，保留错误并跟踪重复来源。修正响应后由后续独立请求重新判断。若代理已自行重试或只转发第一条，调用方无法还原，应同时核对代理日志和源站计数。此逻辑不授权重发扣库存请求。

在仓库根用 JDK 21 及以上执行[回环测试](VerifyAmbiguous.java)，无需外部服务。

```sh
(
  set -eu
  cd labs/jdk-http-retry-after-budget
  out=$(mktemp -d)
  trap 'rm -r "$out"' EXIT
  javac --release 21 --add-modules jdk.httpserver -d "$out" Verify.java VerifyAmbiguous.java VerifyClockSkew.java
  for cls in Verify VerifyClockSkew VerifyAmbiguous; do
    java --add-modules jdk.httpserver -cp "$out" "$cls"
  done
)
```

2026-12-26，macOS 26.5 arm64、OpenJDK 25+36，真实回环 HttpServer 第二次请求固定返回 200。旧实现取首值，出现 `429 hints=[0, 30] hits=2 result=200`。修复后两轮末四行均为：

```text
429 hints=[0, 30] hits=1 result=429
503 hints=[30, 0] hits=1 result=503
429 hints=[0, 0] hits=1 result=429
503 hints=[0, 30] hits=1 result=503
```

前三行发送两个字段，末行是一个合并字符串。四例都没有提交等待计划。单值秒数、带逗号日期、超预算、非法值和 POST 回归通过。库存测试仅捕获等待计划，时钟偏移例程另验实际等待。未接真实库存系统、代理或并发限流服务。

[RFC 9110 §10.2.3 与示例](https://www.rfc-editor.org/rfc/rfc9110.txt) · [HttpHeaders API](https://docs.oracle.com/en/java/javase/25/docs/api/java.net.http/java/net/http/HttpHeaders.html) · [OpenJDK 25 源码](https://raw.githubusercontent.com/openjdk/jdk/jdk-25%2B36/src/java.net.http/share/classes/java/net/http/HttpHeaders.java)
