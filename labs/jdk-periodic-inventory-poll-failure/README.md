# JDK 定时库存检查：一次临时读取失败不让后续轮询消失

**解决什么问题？** 后台定时读取库存，第一次临时失败。应用还活着，其他定时任务也在运行，但这条由原生 JDK 托管的定时任务不再执行，页面一直显示旧的 4 件。

**怎么用？** 用 `scheduleWithFixedDelay` 提交后保存返回的 `ScheduledFuture`。在 Runnable 内只处理明确可恢复的错误，同时打上失败标记并保留上次成功值；下一轮按原间隔尝试。未预期的失败要通过 future 状态或健康检查暴露，不应用一个空 catch 让故障无声消失。

## 最小接入

1. 用业务安全的固定延迟轮询代替无限制立刻重试，为真实来源设超时。这里用合成来源清晰地控制失败和恢复。
2. 预计内的暂时不可用，只记录告警与上次成功时间，不把库存写成 0；恢复时以新值更新。遇到非预期异常，原生定时命令终止，监控读取已结束 future 的异常原因。不要在线程池内部对仍运行的周期 future 阻塞调用 `get()`。
3. 在部署前验证单个任务失败与整个池故障的区别；这个行为是原生 JDK 执行器的契约，不等同于 Spring 或其他框架自己的错误处理。

## 运行验证

需要带编译模块的 JDK 21，不依赖 Maven：

```sh
java labs/jdk-periodic-inventory-poll-failure/Poller.java
```

- 未捕获的首个临时失败：此任务只尝试 1 次、库存保持 4；同池独立任务仍成功。
- 有明确可恢复分支：第一次报错但保持 4，第二次恢复为 8。
- 随后遇到不在白名单的异常：周期 future 异常结束，8 的最后读取结果不被覆盖。

实际调度由 JDK 执行器完成，测试数据和异常为合成值。未连接真实库存、未验持久化调度、多实例或一段内业务超时。参考 [Java 21 ScheduledThreadPoolExecutor](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ScheduledThreadPoolExecutor.html) · [OpenJDK 21 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/ScheduledThreadPoolExecutor.java)。
