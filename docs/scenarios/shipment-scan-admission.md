# 仓库扫码回执怎么拦住错误单号和时间？

**解决什么问题？** 若扫码已通过校验，更新状态却丢了包裹，查[运单回调事务](#callback)。扫码枪把换行写进单号或时间，或一条 JSON 中出现两个不同的扫码时间。旧入口会接收尾换行，普通解码还可能只留下最后一次赋值，造成对账串票或跨日。

**建议怎么使用？** 对约定六位数字文本单号、带时区时间的来源，在 HTTP 接收层拿到原始 JSON 文本后调用 [admit_json](../../labs/jsonschema-shipment-timestamp/verify.py)。保留前导零，重复字段即拒绝整条。只有上游已经检查过重复键时才直接给 admit 传对象。已覆盖的字段无法从字典恢复。

1. 启动时检查[契约](../../labs/jsonschema-shipment-timestamp/scan.schema.json)和缺时区反例。缺少实际时间检查能力则停止接收。Python 解码器查同名字段，jsonschema 检查字段集合、类型和格式，rfc3339-validator 检查日历和偏移。
2. 从仓库根按[安装与实测](../../labs/jsonschema-shipment-timestamp/README.md#raw-scan)准备环境，运行 `python3 -B labs/jsonschema-shipment-timestamp/verify.py`。错误输入后列表应为空，修正后只有 000021 一条。字段内换行和 JSON 文档末尾换行分别处理。
3. 坏回执交来源更正，不把缺失时区猜成本地时间。校验通过也要另查业务时间范围。并发重投见[来源和事件号去重](#scan-replay)，单号不能区分多次扫描。需要持久发布时参考[业务行与待发事件同事务](shipment-outbox-event.md)。

2026-12-27，Python 3.13.7、jsonschema 4.26.0、rfc3339-validator 0.1.4。上述格式示例验证到进程内列表，未接扫码设备、数据库或消息队列。批量文件交付另查[发货文件导入](shipment-file-import.md)。

<a id="carrier-alias"></a>

## 承运商回执改字段名，怎样防止状态串到另一张运单？

只有接收 shipment_id 或 shipmentId 加 status 的通知才用[别名迁移方案](../../labs/pydantic-shipment-alias-migration/README.md)。上面的扫码时间契约适用于 tracking 和 scannedAt。两类消息都要在原始 JSON 入口检查重复键。

将原文传给 [canonical](../../labs/pydantic-shipment-alias-migration/verify.py)。同名出现两次即拒绝，两个不同别名各出现一次则要求文本逐字相等。通过后只输出 shipmentId 和 status，再按事件推进状态。冲突先隔离并请来源更正，不按顺序猜测。单号无法区分同一票的多次通知。

按教程安装后运行 `python3 -B labs/pydantic-shipment-alias-migration/verify.py`。2026-12-28，CPython 3.13.7 与 Pydantic 2.13.4 四项测试通过。覆盖原文解析、双写冲突和修正后归一化，未接真实承运商、队列和业务库。

<a id="scan-replay"></a>

## 同票复扫要保留，扫码回执重传只能记一次，怎样区分？

**建议** 单机采集服务共用一个 SQLite 文件，设备能为每次动作提供稳定事件号时，用 [record](../../labs/jsonschema-shipment-timestamp/receipts.py) 代替内存入列。以可信来源和事件号为联合主键。同票、同秒的两次动作也可分别保存。只做格式预检时可沿用上方示例。没有稳定事件号时不能凭单号或秒级时间认定重复。

1. 从传输层取得来源和事件号，原始 JSON 仍只含 tracking、scannedAt。复用[解码和格式校验](../../labs/jsonschema-shipment-timestamp/verify.py)。格式失败不写库。
2. 在同一事务写扫码记录和待发键。相同键重试先核对两个字段，完全相同返回 replay。时间按原文比较，等价时区的不同写法也会报冲突。保留原记录，另行核查，不能自动换号。
3. 提交后才确认接收。写待发失败则整笔回滚，修复后原号重交。确认丢失也用原号重试。SQLite 同一时刻只有一个写者，锁忙应退避限次重试。各机独立文件无法跨机去重。

按[运行与核对](../../labs/jsonschema-shipment-timestamp/README.md#scan-replay)安装依赖，执行[双连接回归](../../labs/jsonschema-shipment-timestamp/verify_receipts.py) `python3 -B labs/jsonschema-shipment-timestamp/verify_receipts.py`。2026-12-27，SQLite 3.50.4 与 jsonschema 4.26.0 本地联调，故障后两表各 1 条，修复和合法复扫后各 3 条。该收件测试未验证真实设备或外部投递。消息交付另看[重发与重投](#scan-relay)。

<a id="scan-relay"></a>

## 扫码上报两次，报表收到四次，怎么只算两笔？

**建议** 报表在另一服务、已有 NATS JetStream 时，用 [SQLite 待发与消费明细](../../labs/jsonschema-shipment-timestamp/relay.py)。同机只有本地报表时直接查 scan 表即可。异步投递能分开采集与报表处理，但需要保留事件、监控积压并允许短暂延迟。

1. 单投递器按待发键读取不可变扫码行，收到指定流的 PubAck 后才删除待发键。确认不明就保留并重发。相同事件重发会得到不同流序号。
2. 报表从持久订阅拉取，按来源和事件号在独立库记录一次。提交后再确认。未 ACK 的消息到期可按原流序号重投。不能按流序号去重重发，也不能按运单号合并复扫。
3. 同键异内容保留旧值，停止该条自动处理，先核查来源。实际服务应限制重试、隔离异常并告警，避免坏消息堵住后续消费。

按[依赖与核对](../../labs/jsonschema-shipment-timestamp/README.md#scan-relay)运行[回环测试](../../labs/jsonschema-shipment-timestamp/verify_relay.py) `python3 -B labs/jsonschema-shipment-timestamp/verify_relay.py nats-server`。2026-12-27，SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1。单机文件流实测，2 个事件、3 条流消息、4 次交付、2 行报表。未验多机容灾或实际设备。

<a id="scan-quarantine"></a>

## 一条坏扫码反复重投，后续报表怎么恢复？

允许跳过异常、独立统计每条扫码时，在报表消费者拉取后调用 [consume](../../labs/jsonschema-shipment-timestamp/relay.py)，只在正常返回后执行 `await msg.ack_sync()`。格式错误、同来源同事件号却换了运单时，保留原报表，单独存下异常原文。若业务要求严格顺序，例如必须先入库再出库，应暂停关联业务并核查，不能直接放行。

隔离库不可写时不确认，告警并恢复写入后等重投。确认丢失可重走同一逻辑。按[回环脚本](../../labs/jsonschema-shipment-timestamp/verify_relay.py)和[运行证据](../../labs/jsonschema-shipment-timestamp/README.md#scan-quarantine)核对。2026-12-27，NATS Server 2.11.8、nats-py 2.13.1、SQLite 3.50.4，坏消息三次交付只隔离一份，冲突另存一份，后续 003 计入报表。未验人工纠正重放。

<a id="callback"></a>
## 扫码更新运单后包裹消失，重放还能恢复吗？

不能靠重放状态找回已删除的明细。先对照[相同主键下 REPLACE 与 UPSERT](../../labs/sqlite-shipment-upsert-preserve-parcels/verify.py)，检查外键级联删除。允许新增时可用 UPSERT。对只允许更新已登记运单的 SQLite 消费者，建议在独立的[状态回调事务](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_callback.py)中按版本原地更新，同版异值写复核表。前提是来源已校验并提供版本化全量状态，不能把扫码时间直接当版本。

[命令与实测输出](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md#callback)（2026-12-29，SQLite 3.50.4）。并发重放后保留两包 7 件，重复冲突只记一次。仅测数据库端，未与上文消息链路联调。

<a id="callback-busy"></a>
## 运单回调写锁超时，晚重试会覆盖新状态吗？

**解决什么业务问题？** 另一写入占锁，或扫码状态提交被读事务挡住，消费者不能把失败当成功。退避期间运单可能已经签收。

**建议怎么使用？** 对已登记运单的可信全量快照，在消息确认前调用 [deliver_snapshot](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_callback.py)。每次重新读版本，签收 v3 已入库时扫描 v2 返回 `stale`。低竞争且允许等待时可只用上节单次事务。持续争用先排查长事务，增量事件不能照搬跳过旧版的规则。

[运行与恢复步骤](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md#callback-busy) · [双连接断言](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_busy.py)。2026-12-30 实测 SQLite 3.50.4 回滚日志模式。消息联调见[后续验证](#callback-redelivery)。

<a id="callback-redelivery"></a>
## 运单回调锁忙耗尽后重投，如何避免漏处理和重复更新？

**解决什么业务问题？** 扫码状态写库失败时过早确认会丢更新。扫码状态入库后漏发确认，消息又会送达。

**建议怎么使用？** 已有 JetStream 且接收可信版本快照时，用[拉取消费者](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_jetstream.py)调用 [SQLite 版本事务](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_callback.py)，写入成功或核实已处理后再确认。若来源能可靠重送可沿用上节本地事务。报表要保留每一次扫描时改看[按流水去重](#scan-relay)，不能只保留最新状态。

[命令和结果](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md#callback-redelivery)。2026-12-30，NATS Server 2.11.8 与 SQLite 3.50.4 单机联调。同一流序号送达三次，版本只推进一次，保留两包 7 件。未测集群故障或真实承运商。

<a id="callback-handoff"></a>
## 未登记运单堵住后续签收，能先处理其他单吗？

**解决什么业务问题？** 消费者只允许一条待确认消息，000022 的扫码快照先于底单到达。一直重试会拖住 000021 的签收，直接丢弃又会漏掉扫码。

**建议怎么使用？** 允许不同运单独立推进且有人接管待处理记录时，先在 SQLite 持久保存未登记单的原文，再确认 JetStream。运单补登记后恢复隔离快照，复用[版本比较](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_callback.py)。写库失败继续留在消息端。要求全局严格顺序时应暂停并修复前单。报文格式错误另查[坏消息隔离](#scan-quarantine)。

[接入与核对](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md#callback-handoff) · [消费及人工恢复入口](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_handoff.py)。2026-12-30，NATS Server 2.11.8 和 SQLite 3.50.4 单机实测，未接生产复核系统。

<a id="callback-conflict"></a>
## 运单回调同版本冲突堵队列

**解决什么业务问题？** 已签收的运单收到同版“已扫码”，无限重投会占住唯一待确认额度，直接覆盖会让状态倒退。

**建议怎么使用？** 允许各票独立推进且有复核人员时，在 [JetStream 消费入口](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_handoff.py) 调用 [SQLite 版本判断](../../labs/sqlite-shipment-upsert-preserve-parcels/verify_callback.py)，将冲突双方和原文一起持久化再确认。隔离的扫码状态与底单冲突时保留原状态，人工重试仍冲突就保持待办。必须严格按全流顺序处理时暂停消费并核实来源。没有底单看[补登记](#callback-handoff)。

[依赖、命令和证据](../../labs/sqlite-shipment-upsert-preserve-parcels/README.md#callback-conflict)。2026-12-31，NATS Server 2.11.8 与 SQLite 3.50.4 单机联调，覆盖隔离写失败、漏确认重投与后续签收。未验人工裁决系统。
