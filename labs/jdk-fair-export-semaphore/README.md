# JDK Semaphore：公平队列下，零等待轮询也要选对方法

**解决什么问题：** 对账线程池只允许两份导出占用资源。排队中的大批需要同时拿两份；正在运行的任务先还一个许可。就算构造了公平信号量，小单的普通 `tryAcquire()` 仍可以拿走这个许可；不断来的小单可能让大批始终凑不到资源。

**怎么使用：** 要按公平队列管理本地资源就用 `new Semaphore(2, true)`。不能等的小单也应该用带超时的 `tryAcquire(1, 0, TimeUnit.NANOSECONDS)`，失败直接返回排队状态，不释放自己没拿到的许可。成功后在 `finally` 归还与获取相同的数量。公平指争用时的内部排队规则，不保证请求到达的绝对时序；多许可大任务在前可能短暂留空可用许可，这是明确的吞吐取舍。

```sh
java labs/jdk-fair-export-semaphore/Verify.java
```

只需 JDK 21。实际 OpenJDK 21.0.13.1 两线程、一个大批已阻塞后只释放一个许可。公平的零时限获取返回 false，普通无等待调用返回 true；随后归还两个许可，大批正常完成、最后容量恢复 2。仅测试本地 Semaphore 方法的队列差异，未测试生产导出、分布式限额、长压测或取消业务副作用。

[JDK Semaphore 与公平性](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/Semaphore.html) · [OpenJDK 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/Semaphore.java)
