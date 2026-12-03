# RabbitMQ + Java 用预取与手动 ACK 分配发货任务

## 在项目中解决什么问题

同一发货队列有大件和普通面单。大件需要额外校验，处理时间长。RabbitMQ 给每个消费者配置 `prefetch=1` 后，一个正处理大件的 Worker 只能占用一条未确认消息。其他任务可以留在队列，交给仍有处理能力的 Worker。[RabbitMQ Consumer Prefetch](https://www.rabbitmq.com/docs/4.4/consumer-prefetch)

RabbitMQ 保存发货任务并控制每个消费者的未确认数量。Java Worker 从同一个持久队列接任务，在业务处理完后手动发 ACK，释放下一次接收额度。[消费者确认](https://www.rabbitmq.com/docs/4.4/confirms#consumer-acknowledgements)

## 怎么使用

1. Java 项目引入 `com.rabbitmq:amqp-client:5.38.0`。让 Worker 各自创建 Channel，并且在订阅前调用 `channel.basicQos(1, false)`。RabbitMQ 将这个限制用于各消费者。示例的两个 Worker 各有独立连接。[Java Client API](https://www.rabbitmq.com/client-libraries/java-api-guide) · [Java 客户端版本](https://github.com/rabbitmq/rabbitmq-java-client/releases/tag/v5.38.0)
2. 通过 `channel.basicConsume(queue, false, …)` 关闭自动确认。发货任务处理完成后，在收到该投递的 Channel 上执行 `channel.basicAck(deliveryTag, false)`，逐条确认。[Delivery tag 与确认范围](https://www.rabbitmq.com/docs/4.4/confirms#consumer-acks-delivery-tags)
3. 用 `rabbitmqctl list_queues -p prefetch_lab name messages_ready messages_unacknowledged` 查看待投递与未确认数量。部署时用实际 vhost，结合 Worker 并发度和任务耗时调整预取。本例每个 Worker 一次处理一件事，所以从 `1` 开始。[rabbitmqctl list_queues](https://www.rabbitmq.com/docs/man/rabbitmqctl.8#list_queues)

## 怎么运行和验证

需要 JDK 17、Docker、OpenSSL 和可下载 Maven 依赖的网络。从仓库根目录运行。

```sh
sh labs/rabbitmq-worker-prefetch/verify.sh
```

脚本启动固定摘要的 RabbitMQ 4.4.1 官方镜像，只向 `127.0.0.1` 发布随机 AMQP 端口，生成临时账号凭据，退出时清理容器和匿名数据卷。[RabbitMQ 4.4.1](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.4.1) · [官方镜像](https://hub.docker.com/_/rabbitmq)

| 验证步骤 | Broker 待投递 | Broker 未确认 |
| --- | ---: | ---: |
| 慢 Worker 收到大件 `oversize-100` 暂不确认，生产者随后写入 3 条面单 | 3 | 1 |
| 快 Worker 加入，收到并确认 `label-201`、`label-202`、`label-203` | 0 | 1 |
| 慢 Worker 确认大件 | 0 | 0 |
| 快 Worker 取消订阅后，慢 Worker 收到并确认随后发布的 `follow-up-204` | 0 | 0 |

实验依据实际收到的任务 ID 和 Broker 计数做断言。快 Worker 收到三条面单的先后不影响结果。[Java 集成测试](src/test/java/io/github/middlewarelab/rabbitmq/WorkerPrefetchTest.java)

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Docker Engine 27.3.1 上，用 RabbitMQ 4.4.1 和 Java Client 5.38.0 实测。快 Worker 确认三条面单时，Broker 仍显示大件未确认。慢 Worker 确认大件后收到新任务，最终两个计数都为 `0`。
