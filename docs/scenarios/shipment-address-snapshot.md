# 用户改默认地址，会不会把排队的发货单寄错？

**解决什么业务问题？** 用户确认本次发货去 A，后来把会员默认地址改 B。默认变更不该改掉旧单；若用户针对这单申请改 B，要防旧队列仍提 A，也不能在结果未知时默默换地址新建。

**建议怎么使用？** 如果不允许发货前改址，就只保留确认快照。若允许，单独核验该单的改址权限，令改址和 Worker 准备承运意图竞争同一行，按预计版本及状态决策。旧消息只能失效或查原引用，不能转成 B 的新操作。

| 选项 | 适用场景与取舍 | 证据 |
| --- | --- | --- |
| 固定发货快照 | 业务无需编辑已确认旧单；最简单，默认地址只影响随后确认 | [MySQL 默认地址独立验证](../../labs/mysql-shipment-address-snapshot/README.md) |
| 发货单可显式编辑 + 版本 | 业务允许交接前改单；要维护版本、旧任务和对账 | [同一 MySQL 例程](../../labs/mysql-shipment-address-snapshot/README.md)独立验两种争锁顺序 |
| 已交接或结果未知 | 不在本地盲改或重发；先按 [原引用查单](carrier-create-unknown.md)，渠道改址/撤单另核实 | 本地门禁已验证，不代表真实渠道支持 |

Java 接入：授权确认时复制不可变快照 → 任务携带发货号与版本 → 本地事务核对并保存唯一承运意图 → 提交后才能交接。保存意图不等于已发货。同 ID 重放只返回原地址版本和状态；改默认信息不用改旧任务。若发货与订单分库，真实发货和重新派发需要另外设计可靠的状态同步。

`sh labs/mysql-shipment-address-snapshot/verify.sh` · [事务](../../labs/mysql-shipment-address-snapshot/check.py) · [最小表](../../labs/mysql-shipment-address-snapshot/schema.sql)。MySQL 8.0.46 实测用 A/B/C 代号，无用户地址及任何真实渠道；不是闲鱼、聚米或其他平台的集成验证。

<a id="destination-sweep"></a>

## 改址成功但新消息没到，用待发单补扫

**建议**：队列仅作提醒时，扫描 MySQL 当前 `QUEUED` 发货单，用同一个意图事务复核当前版本。旧任务拒绝后，新地址仍能从数据库继续。已建意图、交接结果未知的单不重新发起，仍走原引用核对。若要求实时通知，可另建事务内待发记录，本例没跑 Broker。

[运行与边界](../../labs/mysql-shipment-address-snapshot/README.md#destination-sweep) · [扫描 SQL](../../labs/mysql-shipment-address-snapshot/sweep.sql) · [核对代码](../../labs/mysql-shipment-address-snapshot/verify_sweep.py)。MySQL 8.0.46 实测改址失败回滚、旧 A 不建意图、漏提醒后补建唯一 B 意图。没有真实调度器、Broker 或寄件。

<a id="destination-jetstream-wakeup"></a>

## JetStream 同时收到改址前后的提醒，会不会寄错？

**Broker 只唤醒，地址以 MySQL 的订单快照和版本为准。** 改址和待发提醒同事务；消息只带发货号和版本。旧 A 被拒，新 B 只有一笔本地意图，收到重复提醒按原号查。低延迟可用 JetStream，不需要实时的用[纯 MySQL 补扫](#destination-sweep)。寄件结果未知只查原引用，不能把重复消息变成一次新发货。

[接入和运行](../../labs/mysql-shipment-address-snapshot/README.md#destination-jetstream-wakeup) · [待发提醒 DDL](../../labs/mysql-shipment-address-snapshot/destination-wakeup.sql) · [事务和投递](../../labs/mysql-shipment-address-snapshot/destination_wakeup.py) · [实测](../../labs/mysql-shipment-address-snapshot/verify_wakeup.py)。MySQL 8.0.46＋JetStream 2.15.3 实测改址回滚、PubAck 后标记失败和消费实际重投；唯一 B 意图。未接真实承运商。
