# JetStream 到点检查 + MySQL 扫描补漏

**解决什么问题？** 订单到期想尽快检查，但发布漏掉、Broker 临时停机、数据库回滚或消费确认丢失都不能漏关或重复归还。待付款订单最终以 MySQL 的到期时间和本地状态为准。

**怎么使用？** 已有 NATS 的项目用 JetStream 一次性 `@at` 到期发一条唤醒，保留 MySQL 周期扫描。消息消费者和扫描器调用同一个 [InnoDB 条件关单](../mysql-order-timeout/README.md)，数据库提交后才 ACK；扫描永远重新检查到期及订单状态。只有这条真实 NATS 路径经过联调，不能把结果套到 RocketMQ 的接口或确认语义。

| 部件 | 职责和接入点 |
| --- | --- |
| 下单服务 | 持久化预留、PENDING、到期时间后再安排消息；本例直接装入这些记录，模拟未发消息由扫描补偿。可靠发布和 Outbox 是可独立验证的后续步骤。 |
| JetStream | Stream 覆盖 `orders.schedule.*.*` 和 `orders.expiry.*`，开启 `allow_msg_schedules`。把订单 ID 发给排程 subject（如 `orders.schedule.11.original`），头 `Nats-Schedule: @at <RFC3339时间>` 和 `Nats-Schedule-Target: orders.expiry.11`，两者不能相同。生产为同一排程身份保留稳定的排程 subject；示例刻意发两个独立排程来测试重复。 |
| 消费与扫描 | 持久订阅只收目标 subject，显式 ACK。收到后用当前可信时间重新做状态迁移；已支付、已关单或未到期都不改库存。事务失败回滚并 NAK；确定已提交或安全无变化才 ACK。周期扫描每轮重置游标，独立于 Broker 可用性。 |

用 [MySQL schema.sql](../mysql-order-timeout/schema.sql)、[scan.sql](../mysql-order-timeout/scan.sql)、[close.sql](../mysql-order-timeout/close.sql) 和 [联调程序](integration.py)查看完整调用顺序。Python 客户端 2.13.0 的 StreamConfig 不暴露排程字段，例程用原生 JetStream create API 显式传配置；其他 SDK 可以检查等价配置，不能照搬 API 名称。Broker 的发布确认只表示保存了排程，不能证明订单已关闭。延迟触发与数据库不在同一事务里，必须保留补扫。

## 运行与验收

用非 root Linux x86_64（Python 3、pip、curl、tar、dpkg-deb、sha256sum）。脚本下载固定并校验的 NATS Server 2.15.3 和 MySQL 8.0.46 发行包，临时安装 nats-py 2.13.0 和 PyMySQL 1.1.2，只监听回环端口，不访问现网。

```sh
sh labs/nats-mysql-order-timeout/verify.sh
```

| 实验路径 | 独立读库结果 |
| --- | --- |
| 未到期提前唤醒，随后另有真正的排程消息 | 提前检查不关；JetStream 发布确认不等于投递，排程在目标 subject 到点后才可见。 |
| 同单两个独立排程；另一个订单提前付过 | 重复唤醒分别受理、跳过；已支付保留 7/11，已关订单两 SKU 仅恢复到 10/15 一次。 |
| 关单提交后故意不 ACK | 真实 JetStream 第 2 次投递，关单返回无需处理，库存不再增加，最后同步 ACK。 |
| 恢复首 SKU 后故障、完整回滚，返回 NAK | 旁观者确认 PENDING 与 7/11；Broker 再投时才关单到 10/15。 |
| 完全没有发布过排程 | 扫描第一轮收掉，第二轮无任何重复归还。 |
| Broker 到期前停止，到期后才用同一文件存储重启 | 停机期间扫描已完成关单；重启收到原来的迟到唤醒，库存保持 10/15。 |

2026-12-08 在 OpenAI 托管 Linux x86_64、CPython 3.12.16、真实单节点 JetStream 2.15.3（文件存储）和真实 MySQL 8.0.46 / InnoDB（TCP/TLS）联调。扫描循环在实验中以短间隔分批跑两轮，停机案例在 Broker 不可用时显式触发扫描；未验证外部调度平台集群、Broker 非正常断电或多副本、生产 ACL/TLS 与重试限额、真实支付回调/退款、订单写入+可靠发事件、RocketMQ 或生产延迟指标。

参考：[JetStream 排程消息头](https://docs.nats.io/reference/jetstream/api/headers/) · [NATS 2.15.3 官方发布](https://github.com/nats-io/nats-server/releases/tag/v2.15.3) · [消费确认](https://docs.nats.io/learn/jetstream/delivery-and-acknowledgment) · [业务场景](../../docs/scenarios/order-unpaid-timeout.md)。
