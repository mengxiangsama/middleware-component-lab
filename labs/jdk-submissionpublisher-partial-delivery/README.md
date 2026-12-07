# JDK SubmissionPublisher：返回丢失数，不代表整次广播没发生

**解决什么问题：** Java 进程把库存更新同时发给实时视图和慢速审计视图。某个订阅者缓冲满时，`offer` 会返回负数。如果调用者把它当整批失败并重发，快订阅者可能已收到一遍，重发只会制造重复，却仍没追上慢订阅者。

**怎么使用：** `SubmissionPublisher` 给每个订阅者单独缓冲。按订阅者和事件身份记录丢失回调，面向能重查的视图可让落后者从持久快照恢复；出库、结算等不能丢的事件，使用可靠持久存储、事件重放与业务幂等，而不是把内存广播当作账本。非负值表示到各订阅者估算的最大积压，不是消费完成回执。

```sh
java labs/jdk-submissionpublisher-partial-delivery/Verify.java
```

OpenJDK 21.0.13.1 实测。示例使用同线程执行器固定时序，缓冲容量 1：第二条 `offer=-1`，只丢给审计视图，实时视图已收到；盲重发后实时视图有两条 `rev-2`，审计恢复请求仍只读到 `rev-1`。只测进程内 Java Flow 行为，不接真实库存、持久队列或多线程吞吐。

[JDK SubmissionPublisher](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/SubmissionPublisher.html) · [OpenJDK 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/SubmissionPublisher.java)
