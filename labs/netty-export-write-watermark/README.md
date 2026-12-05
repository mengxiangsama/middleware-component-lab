# Netty：导出流的写缓冲过水位时暂停生成下一块

## 解决什么问题，怎么使用

仓库导出服务逐块发送对账明细。客户端赶不上时，如果应用仍不断生成下一块，待写的数据会堆在内存里。给 Netty 连接设置写缓冲高、低水位，在写入生产循环同时检查 `isWritable()`；变为可写时，再按预算继续产生内容。

需要 JDK 21、支持并行下载的 curl 和 Maven Central 网络。在仓库根目录运行：

```sh
sh labs/netty-export-write-watermark/verify.sh
```

脚本下载 Netty 4.2.21.Final 所需模块，启动真实回环 TCP 服务和客户端，以固定大小的字节块对照。退出清理 JAR。

## 在哪里接入

1. 在服务端给**子连接**设置 `ChannelOption.WRITE_BUFFER_WATER_MARK`。演示低水位 512 字节、高水位 1024 字节。写入估算待处理字节超高水位时可写状态变为 false；待写降到低水位后重新为 true。它不是全局内存上限、不是拒绝每次 `write` 的硬限制，底层估算还可能包含开销。
2. 在连接的 event loop 中做 `isWritable()` 检查和排队；如果不可写则暂停创建下一块，但仍应刷新已排队的内容。不继续分配缓冲。用 `channelWritabilityChanged` 再次检查状态，结合实际的任务上限恢复生产。不要在 event loop 上阻塞读文件；文件读取应在有界工作线程或适当的异步路径中。
3. 典型导出服务还要限制连接数、生成任务、单块大小与总队列，关闭时释放余下资源。Netty 接受写入后管理示例的 ByteBuf；若还没传给 Netty 就取消，应用需按照自己的所有权释放。

## 如何核对

- 先故意 `write` 一块 A（2048 字节），不立刻 `flush`，制造可重复的本地待写状态。高水位事件为 false，第二块 B 尚未生成。
- 刷新已排队的 A，真实 TCP 客户端精确收到 A；低水位事件变为 true，允许再创建 B。
- 客户端随后精确收到 B，总计两块，顺序和内容均匹配。
- 这里控制的是 Netty 自己的写缓冲，未模拟操作系统发送队列填满、远端长期停读、真实 HTTP 文件、TLS 或多连接压测。

[Netty 写水位 API](https://netty.io/4.2/api/io/netty/channel/WriteBufferWaterMark.html) · [Channel.isWritable](https://netty.io/4.2/api/io/netty/channel/Channel.html#isWritable()) · [Netty 4.2.21.Final 源码](https://github.com/netty/netty/tree/netty-4.2.21.Final)
