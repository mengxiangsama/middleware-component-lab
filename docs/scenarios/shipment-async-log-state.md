# 发货异步日志正文是待发货，结构化字段为什么成了已发货？

**解决什么问题？** 同一个订单日志同时出现 PENDING 和 SHIPPED。查单按结构化状态筛选时会把排队后才改的值误认为记录当时的状态。

**建议怎么使用？** 如果发货服务已用 SLF4J + Logback，保持原异步输出，调用日志前从已确认结果拿不可变状态，给正文及键值字段共用。不要把可变订单对象或可变字符串直接放到 `addKeyValue`。需要账务级审计或可靠下游消息，另用[同事务 Outbox](shipment-outbox-event.md)，不把运行日志当交运凭证。

| 方案 | 何时选 | 证据 |
| --- | --- | --- |
| 异步日志 + 调用点取不可变字段 | 保持后台写日志，不让后续修改污染旧事件 | [依赖、命令与输出](../../labs/logback-async-key-values/README.md) · [实测代码](../../labs/logback-async-key-values/Verify.java) |
| 同步写日志 | 确认能承受调用线程等待输出，不需要解决业务对象本身的并发读取 | 本轮未实测同步落盘，不建议仅靠切同步修数据归属 |
| 恢复 MDC 外层字段 | 订单编号真的被内层覆盖后删除时，属于编号上下文而不是业务状态快照 | [MDC 嵌套恢复实测](../../labs/logback-shipment-mdc-nested-scope/README.md) |

在**发货状态日志调用点**取快照，SLF4J 负责构建日志事件，Logback 异步排队并格式化；排查时对照同一订单号的正文和状态字段。执行 [`sh labs/logback-async-key-values/verify.sh`](../../labs/logback-async-key-values/verify.sh)。真实 Logback 1.5.38 在阻塞下游再修改对象后，反例同一行正文 PENDING、字段 SHIPPED；修正两处均 PENDING，订单号始终 O42。未验 JSON 编码、远程采集或真实发货。
