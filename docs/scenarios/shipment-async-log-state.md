# 发货异步日志正文是待发货，结构化字段为什么成了已发货？

**解决什么问题？** 同一个订单日志同时出现 PENDING 和 SHIPPED。查单按结构化状态筛选时会把排队后才改的值误认为记录当时的状态。

**建议怎么使用？** 如果发货服务已用 SLF4J + Logback，保持原异步输出，调用日志前从已确认结果拿不可变状态，给正文及键值字段共用。不要把可变订单对象或可变字符串直接放到 `addKeyValue`。需要账务级审计或可靠下游消息，另用[同事务 Outbox](shipment-outbox-event.md)，不把运行日志当交运凭证。

若原文件逐行正确，重投后计数却翻倍，先看[按事件核对](#replay)。

| 方案 | 何时选 | 证据 |
| --- | --- | --- |
| 异步日志 + 调用点取不可变字段 | 保持后台写日志，不让后续修改污染旧事件 | [依赖、命令与输出](../../labs/logback-async-key-values/README.md) · [实测代码](../../labs/logback-async-key-values/Verify.java) |
| 同步写日志 | 确认能承受调用线程等待输出，不需要解决业务对象本身的并发读取 | 本轮未实测同步落盘，不建议仅靠切同步修数据归属 |
| 恢复 MDC 外层字段 | 订单编号真的被内层覆盖后删除时，属于编号上下文而不是业务状态快照 | [MDC 嵌套恢复实测](../../labs/logback-shipment-mdc-nested-scope/README.md) |

在**发货状态日志调用点**取快照，SLF4J 负责构建日志事件，Logback 异步排队并格式化；排查时对照同一订单号的正文和状态字段。执行 [`sh labs/logback-async-key-values/verify.sh`](../../labs/logback-async-key-values/verify.sh)。真实 Logback 1.5.38 在阻塞下游再修改对象后，反例同一行正文 PENDING、字段 SHIPPED；修正两处均 PENDING，订单号始终 O42。该布局实验未验远程采集或真实发货。JSON 文件核对见下文。

<a id="json-file"></a>

## 发货日志只改了 addKeyValue，为什么 JSON 参数仍变成已发货？

**先核对采集前的同一行 JSON。** Logback 原生 JsonEncoder 可同时保留消息模板、格式化正文、原参数和键值列表。如果只把状态字段换成字符串，正文与字段可能看起来都对，参数数组却仍记录后来的值。调用处用同一个不可变快照传给 addArgument 和 addKeyValue。只需要文本时沿用上面的布局，排查依赖参数的检索时再做文件对照。

在[异步输出示例](../../labs/logback-async-key-values/Verify.java)中启用 formattedMessage，按 mdc.order 找到同一笔订单，比较 arguments、kvpList 中的 status 和正文。若原文件正确而查询结果错误，再核对采集映射和重复投递。历史错行不要按当前订单状态回填，先找对应业务版本的事实记录。

运行 [verify.sh](../../labs/logback-async-key-values/verify.sh)。[配置、命令与逐字段结果](../../labs/logback-async-key-values/README.md#json-file)。2026-12-27，OpenJDK 25、SLF4J 2.0.17、Logback 1.5.38，两次落盘均复现只修字段仍有错参。未接远程采集或真实发货。

<a id="window"></a>

## 发货日志轮转后只剩最后一条，异步队列丢了吗？

先在同一实例上保留稳定的文件快照。若用下例的固定窗口，按 history.2、history.1、active 从旧到新读，按订单号过滤，再按事件标识和业务版本对账。只查活动文件会漏掉已改名的行。时间分片或集中采集的项目应按实际分区和采集位置查，不能套用这个编号顺序。

[后台写入示例](../../labs/logback-async-key-values/Verify.java)把同一批 O42 日志同时写到普通文件和轮转文件。[运行脚本](../../labs/logback-async-key-values/verify.sh)核对当前一条、归档两条，三条与普通文件逐行一致。[配置和证据](../../labs/logback-async-key-values/README.md#window)来自 2026-12-27 的 Logback 1.5.38 本机实验。

归档齐全但检索缺行时查采集端是否跟踪改名后的文件，再按缺失事件重投并用事件 ID 去重。同一订单可多次改状态，不能按订单号去重。窗口已过期时回查业务记录，不能因为少一行就重新发货。未验证采集器或断电恢复。

<a id="replay"></a>
## 发货日志重投后重复计数，同一事件还有两种状态，怎么算？

**解决什么业务问题？** 同一订单的两次待发货记录可以是不同事件，归档重读又会把同一事件带回多次。按订单号去重会少算，逐行累加会多算。

**建议怎么使用？** 对同一来源、固定范围的文件快照，用[稳定事件编号与业务版本](../../labs/logback-async-key-values/Verify.java)重建报表。[核对程序](../../labs/logback-async-key-values/reconcile.py)仅合并同号同内容的事件。同号不同内容全部列入复核，不按抵达顺序选状态。若同一行内正文与字段不符，先查[记录点快照](#json-file)。发货事实和补偿以业务记录为准。

[命令与实测输出](../../labs/logback-async-key-values/README.md#replay) · [正逆序与缺标识测试](../../labs/logback-async-key-values/verify_replay.py)。2026-12-31 本机 Logback 1.5.38 与 Python 3.13.7 联调。只核对本批离线文件，不覆盖在线采集或归档过期。下一批还会重投时见[持久核对](#history)。

<a id="history"></a>
## 发货日志隔天重跑重复统计，后来的冲突怎样纠正？

**解决什么业务问题？** 昨天 E3 已计入发货事件，今天重采时出现同号不同状态。只按事件号忽略重复会掩盖矛盾，累加两批又会多算。

**建议怎么使用？** 同一来源、同一统计范围、单机串行导入时，用 [DuckDB 保存每种事件内容](../../labs/logback-async-key-values/history.py)，按最新核对结果整体替换统计。只有一种内容才计入，冲突的两种记录留给人工复核。能一次取齐原文件时可用[单批核对](#replay)，无需维护数据库。

[运行与核对](../../labs/logback-async-key-values/README.md#history) · [四进程验证](../../labs/logback-async-key-values/verify_history.py)。2026-12-31 本机 Logback 1.5.38、DuckDB 1.4.4 联调。只修正日志报表，未改变订单或验证远程采集。
