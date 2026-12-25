# ScheduledThreadPoolExecutor 替换本机订单超时检查

## 这个组件在项目中解决什么问题

本机订单预览任务会反复改截止时间。每次替换时旧的定时任务都取消了，却仍可能留在执行器的等待队列里；如果旧任务已经启动，取消也不会替业务撤回执行。用 JDK `ScheduledThreadPoolExecutor` 及时移除已取消的等待任务，并让真正的超时处理先原子核对订单状态。

预期是同一笔订单连续改期 100 次之后队列只留一个待处理任务，已付款的订单即使遇到正在跑的旧检查也不被关闭。

需要实际数据库校验时，见[改期后安全关单](#revised-deadline)。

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

<a id="revised-deadline"></a>
## 订单改期，已启动的回调仍执行

**单机订单与库存同库时，让数据库决定是否关单。** [未付款订单到期关单](../../docs/scenarios/order-unpaid-timeout.md)中的旧任务可能在延期后才执行。仅检查 OPEN 会误关。仅比较时间也无法区分迟到的旧任务和已到期的新计划。

1. 在延期事务中按订单号、待支付和原版本更新期限，版本只增不复用。提交后登记新任务，保留原任务携带的旧版本。示例用锁存器暂停已启动的回调，提交延期后取消 Future 再放行，通过独立结果对象确认回调确实完成。
2. 定时器和补扫都调用 [closeDue](RevisedDeadline.java)。本例固定订单 1、SKU A、预留一件，截止用 UTC 整秒。条件更新命中一行才把库存加一，两个操作共用一个事务。实际项目必须按订单找到原预留明细，不要从当前商品配置推断数量。
3. 扫描仍待付且已到期的订单，用最新版本重试。若支付先把状态改为 PAID，关单条件不成立。若关单先提交，迟到的支付更新不能覆盖它；真实扣款仍须查单并按规则补偿。进程重启后需重新安排扫描。只依赖本机 Future 会漏处理。

从仓库根运行[脚本](verify-revision.sh)，需要 JDK 21+、curl、shasum。脚本下载并校验 SQLite JDBC 3.50.3.0，使用临时文件库，退出后清理。

```sh
sh labs/jdk-scheduler-replace-timeout/verify-revision.sh
```

2026-12-25，macOS 26.5 arm64、OpenJDK 25，两次实测末尾均为以下输出。JDK 25 另有本地库加载警告。

```text
SQLite 3.50.3
cancelled callback finished; extended v2 OPEN stock=9
stale v2 ignored; release rollback OPEN/9; sweep and replay CLOSED/10
reopened CLOSED/10; late payment rejected
```

v2 延后 30 分钟，原回调和提前触发的 v2 都未关单。测试把 v3 改到过去，旧 v2 仍被拒绝。触发器令库存更新失败，状态和库存保持 OPEN/9。解除故障后扫描一次并重放，重新连接仍为 CLOSED/10。这里实际运行了一次补扫，未验证周期调度、断电恢复、多机竞争、支付先赢的数据库并发或真实渠道退款。

[OpenJDK 定时器](https://github.com/openjdk/jdk/blob/jdk-25-ga/src/java.base/share/classes/java/util/concurrent/ScheduledThreadPoolExecutor.java) · [SQLite JDBC 用法](https://github.com/xerial/sqlite-jdbc/blob/3.50.3.0/USAGE.md) · [事务与回滚](https://www.sqlite.org/lang_transaction.html)
