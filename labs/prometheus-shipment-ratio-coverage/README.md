# Prometheus 发货成功率的采集完整性检查

**解决什么业务问题？** 东仓两个进程分别成功 98/98 和 1/2，按请求量算是 99%。如果第二个进程还在运行，却漏报失败计数，抓取成功也可能算出 100%。需要让值班人员看到「采集不全」，同时保留其他仓的正常结果。

**建议怎么使用？** 最新计数正常却怀疑窗口内出现过 NaN 或负数，先查[异常样本与恢复](#counter-values)。多个集群存在同名进程时先按[集群和仓分别核对](#cluster-ratio)。需要整仓读数时再查[跨集群汇总](#rollup)。名单和采集可能同时漏掉同仓某个进程时，查[独立在岗记录](#duty)。若名单可能过期或漏登，先看[核对窗口内的实例](#roster-window)。若失败序列一直有值却疑似停止计数，先看[按独立完成数核对](#counter-freeze)。有独立实例名单时，用 [rules.yml](rules.yml) 同时核对目标和业务分类，再展示成功率。只想纠正不同流量的实例等权平均，参阅[发货成功率方案比较](../../docs/scenarios/shipment-success-ratio.md)。

## 最小接入

- 以下配置仅用于单一环境、单一集群。独立配置源为每个预期实例提供唯一的 `shipment_expected_worker{warehouse="east",instance="a"} 1`。名单抓取要保留成员的 `instance`，示例在可信名单任务上使用 `honor_labels: true`。不能从当前可达的目标反推名单。
- 每个成员只有一条 `up{job="shipment",warehouse="east",instance="a"}`。在同一次抓取中，每次都暴露且只暴露以下两条标准浮点 Counter，无显式时间戳，无额外拆分维度。计数器从零开始，即使没有失败也要报零。仓和实例由抓取配置附加。

```text
# TYPE shipment_requests_total counter
shipment_requests_total{result="success"} 9
shipment_requests_total{result="error"} 1
```

- 在 Prometheus 的 `rule_files` 里加入本目录的 `rules.yml`，保留同组顺序。示例每分钟求值，抓取间隔建议短于一分钟，避免调度抖动使两分钟内样本不足。可运行的名单、抓取配置及查询见 [verify_live.py](verify_live.py) 的 `configure` 和 `exercise`。

## 按仓判断

| 顺序 | 查什么 | 判断依据 |
| --- | --- | --- |
| 1 | `warehouse_instance:shipping:scrapes2m` | 同一成员仅有一个抓取流，当前成功，最近两分钟至少抓到两次且没有失败。保留实际次数 |
| 2 | `warehouse_instance:shipping:paired2m` | 当前和窗口内都要有成功和失败，窗口恰有两条计数序列，每条样本数都和抓取次数相等，[逐序列核对数值](#counter-values)。只用此指标的存在性 |
| 3 | `warehouse:shipping:coverage` | 名单内合格数除以预期数。全不合格的仓保留零。无可信名单不能判定完整 |
| 4 | `warehouse:shipping:covered_success_ratio2m` | 逐序列先取速率，再按名单过滤、按仓汇总成功速率除以总速率。只在覆盖为 1 且有流量时展示 |

排障时对照 `warehouse:shipping:raw_success_ratio2m`。原始比例可能沿用窗口内的旧样本。检查失败序列是否仍在、窗口里少了几次，可以在本地 Prometheus 分别查以下表达式。

```promql
shipment_requests_total{job="shipment",warehouse="east",result="error"}
count_over_time(shipment_requests_total{job="shipment",warehouse="east"}[2m])
count_over_time(up{job="shipment",warehouse="east"}[2m])
```

修复导出后，先等缺报点离开左开右闭的两分钟窗口，再看下一次规则求值。冷启动两次完整抓取就可能有值。若 Prometheus 自身停采，`up` 和业务样本一起缺失，按次数比较无法发现所有空档。还要另查名单过期、实例被复用、错误归类、计数冻结和规则评估失败。该检查也无法证明每次发货都记对了。

## 复现和证据

从仓库根目录运行。把[官方 3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)中的 `promtool` 和 `prometheus` 放在本次命令的 PATH，另需 Python 3 标准库。脚本复用[回环服务与进程清理](../prometheus-rules/verify_coverage.py)，只绑定 127.0.0.1 随机端口，临时存储在退出后删除。

```sh
promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_live.py
```

[2026-12-07 旧版](https://github.com/mengxiangsama/middleware-component-lab/commit/d603811af0ebc5df18554e3904028e9bb50d2f90)只用合成序列验证整台漏采等情况。2026-12-19 在 macOS 26.5 arm64、promtool 和 Prometheus 3.16.0、Python 3.13.7 上分两步复验。

1. **规则求值**。旧规则通过原测试，但加入[分类缺失样本](rules.test.yml)后，第 3 分钟仍判东仓覆盖为 1、正式比例为 1。修正后 7 条规则校验通过。东仓从 99% 到覆盖 1/2、正式比例消失，第 6 分钟恢复 99%。另验整台掉线、退役实例、两条速率都能算但只收到 3/4 次失败样本、成功分类缺失、标签错误、重复序列、同一身份两个抓取地址、重置、全失败为 0 和无流量无比例。
2. **真实抓取**。脚本将临时副本的求值间隔调整为 1 秒，每秒抓取一个名单源和两个模拟业务端点，保留原两分钟窗口。通过 HTTP 查询，每阶段连续两次满足下表，两个实例的 `up` 都为 1，西仓正式比例始终为 0.8。

| 阶段 | 东仓失败计数 | 覆盖 | 原始比例 | 正式比例 |
| --- | --- | --- | --- | --- |
| `missing` | 未导出 | 0 | 1 | 无 |
| `warming` | 恢复，窗口内仍有缺口 | 0 | 已低于 1 | 无 |
| `recovered` | 抓取次数对齐 | 1 | 0.9 | 0.9 |
| `lost-again` | 再次漏报 | 0 | 仍有历史速率 | 无 |

本次从开始轮询算起，第 8、11、129、131 秒分别确认上述四个阶段。补报初期的原始比例为 0.948076，再次漏报时仍有 0.901441，两次正式查询都没有东仓样本。具体秒数和过渡值会随抓取时刻变化。

实测只涉及本地采集、规则和查询。没有部署看板、发送通知或自动修复业务数据。

[抓取目标与 up](https://prometheus.io/docs/concepts/jobs_instances/) · [窗口函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [向量匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [上游测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml)

<a id="counter-freeze"></a>

## 失败计数每次都报零，怎样区分真成功和计数冻结？

**解决什么业务问题？** 东仓每轮完成 10 次尝试，成功 9 次，失败 1 次。导出器仍返回失败序列，但读到的值卡在 0。两条序列的样本数都齐全，原来的覆盖率为 1，成功率也会是 1。西仓 10 次确实全部成功，不能因为没有失败就一起屏蔽。

**建议怎么使用？** 在发货调用完成处独立累计完成次数。每次导出时用同一份快照里的完成数，减去**实际对外输出**的成功和失败数。按实例核对每次抓取的差额，仓内所有预期实例都通过才显示两分钟成功率。若只有成功和失败两个数，无法据此识别冻结，保留原覆盖检查并核对业务流水。

### 指标和看板接入

1. 在尝试结束时记一次完成，结果只能归入成功或失败其中一类。完成数不能由这两类相加生成。进程重启要让三个计数同一时刻归零。并发写入时，用锁或不可变快照保证三者来自同一批次，避免在分类前后分别读数。
2. 在原抓取响应里增加一条无额外标签的普通浮点 Gauge `shipment_result_gap`，取值为累计完成次数减累计成功、再减累计失败。标签、名单和抓取契约沿用上文最小接入配置。[合成端点的 worker](verify_frozen.py)还输出 `shipment_completed_total` 供排查。以下是第一轮冻结样本。

```text
shipment_completed_total 10
shipment_requests_total{result="success"} 9
shipment_requests_total{result="error"} 0
# TYPE shipment_result_gap gauge
shipment_result_gap 1
```

3. 载入同一份 [rules.yml](rules.yml)，保留规则顺序。先部署新指标，再切换看板。`covered_success_ratio2m` 检查抓取、分类和数值，不能识别合法的零值冻结。新增检查沿用名单、抓取和分类覆盖，按实例要求窗口内只有一条差额序列，样本数与抓取次数相等，当前值、最小值、最大值和总和都为零。只看总和会让正负差额抵消，只看极值可能漏掉夹在正常样本里的 NaN。
4. 一起查以下三项。第一项是当前差额，第二项是通过检查的实例占比，第三项是可展示的成功率。覆盖不足显示「计数待核对」，缺名单显示「未知」。覆盖为 1 但无流量时仍无成功率。不要用旧比例填补新比例的空档。

```promql
shipment_result_gap{job="shipment",warehouse="east"}
warehouse:shipping:balanced_coverage2m{warehouse="east"}
warehouse:shipping:verified_success_ratio2m{warehouse="east"}
```

名单可信时还可以直接列出未通过的实例。下方查询在规则测试第 3 分钟仍列出东仓 `a`，尽管当前差额已是零。第 4 分钟返回空集。

```promql
(shipment_expected_worker{warehouse="east"} == 1) unless on (warehouse, instance) warehouse_instance:shipping:balanced2m
```

差额为正时先查漏计或输出冻结，为负时查重复分类或重置不同步。核对原始尝试记录后修复导出。即使当前差额归零，也要等异常样本离开左开右闭的两分钟窗口。补计的跳变可能让期间速率偏离真实比例。无需重发运单。

### 复现与边界

从仓库根执行下列命令，使用上文相同的二进制和 Python 环境。最后一条运行约两分半。

```sh
promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_frozen.py
```

2026-12-19 在 macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0 实测。

- **规则求值**。当时的 10 条规则通过检查。[合成序列](rules.test.yml)中，东仓两台有一台冻结，按采集检查的覆盖为 1、比例为 1，计数一致的实例占比降至 0.5，比例留空。另验多报与少报交替、漏采一次、NaN、重复差额序列、未部署差额、无请求、全失败和计数器重置。临时去掉极值检查时，正负差额抵消，第 6 分钟误出 0.9。单独去掉总和检查时，第 10 分钟带 NaN 也误出 0.9。
- **旧标签回看**。没有过期标记时，瞬时查询仍能选到窗口外的旧 `error`。注入改名为 `failure` 的合成样本后，仅核对流数和当前标签会在第 3 分钟误判覆盖为 1。现要求两种指定标签都在窗口内出现，覆盖为 0。此例只做了规则求值。
- **真实抓取**。沿用一秒抓取和求值、完整两分钟窗口。写入本地临时 TSDB，再通过 HTTP 查询，连续两次满足条件才记录。在两仓 `up` 都为 1 的四个核对点上，西仓的新比例均为 1。下表是一次运行的东仓结果，秒数和过渡比例随抓取时刻变化。

| 阶段 | 轮询秒数 | 当前差额 | 仅检查采集的比例 | 计数一致的实例占比 | 通过检查的成功率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `frozen` | 9 | 4 | 1.000000 | 0 | 无 |
| `catch-up` | 12 | 0 | 0.890649 | 0 | 无 |
| `recovered` | 131 | 0 | 0.900000 | 1 | 0.9 |
| `frozen-again` | 134 | 3 | 0.901515 | 0 | 无 |

差额只检查数量关系。共同冻结、失败被错分成成功、两次抓取之间已自行修正的短暂错误都可能漏过。进程重启后若计数已超过重启前的值，速率也可能失真。名单仍须独立可信。未接真实承运商、生产流水、通知或看板。

参考 [Gauge](https://prometheus.io/docs/concepts/metric_types/)、[瞬时回看与过期](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/basics.md#staleness)、[同组求值顺序](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md)和[规则测试](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md)。

<a id="roster-window"></a>

## 为什么已核平的仓在缩容时仍会突然满分？

**解决什么业务问题？** 旧查询先按当前名单过滤请求，名单外的失败不参加计算。名单漏掉一台，或失败进程刚从服务发现和名单一起移除，`verified_success_ratio2m` 都可能显示 100%。值班人员需要区分可信的全成功、名单待核和没有请求。

**建议怎么使用？** 在[完成数核对](#counter-freeze)之上增加名单校验。如果要避免看板在缩容时忽略窗口内的旧失败，可选这套规则。代价是正常缩容也可能暂时没有比例。若要求连续呈现历史订单结果，请按业务流水统计。[场景选型](../../docs/scenarios/shipment-success-ratio.md#roster-window)还比较只加权和只查漏采的做法。

### 名单端发布什么

保留原抓取配置和同组规则顺序。使用单个独立的 `job_name: roster` 目标，保留成员标签 `honor_labels: true`。每仓一次响应从同一份确认快照输出以下字段，不给样本附加自定义抓取时间戳。示例中的确认值是 Unix 秒，实际替换成源端最近一次核实成员的时间。

```text
shipment_roster_confirmed_timestamp_seconds{warehouse="east"} 1797660000
shipment_roster_declared_workers{warehouse="east"} 2
shipment_expected_worker{warehouse="east",instance="a"} 1
shipment_expected_worker{warehouse="east",instance="retry"} 1
```

此处的确认时间由名单源给出，抓取时刻由 Prometheus 记录。声明人数取自权威快照，不能对已经截断的输出行重新计数。读取旧缓存时保留原确认时间。示例允许确认时间落后求值时刻 0 到 90 秒。确认周期、时钟偏差、抓取与求值延迟都要算进预算。发货端仍需同时暴露成功、失败和独立计算的差额。

### 如何定位空值

按以下顺序查询 [rules.yml](rules.yml) 的记录指标。

| 顺序 | 信号 | 操作 |
| --- | --- | --- |
| 1 | `warehouse:shipping:roster_members` 缺失 | 核对名单目标唯一且在线、确认时间未过期也未超前、声明数与有效且不重名的成员数相同。检查字段和名单抓取的样本时间是否一致。其他任务写进同仓的名单行也会被拒绝。 |
| 2 | `warehouse_instance:shipping:unlisted2m` 有值 | 查看仓和实例。过去两分钟内的抓取、请求计数、完成差额或成员记录有一项出现过，却不在当前有效名单中。抓取失败的 `up=0` 也算出现。 |
| 3 | `warehouse:shipping:roster_ready2m` | 为 0 或缺失先查名单。为 1 再核对采集覆盖和完成数。该值不保证每个成员都在工作。 |
| 4 | `warehouse:shipping:audited_success_ratio2m` | 只有名单、采集、完成数核对通过才沿用原比例。检查都通过且没有流量时无值，全失败时为 0。不要用旧比例填空。 |

例如在本地 Prometheus 查询以下表达式，先定位名单外成员，再从抓取端和名单端比对。最后一行计算的是源端确认距今多久。

```promql
warehouse_instance:shipping:unlisted2m{warehouse="east"}
count_over_time(up{job="shipment",warehouse="east"}[2m])
shipment_expected_worker{job="roster",warehouse="east"}
time() - shipment_roster_confirmed_timestamp_seconds{job="roster",warehouse="east"}
```

发现配置和名单并发更新时，先按批准的变更核对身份。漏登后补回仍在完整上报的成员，无需清空历史。正常下线则等旧成员最后的样本离开左开右闭的两分钟窗口。名单过期时重新核实来源，不能只刷新时间。重复求值不会修改发货数据，也无法补齐从未上报的失败。

### 运行和结果核对

从仓库根目录运行，依赖沿用上文。最后一条启动真实 Prometheus、临时 TSDB 和本机合成端点，约需两分半。只将抓取和求值周期设为一秒，保留两分钟窗口和 90 秒确认期限。

```sh
promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/roster.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_roster.py
```

2026-12-19，macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0。

- [规则样本](roster.test.yml)核对 14 条规则所在的规则组。98/98 加 1/2 得 99%，名单遗漏时旧查询升到 100%，新查询无值。补回后恢复 99%。另验同数换人、名单源失败或重复、无流量与全失败、时间超前、恰好 90 秒和超过 90 秒。移除同次抓取时间检查的对照在第 2、3、4 分钟分别错误沿用了旧成员、旧人数、旧确认时间。
- [回环抓取](verify_roster.py)让东仓一台每次增加九次成功，另一台每次增加一次失败。两台独立调度，速率估算会略有波动。脚本通过 HTTP 查询，连续两次满足条件才记录。普通模式和加 `-O` 的 Python 优化模式均通过。下表选取一次普通模式运行，秒数用于复核先后顺序。

| 阶段 | 秒 | 旧查询 | 核对名单后 | 东仓观察 |
| --- | ---: | ---: | ---: | --- |
| `complete` | 9 | 0.903094 | 0.903094 | 两台均在名单 |
| `omitted` | 12 | 1 | 无 | 失败进程仍有上报，名单和声明人数一起减为一 |
| `restored` | 15 | 0.901091 | 0.901091 | 补登后恢复 |
| `expired` | 18 | 0.900822 | 无 | 名单端正常响应，确认时间已过去 180 秒 |
| `truncated` | 24 | 0.900550 | 无 | 声明三台，只列出两台 |
| `departed` | 38 | 1 | 无 | 服务发现文件移除失败进程，当前已无该实例的抓取和请求序列，窗口仍保留旧身份 |
| `drained` | 157 | 1 | 1 | 两分钟窗口内仅有全成功的实例 |

西仓各核对点均为 80%。另跑[漏报与补报](verify_live.py)及[冻结与补记](verify_frozen.py)，两条旧路径均在窗口恢复后显示 90%。单环境、单集群、身份不复用。若名单与发现共同漏掉从未采到的进程，或业务端和完成数一起冻结，仍可能漏判。这次单集群实验未验证真实控制面、跨集群合并、通知和订单去重。

参考 [PromQL 集合运算](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md)、[窗口和时间函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md)与[范围选择器](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/basics.md)。

<a id="cluster-ratio"></a>
## 发货进程跨集群重名，如何避免另一边替漏采的仓报满分？

**解决什么业务问题？** 同一个采集服务看到蓝、绿两个集群。名单只要求 `blue/east/a`，只有 `green/east/a` 上报且每次都成功。[原单集群规则](https://github.com/mengxiangsama/middleware-component-lab/blob/cf640d26b66612e015e05817ca20967dcd40948a/labs/prometheus-shipment-ratio-coverage/rules.yml)按仓和进程匹配。把它用于以上输入，即便检查了名单时效和完成数，也会给东仓报出 100%。

**建议怎么使用？** 一份独立名单服务覆盖所有集群时，在 [rules.yml](rules.yml) 里用集群、仓和实例三个标签核对身份，分别展示各集群的仓级比例。若完全没有集群维度，按[单集群名单方案](#roster-window)查询。仅需按流量加权时，先确认有其他采集完整性保障。参阅[场景选型](../../docs/scenarios/shipment-success-ratio.md#cluster-ratio)。

### 在抓取配置和看板接入

1. 给每个 `job_name: shipment` 目标配置来自可信发现源的 `cluster`、`warehouse`、`instance`。三个标签合起来唯一标识一个进程，窗口内不能复用身份。抓取所得的 `up`、两个结果 Counter 和差额 Gauge 必须使用相同的三元组。不要只给看板加集群变量。用上文[独立完成数](#counter-freeze)生成差额。每个实例仍要同时报告成功和失败，没有失败也报零。
2. 共享的 `job_name: roster` 只抓一个可信名单端点，设置 `honor_labels: true` 保留成员的实例标签。按集群和仓分别提供成员、声明人数和确认时间。以下是蓝集群东仓一人的示意，最后的占位符必须替换成源端核实时间的 Unix 秒值。绿集群使用自己的标签和确认时间。

```text
shipment_expected_worker{cluster="blue",warehouse="east",instance="a"} 1
shipment_roster_declared_workers{cluster="blue",warehouse="east"} 1
shipment_roster_confirmed_timestamp_seconds{cluster="blue",warehouse="east"} <确认秒值>
```

3. 在 `rule_files` 中加载完整规则组，保留顺序。先对每条序列算 `rate`，再按集群和仓分别汇总。抓取次数、分类、完成差额和名单外进程的检查都保留集群。只有名单源自身的 `up` 仍在全局核对，因为这里只有一个共享端点。确认时间允许的年龄为 0 到 90 秒。
4. 看板查询 `cluster_warehouse:shipping:success_ratio2m{cluster="blue",warehouse="east"}`，按集群和仓分图例。取值范围为 0 到 1。缺数据不补零也不连线。若要区分无流量和未知，先确认下表全部检查通过，再查该集群仓内总速率是否为零。

| 观察 | 处理 |
| --- | --- |
| `warehouse:shipping:missing_cluster2m{warehouse="east"} == 1` | 在同仓最近两分钟出现过未标集群的目标、请求、差额、成员、人数或确认时间。无法归属，所有集群的东仓都停显。核对源标签并等旧样本离开，西仓独立计算。 |
| `warehouse:shipping:coverage{cluster="blue",warehouse="east"} == 0`，绿侧出现 `warehouse_instance:shipping:unlisted2m` | 核对抓取与成员的完整三元组，不能借用另一个集群的同名样本。 |
| `warehouse:shipping:roster_ready2m` 或 `warehouse:shipping:balanced_coverage2m` 不为 1 或缺失 | 分集群、仓确认名单时间、人数和分类差额。只在确认源和数据齐全后恢复。计数器重置由每条序列的速率函数处理。业务重试另算一次，修看板不能重发请求。 |

**升级注意。** 原来的十四条规则仍用原指标名。输入带 `cluster` 时，输出会多出这一维，旧看板若仅按仓筛选，可能返回多条。核对告警及图例，不要将比例再相加或取平均。没有集群标签的旧部署仍可查 `warehouse:shipping:audited_success_ratio2m`。它不会阻止同仓混入无集群标签的其他进程，所以多集群选上面的严格查询。切换时先补全标签，保留空档直到旧样本离开窗口。

### 复现及判断

在仓库根运行，需要 Python 3.10+ 标准库和官方 [Prometheus 与 promtool 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)，将两个可执行文件置于当前进程的 PATH。最后一条运行约两分半。脚本启动临时 TSDB、回环名单和业务端点，通过文件发现添加或移除目标。抓取及求值为一秒，保留两分钟窗口和 90 秒期限。默认规则文件仍每分钟求值。

```sh
promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml
promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml labs/prometheus-shipment-ratio-coverage/roster.test.yml labs/prometheus-shipment-ratio-coverage/cluster.test.yml labs/prometheus-shipment-success-recording/rules.test.yml
python3 -B labs/prometheus-shipment-ratio-coverage/verify_clusters.py
```

**2026-12-20 实测**　macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。旧版 14 条规则用同一错配输入单独求值并回环抓取，两次连续 HTTP 查询都得到东仓 1。新版 16 条规则检查通过。[固定序列](cluster.test.yml)另验蓝侧 297 次成功、3 次失败，结果 99%，绿侧 100%。补齐标签前、单侧确认过期、完成差额异常、不带集群的旧部署各有断言。

[回环抓取与查询](verify_clusters.py)要求连续两次读到预期结果。下表是一次运行从轮询开始计算的时间，用来比对先后顺序。实际时间受调度影响。西仓在各观察点均为 80%。

| 阶段 | 秒 | 蓝集群东仓 | 绿集群东仓 | 业务条件 |
| --- | ---: | ---: | ---: | --- |
| `mismatch` | 9 | 无 | 无 | 蓝有名单无抓取，绿有抓取无名单 |
| `separate` | 18 | 0% | 100% | 两侧名单和目标齐全，分别全失败和全成功 |
| `expired` | 20 | 无 | 100% | 只有蓝侧确认时间过期 |
| `restored` | 22 | 0% | 100% | 蓝侧重新确认 |
| `ambiguous` | 30 | 无 | 无 | 增加一个无集群标签的东仓目标，普通名单查询仍分别给出 0% 和 100% |
| `retired` | 36 | 无 | 无 | 未标目标的当前抓取已消失，窗口中仍有样本 |
| `clear` | 154 | 0% | 100% | 旧样本移出窗口 |

复跑 [分类漏报](verify_live.py)、[计数冻结](verify_frozen.py)和[名单缩容](verify_roster.py)。前两项分别在第 129、131 秒恢复到 90%，第三项在第 152 秒确认离场样本已清空。以上均为真实 Prometheus 抓取合成 HTTP 端点。依赖正确的仓库标签、可信集群归属和唯一的名单源。这次分集群实验未验证生产服务发现、多个独立名单源、跨集群总比例、所有来源同时漏登、实际看板或最终订单去重。

[PromQL 匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [标签和范围选择](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/basics.md) · [抓取配置](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/configuration.md) · [规则测试示例](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md)

<a id="rollup"></a>

## 两个集群共用一个仓，怎样算仓的总成功率？

**解决什么业务问题？** 蓝侧 98 次全成功，绿侧 2 次中成功 1 次。平均两个百分比会显示 75%，漏掉绿侧会显示 100%，按尝试量合计应该是 99%。还要分清绿侧确实空闲，还是它的目标和进程名单一起漏了。

**建议怎么使用？** 先满足[分集群采集条件](#cluster-ratio)。只有另一份独立的路由配置能确认每个仓应该由哪些集群承接时，才启用以下合计。否则保留分集群读数，向业务流水求证全仓结果。这里使用一台 Prometheus、一份共享进程名单和一个独立的范围端点。集群标签代表同一业务环境内不重叠的尝试来源。

### 接入和排查

1. 在路由配置的发布端按仓导出下列 Gauge。示例的 `<unix_seconds>` 换成上游最后一次核实路由的 Unix 秒。声明数量来自批准的配置，不用本次成功导出的行数代替。成员、数量和时间由同一快照生成，不写样本时间戳，也不在每次被抓取时给旧配置续期。

```text
shipment_required_cluster{warehouse="east",cluster="blue"} 1
shipment_required_cluster{warehouse="east",cluster="green"} 1
shipment_scope_clusters{warehouse="east"} 2
shipment_scope_confirmed_timestamp_seconds{warehouse="east"} <unix_seconds>
```

2. 在 `roster` 和 `shipment` 之外增加一个 `job_name: scope`，只配一个目标。下例地址替换为实际测试端点。[完整脚本](verify_rollup.py)在回环地址自动分配端口。保持 [rules.yml](rules.yml) 同组顺序，加入 `rule_files`。逻辑确认时间距求值时间必须在 0 到 90 秒内，抓取及更新周期需留出抖动余量。

```yaml
# 追加到 scrape_configs 下
- job_name: scope
  scrape_interval: 15s
  static_configs:
    - targets: ["127.0.0.1:9710"]
```

3. 在查询界面按顺序检查。合计对名单内每条计数先求两分钟 `rate`，再按仓和结果相加，成功速率除以全部尝试速率。先求速率能按各自进程处理重置。不要对同一请求的多份监控副本重复计数。

| 查询 | 怎么读 |
| --- | --- |
| `warehouse:shipping:scope_size{warehouse="east"}` | 应为 2。缺失时检查 `up{job="scope"}`、确认时间、成员重名和数量。本次抓取必须同时收到三类指标。 |
| `warehouse:shipping:rollup_ready2m{warehouse="east"}` | 1 表示必需集群都有可信名单，采集、分类和完成数均通过，同时没有额外集群或漏标。0 或无样本都应停显。按集群查 `roster_ready2m`、`coverage`、`balanced_coverage2m`，再对照路由。 |
| `warehouse:shipping:rollup_rate2m{warehouse="east"}` | 按 `result` 返回两类速率。仅在就绪、两项都有值且都为零时标「暂无请求」。任一项异常或缺失都要排查。 |
| `warehouse:shipping:rollup_success_ratio2m{warehouse="east"}` | 看板按百分比显示。合计分母为正且有限才输出。全失败为 0，全空闲无值。不要沿用上一次成功结果。 |

**恢复**　对照已批准路由核实名单和服务发现，修复缺员、错误标签或旧快照。即使范围外集群只留下名单时间，也要等其最后一条记录移出窗口。恢复后再查就绪状态和速率。重复求值不会触发发货。并发重试按实际尝试次数统计，单笔超时、撤销或补偿查承运商流水。

### 复现与证据

在仓库根准备 Python 3.10+ 和 PATH 中的 Prometheus、promtool 3.16.0。最后一条命令约三分钟，创建临时 TSDB，退出时回收。为尽快观察切换，脚本每秒抓取和求值，两分钟窗口及 90 秒期限不变。

```sh
lab=labs/prometheus-shipment-ratio-coverage
promtool check rules "$lab/rules.yml"
promtool test rules "$lab/rollup.test.yml" "$lab/cluster.test.yml" "$lab/roster.test.yml" "$lab/rules.test.yml" labs/prometheus-shipment-success-recording/rules.test.yml
python3 -B "$lab/verify_rollup.py"
```

**2026-12-21，macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。** [固定序列](rollup.test.yml)断言 99%、全空闲无比例、全失败为 0，随后连续 11 次因完成差额、旧名单、额外目标、沿用上次抓取的成员、重复成员、未来时间或漏标而停显。第 16 分钟恢复。第 17 分钟额外集群只有一条名单时间，第 19 分钟才恢复。

[实抓](verify_rollup.py)使用合成 HTTP 计数、名单和范围，连续两次查询符合条件才进入下一步。每行三元组依次为范围数量、是否就绪、成功率，`None` 表示无样本。不同目标的抓取时间有偏移，窗口未满时东仓允许与 99% 相差小于 0.2 个百分点。

| 观察点 | 预期结果 |
| --- | --- |
| `normal` | 东仓蓝、绿分别为 100%、50%，合计约 99%。西仓绿侧空闲，仍能汇总为 80%。全空闲仓 `quiet` 就绪但无比例。 |
| `lost` 仓 | 绿侧从未出现在目标和名单里。蓝侧真实读数为 100%，全仓返回 `(2, 0, None)`。 |
| `wrong`、`extra`、`partial`、`expired` | 同数换错集群、范围缩小但绿侧仍在、少传一项或确认过期，东仓停显，西仓保持 80%。 |
| `offline` | 范围源返回 503，所有仓的合计和就绪状态都消失，分集群比例仍可查询。恢复后重现正常值。 |
| `orphan`、`retired`、`normal` | 范围外的红集群只报东仓名单时间，合计消失。撤掉后当前时间样本已无，窗口内仍有记录，继续留空。旧样本离场后自动恢复。 |

本次最后三个观察点的实际输出如下。

```text
orphan east=(2.0, 0.0, None) west=(2.0, 1.0, 0.8) quiet=(2.0, 1.0, None) lost=(2.0, 0.0, None)
retired east=(2.0, 0.0, None) west=(2.0, 1.0, 0.8) quiet=(2.0, 1.0, None) lost=(2.0, 0.0, None)
normal east=(2.0, 1.0, 0.989999835294173) west=(2.0, 1.0, 0.7999999999999999) quiet=(2.0, 1.0, None) lost=(2.0, 0.0, None)
```

仍依赖独立范围准确、进程身份稳定、正常规则求值和各来源正确分类。若范围、名单与发现一起漏掉同一集群，或少掉的是集群内从未留下痕迹的进程，不能识别。这里没有验证独立 Prometheus 之间的联邦汇总、真实路由服务或按订单去重。

[速率函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [集合匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [同组求值](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md) · [官方速率测试](https://github.com/prometheus/prometheus/blob/v3.16.0/promql/promqltest/testdata/functions.test) · [抓取配置示例](https://github.com/prometheus/prometheus/blob/v3.16.0/documentation/examples/prometheus.yml)

<a id="counter-values"></a>

## 发货失败计数短暂报错，最新值正常，为什么还要等？

**解决什么业务问题？** 一个发货实例每次都能抓到成功和失败两条序列。某次失败值为普通 `NaN`，前后都是 0。抓取成功、样本个数和最新值都符合预期，直接取速率仍可能报 100%。计数不可用期间，值班人员需要知道受影响的是哪一侧、能否合计以及何时恢复。

**建议怎么使用？** 在[覆盖规则](rules.yml)的 `warehouse_instance:shipping:paired2m` 里逐条验证成功和失败分类。任何一条不合格，整个实例都不能算完整。保留原始比例用于排查。不要丢掉这一条后用其余实例计算正式比例，也不要补零或沿用上一次的值。

### 接入与定位

保留本页的独立名单、标准浮点计数和完整规则组，查询名不变，无需新增导出指标。单仓查 `warehouse:shipping:covered_success_ratio2m`，有完成差额和名单确认的可用更严格的结果。共用采集器时另按[集群](#cluster-ratio)保留身份，整仓按[独立路由范围](#rollup)核对。

- 对窗口内每条序列要求样本数与正常抓取次数相等。再按原标签匹配两个条件，保留 `result`，避免有效的成功序列替失败序列通过。
- 最小值必须非负。求和单独使用会被正数抵消负值。总和还须小于 `+Inf`，用来排除正无穷和被最小值忽略的普通 NaN。这里用比较运算过滤序列，不能加 `bool` 再数序列。总和只验证数值，不能作为请求量。极大计数累加溢出时也会保守留空。
- 诊断时在 Prometheus 查询页按发生时点运行下式。返回异常序列及其窗口**样本个数**，用标签定位集群、仓、实例与分类。没有返回也要另外查缺失序列、`up`、名单和规则求值。过期标记与导出器主动写入的普通 NaN 要分开查。

```promql
count_over_time(shipment_requests_total{job="shipment",warehouse="east"}[2m])
unless (
  (min_over_time(shipment_requests_total{job="shipment",warehouse="east"}[2m]) >= 0)
  and (sum_over_time(shipment_requests_total{job="shipment",warehouse="east"}[2m]) < +Inf)
)
```

修复导出后检查最近两分钟的每次采集。范围是左开右闭，最后一个坏点离开且其他条件通过后，在规则求值时自动恢复。同一故障重复求值不改运单。多次坏点以最后一个为准。非负计数下降仍由各自的 `rate` 处理，误写成较小正数和真实重启仅靠读数无法区分。若失败数量看似合法但不增长，另查[独立完成差额](#counter-freeze)。

### 命令与证据

在仓库根运行，需 Python 3.10+ 标准库及当前命令 PATH 中的 [Prometheus 和 promtool 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)。最后一条约两分多钟。脚本复用[集群与名单配置](verify_rollup.py)，仅使用回环随机端口和临时 TSDB。实抓将抓取与求值间隔缩短至 1 秒，保留完整两分钟窗口。

```sh
lab=labs/prometheus-shipment-ratio-coverage
promtool check rules "$lab/rules.yml"
promtool test rules "$lab/counter-values.test.yml"
python3 -B "$lab/verify_counter_values.py"
```

2026-12-21，macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0。20 条规则检查通过。

**固定序列求值**　[输入和断言](counter-values.test.yml)每 30 秒一个样本，每分钟求值一次。第 90 秒失败值为 NaN，第 2 分钟诊断查到蓝侧实例 a 的失败序列共 4 个样本。旧规则下覆盖率和正式比例均为 1。更新后原始值仍为 1，覆盖率为 0，分组与整仓正式比例均缺失。第 3 分钟仍未就绪，第 4 分钟恢复。去掉最小值检查会在第 5 分钟放过夹在正数间的 −1，去掉总和检查会放过 NaN 和正无穷。第 7 分钟的正无穷恰在第 9 分钟离开窗口。第 10 分钟能拦截负无穷，第 12 分钟的窗口内含正常重启归零，允许显示 100%。

**真实采集**　[HTTP 脚本](verify_counter_values.py)只改写蓝侧一次失败分类的导出文本，完成差额仍为 0。用相同脚本加载[旧规则](https://github.com/mengxiangsama/middleware-component-lab/blob/f2ddebc52a5168d0704a5afbe9b62150164798ba/labs/prometheus-shipment-ratio-coverage/rules.yml)时，观察到窗口总和为 NaN、38 次抓取均成功，蓝侧仍报 100%，东仓合计约 99%，未通过停显断言。更新后每阶段要求连续两次查询符合预期。

| 阶段 | 蓝侧最新失败计数 / 窗口总和 | 蓝侧原始比例 / 覆盖率 / 正式比例 | 东仓就绪 / 合计 | 绿侧 / 西仓合计 |
| --- | --- | --- | --- | --- |
| `initial` | 0 / 0 | 100% / 1 / 100% | 1 / 约 99% | 50% / 80% |
| `inside` | 0 / NaN | 100% / 0 / 无值 | 0 / 无值 | 50% / 80% |
| `recovered` | 0 / 0 | 100% / 1 / 100% | 1 / 约 99% | 50% / 80% |

回环端点提供合成尝试数。没有接承运商、实际发货流水或生产看板。该检查无法证明两个计数都在增长、分类正确或已按运单去重。

[窗口函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [集合与比较](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [速率实现](https://github.com/prometheus/prometheus/blob/v3.16.0/promql/functions.go) · [上游样例](https://github.com/prometheus/prometheus/blob/v3.16.0/promql/promqltest/testdata/functions.test) · [规则测试](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md) · [范围边界](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/basics.md) · [返回业务场景](../../docs/scenarios/shipment-success-ratio.md#counter-values)

<a id="duty"></a>

## 同一仓漏了一名发货进程，集群数没少，为什么整仓报 100%？

**解决什么业务问题？** 蓝集群仍在发货。进程 a 每批 98 次都成功，进程 b 每批两次只成功一次。若服务发现和监控名单都漏了 b，路由范围仍然正确，已有的整仓查询只看见 a。需要发现缺员，避免把残缺的满分当作全仓结果。

**建议怎么使用？** 如果已有独立的派工记录能确认哪些进程实际接单，给[整仓合计](#rollup)逐个核对接单进程。先确认派工源是否独立、进程标识是否稳定、更新周期能否满足时限。若只能复制监控名单，就保留原查询作已知范围的趋势，另查发货流水。不要把缺失的进程当成空闲。

### 从派工端接入看板

1. 沿用 `shipment`、`roster`、`scope` 和同一组 [rules.yml](rules.yml)。另从接单分配端导出三种 Gauge。每仓的声明的进程数覆盖全部集群，来自核准的派工批次。行、数量和确认时间取自同一快照。下例把 `<unix_seconds>` 换成上游最后核准的 Unix 秒。不要以成功导出的行数反推人数，也不要在抓取时给旧快照续期。

```text
shipment_duty_worker{warehouse="east",cluster="blue",worker_id="a"} 1
shipment_duty_worker{warehouse="east",cluster="blue",worker_id="b"} 1
shipment_duty_workers{warehouse="east"} 2
shipment_duty_confirmed_timestamp_seconds{warehouse="east"} <unix_seconds>
```

2. 在 `scrape_configs` 追加唯一的在岗源，替换测试地址。保留抓取目标自己的 `instance`，用 `worker_id` 表示接单进程，值与名单的业务 `instance` 对齐。规则先去掉导出端标签，再按集群、仓、进程三项双向比较。只核对总数或进程号会漏掉跨集群错配。

```yaml
- job_name: duty
  scrape_interval: 15s
  honor_timestamps: false
  static_configs:
    - targets: ["127.0.0.1:9711"]
```

3. 下面这些查询分别回答证据是否可用、差在哪、何时能展示。原整仓查询保留，严格看板只展示最后一项。不要用原查询或上次成功值补空档。

| 查询 | 诊断和处理 |
| --- | --- |
| `warehouse:shipping:duty_size{warehouse="east"}` | 本例应为 2。缺失先查 `up{job="duty"}`。要求单源成功、确认距求值 0 到 90 秒、各字段来自同一次抓取、有效且唯一的身份数等于原始行数和声明数。 |
| `warehouse_instance:shipping:duty_mismatch{warehouse="east"}` | 当前两边不一致的身份。查 `warehouse_instance:shipping:on_duty` 与 `shipment_expected_worker{job="roster"}` 判断哪边多报。先核派工，再修正名单与发现配置。 |
| `warehouse_instance:shipping:duty_unlisted2m{warehouse="east"}` | 最近两分钟在派工端出现、当前名单里没有的进程。只在两次求值之间出现过一次也能发现，前提是被抓到过。 |
| `warehouse:shipping:duty_ready2m{warehouse="east"}` | 必须为 1。原合计也要就绪。已经观测到身份错配时，补齐后还要等最后一条错配记录离开两分钟窗口。可查 `present_over_time(warehouse_instance:shipping:duty_mismatch{warehouse="east"}[2m])`。 |
| `warehouse:shipping:duty_success_ratio2m{warehouse="east"}` | 只筛选按尝试量加权的原合计。全部失败显示 0%，就绪且零尝试没有比例。未就绪时标为待核。 |

单仓缺员只影响该仓。共享源失联时所有仓都待核，恢复后重新检查。若在岗源给了没有仓标识的字段，无法定位范围，所有仓等这些样本移出窗口。修复监控无需重发运单或重置业务计数器。

### 运行和核对

将[官方 3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)中的 `prometheus`、`promtool` 放到当前命令的 PATH，另需 Python 3 标准库。从仓库根运行。脚本只绑定回环随机端口，临时数据目录随测试退出清理。完整恢复过程需两分多钟。

```sh
lab=labs/prometheus-shipment-ratio-coverage
promtool check rules "$lab/rules.yml"
promtool test rules "$lab"/*.test.yml
python3 -B "$lab/verify_duty.py"
```

2026-12-22，macOS 26.5 arm64、Prometheus 和 promtool 3.16.0、Python 3.13.7。26 条规则通过语法检查，本目录 6 个测试文件通过。[固定序列](duty.test.yml)验证蓝、绿两个集群在岗人数不变但互换进程时有四个身份差异，合计停显。仅在第 90 秒抓到一次的未登记进程，能挡住第 2 和第 3 分钟的 100%，第 4 分钟恢复。另验重复身份、漏字段、过期或未来确认时间、额外来源、缺仓、零流量和全部失败。

[真实抓取脚本](verify_duty.py)启动本机 Prometheus，临时副本改成每秒抓取和求值，保留两分钟窗口。每阶段连续两次核对查询，并检查目标和规则状态。下表为一次运行，时刻与过渡比率随抓取相位变化。

| 阶段 | 东仓原合计 | 在岗核对后东仓 | 在岗核对后西仓 |
| --- | --- | --- | --- |
| `missing` 8.1 秒，b 两处都缺 | 100% | 留空 | 80% |
| `warming` 13.1 秒，b 已补齐 | 约 99.61% | 等错配移出 | 80% |
| `recovered` 129.2 秒 | 约 99.01% | 约 99.01% | 80% |
| `offline` 132.2 秒，在岗源返回 503 | 99% | 留空 | 留空 |
| `restored` 135.2 秒 | 99% | 99% | 80% |

静默仓在源正常时就绪但始终没有比例。脚本用合成派工、路由和进程端点，只有在发现文件加入 b 后才开始抓它。两分钟等待针对已观测到的身份差异，冷启动、监控停采或从未留下任何信号的进程不能据此证明完整。未接生产派工、真实发货流水或看板。各来源共同遗漏、标识复用、同一尝试被重复计数和订单最终妥投率都需另查。

[记录规则执行顺序](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/recording_rules.md) · [抓取标签](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/configuration.md) · [向量匹配](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/operators.md) · [时间窗口](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/basics.md) · [规则测试](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md) · [选型与场景](../../docs/scenarios/shipment-success-ratio.md#duty)
