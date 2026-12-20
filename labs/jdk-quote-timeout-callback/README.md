# JDK 结算询价：别在超时回调里同步写审计

**解决什么问题：** 东仓运费查询超时后，同步审计写入卡住。西仓是另一张结算单、另一条 Future，也迟迟收不到自己的超时结果。独立 Future 防止共享状态，但不一定隔开处理超时的线程。

**怎么用：** 询价阶段保留单独的调用预算；对超时的记录、通知和回退等慢操作，使用 `handleAsync(..., auditExecutor)` 把它们交给专用执行器。响应路径不要等待慢审计才返回“报价暂不可用”。调用方超时不会自动终止下游 HTTP。

依赖只有 JDK 21。下面假设主查询已负责实际传输预算，且 `quote` 是本次调用独占的 Future（共享时先 `copy()`）：

```java
var response = quote.orTimeout(remainingMillis, TimeUnit.MILLISECONDS);
response.whenCompleteAsync((cents, error) -> auditQuote(cents, error), auditExecutor);
return response;
```

例程用 `handleAsync` 并单独等待审计阶段来观察结果，不是让业务响应等待审计。实际项目在服务启动时注入专用有界池，定义队满后的监控、隔离与可靠审计方案；不要让拒绝策略把慢操作又交回调用线程。使用返回的审计阶段处理失败，不能静默丢审计。计时线程不承担同步 I/O；正常完成的线程也不承担慢审计。

```bash
java labs/jdk-quote-timeout-callback/Verify.java
java -ea labs/jdk-quote-timeout-callback/Verify.java
```

在 Debian 13 x86_64 的 OpenJDK 21.0.13.1 中：A 的同步回调占住超时线程时，B 的 25 ms 超时在观察 350 ms 后仍未完成；放开后 B 才报超时。把回调放到单独执行器后，即使 A 审计还停着，B 也先报了超时。锁存器模拟慢审计，无 HTTP、真实审计或线程池饱和测试。线程名与定时调度细节是本 JDK 的实现，不是跨实现的精确时限保证。

参考：[CompletableFuture 的完成线程规则](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) · [OpenJDK 21 Delayer 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/CompletableFuture.java)。
