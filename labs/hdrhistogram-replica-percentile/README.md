# HdrHistogram：跨实例延迟 P95 要合并分布，不要平均 P95

## 解决什么问题，怎么使用

报价服务一个实例处理 1000 笔 10 ms 的请求，另一个只处理 10 笔 500 ms。平均两个实例的 P95 得 255 ms，既不代表整站请求，也掩盖少量慢请求的分布。把同一时间窗、同一单位的直方图合并，再求全量百分位。

发货要求 95% 的调用不超过 250 毫秒时，另看[阈值同桶、分仓重报和补报](#hdr-threshold)。

准备 JDK 21、curl、`sha256sum` 或 `shasum` 及 Maven Central 网络。在仓库根目录运行。

```sh
sh labs/hdrhistogram-replica-percentile/verify.sh
```

脚本临时下载 HdrHistogram 2.2.1；真实执行计数、压缩编码、解码、合并和百分位，退出清理 JAR。

## 在哪里接入

1. 每个实例按同一个观测窗口记录真实请求耗时，约定单位和分辨精度。测试用毫秒以及 3 位有效数字。实际估算带宽与精度前，应确定最高追踪值；监控同一 URL 或业务范围时不要混用不同指标。
2. 上报直方图而不是仅上报 P95 数字。可使用 `encodeIntoCompressedByteBuffer` 传输，聚合端用指定格式解码，并用同单位直方图的 `add` 合并；要避免同一实例、同一窗口重复加入。
3. 从合并的样本数、P95、P99.9 和慢请求计数一起判断。按请求的总体分布不是按实例公平平均；没有数据或缺实例时单独呈现采集覆盖，不把未报数据当作零延迟。

## 如何核对

| 指标 | 实际结果 |
| --- | --- |
| 两实例单独 P95 的平均值（错误对照） | 255 ms |
| 1010 条合并分布的 P95 | 10 ms |
| 合并后的 P99.9 和 500 ms 请求数 | 500 ms、10 条 |

这里只有合成耗时和 Java 编码缓冲，未跑真实流量、指标收集网络、Prometheus 或负载压测，不校正在压测中漏掉的采样。

[HdrHistogram 官方仓库](https://github.com/HdrHistogram/HdrHistogram) · [官方 2.2.1 Release](https://github.com/HdrHistogram/HdrHistogram/releases/tag/HdrHistogram-2.2.1) · [AbstractHistogram API](https://www.javadoc.io/doc/org.hdrhistogram/HdrHistogram/2.2.1/org/HdrHistogram/AbstractHistogram.html)

<a id="hdr-threshold"></a>
## 发货调用刚好卡在 250 毫秒，怎么判定是否达到 95%？

**解决什么业务问题？** 西仓有 93 次耗时 10 毫秒，另有 1 次正好 250 毫秒。东仓 5 次耗时 500 毫秒，剩下 1 次只比限时多 1 微秒。全队实际只有 94 次达标。若从合并后的直方图直接数到 250 毫秒，会多算东仓那一次。

**建议怎么使用？** 发货客户端在每次尝试结束时，用原始纳秒值判断是否达标，另存直方图看分布。每分钟收齐约定的进程后再判全队。若只要这一条达标率，保留原值比较所得的达标数和总数即可，省去直方图。已有 Prometheus 时，参见[在线抓取、共同阈值与名单核对](../../docs/scenarios/shipment-latency-slo.md)。

### 为什么不能从 P95 倒推达标数

[HdrHistogram 2.2.1 的范围计数](https://github.com/HdrHistogram/HdrHistogram/blob/HdrHistogram-2.2.1/src/main/java/org/HdrHistogram/AbstractHistogram.java)会把上限扩展至该等价范围的最高值。本例用微秒、3 位有效数字，250000 与 250001 都在 249984 至 250111 之间。把东仓那一次改为刚好达标，分布和 P95 不变，业务判断却要翻转。

| 东仓临界耗时 | 按桶数到 250000 微秒 | 合并 P95（微秒） | 原值计数与结论 |
| --- | --- | --- | --- |
| 250001 微秒 | 95 | 250111 | 94/100，`MISSED` |
| 250000 微秒 | 95 | 250111 | 95/100，`MET` |

### 怎样接入

1. 按发货渠道隔离采集和汇总。上游按完成时间分配 UTC 分钟编号，进程标识包含启动代次。用单调时钟测量持续时间，成功、失败和本地超时各记一次尝试，重试另算。保证同一尝试只回调一次，重复上报的去重粒度是整份报告。
2. 在 [ShipmentWindow.java](ShipmentWindow.java) 的 `Sampler.recordNanos` 中用原值比较 250000000 纳秒，同时向上取整到微秒写入直方图。采集与 `seal()` 共用锁。先等该分钟回调完成再封窗，封窗后禁止写入。负值或超过 60 秒会抛错并阻止这一份封窗。遇到超量程先统一扩大范围，再从可信明细重算，不能只删除慢请求。
3. 由独立的接单名单构造 `ShipmentWindow`。每个成员即使空闲也要封窗。重试复用同一份 `Batch`，由 [Verify.java](Verify.java) 压缩和解码。汇总端同步执行 `accept`，拒绝其他分钟和非成员。同一成员相同计数及相同压缩字节只加入一次。不同内容使整窗进入 `CONFLICT`，后续重传也不能消掉冲突。
4. 先读 `result().status()`。缺报为 `MISSING`，收齐且总量为零才是 `NO_TRAFFIC`。这两种和冲突都不展示数值，返回的零仅作占位。只有 `MET` 和 `MISSED` 可展示达标数、总数与 P95。失败笔数不超过总数整除 20 才满足 95%，这里的失败仅指超时长。别用取整后的百分比或 `bucketEstimate` 判定。
5. 缺报时补同一分钟的原批次。冲突时撤回旧结论，查清来源后用完整可信批次新建汇总器重放，无需重发业务请求。若外部结果已发布，需要能按窗口更正，或等约定的迟报期限再定稿。

### 复现与证据

准备 JDK 21、`sha256sum` 或 `shasum`。从仓库根目录执行。默认用 curl 从 Maven Central 下载并核对 `org.hdrhistogram:HdrHistogram:2.2.1`，也可用 `LAB_HDR_JAR` 指定同版本原始 JAR 的路径。临时副本与编译输出随脚本退出清理。

```sh
sh labs/hdrhistogram-replica-percentile/verify.sh --threshold
```

[脚本](verify.sh)先回归报价 P95（平均 255 毫秒、合并 10 毫秒），再运行 [VerifyThreshold.java](VerifyThreshold.java)。核对输出中的 `MISSING`、`MISSED, within=94, total=100`、`CONFLICT` 和 `MET, within=95, total=100`。两次 `bucketEstimate=95`。最后应见 `MET withdrawn` 和 `18/19 MISSED OK`，后一组有一次仅超出 1 纳秒。

2026-12-22 在 macOS 26.5 arm64、OpenJDK 21.0.5、HdrHistogram 2.2.1 实测。两个线程同时提交西仓，东仓迟报后重复提交，总数仍为 100。还验证了同桶计数冲突、重建后分布改变导致撤回、空窗、错代次、错分钟、非法耗时和封窗后写入。在线下载和本地 JAR 均通过。

同一 JVM 内用合成耗时和真实直方图完成压缩、合并与判定。只接收本例生成的可信对象。没有验证跨机传输、进程重启后持久去重、名单来源、逐笔完整性、外部看板撤回或生产发货。没有原值计数和明细时，历史分布不能还原这个临界答案。
