# ZeroMQ + JeroMQ 按仓库订阅即时发货通知

发货服务要把状态更新即时推送给不同仓库的屏幕。ZeroMQ 可以用主题前缀分发同一连接上的消息。JeroMQ 是 Java 实现，应用可用 `XPUB` 从发布端观察订阅前缀，再发出启动后的第一批通知。[ZeroMQ Socket API](https://zeromq.org/socket-api/) · [JeroMQ 官方仓库](https://github.com/zeromq/jeromq)

| 组件 | 分工 |
| --- | --- |
| JeroMQ `XPUB` | 绑定 TCP 地址，接收订阅帧，向匹配的订阅者发布状态。 |
| JeroMQ `SUB` | 连到发布端，订阅仓库路径前缀，接收主题帧和正文帧。 |
| 发货应用 | 约定以斜杠结尾的仓库前缀，例如 `shipment/east/`。 |

## 怎么接入

1. 添加 `org.zeromq:jeromq:0.6.0`。在发布侧绑定 `XPUB`，两个仓库客户端使用 `SUB` 并调用 `subscribe(...)` 注册各自前缀。[Maven 依赖](pom.xml)
2. 发布侧用 `recv()` 读取订阅事件。第一个字节为 1 代表订阅，后续字节是前缀。本实验确认两个约定前缀都出现再发送。订阅帧用于判断当前前缀状态，业务处理确认需由应用另行设计。
3. 用 `sendMore(topic)` 再 `send(body)` 写入两帧。客户端用 `recvStr()` 读取主题，再读取正文。前缀匹配按消息第一帧执行。[ZeroMQ Pub/Sub 规范](https://rfc.zeromq.org/spec/29/)

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络。从仓库根目录运行。测试通过本机随机回环端口启动真实 JeroMQ TCP 套接字，结束时关闭。[测试代码](src/test/java/io/github/middlewarelab/zeromq/WarehouseSubscriptionTest.java)

```sh
./mvnw -B -ntp -f labs/zeromq-warehouse-subscription/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16、JeroMQ 0.6.0 上实测。

| 订阅端 | 收到的主题和正文 |
| --- | --- |
| `shipment/east/` | `shipment/east/status` · `SHIP-101:PACKED` |
| `shipment/west/` | `shipment/west/status` · `SHIP-102:SHIPPED` |

发布端先收到两种订阅，随后在线客户端各收一条。将西仓订阅扩大为 `shipment/` 的对照也收到了东仓通知，定向交付断言按预期失败。
