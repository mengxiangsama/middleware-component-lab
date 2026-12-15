# MySQL：按仓库与班次核对发货对账回执

**解决什么问题？** 东仓 09 点没留对账回执，10 点对账成功且差异为 0。只查最近一次成功，看不出 09 点这一班无结果，也不能把它当成差异 0。

**怎么使用？** 在任务之外预先生成应对账清单。每个仓、每个班次有固定开班时点、宽限截止和输入版本。对账任务完成核验后，按**原班次**在 MySQL 提交结果回执；独立查询对清单做左连接。没有回执且已到宽限截止标「到期缺回执」，未到截止标「待完成」，确有回执才显示业务差异数，允许 0。缺回执不证明任务没启动，可能是结果尚未提交或任务已失败。

1. **MySQL 8.0 / InnoDB**：运行 [两张表](schema.sql)。示例时间以 UTC `DATETIME(6)` 存储，展示时另转北京时间；按业务时区计算计划时间和固定截止。不用任务的实际启动或补跑时间推导班次。多租户应把租户加入键和鉴权条件。外键把回执限制到计划的仓、班次与输入版本；生产还要约束谁能生成计划和提交回执。
2. **发布端**：完整对账完成后才提交回执。本例回执行就是唯一结果（含未匹配数），因此在同一提交内可见；若另存明细，将明细和终态回执放在同一事务。重复执行用同一原班次键：同版本、同结果返回原回执，结果不同报冲突。示例仅对一个整数核对；真实多字段结果须对比稳定版本/摘要，业务更正走显式修订流程，不用重试覆盖。
3. **查询端**：[覆盖 SQL](coverage.sql) 绑定查询窗口和统一时点；列表保留空的业务结果。当数据库本身不可读，返回未知而不是「各仓未执行」或假零。参数 `checked_at` 只用来比截止，读到的是当前数据库快照，不能把旧时间传进去就当历史回放。若 SLA 要证明「截止时已可见」，另外持久化独立的检查结果或可靠审计，不能拿开始时间、约定班次或提交前采样的时间戳作证明。
4. **与监控分工**：[查最近结果时效](../prometheus-pushgateway-warehouse-batch/README.md#result-freshness) 快速回答当前结果是否过期；本账本回答每个班次是否都有回执。需要接监控时，可由独立查询按仓汇总缺报并在看板连到明细，不用班次 ID 堆高基数标签。这个独立例程不启动监控。需要两路监控时见[三组件联调](../prometheus-pushgateway-warehouse-batch/README.md#shift-monitor)，仍未接生产调度和通知。

## 运行和核对

Linux x86_64 非 root、Python 3、curl、dpkg-deb，在仓库根目录：

```sh
sh labs/mysql-shipment-shift-coverage/verify.sh
```

脚本校验真实 MySQL 和 libaio 软件包，使用 PyMySQL 连隔离实例，运行后清理。2026-12-15 在云端 Debian 13.7 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 / InnoDB 实测：

- 东仓后一个班次回执是 0，前一个班次到期仍无回执；西仓两班均有回执，东仓未来班次待完成。到宽限截止的同一微秒从待完成转缺回执。
- 独立查询连接看不到尚未提交的对账结果；回滚后仍缺，错输入版本或无计划回执被外键拒绝，不污染覆盖结果。
- 按原班次补入真实 0，东仓前一班变成已报，合计保留 4 条结果。重复相同结果重用，改成 9 的重试冲突，不覆盖原值。合成班次时间，未验证并发重放、真实对账、跨库、取消或改排班、精确提交时点与通知。

官方资料：[InnoDB 外键](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html) · [一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

## 监控接入与复跑

2026-12-15 在 macOS 26.5 arm64、Python 3.13.7、MySQL 8.0.46 和 PyMySQL 1.1.2 上复跑[原断言](verify.py)。覆盖查询在原四列之后增加计划的 `due_at`、`input_revision` 两列，供独立清单比对，原来四列结果不变。直接复用本例的计划表、回执表、发布方法和查询，在[发货对账时效与缺报](../../docs/scenarios/shipment-reconciliation-freshness.md#shift-monitor)中增加联调。macOS arm64 从仓库根运行 `sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh --shifts`。

需要定位早班重推导致的错数时，见[按最近到期班次读回执](../../docs/scenarios/shipment-reconciliation-freshness.md#latest-due)。仍用本页两张表和原查询。先按班次计划选行，不能只从已提交的结果中选最新一条。
