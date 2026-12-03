# Apache Curator 用仓库级互斥锁协调发货日结

多个发货 Worker 同时处理日结时，同一个仓库的批次可能被重复执行。使用 ZooKeeper 与 Curator 的 `InterProcessMutex`，各 Worker 用同一仓库标识争用同一路径。东仓正在关闭批次时，西仓仍可独立处理。

| 组件 | 在项目中的分工 |
| --- | --- |
| ZooKeeper | 用会话和临时顺序节点协调锁持有者。本实验也用独立的持久节点留存日结状态。 |
| Apache Curator | 建立 ZooKeeper 会话，用 `InterProcessMutex` 为指定路径获取和释放可重入互斥锁。 |
| 日结 Worker | 拿到该仓库的锁后读取任务状态，执行日结并提交结果。已关闭的批次可以跳过。 |

## 接入步骤

1. 在 Java 工程中引入 `curator-recipes`，为各个应用副本启动自己的 `CuratorFramework`。同一个仓库在所有副本中使用相同的锁路径，例如 `/shipment-close/locks/east`。本实验用 `/shipment-close/locks/west` 验证另一个仓库可并行处理。[实验 POM](pom.xml)
2. 对仓库复用 `InterProcessMutex` 实例。调用 `acquire(timeout, unit)` 等待锁。返回 `false` 时记录该批次并按调度策略稍后重试。只有成功获取锁才进入临界区，由获取锁的线程在 `finally` 中调用 `release()`。[Curator 共享可重入锁](https://curator.apache.org/docs/recipes-shared-reentrant-lock/)
3. 把读取任务状态、判断是否已关闭和提交状态一起放在锁内。实验的持久结果路径按业务日和仓库区分，东仓为 `/shipment-close/results/2026-12-03/east`。写入时使用读到的 znode 版本，重复处理已关闭批次时跳过写入。[测试代码](src/test/java/io/github/middlewarelab/curatormutex/WarehouseMutexTest.java)

```java
if (lock.acquire(300, TimeUnit.MILLISECONDS)) {
    try {
        closingService.closeOnce(warehouseId, businessDate);
    } finally {
        lock.release();
    }
}
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。在仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/curator-warehouse-mutex/pom.xml clean test
```

测试在临时目录创建嵌入式 ZooKeeper，只绑定 `127.0.0.1` 的动态端口。A 和 B 使用独立的 Curator 客户端及 ZooKeeper 会话。用测试线程和 B 的工作线程按顺序驱动锁操作，通过 ZooKeeper 节点内容与版本核对实际结果。

| 阶段 | 实测结果 |
| --- | --- |
| A 持有东仓锁，B 用 300 毫秒预算申请东仓 | B 超时，返回 `TIMED_OUT`。东仓结果仍为 `PENDING`、版本 0。 |
| A 仍持有东仓锁，B 申请西仓 | B 成功取得西仓锁，核对西仓存在一个锁参与节点，随后释放。 |
| A 释放东仓锁，B 再申请东仓 | B 获取锁并写入 `CLOSED:worker-b`。重复运行返回 `ALREADY_CLOSED`，结果版本保持 1。 |

2026-12-03 在 macOS ARM64、JDK 17.0.16、Curator 5.9.0 和 ZooKeeper 3.9.3 上实测，1 项测试通过。测试结束时关闭独立客户端和嵌入式服务。

## 会话与写入保护

实际服务需要监听 Curator 的 `SUSPENDED` 和 `LOST`。暂时断线时锁资格未确认，应暂停启动新的写入。收到 `LOST` 后放弃旧资格，重新连接后申请锁。会话过期的旧 Worker 恢复运行时仍可能尝试访问业务存储。对于外部数据库写入，可由存储在事务内校验递增的执行版本，并按仓库与业务日持久去重。本实验验证正常会话下的锁竞争、不同仓库并行与状态去重，未模拟会话过期或验证外部存储的写入保护。[Curator 连接状态](https://curator.apache.org/docs/errors/) · [ZooKeeper 会话](https://zookeeper.apache.org/doc/r3.9.3/zookeeperProgrammers.html#ch_zkSessions)

## 官方资料

- [Apache Curator 5.9.0 发行版](https://github.com/apache/curator/releases/tag/apache-curator-5.9.0) · [InterProcessMutex API](https://curator.apache.org/apidocs/org/apache/curator/framework/recipes/locks/InterProcessMutex.html)
- [ZooKeeper 的锁协调机制](https://zookeeper.apache.org/doc/r3.9.3/recipes.html#sc_recipes_Locks)
