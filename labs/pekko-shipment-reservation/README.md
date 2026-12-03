# Apache Pekko Typed Actor + Java 管理发货单剩余箱位

多个发货工作者可能同时为同一张发货单申请箱位。如果都从同一份剩余数出发，可能合计占用超过可用量。给每张发货单创建一个 Pekko Typed Actor，由它在自己的邮箱中逐条处理申请，每次都按最新剩余箱位决定是否接受。

## 怎样接入

1. 引入 `org.apache.pekko:pekko-actor-typed_2.13:2.0.0`。从应用的 ActorSystem 创建 [ShipmentReservation](src/main/java/io/github/middlewarelab/pekko/ShipmentReservation.java) Actor，并按发货单号保存或查找它的 `ActorRef<Command>`。不同发货单有各自的 Actor 和剩余箱位。
2. 业务工作者通过 `tell(new Reserve(requestId, cartons, replyTo))` 发送申请。Actor 检查当前余量，接受后扣减，并把结果和剩余箱位发送到 `replyTo`。同一个 Actor 一次处理一条消息，两个工作者的请求先后取决于实际到达顺序。
3. 管理方可通过 `GetState` 查询余量，发货单处理完成后向 Actor 发送 `Stop`。需要跟踪生命周期时，可以观察 Actor 终止通知，再清理该发货单的引用。

## 运行验证

在仓库根目录用 JDK 17 运行。测试用 Pekko Actor TestKit 启动实际 ActorSystem。本例验证同进程内存状态和 Actor 生命周期，首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/pekko-shipment-reservation/pom.xml clean test
```

| 操作 | 实测结果 |
| --- | --- |
| 两个工作者分别给 `SHIP-101` 申请 2 箱，初始余量 3 箱 | 两个请求都收到回复，恰好一个通过，另一个被拒绝，剩余 1 箱 |
| 发出 `Stop`，等待 `SHIP-101` 的终止通知 | TestProbe 收到该 Actor 的终止通知 |
| 继续给 `SHIP-202` 申请 4 箱，初始余量 4 箱 | 申请通过，剩余 0 箱 |

## 官方资料

- [Apache Pekko 2.0.0 发行说明及 JDK 要求](https://pekko.apache.org/docs/pekko/current/release-notes/releases-2.0.html)
- [Typed Actor Java 用法](https://pekko.apache.org/docs/pekko/current/typed/actors.html) · [异步测试与 TestProbe](https://pekko.apache.org/docs/pekko/current/typed/testing-async.html)
