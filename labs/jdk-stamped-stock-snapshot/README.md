# JDK StampedLock：读取一致的仓库库存展示快照

## 这个组件在项目中解决什么问题

仓库展示页读取同一 JVM 中缓存的“可售 10、已预留 0”。预留 4 件会依次修改两个字段；若读线程刚好插在两次修改之间，就可能显示“可售 6、已预留 0”，好像少了 4 件。期望读取者只看到更新前或更新后的完整组合，不用每次无争用读取都先拿读锁。

## 怎么使用

1. 用同一个 `StampedLock` 保护所有相关字段。写端取得 `writeLock()` 后一起更新，最后在 `finally` 释放。
2. 读端先尝试 `tryOptimisticRead()`，有标记就把字段复制到局部值，然后校验 `validate(stamp)`。这次读没被写入打断，才使用局部值。若标记为 0 或校验失败，改拿 `readLock()` 后重新读全部字段，最后释放。
3. 校验通过前不要用尚未确认的值触发下单；对象字段不能先返回可变引用再让调用方读。例子用的是原始整数字段，不让测试钩子进入生产锁路径。对于只有一小份字段且整体替换自然的缓存，可以先考虑通过一个 volatile 引用发布不可变快照。

在仓库根目录运行（JDK 21；没有 Maven 依赖，源文件模式）：

```sh
java labs/jdk-stamped-stock-snapshot/Verify.java
```

| 固定的线程交错 | 实测 |
| --- | --- |
| 没有写入重叠 | 乐观读直接返回 `(10,0)` |
| 写到一半时读取 | 无保护会出现 `(6,0)`；正确读用锁重新取完的 `(6,4)` |
| 乐观复制完成后、校验之前又有写入 | 拒绝旧候选 `(6,4)`，重读 `(3,7)` |

Debian 13 x86_64、OpenJDK 21.0.13.1；通过同步屏障布置交错，不靠睡眠或测速。仅验证本机内存的两字段读写，不能替代仓库扣减的数据库事务、跨实例版本控制或业务幂等。

参考：[Java 21 官方 API 与示例](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/locks/StampedLock.html) · [OpenJDK 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/locks/StampedLock.java)
