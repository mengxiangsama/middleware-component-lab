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

<a id="schedule-cutover"></a>

## 对账改班只从切换点生效，不能抹掉已经到期的旧班

**解决什么问题？** 东仓把 09:00 班推迟到 09:30，旧任务却提前报了 0；08:00 班仍欠一份结果。如果查询只认“最新版计划”，早班可能消失；如果把旧回执照抄过去，新班还没跑也会显示 0。

**怎么用？** 每仓发布不可修改的排班版本，写明切换点，版本与该段计划在同一个 MySQL 事务提交。对每个开班时间，取开始时间不晚于它的最大切换点：正好踩线属于新版，线前班次仍属于旧版。对账回执键包括仓、版本、班次，发布前重验版本；改班与写回执先锁同一仓的排班主键。旧任务晚返回只能写回切换点前仍有效的旧班，不覆盖新版；此前已提交的被替换班回执保留作审计，但不能计入当前排班。

1. 排班控制面按业务日期/时区算出未来切换点并批准全量未来计划，账本统一使用约定时区；示例采用受控时钟，不允许追溯改班。接入时以加锁后的可信时钟判断，排班缩减或跨月窗口也需验清单完整性。
2. Worker 在完成对账时用原版本与班次填回结果。原班同内容重放不多记，变数拒绝；退役班次拒绝新回执，原证据不删除。新版本必须带正确班次，不能搬用旧的零单。
3. 看板以[版本路由后的计划 SQL](cutover.sql)为分母，宽限前显示待完成，到期没回执显示缺报，已提交 0 才是真零。读到的是当前已经发布的排班与结果，不是“当时本来能看到什么”的历史审计。监控采集若继续用静态旧清单会告警不符，需要消费同一批准计划，但本轮未修改采集端。

```sh
sh labs/mysql-shipment-shift-coverage/verify.sh --cutover
sh labs/mysql-shipment-shift-coverage/verify.sh
```

[版本表](cutover-schema.sql) · [发布与路由验证](verify_cutover.py) · [运行脚本](verify.sh) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

2026-12-16（北京时间），OpenAI 托管 Debian 13 x86_64、Python 3.12.16/PyMySQL 1.1.2、MySQL 8.0.46 回环 TLS。排班未提交与回滚时旧班仍有效；实际等待仓主键的旧 Worker 在切换后被拒绝。切换后 08:00 旧班仍可补 7，09:00 的 0 仅存档；09:30 待完成、到期缺报、提交后是真零。西仓仍为 3。时刻仅作业务示意；运行使用另一固定时间段的同样相对关系。未联调调度器、Prometheus/Pushgateway 或真实审批，也未验证排班完整性和历史时点审计。

**2026-12-16 后续联调**　[改班清单与监控交接](../../docs/scenarios/shipment-reconciliation-freshness.md#schedule-handover)沿用此处的发布与回执事务。[查询](cutover.sql)在原五列后追加 `due_at` 供采集端核对截止，原五列顺序不变。已在 macOS 26.5 arm64、MySQL 8.0.46 和 PyMySQL 1.1.2 上复跑 [verify_cutover.py](verify_cutover.py) 与 [verify.py](verify.py)。本机三组件运行方法和证据见[监控实验](../prometheus-pushgateway-warehouse-batch/README.md#schedule-handover)。

<a id="deadline-observation"></a>

## 早班补回 7 单后，还能知道截止时是否缺报吗？

**把在线覆盖和截止审计分开。** 在线结果可以从缺报变为 7 单；审计保存观察当时能读到什么，不根据补报后的状态倒推。不要拿任务启动、SQL 插入或写入 `NOW()` 的时刻当作提交可见时间。

1. 用[班次计划和回执表](schema.sql)与[审计表](cutoff-observation.sql)。按仓、开班时间、输入版本与不可变截止核对。仅适用于同一权威 MySQL 主库、同一可核实且不回拨的时钟域、回执只增不删的范围。主从切换、时钟跳变或数据回档后不能直接沿用这些推断。
2. 用独立主库连接（自动提交、无外层事务）调用 [observe](cutoff_observation.py)，用数据库时钟在一次非锁定覆盖查询前后取界。回执为空保持 NULL，真实 0 保留。查询出错或查不到计划不留伪观测；缺证据才标不确定。同号重试保留最初成功保存的观察，不覆盖。断开在保存前只能重新观察，不能伪造先前记录。
3. 同一班次同一版本读取审计行，传入 [evidence](cutoff_observation.py)。**整次观察严格早于截止且回执已可见**，可判 `VISIBLE_BY_DUE`；**观察严格晚于截止且仍没看到回执**，在只增不删前提下可判 `MISSING_AT_DUE`。只有补报后才看到、观察跨截止、正好等于边界或从没观察都不能独立证明是否按时。证据相互矛盾应报告异常，不取最新覆盖。
4. 以稳定请求号安排截止前后检查。当前告警仍读[在线覆盖](coverage.sql)，独立审计读 `shift_observation`；这不是 CDC/真实提交时间采集，不承诺每班恰好在截止时取到快照。要求精确提交时刻时，应另验证权威提交日志及其时钟、保留范围和容灾。

```sh
sh labs/mysql-shipment-shift-coverage/verify.sh --cutoff-observation
sh labs/mysql-shipment-shift-coverage/verify.sh
```

2026-12-17，OpenAI 托管 Debian 13.7 x86_64 / Python 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46。[实测断言](verify_cutoff_observation.py)：数据库时钟实际跨过截止。东仓事务在截止前执行 INSERT，但超过截止仍未提交，观察缺报；提交后在线为 7，审计仍缺报。西仓截止前真零可见；已有结果但观察横跨截止、补报后才首次读和没有观察均不确定。失败观察无记录，同号重试不改写。固定排班、合成数据；未连接 Prometheus、真实调度、主从或回档。

官方资料：[InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL UTC 时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_utc-timestamp)。

<a id="missing-shift-runs"></a>

## 几班没回执：怎样区分目前连漏几班和历史仍欠几班

**解决什么问题？** 东仓四班没回执，但中间有一班明确回报 0 单不匹配。不能把四班都算成连续漏报；最近一班补回，也不能把之前的欠报清零。

**怎么用？** 从核准的班次计划读一个明确窗口，不从回执倒推班次。在 MySQL 按仓库、班次和输入版本连接有效回执。到期无回执才计缺；已报 0 仍是成功回报。按班次开始时间排序，保留非缺报的班次作分界，在窗口中分别计算欠报总数、最长连漏和截至最近到期班次的连漏数。休班不在计划中，不添加假分界。中间班次仍在宽限期是未知，不能把它前后两段都当作已确认的连续漏报；最近到期班次之后的待到期班不影响当前尾段。

适合从现有 MySQL 对账表做低频巡检。要每班补跑，继续按缺报班次的原键追账，不只看尾段聚合。需要保留「截止当时有没有回报」，用[独立观测回执](#deadline-observation)；这里读取当前可见结果，补报可改善当前指标，不能覆写历史证据。评估做告警时，窗口边缘可能截断更早的连续缺报，本例不验证自动通知或性能。

```sh
sh labs/mysql-shipment-shift-coverage/verify.sh --missing-runs
```

使用 Linux x86_64 普通用户、Python 3、curl、dpkg-deb；复用同一临时 MySQL 运行器。2026-12-23，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。合成东仓「总欠／最长／当前」为 4／2／2，旧班补回后为 3／2／2，最新班补回后变成 2／1／0。下一班到期仍无回执，当前连漏重新为 1。休班不切段，延长宽限的中间班暂停确认连续，别仓不受影响。窗口中无到期班次时没有结果行，不写健康零。

[查询 SQL](missing-runs.sql) · [独立数据库验证](verify_missing_runs.py) · [MySQL 窗口帧](https://dev.mysql.com/doc/refman/8.0/en/window-functions-frames.html)。未接实际仓历、排班版本切换、值班平台或生产数据。
