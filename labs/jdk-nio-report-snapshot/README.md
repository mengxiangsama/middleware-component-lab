# Java NIO：换版时不要把旧报表响应头和新正文混在一起

**解决什么问题？** 运营下载发货对账 CSV。服务先从 `current.csv` 读到版本 v1，再重新打开同一路径发送正文；两步之间报表换成 v2。即使 HTTP 200、字节数相同，也可能把 v2 的 8,500 分发给按 v1 核对的人，v1 实际只有 1,200 分。

**怎么使用？** 报表生成器先写同目录独立临时文件，完成后，才在经验证的文件系统上原子切换 current。读取端在鉴权后只打开一次 `FileChannel`，从这个已打开的文件读版本和 `size()`，再将同一个句柄从头发送到客户端，响应结束时关闭。已发布的字节不可原地改写。持有旧句柄的请求读完整旧版，换版后新请求读新版。

## 最小接入

1. JDK 21，无第三方依赖。[完整源码](Verify.java)用小型合成 CSV，版本在第一条数据里。真实系统可在可信目录选一个不可变版本，保证版本元数据也绑定同一个对象；不能每步都从可变路径查一次。
2. 发布完成后调用 `Files.move(staged, current, ATOMIC_MOVE)`（样例里是同目录）。Java API 不保证已有目标在所有文件系统上都能被替换。如果生产 provider 不支持，禁止回退到删除后复制；改用版本 URL 和可信的版本指针，且在目标挂载做同类测试。不要让并发发布者仅靠 last-writer-wins 决定谁是正式版本。
3. 下载处理函数以同一 channel 给出版本、长度和正文。1 个打开的 channel 只供当前请求使用，不跨请求共享游标。接口需按授权范围选择固定文件路径；示例没有实现租户鉴权，也没有实现 HTTP Range、强 ETag 或零字节文件。
4. 下载断点续传另看 [Go HTTP Range 示例](../go-http-range-report-download/README.md)。不允许已有正式文件被覆盖时，见[首次发布者](../jdk-nio-first-publisher/README.md)。本例原子的是**可见切换**，不是电源故障后的持久化，也不能保护原地写。

```sh
java labs/jdk-nio-report-snapshot/Verify.java
```

## 核对结果

2026-12-19 北京时间 12:00，OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、tmpfs，真实 JDK 回环 HTTP 连续通过两次。夹具固定在读完版本后、发送前切换别名，不依赖睡眠碰运气。负例两版等长：HTTP 200、长度正确、响应头 v1，但正文 v2 为 8,500 分。单句柄对照：旧请求 v1 全文仍为 1,200 分；下一次请求收到完整 v2 两行 8,500 与 0 分，长度也取自 v2。仅本机测试，不含网络挂载、对象存储、代理/CDN、强停或断电恢复。

上游：[Java 21 Files.move](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html#move(java.nio.file.Path,java.nio.file.Path,java.nio.file.CopyOption...)) · [FileChannel](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/channels/FileChannel.html) · [固定响应长度示例 API](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpExchange.html) · [OpenJDK 21 Unix 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/unix/classes/sun/nio/fs/UnixCopyFile.java)。
