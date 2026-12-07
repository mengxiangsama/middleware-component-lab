# JDK CompletableFuture：热点报价共享回源，超时按请求隔离

**解决什么问题**：两个请求共享一次热点商品回源。先来的请求只愿等 40 毫秒，不能因此让另一个还愿意等的请求也拿不到报价。在共享 future 上直接调用 `orTimeout` 会改变它本身。

**怎么使用**：把源请求持有的 future 留在服务内部。向每个调用方返回独立的 `shared.copy().orTimeout(callerBudget, unit)`；客户端断开时取消的是副本。实际 HTTP/数据库请求还要配置自己的共享工作预算与退出路径。实验只需要 JDK 21：

```bash
java labs/jdk-shared-quote-deadline/Verify.java
```

## 接入合并查价

1. 同一 SKU 和足够区分业务结果的维度使用独立共享键。回源一方完成内部 future；对外只交付副本，不把可修改的内部 future 暴露给每个请求。
2. 在副本上处理调用方等待预算、取消或降级。短预算过期后返回该接口定义的超时状态，不影响其他请求接收相同回源的新版本。
3. 服务仍应给真正回源、并发和在途表设置独立上限；副本超时不等于底层 I/O 已关闭，也不代表入库失败。回源结束时清掉对应在途项，避免旧请求删除后来者放入的新项。本例只验证 future 状态，不实现缓存或连接管理。

```java
CompletableFuture<Quote> forCaller =
    sharedQuote.copy().orTimeout(callerBudgetMillis, TimeUnit.MILLISECONDS);
```

## 核对结果

直接在共享 future 上设置 40 毫秒超时，短调用和另一等待者都失败，后来完成共享结果返回 false。对短请求的副本设同样超时，取消另一个独立副本后，共享结果仍可完成。较耐心的请求收到 SKU-42、1190 分、版本 28，已超时的调用仍是超时。采用真实 JDK 完成和调度语义，报价数据为合成，不启动 HTTP/数据库、不测试多实例、并发吞吐或缓存键实现。

[JDK CompletableFuture](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) · [orTimeout](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html#orTimeout(long,java.util.concurrent.TimeUnit)) · [copy](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html#copy())
