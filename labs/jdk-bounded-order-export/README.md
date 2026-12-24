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

<a id="forced-stop-pending"></a>

## 强制停机后，为何已受理的排队导出一直在等？

**解决什么问题？** 发货导出服务已把 B 放进线程池队列，停机超时后调用 `shutdownNow()`。工作线程退出并不代表所有任务凭证都完成。B 被移出队列、从未执行，但不主动处理会永久留着未完成的 Future。

**怎么使用？** 先由服务停止接新任务，调用 `shutdown()`，给已接受的任务有限时间收尾。超时确需强制停机时，业务协调器处理 `shutdownNow()` 返回的**未启动任务**，不要丢掉返回值。在直接由 `ThreadPoolExecutor` 执行的入口，可用[带业务 ID 的 FutureTask](VerifyForcedStop.java)保留对应关系，对明确被取出的项 `cancel(false)`，并按业务合同记为未执行或安排重领。若使用框架包装、定时任务或其他执行器，返回的可能是包装任务，不能照搬强转。

已启动的 A 不在排出的列表里，是否退出要看它是否响应中断；不能将中断等同于数据库回滚或文件未发布。若系统承诺跨重启继续执行，用持久任务记录、租约及完整成品核对，以原请求号处理重试。将 Future 标为取消只是本进程的结果，不能代替持久状态或证明所有副作用都没发生。

无需第三方依赖，在仓库根运行：

```sh
java labs/jdk-bounded-order-export/VerifyForcedStop.java
```

2026-12-24 在托管 Debian 13 x86_64、OpenJDK 21.0.13.1 实测：一个正在运行的 A，一个已排队的 B。强停返回 B，线程池已终止，B 的 `get` 仍超时；显式取消后立即抛 `CancellationException`，B 从未执行。A 的测试体响应中断并失败，和 B 的未启动不同。正常 `shutdown()` 的对照中 A/B 均完成。无 HTTP、持久化、真实文件或不响应中断的任务实测。

参考 [JDK 21 shutdownNow](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ExecutorService.html#shutdownNow())、[FutureTask 取消](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/FutureTask.html#cancel(boolean))、[OpenJDK 21u ThreadPoolExecutor 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/ThreadPoolExecutor.java)。
