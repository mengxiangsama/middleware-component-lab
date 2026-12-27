# 门店自提改期、取消或取货后，怎样避免收到旧提醒？

<a id="pickup-inbox"></a>

**解决什么业务问题？** 门店安排到点提醒客户取货。预约一旦改期，队列里的旧消息可能照常到达。即使改回原时段也不能复活旧提醒。预约已提交但消息漏发时，只要仍在有效期内，也要能找回待提醒的客户。

**建议怎么使用？** 先以预约当前版本为准。允许短暂延迟、数据量小时，用业务库扫描生成站内信就够了。已有 Artemis 且希望到点尽快提醒时，加延时消息，再用扫描补漏。需要先确认允许延迟多久、截止后能否补发、交付目标是站内信还是外部短信。

| 已验证的路径 | 适用条件和取舍 |
| --- | --- |
| H2 单库扫描 | 少一个消息依赖。原扫描按提醒起点排序。积压时可[优先补临期预约](#pickup-backlog)，按主键跳过忙行。扫描频率影响延迟和数据库负载。 |
| Artemis 延时触发与 H2 补扫 | 延时消息减少等下一轮扫描的时间，扫描能找回提前到达或没发出的提醒。需要维护队列、重投和补扫。要恢复已提交的消息，另看[停机积压](#pickup-restart)。 |
| [仅验证队列投递顺序](../../labs/artemis-scheduled-shipment-delivery/README.md) | 能确认最早投递时间与即时任务先后。无法单独判断客户是否还需要提醒。 |

## 预约、消费和查询怎样接入

- 预约写入时记录会员、当前版本、状态及提醒起止时间。每次改约、取消和取货都核对旧版本并推进版本。需要消息时在提交后发送预约号和版本。
- [消费和补扫代码](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupReminder.java)在同一预约行上加锁，检查版本、待取状态和左闭右开的有效窗口。等锁跨过截止点就放弃。按预约号与版本唯一写入，先提交 H2，再提交单条 JMS 接收。
- 数据库失败回滚并重投。入库后重投查到记录即可结束。漏发或提前到达靠周期补扫，忙行留给后续扫描。读取时只向所属会员展示当前仍有效的版本。已过期或已取货只保留历史。已送到手机的通知不能撤回。

## 怎样复现并验收

JDK 17 或 21，使用[独立模块依赖](../../labs/artemis-scheduled-shipment-delivery/pom.xml)。仓库根运行，网络只用于准备依赖。

```sh
./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test
```

[接入、配置、输出与官方资料](../../labs/artemis-scheduled-shipment-delivery/README.md#pickup-inbox) · [业务断言](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupReminderTest.java) · [原投递顺序断言](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/ShipmentDeliveryDelayTest.java)

2026-12-22，macOS 26.5 arm64、Maven 3.9.11、JDK 17.0.16 和 21.0.5。H2 2.5.252 文件库单独重开后，提前到达和未发送的两笔都能补建，过期的一笔不补。Apache Artemis 2.57.0、Jakarta Messaging 3.1.0 与同版 H2 联调，四条延时消息只写一笔当前提醒。同一消息投递三次仍只有一条记录。并发补扫、重发和更换版本后查询也已验证。

上述内存队列测试通过数据库约束失败和显式 JMS 回滚触发重投。持久队列的中断实测见下节。未验证真实短信回执、生产授权、断电或长期调度。若要处理预约资源竞争，另看[卸货月台改约](dock-slot-booking.md#booking-changes)。未付到期释放库存则看[订单关单](order-unpaid-timeout.md)。

<a id="pickup-restart"></a>

## 提货提醒停机积压，重启后怎么补？

**解决什么业务问题？** 队列停机跨过了提醒时间，站内信有的已写入但消息未确认，有的已被补扫，还有人已改期或过期。

**建议怎么使用？** 先确认预约库还在、停机是否跨过截止点。能接受扫描延迟时，只扫有效预约。已有 Artemis 且还要恢复已提交的延时消息时，用[持久队列和同步日志](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/TestBroker.java)，保留原数据目录。发消息的事务要提交，恢复时避免整批重新发送。队列找不回从未发布的新版，补扫仍有必要。

- 停机时能访问预约库就继续有限补扫。恢复后逐条锁定预约，先查版本和有效期，再按预约号与版本查重。站内信先提交，接收后确认。不要靠重投标志猜测是否已入库。
- [命令、配置及逐笔结果](../../labs/artemis-scheduled-shipment-delivery/README.md#pickup-restart) · [中断与重启测试](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupRestartTest.java)。2026-12-22，macOS 26.5 arm64、JDK 17.0.16 和 21.0.5、Artemis 2.57.0、Jakarta Messaging API 3.1.0、H2 2.5.252。子 JVM 异常退出后，同一节点恢复 5 条原消息。两条命中既有信，一条旧版和一条过期被拦，一条有效提醒靠队列写入。再扫补建改约新版，最终可见四条，重开队列为空。
- 只验证单机文件完好、数据库已提交且正常关闭的情况。没有验证断电、主备切换、海量积压处理时长或外部短信回执。

<a id="pickup-backlog"></a>

## 自提提醒积压，每轮只能写几封，怎样少漏掉快到截止时间的客户？

**解决什么业务问题？** 两笔预约只剩三秒可以提醒。另有 256 笔更早开始、仍有两分钟才截止。按开始时间先补两笔，真正紧迫的两人可能直到截止都没看到信。

**建议怎么使用？** 窗口长短不同、补扫次数有限时，用 [sweepExpiring](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupReminder.java) 先补最早截止的。窗口相近、积压很小时，原来的 `sweepOne` 可按开始时间先后处理。在 H2 2.5.252 本例中，旧查询虽只返回一行，提交前会锁住多行。并发改约多时更适合先读候选、再按主键锁定。希望及时触发可叠加 [Artemis 延时提醒](#pickup-inbox)，要找回队列已提交的消息看[队列重启](#pickup-restart)。

- 周期任务每轮调用一次 `sweepExpiring(4, 2)`，最多取四个当前仍缺信的候选，最多新写两封。每笔单独提交，锁后重查版本、状态、时间和已有信。遇忙跳过本笔，下一轮重新选。整页忙时写零封也可能仍有积压。个别写失败后先修复原因，已提交的不用重发。
- 在仓库根运行 `./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml -Dtest=PickupBacklogTest clean test`。见[五项业务断言](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupBacklogTest.java)和[依赖、配置、输出与验收](../../labs/artemis-scheduled-shipment-delivery/README.md#pickup-backlog)。
- 2026-12-23，Mac arm64、JDK 17.0.16 和 21.0.5、H2 2.5.252。相同两次写入机会，旧顺序在截止前提醒两位临期客户中的 0 位，新顺序提醒 2 位。另验两个执行者读到同一候选只写一次。Artemis 2.57.0 与 H2 联调中，第 2 笔数据库写失败，第 1 笔重到判重，重扫只补剩下两笔。未验证生产吞吐、持续调度公平性或短信送达，不保证所有客户都能及时收到。

<a id="pickup-dead-letter"></a>

## 自提队列反复重投坏消息，怎么让后续提醒继续？

**解决什么问题？** 旧消息的预约版本字段无法解析，消费事务反复回滚，数据库却没有任何提醒。另一类故障是预约有效、数据库暂时写不了；不能看到回滚就丢掉所有消息。

**建议怎么使用？** 在 Artemis 为提醒地址设置有限重投和独立死信队列。H2 写失败回滚，预算内允许恢复；耗尽后保留消息供排查。修复后要按预约当前版本和截止重新判定，不批量回灌原消息。只用数据库补扫时，不需要死信队列，但要保留逐笔失败与补扫机制。

[最小依赖、配置和核对](../../labs/artemis-scheduled-shipment-delivery/README.md#pickup-dead-letter) · [Artemis / H2 联调](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupDeadLetterTest.java)。实测非法版本进入死信、短暂数据库失败第二次写成、修复的旧版本被拦、新版本由补扫补建；不涉及真实短信。

<a id="dead-restart"></a>

## 门店重启后如何保留自提死信，又让改过时间的客户收到提醒？

**把排查和补信分开。** 已进死信的消息用 QueueBrowser 只读查看。坏版本不能作为发送依据，站内信由预约库按当前有效版本补建。若原消息还在正常队列等待确认，按[普通重投](#pickup-restart)处理。单库扫描没有死信队列，直接检查预约和补扫结果。

[代理配置](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/TestBroker.java)保留队列与日志目录。[重启用例](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupDeadLetterTest.java)先让 203 的坏消息进入死信，再改约。恢复后旧版被拦，补扫只写 v2，第二次重启仍只有这一条，原死信仍可查。不要用死信条数代表未提醒人数。

[复现和证据](../../labs/artemis-scheduled-shipment-delivery/README.md#dead-restart)来自 2026-12-27 的 Artemis 2.57.0 和 H2 2.5.252。仅验证同机正常重启，未验掉电、自动清退或外部短信。

<a id="before-commit"></a>

## 自提提醒刚插入就崩溃，重启要不要再发？

**让原消息重投，先核对预约和已提交的站内信。** 日志里看到了插入，仍可能只有写入事务自己读得到。按预约号和版本查库，仍然有效且没有信才写入。若已提交但没确认消息，走[已有记录判重](#pickup-restart)。没用消息队列的门店可按当前预约补扫，延迟取决于扫描周期。

[消费入口](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupReminder.java)先提交 H2，再确认 Artemis 接收。重试和扫描走同一预约锁与唯一键，取消、改期和截止时间仍按当前记录判断。不要凭一次异常重新发布消息，也不要把站内信唯一性当成外部短信只发送一次的保证。

[中断测试](../../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupRestartTest.java) · [命令与两种结果](../../labs/artemis-scheduled-shipment-delivery/README.md#before-commit)。2026-12-27，H2 2.5.252、Artemis 2.57.0，同一子 JVM 在事务内读到 506 后异常退出，重开时为空，原消息恢复后客户只见一条。未验断电和独立数据库故障。
