# 发货对账任务今天没跑，为什么看板还显示未匹配 0 单？

**解决什么问题？** 对账批任务退出后，Pushgateway 仍能暴露上次的零差异。即使抓取正常、刚刚重推了旧数据，也无法据此判断这次对账是否成功。运营需要区分刚核对过的零、过期结果、某仓缺报和整个监控入口不可用。

**建议怎么使用？** 对按仓结束后即退出的任务，在结果落账成功后，把未匹配单数和该次业务成功时间一起推送。用独立的预期仓库名单核对。看板只显示通过完整性和时效检查的单数，其他仓保留“未知”或“过期”，暂停使用该结果做放行判断。如果还要核对每个排定班次，先查[回执账本](#shift-coverage)，需要同时告警时再接[两路监控](#shift-monitor)。早班重推可能覆盖晚班时，按[最近到期班次](#latest-due)取差异数。

## 方案和取舍

| 需求 | 方案 | 验证边界 |
| --- | --- | --- |
| 任务已退出，仍要知道哪些仓最近成功 | [Pushgateway 和 Prometheus 联调](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness) | 需要维护仓库名单、分组与时效。实测两个仓的抓取、告警和恢复 |
| 只想保留最近一次写入的指标 | [按仓整组更新](../../labs/prometheus-pushgateway-warehouse-batch/README.md) | 适合查看历史结果。原样重推也会刷新推送时间，不能单独证明结果有效 |
| 常驻发货 Worker 要区分空队列和停止上报 | [预期 Worker 对照规则](../../labs/prometheus-warehouse-missing-metric/README.md) | 可以直接抓取时按仓和 Worker 检查。[清单副本切换](#roster-switch) · [实测无效样本和恢复](#queue-depth)，无法识别仍在暴露的旧批次结果 |
| 最新对账为 0，还要发现早一班缺报 | [分别采集最近结果和班次回执](#shift-monitor) | MySQL、Pushgateway 与 Prometheus 真实联调。需要独立的排班清单和常驻采集端 |
| 早班晚到，仍要看最近已到期班次 | [按开班时间选到期计划](#latest-due) | 依赖独立清单与可信回执。缺报留空，推送端仍可能被覆盖 |
| 同一班只换版本，旧结果仍显示零单 | [排班换版与采集清单交接](#schedule-handover) | 同一窗口内逐仓核对版本，清单与账本不一致时隐藏该仓班次结果 |
| 需要核对每个班次有没有已提交结果 | [按计划逐班次核对回执](#shift-coverage) | MySQL 已测，缺回执不是已核对的零，不推断任务没启动 |
| 单机对账跨日停机，重启要按班次追补 | [APScheduler 与 SQLite](#shift-recovery) | 冻结输入后按班查缺，未封账保留未知 |
| 周末临时开仓，之后还要补做漏掉的对账 | [补班计划与原班次回执](#makeup-shift) | 固定区间核对开仓日，Quartz 即时补做与 MySQL 联调。需独立排班和冻结输入 |
| 发货周报重导后多算运费 | [跨批验票再按仓汇总](#weekly-overlap) | Polars，同一商家的一票一行快照，五列可装入内存 |
| 发货运费周报总额没错但少了一个仓 | [按原仓号和北京时间分周](#weekly-warehouse) | Polars，多份互不重叠的 CSV，仓号以原文为准 |
| 按档位算运费，总额相符仍可能漏票或免错单 | [独立出库清单与费率核对](#freight-manifest) | SQLite 单库、固定计价版本、非空清单，另有[已计价账单的逐票关联](#fee-positional-join) |
| 同票多笔同额运费、重传与部分冲销 | [按原收费行核对](#billing-lines) | DuckDB 同账期逐票复核，不能单靠票级合计证明每个行号真实 |

## 只看最近一次结果时的接入和验收

1. 在批任务确认对账结果落账后调用[上报示例](../../labs/prometheus-pushgateway-warehouse-batch/verify.py)。固定任务名与仓库号，完整 `PUT`。重试读原结果及原成功时间，失败不更新成功时间。
2. Prometheus 按[配置](../../labs/prometheus-pushgateway-warehouse-batch/prometheus.yml)抓取网关，[规则](../../labs/prometheus-pushgateway-warehouse-batch/freshness.yml)单独声明预期的上海、北京两仓。示例允许最近 3600 秒的结果，告警等待 2 秒，实际按调度周期、运行时长和容错要求设定。
3. 看板以 `shipment_reconcile:expected` 为仓库名单，按 `warehouse` 左连接 `shipment_reconcile:current_unmatched`。缺值保留为空。查[告警和核对方法](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness)定位原因。

在 macOS ARM64 上准备 Python 3、curl、tar、shasum 和下载网络。从仓库根目录运行[脚本](../../labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh)。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh
```

**2026-12-15 实测**　Pushgateway 1.11.4 与 Prometheus 3.16.0 真实回环联调。上海 0 单有效，北京缺报。旧结果过期后即使重推，上海仍不显示，已恢复的北京为 3 单。网关停止后只触发网关告警。无持久化重启后两仓缺报，逐仓补回已确认结果后恢复 0 和 3。[运行断言](../../labs/prometheus-pushgateway-warehouse-batch/verify_freshness.py)覆盖抓取、规则求值和告警触发、解除。另用 promtool 3.16.0 回归常驻 Worker 缺报规则。

仅限单网关、每仓单写者和可信成功时钟。旧任务晚到仍可覆盖新结果，需要在发布端按业务顺序串行。监控异常时先查业务回执，避免直接重做发货。涉及发货执行权与旧回执时查[发货任务超时重领](shipment-task-lease-recovery.md)。未接生产调度、实际对账账本、看板或 Alertmanager。


<a id="shift-review"></a>
## 一班待复核，其他仓能否先出账？

只有各班独立、允许部分出账时才用 [sweep_independent](../../labs/apscheduler-reconciliation-coalescing/periods.py)。APScheduler 唤醒查缺任务，SQLite 在同一事务内为每班设保存点。仅约定的复核拒绝回滚该班，其他错误使整批失败。需要同批一致时用[默认整批回滚](#shift-recovery)。

作业成功也要核对返回的待复核名单与班表。缺回执显示未知，解除复核后再扫。2026-12-25，APScheduler 3.11.3 与 SQLite 3.50.4 实测，西仓两次被拒期间东、北仓已有回执，放行后只补西仓。[运行与结果](../../labs/apscheduler-reconciliation-coalescing/README.md#shift-review) · [隔离与恢复用例](../../labs/apscheduler-reconciliation-coalescing/verify_review.py) · [调度入口](../../labs/apscheduler-reconciliation-coalescing/verify_periods.py)。未对接实际审批或告警。

<a id="shift-recovery"></a>
## Python 对账服务跨日停机，怎么补齐漏班？

若只刷新当前快照，可以合并迟到计划。若每班都要回执，使用独立排班和冻结的票号集合，重启后由 APScheduler 唤醒 SQLite 查缺。没有封账的班次保留欠报，写失败整批回滚，修好再扫。已有 Quartz 和 MySQL 且需要审批补班时，参见[仓历方案](#makeup-shift)。监控识别缺报与补做本身分别验收。

[接入与命令](../../labs/apscheduler-reconciliation-coalescing/README.md#shift-recovery) · [按班对账](../../labs/apscheduler-reconciliation-coalescing/periods.py) · [跨进程核对](../../labs/apscheduler-reconciliation-coalescing/verify_periods.py) · [原调度次数实验](../../labs/apscheduler-reconciliation-coalescing/test_reconciliation_schedule.py)。安装依赖后执行 `python3 -B labs/apscheduler-reconciliation-coalescing/verify_periods.py`。2026-12-24，APScheduler 3.11.3 和 SQLite 3.50.4 单机联调，固定跨日班表，一次唤醒写入三班，补封后双进程合计新增一班，再重启新增零班。未联调生产仓历或告警。

<a id="makeup-shift"></a>

## 仓库周六补班漏对账，周一休仓，周二已报零差异，还要补哪天？

**解决什么业务问题？** 周一到周五的规则加休仓清单，无法增加周六的开班时刻。即使周二对账成功，周六仍可能缺报。

**建议怎么使用？** 仓库只会额外停工时，保留[工作日规则](../../labs/quartz-holiday-calendar/README.md)。周末可能补班时，使用限定日期范围的每日 Cron，逐日批准，明确排除所有休仓日。若每班都要有结果，用独立 MySQL 排班逐项核对，已到宽限截止才按原班补做。原输入版本已变、来源缺失或结果冲突时保留现场。只想看最近结果查上报时效，已有账本只需查缺时直接看[逐班核对](#shift-coverage)。

- [运行与核对](../../labs/quartz-holiday-calendar/README.md#makeup-shift) · [排班窗口](../../labs/quartz-holiday-calendar/src/test/java/io/github/middlewarelab/quartz/WarehousePlan.java) · [查缺、调度、补做事务](../../labs/quartz-holiday-calendar/src/test/java/io/github/middlewarelab/quartz/WarehouseShiftTest.java) · [隔离实例和结果验收](../../labs/quartz-holiday-calendar/verify_mysql.py)。
- 2026-12-22，Quartz 2.5.2、MySQL 8.4.13、Connector/J 8.4.0，JDK 17 和 21 各通过一次。固定仓历核对周六补班和周一休仓。真实启动调度器即时补做周六，事务回滚后仍可查缺，并发重投只留一份未扫 1 票的回执，周二仍是 0。未实测跨日等待、断机重启或生产调度。

<a id="shift-coverage"></a>

## 最近一班成功，怎样查出之前哪一班缺结果？

按仓生成独立排班清单，固定每班输入版本和宽限截止。实际任务成功后把原班次与结果写进同一 MySQL 回执；查询以计划为左表，空回执保留未知，宽限结束后才计作缺回执。补跑使用原班次键，后来的另一个班次结果不能帮助填旧班次；同一班次重试不能改结果。这个方案和最近结果时效互补，不用监控的推送时间假装每班都已执行。

2026-12-15 用 MySQL 8.0.46 实测。[MySQL 实测与运行命令](../../labs/mysql-shipment-shift-coverage/README.md) · [班次覆盖 SQL](../../labs/mysql-shipment-shift-coverage/coverage.sql)。东仓旧班次缺回执、后班为真零、提交前不可见、回滚和补回原班次已验证；不包含实际调度和通知。

<a id="shift-monitor"></a>
## 最近对账成功，还要查每一班有没有漏报吗？

**不能用一小时内的一次成功证明所有班次都跑过。** 需要逐班核对时，按独立排班查看已提交回执。没有回执的班次先查任务是否仍在运行、失败或回滚。要证明调度器实际启动过，另需执行记录。

- 对账任务把结果按原班次提交到 MySQL。最新结果按仓推到 Pushgateway，早班补录只写回原班次。若补录也推到同组，见[迟到覆盖实测](#latest-due)。相同结果重放不重复记账，冲突需人工裁决。
- [独立采集端](../../labs/prometheus-pushgateway-warehouse-batch/shift_exporter.py)每次抓取读取[回执明细](../../labs/mysql-shipment-shift-coverage/coverage.sql)，与清单核对开班时间、截止和输入版本。清单不符时隐藏本仓统计。数据库读失败时班次覆盖为未知。
- Prometheus [分开抓取](../../labs/prometheus-pushgateway-warehouse-batch/prometheus-shifts.yml)最近结果和班次统计，[告警规则](../../labs/prometheus-pushgateway-warehouse-batch/shift-rules.yml)分别处理到期缺报、计划不符、清单外仓和采集失败。按仓查看 `shipment_reconcile:shift_count`，保留待完成的班次，缺值不补零。

在 macOS arm64 用非 root 账户准备 Python 3 和 pip、curl、tar、shasum，从仓库根运行[脚本](../../labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh)。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh --shifts
```

**2026-12-15 实测**　MySQL 8.0.46、Pushgateway 1.11.4 与 Prometheus 3.16.0 同机联调。上海最新为 0，早班缺回执仍告警。补录 7 单时，未提交与回滚都不解除，提交后最新仍为 0，未来一班仍待完成。账本读失败和网关下线分别只影响一路。[查看运行输出和边界](../../labs/prometheus-pushgateway-warehouse-batch/README.md#shift-monitor)及[业务断言](../../labs/prometheus-pushgateway-warehouse-batch/verify_shifts.py)。只核对当前可见的回执，未验证历史截止时点、调度器运行记录或通知送达。

<a id="latest-due"></a>
## 早班重推把晚班的 3 单刷成了 0，看板该信哪个数？

**解决什么业务问题？** 北京晚班已经查出 3 单差异。早班的零差异重试晚到，覆盖同仓指标。两班结果都在一小时内，时效检查照样通过。

**建议怎么使用？** 如果运营要的是最近一个已过宽限期的班次，先按计划选班，再取该班回执。每仓在窗口中只考虑 `due_at <= 检查时间` 的计划，按开班时间 `shift_start` 取最大。早班宽限更长也不改变顺序。若业务要的是最后一次成功上报，则单独保留[推送时效](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness)查询，并在发布端保证顺序。只做事后稽核可直接用[逐班查询](#shift-coverage)，无需部署推送链路。

1. 任务按仓、班次、输入版本把结果提交到 MySQL。复用[采集端](../../labs/prometheus-pushgateway-warehouse-batch/shift_exporter.py)和[原查询](../../labs/mysql-shipment-shift-coverage/coverage.sql)，在同一批明细中选班。按仓校验独立清单后才暴露结果。
2. 看板把 [Prometheus 规则](../../labs/prometheus-pushgateway-warehouse-batch/shift-rules.yml)中的 `shipment_reconcile:due_reported` 和 `shipment_reconcile:due_unmatched` 按仓关联到预期名单。前者为 0 表示缺报，差异栏留空。前者为 1 且后者为 0 才显示零单。计划不符、采集失败或窗口中尚无到期班次时，两项都为空。
3. 同班重复回执核对内容，冲突保留原结果。回滚后按原键重试。晚到推送仍可改写网关，恢复前先核对业务结果和原完成时间。不要把推送值或前班单数填入空栏。到期班次按计划选取，不附加一小时的推送时效限制。要查漏报仍需[逐班告警](#shift-monitor)。

**2026-12-16 实测**　沿用上面的 `--shifts` 命令。MySQL 8.0.46、Pushgateway 1.11.4、Prometheus 3.16.0 联调。按上海、北京顺序，迟到推送使时效查询从 0、3 变成 7、0，到期班次仍为 0、3。北京晚班未提交或回滚时空缺，提交后先于推送显示 3。上海下一班提前交的 9 单不参与选班。[联调断言](../../labs/prometheus-pushgateway-warehouse-batch/verify_shifts.py) · [运行命令、输出与限制](../../labs/prometheus-pushgateway-warehouse-batch/README.md#latest-due)。这只反映查询时已可见的结果。多写者发布裁决与历史截止审计仍在[待办](backlog.md)。

<a id="schedule-cutover"></a>

## 改班从切换点生效，旧班欠报仍得补

把新版和未来班次在同一个 MySQL 事务发布。对每个班次按**开班时间**算它所属的版本，切换点同刻归新版。旧计划写过的回执可审计但不自动带入新班；切换点之前的欠报仍按原班补。若只是一个固定班次清单，用[原逐班查询](#shift-coverage)即可，不必引入排班版本。

[运行与结果](../../labs/mysql-shipment-shift-coverage/README.md#schedule-cutover) · [版本表](../../labs/mysql-shipment-shift-coverage/cutover-schema.sql) · [覆盖查询](../../labs/mysql-shipment-shift-coverage/cutover.sql) · [争锁、回滚与读侧断言](../../labs/mysql-shipment-shift-coverage/verify_cutover.py) · [运行脚本](../../labs/mysql-shipment-shift-coverage/verify.sh)。这一组验证 MySQL 账本。需联动告警时见[动态清单采集](#schedule-handover)。真实排班审批仍未验证。

<a id="schedule-handover"></a>
## 发货对账改班后，为什么网关显示 0，监控却应该报两班缺回执？

**解决什么业务问题？** 旧早班未交，晚班重排后时间没变，旧版晚班的零差异还在网关里。按开班时间和截止核对，仍可能把这个零误认成新版结果。

**建议怎么使用？** 需要在线发现缺报时，把[版本账本](#schedule-cutover)和审批侧发布的独立清单按仓、开班、截止、排班版本逐项核对。只做事后检查可以直接查账本。固定排班沿用[静态双路采集](#shift-monitor)。推送值仅回答最近一次写了什么。

- 排班服务按仓锁定并提交整版，回执按原班次和版本提交。[采集端](../../labs/prometheus-pushgateway-warehouse-batch/shift_exporter.py)每次抓取重读同一窗口的完整清单，用[生效计划查询](../../labs/mysql-shipment-shift-coverage/cutover.sql)比对。先到的一侧与另一侧不同步时，[规则](../../labs/prometheus-pushgateway-warehouse-batch/shift-rules.yml)隐藏不符仓的班次指标，持续不符再告警。文件丢失、损坏或查询前后内容变化时整路班次未知，修复后重新抓取，别沿用旧零。
- 清单对齐后，按[最近到期班次](#latest-due)读数，同时查欠报总数。迟到的旧晚班回执不能填新版，切换前的早班仍可补交。同值重放不多记，异值保留原账并核查。补录无需重启采集服务。
- macOS arm64 非 root 用户，准备 Python 3、pip、curl、tar、shasum 和下载网络。在仓库根运行[脚本](../../labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh)。

```sh
sh labs/prometheus-pushgateway-warehouse-batch/verify-macos.sh --handover
```

**2026-12-16 实测**　MySQL 8.0.46、Pushgateway 1.11.4 和 Prometheus 3.16.0 同机联调。上海新版晚班已到期却没有回执，差异留空。补新版 5 单、再补旧早班 7 单，欠报数按 2 → 1 → 0 变化，最近到期仍为 5。北京保持 3，网关上海仍显示 0。[联调断言](../../labs/prometheus-pushgateway-warehouse-batch/verify_handover.py) · [清单格式、PromQL、关键输出与恢复](../../labs/prometheus-pushgateway-warehouse-batch/README.md#schedule-handover)。审批时间为合成输入，当前账本无法证明截止当时已经提交。未验跨日切窗、双端共同回退或告警送达。

<a id="deadline-observation"></a>

## 晚到的补报修好了看板，为什么稽核还说截止时没报？

**看板回答现在，审计保存当时的观察。** 用独立主库连接观察已提交回执，记录读操作的数据库时间上下界。只增不删的回执在截止前已可见能证明按时，截止后仍缺能证明截至当时没有；只有补报后的结果或跨截止观察，不能追认按时。要求精确提交时刻时另验提交日志，不拿 INSERT 时间替代。

[接入和命令](../../labs/mysql-shipment-shift-coverage/README.md#deadline-observation) · [审计表](../../labs/mysql-shipment-shift-coverage/cutoff-observation.sql) · [观察与裁决](../../labs/mysql-shipment-shift-coverage/cutoff_observation.py) · [业务断言](../../labs/mysql-shipment-shift-coverage/verify_cutoff_observation.py)。MySQL 8.0.46 实测截止前插入但未提交的回执没有被提前算作已报；东仓后来补回 7 单，在线恢复而原审计不改。未验证真实调度、回档或跨主库时钟。

<a id="amount-conflict-gate"></a>

## 对账按最新发货金额出账，同一版却有两个值怎么办？

**解决什么问题？** 101 门店同一运单第 2 版先后报了 1,500 分和 1,700 分。最新值报表不能随机选一笔，更不能抹掉同编号的 202 门店运单。

**建议怎么使用？** 业务源给一张运单分配单调修订号。ClickHouse 追加保存原始上报，先判断各修订的金额与取消状态是否一致，再查每张运单的最新修订。有最新冲突就不报合计，等业务源确认并提交更高修订。重投一致仍只算一次，0 元和取消不可混成一种状态。只有确认上报齐全之后，这个门禁才足以判断能否给出合计，它不能用来代替上面的班次缺报核对。

[接入和实测命令](../../labs/clickhouse-versioned-shipments/README.md#amount-conflict-gate) · [追加表与视图](../../labs/clickhouse-versioned-shipments/amount-audit.sql) · [出账 SQL](../../labs/clickhouse-versioned-shipments/amount-report.sql) · [ClickHouse 22.8 实测](../../labs/clickhouse-versioned-shipments/verify_amount.py)。2,300 分 → 冲突不出账 → 修订后 2,400 分。未验证 CDC、实时补齐检查、分布式查询或生产发布。

<a id="strict-fee-cents"></a>

## 物流回调费用有 12.345，为什么报表却出了 12.10？

**解决什么问题？** 运费 12.345 加上折扣 −0.25，按两位小数直接读可能舍入后继续结算。如果合同只允许到分，应阻止出账，不用警告代替失败。

**建议怎么使用？** MySQL 先用 `JSON_TABLE` 定位原数组项，再检查数值类型、允许的小数位和范围；验完才转金额。坏费用不给总额，明确无费用与上报缺项分别处理。这里只核对数据库保存后的数值，不验证供应商原始字节或币种。

[表结构、接入和命令](../../labs/mysql-json-table-shipment-fees/README.md#exact-cents) · [SQL](../../labs/mysql-json-table-shipment-fees/exact-fees.sql) · [MySQL 8.0 实测](../../labs/mysql-json-table-shipment-fees/verify_exact.py)。原转换给 12.10 和警告，门禁拒绝；正常账单得 12.05。

<a id="raw-fee-bytes"></a>

## 运费回调原文有两个金额，为什么 MySQL 看起来只上报了一项？

**推荐：在写入 MySQL JSON 之前校验原始字节。** 回调入口检查重复字段与原数字的精度，而不是把解析后已经丢掉信息的对象再次序列化。MySQL 用同一事务保存已通过的原件、整分明细与回执，报表从这些明细汇总。同号同原件重查旧回执；换原文走更正，不能覆盖原账。能换协议时直接发整数分更简单，但仍要确认字段不重复。

运行 `sh labs/mysql-json-table-shipment-fees/verify-exact.sh --raw`。2026-12-22 云端 MySQL 8.0.46 实测存后只能看见 ¥19.30 或 ¥12.30，原文门禁拒绝重复和次分；正确两项 ¥12.30−¥0.25 合计 ¥12.05，失败和同号换件不改账。[接入说明](../../labs/mysql-json-table-shipment-fees/README.md#raw-fee-bytes) · [原文入口](../../labs/mysql-json-table-shipment-fees/raw_fees.py) · [联调断言](../../labs/mysql-json-table-shipment-fees/verify_raw.py)。未验真实 HTTP、承运协议或生产迁移。

<a id="restore-overlay"></a>
## 月结恢复时两份摘要都对，为什么单独恢复却缺回执？

同一批次重复核验时，完整版本的回执可能残留在旧目录里，掩盖另一个快照的缺件。单查备份退出码、仓库完整性，甚至对混合目录做摘要比对，都无法证明这一份快照能独立恢复。

在运费封账前，按候选快照 ID 每次恢复到新建的空目录，逐项比对独立业务清单。失败保留原通过记录，补齐后重新备份再核对。只复查历史时用原通过 ID，勿用最新快照代替。多个发布者竞争仍需单独保护通过记录。

2026-12-24 实测 Restic 0.20.0 和 Python 3.13.7。macOS 普通用户运行 `TMPDIR=/tmp python3 -B labs/restic-freight-close-gate/verify.py "$(command -v restic)"`。覆盖恢复会拼出两份匹配的文件，空目录核验拒绝缺件，完整版本重试不改变通过记录。未测多机发布。[脚本](../../labs/restic-freight-close-gate/verify.py) · [前后对照、环境和命令](../../labs/restic-freight-close-gate/README.md#restore-overlay)

<a id="restic-freight-close"></a>

## 月结备份有快照没回执，能用 latest 对账吗？

**不能把写入最新快照当本次封账。** 运费和回执必须配套时，先固定独立文件清单，再同时核对 Restic 的退出码和按准确 ID 恢复的内容。失败保留旧版供历史核对，本批标待处理，不发布不完整数据。这个方案核对归档内容；任务是否按时提交仍看业务回执或班次监控。

2026-12-18，Restic 0.20.0 本地仓库实测：读失败时退出 3 但产出 ID，最新快照只有 ¥13.45 运费；文件本来缺失时即使退出 0 也拒绝。补齐后确认两文件 SHA-256 摘要，原 ¥11.20 仍可按 ID 恢复。[依赖、接入和证据](../../labs/restic-freight-close-gate/README.md) · [实际运行与断言](../../labs/restic-freight-close-gate/verify.py)。

<a id="spring-dst-close"></a>

## 夏令时 02:30 对账重复跑，或春天漏了一天，怎么封账？

**用当地业务日期做账，触发只是唤醒。** 能改时间就避开切换小时；必须按原 02:30，明确重叠取哪一次、缺失何时到期，再独立扫描应封却没封的日期。Spring 按当地时区计算触发点，MySQL 以仓库＋当地封账日唯一写入；没有已核对的来源则不生成结果。单纯选 cron 方言或预览时刻不解决业务防重。

2026-12-18，用 Spring 5.3.31 和真实 MySQL 8.0.46 实测：柏林秋季两个 02:30，按 UTC 触发点入了 ¥26.90，正确只入 ¥13.45；春季 02:30 不存在，明确当地 03:00 起由补扫入 ¥11.20 一次。仅验证真实 CronExpression 和数据库，未运行注解调度器。[依赖与运行命令](../../labs/spring-mysql-daily-close-dst/README.md) · [触发计算及 JDBC](../../labs/spring-mysql-daily-close-dst/Verify.java) · [隔离 Python 启动](../../labs/spring-mysql-daily-close-dst/verify.py) · [可运行脚本](../../labs/spring-mysql-daily-close-dst/verify.sh)。

<a id="freight-cents"></a>

## 运费账单写了 900.4 分，为什么逐票核对还通过？

一票一费且约定整数分时，先核对 CSV 表头和金额原文，再按账户和文本运单关联。直接读成整数会丢失违规小数。DuckDB 1.5.0 在 2026-12-24 实测合计仍是 2400 分，新入口拒绝七类非法金额、错误表头和双空批。更正后整批重跑，东仓 1500、西仓 900。不能由列名证明真实币种或单位。多项收费另看[拆行核对](#billing-lines)。

[接入与证据](../../labs/duckdb-freight-positional-join/README.md#freight-cents) · [复现与恢复](../../labs/duckdb-freight-positional-join/verify_contract.py)

<a id="fee-positional-join"></a>

## 运费总额没变，为什么东仓多了、西仓少了？

两份来源可独立排序时，不按 CSV 行位置交接。以承运账户和文本运单为键，先查两侧缺票、多票与重复，同批唯一性通过后才关联费用。仅适用同账期、同币种、按账户每票一条费用的输入。和[出库文件逐票核对](shipment-file-import.md#csv-manifest)不同：这里两边的行字段不同，目标是把运费正确归给出库仓，而不是比对同结构的两份明细。

[实测和命令](../../labs/duckdb-freight-positional-join/README.md) · [缺票与重复核对 SQL](../../labs/duckdb-freight-positional-join/reconcile.sql) · [运行断言](../../labs/duckdb-freight-positional-join/verify.py) · [依赖](../../labs/duckdb-freight-positional-join/requirements.txt)。DuckDB 两种连接方式总额同为 2400 分，但仓归属不同；没有接真实账单或封账发布。

<a id="billing-lines"></a>

## 同票燃油费出现两次，还冲了两笔，月底到底付多少？

**建议** 在承运商按费用行结算且有独立逐票汇总时，先在报表导入端用 DuckDB 核对冻结的两份 CSV。以账户内不可变的费用行号识别重传，同额不同号各计一次。同号改票或改金额要整批退回。原费和冲销可乱序，按账户、原收费行号、文本运单和费种找到原收费，再按原行限制累计冲销。最后逐票比对行数、收费和冲销，按仓汇总净额。失败保留旧报表，拿到修正全批再重跑。

| 手上有什么 | 选择和限制 |
| --- | --- |
| 每票只有一笔结算金额 | 用[逐票唯一关联](#fee-positional-join)，不接受同票多项 |
| 要按配送档位算钱，还有免费自提 | 用[出库清单套费率](#freight-manifest)，保留零收费票。拆行方案要求先有正收费，可以全额冲销 |
| 一票多项，有行号、同账期原收费及独立汇总 | 用[拆行核对](../../labs/duckdb-freight-positional-join/README.md#billing-lines)。只有净额不能识别等量少报的收费和冲销。换成全新等额行号仍可能通过，需要更细的独立凭据 |

在报表生成前调用 [reconcile](../../labs/duckdb-freight-positional-join/verify_lines.py)，由 [SQL](../../labs/duckdb-freight-positional-join/billing_lines.sql) 控制整批结果。按[固定依赖](../../labs/duckdb-freight-positional-join/requirements.txt)安装后运行 `python3 -B labs/duckdb-freight-positional-join/verify_lines.py -q`。2026-12-23 在 macOS arm64、DuckDB 1.5.0 上用合成 CSV 实测，重复收费与冲销混入时直接求和 900 分，逐票按金额去重 1000 分，正确净额 1100 分。原费 500 分累计冲销 501 分被拦下。未接真实承运商、跨期冲销、并发发布或资金系统。

<a id="process-substitution-exit"></a>

## 两份清单内容完全一致，为什么这次对账仍不能发布？

导出程序可能写完正文才发现封账或校验失败。Bash 中 `cmp expected <(producer)` 返回的是比对程序的状态，即便 `pipefail` 打开也不核对导出方。先让导出方以前台命令写私有暂存文件，退出 0 后再比对完整文件；比对失败或输入读不到都保留旧版，本批不报成功。

[运行与限制](../../labs/bash-shipment-process-substitution/README.md) · [单发布者脚本](../../labs/bash-shipment-process-substitution/publish.sh) · [受控退出的导出夹具](../../labs/bash-shipment-process-substitution/producer-fixture.sh) · [实测断言](../../labs/bash-shipment-process-substitution/verify.sh)。同字节的失败导出与成功导出分别验证，不接真实数据库。

<a id="go-ticker-shutdown"></a>

## 发货对账轮询关停后仍卡住，为什么 Stop 不能结束 Worker？

Go 的 `Ticker.Stop` 不会关闭通道。把停机事件传给可取消的 context，轮询同时监听 tick 和取消，调用方再等待退出。核对进行中也要使用 context，未验完候选不得发布；已提交版本不能靠取消回滚。

[接入](../../labs/go-shipment-ticker-stop/README.md) · [轮询代码](../../labs/go-shipment-ticker-stop/poll.go) · [真实 Go Ticker 与停机断言](../../labs/go-shipment-ticker-stop/poll_test.go)。合成运行中关停只保留原报表 v1；不含实际数据库、容器停机或持久化发布。

<a id="sqlite-freight-rate-cardinality"></a>

## SQLite 运费一票匹配两条却没报错，缺费率也显示免费，怎么封账？

SQLite 标量子查询只取第一行，没行时返回 NULL；不能用 COALESCE 把缺价当免运费。对已固定账期、币种和来源版本的费率，先[确认运单齐全、档位正确](#freight-manifest)，再按承运账户与服务档位逐票统计右表主键，必须恰好匹配一条才发布。同一写事务换版，任一写入失败保留旧报表。若两份文件本来按票对接，另见[按运单关联承运账单](#fee-positional-join)，不要用费率键替代运单身份。

[接入与验证范围](../../labs/sqlite-freight-rate-cardinality/README.md) · [实际断言](../../labs/sqlite-freight-rate-cardinality/verify.py)。2026-12-20，SQLite 3.55.0 实测，一票两价、另一票缺价均拦截，写到第三票失败整批回滚；修正后按票发布 900/0/400 分，自提零价不受影响。仅在本地隔离库测试。

<a id="freight-manifest"></a>

## 每票只匹配一条费率，为什么免单仍会记到别的运单？

**解决什么业务问题？** 三票分别为 900、0、400 分。出库端漏传免费自提票或互换后两票的档位，总额仍是 1300 分。若只在收到的票上查费率，两种情况都会通过，整批漏传还可能清空上版。

**建议怎么使用？** 按账户和服务档位套价时，在[逐票费率检查](#sqlite-freight-rate-cardinality)前增加独立出库清单。固定一个账期、币种和费率版本，从出库方取得已核准的非空清单。只拿到待验表时无法判断漏票，应暂缓发布。已有逐票金额时按[账单关联](#fee-positional-join)核对。只有表头且确需发布零票的 CSV 另查[独立封账回执](shipment-file-import.md#csv-zero-release)。

- 导入完成后，在任务报成功前调用 [replace_report(db, manifest)](../../labs/sqlite-freight-rate-cardinality/freight.py)。按承运账户、文本运单号和档位比对双向差异，再按账户与运单查重复。两个账户各有 `0007` 时分别计费，同一账户的 `7` 和 `0007` 也保留两行。
- SQLite 在同一写事务内核对清单和费率、替换明细并回读。缺票、多票、档位错位或写入不全都保留旧版。遇锁释放后重新核对整批。回执丢失先重开库核对同批明细，不能据此推断其他版本是否已发布。
- [建表、运行和结果](../../labs/sqlite-freight-rate-cardinality/README.md#freight-manifest) · [文件库断言](../../labs/sqlite-freight-rate-cardinality/verify_manifest.py)。运行 `python3 -B labs/sqlite-freight-rate-cardinality/verify_manifest.py`。2026-12-21，macOS arm64、CPython 3.13.7、SQLite 3.50.4，12 项通过。拦下少票、同数同额错档及空批，双连接验证提交遇读锁回滚，进程中断后区分旧版与已提交新版。未验证清单来源、双方共同漏票、跨批防回退及真实承运账单。

<a id="freight-release-fence"></a>
## 总额一样，怎样防止运费错批或旧版本覆盖当月账单？

**推荐独立批准费率，再按修订号发布。** 出库负责给已批准的逐票清单，计价负责给独立的账期、币种及费率修订，发布器逐票核对金额。相同总额不证明每票对。若收到的是承运商逐票结算文件，先按[准确运单关系](#fee-positional-join)核明细，不把待验金额当自己的复核依据。

在封账任务发布处用 [publish_release](../../labs/sqlite-freight-rate-cardinality/release.py)；SQLite 写事务同时提交逐票明细和当前修订。旧批按版本拒绝，同批内容一致时只回原结果，版本相同但内容变了要人工查审批；遇写锁按原版本退避重跑。查询服务应同一次读取版号与明细。如果只有固定版本或无法提供独立批准，使用[清单预检](#freight-manifest)保留疑点，不宣称能防旧批覆盖。

运行 `python3 -B labs/sqlite-freight-rate-cardinality/verify_release.py`。[依赖和操作](../../labs/sqlite-freight-rate-cardinality/README.md#release-fence) · [文件库联调](../../labs/sqlite-freight-rate-cardinality/verify_release.py)。2026-12-22，SQLite 3.55.0，WAL 多连接：同为 1300 分的错价被拦；v3 发布持锁时旧 v2 先遇写锁，提交后重试按过期拒绝；旧读事务仍是完整 v2，新读是完整 v3；版号写错整批回滚。未验真实批准来源、跨机器和恢复旧备份。

<a id="freight-final-check"></a>

### 运费明细变了，为什么仍是旧版号？

更新版号的触发器可以静默跳过写入，也可能改动刚核对的费用。已有独立批准清单时，在 [publish_release](../../labs/sqlite-freight-rate-cardinality/release.py) 最后一条写语句后、提交前，回读账期、币种、版号和逐票金额。任一不符都以 `publication_mismatch` 回滚。查清触发器规则后用原批准批次重试，若已有更高版则停下核账。提交后被别的写者改账不在此检查范围。

[运行步骤与前后状态](../../labs/sqlite-freight-rate-cardinality/README.md#freight-final-check) · [故障与重试断言](../../labs/sqlite-freight-rate-cardinality/verify_release.py)。2026-12-25 本机 SQLite 3.50.4 WAL 验证了跳更版号和总额不变的两票错分，均保留完整旧版。

<a id="missing-shift-runs"></a>

## 仓库有四班欠报，为什么不是连续漏了四班？

**总欠报和连续漏报是两件事。** 用核准的计划顺序，在 MySQL 给每班标记是否到期且无回执，然后再分段。已报零差异或未到期的中间班不能连接两段缺报；真实休班没有计划，不凭空切段。最近到期班次补报后，当前连漏可以归零，但仍要补跑历史欠班。[接入与实测](../../labs/mysql-shipment-shift-coverage/README.md#missing-shift-runs) · [窗口查询](../../labs/mysql-shipment-shift-coverage/missing-runs.sql) · [实测断言](../../labs/mysql-shipment-shift-coverage/verify_missing_runs.py)。只验当前可见回执，审计截止证据仍用原有独立观测。

<a id="queue-depth"></a>
## 仓库积压出现负数，或同一进程报了两个零，还能判为空队列吗？

常驻发货进程可被直接抓取时，给看板接入[积压规则](../../labs/prometheus-warehouse-missing-metric/rules.yml)。独立名单确定预期仓库和进程，Prometheus 仅对唯一、有限、非负整数的深度显示数量。缺失和无效都显示未知，分开排查。只关心完全停报时可沿用缺失告警，代价是无法发现值异常。批任务退出后保留的旧零值仍需按上面的业务成功时间检查。

2026-12-25，Prometheus 3.16.0 对本机两个合成端点实际抓取，验证重复零、异常值、停报与恢复，未接真实队列或通知渠道。[回环实验](../../labs/prometheus-warehouse-missing-metric/verify_live.py) · [命令与结果](../../labs/prometheus-warehouse-missing-metric/README.md#queue-depth)

<a id="ticket-coverage"></a>
## 分仓实收行数没变，一票重传抵掉一票漏报怎么发现？

**建议** 每批每票只有一笔实收、且有独立封账明细时，在看板汇总前调用 [reconcile_tickets](../../labs/pandas-warehouse-coverage/coverage_report.py)。用批次、票号和所属仓核对，再算金额。只有已在上游逐票核对的批次才直接走[金额覆盖](#fee-coverage)。只有仓库名单或总行数时无法证明没有漏票。

- 同票同仓同金额重传只计一次。票号按原字符串匹配，001 和 1 分开。错批、换仓、缺票、多票或同票不同金额均停止本批发布。核对两端原始数据，补齐后用完整快照重算，不按到达顺序挑一条。
- 数据齐全后仍须检查金额。整票存在但金额为空时只保留已知小计。两端同时漏票、金额本身填错或多个版本抢发都需要额外控制。
- 2026-12-28，pandas 2.2.3 在本机内存实测。三行输入仍能把东仓 350 分算成 200 分且标为完整。逐票核对拒绝该批，补票后东仓 350 分、西仓 0 分，乱序重传结果不变。[运行命令与结果](../../labs/pandas-warehouse-coverage/README.md#ticket-coverage) · [核对脚本](../../labs/pandas-warehouse-coverage/verify_tickets.py)

<a id="fee-coverage"></a>
## 一票零元、一票金额没填，仓库实收能报零吗？

不能。对已核对票号的单批明细，在看板输出前用 [pandas 分仓汇总](../../labs/pandas-warehouse-coverage/coverage_report.py) 比较行数和已知金额数。整仓实收只读 fee_cents。部分缺值时保留已知小计供排查，未知和未上报分别标记。若有票据缺仓号，先暂停整批正式金额展示。若缺的是班次回执，改查[班表与补做](#shift-recovery)。金额齐全也不能证明数据新鲜。

2026-12-26，pandas 2.2.3 实测，西仓已知小计 0、正式金额为空，补齐后为 125 分，倒序重算相同。[命令与覆盖范围](../../labs/pandas-warehouse-coverage/README.md#fee-coverage) · [业务断言](../../labs/pandas-warehouse-coverage/verify.py)。仅验证内存汇总，未接真实报表。

<a id="fee-decimal"></a>
## 运费事件升级后还能读，为什么 138.40 元变成了 1384 元？

Java 对账消费者在汇总前先核对每条消息真实的写入 Schema 和约定的读取 Schema。人民币费用固定 decimal(8,2) 时，任一侧不符就隔离待核。若双方可以改协议，也可统一传整数分并明确币种和范围。文件导入另按原文检查金额。

[校验入口](../../labs/avro-shipment-fee-decimal/src/test/java/io/github/middlewarelab/avrodecimal/FeeReader.java) · [真实编解码断言](../../labs/avro-shipment-fee-decimal/src/test/java/io/github/middlewarelab/avrodecimal/FeeDecimalTest.java) · [运行与结果](../../labs/avro-shipment-fee-decimal/README.md#fee-decimal)。2026-12-26，Avro 1.12.2 本地实测，未联调消息系统和账本。

<a id="weekly-warehouse"></a>

## 发货运费周报把仓号 01 和 1 合并了，怎么恢复？

先看原始 CSV。若两者在仓库档案里是不同仓，且原文件仍有前导零，在[周报查询](../../labs/polars-shipment-weekly/weekly_freight.py)扫描时把仓号指定为字符串。已经合并的总数无法反推出分仓金额。若两者是同仓别名，应先按可信档案映射。若怀疑漏票，另用[独立清单](#freight-manifest)核对。

在发货导出完成后、发布报表前，固定互不重叠的批次，按北京时间周一和原仓号汇总。从仓库根按[运行步骤与证据](../../labs/polars-shipment-weekly/README.md#weekly-warehouse)执行[回归测试](../../labs/polars-shipment-weekly/test_weekly_freight.py)。2026-12-26，Polars 2.2.0 实测同周总额均为 800 分，修复前只剩一个仓，修复后 01 仓两单 350 分、1 仓一单 450 分。未验并发发布或跨批去重。

<a id="weekly-overlap"></a>

## 发货周报两次导出有重叠，怎样避免同票运费算两次？

对同一快照里每票应有一行的 CSV，调用[周报查询](../../labs/polars-shipment-weekly/weekly_freight.py)时传 `overlapping=True`。先对整批核对单号、仓号、状态、发货时间和金额，再筛已发货与报表周。否则取消行或移到上周的修订可能在验票前消失。冲突时整批停发，请源端确认后重导。

已保证互不重叠时用[默认扫描](#weekly-warehouse)减少内存开销。一票允许多笔收费时改按[收费行](#billing-lines)核对，不能按票折叠。

2026-12-26，Polars 2.2.0 实测 3 行 750 分还原为 2 单 450 分，四类冲突被拒。仅限一次查询的输入集，不保证多任务发布唯一。[步骤与结果](../../labs/polars-shipment-weekly/README.md#weekly-overlap) · [回归断言](../../labs/polars-shipment-weekly/test_weekly_freight.py)

<a id="roster-switch"></a>
## 发货积压缺报已满两分钟，为什么清单切换后还在等待？

常驻任务的预期清单有冗余来源时，先按仓库和 Worker 固定告警身份，再扣除实际上报者。否则实例地址变化会让同一次缺报重新计时。要求交接期间至少一个来源持续声明该 Worker。若清单本身断流，需要单独监控清单可用性。若各来源代表不同租户或分片，则必须保留这些维度。短时批任务的结果时效另看本页 Pushgateway 方案。

[规则](../../labs/prometheus-warehouse-missing-metric/rules.yml) · [切换时间线](../../labs/prometheus-warehouse-missing-metric/rules.test.yml) · [回环脚本](../../labs/prometheus-warehouse-missing-metric/verify_live.py) · [接入命令和实测](../../labs/prometheus-warehouse-missing-metric/README.md#roster-switch)
