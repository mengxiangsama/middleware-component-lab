# Quartz 错过触发后，如何确认超时订单真的关了

**解决什么问题？** 调度器启动了、触发器也有下次时间，但错过的未付订单仍在占库存。触发器继续计时不是业务处理完成。

**怎么用？** 已有 Quartz 的服务可让定时或人工补扫查 MySQL 到期候选，并调用同一短事务重验状态、关单和还库存。错过触发时按业务配置 `FireAndProceed`（立即补一次）或 `DoNothing`（跳过旧点）；不是每个错过的次数都需要逐一执行。保留独立补扫，保证漏掉一次触发不会永久占库存。不管哪条路径调用，同一笔订单只释放本订单预留一次。执行中进程退出时，见[单节点重启](#jdbc-crash-recovery)和[在线节点接管](#jdbc-cluster-takeover)。

1. [真实 Quartz 触发与扫描代码](Check.java)用 CronTrigger 和 RAMJobStore。正常接入时任务调已有订单服务，本例复用 [库存与订单事务](../mysql-checkout-reservation/StockCheckout.java)。Job 的扫描上限 20；示例只跑少量单，生产须配置有限批次、重扫/分页、坏单隔离和告警。
2. [构件清单](artifacts.txt)锁定 Quartz 2.5.0、SLF4J 2.0.16、Connector/J 8.4.0。JDK 21（含编译器和 keytool）、macOS arm64 或 Linux x86_64、非 root，需 Python 3/pip 和 curl。Mac 需 tar、shasum，Linux 需 dpkg-deb、sha256sum。使用临时 MySQL 8.0.46，JDBC 校验独立测试 CA。
3. 调度测试把两个 Cron 触发放入未启动调度器，首触发时间在过去；启动后检查一个补跑，一个已推进到下次却没处理旧单。测试固定的业务截止和 Quartz 提取触发器的真实时钟分别使用，不改系统时间。

```sh
sh labs/quartz-mysql-order-timeout/verify.sh
```

2026-12-14 OpenAI 托管 Debian 13 x86_64、JDK 21.0.13.1、PyMySQL 1.1.2 和真实 Quartz + MySQL 回环 TLS 联调：

| 路径 | 业务核对 |
| --- | --- |
| 启动前 | 两个到期单均 PENDING，SKU 可售 5 / 5 |
| FireAndProceed / DoNothing | 补跑的单 CLOSED 并释库，跳过的单仍 PENDING；SKU 8 / 5 |
| 触发独立补扫、重放 | 关剩余 1 单、重跑 0；重放关单也 0，SKU 8 / 9；已付款和未来到期单不被释放 |

本节 RAMJobStore 测试未覆盖 PowerJob、自动周期补扫、持久化 JobStore、跨 JVM 恢复、集群或真实支付。若系统已用 PowerJob，调度端仍应分别核对 Worker 是否可用、任务实例是否完成和订单结果；不能以此例当作 PowerJob 实测。另见 [Quartz Cron 与 misfire](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/crontrigger.html) 和 [已有 JDBC JobStore 的重启实验](../quartz-jdbc/README.md)。

<a id="jdbc-crash-recovery"></a>

## 关单进程被杀，重启怎么知道库存还过没有？

**解决什么问题？** 单个 Quartz 服务执行关单时被强停。若没提交，原订单仍待付款，库存仍占用；若已经提交，Quartz 来不及记录执行完成，重启可能再次调用同一笔订单。

**怎么用？** 已用 Quartz 且希望恢复中断中的任务时，用 MySQL InnoDB JDBCJobStore 保存调度状态，给具体 Job 配置 `requestRecovery()`，`JobDataMap` 只保存原订单号。重新执行使用原订单号，查当前订单和预留，不重新算要退的数量。业务库是业务结果的依据；独立补扫仍保留，覆盖没有执行记录或未登记的到期单。

1. **部署时**：用 Quartz 对应版的 [MySQL InnoDB 表](https://github.com/quartz-scheduler/quartz/blob/v2.5.0/quartz/src/main/resources/org/quartz/impl/jdbcjobstore/tables_mysql_innodb.sql)。实验从校验过的 JAR 读取该脚本，仅在新夹具库执行。上游脚本含 `DROP TABLE`，生产应改成受控迁移，不可在重启时执行。沿用调度器名称、数据源和 `QRTZ_` 表前缀。参照 [配置和原订单号](RestartCheck.java) 中的 `JobStoreTX`、`StdJDBCDelegate` 和 `requestRecovery()`；业务应用使用自己的 DataSource。
2. **执行时**：Job → MySQL 按原订单号条件关单 → 按实际预留归还两个 SKU → 同一事务提交。Quartz 的调度记录与订单事务即使在同一个 MySQL，也不在同一笔事务里。恢复执行只表示重做调用，不代表上次未提交；不能因 `isRecovering()` 直接还库存。
3. **核对时**：对订单读 `purchase_order.status`，对库存读 `sku_stock.available`，对原订单读 `reservation.released`；再分开检查 Quartz 剩余执行记录。不能以 Quartz 调用次数推算业务执行次数。

```sh
sh labs/quartz-mysql-order-timeout/verify.sh --jdbc-crash
```

2026-12-14，托管 Debian 13 x86_64 / JDK 21.0.13.1 / Quartz 2.5.0 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB，回环 JDBC/TLS。夹具让第一个 JVM 执行真实关单写入，由父进程在指定边界发送 SIGKILL。新 JVM 沿用原库恢复任务，执行返回后核对 Quartz 的在途记录已清空。

| 强停位置 | 重启前从独立连接看到 | 恢复调用后的业务结果 |
| --- | --- | --- |
| 已写关单和两个 SKU，尚未提交 | PENDING，未释放；可售 5 / 5 | `isRecovering=true`，本次关单生效，两条预留释放，可售 8 / 9 |
| 已提交，Job 尚未返回给 Quartz | CLOSED，两条已释放；可售 8 / 9 | `isRecovering=true`，本次未重复写，可售仍 8 / 9 |

两条路径中已付单保持 PAID、未来到期单仍 PENDING，二者预留均未释放。本节只验证单节点重启，未覆盖数据库进程崩溃、断电、消息、真实支付或生产负载。多节点接管见[集群对照](#jdbc-cluster-takeover)。错过触发是上面的 misfire 问题；本节验证的是执行中进程退出，两者不等价。参见 [Quartz 官方任务恢复说明](https://www.quartz-scheduler.org/documentation/quartz-2.4.x/tutorials/tutorial-lesson-03.html)。

<a id="jdbc-cluster-takeover"></a>

## 执行关单的节点退出，在线节点接手会多还库存吗？

**解决什么业务问题？** 订单刚到期，负责关单的 JVM 退出。接手节点无法从进程退出推断订单事务是否已经提交。如果只看 Quartz 清理了多少执行记录，也可能漏掉仍占库存的订单。

**建议怎么使用？** 已有 Quartz JDBC 集群且希望原节点离线时继续处理的服务，可以为幂等的关单 Job 请求恢复。把原订单号交给存活节点，由订单库决定本次能不能改状态。若只需在下一轮处理过期单，直接[按到期时间补扫](../mysql-order-timeout/README.md)更简单。单机重启见[上节](#jdbc-crash-recovery)。

### 接入与裁决

- [调度端](RestartCheck.java)的两个进程使用相同的 `org.quartz.scheduler.instanceName`、同一 InnoDB 库和 `QRTZ_` 前缀。各自设置唯一的 `org.quartz.scheduler.instanceId`。所有共享这组表的节点都启用 `org.quartz.jobStore.isClustered=true`，使用 `JobStoreTX`、`StdJDBCDelegate`，保持时钟同步。不要混入非集群实例。仅新建隔离库时使用 JAR 内的初始化脚本，该脚本含删表语句。
- 创建任务时设置 `requestRecovery(true)`。示例用 `useProperties=true`，将订单号按字符串存到 JobDataMap。恢复 Job 核对原触发器及订单号。[接管断言](ClusterCheck.java)还检查 `isRecovering()` 对应的结果与原始订单状态。实验把心跳设为 1000 毫秒、空闲等待设为 2000 毫秒，不能据此承诺一秒内接管。
- [订单服务](../mysql-checkout-reservation/StockCheckout.java)对原订单调用 `committedClose`。先条件更新状态，仅命中到期未付单时按 SKU 顺序锁定原预留、增加可售库存并标记已释放，整笔提交或回滚。调度记录和业务结果分属不同事务。`@DisallowConcurrentExecution` 不能消除提交后的重放。
- [补扫任务](Check.java)从订单表重新找候选，同样走条件关单。实验固定业务截止值为 1800，每次最多扫描 20 单，由测试程序在存活节点触发两次。生产需独立安排周期扫描、分页、失败退避与告警。支付结果未知先核实，不能将未收到回调直接当成未付款。

### 从仓库根运行

需要非 root 用户、JDK 21（含编译器和 keytool）、Python 3 和 pip、curl。Mac arm64 用 tar、shasum，Linux x86_64 用 dpkg-deb、sha256sum。[启动脚本](verify.sh)校验[四份 JAR](artifacts.txt)，复用 [Mac](../mysql-commission-settlement/mysql-macos-env.sh) 或 [Linux](../mysql-commission-settlement/mysql-env.sh) 的临时 MySQL 和 PyMySQL 准备步骤。数据库只监听回环随机端口，JDBC 校验临时 CA。脚本只强停本次创建的工作 JVM，结束后自动清理数据。

```sh
sh labs/quartz-mysql-order-timeout/verify.sh --cluster
```

[进程控制](run.py)在每组新库中启动执行者 `owner`，等 Job 实际写入订单和库存，按组决定是否提交。再启动 `peer`。独立连接确认两条心跳记录、原始触发器处于执行中、恢复标志和外部可见业务状态，才向 `owner` 发 SIGKILL。由已经在线的节点自行探测故障并处理。补扫前先等待原节点记录、触发器和在途执行清理完成，核对接管结果，再触发两次扫描。

| 强停边界 | 接管后、补扫前 | 两次补扫实际关单数 |
| --- | --- | --- |
| 两项库存都已写入但未提交 | 原事务回滚。存活节点恢复原任务，关闭订单 1，库存 5/5 → 8/9 | 0、0 |
| 订单事务已提交，Job 尚未返回 | 再次调用只读到已关闭，库存仍为 8/9 | 0、0 |
| 未提交，退出后本地模拟付款先提交 | 原单为 PAID，接管不能再释放，库存保持 5/5 | 0、0 |
| 未提交且设置 `requestRecovery(false)` | 在途记录清零，订单仍为 PENDING，库存仍为 5/5 | 1、0，最终 8/9 |

脚本退出前自动核对。若在自己的隔离库分步检查，可以分别读调度表和业务表。订单 1 占两个 SKU 各 3、4 件。订单 2 已付、订单 3 未到期，后两单各占 2、1 件，始终不能被释放。

```sql
SELECT INSTANCE_NAME, LAST_CHECKIN_TIME FROM QRTZ_SCHEDULER_STATE;
SELECT INSTANCE_NAME, JOB_NAME, STATE, REQUESTS_RECOVERY FROM QRTZ_FIRED_TRIGGERS;
SELECT o.order_id, o.status, r.sku_id, r.units, r.released
FROM purchase_order o JOIN reservation r USING (order_id)
ORDER BY o.order_id, r.sku_id;
SELECT sku_id, available FROM sku_stock ORDER BY sku_id;
```

### 验证记录

2026-12-16，macOS 26.5 arm64、OpenJDK 21.0.5、Quartz 2.5.0、SLF4J 2.0.16、Connector/J 8.4.0、MySQL Community 8.0.46 InnoDB、CPython 3.13.7、PyMySQL 1.1.2。三次运行均输出以下四行和清理标记，退出码 0。无参命令和 `--jdbc-crash` 另行回归通过。

```text
PASS cluster before: owner+peer, SIGKILL owner, PENDING 5/5, peer recovered order=1 changed=true, scans=0,0, final CLOSED 8/9 released=2, controls intact, fired=0
PASS cluster after: owner+peer, SIGKILL owner, CLOSED 8/9, peer recovered order=1 changed=false, scans=0,0, final CLOSED 8/9 released=2, controls intact, fired=0
PASS cluster paid: owner+peer, SIGKILL owner, PENDING 5/5 -> PAID 5/5, peer recovered order=1 changed=false, scans=0,0, final PAID 5/5 released=0, controls intact, fired=0
PASS cluster no-request: owner+peer, SIGKILL owner, PENDING 5/5, no replay, still PENDING 5/5, scans=1,0, final CLOSED 8/9 released=2, controls intact, fired=0
temporary instance removed
```

两个 JVM 运行在同一台 Mac 上，MySQL 全程在线。业务时间固定，故障检测使用真实时钟。付款组只在本地把订单条件更新为 PAID。没有模拟跨机网络分区、数据库停机、真实扣款、自动周期调度或 PowerJob 接管。

[Quartz 集群配置](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/configuration/ConfigJDBCJobStoreClustering.html) · [官方双节点示例](https://github.com/quartz-scheduler/quartz/blob/v2.5.0/examples/src/main/java/org/quartz/examples/example13/ClusterExample.java) · [2.5.0 集群恢复实现](https://github.com/quartz-scheduler/quartz/blob/v2.5.0/quartz/src/main/java/org/quartz/impl/jdbcjobstore/JobStoreSupport.java) · [InnoDB 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/innodb-autocommit-commit-rollback.html) · [返回关单选型](../../docs/scenarios/order-unpaid-timeout.md#quartz-peer-recovery)
