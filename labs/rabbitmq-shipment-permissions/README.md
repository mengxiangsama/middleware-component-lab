# RabbitMQ 用 vhost 分开发货事件的发布和消费权限

## 在项目中解决什么问题

订单服务发布待发货事件，发货服务读取并确认任务。两边使用独立账号后，RabbitMQ 可按 vhost 和资源名称限制各自能执行的操作。部署账号预先声明交换机、队列及绑定，订单服务只写发货交换机，发货服务只读自己的队列。[资源权限](https://www.rabbitmq.com/docs/access-control#authorisation-how-permissions-work) · [Virtual Hosts](https://www.rabbitmq.com/docs/vhosts)

`订单服务 → shipment.events 交换机 → shipment.ready 队列 → 发货服务`

## 怎么使用

1. 创建 `shipping_lab` vhost，用部署账号创建 direct 交换机 `shipment.events` 和队列 `shipment.ready`，按路由键 `shipment.ready` 绑定。名称和绑定在 [Java 测试](src/test/java/io/github/middlewarelab/rabbitmq/ShipmentPermissionsTest.java) 中可查。
2. 为订单服务和发货服务分别创建账号。以下命令按 `configure`、`write`、`read` 的顺序赋权。`^$` 表示不匹配资源名，点号用 `[.]` 匹配字面字符。[rabbitmqctl](https://www.rabbitmq.com/docs/man/rabbitmqctl.8#User_Management)

   ```sh
   rabbitmqctl set_permissions -p shipping_lab orders_publisher '^$' '^shipment[.]events$' '^$'
   rabbitmqctl set_permissions -p shipping_lab shipment_worker '^$' '^$' '^shipment[.]ready$'
   rabbitmqctl list_permissions -p shipping_lab
   ```

3. Java 引入 `com.rabbitmq:amqp-client:5.38.0`。应用通过 `ConnectionFactory` 设置 `virtualHost=shipping_lab` 及各自的凭据。订单服务在指定交换机上执行 `basicPublish`。发货服务读取指定队列，完成处理后执行 `basicAck`。本实验通过 `basicGet` 取出一条消息并验证回复，持续消费场景可用同一队列的 `basicConsume`。[Java API](https://www.rabbitmq.com/client-libraries/java-api-guide) · [AMQP 权限表](https://www.rabbitmq.com/docs/access-control#authorisation-how-permissions-work)

资源权限匹配交换机和队列名。本例的 direct 交换机只绑定一个路由。需要按路由键授权时，可选用 topic 交换机并配置 topic permissions。[Topic 权限](https://www.rabbitmq.com/docs/access-control#topic-authorisation)

## 怎么运行和验证

需要 Java 17、Docker、OpenSSL 和可下载 Maven 依赖的网络。在仓库根目录运行。脚本启动 RabbitMQ 4.4.1 的临时容器，只把 AMQP 端口绑定到环回地址，使用随机实验密码，结束后清理容器与匿名卷。[RabbitMQ 4.4.1](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.4.1) · [官方镜像](https://hub.docker.com/_/rabbitmq)

```sh
sh labs/rabbitmq-shipment-permissions/verify.sh
```

| 发起者 | 操作 | Broker 与业务结果 |
| --- | --- | --- |
| 订单服务 | 向 `shipment.events` 发布 `order-101` | 收到发布确认 |
| 发货服务 | 读取 `shipment.ready` 并手动 ACK | 收到原始消息且确认后队列为空 |
| 订单服务 | 读取发货队列 | 返回 `403 ACCESS_REFUSED` |
| 发货服务 | 向发货交换机发布 | 返回 `403 ACCESS_REFUSED`，未产生额外消息 |
| 两个业务账号 | 主动声明队列 | 各自收到 `403 ACCESS_REFUSED` |

测试检查了拒绝码、对应 AMQP 操作及仍打开的连接。被拒绝的 Channel 关闭后，同一连接可重新开启 Channel 执行获准的操作。

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16、Docker Engine 27.3.1、RabbitMQ 4.4.1 与 Java 客户端 5.38.0 上实测。四次越权操作均收到 AMQP 403，订单事件正常发布、入队并确认。
