# 订单已付款，重发消息怎样只送一次积分？

**解决什么业务问题？** 会员 42 支付一单，应得 100 分。第一次消费已入账，确认前断开，随后生产者又给同一订单换了事件号。需要防止再加一次，也要把换会员或改分的消息交给人核查。

**建议怎么使用？** 先明确一笔奖励的身份。每单只送一次支付积分时，用订单号和奖励类型约束入账份数，另存事件号及其原始内容。同一应用的两个模块可以在本库登记投递。已有消息服务的独立消费者要先提交本地流水、余额或核查记录，再确认消息。

| 已有条件 | 推荐方案与取舍 |
| --- | --- |
| 订单和积分在同一 Spring Boot 应用、同一数据源 | [Spring Modulith](../../labs/spring-modulith/README.md) 在支付事务中登记投递，失败后可按登记 UUID 重投，无需另起 Broker。示例固定送 10 分，只验证同一会员，重复键直接返回，未实现同单换人的核查。 |
| 已用 JetStream，积分消费者能共享同一台机器上的 SQLite 文件 | [订单奖励流水与冲突核查](../../labs/nats-jetstream-sqlite/README.md#order-reward) 同时处理消费重投和生产者换号。要保留原始映射和流水，SQLite 写入串行，不能让多台机器各自拿本地库判重。 |
| 上游保证每笔奖励只有一个永不改值的事件号 | [原来的事件号去重](../../labs/nats-jetstream-sqlite/main.go) 可以挡住同一消息重投，表更小。若允许换号，示例中同一单会入账 200 分。同号换会员也无法留证。 |

## 在哪里接入、如何恢复

- **同应用**　在支付事务发布 `OrderPaid`，JDBC 登记投递目标。提交后 [OrderPaidListener](../../labs/spring-modulith/src/main/java/io/github/modulithlab/loyalty/OrderPaidListener.java) 在新事务写流水和余额。按 [集成测试](../../labs/spring-modulith/src/test/java/io/github/modulithlab/OrderPaidDeliveryTest.java) 重投未完成的原记录。只按完成时间清理已完成投递，保留业务流水。
- **独立消费**　从 `orders.paid` 拉取，按 [reward.go](../../labs/nats-jetstream-sqlite/reward.go) 调用 `handleReward`。同单同人同分只认一次，换号也保存映射。同号内容不同或同单奖励不符时，写入 `review`，用[只读查询](../../labs/nats-jetstream-sqlite/review.sql)区分事件首次绑定的会员和订单实际入账的会员。余额写入、核查写入或提交失败都不确认，修复后按原消息重试。确认结果未知时也沿用原身份。
- **选型边界**　先确认支付已由可信上游核实、订单号在商户范围内唯一，每单能领几次、是否分期和退款。若上游可能给出两份互相矛盾的奖励，先入账者未必正确。示例保留差异供调查，不自动改历史或补扣。

## 运行与验证

从仓库根按实际架构选择。两种方案分别测试。

```sh
# Go 1.24+ 和 C 编译器，内嵌单节点 JetStream 和临时 SQLite
(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go test -count=1 -v .)

# JDK 17+，Maven Wrapper，Spring Boot 与内存 H2
./mvnw -f labs/spring-modulith/pom.xml clean verify
```

- **2026-12-19，macOS arm64**　[Go 联调断言](../../labs/nats-jetstream-sqlite/reward_test.go)与[实测结果](../../labs/nats-jetstream-sqlite/README.md#order-reward)。Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1。首单重投和换号后仍为 100 分。另两单在故障恢复和双连接并发后分别增加 30 和 20 分，合计 150 分、3 笔奖励、4 条核查记录、待确认 0。原事件号示例在 2026-11-24 验证过断连重投，本次复跑通过。
- **2026-12-19，macOS arm64**　[同应用回归](../../labs/spring-modulith/README.md#paid-order-check)。JDK 21.0.5、Maven 3.9.11、Spring Boot 3.5.16、Spring Modulith 1.4.14、H2 2.3.232。支付先完成，积分失败后按原号恢复，重发后仍为 10 分和 1 条流水。内存库、同步执行器，未验证异步并发。
- 均为合成业务数据，未接真实支付、跨库钱包或退款追缴。若问题发生在支付渠道通知，先看[支付回调](payment-notify-idempotency.md)。审批补发看[手工补发积分](loyalty-grant-reconciliation.md)，按进度多轮领取看[循环任务领奖](repeatable-reward-claim.md)。
