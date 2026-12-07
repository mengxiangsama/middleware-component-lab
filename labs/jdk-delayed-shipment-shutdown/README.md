# JDK 延时线程池：停机时不要再执行尚未到期的旧补发任务

**解决什么问题：**滚动发布时，旧实例要让已经开始的发货处理正常收尾，但本地延时队列还有待执行的旧补发送单。默认 `shutdown()` 拒绝新提交，不会自动取消所有已排队的延时任务；它们仍可能在关闭开始后执行。

**怎么使用：**如果延时项由持久待办或新实例恢复，在专用的 `ScheduledThreadPoolExecutor` 上设 `setExecuteExistingDelayedTasksAfterShutdownPolicy(false)`，再执行有界的正常关闭。提前区分尚未到期、已到期及正在运行的任务。若必须交接，先确保任务保留在持久来源中，不能直接丢进程内队列。

1. 准备 JDK 21，仓库根运行 `java labs/jdk-delayed-shipment-shutdown/Verify.java`。
2. 开始一个正在运行的工作，同时排入 600ms 后才到期的旧补发，马上关闭。默认仍跑一次补发；关闭策略设为 false 时，未到期任务的 Future 取消、不再补发。
3. 两种策略都拒绝新提交，且当前工作正常完成。此设置不证明已经到期、已经开始的任务会被撤销；外部发货仍需适用的幂等约束及状态交接。

Debian 13 / OpenJDK 21.0.13.1，本机线程池和合成计数。只测正常关闭与尚未到期的一次性延时任务，不涉及 Spring 服务生命周期、集群、进程强杀或真实发货。

[JDK 21 延时任务关闭策略](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ScheduledThreadPoolExecutor.html#setExecuteExistingDelayedTasksAfterShutdownPolicy(boolean)) · [OpenJDK 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/ScheduledThreadPoolExecutor.java)
