# Aeron IPC 在发货信号消费变慢时对发布端施加背压

订单服务在同一台机器上把发货信号交给调度任务。产生信号的速度超过订阅端处理速度时，发布端需要知道哪条记录还未写入，才能暂停上游或在时间预算内重试。Aeron 的 `Publication.offer()` 会报告 IPC 写入结果，订阅端继续读取后，发布端就有机会提交刚才被拒绝的记录。

| 组件 | 在项目中的分工 |
| --- | --- |
| Aeron MediaDriver | 管理本机 IPC 通道、共享日志缓冲区和发布窗口。 |
| `Publication` | 通过 `offer()` 尝试提交记录，并返回新位置或状态码。 |
| `Subscription` | 用 `poll()` 读取记录并推进消费位置，为后续发布恢复空间。 |

## 接入步骤

1. 引入 `io.aeron:aeron-driver`，启动一个嵌入式 MediaDriver，让 Aeron 客户端指向同一驱动目录。实验给驱动使用独立临时目录，配置 **64 KiB** IPC term 和 **8 KiB** 发布窗口。[Maven 配置](pom.xml) · [MediaDriver](https://aeron.io/docs/aeron/media-driver/)
2. 发布和订阅使用同一 `aeron:ipc` 通道及 stream ID。实验的 ID 为 101，每条记录 256 字节，长度低于这条 Publication 的单分片载荷上限。业务生产者和消费者需约定记录格式和字节序。[日志缓冲区](https://aeron.io/docs/aeron/log-buffers-images/)
3. 处理 `offer()` 返回值。正数表示记录已写到发布日志并返回新位置。遇到 `BACK_PRESSURED`（`-2`）时保留待提交的记录，退出本次发送或在有限时间内重试。遇到 `NOT_CONNECTED` 时先检查订阅连接，`ADMIN_ACTION` 可按同一时间预算重试。[发布状态码](https://aeron.io/docs/aeron/publications-subscriptions/)

```java
var subscription = aeron.addSubscription("aeron:ipc", 101);
var publication = aeron.addPublication("aeron:ipc", 101);
long result = publication.offer(record, 0, recordLength);
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。从仓库根目录运行。POM 已为测试 JVM 设置 Agrona 所需的模块访问参数。[Agrona DirectBuffer](https://aeron.io/docs/agrona/direct-buffer/)

```sh
./mvnw -B -ntp -f labs/aeron-ipc-back-pressure/pom.xml clean test
```

测试等待连接和发布窗口就绪，先保持订阅端连接但暂停 `poll()`，再连续发布。记录被拒绝后恢复轮询，核对已接受的记录，之后重试刚才被拒绝的同一条。每次等待至多 5 秒，结束时关闭客户端和 MediaDriver，并核对驱动目录已清理。[测试代码](src/test/java/io/github/middlewarelab/aeronipc/IpcBackPressureTest.java)

| 阶段 | 实测结果 |
| --- | --- |
| 订阅端暂停轮询 | 记录 1–29 写入成功。提交记录 30 返回 `BACK_PRESSURED`（`-2`），发布位置保持原值。 |
| 恢复轮询 | 首次排空收到 1–29。 |
| 重试同一条记录 30 | `offer()` 返回正数，最终接收序列准确为 1–30，每条出现一次。 |

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 Aeron 1.54.3 上实测，1 项测试通过。结果覆盖单机 IPC、一个发布者和一个订阅者。发布成功表示记录进入日志缓冲区，业务处理结果仍由订阅端应用确认。

## 官方资料

- [Aeron 1.54.3 发布记录](https://github.com/aeron-io/aeron/releases/tag/1.54.3) · [Publication 源码](https://github.com/aeron-io/aeron/blob/1.54.3/aeron-client/src/main/java/io/aeron/Publication.java)
