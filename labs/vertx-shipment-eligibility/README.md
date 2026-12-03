# Eclipse Vert.x 在进程内请求发货资格检查

## 在项目中解决什么问题

订单入口收到发货请求后，需要读取 SKU 库存来判断能否发货。入口和库存检查都部署在同一个 Vert.x 应用时，可以由入口向本地 Event Bus 发送请求，由部署在 worker 线程池的 verticle 读取库存并回复。库存不足是业务拒绝，检查处理器未部署或已下线是服务不可用，两种情况要让调用方分别处理。

## 怎么接入

1. 引入 [POM](pom.xml) 中的 `io.vertx:vertx-core:5.2.3`。把库存检查写入 [ShipmentEligibilityVerticle](src/main/java/io/github/middlewarelab/eventbus/ShipmentEligibilityVerticle.java)，用 `localConsumer("shipment.check-eligibility")` 注册处理器。若库存读取会阻塞，比如通过 JDBC 调用，在部署时使用 `DeploymentOptions.setThreadingModel(ThreadingModel.WORKER)`，让检查在 worker 池执行。部署返回的 `Future` 成功后再开放入口。[Worker verticle](https://vertx.io/docs/vertx-core/java/#worker_verticles) · [MessageConsumer.completion](https://vertx.io/docs/apidocs/io/vertx/core/eventbus/MessageConsumer.html#completion())
2. 入口在同一个 Vert.x 实例中用 `eventBus().request(address, body, options)` 发送带有 `shipmentId`、`sku` 和 `units` 的 JSON，设置 `setLocalOnly(true)` 和回复超时，通过返回的 `Future` 异步读取结果。处理器有结果就用 `message.reply(...)` 回复，库存不足就用 `message.fail(409, "insufficient-stock")` 返回约定错误。这里的 `409` 是 Event Bus 应用错误码，HTTP 入口可以按自己的接口约定映射。[Event Bus 请求应答](https://vertx.io/docs/vertx-core/java/#_point_to_point_and_request_response_messaging)
3. 调用方从 `ReplyException.failureType()` 区分 `RECIPIENT_FAILURE` 和 `NO_HANDLERS`。前者读取业务错误码，后者提示检查处理器不可用。本例是库存预检，真正占用库存时应用仍需在库存存储中完成校验和扣减。[ReplyFailure API](https://vertx.io/docs/apidocs/io/vertx/core/eventbus/ReplyFailure.html)

## 怎么运行和验证

使用 JDK 17，从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/vertx-shipment-eligibility/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/eventbus/ShipmentEligibilityTest.java) 启动真实 Vert.x 实例，部署本地 worker，使用库存为 6 的内存数据。发送、部署和卸载均用有超时的等待检查结果。

| 输入或操作 | 核对结果 |
| --- | --- |
| 申请发货 2 件 | 回复 `shipmentId=shipment-11`、`eligible=true` |
| 同一 SKU 申请发货 7 件 | `RECIPIENT_FAILURE`，错误码 `409`，消息 `insufficient-stock` |
| 发货数量为 0 | `RECIPIENT_FAILURE`，错误码 `400` |
| 卸载 worker 后向原地址再申请 2 件 | `NO_HANDLERS` |

Vert.x 5.2.3 与 JDK 17.0.16 实测通过。测试还核对两次库存读取都在 worker 线程执行。实验的通信范围为进程内的一个 Vert.x 实例。[Vert.x 5.2.3 发布记录](https://github.com/eclipse-vertx/vert.x/releases/tag/5.2.3)
