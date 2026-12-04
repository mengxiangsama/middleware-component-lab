# JDK 21 Flight Recorder：诊断发货虚拟线程卡在载体线程上

## 这个组件在项目中解决什么问题

把承运商查询改到 Java 21 虚拟线程后，仍可能有一段代码持着 `synchronized` 监视器等慢上游。在 JDK 21，这段阻塞可能把载体线程也占住，虚拟线程并不总能把这个线程让给别的任务。用 Flight Recorder 录制 `jdk.VirtualThreadPinned`，确认是哪个虚拟线程以及哪段应用栈。

## 怎么使用

1. 先核对运行 JDK。此现象特指 **JDK 21 的监视器固定行为**。JDK 24 的 JEP 491 改变了这种行为，不能拿本实验推断新版本下的结果。
2. 用 JFR 开启 `jdk.VirtualThreadPinned` 和调用栈。例子设 1ms 阈值，只为观察可控等待；实际服务选择合适的录制窗口与阈值。用事件线程、持续时间和业务代码栈定位持锁阻塞，不和 `jdk.JavaMonitorEnter` 的等锁事件混为一谈。
3. 首选缩小锁范围，把慢查询移出临界区，再复跑业务一致性与诊断。例子对照了 JDK 21 的 `ReentrantLock`，但它仍会让竞争同一锁的任务等待；只替换锁并不等于取消串行或提高吞吐。

从仓库根目录运行，需完整的 JDK 21（无需 Maven）：

```sh
java labs/jfr-virtual-shipment-pinning/Verify.java
```

| 虚拟线程造出相同模拟等待 | 实测的固定事件 |
| --- | --- |
| 持 `synchronized` 监视器 | 有，事件栈指向 `monitorHeld` |
| 持 `ReentrantLock` | 该线程未观测到 |
| 无锁等待 | 该线程未观测到 |

Debian 13 x86_64、OpenJDK 21.0.13.1。运行使用三个实际虚拟线程和真实 JFR 文件；用 sleep 代替慢查询，不测吞吐、生产网络或其他 pinning 来源。录制文件验证后自动精确删除。

参考：[Oracle Java 21 虚拟线程诊断](https://docs.oracle.com/en/java/javase/21/core/virtual-threads.html) · [JFR Recording API](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/Recording.html) · [OpenJDK JEP 491](https://openjdk.org/jeps/491)
