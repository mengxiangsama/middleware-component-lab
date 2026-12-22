# 发货调用的 P95 和 250 毫秒达标率怎么算？

**解决什么业务问题？** 在原 P95 示例中，西仓每分钟 1000 次调用，东仓仅 10 次。把两个仓的 P95 求平均，会把全队的 96 毫秒误报成 998 毫秒。滚动发布期间，两个版本又可能使用不同的延迟桶。全队的第 95 百分位耗时是多少？至少 95% 的调用能在 250 毫秒内结束吗？

**建议怎么使用？** 如果只关心 250 毫秒目标，直接数耗时不超过 0.25 秒的调用。即使其他分桶不同，也能用共同边界估算比例。想看 P95 曲线时，先统一所有边界再合并分布。无论哪种都保留分仓结果，避免低流量仓的慢请求被整体数据掩盖。

| 已具备的条件 | 方案与接入点 | 能回答什么 |
| --- | --- | --- |
| 接单进程会替换，另有可信名单，仍保留两个共同桶 | [按名单核对发货进程](#roster-handoff)，把接单分配与抓取发现分开 | 新旧进程交接期间暂停显示，名单和采集稳定后再判 250 毫秒达标率 |
| 两个固定发货进程，均有 0.25 秒和正无穷桶 | [核对两个桶和采集覆盖](../../labs/prometheus-shipment-p95-bucket-merge/README.md#threshold)。在调用结束时记录一次，Prometheus 核对每个实例再汇总 | 近一分钟内的达标比例。缺桶时留空，不能还原完整 P95 |
| 经典直方图所有边界、单位和范围相同，另有机制核实采集完整 | [按桶算 P95](../../labs/prometheus-shipment-p95-bucket-merge/rules.yml)。每条序列先取速率，按 `le` 汇总，再算分位 | 近五分钟全队和分仓 P95 的插值估计。边界不一致时暂停这张图或按版本分开 |
| 能在 JVM 内按固定名单汇总同一发货渠道的分钟批次 | [按原值统计达标数](#hdr-threshold)，需要 P95 时一并合并直方图 | 同一组分桶可对应不同达标数。缺报或冲突时停显，重试可复用同一批次，需自行保证名单与传输可靠 |
| 同机多个接收进程接力，报告需跨进程重投 | [PostgreSQL 保存原件，HdrHistogram 重建](#durable-inbox) | 区分提交前退出、已提交丢回执和同键异值，冲突停显。需独立名单和原始封窗内容 |

只有几个 P95 数字时，即使知道各仓单量也无法重建全队分布。若缺少共同的 250 毫秒桶，先补埋点，不能用相邻桶猜达标单数。需要逐单结算时，从有唯一尝试号的明细核账。

## 如何接入和判断

在承运商客户端从发起请求计时到结果返回或本地判定超时。成功、失败、超时都按尝试记录耗时，重试另算。向 Prometheus 暴露秒为单位的经典直方图 `shipment_duration_seconds`，目标标签、抓取和查询见[示例配置](../../labs/prometheus-shipment-p95-bucket-merge/verify_threshold.py)。

固定两台时查询[阈值规则](../../labs/prometheus-shipment-p95-bucket-merge/threshold.yml)的 `fleet:shipment_latency:complete1m`。为 0 或无值时先查采集。为 1 且总速率为 0 才显示无流量。有流量时将 `fleet:shipment_latency:within250ms_ratio1m` 与 0.95 比较，使用未四舍五入的值。临界结果需考虑抓取和速率外推误差。

[阈值抓取示例](../../labs/prometheus-shipment-p95-bucket-merge/verify_threshold.py)另用两仓流量相差十倍的数据。西仓 99/100，东仓 1/10，后者有一笔刚好 250 毫秒。全队约 90.91%，未达到目标。东仓丢失阈值桶时，若只保留完整的西仓，会误报 99%。补回桶后要等缺样离开窗口。重复桶、实例换名、重置和倒挂见[规则用例](../../labs/prometheus-shipment-p95-bucket-merge/threshold.test.yml)。

## 复现与证据

仓库根目录运行。准备 Prometheus 与 promtool 3.16.0、Python 3.9+。最后一条回归 JVM 分位合并，需要 JDK 21、curl、`sha256sum` 或 `shasum` 及 Maven Central 网络。发货临界值另见[分钟批次](#hdr-threshold)。

```sh
promtool test rules labs/prometheus-shipment-p95-bucket-merge/tests.yml
promtool test rules labs/prometheus-shipment-p95-bucket-merge/threshold.test.yml
python3 -B labs/prometheus-shipment-p95-bucket-merge/verify_threshold.py
sh labs/hdrhistogram-replica-percentile/verify.sh
```

- 经典桶 P95 的[原用例](../../labs/prometheus-shipment-p95-bucket-merge/tests.yml)在 2026-12-08 用 Debian 13、promtool 3.16.0 验证，2026-12-20 在 macOS 26.5 arm64 同版本复跑。全队约 96 毫秒，错误平均约 998 毫秒，东仓约 1900 毫秒。仅合成序列求值。
- 2026-12-20 同台 Mac 用 Prometheus 与 promtool 3.16.0、Python 3.13.7 验证[共同阈值与缺桶恢复](../../labs/prometheus-shipment-p95-bucket-merge/README.md#threshold)。真实 HTTP 抓取合成耗时，未接生产发货、动态扩缩容或看板。
- HdrHistogram 2.2.1 [合并代码](../../labs/hdrhistogram-replica-percentile/Verify.java)在 2026-12-05 用 Debian 13、OpenJDK 21 验证，2026-12-20 用同台 Mac、OpenJDK 25 复跑。1010 笔合成报价合并后 P95 为 10 毫秒，P99.9 为 500 毫秒。它是同类分布计算的参考，未联调发货服务或 Prometheus。

耗时达标不代表发货成功。[发货成功率](shipment-success-ratio.md)检查成功与失败分类。下单页希望超时就停止询价，查[承运商询价截止时间](carrier-quote-deadline.md)。[维护记录](../maintenance-log.md)

<a id="roster-handoff"></a>
## 两台发货进程都在线，换机后仍然达标吗？

**解决什么业务问题？** 东仓已经让新进程 c 接单，监控还在抓旧进程 b。总数没变，b 和西仓 a 都在响应，旧组合算出的达标率仍有 99.09%。它能说明 a 和 b 的表现，却不能证明 a 和 c 达标。

**建议怎么使用？** 若同一集群会换员，而且有独立确认谁在接单的名单，在[共同阈值规则](../../labs/prometheus-shipment-p95-bucket-merge/threshold.yml)中使用 `rotating:shipment_latency:*`。核对名单的新鲜度、仓和进程身份、采集窗口及共同桶。任何一项不完整就留空。确认始终只有固定 a、b 时，原 `fleet:*` 更简单。没有独立名单时，不能仅凭在线数证明完整。要看 P95 仍需统一全部桶。

- 名单来源与抓取发现分开配置。变更时按实际接单进程发布名单，修复发现配置后等旧样本离开一分钟窗口。不要回退到旧的固定组合，也不用重发业务请求。若新旧进程同时接单，名单应同时包含两者。
- [接入、命令与阶段结果](../../labs/prometheus-shipment-p95-bucket-merge/README.md#roster-handoff) · [回环抓取和发现切换](../../labs/prometheus-shipment-p95-bucket-merge/verify_handoff.py) · [同数错人及缺报断言](../../labs/prometheus-shipment-p95-bucket-merge/handoff.test.yml)。2026-12-20 在 macOS arm64、Prometheus 及 promtool 3.16.0、Python 3.13.7 验证。名单过期、同数错人和旧数据残留期间均暂停发布，稳定后 a 和 c 约 90.91%，低于 95%。抓取与文件发现为真实运行，名单和耗时来自合成输入，未接真实伸缩控制面。

<a id="hdr-threshold"></a>
## 发货 P95 超过 250 毫秒，仍可能刚好达标吗？

**解决什么业务问题？** 合并后的 P95 都是 250111 微秒，按桶数出来也都是 95 笔。只把一次调用从 250001 微秒改成 250000 微秒，真实达标数就从 94 变成 95。两次结论应当不同。

**建议怎么使用？** 在 JVM 内按分钟汇总时，采集端对每次发货尝试的原始耗时判断是否不超过 250 毫秒，直方图单独用于分位。若只关心固定阈值，用两个计数器就够了。要看在线趋势且已有共同边界时，优先用上面的 Prometheus 方案。不要将一次抓取的速率估计当成离线批次的逐笔核账。

- [采集、封窗与接收](../../labs/hdrhistogram-replica-percentile/ShipmentWindow.java)按固定名单核对同一分钟的报告。快仓重报只计一次，慢仓迟报前留空，全员上报零笔才显示无流量。负耗时或超过 60 秒会阻止本例封窗。
- 同一进程同窗报告的计数或压缩内容冲突时，停显并核查来源。用完整可信批次另建汇总器恢复。若已对外发布，接入方还要处理更正。没有原始计数或明细时，无法从分布恢复精确比例。
- [运行与结果表](../../labs/hdrhistogram-replica-percentile/README.md#hdr-threshold) · [断言](../../labs/hdrhistogram-replica-percentile/VerifyThreshold.java) · [脚本](../../labs/hdrhistogram-replica-percentile/verify.sh)。仓库根目录执行 `sh labs/hdrhistogram-replica-percentile/verify.sh --threshold`。先看到 `MISSING`，收齐后是 94/100 未达标，冲突后用校正批次重建为 95/100 达标。
- 2026-12-22 在 macOS 26.5 arm64、OpenJDK 21.0.5、HdrHistogram 2.2.1 实测合成耗时、并发重报和内存重建。未验证网络传输、跨机重启后去重、外部更正或与 Prometheus 联调。

<a id="durable-inbox"></a>
## 发货耗时报表写入后接收进程退出，换个进程重收会多算吗？

**先看重投的是什么。** 如果是同一份已封窗的耗时报告，建议在同一 PostgreSQL 主库按渠道、UTC 分钟、上报进程代次保存原件。接收者重启后可从库中重建结果。若是实际发货任务没收到确认，另查[发货任务接管](shipment-task-lease-recovery.md#worker-exit)，不能用耗时报告决定要不要再交运。

- 只需单 JVM 计算且能从完整原件重建，可用[内存汇总](#hdr-threshold)。线上趋势看[抓取与名单交接](#roster-handoff)。需要多个接收进程共同判重、保留异值证据时再引入数据库，代价是保存完整压缩内容和同键等待。
- 先由接单方用[两张表](../../labs/hdrhistogram-replica-percentile/inbox.sql)登记独立名单。采集端保留[原值计数及封窗字节](../../labs/hdrhistogram-replica-percentile/ShipmentWindow.java)。[接收端](../../labs/hdrhistogram-replica-percentile/ShipmentInbox.java)提交后才给回执，回执丢失时重投原件。已收成员不重复加总，缺员一直停显。原始达标数或压缩分布任一不同，提交冲突证据并撤回本窗判定。后到的原件不能解除冲突。
- 从仓库根执行 `sh labs/hdrhistogram-replica-percentile/verify.sh --inbox`。[依赖与结果](../../labs/hdrhistogram-replica-percentile/README.md#durable-inbox) · [多 JVM 断言](../../labs/hdrhistogram-replica-percentile/VerifyInbox.java) · [隔离启动](../../labs/hdrhistogram-replica-percentile/run_inbox.py)。提交前退出后补交成功，提交后退出再投仍为 94/100 未达标。另一渠道先达标，冲突提交后换进程读取为 `CONFLICT`。
- 2026-12-23 在 macOS arm64、JDK 21.0.5、HdrHistogram 2.2.1、pgJDBC 42.7.14、PostgreSQL 17.8 实测。同机多个 JVM 连接一个回环主库，使用合成耗时。未验证跨机重启、主库切换、外部看板撤回或逐笔发货对账。

<a id="mixed-histogram-threshold"></a>

## 滚动升级到原生直方图后，旧达标率为什么突然变好？

**推荐：迁移期间保留统一的两个 250 毫秒 SLO 计数器。** 按原始耗时判断边界，通过独立名单核对每个接单进程的两个速率，再用合计达标除以合计尝试。经典、原生直方图继续提供各自的分位视图。不要把两套直方图混加，也不能把只看经典桶的子集当全队。

2026-12-22 用 promtool 3.16.0 验证合成双发和原生独发：旧桶显示 99%，用完整计数是 100/110≈90.91%；缺一个进程达标计数或重复输出时留空，零流量另区分。[接入与运行](../../labs/prometheus-shipment-p95-bucket-merge/README.md#mixed-histogram-threshold) · [规则](../../labs/prometheus-shipment-p95-bucket-merge/mixed-threshold.yml) · [样本断言](../../labs/prometheus-shipment-p95-bucket-merge/mixed-threshold.test.yml)。只验 PromQL，未验实际生产滚动升级或采集协商。
