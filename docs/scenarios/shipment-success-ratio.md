# 发货成功率突然升到 100%，能相信吗？

**解决什么业务问题？** 两个发货进程分别成功 98/98、1/2。看板显示 75% 说明把进程等权平均了。昨天显示 99%，今天跳到 100%，还得确认报错的那个进程和它的失败计数都在。即使抓取一直返回 200，也可能只剩成功计数。

**建议怎么使用？** 先确认要算的是发货请求成功率还是最终发货成功的订单占比。下表都按尝试次数统计。若 Python 发货服务刚换过 Worker，先查[异常退出与未分类请求](#worker-exit)。值班看板有可信实例名单时先检查采集覆盖。出现过 NaN、无穷大或负数时，先[核对窗口内的计数值](#counter-values)。若失败计数仍有样本却不再增长，且能单独统计完成次数，使用第三种方案。若可能漏登或刚缩容，优先查第四种方案。若同一台 Prometheus 抓多个集群，先检查[同名进程是否被混用](#cluster-ratio)。需要整仓合计时还要[核实应参与的集群](#rollup)。集群数正确但可能漏掉其中一台进程时，再查[独立在岗记录](#duty)。没有独立名单依据时只作趋势参考，单独核对发货流水。

| 条件 | 推荐与取舍 | 验收信号 |
| --- | --- | --- |
| 已有其他机制核实采集完整，只需修复大小实例等权问题 | [按仓加权，5 分钟](../../labs/prometheus-shipment-success-recording/README.md)只需业务计数器，漏采也可能有结果 | 东仓 99%，全失败 0%，无请求无比例 |
| 需要识别整台掉线、单个分类漏报或刚补报 | [核对名单和两类计数，2 分钟](../../labs/prometheus-shipment-ratio-coverage/README.md)需要独立名单和固定标签。异常期主动留空 | 失败计数缺失时即使原始值 100%，正式比例也消失。其他仓独立计算 |
| 失败数卡在零，仍有两种样本，且能独立统计完成次数 | [每次采集核对完成数和分类数](#counter-freeze)，需同一快照、额外差额指标和可信名单 | 冻结时本仓留空，真正全成功的仓仍显示 100% |
| 独立名单可能少传、过期，或失败进程刚离场 | [核对名单和最近两分钟出现过的实例](#roster-window)，需要独立确认时间、声明人数及完成数。正常缩容也可能短时留空 | 仍有名单外进程的样本时，不把剩余进程的满分当全仓结果 |
| 多个集群共用一份独立名单，仓和实例 ID 可能相同 | [按集群和仓核对](#cluster-ratio)。所有目标和成员都要带集群标签 | 两侧分别核对，漏标时只暂停该仓，其他仓仍可显示 |
| 同一仓横跨多个集群，有独立配置能确定该仓的承接范围 | [按尝试量跨集群汇总](#rollup)。额外抓取路由范围，缺少整侧时主动留空 | 单侧空闲可合计，整侧漏登记不可合计 |
| 监控名单和服务发现可能同时漏掉同仓的发货进程 | [按派工记录核对在岗身份](#duty)。需要独立的进程明细，多一次抓取，修复后可能短时没有比例 | 缺员时东仓满分停显，西仓仍显示 80% |

## 接入与核对

1. 在每次调用承运商的结果出口只计一次，启动时把成功和失败都初始化为零。Prometheus 的 `shipment` 抓取任务添加仓和实例标签。跨集群时还要在目标和名单同时标出集群。基础示例的失败标签是 `failure`，覆盖检查要求 `error`，切换前统一导出契约。避免把同一失败同时记到两类。
2. 将选定的[加权规则](../../labs/prometheus-shipment-success-recording/rules.yml)或[带覆盖检查的规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)加入 `rule_files`。前者查询 `warehouse:shipment_requests_success:ratio5m`。后者还要抓取独立的 `shipment_expected_worker`，把 `warehouse:shipping:coverage` 和 `warehouse:shipping:covered_success_ratio2m` 放在一起读。窗口不同，不直接比较数值。
3. 先核实名单、采集和规则评估正常。基础覆盖小于 1 显示「采集不全」，覆盖缺失显示「未知」。覆盖为 1 时，确认总请求速率为零才显示「暂无请求」。有请求且成功数为零才显示 0%。关闭跨空值连线和沿用上一值，原始比例只用于排障。
4. 故障时逐个检查应在名单的实例、`up` 和两种结果的样本数和数值，再修复导出或发现配置。让缺失的抓取点移出窗口后重新核对。同一规则重复求值无需重发业务请求。计数器重置交给每条序列的 `rate` 处理。并发重试会增加尝试数，超时后承运商实际受理、订单去重、撤销与补偿应按业务流水核对，监控无法还原缺失的单笔结果。

从仓库根目录运行，准备官方 Prometheus 和 promtool 3.16.0、Python 3 标准库。前两条命令核对[加权样本](../../labs/prometheus-shipment-success-recording/rules.test.yml)和[异常样本](../../labs/prometheus-shipment-ratio-coverage/rules.test.yml)。最后一条启动[本地抓取与查询](../../labs/prometheus-shipment-ratio-coverage/verify_live.py)，约两分半，输出依次为 `missing`、`warming`、`recovered`、`lost-again`，仅第三阶段允许显示东仓 90%。

```sh
promtool test rules labs/prometheus-shipment-success-recording/rules.test.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_live.py
```

<a id="counter-values"></a>

## 发货抓取一直成功，失败计数中间报过一次 NaN，还能显示 100% 吗？

**解决什么业务问题？** 蓝集群最新失败数是 0，抓取也成功，但两次正常读数之间有一个非法值。该值仍占一个样本，按次数检查发现不了。即便与完成数的差额显示正常，也不能证明本次导出的分类值可用。

**建议怎么使用？** 先暂停受影响分组的正式比例，修复导出，再等异常样本退出统计窗口。健康分组可继续看。整仓跨集群合计必须等所有应有分组恢复，不能只拿健康侧代替全仓。看见非法值不能推断某张运单一定失败。

1. 在 Prometheus 的 `rule_files` 载入[完整覆盖规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)。保留独立名单和每个实例的成功、失败两条计数。沿用 `warehouse_instance:shipping:paired2m`，按每条序列核对两分钟内所有抓取的样本数和数值，先检查再汇总。
2. [用查询定位异常实例和分类](../../labs/prometheus-shipment-ratio-coverage/README.md#counter-values)。有流量时也要先看 `warehouse:shipping:coverage`。低于 1 则留空，缺失则未知。`raw_success_ratio2m` 只用于排障。多集群按[各侧结果](#cluster-ratio)和[整仓就绪状态](#rollup)分别判断。
3. 真正重新从零计数且样本都合法时保留逐序列 `rate`。负数和无穷大要修复指标来源。若失败计数一直合法却不增长，改查[完成数与分类数](#counter-freeze)。仅需加权的 5 分钟规则没有本项检查。修复采集无需重发运单，按单重试及赔付仍需查业务流水。

在仓库根目录运行，需 PATH 内的 Prometheus、promtool 3.16.0 和 Python 3.10+ 标准库。

```sh
promtool test rules labs/prometheus-shipment-ratio-coverage/counter-values.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_counter_values.py
```

2026-12-21 在 macOS arm64 使用 Prometheus 和 promtool 3.16.0、Python 3.13.7。[固定序列](../../labs/prometheus-shipment-ratio-coverage/counter-values.test.yml)核对 NaN、负值、正负无穷和正常归零。[回环实抓](../../labs/prometheus-shipment-ratio-coverage/verify_counter_values.py)只注入一次失败分类 NaN。最新值恢复后，蓝侧原始比例仍为 100%，正式比例和东仓合计留空，绿侧 50%，西仓 80%。窗口恢复后东仓约为 99%。合成端点，未验证真实承运商或跨承运商去重妥投率。

<a id="counter-freeze"></a>

## 失败计数还在上报，但一直是零

同样是 100%，可能十次全成功，也可能有一次失败没进计数器。看 `up`、失败序列是否存在或失败数的变化次数，都无法区分这两种情况。先确认有没有一份独立的尝试完成数。若没有，不能用成功数加失败数充当独立证据。

有独立计数时，按[导出和查询步骤](../../labs/prometheus-shipment-ratio-coverage/README.md#counter-freeze)为每个实例增加 `shipment_result_gap`。以同一时刻的完成数减去对外输出的成功和失败数。使用[规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)里的 `warehouse:shipping:balanced_coverage2m` 与 `warehouse:shipping:verified_success_ratio2m`。仓内任一预期实例未核平就留空。恢复时先核对尝试流水，再修正计数，等差额离开窗口后复查。不要为了修看板而重新发货。

2026-12-19 在 macOS 26.5 arm64 上用 Prometheus 3.16.0 [抓取合成端点](../../labs/prometheus-shipment-ratio-coverage/verify_frozen.py)。东仓每十次有一次失败，失败计数冻结后，旧比例为 100%，新查询无值。补记并等窗口恢复后显示 90%。西仓真正的 100% 保留。若完成数也跟着冻结或失败被错分成成功，差额仍可能为零。未验证真实承运商或最终订单妥投率。

<a id="roster-window"></a>

## 名单少了一台，或者刚缩容，就能报 100% 吗？

不能只看名单内的覆盖率。东仓 A 成功 98/98、B 成功 1/2，合计 99%。如果名单删掉 B，即使两台都在报数、各自的完成数也核平了，只统计 A 仍会显示 100%。若 B 确实刚下线，最近两分钟也可能包含它的失败。

**建议怎么使用？** 在单集群内，有独立的名单确认时间、应有成员数和完成数时，用[同一组规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)中的 `warehouse:shipping:audited_success_ratio2m`。先核对本次名单是否完整，确认时间距求值时刻应为 0 到 90 秒，再反查近两分钟内是否出现名单外的实例。单仓少报只隐藏该仓的比例。共享名单源失效则所有仓都待核。用原始计数排查原因，不把未经确认的进程直接并入分母。

- `warehouse:shipping:roster_ready2m` 为 0 或缺失时，显示「名单待核」。先查 `warehouse_instance:shipping:unlisted2m`，再查确认时间和声明人数。抓取正常也可能在反复读取旧名单。
- 漏登时从独立来源核准后补齐。若仍有完整的分类和完成数，下一次核对就可能恢复。批准缩容时保留空档，等离场实例的最后一个样本移出窗口。两种情况都不要重发业务请求。
- 名单通过后仍按前面的采集、完成数和流量判断。既没登记、又从未留下任何监控信号的实例，需要外部证据。不能从剩余进程推断它没有失败。

见[接入配置和命令](../../labs/prometheus-shipment-ratio-coverage/README.md#roster-window)、[固定时间样本](../../labs/prometheus-shipment-ratio-coverage/roster.test.yml)与[真实抓取脚本](../../labs/prometheus-shipment-ratio-coverage/verify_roster.py)。2026-12-19，Prometheus / promtool 3.16.0 在 macOS arm64 核对。99% 对照使用合成序列。回环实抓另用约 90% 的东仓，漏登及下线过渡期原查询显示 100%，新查询留空，旧样本移出窗口后恢复 100%。西仓各核对点保持 80%。未接真实伸缩控制面。

<a id="cluster-ratio"></a>

## 蓝集群缺了一台，绿集群同名进程全成功，为什么还能算出满分？

**解决什么业务问题？** 蓝、绿两个集群都有东仓进程 `a`。只按仓和实例关联时，名单要求的是蓝集群，实际抓的是绿集群，竟然也能通过覆盖和完成数检查。蓝集群全失败、绿集群全成功时，需要保留分侧读数排查失败。

**建议怎么使用？** 一台 Prometheus 抓取多个集群，且有一份共享的可信名单时，在抓取目标和名单都带上 `cluster`。用[分集群核对规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)的 `cluster_warehouse:shipping:success_ratio2m`，看板按集群和仓分别展示。它保留名单、失败计数和独立完成数检查，同一集群仓内按尝试量加权。只部署一个集群且从未带集群标签时，沿用[单集群查询](#roster-window)。

- 两边身份错配时，蓝侧采集覆盖为 0，绿侧是名单外进程，两侧都不显示比例。查服务发现和名单，再核对真实请求，不能据此判断蓝侧没有流量。
- 只有蓝侧确认时间过期时，只隐藏蓝侧。共享名单源抓取失败时两侧均待核。某条数据缺少集群时，无法确定它属于哪一侧，所有集群的该仓都暂时留空。修复后等未标集群的最后一个样本离开两分钟窗口。无需重发运单。
- 已有看板要复查选择器和图例。用同一个仓名选到两个集群时，不要平均两条比例。要看[同仓合计](#rollup)需独立范围。每个集群各有名单源或统计最终妥投订单，需另外验证。

[抓取配置、查询和结果](../../labs/prometheus-shipment-ratio-coverage/README.md#cluster-ratio) · [规则测试](../../labs/prometheus-shipment-ratio-coverage/cluster.test.yml) · [回环实抓](../../labs/prometheus-shipment-ratio-coverage/verify_clusters.py)。2026-12-20，macOS arm64、Prometheus 3.16.0，从名单错配时的错误 100% 改为留空。身份补齐后东仓分别为 0% 和 100%，西仓保持 80%。集群由本机合成端点和标签代表，未接生产集群。

<a id="rollup"></a>

## 同一仓在两个集群发货，怎样合计？一侧没有比例是空闲还是漏采？

**建议怎么使用？** 要看整仓尝试成功率，先问哪个独立来源能确认应参与的集群。若只有当前抓到的目标和进程名单，两边一起漏掉绿集群时，蓝集群的 100% 无法证明整仓满分。此时只展示[分集群结果](#cluster-ratio)。若一台 Prometheus 能同时抓到共享名单、分类与完成数，以及独立的路由范围，则按下列步骤核对全仓。

1. 在路由发布端导出每仓应有的集群、数量和确认时间，配置单独的 `scope` 抓取任务。使用[同一组规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)。每个应有集群都要通过名单、采集和计数核对，还要排除名单外的多余集群。核对身份，不能只比数量。
2. 查 `warehouse:shipping:rollup_ready2m`。为 0 或缺失时，对照路由修复目标、名单或旧快照，不沿用旧比例。范围源失联影响所有仓，单仓错配只影响本仓。额外集群离场后等旧样本移出两分钟窗口。
3. 就绪后用 `warehouse:shipping:rollup_success_ratio2m`。蓝侧 98/98、绿侧 1/2，按尝试量合计为 99%。某侧空闲但仍完整报数时允许合计。全仓无尝试要核对 `warehouse:shipping:rollup_rate2m` 两项均为零，不能把无值填成 0%。重试单独计次，恢复采集无需重发运单。

```sh
promtool test rules labs/prometheus-shipment-ratio-coverage/rollup.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_rollup.py
```

[依赖、样例配置与实测输出](../../labs/prometheus-shipment-ratio-coverage/README.md#rollup) · [固定序列](../../labs/prometheus-shipment-ratio-coverage/rollup.test.yml) · [回环抓取](../../labs/prometheus-shipment-ratio-coverage/verify_rollup.py)。2026-12-21，macOS arm64、Prometheus / promtool 3.16.0。固定序列核对精确比例，实抓合成端点核对约 99%、整侧漏登、范围过期、失联与恢复。不能发现三个来源共同漏登，未验证真实路由、跨监控实例合并或按订单去重。

<a id="duty"></a>

## 集群一个没少，同仓一台发货进程却从名单和采集一起消失，怎么查？

**解决什么业务问题？** 连续发货的一个进程从未被登记，也没有被抓取。同一集群仍有其他进程在报成功。路由范围与监控名单能互相对上，整仓仍可能误报 100%。

**建议怎么使用？** 若派工系统能独立给出每仓在岗进程、核准总数和确认时间，在[整仓合计](#rollup)上加[在岗核对](../../labs/prometheus-shipment-ratio-coverage/README.md#duty)。按集群、仓和进程双向比对，保留原来的分类、完成数及按尝试量加权规则。没有独立依据时，保留已知范围的读数，另查发货流水。仅给原名单改名不能发现共同遗漏。

- 在同一台 Prometheus 增加一个 `duty` 抓取源。先查 `warehouse_instance:shipping:duty_mismatch` 和 `warehouse_instance:shipping:duty_unlisted2m`。按派工记录修复名单和服务发现，等最后一次错配移出两分钟窗口，期间不要重发业务请求。
- 用[同组记录规则](../../labs/prometheus-shipment-ratio-coverage/rules.yml)的 `warehouse:shipping:duty_ready2m` 判断能否展示 `warehouse:shipping:duty_success_ratio2m`。单仓错配只停该仓，共享在岗源失联时所有仓都停。就绪但零尝试不显示比例，全部失败才报 0%。
- 2026-12-22，macOS 26.5 arm64、Prometheus / promtool 3.16.0、Python 3.13.7。[回环实抓](../../labs/prometheus-shipment-ratio-coverage/verify_duty.py)中，东仓漏掉 b 时原合计为 100%，核对后留空。补齐后恢复约 99%，西仓在东仓缺员期间保持 80%。[固定序列](../../labs/prometheus-shipment-ratio-coverage/duty.test.yml)另验同人数跨集群错人及求值间短时漏登。使用合成端点，未验证生产派工、所有来源一起漏人或按订单去重。

## 证据与范围

- 5 分钟加权使用 promtool 3.16.0。保留 [2026-12-07 Debian 13 原始记录](https://github.com/mengxiangsama/middleware-component-lab/commit/c1584c9c6b189a539e4fbcfb720619017711a228)，2026-12-19 在 macOS 26.5 arm64 复跑，均为合成序列求值。
- 2 分钟覆盖检查使用 Prometheus 和 promtool 3.16.0。2026-12-19 同台 Mac 实测[规则与本地 HTTP 抓取](../../labs/prometheus-shipment-ratio-coverage/README.md)。漏采与冻结实验使用合成计数和固定名单。名单实验改变合成名单内容，并通过文件服务发现加入和移除抓取目标。均未接真实承运商、伸缩控制面、看板或通知。参考[官方记录规则实践](https://prometheus.io/docs/practices/rules/)和[维护记录](../maintenance-log.md)。

如果要查调用耗时和 250 毫秒达标率，看[发货调用 P95](shipment-latency-slo.md)。如果要查每天的对账任务有没有漏跑，看[发货对账结果时效](shipment-reconciliation-freshness.md)。订单服务少一台却没告警，看[订单服务监控](order-service-monitoring.md)。

<a id="worker-exit"></a>

## Gunicorn 换了发货进程，为什么在途还有一条？

单实例共用一个指标端点时，建议在[主进程退出钩子](../../labs/prometheus-python-multiprocess-workers/worker_hooks.py)中登记死亡 Worker，用 [livesum 和独立开始计数](../../labs/prometheus-python-multiprocess-workers/shipment_app.py)区分陈旧在途与中断请求。若是抓取目标本身消失，应查实例名单和覆盖。不要用汇总指标判断某笔订单能否重发。

2026-12-24 在 Gunicorn 27.0.1 和 prometheus-client 0.23.1 实测，替换进程接管后在途从错误的 1 变为 0，但两次开始只有一次成功、零次明确失败。此时 100% 仅描述已分类请求。另一次明确失败后，三次尝试仍有一次待核实。限本机 HTTP 和进程生命周期，未接实际发货。

[依赖与命令](../../labs/prometheus-python-multiprocess-workers/README.md#worker-exit) · [异常退出对照](../../labs/prometheus-python-multiprocess-workers/verify_restart.py) · [双进程基础验证](../../labs/prometheus-python-multiprocess-workers/verify.py)
