# Netty 将入站帧交给异步线程时保留 ByteBuf

仓库终端发送的发货帧进入 Netty Pipeline 后，解码处理器有时要把帧交给独立工作线程，例如写入业务记录。若使用 `SimpleChannelInboundHandler`，入站消息会在回调结束时自动释放。异步任务需要自己的引用，并在完成后归还。

| 组件 | 在项目中的用法 |
| --- | --- |
| Netty `SimpleChannelInboundHandler` | 回调期间可以读取收到的帧，回调结束时 Netty 归还当前入站引用。 |
| Pooled ByteBuf | 用 `retainedSlice()` 为异步工作获取额外引用，使用同一段内存。 |
| 专用线程池 | 接受任务后由 worker 的 `finally` 释放额外引用。用抛出异常的拒绝策略时，提交失败的分支立即释放。 |

## 接入步骤

1. 引入 [Netty 4.2.21.Final](pom.xml)。若在回调中即完成读取，可以按正常入站所有权处理。本例在回调内调用 `retainedSlice()`，把可读范围传给工作线程。
2. 使用有界队列和明确拒绝策略提交任务。任务中用 `try/finally` 保障读取完成后释放；拒绝时由提交代码释放自己的引用。
3. 服务关停时按应用流程处理已接受的帧。示例使用线程池的正常 `shutdown` 等待已接受任务结束。

## 运行与验证

在仓库根目录用 JDK 17 运行。

```sh
./mvnw -B -ntp -Dio.netty.leakDetection.level=paranoid \
  -f labs/netty-retained-frame-worker/pom.xml clean test
```

[实际测试](src/test/java/io/github/middlewarelab/nettyrefs/RetainedFrameTest.java) 使用 PooledByteBuf、Netty EmbeddedChannel 和一个真实工作线程。接受时，入站处理器先返回，引用数为 1，工作线程读到 `PCK-101` 后引用数为 0。线程池已关闭时提交会抛 `RejectedExecutionException`，两份引用都被归还，引用数也是 0。

## 官方资料

- [Netty 引用计数规则](https://netty.io/wiki/reference-counted-objects.html)
- [ByteBuf retainedSlice](https://netty.io/4.2/api/io/netty/buffer/ByteBuf.html#retainedSlice--)
