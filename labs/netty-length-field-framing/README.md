# Netty + TCP 按长度字段拆分发货消息

## 在项目中解决什么问题

发货扫描终端在一条 TCP 长连接上发送多条消息。接收端一次读取可能只拿到半条消息，也可能读到前一条的尾部和下一条完整消息。双方约定每条消息先写固定长度的帧头，Netty 根据帧头拆出完整消息后再交给业务处理器。[Netty 4.x 用户指南](https://netty.io/wiki/user-guide-for-4.x.html) · [长度字段解码器](https://netty.io/4.2/api/io/netty/handler/codec/LengthFieldBasedFrameDecoder.html)

## 终端与 Netty 怎么一起用

1. 约定帧结构为 `4 字节大端长度 + UTF-8 正文`。长度只包含正文的字节数。例如 `101|已扫描` 的正文占 13 字节，帧一共有 17 字节。终端先把文本编码为 UTF-8，再填写长度并发送。
2. 入站使用 `LengthFieldBasedFrameDecoder(ByteOrder.BIG_ENDIAN, 1028, 0, 4, 0, 4, true)`。长度字段从偏移 `0` 开始，占 `4` 字节。完整帧上限 `1028` 包含帧头，业务处理器最多收到 `1024` 字节的正文。帧头读全后发现声明长度超出上限，会立即抛出 `TooLongFrameException`。例子在该连接的异常处理里关闭连接。[Netty 长度字段与 `failFast`](https://netty.io/4.2/api/io/netty/handler/codec/LengthFieldBasedFrameDecoder.html)
3. 出站使用 `LengthFieldPrepender` 给回复加上同样的长度字段。示例回显完整正文，用于核对两端读到的边界；在业务系统中，可在同一位置解析发货事件并生成自己的回复。[Netty 长度字段编码器](https://netty.io/4.2/api/io/netty/handler/codec/LengthFieldPrepender.html)

## 怎么运行和验证

准备 JDK 17，从仓库根目录运行。仓库的 Maven Wrapper 使用 [POM](pom.xml) 中固定的 Netty 4.2.21.Final。构建输出写入临时目录，测试退出后清理。[Netty 4.2.21.Final](https://github.com/netty/netty/releases/tag/netty-4.2.21.Final)

```sh
(
    set -e
    build_dir=$(mktemp -d)
    trap 'rm -r -- "$build_dir"' EXIT
    ./mvnw -B -ntp -f labs/netty-length-field-framing/pom.xml -Dlab.buildDir="$build_dir" test
)
```

[测试代码](src/test/java/io/github/middlewarelab/nettyframes/ShipmentFrameTest.java)通过 `EmbeddedChannel` 精确控制进入解码器的字节分块，也在 `127.0.0.1` 随机端口启动真实的 Netty TCP 监听。2026-12-03 在 macOS 26.5 ARM64、Java 17.0.16 和 Netty 4.2.21.Final 上运行两次，每次 3 项测试均通过。[Netty EmbeddedChannel API](https://netty.io/4.2/api/io/netty/channel/embedded/EmbeddedChannel.html)

| 验证项 | 实测结果 |
| --- | --- |
| 分次输入帧头和不完整的 UTF-8 正文 | 解码器等待，业务端暂时收不到消息。 |
| 一次输入第一条的剩余正文和完整的第二条 | 依次得到 `101\|已扫描` 和 `102\|已扫描` 两条正文。 |
| 分别输入 1024 字节正文和声明为 1025 字节的帧头 | 上限内的正文正常交付，超长帧头立即触发 `TooLongFrameException`。 |
| 服务器和客户端通过真实 TCP 通信 | 正常连接分别读回两条消息，超长帧所在连接关闭，服务器监听保持运行。 |
