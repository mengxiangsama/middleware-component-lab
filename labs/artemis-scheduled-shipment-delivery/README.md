# Apache Artemis + Jakarta JMS 延迟发送提货提醒

订单服务要安排稍后发送提货预约提醒，同时继续处理已经可以发货的任务。Java 生产者用 Jakarta JMS 指定消息的最早投递时间，Artemis 把提醒暂存在调度区。消费者在同一个队列里可以先收到后来发送的即时发货任务，到期后再收到提醒。

要在改期、取消或已取货后阻止旧提醒，直接看[站内提醒与漏发补扫](#pickup-inbox)。下方先验证队列投递顺序。

## 怎样接入

1. 应用引入 `org.apache.artemis:artemis-jakarta-client:2.57.0`。在 Broker 配置 `ANYCAST` 地址和队列，创建 `JMSContext`、生产者及消费者。
2. 发送预约提醒前对生产者调用 `setDeliveryDelay(5000)`，然后发送消息。这个值以毫秒为单位，并会应用到同一生产者接下来的消息。用同一个生产者发即时任务时，先调用 `setDeliveryDelay(0)`。
3. 消费者按业务消息处理。应用可通过发送消息的 `JMSDeliveryTime` 核对最早投递时间，Artemis 也记录对应的队列调度时间。实际到达时间取决于 Broker 和消费者的运行状态。

## 运行验证

在仓库根目录使用 JDK 17 运行。测试启动 Artemis 2.57.0 内存 Broker，经进程内连接收发真实 JMS 消息。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test
```

| 时序 | 实测结果 |
| --- | --- |
| 先发送 `SHIP-101` 的提货提醒，再发送 `SHIP-202` 的即时发货任务 | 消费者先收到 `dispatch:SHIP-202` |
| 提醒到期前 | Broker 队列中有 1 条待调度消息，其调度时间与提醒的 `JMSDeliveryTime` 一致。短等待内消费者返回空 |
| 到期后 | 消费者收到 `remind-pickup:SHIP-101`，接收时间不早于调度时间，待调度消息数变为 0 |

测试验证投递顺序、调度时间和消息身份。实验范围是单次内存 Broker 启动期间的投递。

## 官方资料

- [Apache Artemis 2.57.0](https://artemis.apache.org/components/artemis/download/) · [定时消息](https://artemis.apache.org/components/artemis/documentation/latest/scheduled-messages.html) · [进程内嵌入 Artemis](https://artemis.apache.org/components/artemis/documentation/latest/embedding-artemis.html)
- [Jakarta Messaging 投递延迟](https://jakarta.ee/specifications/messaging/3.1/jakarta-messaging-spec-3.1.html#message-delivery-delay)

<a id="pickup-inbox"></a>

## 预约取消了，延时提货消息还是来了，怎样避免误提醒？

**解决什么业务问题？** 预约 103 从下午三点改到四点，又改回三点。旧消息的预约号和时刻都能对上，但它对应的是第一次预约。还有人已取货、取消，或者预约已提交而消息没发出去。目标是在有效窗口内，当前版本最多有一条对该会员可见的站内信。改约后旧信立即从后续查询中消失，漏发时能在窗口内补建。

**建议怎么使用？** 小门店可先定期扫描同一业务库，允许一个扫描周期的延迟。已有 Artemis、希望更快触发时，加一条延时消息路径。消息只带预约号和版本，两路调用同一段数据库逻辑。若只需要队列的最早投递时间，沿用上面的单组件示例。见[业务选择](../../docs/scenarios/pickup-reminder.md)。

### 接入四处

1. **预约写入。** [PickupReminder.initialize](src/test/java/io/github/middlewarelab/artemis/PickupReminder.java) 在新 H2 文件建表。预约号不复用，所属会员固定。用 UTC 毫秒表示提醒起点和截止点，窗口左闭右开。按[测试中的 ready 与 change](src/test/java/io/github/middlewarelab/artemis/PickupReminderTest.java)新增和修改，改约、取消、取货都用旧版本和 READY 作条件并递增版本。更新零行要重查，不能按旧意图覆盖。示例不负责预订车位或计算当地时区。
2. **预约提交后。** 需要快速触发时，调用 `schedule`，向专用 ANYCAST 队列 `pickup.reminders` 发送消息。生产者每次新建，延迟按剩余毫秒计算。预约提交与发消息分开，漏发由扫描处理。重复发送即便消息 ID 不同，也按同一预约版本判断。
3. **消费和补扫。** 每个 Worker 独占一个 `SESSION_TRANSACTED` 上下文，每次只接收一条再调用 `consume`。不要把多条已接收消息放进同一事务。另由应用定期调用 `sweepOne`，每次最多一条，按到期时间和编号排序，跳过已锁行。给每轮设置次数或时间上限，返回 IDLE 时结束当轮，下一轮继续。忙行不代表已经办完。
4. **站内信读取。** 用认证过程确定的会员编号调用 `visible`，关联预约当前版本、READY 状态与时间窗口。取货、取消、再次改约或过期后，历史行仍在，但后续查询不再展示。不要把历史表直接作为收件箱。已读内容和外部推送无法靠此查询撤回。

### 两条触发路径怎样协调

`issue` 锁定预约后才读时钟。预约版本不符、已关闭、提前、过期都不写信。有效时先查已有记录，缺失才插入，主键是 `(booking_id, rev)`。扫描通过 `FOR UPDATE SKIP LOCKED` 选一条候选，随后也走这段检查。可见性以查询时为准，不承诺在截止前一定完成提交。

| 失败位置 | 处理与恢复 |
| --- | --- |
| 交易先改约或取消 | 旧消息按过期版本处理。新预约按新版本重新触发。 |
| 站内信先落库，随后取货 | 保留处理历史，按当前状态和版本隐藏旧信。 |
| H2 写失败 | 回滚 H2 和本次 JMS 接收，待重投。持续失败要配置退避、死信和告警。 |
| H2 已提交，JMS 接收未提交 | 重投命中已有记录，提交本次接收。两次提交之间没有分布式事务。 |
| 未发消息、消息提前或锁被占用 | 提前消息正常结束，扫描仍用当前时钟与库中时间字段比对。调度必须在窗口内获得执行机会。超过截止只留待核查，停止补发。 |

### 运行与结果核对

[独立 Maven 模块](pom.xml)使用 Apache Artemis 2.57.0、Jakarta Messaging API 3.1.0、H2 2.5.252。运行使用 JDK 17 或 21。首次运行需要取得 Maven 依赖。无需 Docker 或端口，使用[进程内 Broker](src/test/java/io/github/middlewarelab/artemis/TestBroker.java)和 JUnit 临时文件目录。仓库根运行下列命令，同时覆盖上面的原始顺序测试。

```sh
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test
```

2026-12-22，macOS 26.5 arm64。用已有 Maven 3.9.11 和隔离依赖目录执行同一模块的 `clean test`，JDK 17.0.16 两次、21.0.5 一次，每次 5 个测试全部通过。未将 Wrapper 在线下载计为本轮实测。[四项业务测试](src/test/java/io/github/middlewarelab/artemis/PickupReminderTest.java)直接查询落库记录、会员可见性和消息投递次数。输出顺序可能不同。

```text
scheduled=4 stale=3 visible=103/v3; rebook hides v3; pickup hides v4
H2 failure -> 0; JMS deliveries=1,2,3 -> 1 notice; scan + JMS + resend -> 1
H2 reopen without broker: early=301 missing=302 recovered; expired=303 hidden
locked 401 skipped then expired; 402 written; 403 history retained but hidden
```

- 101 取消、102 已取、103 改走再改回。四条真实延时消息中只写入 103 的第 3 版，其他会员不可见。第 4 版补扫建信，取货后两条历史都不可见。
- 201 用临时 CHECK 约束制造数据库写失败，第二次投递在 H2 提交后显式回滚 JMS 接收，第三次投递按重复处理。三次消息 ID 相同。202 并发执行补扫与消息消费，又重发一条，最终只有一行。
- 301 提前收到、302 没有发消息、303 已过期。关闭 Broker 及全部连接后重开 H2 文件，只扫描补建 302 和 301。401 的锁等待由 H2 会话表核实，402 未被拖住，403 到期后仍有历史且不再可见。

**验证边界。** 真实单机内存 Broker 和文件库。显式回滚制造重投，未实测断网丢回包、进程崩溃、持久 Broker 恢复、集群、外部短信、真实认证或长期定时器。客户端和扫描共用本机时钟，需评估时钟偏差与锁等待。若业务要求过期仍送达，应另定补偿规则。

[定时投递](https://artemis.apache.org/components/artemis/documentation/latest/scheduled-messages.html) · [Artemis 2.57.0 测试](https://raw.githubusercontent.com/apache/artemis/2.57.0/tests/integration-tests/src/test/java/org/apache/activemq/artemis/tests/integration/scheduling/ScheduledMessageTest.java) · [重投与死信](https://artemis.apache.org/components/artemis/documentation/latest/undelivered-messages.html) · [Jakarta Messaging 3.1](https://jakarta.ee/specifications/messaging/3.1/jakarta-messaging-spec-3.1.html) · [H2 行锁](https://h2database.com/html/commands.html#select) · [H2 文件库](https://h2database.com/html/features.html)
