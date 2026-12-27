# Apache Artemis + Jakarta JMS 延迟发送提货提醒

订单服务要安排稍后发送提货预约提醒，同时继续处理已经可以发货的任务。Java 生产者用 Jakarta JMS 指定消息的最早投递时间，Artemis 把提醒暂存在调度区。消费者在同一个队列里可以先收到后来发送的即时发货任务，到期后再收到提醒。

要在改期、取消或已取货后阻止旧提醒，直接看[站内提醒与漏发补扫](#pickup-inbox)。队列中断后要区分旧消息和有效积压，见[持久化与重启](#pickup-restart)。下方先验证队列投递顺序。

## 怎样接入

1. 应用引入 `org.apache.artemis:artemis-jakarta-client:2.57.0`。在 Broker 配置 `ANYCAST` 地址和队列，创建 `JMSContext`、生产者及消费者。
2. 发送预约提醒前对生产者调用 `setDeliveryDelay(5000)`，然后发送消息。这个值以毫秒为单位，并会应用到同一生产者接下来的消息。用同一个生产者发即时任务时，先调用 `setDeliveryDelay(0)`。
3. 消费者按业务消息处理。应用可通过发送消息的 `JMSDeliveryTime` 核对最早投递时间，Artemis 也记录对应的队列调度时间。实际到达时间取决于 Broker 和消费者的运行状态。

## 运行验证

在仓库根目录使用 JDK 17 运行。原顺序测试启动 Artemis 2.57.0 内存 Broker，经进程内连接收发真实 JMS 消息。全模块另含 H2 与持久队列测试，两个中断用例各启动一个独立子 JVM，在不同位置异常退出。首次运行需要下载 Maven 依赖。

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

1. **预约写入。** [PickupReminder.initialize](src/test/java/io/github/middlewarelab/artemis/PickupReminder.java) 在新 H2 文件建表。预约号不复用，所属会员固定。用 UTC 毫秒表示提醒起点和截止点，窗口左闭右开。按[测试中的 ready 与 change](src/test/java/io/github/middlewarelab/artemis/PickupFixture.java)新增和修改，改约、取消、取货都用旧版本和 READY 作条件并递增版本。更新零行要重查，不能按旧意图覆盖。示例不负责预订车位或计算当地时区。
2. **预约提交后。** 需要快速触发时，调用 `schedule`，向专用 ANYCAST 队列 `pickup.reminders` 发送消息。生产者每次新建，延迟按剩余毫秒计算。预约提交与发消息分开，漏发由扫描处理。重复发送即便消息 ID 不同，也按同一预约版本判断。
3. **消费和补扫。** 每个 Worker 独占一个 `SESSION_TRANSACTED` 上下文，每次只接收一条再调用 `consume`。不要把多条已接收消息放进同一事务。另由应用定期调用 `sweepOne`，每次最多一条，按提醒开始时间和编号排序，跳过已锁行。返回一行仍可能锁住多笔，窗口长短不一时改用[临期优先补扫](#pickup-backlog)。给每轮设置次数或时间上限，返回 IDLE 时结束当轮，下一轮继续。忙行不代表已经办完。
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

2026-12-22，macOS 26.5 arm64。用已有 Maven 3.9.11 和隔离依赖目录执行同一模块的 `clean test`，JDK 17.0.16 两次、21.0.5 一次，当时每次 5 个测试全部通过。加入下方的重启测试后全模块共 6 项。未将 Wrapper 在线下载计为本轮实测。[四项业务测试](src/test/java/io/github/middlewarelab/artemis/PickupReminderTest.java)直接查询落库记录、会员可见性和消息投递次数。输出顺序可能不同。

```text
scheduled=4 stale=3 visible=103/v3; rebook hides v3; pickup hides v4
H2 failure -> 0; JMS deliveries=1,2,3 -> 1 notice; scan + JMS + resend -> 1
H2 reopen without broker: early=301 missing=302 recovered; expired=303 hidden
locked 401 skipped then expired; 402 written; 403 history retained but hidden
```

- 101 取消、102 已取、103 改走再改回。四条真实延时消息中只写入 103 的第 3 版，其他会员不可见。第 4 版补扫建信，取货后两条历史都不可见。
- 201 用临时 CHECK 约束制造数据库写失败，第二次投递在 H2 提交后显式回滚 JMS 接收，第三次投递按重复处理。三次消息 ID 相同。202 并发执行补扫与消息消费，又重发一条，最终只有一行。
- 301 提前收到、302 没有发消息、303 已过期。关闭 Broker 及全部连接后重开 H2 文件，只扫描补建 302 和 301。401 的锁等待由 H2 会话表核实，402 未被拖住，403 到期后仍有历史且不再可见。

**上述五项的验证边界。** 真实单机内存 Broker 和文件库。显式回滚制造重投，未实测断网丢回包、进程崩溃、持久 Broker 恢复、集群、外部短信、真实认证或长期定时器。客户端和扫描共用本机时钟，需评估时钟偏差与锁等待。若业务要求过期仍送达，应另定补偿规则。

[定时投递](https://artemis.apache.org/components/artemis/documentation/latest/scheduled-messages.html) · [Artemis 2.57.0 测试](https://raw.githubusercontent.com/apache/artemis/2.57.0/tests/integration-tests/src/test/java/org/apache/activemq/artemis/tests/integration/scheduling/ScheduledMessageTest.java) · [重投与死信](https://artemis.apache.org/components/artemis/documentation/latest/undelivered-messages.html) · [Jakarta Messaging 3.1](https://jakarta.ee/specifications/messaging/3.1/jakarta-messaging-spec-3.1.html) · [H2 行锁](https://h2database.com/html/commands.html#select) · [H2 文件库](https://h2database.com/html/features.html)

<a id="pickup-restart"></a>

## 门店自提提醒积压到重启后，哪些还能发？

**解决什么业务问题？** 501 的站内信已入库，消费者还没确认消息就和 Broker 一起退出。另有四条提醒停在调度队列。恢复时有的已过期，有的已改约，有的被门店补扫写过。怎样证明该提醒的人收到了，也没人多收一条？

**建议怎么使用？** 能等下一轮扫描时，直接用[预约库补扫](#pickup-inbox)。已有 Artemis 且需要恢复已提交的唤醒消息时，保留队列和日志目录，同时继续扫预约库。先核对停机时间和剩余有效窗口。预约提交后从未发出的消息只能从业务记录找回。过期后是否另行联系客户要由业务决定。

### 接入与恢复

1. [TestBroker.persistent](src/test/java/io/github/middlewarelab/artemis/TestBroker.java) 打开持久化，使用持久 ANYCAST 队列、NIO 日志及事务和非事务同步写。重启复用原节点的 bindings、journal、paging 和 large-messages 目录，只允许一个实例打开。示例只用进程内连接 `vm://34`，不监听网络。不要把测试的无鉴权配置用于对外服务。
2. [PickupReminder.schedule](src/test/java/io/github/middlewarelab/artemis/PickupReminder.java) 使用 `PERSISTENT` 和剩余延迟。预约先提交，事务发送方还要调用 `sender.commit()`。只给消息设持久标志无法弥补内存队列或丢失的数据卷。延迟决定何时最早可以收取，业务截止由预约库判定。
3. 停机期间库仍可用时，继续有上限地调用 `sweepOne`。恢复后每次事务只取一条，调用 `consume`。锁住预约，核对版本、状态、当前时间和已有信件。先提交 H2 再确认接收。数据库写失败回滚重投，确认结果不明仍按预约号与版本查重。即使投递次数没有反映中断前那次接收，也不能多写一条。
4. [中断与恢复测试](src/test/java/io/github/middlewarelab/artemis/PickupRestartTest.java)在独立子 JVM 运行真实 Broker 和消费者。刻意把首条接收拆到 `deliver` 提交后，用新连接核实 501 已存在。确认其余四条仍在调度区后，子进程调用 `halt(73)`，不提交接收，不执行关机清理。父进程在到期前核实退出码并改约，等所有计划时间及 504 截止点过去，再补扫一条。恢复时不重新发送。测试保存的节点号和消息 ID 只作比对，决定是否写信时只读业务库。

### 复现与验收

使用同一 [pom.xml](pom.xml)，JDK 17 或 21，Maven 3.9.11。首次需要取得依赖。仓库根运行，单独检查恢复过程后再回归整个模块。未安装 Maven 可用仓库的 `./mvnw` 代替 `mvn`。

```sh
module=labs/artemis-scheduled-shipment-delivery
mvn -B -ntp -f "$module/pom.xml" -Dtest=PickupRestartTest clean test
grep 'Tests run:' "$module/target/surefire-reports/io.github.middlewarelab.artemis.PickupRestartTest.txt"
mvn -B -ntp -f "$module/pom.xml" clean test
```

先看单测报告中 1 项成功、无失败或跳过，再核对以下三行。全模块应为 6 项成功。

```text
worker halt=73 unacked=501 scheduled=4; offline scan=502; moved=503/v2 expired=504
original IDs=5 duplicate=501,502 stale=503/v1 expired=504 written=505
scan=503/v2 visible=4 other member=0 reopened queue=0
```

| 预约 | 恢复前 | 用原消息恢复后的断言 |
| --- | --- | --- |
| 501 | 站内信已提交，接收未提交 | 同一消息再到，命中已有信 |
| 502 | 停机时优先补扫一条，已写入 | 命中补扫结果，不再新增 |
| 503 | 从第 1 版改到第 2 版，未发新版消息 | 旧版被拒，补扫前查不到信，再扫只建第 2 版 |
| 504 | 等待期间窗口结束 | 已过期，历史表也没有这条信 |
| 505 | 在窗口内，未被补扫 | 仅靠日志恢复的延时消息写入 |

**2026-12-22 实测。** macOS 26.5 arm64，Apache Artemis 2.57.0、Jakarta Messaging API 3.1.0、H2 2.5.252。Maven 使用本机已有依赖的隔离副本离线执行。JDK 17.0.16 和 21.0.5 均通过全模块测试。先后核对同一节点、5 个原始消息 ID、每个预约版本的处理结果和 `notice` 的完整集合，不依赖出队顺序。最终会员 71 可见四条，另一会员可见零条。确认后正常停机再开，同一节点队列消息和待调度数均为零。

**边界。** 这里只验证单节点进程异常退出和少量积压。中断前 H2 已正常关闭最后一个连接。未验证数据库进程写入时崩溃、断电、磁盘损坏、集群切换、持续调度容量、跨机时钟或短信送达。长时间暂停可能错过所有有效窗口。测试用真实时钟，若机器在子进程退出前已错过计划时间，应复核测试前提。

[Artemis 2.57.0 持久化](https://github.com/apache/artemis/blob/2.57.0/docs/user-manual/persistence.adoc) · [调度消息恢复示例](https://github.com/apache/artemis/blob/2.57.0/tests/integration-tests/src/test/java/org/apache/activemq/artemis/tests/integration/scheduling/ScheduledMessageTest.java) · [崩溃后的投递次数](https://github.com/apache/artemis/blob/2.57.0/docs/user-manual/undelivered-messages.adoc) · [Jakarta Messaging 3.1](https://jakarta.ee/specifications/messaging/3.1/jakarta-messaging-spec-3.1.html) · [H2 文件库关闭](https://h2database.com/html/features.html)

<a id="pickup-backlog"></a>

## 站内信只能分批补，先提醒谁？

**解决什么业务问题？** 门店恢复补扫时有 258 笔有效预约。1 至 256 早已可以提醒，但离截止还有两分钟。901 和 902 刚进入窗口，三秒后就截止。假设本轮只能写两封，下轮才恢复容量。优先照顾最早开始的，还是最早结束的？

**建议怎么使用？** 窗口差异大时，优先补最早结束的，限定候选数和成功写入数。窗口相近、并发少且重视先来先服务时，保留原来的 `sweepOne`。只需补漏可单用 H2。若已有队列，仍用 [Artemis 到点触发](#pickup-inbox)分摊正常流量。补扫从预约库取候选，不依赖队列里一定有消息。参见[场景选择](../../docs/scenarios/pickup-reminder.md#pickup-backlog)。

### 接到现有任务

复用 [H2 表、写信与消费逻辑](src/test/java/io/github/middlewarelab/artemis/PickupReminder.java)及[文件库配置和预约样例](src/test/java/io/github/middlewarelab/artemis/PickupFixture.java)。不增加表、游标或外部服务。单库新库初始化一次，已有库直接复用。预约号不重复使用，业务写入要锁定同一行并在变更时推进版本。

```java
// 已有同包的门店补扫任务，每次触发只取一页。两个正整数由任务配置给出。
var result = service.sweepExpiring(4, 2);
int stillUntried = result.selected() - result.attempted(); // 仅限这一页
```

1. `expiring` 普通读取当前 READY、已到提醒起点、尚未截止、当前版本无信的预约。按 `end_ms, remind_ms, id` 升序，至多带回四个编号和版本。关闭这个连接再尝试写入。查询可能扫描、排序更多数据。
2. `tryCandidate` 每次只按一个主键做 `FOR UPDATE SKIP LOCKED`。获取锁后在 `issue` 重查版本、状态、当前时间及是否已写信。候选过期、被改约、取消或被消息先写入时不占成功名额。没锁到行返回 SKIPPED，可能是忙行，也可能已不存在。处理到两次新写或页末就停。消息消费入口仍使用原等待锁的路径。
3. 对照 `selected / attempted / skipped / written`。两条忙行排最前时，页长 2、写入上限 1 得到 `2 / 2 / 2 / 0`，页长 4 则为 `4 / 3 / 2 / 1`。尝试数也包括旧版、重复等结果。写零封不能说明已扫完，下一轮从当前缺信集合重选，勿在一次触发中无限拉取。
4. 每笔独立事务。数据库异常时本次调用抛错，前面提交的保留，后续本轮未尝试。修复后再扫，提交结果不明时按预约号与版本查 `notice`。同版重复由行锁、锁后查重及主键共同约束。读取端依旧用 `visible` 按当前会员和版本过滤。

### 复现与结果

使用 [pom.xml](pom.xml) 的 JDK 17 或 21、Maven、H2 2.5.252、Artemis 2.57.0 与 Jakarta Messaging API 3.1.0。从仓库根运行，首次需准备依赖。前四个业务用例只开临时 H2 文件，消息用例另启 [JVM 内嵌 Artemis](src/test/java/io/github/middlewarelab/artemis/TestBroker.java)。均使用合成预约，无需外部地址。

```sh
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Dtest=PickupBacklogTest clean test
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test
```

2026-12-23，macOS 26.5 arm64、Maven 3.9.11，本机依赖的独立副本离线运行。JDK 17.0.16 与 21.0.5 全模块各 11 项通过。以下是[五项断言](src/test/java/io/github/middlewarelab/artemis/PickupBacklogTest.java)的关键输出，顺序可以不同。

```text
overlapping pages: both read 801/v1, one insert, retry empty
H2 failed on 702: 701 committed, Artemis 701 duplicate, retry added 702 and 703
budget=2 backlog=258 oldest=[1,2] expiring=[902,901] visible urgent=2 vs 0
after cutoff: oldest missed both; urgent history=2 hidden, long windows resumed=[1,2]
H2 2.5.252 other connection lockable: ordered FOR UPDATE=0/256 point=255/256 rollback=256/256
busy first two: page=2 wrote 0, page=4 wrote 603; retry 601/v2 and 604, 602 cancelled
```

- 两份库各有 258 个有效候选，另有一笔未到时间、一笔已截止。以真实时钟核实截止前同一会员能看到 901、902，另一会员均不可见。截止后前两封在历史表保留但不展示，下一轮补 1、2。旧顺序当时写了 1、2，之后只能接着写 3、4，不能补过期信。
- 另建 256 笔库。旧查询排序、加锁且只返回一行，在提交前用第二连接尝试锁定所有可锁行，实际取到 0 行。用新路径的主键语句取 256 号时，第二连接可取 255 行。回滚后恢复到 256。这里只报告此版本、数据和语句的观察值。
- 两个执行者同步读到 801 同版，允许一个忙跳过或查重，最终一封。另一次 701 先入队、后由补扫写入，临时检查约束令 702 写入失败（SQLState 23513）。消费 701 判重并确认，解除约束再扫只增 702、703。这里验证晚消费，真正的进程中断见[持久队列恢复](#pickup-restart)。

预算只限制候选尝试次数与成功写入数，不能限制整轮耗时、扫描行数或其他 Worker 的总写入。持续涌入更早截止的预约会推迟长窗口。若整页长期被锁或首个坏数据持续报错，需告警和处置。未测生产积压、持续调度、跨机切主、断电或外部短信。

官方参考见 [H2 SELECT、FETCH 和行锁](https://h2database.com/html/commands.html)、[H2 2.5.252 查询实现](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/main/org/h2/command/query/Select.java)、[同版查询用例](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/test/org/h2/test/scripts/queries/select.sql)和 [Artemis 2.57.0 调度投递示例](https://raw.githubusercontent.com/apache/artemis/2.57.0/tests/integration-tests/src/test/java/org/apache/activemq/artemis/tests/integration/scheduling/ScheduledMessageTest.java)。

<a id="pickup-dead-letter"></a>

## 坏唤醒消息进入死信，短暂写库失败继续重投

**解决什么问题？** 自提通知消费收到无法解析的预约版本，不能一直重投，更不能为了继续就确认所有失败。有效预约也会因为数据库暂时不可写遇到回滚。

**建议怎么使用？** 预约库继续作为事实来源。Artemis 为这个提醒地址设置重投上限、退避及专用死信地址，显式绑定耐久队列并监控其积压。消费者一次只收一条，用事务接收；异常回滚，站内信写入并提交后才确认。生产重试预算要结合提醒截止和数据库恢复时间；本例的两次总投递与 100 ms 延时只为复现，不是生产默认值。

从[依赖 POM](pom.xml)运行，JDK 17+、Maven，独立 Artemis 2.57.0（嵌入 in-vm）和 H2 2.5.252 文件库：

```sh
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Dtest=PickupDeadLetterTest test
```

最小配置见 [TestBroker.withDeadLetter](src/test/java/io/github/middlewarelab/artemis/TestBroker.java)。地址设置等价于：给提醒地址设 `dead-letter-address` 为独立地址，并设 `max-delivery-attempts=2`、`redelivery-delay=100`；先在该地址声明耐久 ANYCAST 队列，不让生产回退到未绑定死信的配置。运维从死信的原消息与异常记录区分格式错误和暂时失败。只对照审核确认的预约号与版本补发，或者让补扫读当前有效预约。旧版本、取消、取货和逾期不重新写给客户。排查应使用只读浏览或受控导出，不能把清空死信当作恢复。

| 对照 | 要核对的结果 |
| --- | --- |
| 201 的版本是非法字符串 | 真正投递两次，只有一条进入死信，H2 无站内信；原队列不再有该消息 |
| 202 第一次被数据库约束挡住 | 事务回滚，去掉临时故障后同消息投递第二次，写入一次，不进死信 |
| 201 已改约后重建旧版消息 | 消费判过时，不可见；当前 v2 由补扫建一条 |

2026-12-23，OpenAI 托管 Linux x86_64、Corretto JDK 21.0.13.1、Maven 3.9.11。该云环境拉取 Surefire 依赖失败，实际用 Maven `test-compile` 编译、用 JUnit Platform Console 1.12.2 和 Maven 输出的测试 classpath 执行断言，不把 Surefire 启动前失败当成业务测试失败。只验证单节点死信路由、事务重投及本地站内信，没有验证死信跨重启持久性、真实短信、告警系统或自动重放工具。参考 [Artemis Redelivery / Dead Letter](https://artemis.apache.org/components/artemis/documentation/latest/undelivered-messages.html) 和 [Jakarta JMSContext](https://jakarta.ee/specifications/messaging/3.1/apidocs/jakarta.messaging/jakarta/jms/jmscontext)。

<a id="dead-restart"></a>

## 重启后怎样查自提死信而不拿走证据？

[门店排查](../../docs/scenarios/pickup-reminder.md#dead-restart)需要保留原始异常供复核。上一用例的测试消费者会确认死信，本节改用只读浏览。先确认业务消息已进入独立的耐久死信队列，再决定是否需要补信。

[代理配置](src/test/java/io/github/middlewarelab/artemis/TestBroker.java)复用同一组 NIO 日志与绑定目录，启用持久化及事务和非事务日志同步。按上节设置两次投递上限。[测试](src/test/java/io/github/middlewarelab/artemis/PickupDeadLetterTest.java)使用持久消息、进程内传输和文件 H2，三次启动各浏览两遍。浏览不确认消息。真实并发队列会变化，不能把浏览当作冻结清单。补信以[预约状态和唯一键](src/test/java/io/github/middlewarelab/artemis/PickupReminder.java)为准。

在仓库根使用 JDK 21 与 Maven Wrapper，依赖见 [POM](pom.xml)。本次本机已有依赖，使用离线模式。首次联网运行去掉 -o。

~~~sh
./mvnw -o -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Djava.awt.headless=true -Dtest=PickupDeadLetterTest test
./mvnw -o -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Djava.awt.headless=true test
~~~

2026-12-27，macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Artemis 2.57.0、H2 2.5.252。专项 2 项和模块 13 项均通过。

    203: boots=3 browses=6 DLQ=1 old=STALE notices=203/v2 repeat=IDLE

首次启动时，版本 broken 导致两次消费回滚，预约改到 v2，站内信为空。第一次重启先核对仍无信，再用已核实的 v1 调用写入逻辑，得到 STALE。补扫生成 v2。第二次重启后查询仍只见 v2。各次浏览都只读到一条预约 203、标记 bad-203、版本 broken 的消息。仅覆盖同一 JVM 内代理正常停启、数据库连接重开和无并发清理的窗口，未验证进程强杀、磁盘故障或死信保留期限。

[死信配置](https://raw.githubusercontent.com/apache/artemis/2.57.0/docs/user-manual/undelivered-messages.adoc) · [Artemis 浏览实现](https://raw.githubusercontent.com/apache/artemis/2.57.0/artemis-jms-client/src/main/java/org/apache/activemq/artemis/jms/client/ActiveMQQueueBrowser.java) · [JMS 浏览接口](https://raw.githubusercontent.com/jakartaee/messaging/master/api/src/main/java/jakarta/jms/QueueBrowser.java) · [H2 文件库](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/docsrc/html/features.html) · [官方浏览测试](https://raw.githubusercontent.com/apache/artemis/2.57.0/tests/jms-tests/src/test/java/org/apache/activemq/artemis/jms/tests/BrowserTest.java)

<a id="before-commit"></a>

## 自提站内信插入成功但事务未提交，怎样核实恢复结果？

[自提提醒](../../docs/scenarios/pickup-reminder.md#before-commit)排障要区分插入和提交。保留 [consume](src/test/java/io/github/middlewarelab/artemis/PickupReminder.java) 的数据库优先顺序。先提交消息接收会失去原消息重投机会。

[中断测试](src/test/java/io/github/middlewarelab/artemis/PickupRestartTest.java)用文件 H2 和持久 Artemis。预约和消息已提交，消费者收到原消息后，在隔离库的 AFTER INSERT 行触发器中核实自动提交已关闭，当前事务看得到唯一的 506/v1，再用 halt(74) 终止整个子 JVM。仅测试子进程启用故障注入，业务代码不要安装该触发器。

父进程重开原文件，先核对站内信为空，再移除测试触发器并重开代理。只消费日志中恢复的消息，检查 JMSMessageID 与预约版本，确认没有额外投递，补扫不新增记录，会员仍可见 506/v1。另一用例在 H2 已提交 501 后异常退出，原消息恢复时返回 DUPLICATE。

使用 [POM](pom.xml) 和 JDK 21，在仓库根运行。依赖已缓存时可离线执行，首次运行去掉 -o。

~~~sh
./mvnw -o -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Djava.awt.headless=true -Dtest=PickupRestartTest test
./mvnw -o -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Djava.awt.headless=true test
~~~

2026-12-27，macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、H2 2.5.252、Artemis 2.57.0，专项两项与模块 14 项均通过。

    halt=74 beforeCommit=1 reopened=0 original=WRITTEN visible=506/v1 sweep=IDLE

本次在写入中断时连同嵌入库和代理一起退出，未验证独立数据库断连、物理断电、磁盘损坏或短信回执。

[H2 行触发接口](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/main/org/h2/api/Trigger.java) · [H2 官方测试](https://raw.githubusercontent.com/h2database/h2database/version-2.5.252/h2/src/test/org/h2/test/db/TestTriggersConstraints.java) · [Artemis 持久化](https://raw.githubusercontent.com/apache/artemis/2.57.0/docs/user-manual/persistence.adoc) · [消息重投](https://raw.githubusercontent.com/apache/artemis/2.57.0/docs/user-manual/undelivered-messages.adoc)
