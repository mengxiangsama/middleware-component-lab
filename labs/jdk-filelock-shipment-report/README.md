# JDK FileLock：同机多 JVM 的发货对账不要同时写报表

## 这个组件在项目中解决什么问题

定时触发与手动触发都可能对同一天生成发货报表，有时甚至在同一个 JVM。Java 的文件锁用于跨进程协调。同 JVM 另一个线程再次尝试可能抛 `OverlappingFileLockException`，另一进程检测到占用则返回 null。想正常跳过已有作业，而不是把两种忙状态误当成作业失败。

## 怎么使用

1. 同一个 JVM 同一个作业先共用一把 `ReentrantLock`；未拿到就跳过。同机不同 JVM 再用指向**同一固定文件**的 `FileChannel.tryLock()`。锁的作用域是 JVM，而不是线程。不要用“锁文件还在”判断占用，也不要在可能仍有人持锁时删除再建该路径。
2. `tryLock()` 返回 null 就跳过，实际 IO 异常不要当作忙而吞掉。同 JVM 的重叠锁异常通常说明有调用漏过本地协调，需要记录。持锁期间完成作业，最后释放资源。
3. 验收跳过时业务文件没有出现；释放后重试，核对运单号与件数。顺序重跑仍需真实业务幂等；这里仅处理本机合作进程之间的重叠。

```java
if (!local.tryLock()) return;
try (var ch = FileChannel.open(lockPath, CREATE, WRITE);
     var acquired = ch.tryLock()) {
    if (acquired == null) return;
    generateShipmentReport();
} finally {
    local.unlock();
}
```

从仓库根目录运行，需 JDK 21，无外部依赖：

```sh
java labs/jdk-filelock-shipment-report/Verify.java
```

Debian 13 x86_64 / OpenJDK 21.0.13.1 实测同 JVM 的另一个线程裸调用抛重叠异常，本地门禁明确跳过；真实第二个 JVM 获得 null，未创建报表。原锁释放后另起 JVM 写入 000021/2 件和 000042/5 件，总共 7 件。只验本机文件系统与隔离文件，不假定 NFS、容器卷或跨主机锁语义，也不代表和 Linux `flock` 互操作。

参考：[JDK FileChannel.tryLock](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/channels/FileChannel.html#tryLock()) · [JDK FileLock 平台限制](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/channels/FileLock.html)
