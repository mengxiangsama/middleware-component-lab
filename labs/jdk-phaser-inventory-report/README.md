# JDK Phaser：等齐盘点分片再发布

## 解决什么问题，怎么使用

仓库汇总盘点数量时，分片数要等当天任务扫描后才知道。汇总器应等已登记的分片都结束，然后检查每个结果。三片 3、2、4 件时发布 9；一片读失败就不发布部分总数。这个实验约定没有分片时发布 0，并不把未到齐的批次当成 0。

需要 JDK 21，无需 Maven 或其他依赖。从仓库根目录运行：

```sh
java labs/jdk-phaser-inventory-report/Verify.java
```

## 接入步骤

1. 用 `new Phaser(1)` 先登记调度者。发现分片先 `register()`，再提交任务，避免先完成的任务把阶段提前推进。
2. 每个工作线程在 `finally` 中调用 `arriveAndDeregister()`；任务没提交成功时由提交者撤回那次登记。调度者提交完也注销自身。
3. 汇总器以调度者注销时返回的阶段作为等待条件，调用带超时的 `awaitAdvanceInterruptibly`。没有参与者时默认终止，等待返回负数不代表分片失败；还要检查全部 `Future` 之后才允许发布。
4. 示例用门闩让分片确定地停在计算前，验证它们没完成时阶段不会推进。实际应用要给每个 I/O 设置截止时间、明确发起或取消任务的边界；`Phaser` 等待超时不会取消或撤销任务。

本例适用于同一 Java 进程。若分片来自多个服务实例或需要进程重启后继续，改用带批次和分片 ID 的持久记录，不能用一个进程内的 Phaser 代替。只有一次已知数量的等待时，`CountDownLatch` 更简单。

[Java 21 Phaser](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/Phaser.html) · [OpenJDK 官方实现和示例](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/Phaser.java)
