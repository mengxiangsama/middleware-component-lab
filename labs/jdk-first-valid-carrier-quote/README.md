# JDK CompletableFuture：首个结束的询价不一定能用

## 这个组件在项目中解决什么问题

结算允许使用任一承运商的有效报价。A 很快回 503，C 虽回 200 却返回另一购物车的报价，B 最后给出当前购物车 ¥17.49。若直接用 `anyOf`，首个异常就会结束整页，即使 B 之后仍在同一截止时间内。这里把首个**通过业务校验**的结果交给结算，而不是首个 HTTP 响应。业务若要选最低价或展示各家报价，应在截止前收集多个可用结果，而不是抢首个。

## 怎么使用

1. JDK 21 自带 HttpClient、CompletableFuture，无第三方依赖。在结算入口创建一次绝对单调截止时间并同时发起只读询价。示例用回环 HTTP 和简化正文 `basket-7:1749`。实际项目要校验当前会话/购物车、承运线路、币种、报价金额、报价有效期及授权边界。
2. 每条线路先把 HTTP 非 200、错购物车、坏金额转成失败；合法 0 分不等于失败。把 Future 传给 [firstValid](Verify.java)。只有通过校验的报价才可完成结果；一条失败不拦其他线路，全部失败才提早报告无可用价，超过统一截止时间则返回超时。多个回调同时可用时得到先完成聚合的一个，不保证按服务端时间排序。
3. 业务消费聚合结果，不把失败当成免费运费。超时后同一个 Future 不会被晚到响应改写。聚合超时**不会**取消底层请求；保留每路线超时、线程和连接上限，另行选择是否取消并处理失败原因。不要把该方案用于重发创建运单等写操作。

```java
long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(500);
// 先设截止时间，再同时发起并校验各线路。
var quote = firstValid(List.of(a, b, c), deadline);
```

## 怎么核对结果

```sh
java --add-modules jdk.httpserver labs/jdk-first-valid-carrier-quote/Verify.java
```

OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1 实测：

- A 的 503 令 `anyOf` 异常结束。C 的 HTTP 200 但购物车错配被拒，聚合继续等待 B，返回 1749 分。
- 两条都失败时报告无可用报价；整页到期先返回超时。D 的 0 分回包随后到达，不能改写旧结果。同条件重新询价得到合法 0 分。
- 使用真实回环 HTTP 与可控顺序，未连接承运商、未部署 Spring 或验证取消传播、并发压测与挂起线程释放。

[Java 21 CompletableFuture API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) · [OpenJDK CompletableFuture 测试](https://github.com/openjdk/jdk21u/blob/master/test/jdk/java/util/concurrent/tck/CompletableFutureTest.java)
