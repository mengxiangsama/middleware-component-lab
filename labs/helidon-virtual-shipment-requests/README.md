# Helidon SE + Java 21 发货查询与虚拟线程

## 项目中解决什么问题

发货服务查询承运商信息时，有时要等上游返回。Helidon SE 4 的 WebServer 在虚拟线程上运行 HTTP 处理器，可以在处理器中用 Java 的阻塞式代码表达这段等待。实验让承运商请求暂停，同时发起查询本地发货状态的请求，核对两个处理器的线程类型和响应顺序。

## 怎么一起用

1. 使用 JDK 21，引入 Maven 依赖 `io.helidon.webserver:helidon-webserver:4.5.7`。用 `WebServer.builder()` 配置 `127.0.0.1`、动态端口和 HTTP 路由。
2. `GET /shipments/42/carrier` 的处理器在 `CountDownLatch` 上等候，模拟尚未返回的承运商查询。另一路 `GET /shipments/42/status` 直接返回本地状态。两个处理器在发出响应时将 `Thread.currentThread().isVirtual()` 写到实验响应头 `X-Lab-Virtual-Thread`。
3. 测试用两条 HTTP/1.1 连接访问两条路由。先等承运商处理器到达等待点，再查询发货状态。收到状态后解除等待，读取承运商响应，最后关闭客户端和服务器。

## 运行与验证

在仓库根目录使用 JDK 21 执行。

```bash
./mvnw -B -ntp -f labs/helidon-virtual-shipment-requests/pom.xml clean test
```

在 macOS ARM64、JDK 21.0.5、Helidon 4.5.7 实测，两个响应都为 HTTP 200，且 `X-Lab-Virtual-Thread: true`。

| 阶段 | 实测结果 |
| --- | --- |
| 承运商请求仍在等待 | 状态接口先返回 `READY` |
| 解除承运商请求的等待 | 承运商接口返回 `carrier-confirmed` |

实验使用本机请求、受控等待和虚拟线程标记来验证请求生命周期。

参阅 [Helidon 4.5.7 发布说明](https://github.com/helidon-io/helidon/releases/tag/4.5.7)、[Helidon SE 4 WebServer](https://helidon.io/docs/v4/se/webserver) 和 [Helidon SE 4 虚拟线程说明](https://helidon.io/docs/v4/se/introduction/)。
