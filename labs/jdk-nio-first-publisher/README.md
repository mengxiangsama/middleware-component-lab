# Java NIO 发货报表只允许先完成者发布

## 这个组件在项目中解决什么问题

同一个导出任务被重试时，旧 Worker 还没停，新 Worker 已经写完。两个 Worker 都对同一个下载路径做原子移动，未必能阻止后写入者覆盖已交付的文件。这个例子要保护的是**一个不可变交付路径只允许第一次发布**，不是定期覆盖同名日报。

Java NIO 先写好完整临时文件，再用 `Files.createLink` 把目标名称指向该文件。目标存在则失败；发布竞争只产生一个成功者，而不是两个都成功。

## 怎么使用

1. 使用带编译模块的 JDK 21。目标目录由发布服务控制，测试使用 Linux 同一文件系统且支持硬链接。先在目标同目录写入临时文件并关闭，必要时先核对大小、业务明细和可信摘要。
2. 用 [示例](FirstReportPublisher.java) 的 `Files.createLink(finalPath, stagedPath)` 安装最终名称。遇到 `FileAlreadyExistsException` 记为已占用，不覆盖；不要把不同内容的冲突当作幂等成功。不支持硬链接时，显式失败或采用已经验证的存储层条件写入，不回退到覆盖式移动。
3. 只移除本轮拥有的临时名称，保留胜出的正式文件，且任何发布者都不得再修改其内容。若下游需要断电恢复保证，另行验证写入、目录同步和文件系统；本例未验证崩溃持久性或分布式共享存储。

```sh
(
  set -e
  work_dir=$(mktemp -d)
  trap 'rm -r -- "$work_dir"' EXIT
  java labs/jdk-nio-first-publisher/FirstReportPublisher.java "$work_dir"
)
```

## 怎么核对结果

Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1、临时目录的文件系统为 tmpfs。两份报表等长、都含两单，但金额分别为 200 和 201 分；用完整 SHA-256 核对最终内容。

| 路径 | 实测 |
| --- | --- |
| 两次 `Files.move(..., ATOMIC_MOVE)`，复用同一文件名 | 本机两次均成功，第二份更改交付文件摘要。JDK 对已存在目标的行为取决于实现 |
| 两个线程通过栅栏并发建立同一交付硬链接 | 一个成功，一个收到占用；最终摘要等于成功者的临时文件 |
| 收尾 | 没有剩余 `.part`；测试目录整体删除 |

- [JDK Files API（move、createLink）](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html) · [OpenJDK Unix 文件系统实现](https://github.com/openjdk/jdk/blob/jdk-21-ga/src/java.base/unix/classes/sun/nio/fs/UnixFileSystemProvider.java)
