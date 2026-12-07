# JDK ProcessBuilder：发货导出为什么在等子进程时卡住？

**解决什么问题？** Java 服务调用一个报表生成器，标准输出是 CSV，标准错误是运行日志。父进程只等退出，没有读 stderr；日志写满管道后，生成器卡在写日志，哪怕 CSV 已经输出也不能正常退出。直接把两路合并，又会把日志混进业务数据。

**怎么使用？** 把 stdout 单独写到本轮临时 CSV，把 stderr 写到独立日志，再在期限内等退出。只有退出码成功、格式和业务内容都验证通过后，才发布临时文件。若不落盘，两路也要同时消费，不能读完一路再决定要不要读另一路。

## 接入位置

调度服务通过参数列表启动生成器，不经 shell。生成器通过 stdout 发布报表，stderr 记录诊断。示例输出小型发货 CSV，但会产生 1 MiB 诊断以验证管道行为。

```java
var child = new ProcessBuilder(command)
    .redirectOutput(stagedCsv.toFile())
    .redirectError(log.toFile())
    .start();
if (!child.waitFor(8, TimeUnit.SECONDS)) {
    child.destroyForcibly();
    // 有限等待仅当前子进程退出；原正式报表保持不变。
} else if (child.exitValue() == 0) {
    // 校验临时 CSV 的表头、记录与约束后再发布。
}
```

给临时数据和日志留出磁盘配额；若生成器还会派生其他进程，要单独设计和验证进程组的收尾，不能以为杀父进程就会全部结束。本例只回收一个已知的直接子进程，不动其他任务，也不覆盖正式报表。

## 实际运行

需 Linux 和 JDK 21；单个 Java 文件同时作为调用方和测试子进程，未依赖数据库、Shell 命令或外部 CSV 生成器。

```sh
lab=labs/jdk-shipment-process-pipes/Verify.java
java "$lab" "$lab"
```

| 对照 | 实际结果 |
| --- | --- |
| 子进程已经到达写日志处，父进程只等待，不消费管道 | 700 ms 内未退出；测试回收子进程 |
| 分开重定向 stdout 和 stderr | 退出码 0，CSV 恰好是一条 `000031,000042,2`，日志完整 1 MiB |
| 设 `redirectErrorStream(true)` | 退出码 0，但合并产物不是合法的预期报表，不发布 |
| 两路分开，但生成器退出 7 | 即使 CSV 字节正确也不发布 |

这里只核对 Linux 默认子进程管道和合成报表，不测试磁盘满、进程树、历史报表切换或真实生成器。参见 [JDK Process 的管道说明](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Process.html) 和 [ProcessBuilder 重定向](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/ProcessBuilder.html)。
