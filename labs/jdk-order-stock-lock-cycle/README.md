# JDK ThreadMXBean：找到 JVM 内的 ReentrantLock 互等

## 解决什么问题，怎么使用

一个线程先锁订单再锁库存，另一个反过来。两个接口都挂住，但只查 Java monitor 死锁可能显示没有。用 JDK 的 `ThreadMXBean.findDeadlockedThreads()` 检查包含 ReentrantLock 的等待链，再把两个代码路径调整成相同锁顺序。

在仓库根目录用 JDK 21 执行：

```sh
java labs/jdk-order-stock-lock-cycle/Verify.java
```

不用第三方依赖或真实订单，测试只在进程内创建可退出的线程和锁。

## 在哪里接入

1. 出现 JVM 内线程互等时，在具备权限的诊断入口取 `ManagementFactory.getThreadMXBean()`，确认支持可独占同步器跟踪。普通 `findMonitorDeadlockedThreads()` 仅识别对象 monitor，不能据其空结果判定 ReentrantLock 无死锁。
2. 用完整检查找到线程 ID 和对方锁归属，再比对业务调用中的拿锁顺序。修复时让所有路径采用一致的全序，临界区内不做长时间外部调用。样例的可中断锁用于安全结束夹具，不是线上强制中断事务的建议。
3. 这是单 JVM 内平台线程诊断，不检测数据库锁、其他 JVM 或包含虚拟线程的等待环。不同层故障应查对应的等待状态；真实线程诊断输出也不应记录不必要的业务载荷。

## 如何核对

- 两个线程持有各自第一把锁后尝试第二把，真实形成等待环。完整 API 找到两个线程，锁 owner 指向对方；monitor-only 返回空。
- 测试只中断并回收自己的示例线程。两个按一致顺序运行的任务随后均完成，只更新合成计数器。
- 不访问生产服务、不验证虚拟线程、分布式事务或流量表现。

[Java 21 ThreadMXBean](https://docs.oracle.com/en/java/javase/21/docs/api/java.management/java/lang/management/ThreadMXBean.html) · [ReentrantLock](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/locks/ReentrantLock.html) · [OpenJDK 21](https://github.com/openjdk/jdk21u)
