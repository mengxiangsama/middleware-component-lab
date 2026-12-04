# ScheduledThreadPoolExecutor 替换本机订单超时检查

## 这个组件在项目中解决什么问题

本机订单预览任务会反复改截止时间。每次替换时旧的定时任务都取消了，却仍可能留在执行器的等待队列里；如果旧任务已经启动，取消也不会替业务撤回执行。用 JDK `ScheduledThreadPoolExecutor` 及时移除已取消的等待任务，并让真正的超时处理先原子核对订单状态。

预期是同一笔订单连续改期 100 次之后队列只留一个待处理任务，已付款的订单即使遇到正在跑的旧检查也不被关闭。

## 怎么使用

1. 准备含编译模块的 JDK 21，不需要 Maven。给本机任务使用独立 `ScheduledThreadPoolExecutor`，并启用 `setRemoveOnCancelPolicy(true)`。把当前的 `ScheduledFuture` 与本机任务键绑定。替换时取消旧 Future，再登记新的；生产代码还要把同一订单的替换操作串行化。
2. 到期进入业务处理时，从权威存储读取或用原子条件更新检查订单仍为待处理状态并匹配截止时间版本。 `cancel(false)` 不会中断已启动的回调。 [示例](ReplaceTimeoutCheck.java) 用 `synchronized` 模拟同一进程里的支付和超时状态竞争，不作用于数据库。
3. 应用关停时停止本机执行器。它不会保存定时任务，不能替代 RocketMQ 定时消息或带持久化的调度器；多实例和重启恢复需另做。

```sh
java labs/jdk-scheduler-replace-timeout/ReplaceTimeoutCheck.java
```

## 怎么核对结果

Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。等待队列中的任务设在一小时后，不必真的等待到期；另用锁存器精确控制一个已经启动的回调。

| 检查 | 实测结果 |
| --- | --- |
| 默认取消策略，连续替换 100 次 | 队列有 101 个条目，其中 100 个已取消 |
| 启用移除策略，重复同样操作 | 队列只剩当前 1 个任务 |
| 回调已开始，随后付款并调用 `cancel(false)` | 回调继续退出，订单保持已支付，未触发关闭 |
| 未付款的正向对照 | 到期检查关闭一次 |

测试核对队列深度、线程完成及订单模拟状态，未验证生产规模、数据库并发或持久化。实际接入时，检查动作应幂等且核对当前计划版本，而不是只看定时器是否取消。

- [JDK ScheduledThreadPoolExecutor API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ScheduledThreadPoolExecutor.html) · [OpenJDK 实现](https://github.com/openjdk/jdk/blob/jdk-21-ga/src/java.base/share/classes/java/util/concurrent/ScheduledThreadPoolExecutor.java)
