# 门店自提改期、取消或取货后，怎样避免收到旧提醒？

<a id="pickup-inbox"></a>

**解决什么业务问题？** 门店安排到点提醒客户取货。预约一旦改期，队列里的旧消息可能照常到达。即使改回原时段也不能复活旧提醒。预约已提交但消息漏发时，只要仍在有效期内，也要能找回待提醒的客户。

**建议怎么使用？** 先以预约当前版本为准。允许短暂延迟、数据量小时，用业务库扫描生成站内信就够了。已有 Artemis 且希望到点尽快提醒时，加延时消息，再用扫描补漏。需要先确认允许延迟多久、截止后能否补发、交付目标是站内信还是外部短信。

| 已验证的路径 | 适用条件和取舍 |
| --- | --- |
| H2 单库扫描 | 少一个消息依赖。按到期时间找当前版本缺信的预约，跳过忙行。扫描频率影响延迟和数据库负载。 |
| Artemis 延时触发与 H2 补扫 | 延时消息减少等下一轮扫描的时间，扫描能找回提前到达或没发出的提醒。需要维护队列、重投和补扫。 |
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

重投通过数据库约束失败和显式 JMS 回滚触发。未验证真实短信回执、生产授权、断电、持久队列恢复或长期调度。若要处理预约资源竞争，另看[卸货月台改约](dock-slot-booking.md#booking-changes)。未付到期释放库存则看[订单关单](order-unpaid-timeout.md)。
