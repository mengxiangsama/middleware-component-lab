# JobRunr + H2 持久化发货拣货任务

## 在项目中解决什么问题

订单接口登记发货任务后，拣货 Worker 可能还没启动，接单应用也可能先退出。JobRunr 把待执行的方法和参数存入数据库。Worker 后续启动时，从同一数据库领取任务并写入拣货单。调用方持有 Job ID，可查询执行状态。[JobRunr 后台任务](https://www.jobrunr.io/en/documentation/background-methods/)

| 组件 | 分工 |
| --- | --- |
| 应用与 `JobScheduler` | 登记发货号和仓库，返回 Job ID。 |
| JobRunr SQL 存储与 H2 | 将任务参数及状态保存在文件里。 |
| `BackgroundJobServer` 与拣货服务 | 领取并执行已登记任务，把业务结果写入 `shipment_pick_list`。 |

## 怎么使用

1. Java 项目引入 `org.jobrunr:jobrunr:9.1.0`，加入 JSON 序列化库与 JDBC 驱动。本例使用 Gson 和 H2。通过 `SqlStorageProviderFactory.using(dataSource)` 建立 SQL 存储。[Maven 依赖](pom.xml) · [JobRunr 序列化](https://www.jobrunr.io/en/documentation/serialization/) · [H2 存储](https://www.jobrunr.io/en/documentation/storage/h2/)
2. 发布方初始化 JobRunr 并调用 `scheduler.<PrepareShipment>enqueue(id, job -> job.createPickList("SHIP-1042", "east"))`，保存 Job ID。这个进程只登记任务，可以单独运行和退出。[任务登记 API](https://www.jobrunr.io/en/documentation/background-methods/enqueueing-jobs/)
3. Worker 使用同一个数据库和对应的 Job 方法签名，配置 `JobActivator` 提供业务服务，再启动 `BackgroundJobServer`。业务方法把拣货单写入数据库。部署多个同时运行的应用进程时，可配置它们共同访问 MySQL 等支持的 SQL 存储。实验的嵌入式 H2 文件由先后运行的 JVM 打开。[Fluent API 配置](https://www.jobrunr.io/en/documentation/configuration/fluent/) · [MySQL 存储](https://www.jobrunr.io/en/documentation/storage/mysql/)

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络，从仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/jobrunr-persistent-shipment-job/pom.xml clean test
```

测试在临时目录创建 H2 文件库，依次启动两个独立 JVM。确认生产方退出后才启动 Worker。Worker 配置单线程执行器并以 5 秒轮询间隔取任务，测试根据实际持久状态等待它完成。测试结束后移除临时文件。[进程示例](src/test/java/io/github/middlewarelab/jobrunr/ShipmentJobProcess.java) · [业务方法](src/main/java/io/github/middlewarelab/jobrunr/PrepareShipment.java)

| 阶段 | 检查结果 |
| --- | --- |
| 生产者登记后退出 | Job 状态为 `ENQUEUED`，独立 JDBC 读取到 0 条拣货单。 |
| 新 Worker 启动 | 执行前在同一个库查看到原 Job ID，仍为 `ENQUEUED`。启动后该 Job 进入 `SUCCEEDED`，状态历史只有一次 `PROCESSING`。 |
| Worker 退出后 | 独立 JDBC 读取到一条 `SHIP-1042 / east / READY_FOR_PICKING` 拣货单。 |

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、JobRunr 9.1.0、Gson 2.15.0 和 H2 2.5.252 上实测。两个 JVM 均正常退出，任务 ID 在前后两个进程保持一致，拣货单行数为 `0 → 1`。[JobRunr 9.1.0](https://github.com/jobrunr/jobrunr/releases/tag/v9.1.0)
