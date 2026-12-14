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
