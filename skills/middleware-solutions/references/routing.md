# 两个场景都像时，先看业务动作

| 用户在问什么 | 优先查 | 不要越界 |
| --- | --- | --- |
| 运营修改承运商时限没保存，或把别人改的备用仓覆盖了 | [配送路由编辑](../../../docs/scenarios/carrier-routing-edit.md) | 区分嵌套变更跟踪、页面版本和提交竞争。保存后又改版要查原操作时看同事务回执。双击保存先分辨同号重试与独立编辑。询价超时另查询价流程 |
| 领券冻结后余额与可结转份数不符、回执丢失 | [逐笔核账](../../../docs/scenarios/coupon-claim-quota.md#redis-reconcile) | 需要独立、已封账的发券结果。单笔预留重查另看冻结脚本。 |
| 领券切代仍有请求在途，停扣后要查原回执 | [旧代冻结](../../../docs/scenarios/coupon-claim-quota.md#redis-freeze) | Redis 短期预留的停写与重放。实际发券看权威库。 |
| 两个账号同请求号都收到预留成功 | [领券预留回执归属](../../../docs/scenarios/coupon-claim-quota.md#redis-account) | 先确认是否只是 Redis 预留。不同请求号下每人限领查 MySQL |
| 新运费报表已下载，旧任务后完成又改回旧价 | [客户端分版本发布](../../../docs/scenarios/shipment-export-filter.md#versioned-download) | 先区分并行整份下载和单次请求跨换版，完整性检查不能判断先后 |
| 承运商同一回执里写了两个运单号 | [原始字段和别名冲突](../../../docs/scenarios/shipment-scan-admission.md#carrier-alias) | 同一 JSON 内的字段重复和整条消息重投分别处理 |
| 盘点出表后还有补传，或封账回执丢失 | [盘点封账](../../../docs/scenarios/warehouse-stocktake-reconciliation.md#seal) | 出表后补传查迟到件归档。设备离线和零笔先查名册与最后序号。需独立完成清单。仅查询差异不能冻结结果 |
| 盘点数量相抵仍亏钱、按行套用乱序成本 | [盘点分仓计价](../../../docs/scenarios/warehouse-stocktake-reconciliation.md#valuation) | 核对封账差异及本批核准成本，订单成交价另查订单对账。 |
| 扫码回执丢了怕多算，或不同仓库盈亏抵消 | [盘点流水与分仓差额](../../../docs/scenarios/warehouse-stocktake-reconciliation.md) | 先确认批次与稳定流水号。多店离线冲突合并、自动分摊仍是缺口 |
| 积压缺报已满两分钟，清单换实例后又开始等待 | [清单切换与告警计时](../../../docs/scenarios/shipment-reconciliation-freshness.md#roster-switch) | 只合并预期清单副本。实际积压重复上报仍要查异常。 |
| 商品列表小写 SKU 在库里有价，批查却漏价 | [批量查价键核对](../../../docs/scenarios/catalog-sku-price-publication.md#price-key) | 先核对请求拼写和库内比较规则，另查撤价与发布版本。 |
| 双券核销已返回金额，重开库却没有订单 | [建单事务模式](../../../docs/scenarios/coupon-scoped-threshold.md#checkout-mode) | 先查事务是否提交。只有预览金额变化时查优惠范围和叠券顺序。 |
| 发货预览成功却缺运费、负运费或误报包邮 | [单笔预览金额](../../../docs/scenarios/carrier-create-unknown.md#preview-cents) | 多承运商竞价或两仓合计查[结算询价](../../../docs/scenarios/carrier-quote-deadline.md)，创建运单状态未知另查原单。 |
| 海外首付批次因回拨提前收款或漏收早付 | [首付封批时刻](../../../docs/scenarios/first-payment-cohort.md#payment-fold) | 先核对原始偏移和批次，再按北京日统计。支付日报退款归属另查日报。 |
| 发货列表原始 JSON 有两单，Node 合并后少单或重页改量 | [订单编号和跨页冲突](../../../docs/scenarios/shipment-header-pagination.md#order-id-pages) | 原始查询已经缺行先查分页。订单下有多个包裹时不能按订单号折叠明细。 |
| 零分退件凭据带空格，或另一申请复用验收单号 | [H2 验收单号防重](../../../docs/scenarios/partial-refund-budget.md#receipt-padding) | 逐申请独占验收单时适用。正额渠道退款及多申请共用一张收货单另行判断。 |
| 库存看板切库后数量是文字或同一 SKU 两行 | [快照行核验](../../../docs/scenarios/stock-display-out-of-order.md#stock-row) | 仅适用于每个 SKU 一条余额。分仓明细要先确定汇总范围。 |
| 整份下载发货 CSV 却只收到一部分，或运费被等长改写 | [整份下载核验](../../../docs/scenarios/shipment-export-filter.md#full-download) | 断点续传另查版本固定；源数据本来就缺单要查筛选与分页。 |
| 仓库 SKU 自然排序时前导零不同的编号漏行，或翻页中清单换版 | [SKU 续页](../../../docs/scenarios/sku-catalog-pagination.md) | 读取已有编号时保留原文。区分换版重读、保留上一版和限时续读。复制新 SKU 的长编号计算另查复制场景。 |
| 限品券预览服务重启，旧门槛和商品范围再次生效 | [恢复已提交券规则](../../../docs/scenarios/coupon-scoped-threshold.md#preview-restart) | 先查规则存储。若只在同次遍历中混版，另查请求快照。领取限额和实际核销另行判断。 |
| 发货 gzip 能解压却缺单，或两个任务争用本地成品名 | [压缩中断与同名发布](../../../docs/scenarios/shipment-header-pagination.md#gzip-publish) | 查写入和发布顺序。源数据分页不全另查查询范围，公开商品 CSV 的 HTTP 压缩协商另查缓存。 |
| 库存 DNS 已刷新，长连接仍指向旧实例或旧池响应晚到 | [库存连接池切换](../../../docs/scenarios/inventory-read-availability.md#dns-pool) | 先查实际复用的连接。若解析结果本身仍旧，先核对 TTL。 |
| 商品页库存域名切换后仍取旧地址，或并发解析失败 | [库存客户端 DNS 刷新](../../../docs/scenarios/inventory-read-availability.md#dns-refresh) | 查解析器、应用缓存及连接池。已连到正确实例却返回过期数量时另查库存数据版本。 |
| 组合支付渠道 CSV 读入后找不到支付号 007 或 NA | [收款文件逐笔核对](../../../docs/scenarios/order-price-reconciliation.md#receipt-csv) | 查支付号原文和收款归行。文件缺件或同名重发时先验分片清单。报价小数精度、运单号导入另查对应业务。 |
| 月台时区换版后司机确认改约，上一车未走或调度抢先改期 | [改约事务和结果回放](../../../docs/scenarios/dock-slot-booking.md#zone-move) | 已有时段写入冲突看原位与版本。尚未提交选择时先核对展示快照。 |
| 月台时区换版后司机拿旧页面确认、回滚后同一钟点出现两次 | [改约前核对司机选择](../../../docs/scenarios/dock-slot-booking.md#zone-choice) | 已有预约先核对版本和偏移，再进容量事务。只生成候选不表示已经抢到车位。 |
| 订单监控同一工单有多次探测，旧成功晚于新失败 | [查探测登记顺序](../../../docs/scenarios/order-service-monitoring.md#probe-order) | 即使都在四秒内，较早登记的结果也不能关工单。单次探测等锁过久另查有效期。 |
| 订单监控恢复探测在等工单写锁时失效 | [拿锁后复核](../../../docs/scenarios/order-service-monitoring.md#probe-lock) | 先核对目标身份与证据年龄。区分监控工单关闭和未支付订单关闭。 |
| 门店接单上限停止刷新或读结果积压 | [快照有效期](../../../docs/scenarios/store-order-limit-reload.md#snapshot-age) | 连接健康时仍按核验时间判断。累计接单额度另查业务事务。 |
| 发货结算表合计没错但件数单价反了，或公式缓存过期 | [结算底单核对](../../../docs/scenarios/shipment-file-import.md#settlement-inputs) | 用独立底单核对两个输入，区分合计公式和输入公式。 |
| 合并运单内下行还存着另一票或公式 | [核对合并前的单元格值](../../../docs/scenarios/shipment-file-import.md#merge-content) | 合并后读到空值仍需查原文件。看不到整行另查隐藏和筛选。 |
| 发货 XLSX 没有隐藏行但保留筛选条件 | [全量复核前退回](../../../docs/scenarios/shipment-file-import.md#saved-filter) | 区分工作表、表格对象筛选与显式隐藏。导出权限另查发货导出。 |
| 自提站内信插入中断，恢复时要不要重发 | [提交前后对照](../../../docs/scenarios/pickup-reminder.md#before-commit) | 区分事务内可见与提交成功。已隔离的坏消息另查死信。 |
| 自提坏消息重启后要留证并补提醒 | [浏览死信与补扫](../../../docs/scenarios/pickup-reminder.md#dead-restart) | 已转入死信查浏览结果，正常消息未确认查原队列重投。 |
| 同一券包两张券编号末位不同，前端列表键却相同 | [发券编号精度](../../../docs/scenarios/coupon-wallet-expiry.md#issue-id) | 原始响应不同才查客户端解析。响应已缺行查服务端版本和翻页。 |
| 券包换账号后旧券回显或新列表被旧页面清空 | [换号隔离](../../../docs/scenarios/coupon-wallet-expiry.md#login-switch) | 区分跨登录的延迟回调与同一登录的页签切换。服务端身份校验另查。 |
| 券包清空触发加载或切页仍在拉旧券 | [响应式监听和请求取消](../../../docs/scenarios/coupon-wallet-expiry.md#client-stop) | 先查列表回调和请求身份。服务端判定过期与前端取消是两步。 |
| 发货日志轮转后订单缺行 | [活动文件与归档](../../../docs/scenarios/shipment-async-log-state.md#window) | 先按事件查完整窗口。单行内状态矛盾查快照，是否已交运查业务凭据。 |
| 发货 JSON 日志正文、参数与结构化状态不一致 | [落盘字段对照](../../../docs/scenarios/shipment-async-log-state.md#json-file) | 订单号正确时查参数快照。订单号丢失另查 MDC，真实交运状态另查业务记录。 |
| 面单启用验码前已有待领任务、工位验码中换版 | [领取前复验](../../../docs/scenarios/shipment-label-download.md#qr-claim) | READY 仍可核对库内字节，CLAIMED 先查设备作业。未入队看下载验码。 |
| 面单摘要正确但码印错、PDF 验码后换版 | [下载验码再入队](../../../docs/scenarios/shipment-label-download.md#qr-queue) | 先区分文件自身错码和签发变更。已交付设备的结果另查作业。 |
| 面单 PDF 收齐但二维码错票、多码或旧版 | [渲染验码](../../../docs/scenarios/shipment-label-download.md#qr) | 固定单码模板在下载后检查。扫码枪回执和设备作业状态另查。 |
| 公开商品 CSV 停写仍命中、绕读仍写入 | [临时绕过读写](../../../docs/scenarios/public-catalog-cache-encoding.md#emergency) | 先确认直连正确和回源余量。恢复缓存另看旧键切换。 |
| 公开商品 CSV 补 Vary 后仍串编码，回滚复发 | [旧缓存切换](../../../docs/scenarios/public-catalog-cache-encoding.md#rollout) | 比较直连和暖缓存。两种编码都正确但商品不同则核对预压缩版本。 |
| 钱包等额换单、历史复算核对后改账 | [归档明细核对](../../../docs/scenarios/wallet-event-codes.md#frozen) | 先查留存输入和审批清单。只比较分类口径时另看分类版本。 |
| 充值分类改版、钱包口径重算、映射缺行 | [分类版本](../../../docs/scenarios/wallet-event-codes.md#revision) | 固定同一份流水比较分类版本。查账时有人入账导致差异则看一致读。 |
| 仓库终端在 MQTT 重启后仍显示在线、探活回复迟到 | [重启后的在线核实](../../../docs/scenarios/terminal-disconnect-status.md#restart) | 区分持久快照与本轮探活。只发生终端短断时另看会话恢复。 |
| 扫码坏消息阻塞报表、同键异单 | [扫码异常隔离](../../../docs/scenarios/shipment-scan-admission.md#scan-quarantine) | 消费端保存原文后确认。隔离库不可写时保留重投，设备入口校验另查。 |
| 扫码发布成功未清待发、报表入库后未 ACK | [扫码重发与重投](../../../docs/scenarios/shipment-scan-admission.md#scan-relay) | 分开检查本地待发、流消息和报表唯一键。设备首次上报另查收件。 |
| 扫码回执重传、同票复扫、待发写失败 | [来源事件号与持久收件](../../../docs/scenarios/shipment-scan-admission.md#scan-replay) | 区分设备重投与新的扫码动作。外部投递确认另查发货 Outbox。 |
| 扫码回执缺时区、运单号尾换行或 JSON 同名字段 | [回执校验](../../../docs/scenarios/shipment-scan-admission.md) | 先查入列前的原始文本。已入库后按扫码时间翻页另查发货单分页。 |
| 球星卡卖家标题尾号和标签不同，高分仍挂价 | [末尾卡号核验](../../../docs/scenarios/card-grade-return.md#title-number) | 只用于末尾固定卡号的来源。自由标题仍按可信标签和目录核对。 |
| 配送合单确认取货与退回竞写、重复确认 | [取货与退回互斥](../../../docs/scenarios/shipment-dispatch-radius.md#pickup) | 原领取号裁决整批结果。单件扫码或取件提醒另查。 |
| 取货前整批退回、再领后迟到的退回重试 | [退回与再领](../../../docs/scenarios/shipment-dispatch-radius.md#batch-release) | 区分退回公共池与指定人接手。后者未验。 |
| 配送员抢重叠合单，或领取回复丢失 | [合单整批领取](../../../docs/scenarios/shipment-dispatch-radius.md#batch-claim) | 查业务领取回执。后台发货任务租约到期另查任务接管。 |
| 按仓库周边距离找待合单运单、邻格漏单 | [配送半径](../../../docs/scenarios/shipment-dispatch-radius.md) | 已有收货坐标才算距离。大批量重复查询或跨线漏单看三维索引和全量对照。确认发货地址版本另查地址快照。 |
| 报价晚到不足一纳秒却命中、核价时间缺日期 | [订单核价原始时间](../../../docs/scenarios/order-price-reconciliation.md#raw-clock) | 先查转换前文本。合法的晚到修订保留原成交快照并分时点核对。 |
| 仓库配额对象被当成整数、带标签的仓库名被误读 | [先核对 YAML 节点类型](../../../docs/scenarios/warehouse-quota-reload.md#quota-scalar) | 在构造值之前拦截。合法整数超设备上限另查容量清单。 |
| 商品改名已提交，新搜索正确但导出仍旧 | [列表游标与独立导出](../../../docs/scenarios/product-title-search.md#fresh-export) | 若独立连接仍按旧词返回新标题，再查索引一致性。 |
| 按单计提抛 Inexact、大额付款佣金为 NaN | [佣金计算环境](../../../docs/scenarios/commission-settlement-replay.md#credit-defaults) | 先查单笔结果和进程默认设置。已入账金额正确而汇总少分，另查按分汇总。 |
| 月台 XML 同票重复计件、空号或月台引用不存在 | [月台清单标识与复合键](../../../docs/scenarios/shipment-file-import.md#dock-xml) | 按文件内容核对。车辆预约时间重叠另查月台预约。 |
| 榜单同分多人，各档积分不同，担心总额超支或中途改价 | [按分值核算每档奖励](../../../docs/scenarios/leaderboard-award-cutoff.md#graded-wallet) | 先确认按分数档还是按比赛名次。固定奖励另走原流程。 |
| 排行榜按不同分值入围，逐人加分时宕机或改档 | [按原分档决议续发](../../../docs/scenarios/leaderboard-award-cutoff.md#tier-wallet) | 每人固定奖励。若各档金额不同，不能直接套用。 |
| 订单更正日期后两天重复或少一单 | [跨日迁单](../../../docs/scenarios/daily-sales-day-boundary.md#order-move) | 核对订单明细和两日版号。付款时间纠错另查支付日报。 |
| 订单日报删除最后一单或零单与未发布难区分 | [零单更正](../../../docs/scenarios/daily-sales-day-boundary.md#order-empty) | 核对独立封账决定与发布版本，不能把空目录解释为零。 |
| 订单日报重导后翻倍，或同日旧分片混入 | [按版发布整日订单](../../../docs/scenarios/daily-sales-day-boundary.md#order-reexport) | 先核对下单日及导出版本。支付时刻归日与目录字段覆盖另查。 |
| 支付文件移进分区目录后金额改变，清单也显示相符 | [目录同名列覆盖](../../../docs/scenarios/daily-sales-day-boundary.md#payment-directory) | 先确认字段是否写在文件内，再查两侧读取规则 |
| 支付日报笔数与金额都相符，怀疑等额漏单重单 | [独立清单逐笔核对](../../../docs/scenarios/daily-sales-day-boundary.md#payment-manifest) | 核对唯一付款号、时刻、分及重复次数。仅串天先查时间解释。 |
| 支付导出单量正确但合计少钱，或出现空日期 | [先查金额和时间缺值](../../../docs/scenarios/daily-sales-day-boundary.md#payment-null) | 先区分零分和未知金额。字段完整但串天再查来源时区。 |
| 库存查询返回多条等待建议或一行多个秒数 | [重复限流头](../../../docs/scenarios/inventory-read-availability.md#ambiguous-retry) | 先查响应值数量与格式。单个合法日期中的逗号要保留。 |
| 发货导出取消等待后旧线程仍写盘，新导出又开始 | [后台持有导出名额](../../../docs/scenarios/shipment-export-filter.md#export-worker) | 先区分生成中与已有文件下载。后者查固定版本续传。 |
| 周报多份导出重叠，同一发货单状态冲突 | [跨批验票](../../../docs/scenarios/shipment-reconciliation-freshness.md#weekly-overlap) | 先确认一票一行。多笔合法收费要按收费行核对。 |
| 发货周报总额正确但仓号前导零丢失，或周界偏移 | [按原仓号汇总北京时间周报](../../../docs/scenarios/shipment-reconciliation-freshness.md#weekly-warehouse) | 先查原 CSV 和时间口径。票据是否漏收另对独立清单。 |
| 终端整版导入报 MDB_MAP_FULL，退货要求新版 | [价库扩容与整包重试](../../../docs/scenarios/catalog-sku-price-publication.md#map-full) | 核对错误码。磁盘空间耗尽或备份回档不能直接套用。 |
| 同单多券部分失败、建单后丢回包 | [同库多券核销](../../../docs/scenarios/coupon-scoped-threshold.md#coupon-atomic) | 先区分试算和实际占券。支付后取消退券需另有补偿流程。 |
| 两张限品券范围部分相同，换顺序后门槛不够 | [逐券验余额](../../../docs/scenarios/coupon-scoped-threshold.md#overlapping-coupons) | 先确认是否允许叠加、按券前还是券后验门槛。单券加全单满减另按组合规则算。 |
| 库存事件缺字典后重放、旧字典发送新库存 | [本地库存展示](../../../docs/scenarios/stock-display-out-of-order.md#dictionary-replay) | 区分解压字典、事件格式和库存先后。结算占用另查权威库存。 |
| 运费事件升级后能读但金额变十倍 | [发货对账金额契约](../../../docs/scenarios/shipment-reconciliation-freshness.md#fee-decimal) | 先核对 Avro 实际写入和读取的小数位。已收到 CSV 时查原文校验。 |
| 商城列表换库后复用旧价格或补价时切库 | [同版换库](../../../docs/scenarios/catalog-sku-price-publication.md#price-generation) | 先查库代次和缓存键。结算仍需按交易规则重新核价。 |
| 类目移到同名专区，原商品仍在相同叶子 | [复核已挂商品](../../../docs/scenarios/catalog-category-approval.md#same-label-move) | 对比完整编号链。只处理尚未确认的推荐时看祖先规则版本。 |
| 海外仓 XLSX 发货时刻重复或不存在 | [出库时间核对](../../../docs/scenarios/shipment-file-import.md#dispatch-zone) | 已发生的出库要核对原始凭据。未来占位看[月台预约](../../../docs/scenarios/dock-slot-booking.md)。 |
| 预留改量版本传布尔值、达到上限 | [购物车改量](../../../docs/scenarios/cart-hold-quantity.md#revision-limit) | 先校验请求与已有值。实际冻结库存时另查同库回执。 |
| 更正后首付人数不变，或有人移出本月 | [新增名单差异](../../../docs/scenarios/first-payment-cohort.md#first-changes) | 比两版首日和归属品类。要找同日同类的订单替换，另核付款明细。 |
| 运单编辑时自提开关传两次或漏传备注 | [运单部分修改](../../../docs/scenarios/shipment-header-pagination.md#patch-keys) | 先校验原始请求。若是下游 CDC 缺列，另查发货事件行镜像。 |
| 分仓实收行数相同但重传掩盖漏票、票号归错仓 | [封账清单逐票核对](../../../docs/scenarios/shipment-reconciliation-freshness.md#ticket-coverage) | 先查独立出单清单。整票存在且只缺金额时查实收覆盖。 |
| 仓库实收部分未填、零元与缺报混淆，或金额缺仓号 | [实收覆盖](../../../docs/scenarios/shipment-reconciliation-freshness.md#fee-coverage) | 先检查本批明细和名单。旧批次仍在展示时另查成功时间，漏整票需独立清单。 |
| 游客报价里有两个档位、重复金额或第二份报价 | [共享查价前检查回包](../../../docs/scenarios/box-list-price-view.md#quote-body) | 查原始响应体。地址预设会员参数另查旧入口隔离，资格由业务服务核实。 |
| 提高标题权重后仍命中描述，改名后换搜索器才正常 | [标题词项与读快照](../../../docs/scenarios/product-title-search.md#title-scope) | 先用新搜索器限定标题。若主表已改而外部内容索引仍命中，另查写入和重建。 |
| 制单截短后只见仓码、名字位置只剩占位符 | [截短后核对仓名](../../../docs/scenarios/shipment-label-title.md#name-content) | 核对实际发送的片段。若内容齐全但设备缺字，需另测字体和打印机。 |
| 对账任务成功但一班仍待复核，其他仓能否先出账 | [按班隔离](../../../docs/scenarios/shipment-reconciliation-freshness.md#shift-review) | 先确认各班可独立出账。要求整批一致时沿用整批回滚。 |
| 退款迁移后金额与子号一致，未决却变成失败，或入账后仍用旧快照 | [停写点状态核对](../../../docs/scenarios/partial-refund-budget.md#split-cutover) | 缺行换号先核申请，状态另对停写快照。渠道最终结果仍需独立查询。 |
| 仓库积压为负数、小数，或同一进程同时报两个零 | [常驻 Worker 积压核对](../../../docs/scenarios/shipment-reconciliation-freshness.md#queue-depth) | 当前样本可用性与批任务成功时间分开判断。发货成功率还要检查请求计数与分母。 |
| 运单对账写入中断丢失旧表，或转换后两票金额互换 | [对账 Parquet 发布](../../../docs/scenarios/shipment-export-filter.md#settlement-replace) | 只比较输入与落盘结果。供应商原件是否漏票要另核独立封账清单。 |
| 库存失效后两个任务抢回填，或旧数量先占空键 | [库存展示回填竞争](../../../docs/scenarios/stock-display-out-of-order.md#refill-race) | 区分键存在与快照新旧。需要阻止旧下架事件回退时查业务版本。 |
| 回流券候选人数正确但换人，或者少了整行 | [发券前核对批准名单](../../../docs/scenarios/coupon-claim-quota.md#approved-members) | 先核对同批候选集合。名单导出后退出另查当前授权。 |
| 关单补扫遇写锁后停止，或重启补扫会不会多还库存 | [周期补扫失败与恢复](../../../docs/scenarios/order-unpaid-timeout.md#busy-sweep) | 查具体周期任务的 Future。旧回调误关延期订单另查截止版本。 |
| 订单改期后旧回调仍在跑，或库存归还失败 | [按截止版本关单与补扫](../../../docs/scenarios/order-unpaid-timeout.md#revised-deadline) | 同一订单更新期限，查版本和到期条件。确有扣款却已关闭需另查渠道和退款。 |
| 跨仓发货扫码同刻漏票，或截止前最后一笔没导出 | [按扫码瞬间和事件号续页](../../../docs/scenarios/shipment-header-pagination.md#scan-cutoff) | 每行一次扫码，先查时间精度、偏移和排序键。按发货主单分页另查先分页再展开。 |
| 七日买家次日复核变零，跨日退款时间与账日冲突 | [跨日成功退款时间](../../../docs/scenarios/daily-sales-day-boundary.md#cross-day-clock) | 先固定付款窗口，核对退款观察截止日。注册批次收入另查 LTV。 |
| 商品调价后搜不到标题，或价格排序和筛选矛盾 | [Lucene 整份文档替换](../../../docs/scenarios/product-title-search.md#price-document) | 先核对同一搜索视图内的词项和价格字段。仅跨页重复另查读者快照。 |
| 限品券预览同一购物车行重复达标，或同价两行被去重 | [按行号验券](../../../docs/scenarios/coupon-scoped-threshold.md#cart-line-id) | 输入重复先重取购物车。行号都不同但适用范围变化时，查规则版本。 |
| 扫码枪在遗嘱延迟内重连却已报离线，会话标志为零 | [会话先到期](../../../docs/scenarios/terminal-disconnect-status.md#early-expiry) | 结合 broker 到期记录判断。会话仍在却已发遗嘱，查同号慢重连。 |
| 发货 CSV 父单被覆盖、漏整行或件数相同却串 SKU | [父单与发货明细](../../../docs/scenarios/shipment-file-import.md#csv-line-manifest) | 先确认是订单明细还是运单。每票一行按运单清单核对，合法零票还需独立封账。 |
| 仓库手持机换连接后旧遗嘱覆盖新上线 | [按连接代次隔离主题](../../../docs/scenarios/terminal-disconnect-status.md#overlap) | 两个 Client ID 交接，监控能查到当前代次。同一 Client ID 短断见下行。 |
| 同一终端短断重连不想误报，或恢复会话仍收到离线 | [比较恢复时刻与遗嘱发布](../../../docs/scenarios/terminal-disconnect-status.md#resume) | 看原会话是否恢复、遗嘱是否已经发出。离线指令补收另查订阅队列。 |
| 终端断开后新监控仍见在线，维护状态未更新 | [仓库终端离线监控](../../../docs/scenarios/terminal-disconnect-status.md) | 区分实时遗嘱和迟到快照，不能从快照还原离线历史。 |
| 同一生产环境两个集群都有同名订单实例，集中查询掩盖了缺报 | [订单抓取按集群核对](../../../docs/scenarios/order-service-monitoring.md#roster-cluster) | 先问是否集中求值、同号是否应该只有一个地址。名单有效且身份唯一才能按实例确认抓取。接单可用性、原 Pod 身份和工单关闭需要各自的证据。 |
| 单集群批准名单没变，订单实例换址后告警消失，工单仍在复核 | [核对同一批准实例的抓取地址](../../../docs/scenarios/order-service-monitoring.md#approved-handover) | 先问每个逻辑实例是否只应有一个目标。两条可见序列即使都成功也缺少唯一抓取凭据。名单失效或授权缩容另看工单复核。 |
| 订单实例仍缺失却收到恢复、名单未知或核准缩容，是否应关工单 | [动态订单工单复核](../../../docs/scenarios/order-service-monitoring.md#roster-ticket) | 先问是否依赖动态名单，核对来源、实例身份和新抓取。告警退出、名单重新可用、业务恢复分开判断。外部平台关单与实例身份复用未验。 |
| 订单采集告警落库后返回 500，旧恢复晚到或故障复发 | [订单告警重投与工单](../../../docs/scenarios/order-service-monitoring.md#ticket-retry) | 先区分合并提醒、每次故障开单和支付回调。固定名单规则已联调本地接收端。外部值班平台、短信送达和人工确认无直接证据。 |
| 订单回执副本可读但未落盘，重连后是否重写 | [订单回执主副确认](../../../docs/scenarios/order-receipt-durability.md) | 只判断已知回执的落盘条件，不能凭此认定扣款成功或重新下单。 |
| 订单服务少一台、重回名单仍然 503，或抓取正常但就绪探针失败 | [订单服务监控](../../../docs/scenarios/order-service-monitoring.md) | 先确认关注的是实例采集、接口就绪还是合并通知。若伸缩名单一直返回 200 却已过期，或空表不知是否可信，查[名单快照核验](../../../docs/scenarios/order-service-monitoring.md#roster-snapshot)。已验合成名单与真实抓取，未接实际 Pod 控制面。订单超过付款期限查[未付款关单](../../../docs/scenarios/order-unpaid-timeout.md)。 |
| 订单服务生产和预发同名，一边缺实例或名单源失联 | [按环境核对订单采集](../../../docs/scenarios/order-service-monitoring.md#roster-environment) | 先问同一环境内 ID 是否唯一。区分该环境名单未知和已知实例未成功抓取。仅验证合成双环境，不支持在同环境内自动区分跨集群同名实例。 |
| 类目同名祖先换挂、空编号冒充父节点、移回后旧预览仍可确认 | [目录审计及叶子版本](../../../docs/scenarios/catalog-category-approval.md#ancestor-release) | 核对完整目录、祖先编号链和确认时的目标版本。单独检查草稿快照无法判断已经发布的目录变更。 |
| 整片类目漏传、下线或叶子变父级，商品已挂入 | [类目发布与商品迁移](../../../docs/scenarios/catalog-category-approval.md#category-retirement) | 核对独立批准的全量目录和受影响的在售商品。先问目录和商品是否同一库。SQLite 文件实测无法证明 MySQL 或外部搜索同步。 |
| 商品类目建议测试全对，标题只换大小写，或加了礼装还是满分 | [类目样本跨组同名](../../../docs/scenarios/catalog-category-approval.md#title-leakage) | 先确认要测新品还是回购老款。按族号和归一化标题排查，近似同款另核实。若问改名后能否确认旧建议，查[预览版本](../../../docs/scenarios/catalog-category-approval.md)。 |
| 一条库存 JSON 含两个件数、重复货号或整条 null | [入库前拒绝歧义快照](../../../docs/scenarios/stock-display-out-of-order.md#stock-json) | 同一个对象重复字段先检查原文。多条合法消息先后抵达要查业务版本，不能靠字段校验排序。 |
| 库存看板软链接切库不刷新，目标缺失或缺表 | [本地快照切换](../../../docs/scenarios/stock-display-out-of-order.md#sqlite-stock-switch) | 新文件要重建读连接，原文件提交再查游标。 |
| 门店导出盘点表期间，补货已提交但本机库存看板不变 | [专用读连接](../../../docs/scenarios/stock-display-out-of-order.md#sqlite-reader) | 查未读完的游标和连接复用。跨设备事件乱序另查业务版本。 |
| 库存应答无数量、货号错配，或第一次超时后零库存晚到 | [Core NATS 应答核对](../../../docs/scenarios/inventory-read-availability.md#stock-reply) | 先查请求地址和响应字段。若是旧库存事件覆盖已下架状态，另查事件版本。 |
| 商品页实时查库存，缺失 SKU 连累其他商品，或本地繁忙、主读 503 后显示售罄 | [库存读取故障隔离](../../../docs/scenarios/inventory-read-availability.md#read-isolation) | 主备各收两次、熔断已恢复但主站仍坏，或切备后等待头消失，查[库存代理联调](../../../docs/scenarios/inventory-read-availability.md#proxy-budget)。若下架后仍显示旧库存，查[展示防乱序](../../../docs/scenarios/stock-display-out-of-order.md)。扣减和释放查[下单预留](../../../docs/scenarios/checkout-stock-reservation.md)。 |
| 盘点过程中仓库改名、删仓或切换拼音笔画排序 | [仓库目录续页](../../../docs/scenarios/warehouse-name-pagination.md#retained-directory) | 主动换序或必须立即下线旧名称时重开。允许查看原清单才保存有序快照，授权换代或到期就停。商品搜索续看旧价格另查 Lucene。 |
| 搜索总数只有 1001、商品调价后翻页重漏、满页误报还有下一页 | [商品搜索计数与稳定续页](../../../docs/scenarios/product-title-search.md#lucene-pages) | 先问是否接受短时旧价。核对查询、读者和排序，区分下限、确数和是否还有结果。固定导出看 [SQLite 小份导出](../../../docs/scenarios/product-title-search.md#bounded-search-export)，跨机保留同一游标未验。 |
| 低价键盘靠拼写容错命中，却排在贵款后面 | [比较价格和相关性的优先顺序](../../../docs/scenarios/product-title-search.md#strict-price-order) | 确认是同一次搜索的顺序，翻页期间调价另查快照。 |
| 商品标题搜 C++ 导出带出 C#，或中文片段在导出里消失 | [核对列表和导出匹配方式](../../../docs/scenarios/product-title-search.md#literal-export) | 先核对同一数据的分词和字面结果。若是改名时跨批变化，再看固定导出。 |
| 商品搜索进程重启、原库已合段、第二屏没回包，仍要看原价 | [商品搜索同机恢复](../../../docs/scenarios/product-title-search.md#lucene-restart-pages) | 先问是否保留首次提交的副本与服务端游标，能否暂时显示旧价。只有位置、权限已变或需要立即撤价均重搜。跨机转移未验。 |
| 旧价搜索目录多个访客共用，谁到期才删、慢读占用、删到一半怎么办 | [共享副本到期和回收](../../../docs/scenarios/product-title-search.md#lucene-shared-expiry) | 先区分单人会话到期、整版到期和实际收回磁盘。仅验证同机私有目录。原进程退出后接着看走同机恢复，跨机共享盘互斥未验。 |
| 商品换了标题，旧关键词仍能搜到，或中文片段搜不到 | [商品标题搜索](../../../docs/scenarios/product-title-search.md) | 前者核对导入与外部索引，后者先比较分词和子串。若是下架仍可售，查[库存展示](../../../docs/scenarios/stock-display-out-of-order.md)。主表也变旧时看[来源版本](../../../docs/scenarios/product-title-search.md#source-revision)。 |
| 同一类目第二批别名覆盖第一批、普通装和旅行装串搜、只撤一组 | [多组完整问法分开召回](../../../docs/scenarios/product-title-search.md#grouped-aliases) | 确认每组内部等价且组间不共用货号。整版发布，只撤一组时保留其他组。别把不同商品放进一张等价清单。共享货号要先核清归属。 |
| 商品包装只批准部分搭配、搜到同样件数却货号不对、换索引后混入保护套 | [完整问法清单与换索引重验](../../../docs/scenarios/product-title-search.md#selected-aliases) | 先核对类目、原始输入和每句预期货号。未列输入仍可按原词命中。全部搭配均等价才看下一行。未验跨机同步与重启恢复。 |
| 商品名和包装都有别名、充电器误中 Kit、连写与分词差异、只撤回包装别名 | [按商品限定包装别名](../../../docs/scenarios/product-title-search.md#product-package-aliases) | 确认商品与包装相邻且所有组合确实等价。按真实输入验收，连写不自动拆分。只需商品名时看下一行。未验多机重启恢复。 |
| 搜充电宝还要找到移动电源、别名带出保护套、撤回错误同义词 | [按类目展开商品别名](../../../docs/scenarios/product-title-search.md#category-aliases) | 先确认标题分词、类目与 SKU 字段。查原词项位置和整组命中，区分查询别名和索引端换分词。仅单进程内存规则。 |
| 中文商品换分词后只搜到新款、精确 SKU 丢前导零、切回旧索引已删商品重现 | [中文短语和 SKU 分开查，按最新商品快照换规则](../../../docs/scenarios/product-title-search.md#analyzer-cutover) | 限 Java 单机 Lucene。按连续词查标题。任意片段见[子串对照](../../../docs/scenarios/product-title-search.md)，源表回退见[来源版本](../../../docs/scenarios/product-title-search.md#source-revision)。 |
| 商品改名后展示正确但旧词仍命中、命中数相同却串货、搜索短语词齐全但位置不对 | [Lucene 发布和恢复时逐件核对倒排](../../../docs/scenarios/product-title-search.md#postings-check) | 先确认引擎和可信快照。SQLite 外部内容表看[导入修复](../../../labs/sqlite-fts5-product-index/README.md#fts-import-repair)。跨机切换无实测。 |
| 中文商品搜索服务重启，目录建完但发布中断，已删商品会不会又搜到 | [核对商品搜索已发布目录](../../../docs/scenarios/product-title-search.md#restart-selection) | 按当前快照验收目录与分词。若两个进程同时抢同一发布号或留下锁文件，查[同机多进程发布](../../../docs/scenarios/product-title-search.md#local-publishers)。不能推断掉电持久性、跨机互斥或多节点追平。 |
| 版本表保留了新标题或删除记录，老工具却能改回去，升级商品库还遇到写锁 | [单源目录阻止旧程序写回](../../../docs/scenarios/product-title-search.md#version-guards) | 比较版本表、主表、搜索命中。主表也被写错时先核实来源。限离线切换，不能保证有权限的程序无法关掉触发器。 |
| 商品旧改名覆盖新标题、删除后又被旧批次搜出、同版改名冲突 | [商品标题按来源版本导入](../../../docs/scenarios/product-title-search.md#source-revision) | 核对来源、主表与搜索结果。单一来源的完整状态按商品比较版本，删除仍保留版本。不同供应商的编号没有统一顺序时无法直接比较。 |
| 多个供应商各自编号，换供稿方后旧标题又被搜到，或想确认删除会否回退 | [按商品选择供稿方](../../../docs/scenarios/product-title-search.md#supplier-authority) | 版本只在同一商品同一家内比较。按原审批核对供稿方、代次和双方版本。未指定归属时无法靠编号推断全局新旧。 |
| 换供稿后旧工具直接改回商品标题，或旧连接重新插入下架商品 | [多源目录旧写入保护](../../../docs/scenarios/product-title-search.md#supplier-guards) | 比对供稿与审批导出、主表和索引。核实旧库已升级，检查提交繁忙回滚。单源版本库另走单源保护。 |
| 合成活动分三次翻页，候选更换、下架或清理过期版本 | [首屏有序 ID 与跨请求读取](../../../docs/scenarios/activity-candidate-filter.md#activity-snapshot) | 需要同一版总数和顺序时按版本读。仅冻结 ID，参与前重新核对。普通创建每次生成新版本。 |
| 合成活动首次 POST 未拿到版本号、重复点击、同键等锁过期 | [首次创建回执](../../../docs/scenarios/activity-candidate-filter.md#activity-first-page-receipt) | 先问首次创建是否已带键并写回执。已提交且仍有效才复用，空列表也能重放。首笔回滚可按新候选创建。锁超时沿用原键，已过期提示刷新。回执清退后拒绝迟到旧键未验。 |
| 合成活动分页返回全部、总数不符或计数后下架 | [分页插件和读取快照](../../../docs/scenarios/activity-candidate-filter.md#consistent-page) | 区分漏装插件、空候选、无交集、页码越界和两次查询之间下架。可重复读需同一非自动提交事务，不能保证多次请求不变。 |
| 积分榜按名册发分，榜首无资格、已部分到账或发放计划门槛被改 | [按名册审批后续发积分](../../../docs/scenarios/leaderboard-award-cutoff.md#filtered-wallet) | 核对封存门槛、资格来源、原审批与已发布席位，再查逐人流水。未发布先停发。只有席位回执的旧库不直接接入。 |
| 积分榜还要筛资格，名册人数没变却换人或总分没变却改分 | [双清单核对后选席位](../../../docs/scenarios/leaderboard-award-cutoff.md#filtered-release) | 先问名册能否独立核实，再区分资格确认与已到账积分。未确认时停发查因，已发布时核对原回执。只有全榜计分流水时看封榜审批。 |
| 全员参评的排行榜名单已发布，奖励积分部分到账、重发、占错席位或流水丢失 | [排行榜按人发积分](../../../docs/scenarios/leaderboard-award-cutoff.md#points-wallet) | 先核对期次和已发布资格，再逐人查 PostgreSQL 流水和专户余额。手工补发、循环任务领奖、第三方现金发放各有不同的资格或凭据。 |
| 计分流水缺号、封榜后迟到加分、已审批但名单未落库或缓存丢失 | [冻结榜与审批后恢复](../../../docs/scenarios/leaderboard-award-cutoff.md#durable-closure) | 先核对上游截止序号，再区分已封榜、已审批、已生成资格。外部实际到账及上游同步漏报需另查证据。 |
| 重导积分榜覆盖计分或审批号，跨期错发，旧库升级后能否续发 | [排名审批冲突与旧库](../../../docs/scenarios/leaderboard-award-cutoff.md#history-guard) | 先分清缓存缺榜和独立决议缺失。后者先停发、按归档核对。人工补发另查[资格和流水](../../../docs/scenarios/loyalty-grant-reconciliation.md)。 |
| 分页名单本机整批发分中断、重复加分或旧名单未批积分 | [同库积分入账](../../../docs/scenarios/leaderboard-award-cutoff.md#paged-points) | 仅限固定 100 分的同库账本。独立钱包另查逐人发放。 |
| 超百人奖励资格发布中断、删榜后并发恢复或名次错位 | [整批资格恢复](../../../docs/scenarios/leaderboard-award-cutoff.md#paged-publication) | 已有独立审批才能发布，查到账还需钱包证据。 |
| 超百人并列名单同时确认、落选者改分或删榜后查审批 | [分页名单审批回执](../../../docs/scenarios/leaderboard-award-cutoff.md#paged-approval) | 只证明审批决定，不能据此认定积分到账。 |
| 并列第五名跨页、预算差一人或翻页后名次重算 | [冻结榜分页预览](../../../docs/scenarios/leaderboard-award-cutoff.md#paged-cutoff) | 按第 K 人的分数扩同分，先核人数，超预算停止。 |
| 第一名有两人，奖励前三个不同积分档时第四名算不算 | [分数档与比赛名次](../../../docs/scenarios/leaderboard-award-cutoff.md#score-tiers) | 明确按分值才整档选；固定三人或按第三人扩并列另查下行。 |
| 活动积分榜末位同分、固定名额、并列全选、结榜确认重跑 | [排行榜奖励名单](../../../docs/scenarios/leaderboard-award-cutoff.md) | 按分数决定入围，区分按参与先后截窗、月榜翻页和已实际发奖。只确认资格时查本节，积分到账另看逐人发放。 |
| 同分按先到分的会员发奖，消息乱序或已发一部分 | [按权威计分序号核对](../../../docs/scenarios/leaderboard-award-cutoff.md#first-to-score) | 全员正加分用最后一笔确定达分顺序。先参与、数字会员号和最先达分是不同规则。已发一部分时按原批准席位补齐。 |
| 前后 N 次活动参与有人撤销，是否递补、重复参与怎么算、两份闭轮清单不一致 | [活动参与窗口与撤销清单](../../../docs/scenarios/draw-window-candidates.md#cancelled-window) | 按有效次数才递补，固定位置不递补。只算候选，不推断获奖或自动追回。 |
| 活动参与编号取整、序号全齐但成员归错、旧候选名单复核 | [逐笔核对原始参与](../../../docs/scenarios/draw-window-candidates.md#verified-window) | 对照独立原始事件和撤销清单，再截取有效次数。与排行榜同分、商城活动列表过滤和发奖追回分开。 |
| 上游活动候选查空，Wrapper 却返回全部 | [合成活动候选与浏览](../../../docs/scenarios/activity-candidate-filter.md) | 明确区分无筛选、空候选和上游失败；不是发货导出权限或 NULL 排除名单。 |
| 邀请月消费榜新首页从已消费退回待统计，或两个发布任务争锁 | [发布前核对期望版](../../../docs/scenarios/invite-contribution-ranking.md#concurrent-spend-publication) | 新连接取数，锁住现行指针检查原版。固定旧页不更新是正常行为。提交断线的归属问题另查任务回执。 |
| 邀请消费榜提交未收到应答，重试会不会重复发布，旧榜回收后如何核对 | [断线后按任务号查发布回执](../../../docs/scenarios/invite-contribution-ranking.md#publication-receipt) | 同一请求查主库已提交回执。看到新版或旧任务被拒绝都不能证明谁发布的。旧版号仍可核实，已删页面无法靠回执恢复。 |
| 被邀请人实际消费但佣金是零，月度已消费怎么筛 | [邀请列表按实付筛选](../../../docs/scenarios/invite-contribution-ranking.md#monthly-spend-filter) | 消费状态取有效实付，佣金只用于排序；跨页不重另有[固定消费页码](../../../docs/scenarios/invite-contribution-ranking.md#pinned-monthly-spend)，不要套固定实付贡献榜或佣金发放。 |
| 逐笔佣金正确，月结合计或全额取负少几分 | [按分汇总](../../../docs/scenarios/commission-settlement-replay.md#exact-credit-total) | 先查计算精度。部分退款另查原合同与累计已退金额。 |
| 顾客多次部分退款，待结算佣金怎样冲回 | [按原付款累积退款后重算](../../../docs/scenarios/commission-settlement-replay.md#refund-adjustment) | 和退款额度、已发佣金追缴是不同边界；未知渠道结果不冲回，已结算待核对。 |
| 退款和佣金结转竞争，哪边先完成决定转多少 | [原付款行锁与结转顺序](../../../docs/scenarios/commission-settlement-replay.md#refund-release-race) | 同库按原付款锁住后重新计算；已结转只返回核对，不等于已经追缴。 |
| 佣金对账翻页，补录旧日期后既要清单不变又要总数固定 | [固定佣金清单](../../../docs/scenarios/commission-settlement-replay.md) | 区分实时滚动与对账，最大自增 ID 不是提交顺序；不把待发卡算进实发。 |
| 领奖作废仍占唯一键、只查已领取后插入重复 | [已作废的领奖轮](../../../docs/scenarios/repeatable-reward-claim.md#voided-round) | 旧轮保留身份，查询所有状态，不自动补发或换到下一轮；独立发放须另对账。 |
| 支付送积分一条消息有两个会员号、更正成功却没有新消息、待确认为零仍没到账 | [订单积分消息隔离与耗尽恢复](../../../docs/scenarios/paid-order-reward.md#reward-quarantine) | 看原始字段、发布去重号和原流序号。可解析但与账本冲突时查奖励核查表。未付订单到期告警、渠道支付回调和人工补发分别检索。 |
| 送积分逐单都对却疑似混批、重复发布确认指向上批、旧归档没有逐条批号 | [支付奖励核对批号](../../../docs/scenarios/paid-order-reward.md#reward-batch) | 先确认是否单批独占整个区间，再核对原序号上的批次声明。账本匹配不能证明本批已发。合法交错和发布者身份未验证。只查已发未到账转[应奖清单](../../../docs/scenarios/paid-order-reward.md#reward-manifest)。 |
| 已付订单送积分笔数和总额都对却漏人、两单共用发布号、旧区间未见但后来到账 | [独立应奖清单核对](../../../docs/scenarios/paid-order-reward.md#reward-manifest) | 比较预期订单、发布和账本。仅查已发消息看[区间核账](../../../docs/scenarios/paid-order-reward.md#reward-audit)，人工审批补发走[补发对账](../../../docs/scenarios/loyalty-grant-reconciliation.md)。 |
| 支付奖励消息过了保留期，原流和待处理都为零，怎么区别漏发与漏记账 | [积分发布原文归档](../../../docs/scenarios/paid-order-reward.md#reward-archive) | 先问过期前是否有封存区间、独立回执和原应奖明细。没有证据时不能从现有队列倒推，也不据此补分。未付订单的到期提醒归档另查关单场景。 |
| 积分上限通知漏收、同单换号未登记、在途消息缺账、同名流重建后重用旧序号 | [按发布区间核账](../../../docs/scenarios/paid-order-reward.md#reward-audit) | 有可信范围和同代原文才对照订单。待确认归零或未见入账不能作为补发授权。单条坏消息已知序号查隔离恢复，关单提醒归档不等于奖励证据。 |
| 订单已付，送积分重发换号、换人或提交失败 | [订单支付送积分](../../../docs/scenarios/paid-order-reward.md) | 区分同应用登记和跨服务消费。核对一单应奖几次与原始会员、分值。渠道通知入账、人工补发、循环领奖按各自业务身份处理。 |
| 手工补发积分却只有余额、没有流水 | [补发资格和钱包入账](../../../docs/scenarios/loyalty-grant-reconciliation.md) | 查同一资格来源是否同时驱动流水和钱包；不是换领下一轮，也不是按原扣账返还。 |
| 循环领奖卡在待核对、积分请求发出前宕机、两个 Worker 同时补发 | [首发前强停与原号重提](../../../docs/scenarios/repeatable-reward-claim.md#before-send-crash) | 先查原号。404 不能授权重发或[确认撤回](../../../docs/scenarios/repeatable-reward-claim.md#external-authorization-void)。核清未到账、有明确授权和覆盖重试窗口的并发幂等保证后，才重提原意图。 |
| 外部积分已到账但回包丢失，领奖轮次能不能推进 | [先查原发放号再推进](../../../docs/scenarios/repeatable-reward-claim.md#external-result-unknown) | 区分权威确认与暂不可见；不是原轮已作废的补发，也不是进度重复计数。 |
| 循环领奖有流水却没加分、少加积分、历史流水缺入账凭证 | [余额异常与原号恢复](../../../docs/scenarios/repeatable-reward-claim.md#missing-points-account) | 先核实原号和实际增量。未核清不推进、不补发。区分到账丢回包、手工补发批次对账和已作废轮次。 |
| 还没领奖就多解锁一轮、商城和抽赏事件同编号 | [循环任务进度入口](../../../docs/scenarios/repeatable-reward-claim.md) | 区分进度消息重投和用户重复点击；按生产者和任务作用域去重，不能拿奖励轮次唯一键防止进度误算。 |
| 同一商品刷新两台网关都 HIT 却交替报新旧价，怎样拦住缺版、同版错价并回滚 | [双网关公开价预检与切换](../../../docs/scenarios/box-list-price-view.md#public-cache-pool) | 先比对节点和选版。不同节点各自定版，查入口与逐台回源。若是同一节点同键已命中新价后回退，查[锁龄与晚写](../../../docs/scenarios/box-list-price-view.md#public-cache-lock-age)。 |
| 游客未传会员参数却显示会员零元价，地址带重复报价档 | [核对旧查价入口与回包](../../../docs/scenarios/box-list-price-view.md#legacy-quote-scope) | 先区分上游单价接口和分档接口，不能靠金额猜测会员资格。 |
| 两个公开价入口各自发版、已切版却有旧请求晚到，或版本库被锁能否读热缓存 | [公开价双入口逐请求选版](../../../docs/scenarios/box-list-price-view.md#public-cache-entries) | 先按入口区分已定版的在途请求和提交后的新读。同机读同一份 SQLite，每次命中也要取当前版。跨入口选版不能保证全局只回源一次。 |
| 预检已通过，空缓存填入同一版的错误公开价，源站修好仍命中错价 | [公开价冷读核验](../../../docs/scenarios/box-list-price-view.md#public-cache-refill) | 对齐入口选版与快照号，再比商品及金额。逐次核验只拦截新回源，不能修已命中的错价。会员折扣与结算不走此路径。 |
| 商品已经命中新价，慢请求返回又命中旧价，重载网关也没用 | [公开价锁龄与换版](../../../docs/scenarios/box-list-price-view.md#public-cache-lock-age) | 确认同一网关和键有过新价 HIT。只有 MISS 先查[等锁超时](../../../docs/scenarios/box-list-price-view.md#public-cache-lock-timeout)。版本同时控制键与源站，会员价另分范围。 |
| 改价后旧游标还在用，刚查过版本又为什么读到新版价格 | [JDBC 续页代号与行同快照](../../../docs/scenarios/box-list-price-view.md#versioned-price-cursor) | 同库原子更新，短事务读同一快照，旧游标请重刷；不是固定旧清单或真实 HTTP 的游标签名。 |
| 复制 SKU 为礼品、预览后改价又改回、重复确认或复制中途等锁 | [按预览核对并整批复制](../../../docs/scenarios/catalog-sku-copy-identity.md#reviewed-copy) | 先确认是否接受写入时的最新价。复制按租户和原编号选择，只有预览仍有效才写入。推荐页价格回退见下一行，商品分类复核见[类目审批](../../../docs/scenarios/catalog-category-approval.md)。 |
| 离线仓库重连后旧价格包晚到，同版价格冲突 | [终端整版导入](../../../docs/scenarios/catalog-sku-price-publication.md#offline-release) | 先确认是完整价表还是增量。在线页面过期回填另查版本缓存。 |
| 恢复备份后本地价格齐全但版本旧，或终端已装未批准新版 | [按退货单批准版核价](../../../docs/scenarios/catalog-sku-price-publication.md#restored-quote) | 在读事务内核对独立清单。指针缺失先停导入，不能按最高键猜当前版。 |
| 离线价库重开，明细还在却找不到生效版 | [非空库缺指针](../../../docs/scenarios/catalog-sku-price-publication.md#missing-active) | 先停导入，按独立清单核价。整库回档另需可信版本下限。 |
| 商城改价清缓存后又显示旧价、未定价，或下架后仍有价 | [推荐页版本缓存](../../../docs/scenarios/catalog-sku-price-publication.md#price-cache) | 先核对主库聚合和 Java 空值。库里正确、旧查询晚写缓存时按列表版本读。会员券价另看访客视图，提交订单要重新核价。 |
| HTTP 报价请求期间时钟后退，过期价或缺价仍被缓存 | [请求中回拨](../../../docs/scenarios/catalog-sku-price-publication.md#price-inflight-rollback) | 先确认请求开始时墙钟可信，扣除单调耗时。 |
| 限时商品价回源晚到、命中过期或缺价比促销开始时间更长 | [公开价交付检查](../../../docs/scenarios/catalog-sku-price-publication.md#timed-price) | 先问来源是否提供截止时刻、是否允许提前改价。无提前改价才可按截止复用。多件商品要同版查批量补价，运费询价超时查承运商。 |
| 列表只补查缺失 SKU，A 旧 B 新、撤价显示免费或只返回半页 | [整批复核公开版号](../../../docs/scenarios/catalog-sku-price-publication.md#bulk-price-version) | 区分缓存命中与补查。连续换版停止交付，缺行不能算零价。下单确认和会员报价另查。 |
| 数据库先捞一页，再改成会员价，低价箱子为什么不在首页 | [MySQL 有效价全局排序](../../../docs/scenarios/box-list-price-view.md#mysql-price-page) | 同价靠稳定 ID；变价可跨游标移动，短事务快照不等于跨 HTTP 固定清单。 |
| 退出后同一列表地址仍显示上一位会员的价，旧标记会不会返回 304 | [个性列表响应](../../../docs/scenarios/box-list-price-view.md#http-personalized-response) | 先验证身份切换、实际响应体与缓存指令；JDK 回环没有联调真实缓存或会话系统。 |
| 盲盒列表游客显示零元，登录后价格和排序不一致 | [访客价格视图](../../../docs/scenarios/box-list-price-view.md) | 缺券与真零不同；列表排序用同一结果，别拿它当限品优惠券门槛、核销或实付统计。 |
| 箱子归因日结已核对，金额没变却从搜索变成首页 | [核对后补写与归因重放](../../../docs/scenarios/box-visit-sales-scope.md#checked-attribution) | 看清单范围和来源版本能否继续写入。缺清单不能定稿，版本只读可重查，小批次还可直接用已核对的行。分类变化和转化率另判。 |
| 箱子改分类会不会把历史订单移到别的类别 | [箱子分类口径](../../../docs/scenarios/box-visit-sales-scope.md) | 分开当前目录和下单时类别；先匹配完整区间再筛，缺失/重叠单列。不是访问归因，也不改报表日期。 |
| 箱子发布后进程中断、换版补旧审计、两次补扫抢同一条、同版奖品冲突 | [原版待办与审计恢复](../../../docs/scenarios/box-gift-transaction-boundary.md#recover-audit) | 要求事先保存原版内容、同库且允许乱序。只查回调内提交见下一行。不能仅靠最新奖品补历史，未验跨服务送达。 |
| 箱子发布成功，AFTER_COMMIT 插入返回 1 但审计查不到 | [提交后审计如何落库](../../../docs/scenarios/box-gift-transaction-boundary.md#after-commit-audit) | 判别要求一起提交、独立提交或可靠待发；与 REQUIRES_NEW 取连接卡住、多数据源不是同一问题。 |
| 并发箱子发布占满 Hikari，REQUIRES_NEW 取连接超时 | [核对池等待、事务边界和落库结果](../../../docs/scenarios/box-gift-transaction-boundary.md#pool-acquisition) | 先分辨建事务等待和 SQL 行锁；固定两线程的小池实测不是生产容量建议。 |
| 箱子发布失败奖品还在、接口 REQUIRES_NEW 查询读旧配置 | [奖品事务边界](../../../docs/scenarios/box-gift-transaction-boundary.md) | 代理调用可开启新连接，自调用不拦截；需要原子发布用同库 REQUIRED，不是埋点归因或受检异常规则。 |
| 首页趋势缺了一天、总数相同却漏掉撤销，能否补零 | [访问清单对账与补零](../../../docs/scenarios/visit-pv-uv.md#coverage-gate) | 先问来源是否独立结算，核对整批版本后才补零。无证据时保留旧版。来源与接收端同时漏报无法由本例发现。 |
| 首页同一埋点同版出现两个页面或身份，刷新失败后怎样恢复 | [ClickHouse 冲突检查与批次发布](../../../docs/scenarios/visit-pv-uv.md#revision-conflict) | 先区分同版冲突、原样重投和有权威新版本的纠正。按完整输入判断能否发布，MySQL 唯一键旧快照是另一条写入路径。 |
| ClickHouse 埋点修正改日期、改页面或撤销后，旧物化视图的 UV 还在 | [完整当前事实重算](../../../docs/scenarios/visit-pv-uv.md#revision-rollup) | 日期、页面和有效性不能先筛；区别确认纠错和原样重投、后来登录，已验单节点整批切换，分区增量重建未验。 |
| 首页埋点已经写入，原样重投时唯一键重复但旧快照查不到 | [按原事件当前读](../../../docs/scenarios/visit-pv-uv.md#retry-current-read) | 不是按人或按显示名称去重；旧快照不可用于判重比对，不换 ID 或改写原访问。 |
| 同名功能要排在一起、多个入口都叫背包或使用相同功能号 | [同名功能排序或合并](../../../docs/scenarios/visit-pv-uv.md#function-scope) | 默认只按名称排序。不按名称、功能号合并；确认等价、动作范围与会员 ID 后才从明细重算 UV。箱子详情点错行则查箱子标识。 |
| 同名箱子详情点第二行却查到第一行、长编号点击找错记录 | [箱子编号精度](../../../docs/scenarios/box-visit-sales-scope.md) | 先看原始 JSON 与回传筛选；字符串标识从发送端保护，不把功能名当唯一键，不先改访问归因。 |
| 商品库存写入报错，原始表已有行而物化视图目标表没变，或补了一片后总数相等 | [逐片查漏与库存补写](../../../docs/scenarios/clickhouse-product-current-version.md#projection-repair) | 先确认两片原始输入齐全、同一截止点、已停写且只有一个修复者。全局总数和本地逐项一致性分开查。未验证在线跨片原子修复。 |
| 库存同版在售和删除矛盾，合并后不再报冲突，或标记异常却显示在售 | [保留事件复核同版冲突](../../../docs/scenarios/clickhouse-product-current-version.md#retained-stock-evidence) | 核对原始事件是否仍可读。待核的 SKU 阻止发布完整总数。缺少全部原始来源时不能还原被替换的行。 |
| ClickHouse FINAL 报错，或仍看到旧库存和删除前商品 | [跨分片商品当前版本](../../../docs/scenarios/clickhouse-product-current-version.md) | 先核本地引擎、ORDER BY、实际分片路由；与箱子历史分类和 Redis 读侧缓存分开。 |
| 库存表换账号后少算，分片都在线且没有冲突，或者报表遇 158、396 | [全量报表与查询限额](../../../docs/scenarios/clickhouse-product-current-version.md#report-limits) | 核对超限策略、独立 SKU 版本清单和同一水位。原始表与目标表本身不一致时先看[逐片修复](../../../docs/scenarios/clickhouse-product-current-version.md#projection-repair)。 |
| Redis 挂了要不要重新登录、连接正常但鉴权超时、退出失败怎么办 | [登录会话故障与恢复](../../../docs/scenarios/login-session-availability.md) · [超时与查空](../../../docs/scenarios/login-session-availability.md#read-timeout) | 按登录、鉴权、退出区分处理。发货 Worker 的 Redis Streams 超时另查[任务重领](../../../docs/scenarios/shipment-task-lease-recovery.md)。Spring 停库与 Python 读取超时各有独立的验证范围。 |
| 退出成功后恢复旧快照，能否让另一台设备继续登录 | [已退出会话与旧 RDB](../../../docs/scenarios/login-session-availability.md#stale-rdb) | 核对快照和撤销时间。单机当前表能逐会话核对，两库一起回退仍会放行。区分查空、存储异常与页面缓存。 |
| 登录退出收到 204，切主后旧凭据又能登录，或切换后新登录消失 | [Sentinel 切主与会话撤销](../../../docs/scenarios/login-session-availability.md#sentinel-failover) | 先核实是新主缺少删除还是缺少创建。查同机当前表、客户端实际连接和旧键有效期。未测多主机各自持表时的撤销同步。单连接响应丢失则查[响应丢失](../../../docs/scenarios/login-session-availability.md#response-loss)。 |
| 三个哨兵只剩一个还能登录，停主后却一直 503，降低 quorum 有用吗 | [丢失多数与恢复第二票](../../../docs/scenarios/login-session-availability.md#sentinel-quorum) | 先分清主库可写、客观下线、选举授权和应用恢复。三台只剩一票，门槛设 1 仍不能自动切主。恢复后按原令牌补偿退出。未验证多主机撤销同步。 |
| Spring Session 读 Redis 失败，怎么不误退出或清登录 Cookie | [会话存储故障边界](../../../docs/scenarios/login-session-availability.md) | 看 Servlet 过滤器的顺序和是否已提交响应；实测 Tomcat，不宣称是 Boot/Security 的默认行为。 |
| 关单告警处理器离线、事后建流、读取告警找不到原消息 | [关单告警留存与核查](../../../docs/scenarios/order-unpaid-timeout.md#advisory-store) | 只查已留存的事件。正文缺失不能推断订单号，按订单表补扫。独立的工单方案见下行。未测自动死信重投或集群掉电。 |
| 关单告警建工单时退出、处理进度被重投覆盖或同名流重建串单 | [工单落库后确认](../../../docs/scenarios/order-unpaid-timeout.md#incident-ticket) | 按可信来源与事件 ID 去重，核对原始字节。流身份未知不关联订单，工单不触发关单或归还库存。 |
| 关单告警缺少 ID 或无法解析，重投挡住后续工单 | [按归档位置留证](../../../docs/scenarios/order-unpaid-timeout.md#unidentified-alert) | 仅在来源可信、归档流名永不复用且允许稍后复核时启用。写入失败或原文不符仍不确认。不能按正文去重或自动绑定订单。 |
| 关单告警的归档流沿用原名、新坏消息已显示处理完或旧消费者迟到确认 | [同名归档换代与消费者隔离](../../../docs/scenarios/order-unpaid-timeout.md#archive-generation) | 核对预登记来源、归档标签及创建时间，分代绑定消费者。无原始登记或同身份克隆不能自动区分。若重建的是原到期流，回到[工单关联边界](../../../docs/scenarios/order-unpaid-timeout.md#incident-ticket)。 |
| 关单告警同号异文、隔离写入失败，第一条挡住后面的工单 | [冲突留证与恢复投递](../../../docs/scenarios/order-unpaid-timeout.md#ticket-conflict) | 仅当来源可信、事件可识别且允许稍后裁决时启用。原文都已保存并核实再确认。无 ID 的坏消息不能套用，也不能据此关单。 |
| 订单到期提醒指向甲单，正文却写乙单或带前导零 | [关单提醒的订单号核对](../../../docs/scenarios/order-unpaid-timeout.md#wakeup-identity) | 先分清唤醒消息和耗尽告警。拒绝用歧义提醒选择订单，独立查到期且仍待付的订单。 |
| JetStream 重投耗尽、待确认归零，订单还是未付款 | [消费者上限与订单补扫](../../../docs/scenarios/order-unpaid-timeout.md#max-deliver-scan) | 不是 Redis 裁剪、自动死信或支付终态；补扫以 MySQL 为准，恢复后仍走原条件关单。 |
| 未付核查入队后确认付款、改绑交易，旧分类仍显示未付 | [关闭通知核查失效](../../../docs/scenarios/payment-notify-idempotency.md#order-review-change) | 识别的是对账表旧结论。同库更新可将它转交人工，旧 WAL 快照需重读。未验证跨库撤回已领取的任务。 |
| 新事务重查已付仍显示未付、订单整行覆盖、同步抢走另一单交易号 | [订单同步覆盖](../../../docs/scenarios/payment-notify-idempotency.md#order-sync-replace) | 先区分旧读快照与 REPLACE 绕过更新。核对两张订单及其交易号。不能靠现存交易号还原已丢订单，也不能据此退款。 |
| 正在关单的节点退出、同伴接管、在途记录没了仍占库存 | [Quartz 集群接管和补扫](../../../docs/scenarios/order-unpaid-timeout.md#quartz-peer-recovery) | 共享 JDBCJobStore 且有存活节点。若只有原服务重启，见[单节点恢复](../../../docs/scenarios/order-unpaid-timeout.md#quartz-jdbc-close-recovery)。还未执行就错过计划则查[触发策略](../../../docs/scenarios/order-unpaid-timeout.md#quartz-misfire-close)。 |
| 关单死锁 40P01、回滚后付款或连续冲突挡住后续订单 | [PostgreSQL 整单重试和补扫](../../../docs/scenarios/order-unpaid-timeout.md#pg-deadlock) | 只在事务确认回滚后重做关单。锁超时 55P03 直接延后，区别于下单扣库存、关单已提交却缺库存和渠道迟到扣款。 |
| 未付款订单到期，预留行数对但货不对、凭据缺失或补缺时撞上付款 | [按原预留凭据核对](../../../docs/scenarios/order-unpaid-timeout.md#pg-hold-receipt) | 先区分下单扣库与关单归还。须有独立实际占用凭据且未释放才考虑补缺。付款结果不明先查[支付对账](../../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)，下单时扣错另查[结算扣库](../../../docs/scenarios/checkout-stock-reservation.md)。 |
| 未付款订单商品顺序相反、同品多行或第二件被锁，会不会只还一件 | [PostgreSQL 多商品整单关单](../../../docs/scenarios/order-unpaid-timeout.md#pg-multi-sku) | 同库、预留冻结才按本单汇总并统一顺序归还。已经部分释放先核对账实，不能照例重加。已付款退货查[部分退款](../../../docs/scenarios/partial-refund-budget.md)。 |
| 扫描到期未付款订单，前百单都在等库存锁、整页没关掉一单或多单同时还同一 SKU | [PostgreSQL 逐单回滚和翻页补扫](../../../docs/scenarios/order-unpaid-timeout.md#pg-shared-stock) | PostgreSQL 每单一个 SKU，同库按最后候选续读。MySQL 多工作进程见[跳过订单锁](../../../docs/scenarios/order-unpaid-timeout.md#mysql-parallel-close)。不涵盖跨库或渠道退款。 |
| 关闭原因还在查，已核实原单少一分或币种不一致 | [原单证据冲突](../../../docs/scenarios/payment-notify-idempotency.md#partial-close) | 核对同笔原金额，不能用部分退款额替代 |
| 商城订单未支付、到期怎么关单 | [未付款关单](../../../docs/scenarios/order-unpaid-timeout.md) | 若已经真实扣款或只拿到支付宝 `TRADE_CLOSED`，先查[闭单与退款对账](../../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)，不能用本地关单推断未扣款。 |
| 面单上的两个仓库截成同名、中文仓名超长或组合表情被切开 | [制单前按字节保留仓码与完整字素](../../../docs/scenarios/shipment-label-title.md) | 先问字段编码和仓码是否允许展示。文件长度限制与打印宽度另查。 |
| 已开单，下载面单卡在 200、同号换版或两个工位重复点下载 | [面单下载与待打印入队](../../../docs/scenarios/shipment-label-download.md) | 先查是否已签发。只查小文件收齐看 JDK。要拦旧版并去重，先问能否取得可信签发清单。创建无回包查原引用，已送打印机无回执需查设备，库内未验出纸。 |
| 面单已入队，工位争抢、换版时正在领取、领取工位失联想补打 | [领取和换版](../../../docs/scenarios/shipment-label-download.md#claim) | 先分清入队、领取与出纸。已领取时不再返回正文，查原作业。[普通发货任务重领](../../../docs/scenarios/shipment-task-lease-recovery.md)无法收回工位手里的文件。 |
| 发送快递创建请求期间 Worker 被杀，重启后第一次查空 | [持久意图和原引用恢复](../../../docs/scenarios/carrier-create-unknown.md#worker-killed) | 查空不代表未创建，也不能因本地任务重新领取而换号。跨主机或真实承运渠道尚未联调。 |
| 快递复查回执已在 SQLite，发消息前退出、两个进程同时接手或绑定写库失败 | [按原位置恢复发布](../../../docs/scenarios/carrier-create-unknown.md#saved-before-send) | 先确认原始字节和计划已提交，物理流与主题从不复用。未发时才按原条件争取同一个位置。消息被删、别票占位或原文未保存时先暂停。创建运单请求本身中断要查原单。 |
| 快递复查已入流，发布端没收到 PubAck，能拿最新一条补绑吗 | [按发布计划核对原位置](../../../docs/scenarios/carrier-create-unknown.md#lost-puback) | 先问发送前是否固定预期末序号、编号与原文。原位置被抢或证据不全时暂停。已有绑定但收件未确认走重投。库存下架另查[商品版本](../../../docs/scenarios/stock-display-out-of-order.md#jetstream-lost-puback)。 |
| 第二份运单回执还没进收件箱，或已收件却未确认消息 | [运单复查重投](../../../docs/scenarios/carrier-create-unknown.md#receipt-redelivery) | 先问原回执是否已持久发布、是否预登记了复查。消息未发布且无副本时无法原样重投，消息已确认也不能解除整票核查。 |
| 复查快递甲票却返回乙票引用，反复投递卡住其他票 | [错票隔离与后续收件](../../../docs/scenarios/carrier-create-unknown.md#wrong-ticket) | 核对发布绑定和正文引用。错引用先保存原文再确认消息，原票保持暂停。引用相同但主单不同走[冲突核查](../../../docs/scenarios/carrier-create-unknown.md#conflict-review)。未绑定、证据不一致或保存失败时不确认。 |
| 查单回执缺主单、只有子单，或 JSON 截断、字段重名，下一票一直等 | [坏回执留证与后续收件](../../../docs/scenarios/carrier-create-unknown.md#malformed-receipt) | 先确认原票能否唯一定位、发布前字节是否一致、两票能否分开处理。另一票有相同发布计划也要暂停。隔离后仍需人工核查。 |
| 查单回执已收到，记录冲突之前就崩溃，是否还得再查一次 | [承运回执收件箱](../../../docs/scenarios/carrier-create-unknown.md#receipt-inbox) | 已收件先重放本票积压。首次收件失败仍需重投或核查。别把[发货出站事件](../../../docs/scenarios/shipment-outbox-event.md)当作查单回执。 |
| 旧备份覆盖主单、已创建运单的任务回到待创建，或消息已确认但本地业务表显示另一张运单 | [核对快递意图与原回执](../../../docs/scenarios/carrier-create-unknown.md#intent-recovery) | 收件箱已有匹配却与业务表矛盾，暂停本票。只有真正未知且无矛盾时才按原引用查单。整套凭据一起回退仍需外部对账。 |
| 同一承运引用查出不同运单，进程重启后能否继续发货 | [冲突回执与待核查](../../../docs/scenarios/carrier-create-unknown.md#conflict-review) | 已收到两份矛盾回执时暂停核查。若冲突来自供应商表格，查[发货文件导入](../../../docs/scenarios/shipment-file-import.md)。若争议是旧 Worker 的回写资格，查[发货任务重领](../../../docs/scenarios/shipment-task-lease-recovery.md)。 |
| 已退件数与累计金额不符，下笔多一分或意外变零 | [按件退款先核累计值](../../../docs/scenarios/partial-refund-budget.md#h2-refund-basis) | 仅适用于同一均摊规则。核对一致后确实分到零分的，才走退件验收。 |
| 别的商品行退款未知，零分退件能否验收，最后一分钱还能不能退 | [H2 共享付款额度](../../../docs/scenarios/partial-refund-budget.md#h2-shared-payment) | 按行验收，现金占额要合并同一付款的已成功和未决明细。区分付款锁超时和渠道失败。已有 MySQL 时见[按原付款锁验收](../../../docs/scenarios/partial-refund-budget.md#mysql-zero-return)。 |
| 一张售后单同时有已退、处理中和拒绝，两个子单金额还一样 | [H2 整单冻结后分笔核账](../../../docs/scenarios/partial-refund-budget.md#h2-split) | 仅限每行有固定子号和独立可信结果。失败只释放本行，未知继续占额。只给累计金额不能推断哪行成功，跨库自动补偿未验。 |
| 分笔退款入账时进程强停、子号清单丢失、待查为空能否认定全退 | [按原付款和批号重读全部子单](../../../docs/scenarios/partial-refund-budget.md#h2-split-crash) | 要有完整的 H2 明细。只查未决，失败仍留在原单。区别于单行冻结丢失及首发请求去向不明。 |
| 分笔退款迁移后没有待查、两笔同额子号对调 | [对照原审批逐行核对退款子号](../../../docs/scenarios/partial-refund-budget.md#split-identity) | 先确认有独立原始清单。缺行不能认定全退，清单匹配也不能证明渠道到账。 |
| 一张售后单退两行，余额差一分或结算第二行出错，会只记一半吗 | [H2 多行合并申请](../../../docs/scenarios/partial-refund-budget.md#h2-batch) | 同一付款、每行都是正额、整单只有一个终态。按固定行序再锁付款，整批冻结与统一结算分别提交。真实渠道部分成功、跨库补偿留缺口。 |
| 一分买三件，退两件算出零分，如何验收、拒收或核对最后一分钱 | [单行零分退件](../../../docs/scenarios/partial-refund-budget.md#zero-cash-return) | 试算看 JDK，单行记件看 H2。正额退款成功和零分验收分开。MySQL 有独立的[同库零分验收](../../../docs/scenarios/partial-refund-budget.md#mysql-zero-return)。 |
| MySQL 零分拒收后重申、退件和现金撞号、末件尾差，或 Python 开 -O 后退款返回成功仍冻结 | [MySQL 退件与现金核账](../../../docs/scenarios/partial-refund-budget.md#mysql-zero-return) | 核对付款、申请、行、件数和凭证。零分不建渠道任务。若实扣结果未知，保留额度查原号。未联调真实仓储验签。 |
| 按件退款冻结报错仍占额，或结算时申请改成功、订单行没入账，能重试吗 | [单行退款本地事务](../../../docs/scenarios/partial-refund-budget.md#h2-transaction) | 区分冻结未提交和已冻结后结算失败。此处用 H2 内存库验回滚，渠道未知仍查原号，多行共用付款另需总额控制。 |
| 部分退款 JDBC 提交断线报 90067，冻结或结算生效了吗 | [断线后换连接按原号核账](../../../docs/scenarios/partial-refund-budget.md#h2-commit-cut) | 同一错误可能对应提交前态或后态。先核对申请和订单行，再查原渠道结果。区分本地事务断连、JVM 强停和外部退款 HTTP 失联。 |
| 单行退款提交后强停，重启找不到冻结或结算又变回未决 | [H2 文件库强停核账](../../../docs/scenarios/partial-refund-budget.md#h2-crash) | 先查原号。默认延迟可能丢最后写入。仅测提交前及返回后被杀，不推断提交内部故障、掉电或渠道是否已收。 |
| 退款首发 Worker 被杀了，不确定发没发，能否补发或释放额度 | [退款首发强停](../../../docs/scenarios/partial-refund-budget.md#dispatch-crash) | 首发准入已经提交就查原号；本地未决不能区分未发与已收，不把 404 当终态。 |
| 两笔兑换同时撤销，流水都在但钱包少了 | [同钱包返还累加](../../../docs/scenarios/wallet-redemption-reversal.md#shared-balance) | 原扣账去重不是余额并发控制；同库流水与行内累加一起提交。 |
| 多次查不到退款，能释放原占额继续处理别的退款吗 | [查单退避与转人工](../../../docs/scenarios/partial-refund-budget.md#dispatch-retry) | 退出自动查询不算拒绝；继续占额，只有同号匹配终态能变账。 |
| BuildKit 索引多出 unknown/unknown，或 ARM 证明缺失影响 amd64 交接 | [核对每个平台与随附证明](../../../docs/scenarios/registry-image-platform.md#buildkit-pairs) | 先确认扁平索引与逐平台交付约定，核对描述符和声明内所有 subject。只证明结构对应。无标记分支仍需复核，不能靠忽略未知平台放行。 |
| 部署标签指到批次报告，config 仍是 amd64，或镜像清单带 artifactType、subject | [复核交付制品用途](../../../docs/scenarios/registry-image-platform.md#artifact-review) | 先核准发布记录和镜像摘要。关联声明不能证明内容是报告。只查所选平台可能看不到其他分支正文，需整份核对时用全树模式。无标记内容识别、构建证明验真均未验证。 |
| 镜像清单能读，层下载却报 404，或重新压缩后旧版仍拉不到 | [核对所选镜像的层](../../../docs/scenarios/registry-image-platform.md#selected-layers) | 先区分索引分支、层文件与入口执行。对层按原根摘要核对存储字节和有序 DiffID。全树查元数据，每个平台另查其层。[小型 zstd 层](../../../docs/scenarios/registry-image-platform.md#selected-zstd-layers)已验，大层和云端启动待验。 |
| 上线前要查完多层镜像索引、两个 amd64 路径是否同一份，或另一分支清理后 404 | [固定根摘要逐层核对](../../../docs/scenarios/registry-image-platform.md#tree-audit) | 比较匹配路径数和不同 manifest 数。有分支丢失就暂停，恢复后按原根摘要重查。元数据唯一仍需验证节点实际拉取与启动。 |
| 镜像外层没写 amd64，内层查得到，或直接匹配旁边还有没标平台的分支 | [嵌套索引与缺平台字段](../../../docs/scenarios/registry-image-platform.md#unresolved-platform) | 未解析分支不能推断平台缺失或唯一匹配。先按摘要核对。叶子可读也不保证运行时能从原 tag 选中。 |
| Mac 拉到 arm64，但 ACK 要 amd64；问目标仓库架构或镜像 TAR | [目标仓库镜像架构](../../../docs/scenarios/registry-image-platform.md) | 节点与目标 registry 分别验；EOF 不是缺架构；OSS 归档不是 registry，更不是 OpenSearch 索引快照。 |
| Java 构建下载 Maven 403、已预置 ZIP，或离线验收缺插件和测试报告 | [构建机使用批准的原包](../../../docs/scenarios/java-ci-maven-bootstrap.md#approved-zip) | 区分拒绝访问、插件缺失和测试已执行。403 不自动转归档，原包不含全部项目依赖。 |
| Java CI 缓存命中但 Maven Central 一直 429，或归档 HTTP 200 后 ZIP 未下完 | [发行包限流的同版本归档回退](../../../docs/scenarios/java-ci-maven-bootstrap.md#central-429-archive) | 只适用标准 Maven 3 发行包下载；不替代项目依赖镜像，也不绕过摘要。 |
| Java CI 红了，Maven Wrapper 下载或验包失败 | [分开诊断 Wrapper、Maven 和测试](../../../docs/scenarios/java-ci-maven-bootstrap.md) | 未启动 Maven 不能称为测试失败；查发行包 URL 与固定摘要，冷启动用独立目录。 |
| 同一账号中午换绑、访客数相同但 D30 少人、回访一条双匹配一条漏匹配 | [按访问时点核准会员](../../../docs/scenarios/signup-cohort-retention.md#visit-time-owner) | 要有可信的发生时间及核准区间。不能拿日末归属补造证据。只改注册日见[注册快照](../../../docs/scenarios/signup-cohort-retention.md#signup-version)，全站首付的合并与拆回另查[首付历史](../../../docs/scenarios/first-payment-cohort.md#identity-history)。 |
| D30 两端账号重号、同人多号、网页漏映射或更正整版稳定的账号归属 | [按来源核对会员身份](../../../docs/scenarios/signup-cohort-retention.md#account-map) | 需可信的归属表和原访问版。只改注册日走注册快照，缺交或迟交看[分端到件](../../../docs/scenarios/signup-cohort-retention.md#two-source-retention)。全站首付看[首次付费](../../../docs/scenarios/first-payment-cohort.md)。 |
| 更正注册日、补录或撤人后重算第 N 天留存，想复核旧版 | [注册快照换版](../../../docs/scenarios/signup-cohort-retention.md#signup-version) | 对齐注册名单版本、访问版本和发布号。按首付人数统计另查首付日报。跨端身份必须已打通。 |
| 留存早晚报不同、同日补交、发布号重试或冲突 | [复核留存发布](../../../docs/scenarios/signup-cohort-retention.md#published-retention) | 按发布号查当时的分母与文件清单。只查当前进度见下一行。未保存的历史时刻无法反推，不能从收件日期推断看板送达。 |
| 补了历史访问，迟到首访和回流付费合计重复、漏人，或查旧版谁改了列 | [同一快照核对两类付费](../../../docs/scenarios/dormant-user-return-payment.md#paired-release) | 先判断是第一次访问还是沉默后回来。找第一笔历史实收去[首付](../../../docs/scenarios/first-payment-cohort.md)，问注册第 N 天是否回来查[留存](../../../docs/scenarios/signup-cohort-retention.md)。 |
| App、网页访问没交齐，注册第 N 天回访跨端重复或全是 0% | [注册队列留存](../../../docs/scenarios/signup-cohort-retention.md#two-source-retention) | 精确目标日看同版两端的交付和会员去重。[累计 LTV](../../../docs/scenarios/signup-payment-ltv.md)核对连续付款窗口，[访问 UV](../../../docs/scenarios/visit-pv-uv.md)不以注册队列为分母。未验跨端身份自动合并。 |
| 小程序上线、网页正式停采或采集排期有空档，D30 还要等几端 | [留存来源有效期](../../../docs/scenarios/signup-cohort-retention.md#source-calendar) | 先问是正式停采还是临时故障。按注册日加 N 查应交名单，缺端或无排期不计分母。已到的停采端文件不能代替缺交。真实跨端会员身份映射未验证。 |
| 商城与抽赏同时首付，拆分新增比全站多 | [按首付时刻互斥归属](../../../docs/scenarios/first-payment-cohort.md#first-product-tie) | 区分各品类独立拉新与全站构成。跨品类并列待核。 |
| 两个补录作业改同会员首付日，怎样记影响日期和覆盖零人数 | [并发首付补录](../../../docs/scenarios/first-payment-cohort.md#incremental-impact) | 锁会员、同事务记录旧日和新日；只追加合格付款，不把冲回退款或原地更正当补录，也不声称已验证报表作业。 |
| 补录和撤销同时改首付，怎样避免最后一条写覆盖 | [同会员争锁的两种顺序](../../../docs/scenarios/first-payment-cohort.md#append-void-interleave) | 两边先共享会员锁再重算，可能登记不同日期；按最终事实覆盖汇总，不按日志条数加减。 |
| 原首付其实无效，撤销后首付应该后移还是消失 | [撤销错误首付事实](../../../docs/scenarios/first-payment-cohort.md#void-first-fact) | 暂不把退款当无效支付；对剩余历史重新求最早，登记新旧日期及零值。 |
| 补录又撤销，如何按当时资料重算首付日报 | [首付按批次复核](../../../docs/scenarios/first-payment-cohort.md#void-as-of) | 同批号限制付款和撤销，再求全历史首付。先确认资料是否封存、维表是否固定。要证明当时看板显示值还需发布和展示记录。 |
| 作废后首付人数对但品类反了，付款号 007 错撤成 7，或更正字典改值仍重放 | [首付作废明细与审批配对](../../../docs/scenarios/first-payment-cohort.md#void-keys) | 检查原付款号、会员和批次，外键通过也可能撤错。这里只更正报表事实，实际退钱另看[部分退款](../../../docs/scenarios/partial-refund-budget.md)。 |
| 注册日补录或改早，如何按当时资料重算首付日报中的当日注册付费人数 | [注册日按批复核](../../../docs/scenarios/first-payment-cohort.md#signup-history) | 核对人数时先确认初始快照与更正是否保留。人均金额查[新客 LTV](../../../docs/scenarios/signup-payment-ltv.md)，回访比例查[留存](../../../docs/scenarios/signup-cohort-retention.md)。归属变更看下一行。 |
| 只有一笔付款挂错会员，更正后首付少算、改回原号后旧指令又到、合并时转单后拆回 | [按批更正单笔归属](../../../docs/scenarios/first-payment-cohort.md#payment-owner) | 先问付款是否有效、变更涉及哪几笔。有效的单笔按原付款号和归属修订号核对。整号合并见下行，无效事实查[作废](../../../docs/scenarios/first-payment-cohort.md#void-keys)。 |
| 老账号上月付过、新号本月首买商城，会员合并或拆回后重算新增 | [首付按当时归属复核](../../../docs/scenarios/first-payment-cohort.md#identity-history) | 先区分账号与人。需原始账号和已确认的直接归属。按整号追溯重算，不推断同一人，也不能从合并后的总数还原原单。 |
| 首付日报旧任务覆盖补录后的新版，或旧日归零后重新冒出来 | [首付日报发布](../../../docs/scenarios/first-payment-cohort.md#publish-generation) | 同库一致快照与发布代次校验，输出可固定旧版；不是佣金分页或实际 BI 认证。 |
| 昨天和今天都付款，近七日算几人、同日多单算不算复购、缺报能否补零 | [滚动买家与跨日复购](../../../docs/scenarios/daily-sales-day-boundary.md#rolling-buyers) | 先分清订单数与付款日数。首付需完整历史，访问人数去重查首页。 |
| 同日退款先于实付或与实付同刻，七日净买家怎么出 | [核对原单与退款时刻](../../../docs/scenarios/daily-sales-day-boundary.md#same-day-clock) | 看七日滚动窗口时查这里。按注册批次统计净收入看新客 LTV。 |
| 第二次购买后来退清，七日复购还算吗，缺一天退款数据怎么办 | [七日净买家](../../../docs/scenarios/daily-sales-day-boundary.md#net-rolling-buyers) | 固定付款窗口，区分逐日日末与统一复核。按原单扣除成功退款。退款缺报暂停净指标，资金流出、退款申请额度及新客 LTV 另查。 |
| 收款日报少一天、缺日能否补零、换表恢复时清单变了 | [逐日封账与缺日拒发](../../../docs/scenarios/daily-sales-day-boundary.md#payment-coverage) | 先核对独立预定日期和修订内容。已确认零笔才补零。缺修订、跨来源重复、时区切日和退款分属不同问题。 |
| 已识别同一笔实付，重投后总额多了、改付款人后人数错了，或更正日报换表时退出 | [支付日报重建与恢复](../../../docs/scenarios/daily-sales-day-boundary.md#payment-rebuild) | 先核权威版本，再算日期、渠道和买家集合。区分跨源配对、实际退款和回调履约。 |
| 商城和收银台都记了一笔收款，日报多算 | [跨来源对账后再分日](../../../docs/scenarios/daily-sales-day-boundary.md#payment-source-reconciliation) | 明确权威支付身份；不按金额去重。渠道真实扣款重复、退款和首付历史属于不同口径。 |
| 新客首日人均差 0.01 分、商城和抽赏事件号重复，或复算时新补封账 | [实收 LTV 同批复核](../../../docs/scenarios/signup-payment-ltv.md#same-snapshot) | 先比业务日、完成标记、实际观察人数和总整数分。相同再查舍入。若含退款转查净额，若只看首次支付人数转查首付。 |
| 新客净 LTV 偏高、退款早于付款、净额待核查但明细变了 | [原付款和退款明细](../../../docs/scenarios/signup-payment-ltv.md#refund-time) | 先分清确认时间和接收时间。按同一截止和快照核对时序与累计超退。查实际退款日看[资金日报](../../../docs/scenarios/daily-sales-day-boundary.md)，申请退款能否放行看[额度预占](../../../docs/scenarios/partial-refund-budget.md)。 |
| 用户改默认地址，旧发货会不会寄错、这单单独改址是否能挡旧任务 | [发货快照](../../../docs/scenarios/shipment-address-snapshot.md) | 默认不覆盖旧单；单独编辑用版本；结果未知查原引用，不推断平台能力。 |
| 改址锁住首单，发货补扫超时或一直有新单扫不回去 | [发货补扫跳锁与回扫](../../../docs/scenarios/shipment-address-snapshot.md#bounded-sweep) | 未建意图可跳过忙单再核对当前地址版本。已领取任务超时查[租约接管](../../../docs/scenarios/shipment-task-lease-recovery.md)，已交接结果不明查[原承运引用](../../../docs/scenarios/carrier-create-unknown.md)。 |
| 想用现有发货表当商城订单、同 SKU 不同价拆包或最后一件分配 | [订单行与包裹分配](../../../docs/scenarios/shipment-order-line-allocation.md) | 区分原订单行、包裹分配、付款和发货分页；不要用 SKU、包裹头或假背包 ID 当订单行。取消前看[包裹分配释放](../../../docs/scenarios/shipment-order-line-allocation.md#cancel-unhanded-parcel)，不要把承运商未知当未交运；[MySQL＋合成承运查原号](../../../docs/scenarios/shipment-order-line-allocation.md#handoff-original-reference)核对原行占用。 |
| 已撤运单在列表重现、只改备注却丢号或一条消息有两个 tracking | [当前运单号的全量与增量](../../../docs/scenarios/shipment-header-pagination.md#tracking-patches) | 问清缺键含义和修订范围。增量只取最近一次字段更新，重复键先停用。创建请求无应答要按原承运引用查结果。 |
| 百万运单导出期间改仓、等量换单，总数未变却对不上账 | [数据库快照与成品核对](../../../docs/scenarios/shipment-header-pagination.md#waybill-snapshot) | 一行一票，核对同一版本的有序字段。只解决行数上限看分表，需要空主单查两层游标，要求重下原件看冻结下载。 |
| 发货单不能跨页签、页尾只剩一行、单组超限或无运单也要导出 | [SQLite 同一快照按整单换表](../../../docs/scenarios/shipment-header-pagination.md#xlsx-whole-shipment) | 先问一单能否拆开。单组超出一表拒发，普通按票分表可以拆单。区分本机单库、MySQL 按票核账和原件重下，跨库整组恢复仍无实测。 |
| 全量运单写入第 1048577 行失败、跨表错行或导出重试覆盖本机文件 | [发货 XLSX 分表](../../../docs/scenarios/shipment-header-pagination.md#xlsx-rollover) | 先确认数据已读全、下游能看每个页签。一行表头后每表放 1,048,575 条。导入漏行查[读取范围](../../../docs/scenarios/shipment-file-import.md#short-sheet-range)，原件重下查[冻结下载](../../../docs/scenarios/shipment-header-pagination.md#frozen-xlsx-retry)。 |
| 发货 Excel 只有首批主单、跨页改价后总数对而总额不对、第二页失败再导不同 | [主单和明细两层续查](../../../docs/scenarios/shipment-header-pagination.md#xlsx-parent-pages) | 先确认要当前页还是全量，核对主单号、单内明细和同一快照。重新生成会读新版本。空表查筛选，读已有 Excel 漏行查导入。商品改名后续页变化查[冻结搜索结果](../../../docs/scenarios/product-title-search.md#bounded-search-export)。 |
| 仓库对账 CSV 下载断线、206 后金额错、续传 200 换版或同名成品争写 | [指定原件续传及核对](../../../docs/scenarios/shipment-export-filter.md#pinned-download) | 区分客户端已有前缀和[服务端读到两版](../../../docs/scenarios/shipment-export-filter.md#single-download-version)。供应商上传表格续传看[发货文件导入](../../../docs/scenarios/shipment-file-import.md#byte-resume)，导出任务重启看[冻结原件](../../../docs/scenarios/shipment-header-pagination.md#frozen-xlsx-retry)。 |
| 运费表补仓名后金额放大，或撤档重跑仍显示匹配 | [核对关联基数与旧列](../../../docs/scenarios/shipment-export-filter.md#warehouse-refresh) | 查商家和仓库联合键及派生字段。若原单已缺失，先核对独立清单。 |
| 每日发货对账 HTTP 200 却少票、运费串票、空日或旧版迟到 | [按仓日修订核账](../../../docs/scenarios/shipment-export-filter.md#daily-statement) | 核对独立封账和逐票金额。区分已核准零票、查单失败和任务缺报。要拿回原任务的相同字节时查指定原件续传。 |
| 发货导出写入对象存储，完成超时、上传 ID 消失或同名文件换版 | [分段完成后核对原件](../../../docs/scenarios/shipment-header-pagination.md#multipart-completion) | 问清是否已生成原件、有无独立清单。上传 ID 消失不能证明取消。客户端续传看[原件下载](../../../docs/scenarios/shipment-export-filter.md#pinned-download)，能否下载另看[撤权](../../../docs/scenarios/shipment-export-filter.md#export-grant-epoch)。 |
| 发货异步导出撤权后旧下载链接还能用，重新授权要不要恢复旧文件 | [按授权代号检查发布和下载](../../../docs/scenarios/shipment-export-filter.md#export-grant-epoch) | 是发起人与当前权限变化；不是筛选零行、MyBatis 绑定、上传回执或承运商接口。已传出的不在撤权保障内。 |
| 发货大报表已进私有对象存储，读取期间撤权重授、旧尝试迟到或授权库中断 | [按当前尝试发布和交付前复核](../../../docs/scenarios/shipment-export-filter.md#private-export) | 先问变化发生在发布前、读取中还是句柄交出后。已交出的句柄仍可读。单查分段完成结果看[原件核对](../../../docs/scenarios/shipment-header-pagination.md#multipart-completion)。 |
| 非主播导出返回 0 行或 MyBatis 报参数下标越界 | [发货导出绑定和权限](../../../docs/scenarios/shipment-export-filter.md#mybatis-export-binding) | 先分成功零行和绑定错；权限为空不能忽略范围，两者都不是上传回执。 |
| 发货 CSV 解析零错误，票数件数都对却换单、调仓或错分件数 | [DuckDB 逐票核对](../../../docs/scenarios/shipment-file-import.md#csv-manifest) | 先确认有独立的运单号、件数和仓库明细。仅有总数无法验单。单个文件库更新报表，实际交运登记另查。 |
| 发货 CSV 只有表头，今天确实零票却仍显示昨天运单，或空批提交丢响应 | [独立零票封账与发布回执](../../../docs/scenarios/shipment-file-import.md#csv-zero-release) | 先确认完整快照、独立封账和单发布者。空文件本身不能证明零票。非空错单查逐票清单，交运登记另查归属。 |
| 发货 Excel 只写日期却算成零点、隐藏秒数或相差四年 | [核对发货时间模板](../../../docs/scenarios/shipment-file-import.md#dispatch-seconds) | 先区分日历日和履约时刻，再查工作簿日期系统与显示格式。 |
| 合并发货表人工数到三件，导入四件，或件数列折叠 | [核对行列隐藏标记](../../../docs/scenarios/shipment-file-import.md#visible-detail) | 清单一致仍需展开复核。末行根本没有读到则查工作表范围。 |
| 发货 Excel 首条正确但末行消失，或行数件数都对却换了一张运单 | [工作表范围与出库清单](../../../docs/scenarios/shipment-file-import.md#short-sheet-range) | 单表先查实际行，再按独立清单核对编号、件数与重复次数。若单文件接口收到多份，查 multipart 校验。多读其他页查页签选择。 |
| 发货表与清单吻合但右侧多一票、隐藏第二列数量、重传被拒 | [两列模板额外内容](../../../docs/scenarios/shipment-file-import.md#strict-columns) | 先确认是否只允许两列，再查指定页各行的实际内容。区别于漏读末行、隐藏页或 HTTP 重复字段。含义不明先核对模板。 |
| 更换发货批次号重复登记同一运单，或两批争用一票 | [按供应商限制跨批运单](../../../docs/scenarios/shipment-file-import.md#waybill-ownership) | 只适用于保留全量明细且一票只归一批的供应商。同批可多行，跨账户回收重发未验。按包裹签收另查子母单。 |
| 同批发货分几份表，漏一份、分仓错配或最后一份入库失败 | [分片清单与整批登记](../../../docs/scenarios/shipment-file-import.md#multi-file-batch) | 两列 XLSX 已暂存时核对各仓清单，SQLite 一次提交。Spring 单文件接口拒绝多份，尚无多文件上传到 MySQL 的联调证据。 |
| 撤回缺仓发货表、迟到末份撞取消、取消回包丢失或清理回滚 | [未齐批次取消与清理](../../../docs/scenarios/shipment-file-import.md#cancel-workbooks) | 适用分次交表的未齐批次。已登记要核对原回执，承运商撤单和原号复用未验。 |
| 分仓表长期缺仓、末份排队跨过收件期限、补扫遇到坏清单 | [固定收件期限与自动清理](../../../docs/scenarios/shipment-file-import.md#expire-workbooks) | 首份有效表入库开始计时，锁内复查并保留取消记录。区分收件过期和提交超时。未验生产调度与原号复用。 |
| 分仓发货表补扫已到期但清单缺失、清理失败、回拨后又允许交表 | [补扫提交到期标记](../../../docs/scenarios/shipment-file-import.md#clock-rollback) | SQLite 迁移后还须显式开启。只保护已提交标记的批次，未扫页和只读 GET 不算。不能据此复用已取消批次号。 |
| 一份发货 Excel 传到 50 MB 断线、重启续传、收齐后登记失败 | [按已收整块接续](../../../docs/scenarios/shipment-file-import.md#byte-resume) | 先查原件和已落库偏移，残块从块头重发。READY 只说明收齐，COMMITTED 才有回执。未验跨机乱序或任意字节截点。缺仓整表看分仓补交。 |
| 发货 Excel 分两次请求交齐，重启后只补缺仓，末份超时或重复提交 | [分仓进度与整批回执](../../../docs/scenarios/shipment-file-import.md#resume-workbooks) | 每次一份完整小表，SQLite 保留已验业务行。一次交齐看下一行。MySQL 多表同事务未验。 |
| 东西仓同名发货表一次上传、重复字段被吞或多份传完就断线 | [单请求接收多份表与查回执](../../../docs/scenarios/shipment-file-import.md#multipart-batch) | Werkzeug 保留重复字段，openpyxl 分仓验单，SQLite 整批提交。区分跨请求续传、Spring 单表限制和承运商下单。 |
| 发货 Excel 断线或重开页面，不想再选文件 | [按原请求号只读查回执](../../../docs/scenarios/shipment-file-import.md#query-original-receipt) | 查不到不等于失败，只查本地登记；原号原内容重传是后备，不是承运商创建订单超时。 |
| 发货 Excel 同号并发上传，重复点击或另一份已经换内容 | [并发上传按首次提交](../../../docs/scenarios/shipment-file-import.md#concurrent-upload-receipt) | 同内容返首份结果，换表 409；首份未提交回滚则不绑定，不是承运商下单。 |
| 注册消息第二行 ID 越界，第一行要不要发 | [校验整条与死信](../../../docs/scenarios/signup-coupon-cdc.md#signup-coupon-invalid-row) | 合成坏包先全校验，限次后进死信；不同于合法消息首张已提交后的暂时错误。 |
| 领券活动缓存 45 天立即失效、提前停领旧回填、改版重开与旧页重试 | [活动缓存与停领复核](../../../docs/scenarios/coupon-claim-quota.md#campaign-cache) | 先分活动是否开放、个人是否同意和已领券是否过期。展示按版，领取查权威状态，旧成功请求查回执。单机示例不含总量争抢。 |
| 领券活动已停又被旧稿重开、停领回执晚到 | [按审批版本发布](../../../docs/scenarios/coupon-claim-quota.md#publish-review) | 先核对权威库是否被旧草稿改写，再区分缓存回填。历史回执不表示当前状态。 |
| 回流券的同意与撤回消息乱序、重投、缺号或同号异值 | [按授权序号核对定向发券](../../../docs/scenarios/coupon-claim-quota.md#consent-events) | 先确认权威来源按会员连续编号。发现缺号暂停新发，退出后重新圈人。已发原请求查回执。未到的尾部消息仍不可见。 |
| 回流券授权序号连续但漏了最后一次退出，或等发券锁时观测过期 | [独立核对授权末号](../../../docs/scenarios/coupon-claim-quota.md#consent-tail) | 确认可独立取得权威末号和采样时间。两路都延迟时仍可能先发，严格即时撤回未验证。 |
| 定向券撤回后又同意、旧批次重试或两个名单同时发 | [按同意版本发券](../../../docs/scenarios/coupon-claim-quota.md#consent-generation) | 先区分当前同意即可、需重新入选和已发回执查询。仅同库实测，不能推断外部撤回已同步。 |
| 回流人群定向发券，名单导出后撤回同意或任务重放 | [定向资格与原回执](../../../docs/scenarios/coupon-claim-quota.md#targeted-audience) | 发券前复核，区分注册 CDC、券包过期与已发券作废。 |
| Canal 一条 INSERT 带两名会员，发一张后重试怎样不多发 | [注册发券 CDC](../../../docs/scenarios/signup-coupon-cdc.md) | 遍历全部行，按活动及会员防重；不是已领券核销、到期退券、库存 CDC 或生产补发。 |
| 订单超时已经关闭，库存仍被占用，反复扫也没归还 | [核对关单和预留](../../../docs/scenarios/order-unpaid-timeout.md#mysql-closed-holds) | 区分待付时整单回滚和已关闭仍有预留。已扣款先查[支付对账](../../../docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)，不能直接增加可售量。 |
| 未付款关单退券，旧关单重试时下一单已占券 | [关单与退回原占用](../../../docs/scenarios/order-unpaid-timeout.md#timeout-coupon-return) | 不是限品门槛或已付款后的换券退款；同库 MySQL 实测仅退原订单的占用，不续期，支付结果未知先对账。 |
| 两张同额单收到不同支付通知却是同一笔收款、冲突后交易号一直被占，或支付登记等锁超时 | [PostgreSQL 按交易和通知分别去重](../../../docs/scenarios/payment-notify-idempotency.md#pg-trade) | 先核对每笔是否只付一单、是否有可信交易号。仅有通知号不能证明收款相同。合并付款分摊不适用，旧订单同步覆盖另查[同步路径](../../../docs/scenarios/payment-notify-idempotency.md#order-sync-replace)。 |
| 旧支付核查库总数、金额和外键都正常却缺订单，或升级后缺单仍在 | [独立清单核对订单](../../../docs/scenarios/payment-notify-idempotency.md#order-manifest-upgrade) | 区分原单丢失、[同步覆盖留下旧分类](../../../docs/scenarios/payment-notify-idempotency.md#order-sync-replace)和在线支付重投。没有同一批次独立清单时不能断言全部订单齐全，也不能据此补款或退库。 |
| 支付交易号只差大小写，MySQL 唯一键把两笔合成一笔 | [按原号字节核对](../../../docs/scenarios/payment-notify-idempotency.md#opaque-payment-keys) | 先确认渠道的等价规则，不把同订单同金额当重投；第二笔只进待对账，不是退款或跨来源报表匹配。 |
| 支付宝回调验签成功，金额、应用、商户或订单不匹配 | [验签后的入账核对](../../../docs/scenarios/payment-notify-idempotency.md#signed-notify-order-match) | 签名只认证内容，只有可信渠道身份和本地订单匹配才能进入事务；不是退款查单。 |
| 支付宝 App 生成支付串，查单不存在，库存快到期 | 先查 [App Pay 签名串与对账](../../../docs/scenarios/payment-notify-idempotency.md#alipay-app-orderstring)，再查[到期关单](../../../docs/scenarios/order-unpaid-timeout.md) | 区分签名、本地库存截止、渠道终态；本地签名验证不等于支付宝关单或实际扣款。 |
| 预留库存的 HTTP 响应丢失、重试 503 或两次 201、回执余量和 GET 不同 | [同步库存预留与回执](../../../docs/scenarios/checkout-stock-reservation.md#http-reservation) | 先确认是否为同一预留号。成功回执只描述该笔扣减。已有冻结转订单查[购物车移交](../../../docs/scenarios/cart-hold-quantity.md#order-handoff)，异步消息见下两行。 |
| 库存补扫因第一笔回执串货反复失败，或无待扫却有孤立回执 | [隔离涉事货号](../../../docs/scenarios/checkout-stock-reservation.md#held-skus) | 对照库存受理单与回执。只有流消息而无独立账本时不能据此判断是否已扣。 |
| 库存预留流裁剪后待处理为零、未读就消失，或受理后没来得及发消息 | [按受理申请补扫](../../../docs/scenarios/checkout-stock-reservation.md#trim-reconciliation) | 先确认库存库已保存不可变申请。补扫和消费按号查回执，删除 ID 无法推回商品和数量。未裁剪时见[原消息接管](../../../docs/scenarios/checkout-stock-reservation.md#worker-recovery)。 |
| 异步库存预留已扣未确认、旧消费者迟到确认、补货后旧申请又被投递 | [按预留回执接管](../../../docs/scenarios/checkout-stock-reservation.md#worker-recovery) | 已入队单 SKU 申请核对业务号、SKU 和数量。同步建单查[结算事务](../../../docs/scenarios/checkout-stock-reservation.md)，页面旧库存查[展示快照](../../../docs/scenarios/stock-display-out-of-order.md)，发货工单改派查[任务重领](../../../docs/scenarios/shipment-task-lease-recovery.md)。 |
| Broker 停机时下架，恢复后补投并收到旧库存 | [下架补投与 Redis 版本守卫](../../../docs/scenarios/stock-display-out-of-order.md#jetstream-delist-recovery) | 区分 MySQL 未发、Broker 未确认与 Redis 陈旧；不是下单扣减，也不把单 Broker 当成集群故障验证。 |
| 下架事件已写 JetStream 但 PubAck 没到、超过去重窗口再发 | [库存下架发布确认与业务判重](../../../docs/scenarios/stock-display-out-of-order.md#jetstream-lost-puback) | 区分发布确认和消费确认；用原业务 ID 复投，Redis 按业务版本拒绝迟到库存，不用 Stream 序号。 |
| Redis 恢复旧 RDB，先前已处理下架的商品又显示可售 | [受控恢复隔离旧缓存代](../../../docs/scenarios/stock-display-out-of-order.md#rdb-old-stock-recovery) | Redis 实际回退，不是单纯漏掉新消息或排序问题；先停止旧代读取，主库确认再上线。 |
| 同一 SKU 跨仓调拨总库存跳变，调拨要求同时扣入两边 | [同库调拨的完整快照](../../../docs/scenarios/stock-display-out-of-order.md#warehouse-transfer) | 逐仓版本不防半笔变化；实测同库整版缓存，不是独立仓事件、跨库在途或下单扣减。 |
| 下架发布断线，重复确认却仍在售，或库存消息同号异内容 | [发布断线与下架纠正](../../../docs/scenarios/stock-display-out-of-order.md#stock-publish-tcp) | 核对流中原文和待发记录。冲突先暂停，重验主库后升版，原冲突需另行裁决。 |
| 商品总库存还在但一仓字段丢失、合计不符、回源反复落后，缺行算不算零 | [固定两仓校验和并发修复](../../../docs/scenarios/stock-display-out-of-order.md#warehouse-repair) | 只校验已知两仓的展示量。区分[跨仓调拨](../../../docs/scenarios/stock-display-out-of-order.md#warehouse-transfer)、旧快照回档与结算扣减。动态仓集合切换无实测。 |
| 商品下架后，迟到的库存消息又显示可售 | [库存展示防乱序](../../../docs/scenarios/stock-display-out-of-order.md) | 商品展示缓存不能代替 MySQL 结算；若是两个买家抢最后一件，改查下单事务。 |
| 活动时间显示 null、起止字段只有不换行空格 | [活动请求时窗](../../../docs/scenarios/localized-promotion-template.md#request-window) | 先查实际请求。若每次都漏槽位再查语言包。 |
| 活动还差 0.004，为什么印尼语显示还差零，重发配置有用吗 | [请求金额和两位小数](../../../docs/scenarios/localized-promotion-template.md#request-amount) | 先看剩余金额原值和合法精度。区别于所有用户都漏了占位符、卡价入库时丢精度。不能据此判定发奖资格。 |
| 活动文案在服务重启后退回旧版，或配置文件替换时进程中断 | [正式快照和跨 JVM 恢复](../../../docs/scenarios/localized-promotion-template.md#nacos-restart) | 先问本机正式文件能否保留。远端重发旧版和本地恢复旧备份的结果不同。单机文件锁不能协调跨机写入。 |
| Nacos 活动提示已发布，横幅和详情仍是旧版，重订阅会回退吗 | [语言包整体验证与本地版本](../../../docs/scenarios/localized-promotion-template.md#nacos-listener) | 核对剩余金额和两个键。新订阅没有历史时不能靠本地序号防倒退。若问的是拣货中的仓区额度，查[配额版本](../../../docs/scenarios/warehouse-quota-reload.md)。 |
| 打包台交班后早班还能写包裹、晚班重扫、交接丢回复 | [计划换班与登记事务](../../../docs/scenarios/warehouse-quota-reload.md#station-handover) | 区分[旧地址仍在线](../../../docs/scenarios/warehouse-quota-reload.md#etcd-packing-station-lease)与已接单后迟到写入。后者在包裹库核对代次。未覆盖失联自动停写。 |
| 两仓文件只到一半、旧线程晚切换或一批多拣少拣 | [YAML 配额清单与请求快照](../../../docs/scenarios/warehouse-quota-reload.md#yaml-file-release) | 核对必填仓、各文件摘要和版本。进程内能拒绝迟到的旧版，新进程无法仅凭还原后的目录识别回退。区分 MySQL 引用回收和 Nacos 活动文案。 |
| 两名发布者抢同版、配额候选已落盘、发布中断或获批文件损坏 | [同机发布与批准竞争](../../../docs/scenarios/warehouse-quota-reload.md#concurrent-publishers) | 发布者按业务版本和摘要隔离目录，比较编辑时的批准键修订。区分重载线程、拣货尝试号竞争和 MySQL 旧版引用回收。未验证跨机挂载。 |
| 旧配额发布回执能否删除，回收许可撤销后重签还要防迟到任务吗 | [发布回执明细回收](../../../docs/scenarios/warehouse-quota-reload.md#receipt-retirement) | 先问审计与重试是否结束。etcd 压缩历史仍保留当前回执，回收明细只留标记。若要删的是在途拣货依赖的版本，查[MySQL 旧版引用](../../../docs/scenarios/warehouse-quota-reload.md#retention)。 |
| 仓区配额发布没收到回复，已经再换版，或两人提交内容相同 | [按发布请求号查回执](../../../docs/scenarios/warehouse-quota-reload.md#publication-receipt) | 要查哪次编辑获批，按原发布号核对基线、目标版和两仓摘要。只看当前内容相同无法归因。若查哪批货按什么配额拣，走[拣货尝试号](../../../docs/scenarios/warehouse-quota-reload.md#etcd-picking-admission)。 |
| 单份拣货配置少一仓，或东仓误用全局 80 件 | [按设备上限核对全仓](../../../docs/scenarios/warehouse-quota-reload.md#single-file-capacity) | 先确认是否有独立且固定的设备清单。多发布者还要裁决版本。 |
| etcd 和仓区配额文件一起还原，批次回执消失或修订号重复 | [独立批准和拣货尝试记录](../../../docs/scenarios/warehouse-quota-reload.md#snapshot-recovery) | 先确认 SQLite 账是否事先建立并独立保留。新号核对批准内容，旧号缺回执暂停核查。三份同退已复现重复登记。不能靠旧快照证明后来审批成功或设备已执行。 |
| 门店接单上限同名重建，两个页面都是 v0，旧保存把 1 改回 8 | [管理版本与原子写入](../../../docs/scenarios/store-order-limit-reload.md#stale-edit) | 先分清是旧页面覆盖还是 Worker 未读新值。前者校验两份版本，后者查[读回与重新监听](../../../docs/scenarios/store-order-limit-reload.md)。每次上限不能当作全店当日累计额度。 |
| 门店上限保存时断线，现值相同或已被别人修改，需确认当时是否提交 | [按原请求查持久回执](../../../docs/scenarios/store-order-limit-reload.md#write-receipt) | 当前值不能证明哪次编辑生效。写入前须有独立操作号和完整原参数。接单端断线后的放行判断看[重新核验配置](../../../docs/scenarios/store-order-limit-reload.md#worker-session)。 |
| 门店接单上限在断线时被调低，连上就能接吗，新店没通知如何补读 | [会话恢复与接单判定](../../../docs/scenarios/store-order-limit-reload.md#worker-session) | 核对会话状态、双节点和迟到读结果。旧页面保存看管理版本，累计限额看业务事务。 |
| 恢复整套拣货配置后额度变大、审批刚调低、计划创建丢回复 | [独立批准记录与计划登记](../../../docs/scenarios/warehouse-quota-reload.md#etcd-picking-admission) | YAML 只证明本地内容。etcd 中按批准键修订和原尝试号登记，已提交只重放。只验文件回退。etcd 也回退时看上行，另区分 MySQL 引用回收及真实派单终态。 |
| 结算运费请求经代理，前端已取消或日志里两个 504 | [NGINX 断开与超时对照](../../../docs/scenarios/carrier-quote-deadline.md#proxy-abort) | 查调用端是否主动中断，再核对结算入站取消和实际写出的状态。没有代理时看直连。已创建运单的结果要按原号核对。 |
| 两仓拆单缺了运费却显示免运费，或顾客直连断开后两仓还在查 | [两仓合计与直连取消](../../../docs/scenarios/carrier-quote-deadline.md#required-quotes) | 先问两仓是否都要发货。都要发货就校验完整金额再合计，缺价不能补零。同一包裹任选一家时看[首个有效](../../../docs/scenarios/carrier-quote-deadline.md#first-valid-quote)。 |
| 同一 HTTP/2 连接两笔询价，换地址只取消旧单，或缺价只停同单另一仓 | [两跳 HTTP/2 取消隔离](../../../docs/scenarios/carrier-quote-deadline.md#http2-isolation) | 查并发请求是否共用取消信号，核对协议、实际连接数和另一笔合计。直连证据不覆盖 HTTP/2 代理，取消不能保证免计费。 |
| 运费经过 Go HTTP/2 反代，另一笔还在结算，或 200 后读失败 | [三跳询价与超时归因](../../../docs/scenarios/carrier-quote-deadline.md#http2-proxy) | 核对同连接的其他请求、代理收到的头和客户端读完结果。区分三种 504 以及两种 502。NGINX HTTP/1.1 另查，不推断跨协议支持。 |
| 结算运费询价 503 后允许再问，退避时额度被抢或等连接时取消 | [原截止时间下的单次补查](../../../docs/scenarios/carrier-quote-deadline.md#budgeted-retry) | 先确认只读、是否允许再次计费、是否单 JVM 独占额度。多实例共享另查[报价限流](../../../docs/scenarios/quote-request-quota.md)，创建运单结果未知应先查单。 |
| 结算询运费只提交一次，503 后同号又到、排完队还等连接或响应持续滴流 | [连接池、隐式重试和原截止时间](../../../docs/scenarios/carrier-quote-deadline.md#pooled-quote) | 按询价号核对真实到达数和路由等待数。旧回包误删在途登记看[合并询价](../../../docs/scenarios/carrier-quote-deadline.md#retired-quote-callback)，写运单结果未知应[查原单](../../../docs/scenarios/carrier-create-unknown.md)。 |
| 结算查运费，一家卡住、页面超时仍发出、正文停顿或重试耗时 | [多家承运商询价](../../../docs/scenarios/carrier-quote-deadline.md) | 先区分排队、已发、等连接和重试。按账号或门店限制调用次数查报价限流。快递已下单且结果未知应查原单，不能靠取消 future 撤销。 |
| 付费询价关了客户端重试，代理一次 200 主备各收一次，或代理 502 后换实例补查 | [代理切备与查价授权](../../../docs/scenarios/quote-request-quota.md#proxy-attempt) | 看一条访问内的上游地址与状态序列。按次收费时禁用该跳切备，补查重新领额。真实账单、多层代理和严格收包限额未验证。 |
| 查价只扣两次却收到三笔，响应前断连、307 跟跳或换入口重试 | [许可与单次发送](../../../docs/scenarios/quote-request-quota.md#outbound-attempt) | 对照入口、额度和供应商实收次数。若是排队超时或连接争用，查[结算询价截止](../../../docs/scenarios/carrier-quote-deadline.md#pooled-quote)。 |
| 给晚到的签约店留查价次数、预留没用完能否借用、明明还有总量却 429 | [共享账号固定窗单店保底](../../../docs/scenarios/quote-request-quota.md#reserved-shop) | 先问按自然分钟还是连续窗口、保尝试还是保成功。只给一家店保留未用次数。固定窗多店保底、提前出借和保证成功报价均无实测。 |
| 询价连续 60 秒给多家签约店分别保底，最早一笔过期后别家仍收到 429 | [滑动窗逐店保底](../../../docs/scenarios/quote-request-quota.md#rolling-reserved) | 按本方许可计时，核对过期前该店用量是否高于保底。先区分实际收包和本方准入。重试仍需领额。 |
| 报价跨整分钟突发、任意连续 60 秒或两级一起超限 | [共享滑动窗口](../../../docs/scenarios/quote-request-quota.md#rolling-quota) | 先问本方许可还是对方收包。前者按许可逐次到期，有保底再查上行。实际收包限额或退款没有实测。 |
| 门店查满后换入口又放行、报价次数少了一格、换版后旧脚本抢先 | [查价计数缺失和换版](../../../docs/scenarios/quote-request-quota.md#counter-integrity) | 看供应商实际收到几次。额度用尽返回 429，计数不可信则停止转发。确认是固定窗，另辨供应商自己返回的 503 和仓区拣货配额。 |
| 查价超额、门店被其他门店挤占、供应商账号总量或换窗重发 | [报价限流](../../../docs/scenarios/quote-request-quota.md) | 先问是按入站商户还是按出站账号计数，固定窗口或逐步补发。区分买家限购、拣货配额和下载依赖遇到 429。 |
| 拣货进程异常退出，旧配额引用要不要按时清理 | [查原尝试终态再释放](../../../docs/scenarios/warehouse-quota-reload.md#dispatch-recovery) | 进程死亡或 TTL 不推导派单结果；只有原版本同库完成的证据才释放，不替代真实 WMS/承运商查单。 |
| 配额已发新版，处理中的拣货仍跨连接读旧版，能否清理 | [配额版本引用与回收](../../../docs/scenarios/warehouse-quota-reload.md#retention) | 能一次取完先本地持有；有活动引用则保留，关闭或缺失拒绝读，不等于仓区库存消息。 |
| 商品换了尺码，加购晚到或重发，购物车旧行跟着变了 | [普通加购与回执](../../../docs/scenarios/catalog-sku-spec-resolution.md#cart-add) | 先问加购是增加几件还是改成几件、是否已经占货。旧版加购与已成功回执分开处理。冻结库存、改预留和结算抢最后一件分别查限时购物车与下单。 |
| 购物车改数量，旧请求又改回去，还是旧报价要提交 | [限时条目的预留和版本](../../../docs/scenarios/cart-hold-quantity.md) | 仅防覆盖时比较预留 ID 和版本。实际占库存、查某次成功或过期归还时看[改量回执与展示修复](../../../docs/scenarios/cart-hold-quantity.md#stock-receipt)。旧回执不能回写展示。提交整车旧报价看[结算与下单](../../../docs/scenarios/checkout-stock-reservation.md)。 |
| 库存冻结尚未提交就收到建单，或预留数量对不上 | [分库建单前核验准备凭证](../../../docs/scenarios/cart-hold-quantity.md#prepare-receipt) | 先按原号查已有终态。首次裁决核对库存主库已提交的单份预留。多库存库整车原子交接未验。 |
| 下单不能直读库存库，或查询购物车冻结被拒 | [经库存服务核验已冻结的预留](../../../docs/scenarios/cart-hold-quantity.md#inventory-service) | 订单向库存回查，分清证书受信、接口授权和预留内容一致。停机时保留待决，恢复后原号重试。库存恢复仍可直读订单库时选该例。 |
| 两边都不能直读，或购物车补扫第二页为空 | [库存端查订单裁决](../../../docs/scenarios/cart-hold-quantity.md#service-recovery) | 两方向都经双向 TLS 查证。按最后扫描的预留号翻页，下一遍重查未知结果。证书轮换、跨库整车原子交接未验。 |
| 购物车已冻结，下单没收到回复或查单同时说提交和撤销 | [同库转移原冻结](../../../docs/scenarios/cart-hold-quantity.md#order-handoff)或[分库查原操作](../../../docs/scenarios/cart-hold-quantity.md#cross-db-verdict) | 同库多 SKU 走[整单事务](../../../docs/scenarios/cart-hold-quantity.md#multi-order-handoff)。分库只验证了单份预留。[断线或截断](../../../docs/scenarios/cart-hold-quantity.md#cross-db-http-recovery)及[同一回包字段重复](../../../docs/scenarios/cart-hold-quantity.md#ambiguous-verdict)都保留冻结。区分同号重试、字段重复和预留内容不符。 |
| 两个买家都看见最后一件，下单怎么不超卖 | [下单结算抢库存](../../../docs/scenarios/checkout-stock-reservation.md) | 已创建订单后何时归还预留，是[另一个场景](../../../docs/scenarios/order-unpaid-timeout.md)；不能把独立实测写成全流程联调。 |
| 快递下单超时、丢应答 | [承运方结果未知](../../../docs/scenarios/carrier-create-unknown.md) | “下单超时”这里是外部调用结果未知，不是商城未付到期。先查原引用，别建议直接换单号。 |
| Canal 空目录启动漏掉停机发货，有旧位点备份能不能补回 | [先对账再从备份恢复](../../../labs/canal-rocketmq-shipment-replay/README.md#source-restore-meta) | 限同源、同 destination、日志仍可读；队列从未收到该 ID 时不要重置消费组。 |
| Canal 位点备份截断，准备拿旧备份重启 | [先验备份与源、再决定是否启动](../../../labs/canal-rocketmq-shipment-replay/README.md#source-guarded-meta) | 不等于空目录对照或队列位点回退；没有独立可信清单不称已可安全恢复。 |
| 换版后运费是新的，版号没动，或写版号后费用被重新分摊 | [提交前核对最终版号和每票金额](../../../docs/scenarios/shipment-reconciliation-freshness.md#freight-final-check) | 已核准费率且发生在发布事务内。源文件漏票先核清单，提交后其他写者改账另查审计。 |
| 运费合计对了仍漏自提票、免单记错运单、跨账户同号或空批清表 | [出库清单与套价](../../../docs/scenarios/shipment-reconciliation-freshness.md#freight-manifest) | 先看来源是按档位套价，还是[承运账单已给逐票金额](../../../docs/scenarios/shipment-reconciliation-freshness.md#fee-positional-join)。套价前核对清单和档位。双方共同漏票、费率版本真实性、真实扣费或冲正均未验。 |
| 月结备份重验两份摘要正确，另恢复却缺物流回执 | [核对是否复用了恢复目录](../../../docs/scenarios/shipment-reconciliation-freshness.md#restore-overlay) | 先在新空目录按精确 ID 核验。金额是否正确另查原始计费行。 |
| 同票两行燃油费、账单重传或多次冲销 | [按费用行复核](../../../docs/scenarios/shipment-reconciliation-freshness.md#billing-lines) | 先问是否有账户内唯一行号、同账期原费和独立逐票汇总。合计不能证明行号真实，跨期冲销未验。仅有每票一笔最终金额时走逐票关联。 |
| 运费 CSV 小数分被取整、表头换单位或两表无数据 | [核对单票整数分原文](../../../docs/scenarios/shipment-reconciliation-freshness.md#freight-cents) | 仅一票一费。先问金额单位和模板，拆行冲销另核原收费行。 |
| 仓库对账停机两天，合并调度后怎样补齐漏班 | [按班次补扫](../../../docs/scenarios/shipment-reconciliation-freshness.md#shift-recovery) | 先查批准班表、封账和回执。告警识别过期不能代替补做。 |
| 对账改班只换版本，旧零还在，监控怎么认新版欠报 | [改班清单与监控交接](../../../docs/scenarios/shipment-reconciliation-freshness.md#schedule-handover) | 先区分网关读数、当前有效计划与历史截止审计。清单和账本不一致时查计划告警，对齐后看欠报数及到期回执。只查库可用[排班切换](../../../docs/scenarios/shipment-reconciliation-freshness.md#schedule-cutover)。跨日自动切窗和双端一起回退未验。 |
| 发货换机后在线数未变，旧进程仍在抓取，250 毫秒达标率能信吗 | [耗时名单交接](../../../docs/scenarios/shipment-latency-slo.md#roster-handoff) | 对照接单名单和采集窗口。关心成功、失败占比则查[发货成功率](../../../docs/scenarios/shipment-success-ratio.md)。 |
| 发货 P95 取平均、两个仓桶边界不同、250 毫秒达标率消失 | [发货调用耗时](../../../docs/scenarios/shipment-latency-slo.md) | 算 P95 要可合并的分布。只核对期限可看共同阈值。成功与失败分类查发货成功率，限制结算页等待时长查承运商询价。 |
| 发货耗时刚过 250 毫秒却算达标，快仓重报、慢仓未报 | [按原始耗时计数](../../../docs/scenarios/shipment-latency-slo.md#hdr-threshold) | 固定名单的 JVM 分钟批次要收齐、去重，再看原值达标数。在线抓取换机看接单名单。 |
| 发货耗时报表提交后没收到确认、换接收进程重投、同一份压缩分布达标数冲突 | [保存分钟报告](../../../docs/scenarios/shipment-latency-slo.md#durable-inbox) | 同机多个 JVM 连接同一 PostgreSQL 主库。跨机重启尚未验证。实际交运重复写入查[任务接管](../../../docs/scenarios/shipment-task-lease-recovery.md#worker-exit)。 |
| 发货看板跨集群同名、一个集群替另一个报满分、漏标后两个比例一起消失 | [共享名单下逐集群核对发货成功率](../../../docs/scenarios/shipment-success-ratio.md#cluster-ratio) | 先问名单源和集群标签。单侧过期只影响本侧，同仓漏标会影响多侧。区别于[订单目标消失告警](../../../docs/scenarios/order-service-monitoring.md#roster-cluster)和发货耗时，不推断跨集群总比例。 |
| 发货 Worker 更换后在途不降、请求断开但成功率满分 | [按进程退出清理在途并核对尝试](../../../docs/scenarios/shipment-success-ratio.md#worker-exit) | 先分清 Worker 与实例，核对开始和完成数。确认是否真的发货另查业务回执。 |
| 同一仓的多个集群需要合计、一侧无比例、整侧名单和目标一起消失 | [按尝试量汇总整仓发货成功率](../../../docs/scenarios/shipment-success-ratio.md#rollup) | 先问是否由同一台 Prometheus 抓取、是否有独立路由范围和共享进程名单。缺少范围时保留分集群结果。空闲要有完整计数证据。按订单去重和跨监控实例合并仍缺验证。 |
| 同仓漏采且名单漏登、发货进程同数错人、补登后成功率仍为空 | [独立派工与整仓成功率](../../../docs/scenarios/shipment-success-ratio.md#duty) | 核对集群、仓和进程身份。区分漏掉整个集群、同仓缺员和发货耗时。缺乏独立在岗记录时不推断全仓结果。 |
| 发货失败计数中间有 NaN、无穷大或负数，最新值恢复后仍无成功率 | [按分类查窗口内坏值](../../../docs/scenarios/shipment-success-ratio.md#counter-values) | 抓取成功也要看分类数值。受影响的一侧和整仓合计留空。合法零值冻结查独立完成数，跨承运商去重妥投率未验证。 |
| 发货成功率变成 100%、失败分类不见或数值冻结，或各仓进程流量不均 | [发货请求成功率](../../../docs/scenarios/shipment-success-ratio.md) | 先区分请求尝试和去重后的订单。只需加权查 5 分钟规则，怕单项漏采先确认独立名单和结果标签。失败数仍上报但不动，查[独立完成数](../../../docs/scenarios/shipment-success-ratio.md#counter-freeze)。漏登、名单过期或刚缩容查[最近两分钟的名单外进程](../../../docs/scenarios/shipment-success-ratio.md#roster-window)。按班次缺报查发货对账，最终妥投率没有直接证据。 |
| 仓库周末补班、临时休仓、漏班补做或人工与补扫并发 | [排班和原班次回执](../../../docs/scenarios/shipment-reconciliation-freshness.md#makeup-shift) | 先核对批准的开仓日、截止和输入版本。需要监控查班次缺报，实际发货任务失联查[租约重领](../../../docs/scenarios/shipment-task-lease-recovery.md)。 |
| 发货对账批任务没跑或网关重启，看板仍显示 0 单 | [发货对账时效与缺报](../../../docs/scenarios/shipment-reconciliation-freshness.md) | 最近是否成功查上报时效。问早班漏报、补录或读库失败时查[逐班回执与告警](../../../docs/scenarios/shipment-reconciliation-freshness.md#shift-monitor)。早班重推覆盖晚班、到期缺报仍显示前班零单时查[按到期班次读账](../../../docs/scenarios/shipment-reconciliation-freshness.md#latest-due)。它不能阻止网关覆盖，也不能证明截止时已交。实际启动另查调度。常驻 Worker 租约另查发货任务重领。 |
| 发货 Worker 强停，PG 提交结果未读或已落库但来不及 ACK | [提交前后接手](../../../docs/scenarios/shipment-task-lease-recovery.md#worker-exit) | 先按任务核对同代回执与件数，已提交只确认当前投递。读不到就等授权重领，不能由进程退出推断回滚。 |
| 发货提交回包丢失，PG 请求没到还是已提交 | [回环断流对照](../../../docs/scenarios/shipment-task-lease-recovery.md#commit-link) | 独立读主库。结果相符只确认当前投递，租约有效时不补写，冲突时不确认。区分单向 TCP 阻断与未验证的物理丢包、双库切换和真实交运。 |
| Redis 已接管发货消息，PG 回写超时或插入回执失败，该不该 ACK | [Redis 与 PostgreSQL 回滚和接管](../../../docs/scenarios/shipment-task-lease-recovery.md#stream-db-lock) | 用已提交的同代回执判断是否可确认，用当前投递归属判断谁能确认。外部接单不明仍查承运商。 |
| PostgreSQL 发货任务等锁时过期，或回写报 55P03 | [单库锁后判断与重试](../../../docs/scenarios/shipment-task-lease-recovery.md#pg-lease-wait) | 判断任务回写资格。区分过期拒绝和锁超时回滚，别用 Redis 消费组接管或承运商查单证明单库回写成功。 |
| 装箱补缺后件数不对、同一条有两份数量，或待确认清零仍未累计 | [装箱增量争议](../../../docs/scenarios/shipment-outbox-event.md#delta-review) | 只缺序号先等补齐，已知冲突停在前一条。已入账的异量另查。只关心签收状态时查[完整快照](../../../docs/scenarios/shipment-outbox-event.md#status-snapshot-revision)。 |
| 货车抢卸货时段、改约撞期、旧取消释放新时段 | [月台预约](../../../docs/scenarios/dock-slot-booking.md#booking-changes) | 先确认容量和时长。单车位固定一个整点小时可用唯一索引，任意时长看区间排他。多辆车共用且无需指定车位，查[共享容量峰值](../../../docs/scenarios/dock-slot-booking.md#shared-capacity)。整段不能挪车、宽车需要相邻两位，查[固定车位分配](../../../docs/scenarios/dock-slot-booking.md#fixed-bays)，核对是否有登记可用的组合。未验候补排队和在线改布局。保留最后一个接单月台是跨行约束。 |
| 卸货位取消后排队的车能否先补上、退出候补撞上转正、历史回执仍在等 | [单车位自动补位](../../../docs/scenarios/dock-slot-booking.md#waitlist) | 确认允许自动转正、跳过仍撞期的申请。已约两车换时间看[交换回执](../../../docs/scenarios/dock-slot-booking.md#swap-receipt)。多车位候补与真实门禁仍缺验证。 |
| 门店自提提醒、改约后旧消息、已取货仍提醒、漏发或重投 | [自提站内信](../../../docs/scenarios/pickup-reminder.md) | 复核预约版本、会员和有效窗口。队列停机或入库未确认看[单机中断恢复](../../../docs/scenarios/pickup-reminder.md#pickup-restart)。区分月台容量、订单关单、跨机切换与短信回执。 |
| 自提提醒堆积，写入名额有限、整页忙或第二笔写失败 | [临期优先补扫](../../../docs/scenarios/pickup-reminder.md#pickup-backlog) | 按截止点取候选，再逐笔加锁。写零封仍可能有积压。原消息能否恢复看持久队列，站内信不能证明手机已收到。 |
| 仓库换时区规则后原预约钟点变了，或回滚出现两个候选 | [已确认月台预约换版复核](../../../docs/scenarios/dock-slot-booking.md#zone-upgrade) | 保留 UTC 占用，核对旧回执与新显示，先问合同固定哪个时间。 |
| 月台回拨时两个 01:30、跳时误订或改约后显示没变 | [当地起止与 PostgreSQL 占位](../../../docs/scenarios/dock-slot-booking.md#local-booking) | 先问是固定分钟数还是分别选起止。这里的当地起止输入只联调了 Python 和 PostgreSQL 单车位事务。Java 时区校验独立验证。按业务日对账的定时触发另查[发货对账](../../../docs/scenarios/shipment-reconciliation-freshness.md#spring-dst-close)。 |
| 月台中午停用若干名额、跨段预约或检修与调容竞争 | [共享名额分时检修](../../../docs/scenarios/dock-slot-booking.md#maintenance-window) | 位置可互换时检查峰值，长期改变总容量看[即时调容](../../../docs/scenarios/dock-slot-booking.md#capacity-resize)。 |
| 指定卸货位检修、宽车找不到相邻位、司机误撤检修单 | [工单和车辆按物理位置互斥](../../../docs/scenarios/dock-slot-booking.md#bay-maintenance) | 固定编号和可用组合看[布局](../../../docs/scenarios/dock-slot-booking.md#fixed-bays)。只有整段位置可用才能接车，未联动真实门禁。 |
| 司机首次预约可选多个台、首选检修转备选、同号换优先级 | [新预约按偏好择台](../../../docs/scenarios/dock-slot-booking.md#preferred-docks) | 同库固定布局，首选无合规组合或被占才看下一台，锁超时回滚。已约改派要用原单。未覆盖封排后跨台自动迁移和候补补位。 |
| 宽车跨台改派、换不成保原位、调回后旧取消 | [固定车位换到指定月台](../../../docs/scenarios/dock-slot-booking.md#bay-transfer) | 同库、原时段、原宽度。回执只证明当时结果。两车换时间看[同台互换](../../../docs/scenarios/dock-slot-booking.md#atomic-swap)，不指定物理位置看[共享容量](../../../docs/scenarios/dock-slot-booking.md#shared-capacity)。 |
| 撤销已获确认但流里仅有发货，两个主题共用运单号 | [跨主题发布撞号](../../../docs/scenarios/shipment-outbox-event.md#subject-collision) | 先读回确认序号。两条都在流里时改查消费过滤和入账判重。 |
| 出库 JSON 同一字段出现两次、仓码末尾有换行 | [仓库发货原文校验](../../../docs/scenarios/shipment-outbox-event.md#warehouse-json) | 单份报文内的重复键在解析前端处理。多次投递查事件 ID，扫码上报查入站校验。 |
| 发货事件已发但没标记，或消费后没 ACK | [发货 Outbox](../../../docs/scenarios/shipment-outbox-event.md) | 如果问题是旧 Worker 被接管后迟到回执，查[发货租约](../../../docs/scenarios/shipment-task-lease-recovery.md)；不要把两边的确认含义混起来。 |
| 发货批量补扫反复主键冲突、旧回执数量对不上、正常票也过不去 | [本库回执逐票核对](../../../docs/scenarios/shipment-outbox-event.md#postgres-batch-review) | 先区分回执已存在、[通知被合并](../../../docs/scenarios/shipment-outbox-event.md#postgres-notify-batch)和外部接单结果未知。本库回执不能证明快递公司已收单。 |
| 已投递的发货提醒被 Redis 裁剪，pending 归零却未发货 | [任务表补扫](../../../docs/scenarios/shipment-task-lease-recovery.md) | 清理悬空 ID 不是业务确认；补扫到期 READY 用原任务号，执行中的任务走租约，外部结果不明走原引用查单。 |
| 能否拉取某个商家平台的待发货订单、回写运单或订阅回调 | 先找该平台、对应 API 动作和授权范围的直接证据 | 若只有承运商合成例程、Outbox 等通用模式，明确平台集成无证据；不要列猜测的接口、权限或已测回调。 |
| 已付款后分多笔退款、超时后能否再退 | [部分退款额度](../../../docs/scenarios/partial-refund-budget.md) | 付款级预算和单行尾差不同；未知保留额度，单纯支付回调幂等不能挡住不同退款申请。 |
| EasySDK 退款接口显示累计总额，如何确认第二笔部分退款 | [支付宝退款查单与台账](../../../docs/scenarios/partial-refund-budget.md#dispatch-alipay) | 同步累计额不是单笔金额，按原退款号验签查单。真实 SDK 与 MySQL 同链路实测，但支付网关为合成回环，不代表真实渠道或到账。 |
| 积分/魔鱼石兑换撤销按现价多返、返了两次、原扣账缺失 | [积分钱包按原扣账对账](../../../docs/scenarios/wallet-redemption-reversal.md) | 不要误入真实付款渠道的占额或查单；只读对账结果不能直接触发补返或扣回；若问如何在新流程只返一次，看同一场景的同库写入例程。 |
| 钱包流水查成小号、充值期间明细和分币种小计对不上 | [核对授权编号和一致读](../../../docs/scenarios/wallet-event-codes.md#statement-snapshot) | 先看两处编号是否完整、两个查询是否同一快照。仅限单库对账单。余额加背包的人群筛选另查下一条。 |
| 余额加可兑换背包总值超过 5000，兑换时人群跳变 | [钱包和背包价值筛选](../../../docs/scenarios/wallet-bag-segment.md) | 先问两边是否原子提交；快照不能修复已提交的中间态；不原子时看[成对发布](../../../docs/scenarios/wallet-bag-segment.md#paired-publication)，不是撤销退款问题。 |
| 提交下单排队时优惠券到期，为什么还是按券后价建了单 | [拿锁后再判有效期](../../../docs/scenarios/coupon-scoped-threshold.md)（表中「券行锁后复核截止点」） | 区分受理、占券、提交和付款时间；原单回放不重新判断有效期。这不是关单后的退券，也不是运营改报价。 |
| 券包一翻页就自动跳回第一屏，连续失效后想等用户手动刷新 | [限制自动重读](../../../docs/scenarios/coupon-wallet-expiry.md#bounded-refresh) | 看列表能否放弃旧结果，何时恢复刷新次数。区分页面重读、领券重放与下单用券。 |
| 券包角标比列表多、总数没变却翻页漏新券、没写状态但历史漏了刚过期的券 | [券包计数与翻页刷新](../../../docs/scenarios/coupon-wallet-expiry.md#live-pages) | 展示按发券记录查。同一响应共用读视图，续页校验版本和到期时间。[游标丢失或刷新后又出现已用券](../../../docs/scenarios/coupon-wallet-expiry.md#http-cursor)还要核对请求顺序，旧成功和旧错误都应忽略。下单可用额、抢券配额、离线推送送达另判。 |
| 报价和建单差一分，或每行应付都对但券和满减归属不同 | [按行号核对两层分摊](../../../docs/scenarios/coupon-scoped-threshold.md#numeric-line-ties) | 先核对优惠预算、参与行和行号顺序。若已定稿要查实收，转[独立行账](../../../docs/scenarios/order-price-reconciliation.md#discount-audit)。按件退尾差另查[部分退款](../../../docs/scenarios/partial-refund-budget.md#zero-cash-return)。 |
| 改券范围时两版都差一分却显示可用，或 0.29 元被读成 28 分 | [预览规则与整分校验](../../../docs/scenarios/coupon-scoped-threshold.md#scoped-preview) | 查门槛解析和逐行读配置。报价正确而建单分摊错误另查分摊明细。 |
| 限品券门槛怎么判 | [限品优惠券](../../../docs/scenarios/coupon-scoped-threshold.md) | 先分清结算预览与提交下单。报价只算范围和金额；同库核销另有改价、防重复用券及回滚实测；区分运营改券 SPU 和改全单活动，两项验证独立，不含跨库。 |
| 用券后实付低于报价，或整单收对了却疑似一行多记一行少记 | [核对原单价与折后行账](../../../docs/scenarios/order-price-reconciliation.md#discount-audit) | 区分单价差与每行入账差。需独立行账，不能用合计证明每行都对。只问优惠如何分摊，走[券与整单优惠](../../../docs/scenarios/coupon-scoped-threshold.md)。 |
| 组合支付各行都对仍怕渠道记错、多笔收款分录重投、复核中途更正 | [按收款和原行查分配差](../../../docs/scenarios/order-price-reconciliation.md#payment-lines) | 比较独立计划和实际入账。只给总额不能反推。区分支付回调去重、退款额度和事后查账。 |
| 卡和钱包合付金额都对，计划和实际却一起漏了零分项 | [按原单逐笔查覆盖](../../../docs/scenarios/order-price-reconciliation.md#full-payment-lines) | 先问每笔是否必须列全本单。指定商品分配需要独立范围清单。 |
| 同仓同款的零售价和会员价混用，或只作废一张价目表里的修订 | [按下单价目表复核](../../../docs/scenarios/order-price-reconciliation.md#price-book) | 先查原行价目表，再在该范围内核对两次参考价。缺历史身份时不能倒推，也不能自动退款。只关心券后行账则另查[定稿应付](../../../docs/scenarios/order-price-reconciliation.md#discount-audit)。 |
| 满十件换价后撤档、拆行凑件数或起批数上调后核对历史成交 | [按原行件数核对整版阶梯价](../../../docs/scenarios/order-price-reconciliation.md#tier-pricing) | 先问整行同价还是分段累进、按行还是跨行累计。仅验整版替换、原行独立且整行同价。只问券门槛转[限品券](../../../docs/scenarios/coupon-scoped-threshold.md)。 |
| 历史订单单价不符、报价后来才收到或追溯修订 | [按订单行核对两个时点的价格](../../../docs/scenarios/order-price-reconciliation.md) | 保留成交快照，问清报价生效和接收时间。[整段暂停](../../../docs/scenarios/order-price-reconciliation.md#withdrawal)不能沿用旧价。只作废指定修订且允许回退时，查[作废原件与接收时点](../../../docs/scenarios/order-price-reconciliation.md#cancel-revision)。当前列表查[商城价格发布](../../../docs/scenarios/catalog-sku-price-publication.md)，提交下单的优惠复算看[限品券结算](../../../docs/scenarios/coupon-scoped-threshold.md)。 |
| 当天没新报价，想查看日末卡价；或补录后历史价变了 | [卡价日末估值](../../../docs/scenarios/card-price-as-of-day.md) | 区分估值沿用、当日成交与原来报出的版本；若已存四位小数丢失，先查[定点精度](../../../docs/scenarios/card-price-precision.md)，不是换日界。 |
| 卡价缩位、回填中断、变价总额对得上但事件错位 | [卡价回填核账](../../../docs/scenarios/card-price-precision.md#checked-backfill) | 区分源值已损失和目标转换有损。先查事件与逐列值，变动额单独保存。按某日找最后一条报价查日末估值，订单成交价与报价差异查订单核价。 |
| 日末卡价快照行数与总额相同却少卡，或写入超时后不敢补写 | [按日期、卡号和报价逐行复核](../../../docs/scenarios/card-price-as-of-day.md#checked-publication) | 对照独立任务清单和审核稿，原版未知时只读核查。四位小数迁移看[回填核账](../../../docs/scenarios/card-price-precision.md#checked-backfill)。 |
| 补录卡价影响后面几天，日末估值保留上次发布 | [估值快照与受影响日期](../../../docs/scenarios/card-price-as-of-day.md#late-quote-snapshot) | 下一笔有效报价截断沿用；同价换时点也有差异。小范围重算，不是涨跌榜、扩列或实时成交。 |
| 两页行情重叠，同号改价、挂牌与成交分类变化，写库报 1062 或提交结果未知 | [跨页去重与回执核对](../../../docs/scenarios/card-grade-return.md#page-replay) | 先问编号是否标识不可变事件，再核对原始编号、规范事实、成交与已提交页。只验证合成回环 HTTP 经 Go、PyMySQL 到 MySQL 排行，未验证来源修订历史榜单。 |
| 卡价回包同一行有两个价格，挂牌状态被覆盖，或重复 Items 让整页变空 | [行情字段冲突](../../../docs/scenarios/card-grade-return.md#duplicate-fields) | 先在原始 JSON 中检查同一对象的字段。冲突页暂停交付，更正后再拉。另行处理跨行重复成交号、跨页去重和落库幂等。 |
| 同笔成交同时标裸卡和 PSA10，交换标签顺序后挂价对象改变 | [逐行查评级标签冲突](../../../docs/scenarios/card-grade-return.md#tag-conflict) | 先查辅助表原行，区分目录同身份多号和行情本身重复成交。 |
| 球星卡卖家标题只有一个满分，低分别名、评级卡借裸卡高分或目录重号 | [成交卡片目录身份](../../../docs/scenarios/card-grade-return.md#catalog-identity) | 先核对同组完整身份和该 ID 自身标题分，再区分挂牌和成交归属。需独立核实标签；照片鉴真、自动评级及该链路写库未验。 |
| 卡价 JSON 有字符串金额、美元空或无时区日期，挂牌能不能进涨跌榜 | [卡价来源合同](../../../docs/scenarios/card-grade-return.md#intake-contract) | 先匹配真实成交状态与时间，未知不入榜；单页分类与[多页入库](../../../docs/scenarios/card-grade-return.md#page-replay)分别标注范围。 |
| 同一卡不同评级都涨、排行榜却显示跌，或最新价跨档后没了前价 | [卡片同评级涨跌和分档](../../../docs/scenarios/card-grade-return.md) | 区分成交身份、最新价分档与按成交行统计；不是日末沿用或小数精度。 |
| XAUTOCLAIM 返回空批但下一游标不为 0-0，后面的发货提醒却没接管 | [接管游标和下一趟复扫](../../../docs/scenarios/shipment-task-lease-recovery.md#claim-cursor) | 空正文不是本趟完成，也不是被裁剪；单独处理 deleted_ids，Redis 接管不代替数据库租约或承运商对账。 |
| 恢复旧 RDB 后，已确认的发货提醒又出现、快照后的新任务消失，或 DONE 回执件数不符 | [旧快照下的补扫与回执复核](../../../docs/scenarios/shipment-task-lease-recovery.md#rdb-rollback) | 先确认 MySQL 没有一起回退。旧待确认按结果核对，丢失提醒按到期任务补扫，回执异常不确认。双库同时回退和承运商是否接单需另行核查。 |
| Redis 重启丢 Stream、旧 ACK 打到新代或消费组重建看不到待办 | [发货唤醒重建](../../../docs/scenarios/shipment-task-lease-recovery.md#restart-generation) | 按代隔离 Stream、用原票据 ACK、查组起点、MySQL 补扫；真实承运商结果未知则另查原单。 |

已知技术栈时先匹配同版本或明确兼容范围。用 MySQL 的项目先呈现已实测的 MySQL 方案；只有 PostgreSQL 证据时说明不能直接视为 MySQL 已实测。用户未提供消息设施时，先给已收录且依赖更少的起点，再按已有 Broker 列选项。每种方案各自引用验证；NATS 实测不能替代 RocketMQ，单库事务不能代表跨库或真实渠道。

[问法夹具](catalog-cases.json)供检查目录到例程的链路；脚本不会调用模型，不评测生成答案。

同一订单采集地址返回 200、但已经换新实例时，查[旧工单的实例身份](../../../docs/scenarios/order-service-monitoring.md#watchdog-instance-identity)。只欠心跳或接收端刚重启时，看同页的其他监控核查，不用地址推断身份。

支付核查库手工复制后结构正常但漏已付订单时，先查[WAL 候选和截止清单](../../../docs/scenarios/payment-notify-idempotency.md#sqlite-wal-handoff)。若原库本身已经漏单而不是复制丢数据，再用同页独立清单核查，不把任一旧副本直接升为主库。

自提坏消息不断重投、正常预约暂时写失败时，看[自提死信和重试](../../../docs/scenarios/pickup-reminder.md#pickup-dead-letter)；队列整机重启积压另查同页的停机补扫。

首页访问旧格式秒、新格式毫秒，先按[来源和格式版本验单位](../../../docs/scenarios/visit-pv-uv.md#epoch-unit-contract)。同一单位但会话时区不同，或滚屏跨日要求按入口归属时，读该场景对应的其他小节。

元旦把同一周报拆成两周、或日付费人数相加重复时，查[北京时间 ISO 自然周](../../../docs/scenarios/daily-sales-day-boundary.md#iso-week-report)。最近七天滚动及日归档跨年覆盖分别读同页专节。

删掉旧 Redis 消费者后发货漏单、正文仍在且待确认归零时，查[先接管再退役](../../../docs/scenarios/shipment-task-lease-recovery.md#retire-consumer)。若正文已被裁剪则查同页裁剪补扫。

发货 Excel 行数没少，但长备注缺尾字或短备注换行过多时，查[单格上限与分段回读](../../../docs/scenarios/shipment-header-pagination.md#long-shipment-note)。若整张单的多票包裹占多行，另读同页明细分表方案。

- 发货 CSV 拼表多算件数先查[明细与订单头唯一性](../../../docs/scenarios/shipment-file-import.md#line-guard)。查询列表翻页少单再看发货单分页。

- 扫码后更新运单导致包裹消失或同版状态相冲突，查[回调落库](../../../docs/scenarios/shipment-scan-admission.md#callback)。若仅翻页时少显示包裹，先核对发货单分页。

- 仓区停扫被全局默认值覆盖查[仓区开关](../../../docs/scenarios/warehouse-quota-reload.md#guard)。单票扫码回执字段重复则查扫码回执入列前校验。

- 退款申请在本地预占时等付款锁超时，查[原号重试与重算余额](../../../docs/scenarios/partial-refund-budget.md#busy)。若请求已发给渠道，须先查渠道结果。

- 商品页库存查询反复重连，先区分[多地址换序](../../../docs/scenarios/inventory-read-availability.md#dns-membership)与旧节点被摘除。库存写回顺序错误另查库存回填。

- 搜索结果中已下架商品重新出现，查[库存索引版本与刷新](../../../docs/scenarios/stock-display-out-of-order.md#lucene-stock)。按价格翻页重复则查商品搜索快照。

- 回流券候选没换人但排除原因变化，检查[冻结资格明细](../../../docs/scenarios/coupon-claim-quota.md#frozen-flags)。实际发券前的撤回复核另查同页当前资格。

- 盲盒列表实时查价时货号与请求不符，查[回包 SKU](../../../docs/scenarios/box-list-price-view.md#sku-echo)。历史订单查当时生效价走订单核价。

- 新客 LTV 因商城与抽奖重复上报同笔支付而偏高，先查[收款流水重叠](../../../docs/scenarios/signup-payment-ltv.md#capture)。若是退款发生日与实收日不同，再查净额窗口。

- 盲盒列表并发查价被短超时拖累或 503 后要重试，查[Java 报价等待隔离](../../../docs/scenarios/box-list-price-view.md#java-quote)。实际下单价格核对走订单核价。

- 发货待发表清理后重传，查[本地归档回执](../../../docs/scenarios/shipment-outbox-event.md#archive)。承运商是否已实际开单需按渠道查单。

- 发货 ZIP 只有一份清单，但 rows 重复或为 true，查[清单行数校验](../../../docs/scenarios/shipment-export-filter.md#manifest-rows)。若报表本身少票，需另对可信运单明细。

- 退款在截止日前成功、次日入账影响七日净买家，查[事后核对](../../../docs/scenarios/daily-sales-day-boundary.md#cutoff-audit)。办理退款本身另查退款流程。

- 购物车改量后断线或未收到回包，先查[改量结果未知](../../../docs/scenarios/cart-hold-quantity.md#watch-unknown)。下单库存占用另核对权威回执。

- 承运商询价排队来不及等响应，查[本地额度预约](../../../docs/scenarios/quote-request-quota.md#quote-dispatch)。多个入口共用总额另查同页共享限流。

- 盘点补传已归档，复核意见冲突或回包丢失，查[逐条复核决定](../../../docs/scenarios/warehouse-stocktake-reconciliation.md#review-decision)。尚未封账的流水冲突先核原始扫码。

- 库存快照的数字或布尔货号误匹配同名文本，查[文本货号校验](../../../docs/scenarios/stock-display-out-of-order.md#text-sku)。合法快照乱序仍需核对版本。

- 供应商运单对账 CSV 只剩表头，查[独立行数与零单发布](../../../docs/scenarios/shipment-export-filter.md#settlement-count)。订单销售日报另按支付渠道封账。

- 未付款订单关单前已经归还部分库存，查[关单转复核](../../../docs/scenarios/order-unpaid-timeout.md#pg-prior-release)。仅缺预留行时还要确认是否仍全量占用。

- 订单送积分收到重复发布确认，查[回执对应哪版正文](../../../docs/scenarios/paid-order-reward.md#publication-receipt)。确认到账需查奖励流水。

- 两批订单积分交错进入同一流，条数吻合但怀疑漏发，查[交错批次核账](../../../docs/scenarios/paid-order-reward.md#interleaved)。仅单条回执重试查同页发布号。

- 发货 CSV 订单头都匹配，合计却变负或负数冲减出库，查[明细件数与整批上限](../../../docs/scenarios/shipment-file-import.md#units-range)。重复行放大件数查同页明细重叠。

- 发货 CSV 分次导出有重叠，或提交回执丢失需要重传，查[按业务行跨批入库](../../../docs/scenarios/shipment-file-import.md#persist-lines)。同批重复行仍应在关联前拒绝。

- 退款或零分退件仍在等待，订单行却显示空闲，查[未决标识缺失](../../../docs/scenarios/partial-refund-budget.md#missing-pointer)。查不到原申请时另按重启恢复流程核实外部凭据。

- 旧退款仍在，想恢复行关联或有多个候选，查[按审批核对未决退款](../../../docs/scenarios/partial-refund-budget.md#restore-pointer)。仅拦截新单查同页未决标识缺失。

- 列表报价只返回一件商品却带大量扩展数据，或 gzip 解压后变大，查[单价正文上限](../../../docs/scenarios/box-list-price-view.md#quote-size)。正常大小但货号不符查同页货号回显。

- 排行榜同分奖励在恢复后少人，审批和资格却相同，查[按封榜分数复算](../../../docs/scenarios/leaderboard-award-cutoff.md#recheck-ties)。只想选固定席位时先核对活动规则。

- 排行榜分数和发奖名单一起恢复到旧版本，本地重算也一致，查[发分前核对独立审批原件](../../../docs/scenarios/leaderboard-award-cutoff.md#award-archive)。仅名单漏人可先按封榜分数复算。

- 配送时限改完接单仍读旧值，先用新会话核实落库。数据库已更新时查[路由缓存与回填](../../../docs/scenarios/carrier-routing-edit.md#route-cache)，库内仍旧时查同页嵌套编辑和版本冲突。

- 配送路由改完，另一个接单进程没收到更新或断线重连后还在用旧时限，查[跨进程刷新](../../../docs/scenarios/carrier-routing-edit.md#pg-notify)。同进程旧查询晚到看该页缓存回填。

- 双券建单写了一半退出、提交没回包或重开后只核销一张，查[原订单与券归属核对](../../../docs/scenarios/coupon-scoped-threshold.md#checkout-interruption)。连接模式不提交查同页事务模式。

- 同库双券订单已确认未付关闭，旧取消重放怕误退新单用券，查[按原订单整批退券](../../../docs/scenarios/coupon-scoped-threshold.md#return-pair)。付款未确定先查原单，已付款退款另看活动规则。

- 首付更正错移同名付款、付款归属审批漏行，查[按批核对原付款与新旧账号](../../../docs/scenarios/first-payment-cohort.md#owner-approval)。若整笔付款无效，改查同页作废配对。

- 运单回调写锁超时或扫码状态提交被读事务挡住，看[状态快照整笔重试](../../../docs/scenarios/shipment-scan-admission.md#callback-busy)。若包裹已被级联删除，查同页回调事务和底单恢复。

- 运单回调锁忙耗尽后重投、扫码状态入库后漏发确认，看[状态快照重投](../../../docs/scenarios/shipment-scan-admission.md#callback-redelivery)。按扫描流水做报表去重则查同页 scan-relay。

- 未登记运单堵住后续签收、运单补登记后恢复隔离快照，查[运单隔离和恢复](../../../docs/scenarios/shipment-scan-admission.md#callback-handoff)。原始报文无法解析则看同页坏消息隔离。

- 活动提示清空后旧金额又出现、活动横幅隐藏但详情残留，看[请求顺序与双控件清除](../../../docs/scenarios/localized-promotion-template.md#view-clear)。配置平台推送旧文案则查同页发布版本。

- 提前退库存后付款回调、预留已释放还能标已付吗，查[待付单的释放记录与付款竞争](../../../docs/scenarios/order-unpaid-timeout.md#pg-payment-release)。若已关单且渠道已扣款，还须核实外部交易并处理补偿。

- 库存已退付款复核漏单、支付回调重发重复建复核单，见[交易号和本地处理结果](../../../docs/scenarios/order-unpaid-timeout.md#pg-payment-decision)。渠道是否扣款仍须单独查证。

- 报价作废通知被撤销、误撤报价恢复后历史差价，查[按接收时间恢复原修订](../../../docs/scenarios/order-price-reconciliation.md#reinstate)。新发报价或暂停销售看同页版本和撤价规则。

- 恢复报价后组合支付差额、报价恢复要重摊优惠吗，查[原分摊与渠道归行](../../../docs/scenarios/order-price-reconciliation.md#restore-payments)。只查单价则看同页撤销作废。

- 配送改址后附近列表仍有旧单、已领运单从半径索引移除，查[配送预览增量更新](../../../docs/scenarios/shipment-dispatch-radius.md#radius-changes)。实际归属冲突看同页整批领取。

- 运单退回后旧列表还能领吗、运单坐标没变领取版本已过期，查[预览与领取版本](../../../docs/scenarios/shipment-dispatch-radius.md#preview-claim)。只排查地址变化导致漏单时看同页增量预览。

- 月台候补转正漏通知、补位后取消仍显示未读提醒，查[月台站内提醒](../../../docs/scenarios/dock-slot-booking.md#promotion-inbox)。司机二次确认与外部短信送达仍待验。

- 盘点服务重启继续翻页、数据库字典序漏掉同序SKU，查[同机清单行号续页](../../../docs/scenarios/sku-catalog-pagination.md#stored)。跨主机共享仍待验。

- 盘点旧清单晚到覆盖新版、SKU同一批次两份清单冲突，查[清单发布顺序](../../../docs/scenarios/sku-catalog-pagination.md#ordered-publish)。商品库存数量回填乱序另查库存展示。

- 发货日志重投后重复计数、同一发货事件两种状态，查[日志重放核对](../../../docs/scenarios/shipment-async-log-state.md#replay)。补交运或业务消息补发应另查发货事实与 Outbox。

- 发货日志隔天重跑重复统计、迟到冲突撤回已发货计数，查[跨批日志核对](../../../docs/scenarios/shipment-async-log-state.md#history)。业务交运结果仍需回查业务库。

- 同一发货ZIP并发入库、发货包换批号重复导入，查[压缩包回执和逐票核对](../../../docs/scenarios/shipment-export-filter.md#zip-receipt)。仅行数类型错误查同页清单校验。

- 不同快递公司运单号相同被去重、发货ZIP传错承运商，查[承运商范围内的批次回执](../../../docs/scenarios/shipment-export-filter.md#carrier-receipt)。单一来源可看同页单来源入库。

- 扫码枪探活成功后又断网、终端心跳回复迟到误派工，查[单终端探活超时](../../../docs/scenarios/terminal-disconnect-status.md#periodic)。重启恢复旧值看同页重启探活。

- 大屏重连扫码枪同时探活、掉线终端反复探活拖慢正常设备，查[分批调度与退避](../../../docs/scenarios/terminal-disconnect-status.md#fleet)。只查单台设备应答过期看同页周期探活。

- 多笔订单跨日纠错、两天订单互换归属日期，查[双向迁单](../../../docs/scenarios/daily-sales-day-boundary.md#order-moves)。区分订单归属与收付款发生时间。

- 运单回调同版本冲突堵队列、隔离的扫码状态与底单冲突，查[同版异值接管](../../../docs/scenarios/shipment-scan-admission.md#callback-conflict)。若无底单则看同页补登记。

- 仓库价库扩容后另一进程读不到新价、退货计价遇到MDB_MAP_RESIZED，查[读进程重新映射](../../../docs/scenarios/catalog-sku-price-publication.md#map-resized)。写入方报 MDB_MAP_FULL 查同页导入扩容。

- 旧页面删除购物车误删重加商品、购物车移除和改数量同时提交，查[按预留身份与版本移除](../../../docs/scenarios/cart-hold-quantity.md#remove-hold)。实际冻结库存时另查同页库存回执。

- 拣货配额改对后仍不更新、仓库配额重载遇到错误类型标签，查[拒绝异常标签后恢复](../../../docs/scenarios/warehouse-quota-reload.md#tag-reload)。若加载成功却混用新旧值，核对同页文件发布清单和请求快照。
