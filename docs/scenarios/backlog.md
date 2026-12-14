# 场景库待验证事项

| 场景 | 候选和缺口 | 当前验证状态 |
| --- | --- | --- |
| [目标仓库镜像架构](registry-image-platform.md) | 大型索引与附加制品分类、实际运行时选取、ACR/ACK 鉴权、签名、镜像层、OSS 交接 | 回环 Registry 已验扁平索引、config、[嵌套与缺标签时暂停发布](registry-image-platform.md#unresolved-platform)及[有界全树核对、重复路径、分支 404 与原摘要恢复](registry-image-platform.md#tree-audit)。另验已核对的合成层文件直接在 Linux 主机启动；未验证容器内入口或云平台。 |
| [卡价日末估值](card-price-as-of-day.md) | 大报表增量定位、并发发布、输入保留和 BI | ClickHouse 22.8 已验有界周期两版差异、旧版回看及沿用日期，未做生产发布。 |
| [卡价小数精度与回填](card-price-precision.md) | 真实接入方、分片本地表、迁移水位与追平 | MySQL → ClickHouse 22.8 单节点小表、扩列与重新回填已测；未运行实际 CDC、Distributed 或 Quick BI。 |
| [卡片同评级涨跌](card-grade-return.md) | 生产评级和变体键、动态分页快照、跨源身份、补录修订、筛选口径和性能 | MySQL 同评级分档与 Go 回环[重复字段拒绝、更正重读](card-grade-return.md#duplicate-fields)分别实测。已验[Go 经 PyMySQL 入库到排行的重叠页、冲突与重试](card-grade-return.md#page-replay)，未接真实市场、BI 或快照发布。 |
| [首页访问量与登录人数](visit-pv-uv.md) | 采集完整度与入口裁决、分区增量重建、多发布者、BI 与性能 | MySQL、ClickHouse 26.11 嵌入式及 22.8.5.29 Server 已分别实测。22.8.21.38 单节点另验[同版冲突拒发与整批恢复](visit-pv-uv.md#revision-conflict)，未接真实来源。 |
| [首次付费统计与补录](first-payment-cohort.md) | 真实渠道资格、历史基线切换、实际报表作业、版本保留、高并发写、撤销的历史时点重放 | MySQL 已验全历史重建及同库只追加付款的并发影响日期；另验同库版本发布、争锁、回滚与旧版重看，另外实测撤销错误支付的首付后移与归零，未联调 BI 或报表作业。 |
| [商城 SKU 价格发布](catalog-sku-price-publication.md) | 正式历史价格确认、迁移切换、Java 空值映射、缓存失效与真实列表 | MySQL 已验扩列默认、已发布最低价、下架、空价及旧回填争锁与重试；另验无价排最后、类型化续页及变价时快照对照，未验列表规模和快照发布。 |
| [箱子访问与实付口径](box-visit-sales-scope.md) | 实际 BI 与原始键映射、产品历史采集和补录、覆盖证明、访问到支付归因 | ClickHouse 22.8 已验未知和 0，并独立验证目录现值与下单时有效分类、缺失及重叠；未验证任一生产来源或转化。 |
| [箱子发布与奖品事务边界](box-gift-transaction-boundary.md) | 实际 Mapper、数据库锁依赖、多层嵌套容量、多数据源和审计补投 | Spring 两类代理＋MySQL 已验读可见性、回滚、自调用；另实测 Hikari 池耗尽与提交后监听器新事务和原绑定连接对照。未验证真实发布入口或可靠事件交付。 |
| [登录会话故障与恢复](login-session-availability.md) | 多主机撤销同步、Sentinel 切换、网络黑洞、Boot/Security、JWT 刷新与撤销 | Python HTTP + 单 Redis 已验停机、RDB 恢复、空库重登、退出重试及真实过期，另验 SET/GET/DEL 断连与[暂扣回复导致的读取超时](login-session-availability.md#read-timeout)，含 GET 空值。另验[旧 RDB 与同机 SQLite 逐会话核对](login-session-availability.md#stale-rdb)，两库同时回退仍会恢复已撤销记录。Spring Session/Tomcat 独立验证停库 503、RDB 恢复与旧 Cookie 401，未接 Boot/Security。 |
| [库存展示防乱序](stock-display-out-of-order.md) | 真实 TCP 发布失败、多 Worker、AOF、Redis/Broker 集群切换和实际页面性能 | 已验 MySQL＋Redis 乱序、冷键、回滚和固定 TTL 回源；单 JetStream 文件存储另验停机保留待发、恢复补投、消费重投和旧消息不回建；另验故意不交付真实 PubAck 时窗口内外同号复投、业务版本判重和 TTL 不延长；另验 Redis 单节点旧 RDB 恢复后的受控代号切换，不含自动故障转移。 |
| [ClickHouse 跨分片商品当前版本](clickhouse-product-current-version.md) | DTS 实际目标核查、源版本语义、历史迁移、不可达与复制 | ClickHouse 22.8 两实例已验可变键、跨片旧版本与删除及并列冲突；未接 DTS 或线上集群。 |
| [下单结算抢最后一件库存](checkout-stock-reservation.md) | 热点库存负载、连接池和主从切换、真实支付与跨库预留 | 已验 Java/MySQL 同表建单和释放、1205/1213 整笔回滚与有界重试，以及提交请求/回包丢失后的同键恢复；未验证支付渠道。 |
| [限品优惠券门槛](coupon-scoped-threshold.md) | 组合版本跨库与缓存、热点根行吞吐和锁超时、多张券或多档活动、已付款后退券规则 | MySQL 已验单券规则改版；已验一券一档活动独立改版、以及同库根行联合发布；已验证预览一次分类生成可用/不可用列表。同库未付关单退原占用已另验；未验证多活动、Java Mapper、跨库、现网规则或迁移。 |
| [前后 N 次活动候选](draw-window-candidates.md) | 来源闭轮凭证、取消和纠错、多写者、真实活动接入 | MySQL 隔离验证事件窗、参与者去重、闭轮与重投；没有选择获奖人或发放。 |
| [活动提示模板热更新](localized-promotion-template.md) | 实际联动权威版本、实例磁盘丢失与跨机切换、权限与数据库灾备 | [Nacos 订阅及同机重启](localized-promotion-template.md#nacos-restart)已验，另验[独立 MySQL 权威记录](localized-promotion-template.md#release-authority)拒绝有效旧备份；二者未组合实测。 |
| [仓区配额热更新](warehouse-quota-reload.md) | etcd 与文件同时回退、真实挂载、多发布者、外部调度终态、结束标识保留和只读副本延迟 | 已验[两仓 YAML 切换](warehouse-quota-reload.md#yaml-file-release)及[独立 etcd 拦截旧计划](warehouse-quota-reload.md#etcd-picking-admission)。MySQL 已验整版发布、引用回收锁和同库提交前后强停，未验实际派单。 |
| [合成活动候选查空](activity-candidate-filter.md) | 实际活动 API、测试类型规则、分页插件、大 ID 列表 | 已验 MyBatis-Plus＋MySQL 窗口与候选空集；无真实权限或上游查询。 |
| [邀请贡献榜翻页](invite-contribution-ranking.md) | 大榜、发布者互斥、版本保留、双源对账完成协议、真实 API 鉴权与退款口径 | 已验 MySQL 实付榜固定版本；另验实时和固定月消费筛选、零佣金、待统计与页码一致。固定版仅小表，不含并行发布；另验受控删除及[现行指针与退役留存](invite-contribution-ranking.md#active-snapshot-retention)，含同范围争锁、逻辑时钟边界及回滚，未验实际回收调度、大榜或迁移。 |
| [循环任务领奖重试](repeatable-reward-claim.md) | 授权作废、扣回策略、发请求前强停、多 Worker、真实补发审批及历史修账 | 同库已验固定轮次、进度去重、作废拦截；回环 HTTP＋MySQL 已验合成发放断开、查原号、本地失败后恢复和[余额异常拦截与原号重提](repeatable-reward-claim.md#missing-points-account)。未接实际积分服务。 |
| [手工补发积分对账](loyalty-grant-reconciliation.md) | 真实批次审批、资格冻结、既有异常账目核查、跨服务钱包和批次吞吐 | MySQL 已验双写条件不一致、读预览、原键并发重放、缺钱包及回滚；无线上数据。 |
| [佣金结算重放](commission-settlement-replay.md) | 实际合同费率、结转后持久化核对与追缴、批量结转与提现 | MySQL 已验实付时点归属、只追加固定清单；同库独立验尚未结算的按付款累计退款冲回，并另验与结转并发时的双流水、回滚与晚到待核对。未验实际渠道、反向账本结算、真实月报或提现。 |
| [支付回调重复与冲突](payment-notify-idempotency.md) | 真实渠道查单/关单竞争、回调验签与退款结果、重复扣款对账 | EasySDK 已验支付串签名，并另验回调签名到 MySQL 合成入账；MySQL 已验同笔换通知、第二笔入待对账与本地待履约；SQLite 对账分类和 Java/MySQL 释库后迟到付款为独立实验。未验证真实渠道、退款/履约执行、Redis 或跨库联合。 |
| [一笔付款多次部分退款](partial-refund-budget.md) | 真实渠道查询与权威结果映射、实际调度、H2 提交调用内部故障与掉电、历史迁移及退券/运费规则 | MySQL 已验原付款预算与商品行快照、按件退和尾差；H2 已验[冻结与结算回滚、原号重试和调用方事务隔离](partial-refund-budget.md#h2-transaction)，另验正常退出和[提交前后强停核账](partial-refund-budget.md#h2-crash)，默认延迟曾丢失最后写入。MySQL＋回环 HTTP 合成渠道另验回包丢失、接管查原号及延迟可见；EasySDK 2.2.3 另以回环签名桩验证累计与单笔字段、状态和身份核对；另有同一真实 SDK 回环与 MySQL 台账的组合实测（累计额不入单笔、拒绝错号/差额及重复确认）；MySQL 另验按时限查询与达到上限转人工但保留额度；另验发送进程在回环 HTTP 之前和网关已收而未回包时实际 SIGKILL；未验真实渠道、网关或 MySQL 服务强停、掉电或自动调度。 |
| [积分兑换撤销返还对账](wallet-redemption-reversal.md) | 真实 API 授权、断线结果未知、覆盖凭证来源、历史关联缺失与部分撤销 | 已验 MySQL 只读分类及一次全额返还、并发和余额回滚；另验不同扣账同钱包并发，行内累加避免余额覆盖；未验其他扣减路径、跨库与生产迁移。 |
| [钱包和背包价值筛选](wallet-bag-segment.md) | 真实跨库事件接收、纠错发布、实际报表和充值/核销等其他变动 | 已验同库单查询、拆读、分开提交中间态，以及以共同序号成对发布；未联调真实 CDC、跨库或生产。 |
| [未付款订单到期关单](order-unpaid-timeout.md) | RocketMQ 云版客户端、真实调度集群、可靠发消息与 DLQ | 已分别实测 OSS RocketMQ + MySQL、JetStream + MySQL 单节点和补扫；另验 JetStream 上限告警与补扫，未实现持久化告警或自动 DLQ；真实云版和生产链路未覆盖。另验 Quartz RAMJobStore 错过点和手动触发独立补扫，另验单节点 JDBCJobStore 在关单事务提交前后强停的实际重放；未验 PowerJob、数据库停机和多节点接管。 |
| [发货任务超时重领](shipment-task-lease-recovery.md) | AOF 与双库同时回退、主从切换、长期补扫退避、外部幂等、跨服务异常 | 已验 MySQL 单库、[过期心跳不复活](shipment-task-lease-recovery.md#mysql-lease-renew)及 [PostgreSQL 锁后验期与超时重试](shipment-task-lease-recovery.md#pg-lease-wait)。Redis/Pg 已验[等锁过期、回滚保留待确认和接管 ACK](shipment-task-lease-recovery.md#stream-db-lock)，待验真实强停。Redis＋MySQL 已验裁剪补扫、无持久化重启代隔离、组起点和[旧 RDB 恢复后的防重与补漏](shipment-task-lease-recovery.md#rdb-rollback)。 |
| [快递下单结果未知](carrier-create-unknown.md) | 首次收件前的上游重投、核查裁决与解锁、商户权限及可见性、交运回写、跨主机接管 | 本机 HTTP＋SQLite 已验未知查原单、分类回执重放、[冲突去重与重启后待核查](carrier-create-unknown.md#conflict-review)、[收件后强停和处理回滚恢复](carrier-create-unknown.md#receipt-inbox)。承运端为合成夹具。 |
| [默认地址与发货快照](shipment-address-snapshot.md) | 真实授权、商户地址作用域、队列补派、渠道改址/撤单 | MySQL 已验默认与版本隔离、两种争锁及未知不换号；未联调真实渠道。 |
| [商城拆包与原订单行分配](shipment-order-line-allocation.md) | 实际历史行身份、多订单合包、真实交运撤销、WMS/承运商联调 | MySQL 已验原行分配和取消争锁；加回环 HTTP 另验丢回包后只查原号并保留原占用。未迁移旧表。 |
| [发货导出筛选](shipment-export-filter.md) | 生产插件改写、真实身份与角色规则、多店铺和大文件/对象存储 | 已验 MySQL 分类和 MyBatis/Connector/J；另验 MySQL 单店授权代号＋回环 HTTP 的撤权、发布竞争和重新授权，未验生产身份、已开始传输、真实 Excel 或对象存储。 |
| [发货文件导入](shipment-file-import.md) | 跨请求续传、MySQL 多文件事务、大表分批、授权与清单冻结、跨批次冲突、供应商模板与留档 | openpyxl 已验[尾行重扫](shipment-file-import.md#short-sheet-range)，另与 SQLite 联调[本地多文件整批登记](shipment-file-import.md#multi-file-batch)，含并发与回滚。Werkzeug 已验[同一请求多表上传](shipment-file-import.md#multipart-batch)、超限清理与断线查回执。已验 POI 文本、重复表头、HTTP 单工作簿和 MySQL 回滚；AutoPOI 另验隐藏页、读取与归档分离；POI/MySQL/JDK 回环 HTTP 另验提交后断开与原回执重放、按供应商只读查回执和提交前不可见；另验两个并发上传的回执锁等待、换表和首份回滚。未验证并发压测、真实供应商、Servlet 临时件、图片或业务留档。 |
| [发货落库后发布事件](shipment-outbox-event.md) | 高并发积压、外部副作用、CDC 初始全量、源切换、日志重置和清理竞态 | MySQL + JetStream 已验重发及[自增水位漏晚提交事件](shipment-outbox-event.md#late-commit-outbox)，以及[完整物流状态快照防倒退](shipment-outbox-event.md#status-snapshot-revision)、[按每单连续序号补齐增量](shipment-outbox-event.md#ordered-delta-gap)；真实 MySQL 行日志及 SQLite 下游已验断点、回滚、同源轮转和旧文件丢失拒绝；另验真实 MySQL → Canal Server → RocketMQ → SQLite 的提交多行和回滚过滤，消费重投另测；同一源同文件另验已保存位点补读，以及文件落后时源端重发、消费去重；已对照保留位点与空目录（无预设起点）重启；同源同文件另验误跳末尾后恢复旧备份、补漏且重放不多算；另验恢复前拒绝缺失、截断和来源校验不符的备份，可信备份可补发；未验 Canal 原生损坏处理、实际日志清理/换源、内部发布确认丢失、GTID 或 ONS。 |
| [未付款订单到期关单](order-unpaid-timeout.md) | 渠道迟到扣款和退款、跨库库存、不同订单同时关闭的负载、共享 SKU 冲突及生产重试 | 已验同库多 SKU、只归还本订单的预留，以及[并行跳过订单锁和库存超时回滚后补扫](order-unpaid-timeout.md#mysql-parallel-close)；外部渠道和跨库不能套用同库结论。 |
