# JDK 有界线程池：订单导出满载时明确拒绝

**解决什么问题**：后台导出的工作线程和队列都满时，HTTP 请求不该变成导出线程，也不应当拿到一个永远不会完成的受理凭证。

**怎么使用**：使用 JDK 的 `ThreadPoolExecutor`、有界 `ArrayBlockingQueue` 和 `AbortPolicy`。在受理接口捕获 `RejectedExecutionException`，明确返回“未受理”，不生成成功任务记录。示例只需要 JDK 21，无 Maven 依赖：

```bash
java labs/jdk-bounded-order-export/Verify.java
```

## 接入订单导出接口

1. 创建独立导出线程池，不和在线查单共用；线程数按导出中数据库和存储的容量设置，队列长度按可接受的等待上限设置。示例只设 1 个 worker 和 1 个等待位，便于确定性地触发满载。
2. 把失败返回放在**提交任务的地方**。满载或停止中的容量问题可以返回 HTTP 503；不要把它伪装成已受理。若重试同一业务请求，使用稳定的请求 ID 去重。单独记录队列长度、拒绝次数、执行耗时和成功结果。
3. 若承诺进程重启后任务仍可查、仍会执行，先持久化任务并使用领取机制或持久队列；不要把本进程的 `Future` 或队列当作跨重启凭证。停机时先取消接流，再按服务约定处理已受理任务。

```java
var executor = new ThreadPoolExecutor(
    1, 1, 0, TimeUnit.SECONDS,
    new ArrayBlockingQueue<>(1), new ThreadPoolExecutor.AbortPolicy());
try {
    executor.submit(exportTask); // 成功仅说明本进程接受了任务
} catch (RejectedExecutionException unavailable) {
    // 返回未受理，例如 HTTP 503；不要记录为导出成功。
}
```

## 怎么核对

第一单占用 worker，第二单进入队列。此时提交第三单，再关闭线程池试一次：

| 策略 | 队列满时的第三单 | 关闭后再次 `submit` |
| --- | --- | --- |
| `CallerRunsPolicy` | 在提交调用所在线程执行，接口若这样调用就需承担导出耗时。 | 任务不执行，返回的 `Future` 仍未完成；示例主动取消。 |
| `AbortPolicy` | 抛出 `RejectedExecutionException`，任务没运行。 | 同样抛出拒绝异常。 |

释放第一单后前两单都在专用线程完成，两种策略下均检查线程池退出。这里是真的 JDK 线程池与提交行为，业务数据、请求线程由测试模拟，未测实际 HTTP、队列持久化或导出文件。

[JDK 21 ThreadPoolExecutor](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.html) · [CallerRunsPolicy](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.CallerRunsPolicy.html) · [AbortPolicy](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.AbortPolicy.html)
