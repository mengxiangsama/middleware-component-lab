# Quartz 错过触发后，如何确认超时订单真的关了

**解决什么问题？** 调度器启动了、触发器也有下次时间，但错过的未付订单仍在占库存。触发器继续计时不是业务处理完成。

**怎么用？** 已有 Quartz 的服务可让定时或人工补扫查 MySQL 到期候选，并调用同一短事务重验状态、关单和还库存。错过触发时按业务配置 `FireAndProceed`（立即补一次）或 `DoNothing`（跳过旧点）；不是每个错过的次数都需要逐一执行。保留独立补扫，保证漏掉一次触发不会永久占库存。不管哪条路径调用，同一笔订单只释放本订单预留一次。

1. [真实 Quartz 触发与扫描代码](Check.java)用 CronTrigger 和 RAMJobStore。正常接入时任务调已有订单服务，本例复用 [库存与订单事务](../mysql-checkout-reservation/StockCheckout.java)。Job 的扫描上限 20；示例只跑少量单，生产须配置有限批次、重扫/分页、坏单隔离和告警。
2. [构件清单](artifacts.txt)锁定 Quartz 2.5.0、SLF4J 2.0.16、Connector/J 8.4.0。JDK 21（含编译器和 keytool）、Linux x86_64、非 root，需 Python 3.12/pip、curl、dpkg-deb。使用临时 MySQL 8.0.46，JDBC 校验独立测试 CA。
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

无 PowerJob、自动周期补扫、持久化 JobStore、跨 JVM 恢复、集群或真实支付联调。若系统已用 PowerJob，调度端仍应分别核对 Worker 是否可用、任务实例是否完成和订单结果；不能以此例当作 PowerJob 实测。另见 [Quartz Cron 与 misfire](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/crontrigger.html) 和 [已有 JDBC JobStore 的重启实验](../quartz-jdbc/README.md)。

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

两条路径中已付单保持 PAID、未来到期单仍 PENDING，二者预留均未释放。不含数据库进程崩溃/断电、多节点接管、消息、真实支付或生产负载。错过触发是上面的 misfire 问题；本节验证的是执行中进程退出，两者不等价。参见 [Quartz 官方任务恢复说明](https://www.quartz-scheduler.org/documentation/quartz-2.4.x/tutorials/tutorial-lesson-03.html)。
