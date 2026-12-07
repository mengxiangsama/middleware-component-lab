# JDK ExecutorCompletionService：先看已完成的仓库结果，等齐再发布

**解决什么问题？** 发货日报从东仓和西仓并行取数。东仓慢，如果协调线程按提交顺序 `get()`，西仓已完成或已失败也要等东仓。个别分片就绪时应该及时显示进度，但日报只在全部结果核对后替换上一版。

**怎么使用？** 在限制并行数和在途任务数的前提下，用 `ExecutorCompletionService` 提交分片，通过 `poll` 按完成先后收结果。捞到 Future 还要调用 `get()` 检查异常。总预算内收齐并验证所有仓位才发布；任何失败或整体超时时保留旧版，并按业务取消尚未完成的任务。

```java
var receipts = new ExecutorCompletionService<Part>(pool);
receipts.submit(() -> readWarehouse("east"));
receipts.submit(() -> readWarehouse("west"));
var completed = receipts.poll(remaining, TimeUnit.MILLISECONDS);
if (completed == null) {
    // 总截止，取消未完成的任务，不发布结果。
} else {
    Part part = completed.get(); // 成功才记进度；异常不能当作空仓。
}
```

没有就绪结果时要用**剩余整体时间**，不能每个分片都刷新等候时间。示例里的两个等待限值只是测试保护。结果应保留仓位身份，展示时若需要固定顺序，再对成功结果排序。不要把完成队列当缓存无限堆积；持续消费完成记录并限制已提交工作。取消只发送协作信号，真实请求还要有自身超时。

## 最小实测

JDK 21，无 Maven 依赖：

```sh
java labs/jdk-completion-warehouse-result/CompletionExport.java
```

- 提交顺序：东仓在闩锁后，第一项不可用；测试确认西仓已经取到 5 件。
- 完成顺序：西仓先返回 5 件，只展示进度，上一份公开结果仍 1；东仓 2 件到达后才发布 7。
- 西仓先失败：迅速看到异常，测试取消可中断的东仓任务，公开结果仍 1。

真实 JDK 线程池、完成队列和取消；没有调用仓库、写文件或发布实际日报。[JDK ExecutorCompletionService](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ExecutorCompletionService.html) · [OpenJDK 测试](https://github.com/openjdk/jdk/blob/master/test/jdk/java/util/concurrent/tck/ExecutorCompletionServiceTest.java)
