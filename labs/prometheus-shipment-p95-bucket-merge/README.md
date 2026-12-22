# Prometheus 车队 P95：先汇总经典直方图分桶，再算百分位

## 这个组件在项目中解决什么问题

发货大盘需要展示全体请求的 P95。西仓每分钟约 1000 次请求且很快，东仓每分钟只有 10 次但很慢；把两个仓的 P95 取平均，让两仓各占一半权重，并不能代表所有请求。需要同时保留车队总体指标和能够看见东仓异常的分仓指标。

## 怎么使用

1. 让各实例记录边界一致、单位都是秒的经典 histogram。查询时先对每条累积 bucket counter 用 `rate(...[5m])`，再按相同 `le` 汇总；[规则](rules.yml) 聚合全队仅保留 `le`，分仓则保留 `warehouse, le`，最后才调用 histogram_quantile。不要对分仓的 P95 二次求平均或当作可直接合并的样本。
2. 对照分仓指标和请求量，不以全队结果达标掩盖低流量仓异常。应用发布桶边界变化时，应部署明确的指标版本或先统一边界，不能混算；百分位还是由桶边界插值得到的估计，并非单次请求原值。
3. 取官方 Prometheus 3.16.0 的 promtool，从仓库根运行如下测试。

```sh
promtool test rules labs/prometheus-shipment-p95-bucket-merge/tests.yml
```

Debian 13 x86_64 / promtool 3.16.0 实测，使用合成累积计数。结果四舍五入为毫秒：全队约 96，东仓 1900，西仓 95；分仓 P95 的错误平均约 998。以 250ms 为示例阈值，前者不过线而错误平均过线；东仓问题仍由分仓看见。仅验证经典 histogram PromQL 与样本，不测 native histogram、重置混合或真实指标。

[Prometheus histogram_quantile](https://prometheus.io/docs/prometheus/latest/querying/functions/#histogram_quantile) · [官方规则测试](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/) · [Prometheus 3.16.0](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)

<a id="threshold"></a>

## 发布后分桶不同，发货仍能达到 95% 在 250 毫秒内结束吗？

**解决什么业务问题？** 西仓有 99/100 次调用达标，东仓只有 1/10。若东仓不再导出阈值桶，把它从计算中丢掉会让看板从约 90.91% 变成 99%。两个抓取端都可能一直返回 HTTP 200。

**建议怎么使用？** 如果两个版本仍导出共同的 `le="0.25"` 和 `le="+Inf"`，只用这两个累计桶计算目标比例。不要混合其余边界算全队 P95。若能统一全部边界，再用本页开头的五分钟规则看耗时分布。[场景与替代方案](../../docs/scenarios/shipment-latency-slo.md)

### 接入与查询

1. 在发货客户端每次尝试完成时，向经典直方图 `shipment_duration_seconds` 记录一次秒数，包含失败和超时。250 毫秒恰好计入达标桶，正无穷桶包含全部尝试。一次重试也是一次尝试。不要把同一请求在调用方和被调方各记一遍。
2. 示例只有一个环境、一个集群和两个固定目标。`job="shipment"` 的 `(warehouse, instance)` 分别为 `(west,a)` 和 `(east,b)`，均由抓取配置设置。每个进程从启动起每次导出一份标准经典直方图，无附加拆分标签或显式时间戳。固定名单有变动需同步修改规则与测试。经常换员时，改查[独立名单和动态结果](#roster-handoff)。
3. 在 Prometheus 的 `rule_files` 加入 [threshold.yml](threshold.yml)，保留同组顺序。建议每 5 秒抓取一次，规则每 10 秒求值。完整配置生成、两端指标和 HTTP 查询见 [verify_threshold.py](verify_threshold.py) 中的 `configure`、`exporter` 和 `exercise`。规则与开头的 `rules.yml` 可独立运行，后者只用于桶边界一致且采集已核实的独立数据集。
4. 先看规则求值与抓取服务是否正常，再按顺序查表。面板禁止把空值补零或沿用上一次结果。

| 查询 | 读法 |
| --- | --- |
| `fleet:shipment_latency:complete1m` | 缺失为未知，0 为当前窗口未通过检查，1 才继续 |
| `fleet:shipment_latency:attempts_per_second1m` | 通过检查后为 0 表示没有观察到调用增长，比例留空 |
| `fleet:shipment_latency:within250ms_ratio1m` | 有流量才有比例。0 表示观测到的请求全部超时限。用原值和 0.95 比较，显示百分比时再舍入 |
| `worker:shipment_latency:bucket_rate1m` | 排查缺失时按仓、实例、`le` 检查两条速率。不要单独用剩余实例判全队达标 |

规则对每个桶先求 `rate(...[1m])`，再用全队达标速率之和除以全队总速率之和。每台要求一分钟内有至少六次抓取、首尾各十秒都有样本，窗口内抓取均成功。两条桶序列需当前可见，样本数各自与本机抓取数一致。阈值桶的当前累计数和窗口速率都不得大于总桶对应值。名单外实例、重复目标序列、重复必需桶、负数、非有限值或可见重置会使检查失败。

修复导出后继续抓取，等缺样或重置离开窗口。计数器来自同一进程的累计观测，无需重发发货请求。滚动升级前先在新旧版本同时保留共同阈值，若要改目标，双写两条边界到窗口稳定后再切查询。此处只实测异构桶并存、丢桶与恢复。

### 复现和结果

准备 [Prometheus 3.16.0 发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 的 `prometheus` 和 `promtool`，将二者所在目录加入本次终端的 PATH。使用 Python 3.9+ 标准库，从仓库根目录运行。最后一步约两分钟，复用[回环服务与清理逻辑](../prometheus-rules/verify_coverage.py)，使用临时数据目录和系统分配的回环端口。

```sh
prometheus --version
promtool --version
promtool check rules labs/prometheus-shipment-p95-bucket-merge/threshold.yml
promtool test rules labs/prometheus-shipment-p95-bucket-merge/threshold.test.yml
python3 -B labs/prometheus-shipment-p95-bucket-merge/verify_threshold.py
```

**规则求值**　2026-12-20，macOS 26.5 arm64、promtool 3.16.0。[合成序列](threshold.test.yml)按 10 秒间隔输入。单独缺少东仓总桶的对照中，直接汇总会报 101%，只保留西仓会报 100%，正式比例留空。补齐后为 101/110，约 91.82%。另查冷启动、抓取失败、单桶及双桶重置、重复序列、换错实例、当前累计数或速率倒挂、NaN、无流量和全部超过时限。

**真实 HTTP 抓取**　2026-12-20，macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。每秒抓取和求值，保留完整一分钟查询窗口。西仓每次新增 99 笔 100 毫秒和 1 笔 500 毫秒，东仓新增 1 笔 250 毫秒和 9 笔 750 毫秒。西仓额外边界为 0.1、0.5 秒，东仓为 0.2、1 秒。下表为实测阶段，速率和比例四舍五入。

| 阶段 | 两台 up | 东仓阈值桶 | complete1m | 每秒次数 | 达标比例 |
| --- | --- | --- | --- | --- | --- |
| different-layouts | 1、1 | 有 | 1 | 约 110 | 约 90.91% |
| bucket-lost | 1、1 | 无 | 0 | 空 | 空 |
| warming | 1、1 | 已恢复 | 0 | 空 | 空 |
| recovered | 1、1 | 有 | 1 | 约 110 | 约 90.91% |

**边界**　计数为合成输入，未接真实承运商。共同边界避免在 250 毫秒处插值，但 `rate` 仍会外推，尤其窗口起点为零、采集时刻错开或请求稀少时会偏离逐笔结果。样本门槛不能证明连续采满一分钟。仍需可信导出端，无法识别两个桶同时冻结、重启后快速追平、每个历史时刻的桶关系或采集器整体停机。这组固定目标未验证动态副本、原生直方图、告警投递或按订单去重。

参考 [Prometheus 直方图目标比例](https://prometheus.io/docs/practices/histograms/) · [3.16.0 查询函数](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/functions.md) · [规则测试](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md)。

<a id="roster-handoff"></a>
## 发货换机后在线数量没变，为什么先停显 250 毫秒达标率？

**解决什么业务问题？** 西仓 a 每批有 99/100 次调用达标，东仓旧进程 b 为 10/10，替代它的 c 只有 1/10。若仍在采集 a、b，看板会显示 109/110，约 99.09%。真正接单的是 a、c，按同样流量应为 100/110，约 90.91%。两种组合都能抓到两台，达标结论相反。

**建议怎么使用？** [发货调用耗时](../../docs/scenarios/shipment-latency-slo.md#roster-handoff)需要随接单进程变更时，从独立来源获取应采名单，按仓和进程逐一核对。缺一台或多一台都暂停整组比例。固定 a、b 无换员可继续用[原方案](#threshold)，少维护一个来源。只有服务发现清单时，可报告已采样本的情况，不能从这同一份清单证明没有漏采。

### 接入名单和看板

1. 适用范围为单集群、单环境。沿用 `job="shipment"`、秒为单位的经典直方图和[共同桶](#threshold)。用发现配置给每个接单进程设置唯一的 `(warehouse, instance)`。换进程就换身份，不要复用端口名或固定工位名。若新旧进程并行接单，应同时列入名单和抓取目标。重试按一次新调用计。
2. 让能确认接单分配的控制面独立提供名单。用唯一的 `job="shipment-roster"` 目标一次暴露同一版数据。总数取自完整分配记录，不能从可能截断的响应重新计数。确认时间用控制面上次成功核实分配的 Unix 秒。仅重发缓存响应时保留原值。以下示例表示 c 已接替 b，时间仅为格式示意。

```text
shipment_latency_roster_size 2
shipment_latency_roster_confirmed_seconds 1797764400
shipment_latency_member{warehouse="west",worker="a"} 1
shipment_latency_member{warehouse="east",worker="c"} 1
```

3. 按 [configure 和 discover](verify_handoff.py) 配置两个抓取任务。名单用 `worker` 表示接单进程，保留名单端点自身的 `instance`。规则在核对时才将 `worker` 转为进程身份。加载整份 [threshold.yml](threshold.yml)，保留同组求值顺序。可按每 5 秒抓取、每 10 秒求值配置，使用抓取时间，确保各方时钟同步。示例将名单有效期设为 20 秒，上线前按真实确认与采集周期调整并复测。
4. 动态看板只用下表。不要用固定的 `fleet:*` 补空、填零或沿用上次结果。发布后先查名单、发现、抓取与规则求值，再判达标。指标口径为近一分钟内的尝试，无法从两个桶还原完整 P95。

| 查询 | 判断方法 |
| --- | --- |
| `roster:shipment_latency:size1m` | 无值时检查名单源是否唯一、总数是否稳定且为正、确认时间是否过期或在未来。这个值本身不证明所有成员都在线。 |
| `worker:shipment_latency:expected1m` | 每次名单抓取都存在且值恒为 1 的成员。对照 `worker:shipment_latency:within250ms_rate1m` 定位缺失身份。 |
| `rotating:shipment_latency:complete1m` | 只有 1 允许继续。0 或缺失表示无法判定，不能视为发货超时。 |
| `rotating:shipment_latency:attempts_per_second1m` | 通过核对后为 0 表示未观察到流量增长，比例留空。 |
| `rotating:shipment_latency:within250ms_ratio1m` | 有流量时按全队两个桶的速率之和相除，原值与 0.95 比较。 |

名单和每个进程的一分钟窗口都要求至少六次抓取，开头和结尾各十秒都要有样本，且已观察到的抓取全部成功。名单总数与成员集合要稳定，确认时间检查最新值。若声明 N 个进程，按仓和身份能对上的有效进程必须有 N 个。再数一分钟内出现过的原始名单成员序列、发货 `up` 序列和两种必需桶序列，分别须为 N、N、2N。这会挡住重复上报和刚退役的进程残留。代价是交接期有意留空，频繁变更可能让看板长期没有结果。

### 运行和核对

使用 [Prometheus 3.16.0 官方发行包](https://github.com/prometheus/prometheus/releases/tag/v3.16.0) 中的 `prometheus` 和 `promtool`、Python 3.9+ 标准库，在仓库根运行。最后两条各需约两到三分钟，使用回环随机端口和独立临时数据库。

```sh
promtool check rules labs/prometheus-shipment-p95-bucket-merge/threshold.yml
promtool test rules labs/prometheus-shipment-p95-bucket-merge/handoff.test.yml
promtool test rules labs/prometheus-shipment-p95-bucket-merge/threshold.test.yml
promtool test rules labs/prometheus-shipment-p95-bucket-merge/tests.yml
python3 -B -u labs/prometheus-shipment-p95-bucket-merge/verify_handoff.py
python3 -B -u labs/prometheus-shipment-p95-bucket-merge/verify_threshold.py
```

**真实抓取和文件发现**　2026-12-20，macOS 26.5 arm64、CPython 3.13.7、Prometheus 与 promtool 3.16.0。[回环示例](verify_handoff.py)每秒抓取、求值，查询窗口保持一分钟。名单线程独立确认分配。冻结确认仍提供 HTTP 200，恢复后再把东仓从 b 改为 c，最后原子替换 `file_sd` 目标文件。每阶段连续两次满足断言才前进。以下取一轮观测，时间为相对秒，比例已舍入。

| 阶段 | 秒 | 名单东仓 / 当前抓取 | 窗口内发货进程数 | 固定比例 | 动态完整标记 | 动态比例 |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| ready | 67 | b / b | 2 | 99.09% | 1 | 99.09% |
| roster-expired | 88 | b / b | 2 | 99.09% | 0 | 空 |
| confirmed | 91 | b / b | 2 | 99.09% | 1 | 99.09% |
| wrong-worker | 94 | c / b | 2 | 99.09% | 0 | 空 |
| old-samples | 104 | c / c | 3 | 空 | 0 | 空 |
| recovered | 161 | c / c | 2 | 空 | 1 | 90.91% |

修复名单确认或发现配置后等待窗口通过检查即可，无须重发发货请求。旧进程离开当前目标后，窗口里仍有 a、b、c 的样本。最后每秒约 110 次尝试，达标率约 90.91%，低于 95% 目标，应继续排查东仓。另跑[固定名单回归](verify_threshold.py)，丢失阈值桶时暂停，补回并等缺样离开窗口后恢复到约 90.91%。

**规则用例**　[十二组独立输入](handoff.test.yml)另验稳定整分钟仍采错人、三台同时接单、名单缺行、错误仓、未来时间、重复来源、旧目标残留和桶异常。三台共同接单为 110/120，约 91.67%。临时副本分别去掉身份匹配、放宽确认期限到 60 秒、只数当前在线目标或容忍名单中途漏行，四个反例都放出了约 99.09% 的错误结果。原固定名单和 P95 用例通过。

**未覆盖**　耗时和分配为合成数据，未接真实伸缩系统、发货服务、看板或告警。规则无法判断名单与服务发现共同遗漏同一进程、两桶同时冻结或监控自身停机。若需要逐笔准确结算，按尝试号另做明细核对。

参考 [文件服务发现示例](https://prometheus.io/docs/guides/file-sd/)、[同组规则求值顺序](https://prometheus.io/docs/prometheus/latest/configuration/recording_rules/)、[向量匹配](https://prometheus.io/docs/prometheus/latest/querying/operators/) 和 [3.16.0 文件发现实现](https://github.com/prometheus/prometheus/blob/v3.16.0/discovery/file/file.go)。

<a id="mixed-histogram-threshold"></a>

## 经典与原生直方图混跑时，怎样继续核对 250 毫秒达标率？

**解决什么问题？** 西仓同时暴露经典和原生直方图，100 次发货有 99 次达标；东仓已经只暴露原生直方图，10 次中仅 1 次达标。旧的共同经典桶查询仍会显示西仓的 99%，漏掉东仓。把经典和原生的总数直接相加又会重复计算双发进程。

**怎么用？** 在改造直方图之前，让每个发货进程对同一次已结束尝试额外更新两个普通 Counter：`shipment_attempt_total` 每次加 1，`shipment_within250_total` 只在原始耗时 ≤250 ms 时加 1。用秒或纳秒比较时要固定单位，不能对四舍五入后的展示值判定；初始化无流量也导出 0，不用直方图生造第二份计数。旧、新版本都保留相同的 SLO 计数契约。Prometheus 对每条序列先求 rate，再按独立在岗名单核对进程后聚合。直方图继续供各版本看分位，不把分位或桶插值当作精确达标计数。

- 将 [规则](mixed-threshold.yml) 加进 `rule_files`，另提供 `shipment_threshold_expected{warehouse,instance}=1`，每个实际接单进程只一条。本例要求每进程恰有一条两类计数的可计算速率且达标不超过总量；缺报或重复时合计留空。看板先看 `fleet:shipment_threshold:complete`，无值表示未知；完整而总速率为零才是无流量。比率来自 `fleet:shipment_threshold:within250_ratio2m`。
- 已有每实例共同经典桶时，可沿用[窗口覆盖规则](#threshold)。需要整队 P95 时等全队分布结构和采集覆盖一致；迁移期分组标明范围，不把两组 P95 求平均。真实上线还须接入名单时效、逐次抓取覆盖、路由交接及重复来源检查。本例过滤名单外输入，但不证明名单本身完整。
- 切换期保留单独的达标率查询，确认所有旧、新实例都出 Counter 后再移除旧桶规则。任一必需序列未齐时不能退回“只看在线部分”的高比例。对严格离线核账仍用原业务尝试记录，不用 rate 外推替代逐单计数。

```sh
promtool test rules labs/prometheus-shipment-p95-bucket-merge/mixed-threshold.test.yml
```

2026-12-22 OpenAI 云端 Linux x86_64，真实 promtool 3.16.0 的 PromQL 引擎用合成经典、原生和两个普通 Counter 验四组序列。经典桶显示约 99%，原生总率与经典总率比为 1.1，说明二者有重复覆盖；独立 Counter 算 100/110≈90.91%。东仓缺字段或重复上报先留空；全员零流量不出百分比。另验原经典阈值规则。未启真实 HTTP 抓取或验证采集协商、生产名单、远程写入与大规模表现。[PromQL rate](https://prometheus.io/docs/prometheus/latest/querying/functions/#rate) · [原生直方图抓取](https://prometheus.io/docs/specs/native_histograms/#scrape-configuration) · [上游 promtool 测试示例](https://github.com/prometheus/prometheus/blob/main/docs/configuration/unit_testing_rules.md)。
