# Middleware Component Lab

[![CI](https://github.com/mengxiangsama/middleware-component-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/mengxiangsama/middleware-component-lab/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**描述业务场景，让 Skill 直接给出对应的解决方案。** [middleware-solutions](#在-codex-项目中使用方案库-skill) 从[场景方案库](docs/scenarios/README.md)检索已收录的方案，说明推荐理由、替代方案、组件分工、接入步骤和实际验证范围。

内容围绕 **业务问题 → 解决方案 → 中间件 → 可运行示例 → 验证证据** 组织。先判断怎样解决问题，再选择所需组件；同一场景可以有多个方案，一个方案可以组合多个组件。

## 项目想做到什么程度

- **选得明白。** 先给有适用条件的推荐，再比较已有替代方案的前提、成本和取舍。信息不足时给有条件的建议，并指出影响选型的关键缺失条件。
- **接得进去。** 说明组件各自负责什么、数据怎样流转、在项目哪里接入，给出最小依赖、配置、代码位置和运行命令。
- **验得出来。** 对照业务前后状态给出成功标准和核对方法，说明重复执行、并发竞争、失败重试、补偿与恢复边界；每个方案分别链接版本、日期、环境和实际验证证据。

覆盖范围以场景页为准。没有匹配方案时明确说明库内缺口，已有方案不适用时说明原因；未验证候选记录在[待办](docs/scenarios/backlog.md)，不作为已验证方案提供。

## 比如：订单超时怎么设计？

可以在该仓库的 Codex 会话中调用 Skill：

```text
$middleware-solutions 订单超过 30 分钟未付款，怎样自动关闭并防止漏处理？
```

[未付款订单到期关单](docs/scenarios/order-unpaid-timeout.md)围绕这个问题比较以下路径：

| 方案 | 适用条件与组件分工 | 当前仓库证据 |
| --- | --- | --- |
| 定时扫描 + MySQL 8.0 条件关单 | 订单和库存同在 InnoDB，扫描找候选，短事务重验状态并归还多个 SKU | [已实测](labs/mysql-order-timeout/README.md)付款争锁与首项失败后整体回滚；非调度器联调 |
| 定时扫描 + PostgreSQL 条件关单 | 订单和库存同在 PostgreSQL、允许一定触发延迟时的起点；扫描器找候选，业务事务重新判断状态和到期时间，并处理库存归还 | PostgreSQL 扫描 SQL 与条件关单事务已独立实测；不等于真实调度器联调 |
| JetStream 到期唤醒 + MySQL 扫描兜底 | 已有 NATS：消息及时触发，扫描独立补漏，共用一套关单逻辑 | [真实组合实测](labs/nats-mysql-order-timeout/README.md)覆盖漏发、真实重投和 Broker 停机跨过到期点 |
| RocketMQ 延时消息 + MySQL 扫描兜底 | 已有 RocketMQ：消息到期唤醒，独立扫描补漏，共用幂等关单事务 | [真实组合实测](labs/rocketmq-mysql-order-timeout/README.md)覆盖延迟、重投和漏发；非云 ONS 联调 |

Skill 的回答应继续说明付款与关单竞争、重复触发和库存释放，链接可运行示例与核对方法，并指出迟到扣款、跨库库存等未覆盖边界。场景页还保留 JDK 进程内定时检查的独立实验及其重启丢任务等限制，不能将它单独当作可靠关单方案。

使用优惠券的订单还要处理「关单退券后，下一单已用了同一张券」：[同库退券示例](docs/scenarios/order-unpaid-timeout.md#timeout-coupon-return)验证退原占用、旧关单不抢新单的券、退券不续期。

这里展示选型与回答方式。两种 Broker 的证据分别适用；本地组合验证不等于生产部署或真实支付验证。最新状态见[场景页](docs/scenarios/order-unpaid-timeout.md)与[维护记录](docs/maintenance-log.md)。

## 从哪里开始

| 你要做什么 | 入口 |
| --- | --- |
| 描述业务问题，寻找并比较方案 | 在本仓库使用 [middleware-solutions Skill](#在-codex-项目中使用方案库-skill)，或直接查[场景索引](docs/scenarios/README.md) |
| 已经选定组件，查看能力、接法和相关场景 | [组件目录](docs/components/README.md) |
| 查看示例运行记录及验证边界 | 场景页所链接的 labs 与[维护记录](docs/maintenance-log.md) |
| 查看尚未补齐的方案和联调缺口 | [场景待办](docs/scenarios/backlog.md) |
| 按业务方向逐步学习 | [学习路线](docs/learning-path.md) |

### 已收录的业务场景

| 业务问题 | 场景入口 |
| --- | --- |
| 当天没有新报价，日末卡价怎么显示 | [卡价日末估值与历史报价](docs/scenarios/card-price-as-of-day.md) · [补录影响哪些天](docs/scenarios/card-price-as-of-day.md#late-quote-snapshot) |
| 卡价变动四位小数丢失，扩列能不能找回 | [卡价小数精度与回填](docs/scenarios/card-price-precision.md) |
| 同一卡不同评级都涨却显示跌，按最新价格如何分档 | [卡片同评级涨跌](docs/scenarios/card-grade-return.md) · [卡价 JSON 入榜校验](docs/scenarios/card-grade-return.md#intake-contract) · [跨页去重与回滚](docs/scenarios/card-grade-return.md#page-replay) |
| 未登录访问算几次，选多天时登录访问人数怎么算 | [首页访问量与登录人数](docs/scenarios/visit-pv-uv.md) · [同名功能排序或合并](docs/scenarios/visit-pv-uv.md#function-scope) · [埋点重投误判冲突](docs/scenarios/visit-pv-uv.md#retry-current-read) · [更正埋点后的 PV/UV](docs/scenarios/visit-pv-uv.md#revision-rollup) · [零访问还是漏采](docs/scenarios/visit-pv-uv.md#coverage-gate) |
| 北京时间凌晨付款归错日，日报为什么扫太多 | [销售日报的日界与范围](docs/scenarios/daily-sales-day-boundary.md) · [两边记录同一笔款](docs/scenarios/daily-sales-day-boundary.md#payment-source-reconciliation) |
| 注册后第 30 天的留存是 0%，还是访问数据没齐 | [注册队列留存真零与待统计](docs/scenarios/signup-cohort-retention.md) · [App 与网页分批交数](docs/scenarios/signup-cohort-retention.md#two-source-retention) · [注册日更正后复核](docs/scenarios/signup-cohort-retention.md#signup-version) |
| 会员沉默 30 天后回访付费，还是注册后迟到首访付费 | [沉默回流付费](docs/scenarios/dormant-user-return-payment.md) · [补录时防止两列重复或漏人](docs/scenarios/dormant-user-return-payment.md#paired-release) |
| 支付补录或误撤后，哪些日期的首付人数要重算 | [首次付费统计与补录](docs/scenarios/first-payment-cohort.md) · [并发补录登记影响日期](docs/scenarios/first-payment-cohort.md#incremental-impact) · [日报发布防倒退](docs/scenarios/first-payment-cohort.md#publish-generation) · [撤销错误支付](docs/scenarios/first-payment-cohort.md#void-first-fact) · [按批次复核首付日报](docs/scenarios/first-payment-cohort.md#void-as-of) · [撤错付款号](docs/scenarios/first-payment-cohort.md#void-keys) |
| 盲盒列表游客看到零元、登录后价格和排序不一致 | [盲盒列表按当前访客显示和排序](docs/scenarios/box-list-price-view.md) · [会员价响应与退出](docs/scenarios/box-list-price-view.md#http-personalized-response) · [MySQL 先按券后价排序再分页](docs/scenarios/box-list-price-view.md#mysql-price-page) |
| 商城推荐页最低价被未定价 SKU 拉到零 | [商城 SKU 价格发布](docs/scenarios/catalog-sku-price-publication.md) · [清缓存后旧价又回来](docs/scenarios/catalog-sku-price-publication.md#price-cache) |
| 改名后旧词仍命中，或旧批次把标题改回去了 | [商品标题搜索与索引修复](docs/scenarios/product-title-search.md) · [按来源版本导入](docs/scenarios/product-title-search.md#source-revision) · [阻止旧工具写回](docs/scenarios/product-title-search.md#version-guards) · [切换供稿方](docs/scenarios/product-title-search.md#supplier-authority) |
| 箱子详情点错行、零访问或历史分类怎么算 | [箱子访问与实付口径](docs/scenarios/box-visit-sales-scope.md) |
| 箱子发布失败，奖品关联为什么还是落库 | [箱子发布与奖品事务边界](docs/scenarios/box-gift-transaction-boundary.md) · [独立事务取连接卡住](docs/scenarios/box-gift-transaction-boundary.md#pool-acquisition) · [提交后审计没落库](docs/scenarios/box-gift-transaction-boundary.md#after-commit-audit) |
| Redis 暂时不可用要重登吗，Spring Session 怎样保留 Cookie | [登录会话故障与恢复](docs/scenarios/login-session-availability.md) · [恢复旧快照后如何保持退出](docs/scenarios/login-session-availability.md#stale-rdb) |
| 商品已下架，如何防止旧库存消息把页面改回可售 | [库存展示防乱序](docs/scenarios/stock-display-out-of-order.md) · [Broker 恢复后补投下架](docs/scenarios/stock-display-out-of-order.md#jetstream-delist-recovery) · [下架发布断线与同号冲突](docs/scenarios/stock-display-out-of-order.md#stock-publish-tcp) · [跨仓调拨合计一致](docs/scenarios/stock-display-out-of-order.md#warehouse-transfer) |
| ClickHouse 已用 FINAL，旧库存或已删除商品为何还在 | [ClickHouse 跨分片商品当前版本](docs/scenarios/clickhouse-product-current-version.md) · [合并后复核同版冲突](docs/scenarios/clickhouse-product-current-version.md#retained-stock-evidence) |
| 选了 45 码，商家把同一 SKU 改成 46，重发加购会加错或加两次吗 | [选规格与普通加购](docs/scenarios/catalog-sku-spec-resolution.md#cart-add) |
| 限时购物车多端改量怎样不续期，已占库存如何查回执、移交或归还 | [限时购物车改量与库存移交](docs/scenarios/cart-hold-quantity.md) |
| 两人抢最后一件怎样不超卖，或同一人并发下单怎样守住每日限购 | [下单结算抢库存](docs/scenarios/checkout-stock-reservation.md) |
| 订单超过 30 分钟没付款，怎样关单并避免重复释放库存 | [未付款订单到期关单](docs/scenarios/order-unpaid-timeout.md) · [JetStream 重投耗尽后补扫](docs/scenarios/order-unpaid-timeout.md#max-deliver-scan) · [离线告警复核](docs/scenarios/order-unpaid-timeout.md#advisory-store) · [工单重投与冲突隔离](docs/scenarios/order-unpaid-timeout.md#incident-ticket) · [无 ID 告警留证](docs/scenarios/order-unpaid-timeout.md#unidentified-alert) |
| 支付回调重复或金额冲突，怎样避免重复履约；App 支付串已生成但查单不存在怎么办 | [支付回调重复与冲突](docs/scenarios/payment-notify-idempotency.md) · [验签通过仍需核对订单](docs/scenarios/payment-notify-idempotency.md#signed-notify-order-match) · [原交易号大小写判重](docs/scenarios/payment-notify-idempotency.md#opaque-payment-keys) |
| 优惠后分次退款怎样不超实付，支付宝如何确认第二笔 | [部分退款金额与额度](docs/scenarios/partial-refund-budget.md) · [零分退件选型](docs/scenarios/partial-refund-budget.md#zero-cash-return) · [MySQL 验收与末件尾差](docs/scenarios/partial-refund-budget.md#mysql-zero-return) · [支付宝验签接台账](docs/scenarios/partial-refund-budget.md#dispatch-alipay) · [查满不释放额度](docs/scenarios/partial-refund-budget.md#dispatch-retry) |
| 一条注册变更包含两名会员，重投怎样补券不多发 | [注册发券 CDC](docs/scenarios/signup-coupon-cdc.md) · [第二行坏 ID 的死信对照](docs/scenarios/signup-coupon-cdc.md#signup-coupon-invalid-row) |
| 积分兑换取消后，如何查多返、少返或返了两次 | [积分兑换撤销返还对账](docs/scenarios/wallet-redemption-reversal.md) |
| 手工补发积分，为什么只有余额没有流水 | [补发资格和钱包入账](docs/scenarios/loyalty-grant-reconciliation.md) |
| 余额加背包可兑换价值超过 5000，兑换中怎样不误选 | [钱包和背包价值筛选](docs/scenarios/wallet-bag-segment.md) · [两边分开提交时先对齐](docs/scenarios/wallet-bag-segment.md#paired-publication) |
| 合成活动候选为空，为什么却返回所有有效项 | [活动候选与浏览口径](docs/scenarios/activity-candidate-filter.md) · [总数和本页不一致](docs/scenarios/activity-candidate-filter.md#consistent-page) · [跨请求固定列表](docs/scenarios/activity-candidate-filter.md#activity-snapshot) · [首屏丢回包与并发重试](docs/scenarios/activity-candidate-filter.md#activity-first-page-receipt) |
| 邀请贡献榜怎么翻页，消费不到一元没佣金怎么筛选 | [邀请贡献榜翻页](docs/scenarios/invite-contribution-ranking.md) · [本月消费筛选](docs/scenarios/invite-contribution-ranking.md#monthly-spend-filter) · [并发发布防回退](docs/scenarios/invite-contribution-ranking.md#concurrent-spend-publication) · [断线后确认发布归属](docs/scenarios/invite-contribution-ranking.md#publication-receipt) |
| 重复进度事件如何不多解锁，或领奖重试如何不领下一轮 | [循环任务领奖重试](docs/scenarios/repeatable-reward-claim.md) · [已作废不自动补发](docs/scenarios/repeatable-reward-claim.md#voided-round) · [积分回包丢失](docs/scenarios/repeatable-reward-claim.md#external-result-unknown) · [有流水却没加分](docs/scenarios/repeatable-reward-claim.md#missing-points-account) |
| 佣金重放怎样不多转余额，补录怎样不改变固定对账清单 | [佣金结算重放](docs/scenarios/commission-settlement-replay.md) · [多次退款冲回待结算](docs/scenarios/commission-settlement-replay.md#refund-adjustment) · [退款与结转竞争](docs/scenarios/commission-settlement-replay.md#refund-release-race) |
| 券包显示三张可用，点进去只剩两张，翻页还会漏券怎么办 | [券包计数与翻页刷新](docs/scenarios/coupon-wallet-expiry.md#live-pages) |
| 购物车已满 100 元，为什么指定商品优惠券仍不能用，或排队下单时券到期怎么办 | [限品优惠券门槛](docs/scenarios/coupon-scoped-threshold.md) · [锁后核对有效期](labs/mysql-coupon-scope/README.md#coupon-expiry-lock) |
| 前后 N 次参与中同一人出现多次，如何核对候选 | [前后 N 次活动候选](docs/scenarios/draw-window-candidates.md) |
| 活动文案热改后漏掉剩余消费金额 | [活动提示模板热更新](docs/scenarios/localized-promotion-template.md) |
| 两人更新仓区配额，怎样避免拣货混版、查清哪次发布成功 | [仓区配额热更新](docs/scenarios/warehouse-quota-reload.md) · [并发发布](docs/scenarios/warehouse-quota-reload.md#concurrent-publishers) · [发布回执](docs/scenarios/warehouse-quota-reload.md#publication-receipt) · [旧版回收](docs/scenarios/warehouse-quota-reload.md#retention) |
| 快递下单超时、运单冲突或错票堵住后续回执，怎样恢复 | [快递下单结果未知](docs/scenarios/carrier-create-unknown.md) · [回执重投](docs/scenarios/carrier-create-unknown.md#receipt-redelivery) · [错票隔离](docs/scenarios/carrier-create-unknown.md#wrong-ticket) |
| 默认地址改了，旧发货单会不会被重定向 | [默认地址与发货快照](docs/scenarios/shipment-address-snapshot.md) |
| 发布到目标仓库后，如何确认不是只有 arm64 | [目标仓库镜像架构](docs/scenarios/registry-image-platform.md) · [多层索引与缺失分支](docs/scenarios/registry-image-platform.md#tree-audit) · [架构对了仍启动失败](docs/scenarios/registry-image-platform.md#entrypoint-linux-exec) |
| 同 SKU 不同价，商城拆包后怎样对应原订单行 | [商城拆包分配](docs/scenarios/shipment-order-line-allocation.md) · [取消未交运包裹](docs/scenarios/shipment-order-line-allocation.md#cancel-unhanded-parcel) |
| 发货单连运单后翻页少单、运费算重，或按奖品价值筛不准 | [发货单分页与运单明细](docs/scenarios/shipment-header-pagination.md) |
| 明明有发货单，为什么筛掉主播后导出是空表 | [发货导出筛选](docs/scenarios/shipment-export-filter.md) · [MyBatis 绑定失败和成功零行](docs/scenarios/shipment-export-filter.md#mybatis-export-binding) · [撤权后拦截旧下载](docs/scenarios/shipment-export-filter.md#export-grant-epoch) |
| 发货 Excel 的长订单号、行号和运单号怎样原样导入 | [发货文件导入](docs/scenarios/shipment-file-import.md) · [查原回执](docs/scenarios/shipment-file-import.md#query-original-receipt) · [单表断点续传](docs/scenarios/shipment-file-import.md#byte-resume) · [同号并发上传](docs/scenarios/shipment-file-import.md#concurrent-upload-receipt) · [分仓补交](docs/scenarios/shipment-file-import.md#resume-workbooks)与[撤回未齐批次](docs/scenarios/shipment-file-import.md#cancel-workbooks) · [跨批运单冲突](docs/scenarios/shipment-file-import.md#waybill-ownership) |
| 发货对账最新为零，早一班缺结果怎么发现 | [时效与缺报](docs/scenarios/shipment-reconciliation-freshness.md) · [早班重推覆盖晚班](docs/scenarios/shipment-reconciliation-freshness.md#latest-due) |
| 发货任务超时接管怎样挡住旧回执，唤醒消息被裁剪怎么补回 | [发货任务超时重领](docs/scenarios/shipment-task-lease-recovery.md) · [Redis 重建防旧 ACK](docs/scenarios/shipment-task-lease-recovery.md#restart-generation) · [接管空批仍需继续](docs/scenarios/shipment-task-lease-recovery.md#claim-cursor) · [Worker 强停后查回执](docs/scenarios/shipment-task-lease-recovery.md#worker-exit) · [提交断线后判断能否补写](docs/scenarios/shipment-task-lease-recovery.md#commit-link) |
| 发货落库后怎样形成待发布事件，并核对事件件数 | [发货落库后发布事件](docs/scenarios/shipment-outbox-event.md) · [Canal 恢复旧位点补漏](docs/scenarios/shipment-outbox-event.md#restore-canal-cursor) |

每个场景的已验证部分和未覆盖部分分别列在场景页。组件实验并不自动等于完整业务方案，也不自动成为 Skill 的场景检索入口。

## 在 Codex 项目中使用方案库 Skill

源文件为 [skills/middleware-solutions/SKILL.md](skills/middleware-solutions/SKILL.md)。如要让 Codex 在这份克隆中发现它，从仓库根把它放到项目级 Skill 目录（不会安装到所有项目）：

```sh
mkdir -p .agents/skills
ln -s ../../skills/middleware-solutions .agents/skills/middleware-solutions
```

只在目标不存在时建立链接，不覆盖已有目录或文件。链接存在时，从仓库更新代码便同步读取新的 Skill；如果你的文件系统不支持链接，可复制该 Skill 目录到同一项目位置，更新时手动同步源文件。把安装用的本地链接或副本留在本地，不需要提交。然后在该仓库的 Codex 会话中输入：

```text
$middleware-solutions 订单过了 30 分钟还没付款，怎样关单并避免重复释放库存？
```

也可不安装，直接打开 [场景索引](docs/scenarios/README.md)。目录校验、原生客户端发现和生成回答是三种不同的验收。可以按 [Skill 验收清单](skills/middleware-solutions/references/smoke-checks.md)自行复核；仓库验证不会安装或调用你的客户端。参阅 [OpenAI Skill 使用与项目目录](https://developers.openai.com/codex/skills)。

## 组件手册

[完整组件目录](docs/components/README.md)按类别列出分册和对应组件。

| 想查什么 | 分册与常见组件 |
| --- | --- |
| 应用模块、事件投递与对象映射 | [应用模块化](docs/components/application-modularity.md) · Spring Modulith、ArchUnit、MapStruct |
| 长连接、服务调用和进程间传输 | [网络编程](docs/components/network-programming.md) · Netty、gRPC、Aeron、Protocol Buffers |
| 消息发布、重试和重放 | [消息与事件流](docs/components/messaging.md) · RabbitMQ、RocketMQ、Kafka、Pulsar、Core NATS、NATS JetStream |
| 全文检索、缓存和分析 | [搜索与缓存](docs/components/search-cache.md) · Apache Lucene、Elasticsearch、Redis、Redisson、Lettuce、Memcached、ClickHouse |
| 定时、分片和补跑 | [任务调度](docs/components/scheduling.md) · XXL-JOB、PowerJob、Quartz、JobRunr、ElasticJob、DolphinScheduler |
| 数据库连接、读写和事务通知 | [数据库连接与 JDBC](docs/components/database-connectivity.md) · HikariCP、Druid、PgBouncer、ProxySQL、MyBatis、MyBatis-Plus、jOOQ、Hibernate ORM、ShardingSphere-JDBC、R2DBC、H2、SQLite、MySQL InnoDB、PostgreSQL |
| 全量、增量和对账 | [SQL 数据同步与处理](docs/components/data-pipelines.md) · MySQL、PostgreSQL 逻辑复制、Canal、DTS、Flink CDC、Debezium、MongoDB Change Stream、Kafka Connect、Apicurio Registry、Apache Iceberg |
| 日志采集、解析和查询 | [分布式日志](docs/components/distributed-logging.md) · Fluent Bit、Logstash、Grafana Loki、[Kibana](docs/components/observability-tools.md#kibana) |
| 优雅上线、探针、灰度与网关 | [发布与探针](docs/components/release-tools.md) · Kubernetes、Spring Boot Actuator、Grafana k6、Argo Rollouts。 [全链路灰度](docs/components/traffic-routing.md) · Istio、Dubbo、Envoy、HAProxy、Traefik、Spring Cloud Gateway |
| 配置灰度、服务发现、进程协调、容错、全局事务和授权 | [服务治理](docs/components/service-tools.md) · Nacos、CoreDNS、etcd、Sentinel、Resilience4j、Seata、OPA、OpenBao |
| 指标、告警和链路 | [采集与指标](docs/components/service-tools.md#opentelemetry) · OpenTelemetry、Prometheus。 [查询与告警](docs/components/observability-tools.md) · Grafana、VictoriaMetrics、Alertmanager、Tempo |
| 报表和附件直传、分段与取消 | [对象存储](docs/components/object-storage.md) · SeaweedFS、S3 |
| 打包和构建镜像 | [容器构建](docs/components/docker-build.md) · [Maven Wrapper 冷启动定位](docs/scenarios/java-ci-maven-bootstrap.md) · Jib、BuildKit、Docker Compose |
| 镜像仓库、部署模板和 Git 同步 | [制品与持续交付](docs/components/delivery-tools.md) · Harbor、Helm、CUE、Kustomize、kubeconform、Argo CD |

## 学习路线

[按业务场景学习](docs/learning-path.md)，从事务消息、缓存与检索、任务补跑、数据同步、服务保护或故障定位入手。每条路线都给出阅读顺序、练习步骤和要核对的结果。

## 怎样持续完善方案库

按业务问题选题，优先修复失效或证据不足的方案，再补齐常见场景缺少的核心方案、替代方案、组合联调与重要失败恢复路径。先查看现有场景和待办，复用已有教程、代码与证据；为场景维护稳定标识、关键词和常见说法，并维护场景与组件之间的双向入口。

复杂方案可以跨轮积累，保存已完成验证、剩余步骤和阻塞，后续接续。每轮应让方案选型、接入、异常处理或验证证据得到实质改善，不以文章数、组件数和提交数验收。基础库和工具实验应说明它补齐了哪个业务方案缺口，避免更换业务名称重复包装同一实验。

发布可运行方案前，在隔离测试环境实际核对业务结果；组合方案使用真实组件联调。分别标注单组件实测、各组件分别实测、组合联调和未验证候选，保留原验证日期。编译、启动、模拟测试或阅读源码不能代替业务实测。

每轮还应使用对应业务问题，按 Skill 流程检查能否找到正确场景、方案、示例和证据；修改通用检索规则时抽查其他已有场景。组件运行验证与 Skill 检索演练分别记录。日常 Skill 调用默认提供方案，实施和外部操作按当次请求授权执行。

最终判断标准是：**用户提出一个真实业务问题后，Skill 是否更有能力给出适用、有依据、可接入、能验证的解决方案。** 参与方式见[贡献说明](CONTRIBUTING.md)。

## 示例与组件实验

场景页按需复用以下实验。展开可查现有专题及代码入口；具体结果以各实验文档为准，未进入场景索引的实验不自动视为 Skill 已收录的业务方案。

<details>
<summary>展开现有专题与实验索引</summary>

| 你想了解什么 | 入口 |
| --- | --- |
| 整车已满 100，限品优惠券怎么还不可用 | [限品优惠券门槛](docs/scenarios/coupon-scoped-threshold.md)，MySQL 实测按适用行金额判定。 |
| 支付宝返回 TRADE_CLOSED，能按未付款关单吗 | [先区分超时和全退](docs/scenarios/payment-notify-idempotency.md#closed-reconciliation)，仅有状态则待核查。若[后来确认付款](docs/scenarios/payment-notify-idempotency.md#order-review-change)，同步更新旧分类。 |
| 佣金结算通知重放，如何不漏流水也不多转余额 | [佣金结算的双流水](docs/scenarios/commission-settlement-replay.md)，MySQL 8.0 / InnoDB 与 PostgreSQL 分别实测，按流水方向记账。 |
| 支付回调发了两次，怎样不重复履约 | [支付回调重复与冲突](docs/scenarios/payment-notify-idempotency.md)，核对金额、两层幂等和回滚。 |
| 下单超过 30 分钟没付款，怎样关单而不重复释放库存 | [未付款订单到期关单](docs/scenarios/order-unpaid-timeout.md)，没有 MQ 时先用定时扫描与 MySQL 条件关单；已有 RocketMQ 或 JetStream 时，可参考已联调的消息唤醒加 MySQL 补扫方案。云 ONS 和真实支付未验证。 |
| 快递下单超时，能不能换单号重试 | [承运商结果未知先查原单](docs/scenarios/carrier-create-unknown.md)，区分运单已创建和已交运；另有[进程强停后查原单](docs/scenarios/carrier-create-unknown.md#worker-killed)。 |
| 发货任务被接管后如何挡住旧回执，Redis 回退后怎样找回漏单 | [发货任务超时重领](docs/scenarios/shipment-task-lease-recovery.md) · [旧快照防重与补漏](docs/scenarios/shipment-task-lease-recovery.md#rdb-rollback) |
| 事件已经发布但没标记已发，怎样重试而不重复计件 | [MySQL 发货 Outbox + JetStream](docs/scenarios/shipment-outbox-event.md)，实测重复消息但业务只计一次。 |
| 明细是 12 件，为什么待发事件写成 0 | [发货落库后发布事件](docs/scenarios/shipment-outbox-event.md)，核对触发器最终值和事件提交边界。 |
| 内层写完包裹日志后，怎样恢复外层的订单编号 | [SLF4J MDC 嵌套恢复](labs/logback-shipment-mdc-nested-scope/README.md)，核对异常、缺失和线程复用。 |
| 日志有 Trace ID，为什么下游跨度没有导出 | [OpenTelemetry 父采样](labs/otel-java-parent-sampling-warehouse/README.md)，核对远端采样位、记录与导出。 |
| 配置补丁报错，为什么正在服务的额度还是改了 | [Python JSON Patch 候选副本](labs/jsonpatch-warehouse-atomic-candidate/README.md)，核对失败、版本与真实路由值。 |
| Redis 消息已接管，怎样避免被旧消费者迟到确认 | [Redis Streams 归属确认](labs/redis-stream-owner-ack-guard/README.md)，核对待确认归属和实际投递次数。 |
| 优惠券金额判断那一行已覆盖，为什么还没测过拒绝 | [JaCoCo 关键分支覆盖](labs/jacoco-coupon-branch-coverage/README.md)，对照临界金额与真实 XML。 |
| 每条发货 SQL 都没超时，为什么整个批次还是超过预算 | [PostgreSQL 整笔事务超时](labs/postgres-shipment-transaction-budget/README.md)，核对连接和提交状态。 |
| 东京与上海都写当地 09:00，怎样按实际扫码时间重放 | [H2 带偏移时间](labs/h2-warehouse-scan-offset/README.md)，核对 UTC 排序和截止。 |
| 运单查询都是 200，怎样确认请求到的是实际仓库服务 | [HTTPX 环境代理路由](labs/httpx-warehouse-proxy-environment/README.md)，核对源端计数、请求路径和件数。 |
| 发货已经完成，为什么缓慢的异步日志端少了一条 | [Python 日志队列过载](labs/python-logging-bounded-shipment-queue/README.md)，区分业务状态、日志与丢弃计数。 |
| 只想升级已验证的补丁线，怎样避免误选旧版或候选版规则包 | [Python packaging 版本范围](labs/packaging-warehouse-patch-selection/README.md)，核对版本比较与无可选时保留。 |
| 缓存线程安全，为什么同仓两个冷查询仍访问两次报价源 | [Python lru_cache 冷加载](labs/functools-warehouse-quote-cold-load/README.md)，对照锁、调用次数和仓区。 |
| 同一承运商的全局默认配额，为什么 UPSERT 生出两条 | [PostgreSQL NULLS NOT DISTINCT](labs/postgres-carrier-default-quota/README.md)，对照默认作用域和仓区规则。 |
| 两个仓的 P95 怎样算全队延时，又不掩盖慢仓 | [发货调用耗时](docs/scenarios/shipment-latency-slo.md)，比较分布合并、共同阈值和缺桶恢复。 |
| 分段接收的发货清单缺尾时，怎样保留上一版正确内容 | [SQLite 增量 BLOB 事务](labs/sqlite-shipment-blob-staging/README.md)，核对字节数、摘要和独立读取。 |
| 接口文档只列公开字段，为什么响应正文还有内部标签 | [FastAPI 响应模型边界](labs/fastapi-carrier-response-boundary/README.md)，对照默认序列化和手写 JSONResponse。 |
| 仓区漏填必选配额，怎样防止拣货偷偷用全局高限额 | [Python configparser 必填层](labs/configparser-picker-required-layer/README.md)，验证缺文件、缺字段与回退。 |
| 改了嵌套路由时限却没保存，怎样核对 ORM 真写入 | [SQLAlchemy JSON 变更跟踪](labs/sqlalchemy-carrier-nested-config/README.md)，用新会话重读。 |
| 运费通配查询少了一项，怎样避免错贴到另一张运单 | [Jayway JsonPath 对账行身份](labs/jsonpath-shipment-fee-alignment/README.md)，核对缺失、未知与零。 |
| 东仓关了而西仓没开，怎样避免漏掉同一修订的另一条通知 | [etcd Watch 完整修订](labs/etcd-route-watch-revision-group/README.md)，核对本地应用与重连断点。 |
| 同一目录多出别的文件，为什么发货清单又重做了 | [GNU Make 输出目录顺序依赖](labs/gnu-make-warehouse-stage-order/README.md)，区分准备目录与实际输入。 |
| 库存迁移成功，为什么扣减没有审计 | [SQLite 触发器列名](labs/sqlite-warehouse-trigger-columns/README.md)，核对真实变更和回滚。 |
| 某个组件能做什么、怎么接、能和谁搭配 | [组件目录](docs/components/README.md) |
| 手头的问题要用哪些组件一起解决 | [按业务场景查学习路线](docs/learning-path.md) |
| Maven 如何固化构建版本，又不把仓库地址提前写进资源 | [Maven 资源过滤分隔符](labs/maven-resource-delimiters/README.md)，核对构建变量和运行时占位符。 |
| 新旧日志混写时，为什么 LogQL 日志能查但指标报错 | [Loki JSON 错误管道](labs/loki-shipment-json-errors/README.md)，核对有效计数与坏行诊断。 |
| 测试换了 JDBC 连接，H2 发货内存库为什么空了 | [H2 夹具生命周期](labs/h2-shipment-fixture-lifetime/README.md)，核对最后连接关闭、重连和明确清理。 |
| 旧实例停机时，为什么还会执行延时补发 | [JDK 延时队列关闭策略](labs/jdk-delayed-shipment-shutdown/README.md)，对照正在运行任务与未到时的 Future。 |
| 发货批任务很快退出，怎样让已结束的 Span 导出 | [OpenTelemetry Java 关闭与刷新](labs/otel-shipment-export-flush/README.md)，区别 Span 结束、刷出和关闭。 |
| 两个班组同时停运，为什么会把最后一座接单月台也关掉 | [PostgreSQL Serializable 约束](labs/postgres-last-dock-serializable/README.md)，验证读写偏斜和整事务重试。 |
| 商品搜索显示 1001 条，为什么这可能只是下限 | [Lucene 命中数关系](labs/lucene-match-count-threshold/README.md)，区分近似下限和同快照精确计数。 |
| 异步对账队列空了，为什么还不能发布批次 | [asyncio Queue 完成与成功](labs/asyncio-shipment-queue-ack/README.md)，区分待处理计数与拒绝名单。 |
| 第一条没运费，为什么整个批次的 Parquet 都没这一列 | [PyArrow 固定对账列](labs/arrow-parquet-late-fee/README.md)，核对首行推断、未知值和坏批次。 |
| 响应式查两个仓的报价，共用线程时怎样不串请求编号 | [Reactor 订阅上下文](labs/reactor-carrier-request-context/README.md)，核对切线程、上下文方向和隔离。 |
| 承运商配置里有 /v1，为什么 JDK 客户端发出的请求没有版本前缀 | [URI.resolve 目录地址](labs/jdk-uri-shipment-endpoint/README.md)，对照实际收到的三条请求。 |
| 库存 PATCH 怎么显式置零并整体替换仓库列表 | [Protobuf FieldMask 部分更新](labs/protobuf-stock-field-mask/README.md)，核对默认零、字段范围、列表行为。 |
| 库存 JSON 写了小数或字符串，为什么 Java 没报错 | [Jackson 3 整数件数校验](labs/jackson-stock-quantity-coercion/README.md)，核对坏快照和真实售罄。 |
| 商品替换成短时新报价，旧缓存时限会不会继续生效 | [Caffeine 单条报价时限](labs/caffeine-quote-validity/README.md)，核对创建、更新和普通读取。 |
| 状态数组展开以后，重试率为什么少了未上报的发货单 | [ClickHouse 保持运单粒度](labs/clickhouse-shipment-array-grain/README.md)，核对普通/左展开与原行统计。 |
| 对账表显示 0，怎样分清实收零、金额未知和未上报 | [pandas 到账覆盖检查](labs/pandas-warehouse-coverage/README.md)，核对空仓与空金额。 |
| 承运链路故障时，怎样只压住同仓积压而不漏报无仓库标签 | [Alertmanager 同仓抑制](labs/alertmanager-warehouse-inhibition/README.md)，核对实际通知和被抑制来源。 |
| 网关加了发货前缀后还是 200，为什么收不到正确运单 | [Caddy 路径合约](labs/caddy-shipment-path-contract/README.md)，核对前缀改写、查询和业务响应。 |
| 隔离环境收到新版发货契约增量包，怎样先确认基线够用 | [Git bundle 离线交付](labs/git-bundle-shipment-contract/README.md)，核对前置对象、候选和快进。 |
| 分片文件名有空格或换行，如何防止失败的发货报表覆盖旧批次 | [GNU findutils 批次门禁](labs/findutils-shipment-batch-gate/README.md)，核对文件边界和退出状态。 |
| 发货任务超时被另一个工作者领走，旧回执能不能覆盖新结果 | [PostgreSQL 带代数的任务租约](labs/postgres-shipment-lease-claim/README.md)，核对跳锁、重领和回执门禁。 |
| 扫码回执格式明明写了 date-time，为什么无时区还通过 | [jsonschema 时间格式验证](labs/jsonschema-shipment-timestamp/README.md)，核对可选依赖、启动自检和坏时间拒收。 |
| 发货批次导入报错了，为什么还看得到 READY 和半批包裹 | [Python sqlite3 导入事务](labs/sqlite-python-shipment-script-transaction/README.md)，核对意外提交、完整回滚和修正重试。 |
| 优惠券配置写了 0.29 元，为什么系统用成 28 分 | [Python TOML 精确阈值](labs/tomllib-coupon-cent-config/README.md)，核对分值、坏配置与生效门槛。 |
| 上游调换表格列顺序，怎么避免把金额写进件数字段 | [DuckDB 按名插入](labs/duckdb-shipment-insert-names/README.md)，核对同类型列错位与必填字段。 |
| 同一 CA 签的网关和扫码证书都通过链校验，为什么不能对调 | [OpenSSL 证书用途](labs/openssl-shipment-cert-purpose/README.md)，对照常规链校验与角色限定。 |
| 发货积压只一轮没采到，怎样避免告警马上解除 | [Prometheus 告警保持](labs/prometheus-backlog-firing-hold/README.md)，对比真实回零与 stale。 |
| 月台清单都通过字段类型校验了，为什么还有重复单和找不到的月台 | [lxml XML 键约束](labs/lxml-dock-manifest-keys/README.md)，对照同月台和不同月台的同号。 |
| 发货文件和清单都生成了，为什么校验值却不是一对 | [GNU Make 分组目标](labs/gnu-make-shipment-grouped-outputs/README.md)，核对任一缺失后的整组重建。 |
| 承运商已经返回 200，怎样防止正文超时耗住发货回执 | [Node.js fetch 总超时](labs/node-fetch-shipment-body-deadline/README.md)，验证响应体未完成时不覆盖旧值。 |
| Vector 正常日志已裁剪字段，为什么拒绝事件还有原文 | [Vector 失败分支字段白名单](labs/vector-shipment-dropped-sanitize/README.md)，对照错误和中止后的两个输出。 |
| 两个仓的 Zstandard 文件拼成一份，报表为什么只读到一仓 | [Zstandard 多帧校验](labs/zstd-warehouse-frame-boundaries/README.md)，区分第一帧成功和整批完整。 |
| 卸货月台怎么防止超约，又不误拒跨时段的车 | [月台预约与改期](docs/scenarios/dock-slot-booking.md)，比较整点、任意时段、[多车共享容量](docs/scenarios/dock-slot-booking.md#shared-capacity)与[固定单车位或相邻双位](docs/scenarios/dock-slot-booking.md#fixed-bays)。 |
| 两批 Arrow 账单总额没错，分仓为什么不对 | [Arrow 字典合并](labs/arrow-warehouse-dictionary-codes/README.md)，核对相同数字编码在各分块的含义。 |
| 先提交的仓库分片还在等，怎样先看到已完成结果 | [JDK 完成队列](labs/jdk-completion-warehouse-result/README.md)，区分进度、整批成功和失败。 |
| 增加指标 sidecar 后，发货 CPU 补丁怎样避免改错容器 | [Kustomize 补丁目标](labs/kustomize-container-target-guard/README.md)，对照下标断言与按名字合并。 |
| 修改运单备注时怎样区分字段没传、false 和 null | [Pydantic 部分更新](labs/pydantic-shipment-field-patch/README.md)，只写请求明确提供的字段。 |
| 异步发货调用同步 SDK，怎么保留两笔运单各自的追踪号 | [Python 线程上下文](labs/python-carrier-thread-trace/README.md)，对照普通 executor 和 to_thread。 |
| 订单回执已能从 Redis 副本读到，副本 AOF 落盘了吗 | [Redis WAITAOF](labs/redis-receipt-aof-quorum/README.md)，对比分别开启与关闭副本 AOF 的确认。 |
| 发货期限是当地次日还是满 24 小时，夏令时怎么核对 | [PostgreSQL 发货 SLA](labs/postgres-shipment-sla-clock/README.md)，比较 23/25 小时和固定时长。 |
| 发货报表还有人在读，SQLite 为什么回收不了 WAL | [SQLite WAL 检查点](labs/sqlite-wal-checkpoint-report/README.md)，核对完成帧数和释放读事务前后空间。 |
| 发货长任务还在跑，怎样避免 AckWait 到期直接重投 | [NATS JetStream 进度确认](labs/nats-jetstream-ack-progress-export/README.md)，核对续期与真正完成不是一回事。 |
| 叶子证书还有效，为什么要查中间证书到期 | [OpenSSL 链有效期](labs/openssl-intermediate-expiry-window/README.md)，预演 48 小时后验证整条链。 |
| CSV 已返回数据，如何发现其实漏读了发货行 | [DuckDB CSV 拒绝表](labs/duckdb-shipment-csv-rejects/README.md)，核对解析坏行、业务坏值和清单。 |
| 运单号 000042 和 42 为何变成了同一行 | [SQLite STRICT ANY](labs/sqlite-strict-any-shipment-identity/README.md)，区分存储亲和性和输入类型检查。 |
| SKU 自然排序下一页为什么丢了一个编号 | [Node.js 排序游标](labs/node-sku-collation-cursor/README.md)，核对 000042 与 42 并列时的分页。 |
| Helm values 明明关了扫码，为什么渲染仍开启 | [Helm 布尔覆盖](labs/helm-explicit-false-switch/README.md)，核对最终清单、命令覆盖及类型。 |
| Java 广播有一个订阅者丢消息，其他人收到了吗 | [JDK SubmissionPublisher](labs/jdk-submissionpublisher-partial-delivery/README.md)，核对局部丢失及盲重试。 |
| 信号量开了公平，小导出为什么还会插队 | [JDK Semaphore](labs/jdk-fair-export-semaphore/README.md)，核对零等待获取方式与大任务排队。 |
| 发货成功率突然 100%，抓取正常也会漏掉失败吗 | [发货成功率与采集完整性](docs/scenarios/shipment-success-ratio.md)，比较按请求量加权和逐实例核对两种结果。 |
| 改了 ConfigMap，发货进程真的会用新配置吗 | [Kustomize 配置版本](labs/kustomize-carrier-config-rollout/README.md)，对照有哈希和固定名字的 Pod 模板。 |
| 主读库存 503，怎样有界切换到备用 | [NGINX 读库存回退](labs/nginx-stock-read-fallback/README.md)，核对实际命中和两次上限。 |
| 东仓导出失败后，西仓还在写临时文件吗 | [Python TaskGroup](labs/python-taskgroup-warehouse-export/README.md)，核对异常后兄弟任务清理与报表取舍。 |
| 同 SKU 的多条库存事件，数组累加为何少算 | [NumPy 重复索引累加](labs/numpy-repeated-stock-index/README.md)，核对重投、两仓和净变动。 |
| 脚本提交内容没变，为什么检出拷到 Linux 就不能跑 | [Git 脚本换行](labs/git-shell-checkout-line-endings/README.md)，检查索引和工作区的差别。 |
| 报表看着一样大，为什么清理出来的空间不同 | [GNU du 工作区占用](labs/gnu-du-report-staging-bytes/README.md)，区分稀疏文件和硬链接。 |
| 一份库存批次重复更新同 SKU，怎么保留最高版本 | [PostgreSQL 批量 UPSERT](labs/postgres-stock-batch-revision-merge/README.md)，核对更新冲突、旧版和重放。 |
| Java 打成单 JAR 后为什么少了一个运费适配器 | [JDK ServiceLoader](labs/jdk-serviceloader-carrier-packaging/README.md)，对照类仍存在与服务描述丢失。 |
| 下单后才收到的报价修订，会让原订单看起来卖错价吗 | [按订单行核价](docs/scenarios/order-price-reconciliation.md)，区分下单时所知与事后参考价。 |
| 仓库没请求为什么让前端报表打不开 | [Python JSON 非有限值](labs/python-json-warehouse-nonfinite/README.md)，对照零成功率、空流量与 NaN。 |
| 发货表工作区像是空的，文件实际只写了一个格吗 | [openpyxl 工作表范围](labs/openpyxl-shipment-dimension/README.md)，按清单校验重扫结果。 |
| 活动第五名同分怎么定名单，积分发到一半怎样补齐 | [排行榜奖励与确认](docs/scenarios/leaderboard-award-cutoff.md) · [封榜和审批后恢复](docs/scenarios/leaderboard-award-cutoff.md#durable-closure) · [逐人发积分与对账](docs/scenarios/leaderboard-award-cutoff.md#points-wallet) |
| 仓库漏扫和多扫能否分开对账 | [GNU comm 运单对账](labs/gnu-comm-shipment-reconcile/README.md)，核对重复扫描、漏扫及计划外 ID。 |
| 商家每月 31 日结算，二月后如何恢复 31 日 | [JDK YearMonth](labs/jdk-monthly-settlement-anchor/README.md)，核对短月、跨年和月结规则。 |
| 更新运单状态怎样保住已入库的包裹 | [SQLite UPSERT](labs/sqlite-shipment-upsert-preserve-parcels/README.md)，核对同主键下 REPLACE 级联清空与原地更新。 |
| 补写发货报表的总数为何跑到了文件尾 | [Node.js 文件头定位](labs/node-fs-shipment-header-offset/README.md)，对照追加模式与字节定位。 |
| 导出超时但进程返回 0，怎样保留旧报表 | [GNU timeout 发布门禁](labs/gnu-timeout-shipment-publish-gate/README.md)，核对 124、0 和实际文件完整性。 |
| Make 失败后为何重试不重新生成发货报表 | [GNU Make 失败产物](labs/gnu-make-shipment-failed-target/README.md)，对照半成品、删除重建与保留旧版。 |
| 发货历史有零件数，怎样先阻止新的坏记录 | [PostgreSQL NOT VALID](labs/postgres-shipment-check-not-valid/README.md)，对照新写入约束与历史验证。 |
| 出库批量导入怎样隔离可跳过的坏行 | [SQLite SAVEPOINT](labs/sqlite-shipment-savepoint/README.md)，用独立连接核对坏行撤销与整批回滚。 |
| 盘点总数相同为什么仍有差异 | [Python Counter 有符号盘点差](labs/python-counter-inventory-balance/README.md)，对照不同仓和 SKU 的盘盈盘亏。 |
| 盘点分片动态发现后怎样等齐再发布总数 | [JDK Phaser](labs/jdk-phaser-inventory-report/README.md)，核对正常汇总、失败不发布和空批。 |
| Java 迁移运单字段时怎样拒绝旧名和新名冲突 | [Jackson 3 双写校验](labs/jackson-shipment-alias-conflict/README.md)，对照冲突顺序及字符串 ID 保留。 |
| 发货对账怎样防止重复订单头把件数翻倍 | [pandas 关联校验](labs/pandas-shipment-join-guard/README.md)，核对跨承运商同号、缺头及空键。 |
| 同 SKU 再预留后怎样拒绝上一轮迟到修改 | [Redis 预留身份](labs/redis-cart-hold-identity/README.md)，同时核对数量与绝对字段期限。 |
| 修改限时购物车条目怎样不取消原期限 | [Redis Hash 字段过期](labs/redis-cart-field-expiry/README.md)，对照绝对写、保留 TTL 与到期后拒绝重建。 |
| 库存已扣但消息没确认，另一实例怎样接手 | [异步库存预留接管](docs/scenarios/checkout-stock-reservation.md#worker-recovery) · [Valkey Streams + SQLite 强停与核账](labs/valkey-stream-stock-reclaim/README.md#worker-recovery)。 |
| 两个消费组处理同一条订单事件，裁剪时怎样给慢的一组留正文 | [Redis Streams 多组确认裁剪](labs/redis-stream-trim-acks/README.md)，对照三种策略及待确认列表。 |
| 订单通知待确认数为零，怎样判断还有没有没拉取的事件 | [Redis Streams 组积压](labs/redis-stream-group-lag/README.md)，区分 lag、pending、未知和组起点。 |
| 发货入口重载返回成功，配置真的生效了吗 | [NGINX 重载验收](labs/nginx-shipment-reload-confirmation/README.md)，对照端口占用时新连接仍读旧结果与修复后切换。 |
| 推荐最低价变化后怎样隔离旧请求的晚到回填 | [NGINX 快照缓存键](labs/nginx-recommendation-cache-generation/README.md)，对照无版本旧价与新版本命中。 |
| 两个作业读到同一库存时怎样通过 HTTP 阻止覆盖 | [JDK If-Match 库存版本](labs/jdk-http-if-match-stock/README.md)，核对 428、412 和重读后重新计算。 |
| 库存预留没收到响应时怎样避免重复扣减 | [JDK HTTP + H2 库存回执](labs/jdk-http-h2-reservation-replay/README.md)，核对同样读到 5 件时，两种请求历史如何分别重试。 |
| 面单标题怎样限 UTF-8 字节又不切断 emoji | [ICU4J 字素边界](labs/icu4j-shipment-label-byte-limit/README.md)，对照码点截断、组合重音和无效输入。 |
| 退役扫码设备的证书仍未过期，怎样阻断访问 | [OpenSSL 客户端吊销](labs/openssl-scanner-client-revocation/README.md)，对照有效、已吊销和没载入列表。 |
| 供应商发货 CSV 怎样先校验原始文件再导入 | [OpenSSL Ed25519 文件验签](labs/openssl-ed25519-shipment-csv/README.md)，核对改件数、换行和换公钥均被拒。 |
| 修改东仓运行时规则为何会影响西仓 | [PyYAML 锚点与对象](labs/pyyaml-warehouse-runtime-isolation/README.md)，对照浅拷贝、全量和逐仓隔离。 |
| 仓区关闭扫码时，怎样避免被默认值重新开启 | [jq 仓区开关](labs/jq-warehouse-scan-overrides/README.md)，区分缺字段、false 和无效配置。 |
| 库存缓存冷启动时怎样只让一个请求回填 | [Memcached Meta 回填](labs/memcached-stock-meta-recache/README.md)，区分正在回填的空占位和真实库存 0。 |
| 另一个连接已更新库存，看板缓存怎样知道 | [SQLite data_version](labs/sqlite-inventory-cache-data-version/README.md)，对照同连接写、外部提交和错标旧值。 |
| Java 定时和手动对账怎样在同机不撞写 | [JDK FileLock](labs/jdk-filelock-shipment-report/README.md)，核对同 JVM、跨 JVM 和释放后重试。 |
| 对账已退出为何下一轮仍提示占锁 | [util-linux flock 子进程](labs/flock-reconcile-child-inheritance/README.md)，对照默认继承和 --close。 |
| 发货报表为什么等不到同一批里的第二个完成信号 | [Node.js events.once](labs/node-shipment-event-once/README.md)，对照顺序等待与先注册两条监听。 |
| 打包路由删掉重建后，怎样拒绝旧表单覆盖西仓 | [etcd ModRevision](labs/etcd-packing-route-mod-revision/README.md)，对照版本号重用与真实事务。 |
| 库存轮询为何一次异常后不再执行 | [JDK 周期任务](labs/jdk-periodic-inventory-poll-failure/README.md)，对照异常结束与下一次成功。 |
| 两个 Pod 成功率为什么不能直接平均 | [Prometheus 发货成功率记录规则](labs/prometheus-shipment-success-recording/README.md)，对照 99%、75% 和无流量。 |
| 仓库积压指标怎样区分 0 单和未上报 | [Prometheus 缺失指标](labs/prometheus-warehouse-missing-metric/README.md)，核对等待、触发和恢复。 |
| Kafka 一仓失败怎样暂停该分区、不耽误另一仓 | [Kafka 分区暂停和位点](labs/kafka-warehouse-partition-pause/README.md)，核对继续消费、恢复与组位点。 |
| Spring Kafka 已拉到同仓后续消息时怎样不越过失败记录 | [Spring Kafka 混合批次](labs/spring-kafka-mixed-poll-failure/README.md)，实测按分区提交与同组接手。 |
| 商品已经按低价排前面，怎样让搜索筛选和展示同价 | [Lucene 价格字段更新](labs/lucene-price-representation-update/README.md)，对照只改排序与完整文档替换。 |
| 夏令时回拨时发货看板怎样区分两个 01:00 | [Python zoneinfo 小时桶](labs/zoneinfo-shipment-repeated-hour/README.md)，对照总额正确但分桶错误。 |
| 中文商品标题和精确 SKU 怎样分别检索 | [Lucene SmartCN](labs/lucene-smartcn-catalog-title/README.md)，核对分词对齐和 SKU 前导零。多个任务同时切换目录看[同机商品索引发布](docs/scenarios/product-title-search.md#local-publishers)。 |
| 球星卡标题相似时怎样避免串到错误价格记录 | [RapidFuzz 候选和目录校验](labs/rapidfuzz-card-catalog-gate/README.md)，对照同分候选、版本和评级。 |
| 发货头生成主键后怎样保证同 SKU 明细不串单 | [MyBatis 生成键](labs/mybatis-shipment-generated-keys/README.md)，对照普通插入、批处理 flush 和整单回滚。 |
| 逐行发货文件太长时怎样拒绝不完整报表 | [Go Scanner](labs/go-scanner-shipment-report/README.md)，对照 2 件假成功和完整 14 件。 |
| 增量发货事件没带运单，怎样区分保留和清空 | [DuckDB PATCH 字段存在性](labs/duckdb-shipment-patch-presence/README.md)，分别比较未上报、撤号与替换。 |
| 最新修订清空运单号，怎样不从旧版本捞回来 | [DuckDB 保空聚合](labs/duckdb-shipment-cleared-label/README.md)，区分已撤单、无历史和有效运单。 |
| 供应商 Properties 面单标题乱码怎样验收 | [JDK Properties 编码](labs/jdk-properties-shipment-charset/README.md)，对照 UTF-8、BOM 和旧转义格式。 |
| 流式读发货 XML，怎样释放已经处理的运单节点 | [Python ElementTree](labs/python-elementtree-shipment-detach/README.md)，对照根引用及截断不发布。 |
| 承运商 XML 运单号分成多段文本时怎样读完整 | [Java StAX](labs/jdk-stax-shipment-tracking/README.md)，核对 000021、CDATA 与命名空间。 |
| 流式读取发货 XLSX 遇到空格怎样不串列 | [Apache POI SAX 稀疏列](labs/poi-sax-shipment-sparse/README.md)，核对缺 SKU、缺数量和零件数。 |
| Excel 显示同一个号码，怎样确认原来就是文本 | [Apache POI 运单字面量](labs/poi-shipment-literal-id/README.md)，对照同样显示 000123 的文本、数值和缓存公式。 |
| HikariCP 软驱逐时在途库存事务会不会中断 | [HikariCP + H2](labs/hikaricp-soft-evict-stock/README.md)，核对事务提交、满池和物理会话更换。 |
| Artemis 发货事件重发怎样去重，重启后会怎样 | [Artemis 发布去重缓存](labs/artemis-shipment-duplicate-cache/README.md)，对照同地址、另一地址、持久重启和逐出。 |
| 为什么同一发货 CSV 的压缩版还在返回旧数量 | [Caddy 预压缩文件](labs/caddy-shipment-precompressed/README.md)，对照两种客户端结果与重新生成。 |
| CI 浅克隆为何误判候选不包含线上提交 | [Git 发布祖先检查](labs/git-shallow-release-ancestry/README.md)，区分缺历史与确实非祖先。 |
| 发货接口交付包怎样只包含已审核的文件 | [Git archive](labs/git-archive-shipment-contract/README.md)，核对工作树属性、旧标签和实际 tar 内容。 |
| 合并仓库发货分片怎样挡住未排序导致的少算 | [GNU sort 分片合并](labs/gnu-sort-shipment-merge-check/README.md)，对照命令成功但分组错误和验证后保留完整件数。 |
| 发货 CSV 同名列覆盖了父单号，怎样整批拒绝 | [Python csv 模板验收](labs/python-csv-shipment-schema-gate/README.md)，对照重名、行宽与两条完整明细。 |
| 一个发货 ZIP 有两份同名报表，怎样拒绝歧义 | [Python zipfile](labs/python-zip-shipment-members/README.md)，对照按名读取与完整清单。 |
| 发货对账怎样区分没传筛选和传错筛选 | [Go net/url](labs/go-shipment-query-parse/README.md)，核对 10 件合计、3 件匹配和拒绝坏参数。 |
| gzip 发货下载的导入上限怎样按解码内容判定 | [HTTPX 解码体预算](labs/httpx-shipment-decoded-budget/README.md)，对照 246 字节传输与 1,945 字节正文。 |
| CSV.gz 首行能读，怎样确认是整份报表再替换 | [Python gzip 完整验收](labs/python-gzip-report-completeness/README.md)，对照尾截断和缺整段。 |
| RocketMQ 怎么只收指定仓与优先级范围的发货消息 | [RocketMQ 5.x SQL92](labs/rocketmq-sql92-warehouse-priority/README.md)，用真实 Broker 对照全量组与过滤组。 |
| Canal 风格 JSON 明明有字段，SQL92 为什么筛不到 | [RocketMQ 消息体与用户属性](labs/rocketmq-sql92-body-vs-properties/README.md)，同 tag 的四条消息实际只匹配属性。 |
| 每笔佣金已取整，月底对账为何多出一分 | [Python decimal 按单入账](labs/python-decimal-referral-credit/README.md)，对照 0.02、0.03 与外部精度。 |
| 同 SKU 共享报价加载时怎样隔离一个调用的超时 | [Caffeine AsyncCache](labs/caffeine-async-caller-timeout/README.md)，比较共享 Future 与独立等待视图。 |
| 归档以后当前发货日志怎么没新记录了 | [logrotate 轮转后重开](labs/logrotate-shipment-file-reopen/README.md)，核对旧描述符与新文件的请求号。 |
| 发货 Excel 的合计公式缓存过期怎样重新核对 | [openpyxl 公式缓存](labs/openpyxl-shipment-formula-cache/README.md)，核对缓存 10 分和计算 14 分。 |
| 中文商品类目推荐怎样在低分或同分时交给人工 | [scikit-learn TF-IDF 类目预览](labs/sklearn-catalog-category-review/README.md)，核对命中、陌生标题及同名歧义。评估新品前先查[类目样本是否跨组重名](docs/scenarios/catalog-category-approval.md#title-leakage)。 |
| 订单落库后怎样可靠地向其他服务发布消息 | [RocketMQ 事务消息实验](#run-locally)，启动 Broker 和示例应用，用 HTTP 请求观察提交、回滚、事务回查和消费去重。 |
| 订单付款截止后怎样触发一次检查 | [RocketMQ 延时与定时消息](docs/components/messaging.md#订单定时消息)，用 Broker 和 Java 客户端对照计划投递、实际存储与消费时间。 |
| 订单库和库存库怎样一起提交或回滚 | [Apache Seata AT + PostgreSQL](labs/seata-at-jdbc/README.md)，准备 JDK 25 和 Seata Server 后运行 `./mvnw -B -ntp -f labs/seata-at-jdbc/pom.xml -Dservice.default.grouplist=127.0.0.1:38091 clean verify`，核对订单、库存与回滚日志。 |
| 发货 Worker 先完成后到消息，会不会替另一 Worker 确认旧消息 | [NATS JetStream 拉取消费确认](labs/nats-jetstream-pull-ack-scope/README.md)，对照 pending 和发货件数。 |
| NATS 怎样验证发布库存事件的 Worker 身份 | [NATS NKeys + Go](labs/nats-nkey-stock-auth/README.md)，运行 `go -C labs/nats-nkey-stock-auth test -count=1 -v`，核对真实签名认证、库存消息和缺少凭据时的拒绝。 |
| Core NATS 实例下线怎样处理已经在客户端队列的订单 | [JNATS Dispatcher 排空](labs/nats-dispatcher-drain/README.md)，对照直接关闭、排空和应用线程池。 |
| 结算查询库存时怎样区分无订阅者和应答超时 | [Core NATS + Go](labs/nats-core-request-reply/README.md)，核对两实例分发、取消订阅和沉默订阅。 |
| 发布确认丢失后怎样安全重发同一条发货事件 | [NATS JetStream + Go 发布去重](labs/nats-jetstream-publish-dedup/README.md)，准备 NATS Server 后运行 `sh labs/nats-jetstream-publish-dedup/verify.sh` 核对窗口内外的序号和存储。 |
| 发货消息延迟重试时怎样让下一笔订单先处理 | [NSQ + Go 延迟重投](labs/nsq-shipment-requeue/README.md)，准备 nsqd 后运行 Go 测试，核对 REQ、FIN 和队列状态。 |
| 仓库屏幕怎样用 ZeroMQ 收到各自的即时发货通知 | [ZeroMQ + JeroMQ 订阅](labs/zeromq-warehouse-subscription/README.md)，运行 `./mvnw -B -ntp -f labs/zeromq-warehouse-subscription/pom.xml clean test`，核对订阅帧、主题与正文。 |
| 支付后消息重投或换号，怎么只送一次积分 | [订单支付送积分](docs/scenarios/paid-order-reward.md)，比较同应用登记和独立消费者。另见[两个会员号与重投耗尽](docs/scenarios/paid-order-reward.md#reward-quarantine)。 |
| 两个 Worker 更新同一个批次进度时怎样避免覆盖 | [NATS JetStream KV + Go](labs/nats-kv-cas/README.md)，运行 `(cd labs/nats-kv-cas && go run -mod=readonly .)` 检查版本冲突与重试。 |
| 发货消费者重启与补数时怎样控制读取位置 | [Kafka 消费位点恢复与独立重放](labs/kafka-offset-replay/README.md)，运行 `./mvnw -B -f labs/kafka-offset-replay/pom.xml clean verify`。 |
| 一条失败发货事件怎样隔离并继续处理同分区订单 | [Spring Kafka + Kafka 死信主题](labs/spring-kafka-shipment-dlt/README.md)，运行 `python3 -B -u labs/spring-kafka-shipment-dlt/verify.py` 核对有限重试与原位点。 |
| 晚到的物流运单还能与订单事件关联吗 | [Kafka Streams 时间窗与宽限](labs/kafka-streams-shipment-join/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/kafka-streams-shipment-join/pom.xml clean test`，核对两条事件时间轨迹。 |
| Kafka 一个未结束事务为什么挡住同分区其他已写订单 | [Kafka 最后稳定偏移量](labs/kafka-open-transaction-visibility/README.md)，对照同分区后续记录和另一分区的可见性。 |
| Kafka 事务提交或中止后，消费者分别能读到什么 | [Kafka + Java 事务可见性](labs/kafka-shipment-transaction-visibility/README.md)，运行 `python3 -B -u labs/kafka-shipment-transaction-visibility/verify.py`，对照两种隔离级别的消息与位点。 |
| 两个 Worker 怎样领取同一分区的独立发货任务 | [Kafka Share Group + Java](labs/kafka-share-group/README.md)，启动 Kafka 4.4.0 后运行 `./mvnw -B -ntp -f labs/kafka-share-group/pom.xml -Dkafka.bootstrap.servers=127.0.0.1:19092 clean verify`，核对逐条确认和释放后重投。 |
| 多个发货消费者怎样分摊订单并保持同一订单的事件顺序 | [Pulsar Key_Shared + Java](labs/pulsar-key-shared/README.md)，运行 `sh labs/pulsar-key-shared/verify.sh` 核对同键路由和状态顺序，并验证 [A 掉线后 B 接手未确认事件](labs/pulsar-key-shared/README.md#auto_split-消费者接手)。 |
| Pulsar 的失败发货事件怎样有限重试并进入死信主题 | [Pulsar Shared + Java](labs/pulsar-shipment-dead-letter/README.md)，运行 `sh labs/pulsar-shipment-dead-letter/verify.sh`，核对重试计数、死信原始信息和后续订单确认。 |
| Java 应用怎样通过本地 Event Bus 请求库存核验 | [Vert.x Worker Verticle](labs/vertx-shipment-eligibility/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/vertx-shipment-eligibility/pom.xml clean test`，核对应用内回复及接收者下线结果。 |
| 一个运单有多个包裹时怎样等各包裹都扫到再发齐件消息 | [Spring Integration Aggregator](labs/spring-integration-shipment-aggregator/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/spring-integration-shipment-aggregator/pom.xml clean test`，核对分组、去重、缺件及丢弃通道。 |
| 东仓加急 Worker 怎样只接同仓加急发货任务 | [Apache Artemis + Jakarta Messaging selector](labs/artemis-shipment-selector/README.md)，运行 `./mvnw -B -ntp -f labs/artemis-shipment-selector/pom.xml clean test` 核对按属性消费。 |
| 延时提货提醒与即时发货任务怎样共用一个 Artemis 队列 | [Artemis + Jakarta JMS 延时投递](labs/artemis-scheduled-shipment-delivery/README.md)，运行 `./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test`，核对到期时间和接收顺序。 |
| 坏的订单消息总是处理失败时怎样隔离 | [ActiveMQ Artemis + Jakarta JMS](labs/artemis-jms-dead-letter/README.md)，运行 `./mvnw -B -f labs/artemis-jms-dead-letter/pom.xml clean verify` 核对重投、死信与正常提交。 |
| 收到 Broker 确认后怎样核对消息确实有路由 | [RabbitMQ + Java 发布确认](labs/rabbitmq-publisher-confirms/README.md)，运行 `sh labs/rabbitmq-publisher-confirms/verify.sh` 对照入队和 `NO_ROUTE` 返回。 |
| 慢发货 Worker 占用任务时怎样避免堆在它的通道里 | [RabbitMQ 消费预取](labs/rabbitmq-worker-prefetch/README.md)，准备 JDK 17 和 Docker，运行 `sh labs/rabbitmq-worker-prefetch/verify.sh` 核对 ready 与未确认数量。 |
| 怎样限制订单服务只发布、发货服务只消费 | [RabbitMQ vhost 与 Java 权限实验](labs/rabbitmq-shipment-permissions/README.md)，准备 Docker 和 JDK 17，运行 `sh labs/rabbitmq-shipment-permissions/verify.sh`。 |
| 设备短时断网后怎样接回离线指令 | [Mosquitto + Paho MQTT](labs/mosquitto-offline-qos1/README.md)，安装实验依赖后运行 `python labs/mosquitto-offline-qos1/verify.py` 核对会话恢复。 |
| 仓库大屏新订阅时怎样读到最新且未过期的状态 | [Mosquitto MQTT 5 保留状态](labs/mosquitto-warehouse-retained-state/README.md)，核对覆盖、撤销、到期。 |
| 仓库终端突然掉线时怎样通知监控 | [Mosquitto + Paho MQTT 5 遗嘱](labs/mosquitto-warehouse-last-will/README.md)，运行实验核对异常断开后的 QoS 1 通知和维护下线。 |
| 多个发货索引 Worker 怎样分工，监控仍能看全 | [Mosquitto MQTT 5 共享订阅](labs/mosquitto-shared-shipment-indexers/README.md)，对照普通订阅和一个 Worker 下线。 |
| 多个发货工作者同时申请同一运单箱位时怎样控制余量 | [Apache Pekko Typed Actor + Java](labs/pekko-shipment-reservation/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/pekko-shipment-reservation/pom.xml clean test`，核对并发申请和单个 Actor 的停止。 |
| 发货通知邮件怎样在 Maven 构建时检查 HTML 模板 | [jte + Java](labs/jte-shipment-email/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/jte-shipment-email/pom.xml clean test`，核对预编译和收件人字段的渲染结果。 |
| 怎样在测试中阻止发货应用层直接依赖存储实现 | [ArchUnit + JUnit](labs/archunit-shipment-layering/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/archunit-shipment-layering/pom.xml clean test`，核对正常调用与越层依赖。 |
| 同一服务内，订单支付后怎样给用户发积分 | [Spring Modulith 订单积分实验](#spring-modulith-订单积分实验)，用集成测试复现失败重投、重复投递和投递记录清理。 |
| 客户端怎样建立长连接并双向收发消息 | [Netty WebSocket 回显实验](labs/netty-websocket/README.md)，建立连接、核对文本回显并正常关闭。 |
| Netty 把收到的发货帧交给异步线程时怎样保留并释放缓冲 | [Netty ByteBuf 引用计数](labs/netty-retained-frame-worker/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/netty-retained-frame-worker/pom.xml clean test`，核对正常交接及拒绝后的引用数。 |
| Netty 导出流写不动时怎样暂缓生成数据 | [Netty 写缓冲水位](labs/netty-export-write-watermark/README.md)，核对可写事件、暂停下一块和 TCP 实际字节。 |
| 发货终端分段或连在一起发送时怎样还原每条消息 | [Netty + TCP 长度字段分帧](labs/netty-length-field-framing/README.md)，运行 `./mvnw -B -ntp -f labs/netty-length-field-framing/pom.xml test` 核对拆帧、回显与超长拒绝。 |
| 阻塞的发货报表查询怎样避免占住 HTTP I/O 线程 | [Undertow + XNIO Worker](labs/undertow-report-dispatch/README.md)，用 JDK 21 运行 `./mvnw -B -ntp -f labs/undertow-report-dispatch/pom.xml clean test`，核对状态请求与报表的执行线程。 |
| Helidon 的 HTTP 处理器怎样验证实际使用 JDK 虚拟线程 | [Helidon SE + Java 21](labs/helidon-virtual-shipment-requests/README.md)，运行 `./mvnw -B -ntp -f labs/helidon-virtual-shipment-requests/pom.xml clean test`，核对两个请求的线程与完成顺序。 |
| Node.js 异步报表校验时，库存文件读取为什么也在等 | [Node.js libuv 线程池](labs/node-inventory-libuv-contention/README.md)，区分事件循环可用与文件任务排队。 |
| 大文件校验怎样移交给 Node.js Worker | [Worker Threads 清单字节移交](labs/node-worker-shipment-bytes/README.md)，对照所有权转移、复制和运单验证。 |
| 仓库导出页面来不及刷新时怎样只交付最新待显示进度 | [RxJava Flowable](labs/rxjava-latest-export-progress/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/rxjava-latest-export-progress/pom.xml clean test`，核对快慢订阅、最后一条进度和取消。 |
| 并发查仓库报价时怎样保留业务展示顺序 | [Project Reactor 报价顺序](labs/reactor-warehouse-quote-order/README.md)，运行 `./mvnw -B -ntp -f labs/reactor-warehouse-quote-order/pom.xml clean test`，对照订阅、完成和输出顺序。 |
| 同机发货信号消费跟不上时怎样暂停并恢复发布 | [Aeron + Java IPC 背压](labs/aeron-ipc-back-pressure/README.md)，运行 `./mvnw -B -ntp -f labs/aeron-ipc-back-pressure/pom.xml clean test`，核对受拒记录和恢复后的顺序。 |
| gRPC 进程已启动时怎样判断能否接库存流量 | [gRPC Java + grpc_health_probe](labs/grpc-health-probe/README.md)，用标准 Health RPC 核对就绪、存活和恢复。 |
| 订单 API 改了字段结构，怎样让新旧客户端共用一个地址 | [Spring MVC + Spring Boot 4 API 版本](labs/spring-mvc-api-version/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/spring-mvc-api-version/pom.xml clean verify`，核对旧默认版本、新版本和无效版本。 |
| PATCH 运单时怎样区分保留、清空备注和替换通知渠道 | [Parsson + JSON Merge Patch](labs/parsson-shipment-merge-patch/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/parsson-shipment-merge-patch/pom.xml clean test`，核对三个情况和字段校验。 |
| 中文仓库名怎样按拼音排序并稳定分页 | [ICU4J + Java](labs/icu4j-warehouse-pinyin/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/icu4j-warehouse-pinyin/pom.xml clean test`，核对同名仓库的分页边界。 |
| Java 发货模块怎样按履约方式注册并选择处理策略 | [Guice MapBinder + Java](labs/guice-fulfillment-mapbinder/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/guice-fulfillment-mapbinder/pom.xml clean test`，核对策略选择、未注册方式与重复键。 |
| 修改运单地址时怎样只更新允许的字段 | [MapStruct + Java 运单 PATCH](labs/mapstruct-shipment-patch/README.md)，运行 `./mvnw -B -ntp -f labs/mapstruct-shipment-patch/pom.xml clean test`，核对生成的 Mapper 和字段更新结果。 |
| 创建和部分修改运单怎样用不同参数校验规则 | [Hibernate Validator + Jakarta Validation](labs/hibernate-validator-shipment-request/README.md)，运行 `./mvnw -B -ntp -f labs/hibernate-validator-shipment-request/pom.xml clean test`，核对必填、格式和嵌套地址。 |
| Go 并查两仓时一方报价失败，怎样取消另一笔 HTTP 请求 | [Go errgroup + net/http](labs/go-errgroup-warehouse-cancel/README.md)，用 Go 1.26 运行 `go -C labs/go-errgroup-warehouse-cancel test -count=3 -v`，核对真实 HTTP 取消与两仓都成功。 |
| 一家承运商占着 HTTP 连接时，怎样给另一家留连接容量 | [Apache HttpClient 5 路由连接池](labs/httpclient5-carrier-route-pool/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/httpclient5-carrier-route-pool/pom.xml clean test`，核对等待和跨路由响应。 |
| Java 对账程序怎样边接收边写出发货 CSV | [Retrofit + OkHttp](labs/retrofit-shipment-streaming/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/retrofit-shipment-streaming/pom.xml clean test`，对照流式读取和默认缓冲。 |
| 对账导出写不动时怎样暂停读数据 | [Node.js Streams 背压](labs/node-stream-export-backpressure/README.md)，核对排队字节、顺序和写入失败。 |
| 承运商状态的中文被拆到两个字节块时怎样安全导入 | [Node.js UTF-8 解码流](labs/node-shipment-utf8-stream/README.md)，核对完整中文、截断失败及原批次保留。 |
| Java 商品服务怎样在价格未变时跳过重复下载 | [OkHttp + HTTP ETag](labs/okhttp-product-cache-revalidation/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/okhttp-product-cache-revalidation/pom.xml clean test`，核对 304、磁盘缓存和改价后的新响应。 |
| 对账报表下载失败时怎样保留上一份 | [curl 安全更新](labs/curl-shipment-report-safe-refresh/README.md)，区分 HTTP 错误、截断与内容错误。 |
| 仓库导出进度流断开后怎样从上次收到的事件继续 | [Spring WebFlux SSE](labs/webflux-export-progress-sse/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/webflux-export-progress-sse/pom.xml clean test`，核对实际重连、补发和完成通知。 |
| SSE 重连的游标已超出保留范围怎么办 | [sse-starlette 快照重同步](labs/sse-starlette-progress-resync/README.md)，区分补发、替换快照和无效游标。 |
| Java 服务怎样用声明式接口查询承运商轨迹 | [Spring HTTP Service Client + Jackson](labs/spring-http-service-client-shipment/README.md)，运行 `./mvnw -B -ntp -f labs/spring-http-service-client-shipment/pom.xml clean test`，检查实际请求和 HTTP 错误。 |
| GraphQL 查询订单列表时怎样避免逐单查询仓库 | [Spring for GraphQL + H2](labs/spring-graphql-batch-orders/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/spring-graphql-batch-orders/pom.xml clean verify`，核对返回内容和实际 SQL 次数。 |
| 仓库服务怎样让 HTTP 状态页和 gRPC 查询共用监听端口 | [Armeria + Protobuf](labs/armeria-http-grpc-shipment/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/armeria-http-grpc-shipment/pom.xml clean test`，核对两种协议及查询错误。 |
| 内部助手怎样发现并调用只读库存工具 | [MCP Java SDK + Tomcat](labs/mcp-java-warehouse-stock/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/mcp-java-warehouse-stock/pom.xml clean test`，核对工具发现、库存结果和参数错误。 |
| 手头没有 `.proto` 时怎样查本地 gRPC 服务并验证一次查询 | [gRPC Reflection + grpcurl](labs/grpc-shipment-reflection/README.md)，用 JDK 17 和 grpcurl 运行测试，核对服务发现、描述和库存状态查询。 |
| gRPC 后端重启时怎样让读请求等连接恢复 | [gRPC Java Wait-for-Ready](labs/grpc-wait-for-ready/README.md)，运行 `./mvnw -B -ntp -f labs/grpc-wait-for-ready/pom.xml clean test` 核对快速失败、恢复与截止时间。 |
| 两个 Java 服务怎样用 Dubbo Triple 直连查询运费 | [Apache Dubbo Triple + Java](labs/dubbo-triple-shipment-quote/README.md)，准备 JDK 17 与 IPv6 回环后运行 `./mvnw -B -ntp -f labs/dubbo-triple-shipment-quote/pom.xml clean test`，核对真实 RPC 与端口释放。 |
| gRPC 服务端流怎样按客户端处理速度逐条交付 | [gRPC + Java 发货流控](labs/grpc-shipment-stream-flow/README.md)，运行 `./mvnw -B -ntp -f labs/grpc-shipment-stream-flow/pom.xml clean test`，核对入站配额和完成通知。 |
| 订单服务调用库存时怎样共用请求的超时预算 | [gRPC + Protocol Buffers](labs/grpc-deadline/README.md)，运行 `./mvnw -B -f labs/grpc-deadline/pom.xml clean verify` 验证两跳调用和取消。 |
| 仓库标签出现意外值时怎样约束指标序列数 | [Micrometer + Prometheus 标签上限](labs/micrometer-prometheus-tag-budget/README.md)，运行 `./mvnw -B -ntp -f labs/micrometer-prometheus-tag-budget/pom.xml clean test` 核对真实抓取文本。 |
| 怎样查看最近几秒的装箱批次分布，同时保留累计批次数 | [Dropwizard Metrics Histogram](labs/dropwizard-rolling-packing-metrics/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/dropwizard-rolling-packing-metrics/pom.xml clean test`，核对时间窗和中位数。 |
| 发货资格检查变慢时怎样查达标次数 | [Micrometer Timer + Actuator + Prometheus](labs/micrometer-actuator-timer/README.md)，查询检查通过和拒绝的次数及耗时桶。 |
| Java 发货量周期取走时怎样不丢并发增量 | [JDK AtomicLong](labs/jdk-atomic-warehouse-counts/README.md)，对照读后清零和原子取走。 |
| Java 库存页怎样同时读到一致的可售数和预留数 | [JDK StampedLock](labs/jdk-stamped-stock-snapshot/README.md)，复现线程交错并修正混读。 |
| 发货服务实例重启后怎样正确统计发货量 | [VictoriaMetrics + MetricsQL](labs/victoriametrics-shipment-counter/README.md)，把单节点二进制加入 `PATH`，运行 `python3 labs/victoriametrics-shipment-counter/verify.py` 核对重置与汇总。 |
| 告警上线前怎样验证等待、触发与恢复 | [Prometheus 告警规则实验](labs/prometheus-rules/README.md)，用固定样本检查等待和恢复，或按[订单服务监控](docs/scenarios/order-service-monitoring.md#roster-snapshot)区分名单过期、漏登记与[跨环境同名漏报](docs/scenarios/order-service-monitoring.md#roster-environment)。 |
| 两个订单实例同时出故障时怎样只发一条告警 | [Prometheus + Alertmanager](labs/alertmanager-webhook/README.md)，核对合并通知，或处理[开单后重试与复发](docs/scenarios/order-service-monitoring.md#ticket-retry)和[名单故障误报恢复](docs/scenarios/order-service-monitoring.md#roster-ticket)。 |
| 库存 API 错误比例过高时怎样自动卡住发布 | [Grafana k6 + HTTP 库存 API](labs/k6-http-release-gate/README.md)，准备 Python 3.9+ 和 k6 2.4.0 后运行 `python3 -B labs/k6-http-release-gate/verify.py --k6 /path/to/k6`。 |
| 发货对账命令怎样要求单仓或全仓恰选一个 | [Picocli + Java](labs/picocli-shipment-reconciliation-scope/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/picocli-shipment-reconciliation-scope/pom.xml clean test`，核对退出码与计划。 |
| 两个导出重试怎样避免覆盖已交付文件 | [Java NIO 首次发布](labs/jdk-nio-first-publisher/README.md)，对照原子移动覆盖与硬链接首次发布。 |
| Java 调导出子进程只等待为什么会卡住 | [JDK ProcessBuilder 两路输出](labs/jdk-shipment-process-pipes/README.md)，实测诊断堵住管道及合并日志污染 CSV。 |
| 报表导出超时时怎样结束助手且保留旧结果 | [Python subprocess](labs/python-subprocess-export-timeout/README.md)，验证 Linux 进程组收尾和文件交付。 |
| 入库和出库报表怎样共用一次校验并在生成后组装清单 | [Go Task + Taskfile](labs/taskfile-warehouse-reports/README.md)，准备 Task CLI 后用验证脚本核对共享依赖、两份报表和坏输入。 |
| 基础设施配置重命名时怎样迁移 OpenTofu 状态地址 | [OpenTofu moved](labs/opentofu-warehouse-resource-move/README.md)，准备 CLI 后运行 `python3 -B labs/opentofu-warehouse-resource-move/verify.py`，核对计划动作和应用后的资源 ID。 |
| 扩容前怎样核对 Spring 连接池的总预算 | [CUE + Kubernetes 发布值](labs/cue-database-budget/README.md)，准备 CUE 后运行 `sh labs/cue-database-budget/verify.sh` 核对超额拦截和预算边界。 |
| 发布前怎样发现 Helm 环境参数填错 | [Helm 参数校验实验](labs/helm-values-schema/README.md)，用 `values.schema.json` 检查端口类型、取值范围和键名拼写。 |
| Java 项目怎样用 Maven 导出分层镜像并核对变化 | [Jib Maven + OCI](labs/jib-java-layered-tar/README.md)，准备 JDK 17 和 Python 3 后运行 `python3 labs/jib-java-layered-tar/verify.py`。 |
| 前端服务发布时怎样列出依赖并核对升级 | [Syft + npm 锁文件 SBOM](labs/syft-service-sbom/README.md)，准备 `syft` 后运行 `python3 labs/syft-service-sbom/verify.py /path/to/syft`，核对直接、传递和开发依赖。 |
| 怎样确认下载的发布文件与原签名清单对应 | [Cosign + SHA-256 发布清单](labs/cosign-release-manifest/README.md)，准备 `cosign` 后运行 `python3 labs/cosign-release-manifest/verify.py /path/to/cosign`，分别验证文件和签名。 |
| 仓库操作员怎样只查询本仓库的运单 | [Open Policy Agent + Python HTTP 网关](labs/opa-shipment-authorization/README.md)，安装 OPA 1.23.0 后运行 `OPA_BIN=opa python3 -B -m unittest discover -s labs/opa-shipment-authorization -v` 核对授权与失败响应。 |
| 怎样按员工团队分配仓库权限并验证撤销 | [SpiceDB + Python 权限查询](labs/spicedb-warehouse-permissions/README.md)，准备 `spicedb` 后运行 `python3 -B -u labs/spicedb-warehouse-permissions/verify.py --binary /path/to/spicedb`。 |
| 承运商回调怎样在解析 JSON 前核对原始字节 | [JDK HmacSHA256](labs/jdk-mac-shipment-callback/README.md)，核对原文、验签时间窗与幂等边界。 |
| 仓库 API 换 JWT 公钥时怎样不中断旧令牌 | [PyJWT 新旧公钥重叠](labs/pyjwt-warehouse-key-rotation/README.md)，核对签发切换、退役和授权。 |
| Java 发货方法怎样同时检查操作权限和仓库归属 | [Spring Security 方法授权](labs/spring-security-warehouse-method/README.md)，运行 `./mvnw -B -ntp -f labs/spring-security-warehouse-method/pom.xml clean test`，核对实际代理与拒绝后的订单状态。 |
| Java 报价服务怎样为不同承运商绑定各自的费用配置 | [Micronaut `@EachProperty` + `@EachBean`](labs/micronaut-carrier-quote-config/README.md)，用 JDK 25 运行 `./mvnw -B -ntp -f labs/micronaut-carrier-quote-config/pom.xml clean test`，核对 Bean 名称、默认费率和缺失配置。 |
| Go 发货 Worker 怎样在配置文件被替换后热加载并保留有效值 | [fsnotify + Go](labs/fsnotify-worker-config-reload/README.md)，运行 `go -C labs/fsnotify-worker-config-reload test -count=3 -v`，核对真实文件事件和解析失败后的恢复。 |
| Java 发货 Worker 怎样共用默认配置并按仓区改参数 | [Commons Configuration + Java](labs/commons-configuration-warehouse-overrides/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/commons-configuration-warehouse-overrides/pom.xml clean test`，核对覆盖、回退和坏配置。 |
| 发货规则改坏了怎样保住正在处理的批次 | [Commons Configuration 热重载](labs/commons-configuration-dispatch-reload/README.md)，拒绝超重试预算，旧批次仍用原快照。 |
| 仓库 YAML 的重复配置怎样避免静默扩容 | [PyYAML 严格额度配置](labs/pyyaml-warehouse-quota/README.md)，保留上一次有效额度并提示重复行。 |
| Java 读取 YAML 时怎样保留线路号前导零 | [SnakeYAML Engine 路由类型](labs/snakeyaml-warehouse-route-types/README.md)，核对文本编号和布尔开关。 |
| Python 发货任务怎样读取环境变量和挂载文件并校验配置 | [Pydantic Settings](labs/pydantic-settings-shipment-worker/README.md)，用 Python 3.11+ 按教程运行 `unittest`，核对部署覆盖、缺失凭据和非法批次。 |
| 同一结算服务怎样只对指定门店启用新功能 | [OpenFeature + flagd](labs/openfeature-flagd/README.md)，运行 `sh labs/openfeature-flagd/verify.sh` 核对试点门店、普通门店和缺少旗标三种结果。 |
| 取消 Python 导出请求后，后台线程还占名额吗 | [AnyIO 线程配额](labs/anyio-export-thread-limit/README.md)，核对两种取消方式与实际文件。 |
| Python 库存 Worker 怎样用同一份锁文件部署和测试 | [uv + HTTPX + pytest](labs/uv-warehouse-dependency-groups/README.md)，用 Python 3.13 运行 `python3 -B labs/uv-warehouse-dependency-groups/verify.py`，核对运行依赖与过期锁检查。 |
| 离线部署怎样只安装已批准的仓库规则包 | [pip 分发包摘要](labs/pip-wheel-hash-warehouse-rules/README.md)，拒绝同名同版本但字节不同的包。 |
| Java 构建怎样在编译前发现同一个依赖要求两个版本 | [Maven Enforcer 依赖收敛](labs/maven-enforcer-dependency-convergence/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/maven-enforcer-dependency-convergence/pom.xml validate`，按教程对照两条冲突路径。 |
| Go 库存 Worker 结束后怎样查还有 goroutine 留在等待 | [goleak + Go Context](labs/goleak-stock-worker-shutdown/README.md)，运行 `go -C labs/goleak-stock-worker-shutdown test -count=1 -v`，核对取消前后的 Worker 栈和退出信号。 |
| 怎样自动查出库存预占、取消和发货组合造成的数量错误 | [Hypothesis + unittest](labs/hypothesis-stock-state-machine/README.md)，用 Python 运行状态机测试，核对重复操作与缩短后的失败序列。 |
| 发布前怎样发现 Kubernetes Service 的 selector 找不到工作负载 | [Conftest + Rego](labs/conftest-service-deployment-selector/README.md)，用官方 CLI 跑验证，核对清单标签和命名空间。 |
| 发布验证怎样防止空实例列表误通过 | [jq 仓库发布门禁](labs/jq-warehouse-rollout-gate/README.md)，核对实例、版本和命令退出码。 |
| 优惠券满额边界怎样定位到首次回归 | [Git bisect 自动二分](labs/git-bisect-coupon-boundary/README.md)，区分明确失败和不可测的历史版本。 |
| 预发和生产怎样共用发布清单并拦截错误字段 | [Kustomize + kubeconform](labs/kustomize-overlays/README.md)，对照环境差异，并用 Kubernetes Schema 校验渲染结果。 |
| 发货报表视图改定义时怎样只重跑这一份 SQL | [Flyway 可重复迁移](labs/flyway-repeatable-report-view/README.md)，运行 `./mvnw -B -ntp -f labs/flyway-repeatable-report-view/pom.xml clean test` 核对校验和和报表结果。 |
| 新版应用如何在启动时升级旧订单表 | [Spring Boot + Flyway](labs/flyway/README.md)，验证自动迁移、重启和脚本校验失败时的启动行为。 |
| Python 批量写 PostgreSQL 时怎样验证失败批次回滚及同步后恢复 | [Psycopg 3 Pipeline](labs/psycopg-pipeline-shipment-batches/README.md)，按教程执行 `./run.sh`，核对重复键、跳过语句和实际提交结果。 |
| SQLite 迁移新增列后回填失败，怎样核对回滚和重跑 | [Goose + SQLite](labs/goose-shipment-migration/README.md)，准备官方 Goose 后按教程运行脚本，核对失败和修正后的表结构与历史。 |
| 共用数据库迁移时怎样只给演示环境写样例运单 | [Liquibase `@demo` 上下文 + H2](labs/liquibase-demo-context/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/liquibase-demo-context/pom.xml clean test`，核对建表、样例行和迁移记录。 |
| 发版失败时怎样撤销新列并保留旧订单 | [Liquibase + H2 按标签回退](labs/liquibase-rollback/README.md)，运行 `./mvnw -B -f labs/liquibase-rollback/pom.xml clean verify` 检查列结构、订单数据和迁移记录。 |
| 订单表怎样从主库同步到报表库 | [PostgreSQL 逻辑复制](labs/postgres-logical-replication/README.md)，运行 `./mvnw -B -f labs/postgres-logical-replication/pom.xml clean verify` 验证全量、增量和暂停恢复。 |
| 发货待办提交后怎样唤醒 Java 工作者 | [PostgreSQL LISTEN/NOTIFY + JDBC](labs/postgres-listen-notify/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/postgres-listen-notify/pom.xml clean verify`，核对提交、回滚和启动时补扫。 |
| 用 PostgreSQL 排他跑日报时，什么时候会释放锁 | [PostgreSQL advisory lock](labs/postgres-advisory-report-scope/README.md)，实测事务、会话范围与日结唯一键。 |
| 扣库存等锁超时后怎样回滚并重做整笔 | [PostgreSQL 行锁与语句超时](labs/postgres-stock-lock-timeout/README.md)，核对 SQLSTATE、库存和流水。 |
| 历史重复让并发建唯一索引失败，怎么确认重建有效 | [PostgreSQL 并发唯一索引](labs/postgres-concurrent-shipment-index/README.md)，核对无效对象、恢复和商家内唯一。 |
| 下游怎样从订单表读到新增、修改和删除事件 | [Debezium + PostgreSQL](labs/debezium-postgres-events/README.md)，运行 `./mvnw -B -f labs/debezium-postgres-events/pom.xml clean verify`，核对快照和 CDC 事件。 |
| MongoDB 订单消费者重启后怎样补齐离线期间的状态 | [MongoDB Change Stream + PyMongo](labs/mongodb-change-stream-resume/README.md)，准备 PyMongo 和 `mongod` 后运行 `python labs/mongodb-change-stream-resume/verify.py --mongod /path/to/mongod`。 |
| 保存发货状态时怎样让下游只收到已提交的事件 | [PostgreSQL 事务 Outbox + Debezium](labs/debezium-postgres-outbox/README.md)，运行 `./mvnw -B -f labs/debezium-postgres-outbox/pom.xml clean verify` 核对事务和事件映射。 |
| Worker 重启后怎样继续传输新增的发货文件记录 | [Kafka Connect FileStream + Kafka](labs/kafka-connect-filestream/README.md)，运行 `python3 labs/kafka-connect-filestream/verify.py /path/to/kafka_2.13-4.4.0` 核对输出和两端位点。 |
| 库存快照字段顺序不同怎样生成相同的内容指纹 | [Go CBOR + SHA-256](labs/cbor-stock-fingerprint/README.md)，运行 `go -C labs/cbor-stock-fingerprint test -count=1 -v`，核对确定性编码和无效输入。 |
| 发货费用、冲减和零值在事件中怎样保留两位小数 | [Apache Avro decimal + Java](labs/avro-shipment-fee-decimal/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/avro-shipment-fee-decimal/pom.xml clean test`，核对实际二进制往返及精度错误。 |
| 旧消费者收到新发货状态怎样避免误发通知 | [Apache Avro 枚举回退](labs/avro-shipment-status-enum/README.md)，实测无默认值、转人工回退和危险默认值。 |
| Avro 运单字段改名，旧消费者和新生产者怎样先后上线 | [Avro reader 字段别名](labs/avro-shipment-field-rename/README.md)，核对两方向解析及 ID 是否保留。 |
| 订单消息增加字段时怎样检查旧消息仍可读 | [Apicurio Registry + Avro](labs/apicurio-avro-compatibility/README.md)，运行 `python3 labs/apicurio-avro-compatibility/verify.py /path/to/quarkus-run.jar` 核对版本兼容与拒绝。 |
| 发货事件走 HTTP 时，CloudEvents 元数据放在请求头还是正文 | [CloudEvents Go SDK](labs/cloudevents-http-parcel/README.md)，运行 `go -C labs/cloudevents-http-parcel test -count=1 -v`，核对两种模式和缺失事件 ID。 |
| 同一消息 Topic 里的打包和交接事件怎样映射到各自的 Java 类型 | [Jackson 3 类型字段](labs/jackson-shipment-event-types/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/jackson-shipment-event-types/pom.xml clean test`，核对 JSON 往返和未知事件。 |
| 发货数据流怎样接收有效事件并单独保留坏数据 | [Redpanda Connect + Bloblang](labs/redpanda-connect-shipment-quarantine/README.md)，用实际 CLI 和本地输出文件核对正常事件和隔离结果。 |
| 两种承运商状态回调怎样统一成发货事件 | [JSONata + Node.js](labs/jsonata-carrier-webhook/README.md)，用 npm 锁文件安装后运行测试，核对状态码、UTC 时间和无效回调。 |
| 承运商改运单字段名时怎样拒绝冲突双写 | [Pydantic 字段别名](labs/pydantic-shipment-alias-migration/README.md)，兼容旧新键并保留原运单号。 |
| 订单事件怎样按配送方式验证地址并拦住未知字段 | [NetworkNT + JSON Schema](labs/json-schema-order-validation/README.md)，运行 `./mvnw -B -ntp -f labs/json-schema-order-validation/pom.xml clean test`，核对错误位置和发布回调。 |
| 修改订单 Protobuf 时怎样在发布前发现不兼容 | [Buf CLI + Protocol Buffers](labs/buf-protobuf-breaking/README.md)，准备 Buf 1.75.0 和 Python 3 后运行 `python3 labs/buf-protobuf-breaking/verify.py --buf /path/to/buf`。 |
| Java 中转先转 JSON 会不会丢掉新版 Protobuf 字段 | [Protobuf 二进制与 ProtoJSON 转发](labs/protobuf-json-forwarding/README.md)，对照保留、拒绝和转换丢失。 |
| 怎样从 OpenAPI 契约生成 Java 运单查询客户端 | [OpenAPI Generator + Maven](labs/openapi-generator-shipment-client/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/openapi-generator-shipment-client/pom.xml clean test`，核对生成代码和真实 HTTP 200、404。 |
| 物流查询接口怎样生成并核对 OpenAPI 契约 | [TypeSpec + OpenAPI](labs/typespec-shipment-openapi/README.md)，用 Node.js 安装锁定依赖后执行 `npm run verify`，核对路径参数、状态码和响应体。 |
| 发货报表持续慢速下载时怎样限制总耗时 | [HTTPX 下载超时](labs/httpx-report-network-budget/README.md)，区分等下一段与整份下载预算。 |
| 提交运单遇到 HTTP 重定向怎样核对方法和正文 | [HTTPX 302/307 运单对照](labs/httpx-shipment-redirect-contract/README.md)，核对默认不跟随、跨源正文和授权头。 |
| 运单查询超时是等连接，还是承运商没响应 | [aiohttp 追踪](labs/aiohttp-shipment-queue-telemetry/README.md)，对照排队、读响应头和读完正文。 |
| Python 运单接口怎样共用 HTTP 连接并在停机时关闭 | [FastAPI + HTTPX Lifespan](labs/fastapi-httpx-lifespan/README.md)，按教程运行单元测试，核对 TCP 复用、上游失败和关闭。 |
| 运单查询接口怎样拒绝错误参数并只输出约定字段 | [Fastify 请求与响应 Schema](labs/fastify-shipment-response-schema/README.md)，用 Node.js 执行 `npm run verify`，对照真实 HTTP 200、400、404。 |
| 怎样把周边送货点按网格归组并选出合单候选 | [H3 网格 + Python](labs/h3-shipment-neighborhood/README.md)，按教程运行验证脚本，核对分桶、邻格和球面距离。 |
| 发货报表怎样按发货时已生效的报价计算货品成本 | [ClickHouse ASOF JOIN + chDB](labs/clickhouse-asof-shipment-cost/README.md)，按教程执行验证脚本，核对历史价格、未匹配记录及零成本。 |
| 运费更正和重复回调以后怎样只算最新金额 | [ClickHouse ReplacingMergeTree + chDB](labs/clickhouse-versioned-shipments/README.md)，安装教程中的 chDB 后运行 `python labs/clickhouse-versioned-shipments/verify.py` 对照明细与最新金额。 |
| 球星卡四位小数价格的第一笔变化怎样算 | [ClickHouse 价格窗口前值](labs/clickhouse-price-window-predecessor/README.md)，保留区间起点前最新价并处理同毫秒顺序。 |
| 商品下架后为什么不能提前按在售过滤 | [ClickHouse 商品版本与下架](labs/clickhouse-catalog-delisting-order/README.md)，对照先选最新与提前过滤复活旧价。 |
| 商品详情怎样找同门店同仓的在售相似商品 | [PostgreSQL + pgvector](labs/pgvector-product-search/README.md)，运行 `sh labs/pgvector-product-search/verify.sh` 核对筛选范围、余弦距离和排序。 |
| 支付看板怎样跨批去重，改买家或改日后怎样重算 | [只追加的增量汇总](labs/clickhouse-payment-rollup/README.md) · [历史纠错](docs/scenarios/daily-sales-day-boundary.md#payment-rebuild) · [漏日拒发](docs/scenarios/daily-sales-day-boundary.md#payment-coverage) |
| 优惠券发给谁，怎样排除退款和测试账号、处理会员退出 | [定向发券与撤回](docs/scenarios/coupon-claim-quota.md#targeted-audience)用 MySQL 复核当前资格，或[重新同意后要求新名单](docs/scenarios/coupon-claim-quota.md#consent-generation)。 [RoaringBitmap + Java 发券人群](labs/roaring-bitmap-coupon-audience/README.md)，运行 `./mvnw -B -ntp -f labs/roaring-bitmap-coupon-audience/pom.xml clean test` 核对交集、剔除和名单恢复。 |
| 发货批次重放或旧版本晚到时怎样更新数据湖 | [Delta Lake + PyArrow MERGE](labs/delta-rs-shipment-merge/README.md)，按教程运行单元测试，核对行数、费用和 Delta 提交历史。 |
| 发货金额补录后怎样复算结账时的旧报表 | [Iceberg + PyIceberg + Parquet](labs/iceberg-shipment-snapshots/README.md)，安装实验依赖后运行 `python labs/iceberg-shipment-snapshots/verify.py` 比较快照金额。 |
| 运费更正和旧批重发时怎样增量更新对账报表 | [dbt Core + DuckDB](labs/dbt-duckdb-shipment-revisions/README.md)，安装实验依赖后运行 `python -B labs/dbt-duckdb-shipment-revisions/verify.py`，核对晚到旧版本和同批重跑。 |
| SQLite 发货日报迁移到 DuckDB 后怎样核对结果 | [SQLGlot + SQLite + DuckDB](labs/sqlglot-shipment-report/README.md)，按教程运行单元测试，对照转换后的 SQL、日报边界、单量和运费。 |
| 承运商 XML 清单怎样在入库前校验运单和运费 | [Java JAXP + XSD](labs/jaxp-carrier-manifest-schema/README.md)，核对重复编号、整数分和协议命名空间。 |
| 怎样复用发货事件契约，又拦截未声明字段 | [Python jsonschema](labs/jsonschema-warehouse-event-compose/README.md)，组合共用字段与仓库扩展。 |
| 订单导出新增一列后怎样对账旧文件和新文件 | [DuckDB + Parquet 结构合并](labs/duckdb-parquet-schema/README.md)，安装实验依赖后运行 `python labs/duckdb-parquet-schema/verify.py` 核对金额、优惠覆盖和字段顺序。 |
| 发货报表怎样通过进程管道接收分批数据并保留金额精度 | [Apache Arrow + DuckDB](labs/arrow-duckdb-shipment-stream/README.md)，安装实验依赖后运行 `python labs/arrow-duckdb-shipment-stream/verify.py`，核对两个批次和十进制金额。 |
| 发货对账 CSV 转 Parquet 怎样保住文本编号和精确金额 | [PyArrow CSV + DuckDB](labs/arrow-csv-settlement-parquet/README.md)，用真实落盘文件核对类型、金额和拒绝坏输入。 |
| 报表目录里的 000042 与 42 怎样保持不同仓库 | [PyArrow Hive 分区类型](labs/arrow-hive-warehouse-key/README.md)，核对前导零、费用和缺仓库文件。 |
| 跨时区仓库的发货日报怎样按当地零点截单 | [Python zoneinfo + SQLite](labs/zoneinfo-shipment-day/README.md)，对照 23、24 和 25 小时的业务日。 |
| 发货对账日填错或跨周年度时怎样避免改天记账 | [JDK 日期严格解析](labs/jdk-strict-settlement-date/README.md)，对照无效闰日、日历年和周所属年。 |
| 怎样合并有序多仓 CSV 并防止坏批覆盖报表 | [Python heapq.merge](labs/python-heapq-shipment-export/README.md)，实测发货排序、重复与临时文件清理。 |
| 新用户首日花费怎样与累计 LTV 分开 | [新客 LTV 选型](docs/scenarios/signup-payment-ltv.md) · [pandas 队列观察窗](labs/pandas-cohort-day-window/README.md) · [MySQL 净额与异常退款核查](docs/scenarios/signup-payment-ltv.md#refund-time)。 |
| 运费对账怎样防止重复仓库档案把金额乘大 | [Polars 连接基数校验](labs/polars-shipment-join-cardinality/README.md)，按教程运行测试，核对复合键、缺档案费用和重复档案拒绝。 |
| 跨 UTC 零点的发货记录怎样按北京时间汇总到正确的周 | [Polars + Python CSV 扫描](labs/polars-shipment-weekly/README.md)，按教程运行单元测试，核对周界、仓库金额与 CSV 下推。 |
| 自定义发货数据源怎样让 SQL 提前按仓库筛选 | [Apache Calcite + Java FilterableTable](labs/calcite-shipment-filter-pushdown/README.md)，运行 `./mvnw -B -ntp -f labs/calcite-shipment-filter-pushdown/pom.xml clean test`，核对下推和剩余条件。 |
| 乱序上报的发货记录怎样按事件时间做分钟汇总 | [QuestDB + HTTP ILP](labs/questdb-shipment-event-time/README.md)，用 JDK 25 启动实验并核对实际写入顺序、SQL 排序和分钟汇总。 |
| 怎样在本机核对指定日期的 Parquet 订单 | [DuckDB + Parquet](labs/duckdb-parquet-report/README.md)，安装实验依赖后运行 `python labs/duckdb-parquet-report/verify.py` 检查分区筛选与金额。 |
| 一人跨渠道付款怎样在全站只算一次 | [DuckDB 渠道去重汇总](labs/duckdb-distinct-buyer-rollup/README.md)，对照渠道人数和全站人数，并区分未知渠道与总计。 |
| 抽赏或商城首次付费，为什么不一定是全站新增 | [DuckDB 首付统计口径](labs/duckdb-first-payment-scopes/README.md)，实测跨月前史、品类和注册日。 |
| 支付事件乱序到达时怎样按付款时间汇总 | [Flink 事件时间窗口](labs/flink-event-time/README.md)，运行 `./mvnw -B -f labs/flink-event-time/pom.xml clean verify` 核对两个窗口和迟到输出。 |
| 响应式订单服务库存不足时怎样一并回滚订单 | [Spring R2DBC + H2](labs/spring-r2dbc-stock-transaction/README.md)，运行 `./mvnw -B -ntp -f labs/spring-r2dbc-stock-transaction/pom.xml clean test` 验证提交、回滚和错误恢复位置。 |
| 订单查询拿不到数据库连接时怎样定位 | [HikariCP + H2](labs/hikaricp-pool/README.md)，运行 `./mvnw -B -f labs/hikaricp-pool/pom.xml clean verify` 验证连接池满载和归还后的恢复。 |
| 发货 SQL 忘了提交就归还连接时，下一次借用会看到什么 | [HikariCP + H2 事务清理](labs/hikaricp-transaction-cleanup/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/hikaricp-transaction-cleanup/pom.xml clean test`，核对事务回滚和连接状态。 |
| HikariCP 怎样导出活跃连接、等待线程和空闲数 | [HikariCP + Micrometer Prometheus](labs/hikaricp-prometheus-pool-metrics/README.md)，运行 `./mvnw -B -ntp -f labs/hikaricp-prometheus-pool-metrics/pom.xml clean test`，核对 JDBC 排队及指标恢复。 |
| 哪类发货查询执行频繁或超过慢查询阈值 | [Druid + MySQL](labs/druid-mysql-stat/README.md)，准备 JDK 17 和 Docker，运行 `sh labs/druid-mysql-stat/verify.sh` 核对 SQL 归组、耗时和连接归还。 |
| 多个发货服务副本怎样共用 PostgreSQL 后端连接 | [PgBouncer + PostgreSQL](labs/pgbouncer-transaction-pool/README.md)，准备 Python 3 和 Docker，运行 `python3 labs/pgbouncer-transaction-pool/verify.py` 核对排队、提交和连接复用。 |
| 多个发货服务副本怎样共用 MySQL 后端连接 | [ProxySQL + MySQL](labs/proxysql-mysql-multiplexing/README.md)，准备 Python 3 和 Docker，运行 `python3 labs/proxysql-mysql-multiplexing/verify.py` 核对事务占用和提交后的复用。 |
| SQLite 主库不可用时怎样恢复最近的发货订单 | [Litestream + SQLite](labs/litestream-sqlite-restore/README.md)，准备官方二进制后运行 `python3 labs/litestream-sqlite-restore/verify.py` 核对 WAL 提交和副本恢复。 |
| Python 发货服务怎样发现库存对象已经被其他会话更新 | [SQLAlchemy 版本列 + SQLite](labs/sqlalchemy-stock-version/README.md)，按教程运行测试，核对过期更新被拒和重读后再提交。 |
| Node.js 发货预留怎样把库存扣减和审计写在同一笔事务 | [Drizzle ORM + SQLite](labs/drizzle-sqlite-inventory-audit/README.md)，按教程安装锁定依赖并执行检查，核对重复审计和库存不足时的数据。 |
| 承运商报价缓存重启后怎样保留原到期时间 | [Badger + Go](labs/badger-carrier-quote-ttl/README.md)，运行 `go -C labs/badger-carrier-quote-ttl test -count=1 -v`，核对重开、短报价过期和其他配置。 |
| 本地发货缓存扫描多久会看到批次中途新增的记录 | [bbolt + Go](labs/bbolt-tenant-shipment-scan/README.md)，用 Go 1.25 运行 `go -C labs/bbolt-tenant-shipment-scan test -count=1 -v`，核对同一读事务续读、租户边界及新事务可见性。 |
| 发货看板重启后怎样避免把同一事件重复累计 | [RocksDB + Java 发货消费位点](labs/rocksdb-shipment-checkpoint/README.md)，运行 `./mvnw -B -ntp -f labs/rocksdb-shipment-checkpoint/pom.xml clean test`，对照原子批次与两次单独写入。 |
| 离线仓库怎样完整切换一批售后价格 | [LMDB 版本快照](labs/lmdb-warehouse-price-generation/README.md)，核对失败回滚、新旧读快照和重开数据库。 |
| 仓库怎样找到两跳内启用的有向配送线路 | [TinkerGraph + Gremlin](labs/tinkergraph-warehouse-lanes/README.md)，运行 `./mvnw -B -ntp -f labs/tinkergraph-warehouse-lanes/pom.xml clean test`，核对直达、中转和禁止路径。 |
| SQLite 的 WAL 还没落回主文件时怎样备份运单 | [SQLite Online Backup + Python](labs/sqlite-online-shipment-backup/README.md)，重新打开备份对照已提交和未提交运单。 |
| 旧触发器补算发货件数后怎样避免给下游发错 | [SQLite RETURNING 与发货事件](labs/sqlite-returning-trigger-outbox/README.md)，用独立读连接核对明细 12 与事件 0/12。 |
| 分批导入先读到包裹时怎样防止孤立运单明细 | [SQLite 延迟外键](labs/sqlite-shipment-foreign-keys/README.md)，核对连接初始化、提交与历史检查。 |
| 商品类目有丢失父级或互相引用时怎样阻止错误目录发布 | [SQLite 类目路径审计](labs/sqlite-category-path-audit/README.md)，核对无效路径及旧目录在失败后仍保留。 |
| 怎样让一个订单只保留一张有效运单又能重打 | [SQLite 部分唯一索引](labs/sqlite-shipment-active-unique/README.md)，核对重复创建、取消与保留历史。 |
| 报表读取期间怎样继续登记新发货 | [SQLite + JDBC 读写快照](labs/sqlite-wal-snapshot/README.md)，运行 `./mvnw -B -f labs/sqlite-wal-snapshot/pom.xml clean verify` 核对报表金额与写入竞争。 |
| 订单列表翻页时有新订单插入，怎样避免重复读取 | [jOOQ + H2 游标分页](labs/jooq-seek-pagination/README.md)，准备 JDK 21 后运行 `./mvnw -B -ntp -f labs/jooq-seek-pagination/pom.xml clean verify`，对照偏移分页和双字段游标。 |
| 发货列表怎样一次返回每张单及其货品明细 | [jOOQ MULTISET + H2](labs/jooq-shipment-multiset/README.md)，用 JDK 21 运行 `./mvnw -B -ntp -f labs/jooq-shipment-multiset/pom.xml clean test`，核对查询次数、顺序和空明细。 |
| 用 jOOQ 导入发货明细怎样只回滚冲突组 | [jOOQ + H2 嵌套事务](labs/jooq-h2-shipment-nested-transaction/README.md)，对照保存点回滚、独立连接可见性和整批回滚。 |
| 仓库库存改动后怎样查看已提交的历史值 | [Hibernate Envers + H2](labs/envers-stock-history/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/envers-stock-history/pom.xml clean test`，核对提交、回滚和快照。 |
| Hibernate ORM 如何一次读出发货单及货品明细 | [Hibernate ORM + H2](labs/hibernate-shipment-fetch-plan/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/hibernate-shipment-fetch-plan/pom.xml clean test`，对照 SQL 次数并确认空明细的发货单仍在。 |
| 订单与审计分属两个 DAO，怎样保证一起提交或回滚 | [Jdbi SQL Object + H2](labs/jdbi-order-transaction/README.md)，运行 `./mvnw -B -ntp -f labs/jdbi-order-transaction/pom.xml clean test`，对照共享 Handle 和两次独立调用。 |
| 仓库最后一件库存怎样只允许一个买家预占 | [Cassandra 轻量事务](labs/cassandra-single-unit-lwt/README.md)，运行 `sh labs/cassandra-single-unit-lwt/verify.sh` 核对并发、条件写入和补货后的旧版本请求。 |
| 多个发货 Worker 怎样从同一张表领取任务 | [MySQL + JDBC 跳过锁定任务](labs/mysql-skip-locked/README.md)，运行 `sh labs/mysql-skip-locked/verify.sh` 核对并行领取和回滚后的接手。 |
| 按门店和日期查发货流水时怎样验证索引有效 | [MySQL 复合索引与执行计划](labs/mysql-shipment-index/README.md)，准备 Docker 和 Python 3，运行 `python3 labs/mysql-shipment-index/verify.py`，核对实际扫描行数和查询结果。 |
| 运费回调重复到达时怎样保留原发货记录 | [MySQL 运单回调补写](labs/mysql-callback-upsert/README.md)，准备 Docker 和 OpenSSL，运行 `sh labs/mysql-callback-upsert/verify.sh` 核对主键、备注、审计和原签收单。 |
| 一条发货回调里的费用数组怎样展开对账 | [MySQL JSON_TABLE](labs/mysql-json-table-shipment-fees/README.md)，用 Docker 和 Python 3 运行 `python3 labs/mysql-json-table-shipment-fees/verify.py`，核对费用顺序、合计和待确认金额。 |
| 订单分表后怎样知道查询会访问几张表 | [ShardingSphere-JDBC + MySQL](labs/shardingsphere-mysql-orders/README.md)，准备 JDK 17、Python 和 Docker，运行 `python3 labs/shardingsphere-mysql-orders/verify.py`。 |
| Camel 路由重启后怎样避免重复写入历史事件 | [Camel + JDBC 去重仓库](labs/camel-jdbc-event-dedup/README.md)，运行 `./mvnw -B -ntp -f labs/camel-jdbc-event-dedup/pom.xml clean test` 核对重启后的业务记录和去重键。 |
| CSV 导入接口临时失败时怎样重投和归档 | [Camel File + HTTP](labs/camel-file-http-import/README.md)，运行 `./mvnw -B -f labs/camel-file-http-import/pom.xml clean verify` 验证重投及成功后的文件移动。 |
| 怎样把完整的对账 CSV 交给合作方读取 | [Apache MINA SSHD + SFTP](labs/sftp-staged-upload/README.md)，运行 `./mvnw -B -ntp -f labs/sftp-staged-upload/pom.xml test` 核对主机密钥、临时文件和最终内容。 |
| 两个请求同时购买最后一件商品怎样防止超卖 | [MyBatis + H2 条件更新](labs/mybatis-stock-update/README.md)，运行 `./mvnw -B -f labs/mybatis-stock-update/pom.xml clean verify` 核对成功次数和最终余量。 |
| 批量导入库存碰到重复 SKU 怎样撤回整批 | [MyBatis-Plus 批量导入与事务](labs/mybatis-plus-batch-stock-import/README.md)，运行 `./mvnw -B -ntp -f labs/mybatis-plus-batch-stock-import/pom.xml clean test` 核对分批执行、提交和整批回滚。 |
| 同一个运单查询怎样按员工权限筛出可访问的仓库 | [MyBatis-Plus 数据权限 + H2](labs/mybatis-plus-warehouse-row-permission/README.md)，运行 `./mvnw -B -ntp -f labs/mybatis-plus-warehouse-row-permission/pom.xml clean test`，核对实际 SQL、权限结果和上下文清理。 |
| 两个运营编辑同一个商品怎样防止旧表单覆盖新修改 | [MyBatis-Plus + Spring Boot 4 乐观锁](labs/mybatis-plus-optimistic-lock/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/mybatis-plus-optimistic-lock/pom.xml clean verify`，核对受影响行数、版本和最终商品内容。 |
| PostgreSQL 多商家共表时怎样让数据库限制读写范围 | [PostgreSQL 行级安全](labs/postgresql-rls-store-orders/README.md)，运行 `python3 -B -u labs/postgresql-rls-store-orders/verify.py` 核对角色、无条件更新和跨商家写入。 |
| 多个商家共用订单表，怎样隔离读写并给订单生成 ID | [MyBatis-Plus + Spring Boot 4 多租户与雪花 ID](labs/mybatis-plus-tenant-id/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/mybatis-plus-tenant-id/pom.xml clean verify`，核对租户范围和自动生成的主键。 |
| 同台机器上的定时对账与手工补跑怎样避免重叠 | [Python flock](labs/python-flock-warehouse-reconcile/README.md)，核对忙退出、正常释放和异常退出后接管。 |
| 多个 Spring 应用副本怎样避免同时跑同一份日报 | [Spring Scheduling + ShedLock + JDBC](labs/shedlock-jdbc/README.md)，运行 `./mvnw -B -f labs/shedlock-jdbc/pom.xml clean test` 核对持锁时跳过和释放后的执行。 |
| 定时任务超过租约时怎样避免一天写两份日报 | [ShedLock 租约过期](labs/shedlock-jdbc-lease-expiry/README.md)，实测接手加锁与旧执行器晚写。 |
| 本机订单截止检查被反复改期时怎样及时移除旧任务 | [JDK 定时线程池](labs/jdk-scheduler-replace-timeout/README.md)，对照取消队列和付款竞争。 |
| 保存仓库的日报计划前怎样核对 cron 方言和时区 | [cron-utils + Java](labs/cron-utils-warehouse-schedule-preview/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/cron-utils-warehouse-schedule-preview/pom.xml clean test`，核对当地运行时间与 UTC。 |
| Go 库存快照未结束时怎样跳过本轮重叠触发 | [gocron + Go](labs/gocron-inventory-snapshot-singleton/README.md)，运行 `go -C labs/gocron-inventory-snapshot-singleton test -count=3 -v`，核对跳过、恢复和库存结果。 |
| Python 对账任务恢复时怎样只补最新一次或逐次追上 | [APScheduler 积压合并](labs/apscheduler-reconciliation-coalescing/README.md)，按教程运行单元测试，核对四个到期时间在两种配置下的实际触发。 |
| 应用重启后怎样补跑错过的门店对账 | [Spring Boot + Quartz JDBC](labs/quartz-jdbc/README.md)，核对原触发器、misfire 和补跑记录。 |
| 仓库对账怎样按北京时间在工作日触发，并跳过临时停业日 | [Quartz CronTrigger + HolidayCalendar](labs/quartz-holiday-calendar/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/quartz-holiday-calendar/pom.xml clean test`，核对触发时间和日期排除。 |
| 定时任务重启后怎样从下一批接着跑 | [Quartz JDBC 作业进度](labs/quartz-jdbc/README.md#重启后继续处理下一批)，运行 `./mvnw -B -f labs/quartz-jdbc/pom.xml -Dtest=QuartzJobCheckpointTest test` 验证游标恢复。 |
| 发货接口退出后怎样让新 Worker 接手已登记的任务 | [JobRunr + H2 后台拣货任务](labs/jobrunr-persistent-shipment-job/README.md)，运行 `./mvnw -B -ntp -f labs/jobrunr-persistent-shipment-job/pom.xml clean test`，核对 Job ID、状态和实际拣货单。 |
| 盘点金额用整数分计算时怎样发现乘法溢出 | [NumPy 整数金额](labs/numpy-inventory-cent-overflow/README.md)，对照乘法 dtype 与求和 dtype。 |
| 发货账单怎样汇总同币种费用再按单据舍入 | [JavaMoney + Moneta](labs/javamoney-shipment-invoice-rounding/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/javamoney-shipment-invoice-rounding/pom.xml clean test`，核对美元、日元和混币拒绝。 |
| 整单优惠怎样分摊到商品行并补齐一分钱尾差 | [Go shopspring/decimal](labs/go-decimal-invoice-discount/README.md)，运行 `go -C labs/go-decimal-invoice-discount test -count=1 -v`，检查分币合计及输入顺序变化后的结果。 |
| 付款回调只改了小数位写法，怎样判断是重投不是改金额 | [JDK BigDecimal 定点校验](labs/jdk-decimal-callback-replay/README.md)，对照重投、冲突及超过分币精度。 |
| 同一商品行分多次退怎样确保总额不差一分钱 | [JDK BigInteger](labs/jdk-biginteger-partial-refund/README.md)，实测按累计数量退款和超量拒绝。 |
| 一笔退款还未确定时怎样给下一笔算金额 | [JDBC + H2 退款未决闸门](labs/h2-refund-pending-line/README.md)，对照两连接申请、延迟成功、失败与重复确认；`--restart` 验正常退出，[`--crash`](labs/h2-refund-pending-line/README.md#crash-recovery) 对比提交后强停与延迟写入。提交时断线见[原号核账与本地补账](docs/scenarios/partial-refund-budget.md#h2-commit-cut)。 |
| 发货 CSV 有 BOM、换列顺序或多行备注时怎样正确导入 | [Apache Commons CSV + Commons IO](labs/commons-csv-shipment-import/README.md)，运行 `./mvnw -B -ntp -f labs/commons-csv-shipment-import/pom.xml clean test`，核对表头、记录边界和金额。 |
| 供应商只提供 HTML 商品目录时怎样导入 | [jsoup + Java](labs/jsoup-supplier-catalog/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/jsoup-supplier-catalog/pom.xml clean test`，核对 SKU、价格及允许保留的说明格式。 |
| 怎样分批导入承运商 XML 清单并拦住截断文件 | [Woodstox + StAX](labs/woodstox-shipment-manifest/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/woodstox-shipment-manifest/pom.xml clean test`，核对批次、包裹数和导入标记。 |
| 不同承运商的 XML 状态码怎样统一并分仓 | [lxml + XSLT](labs/lxml-carrier-xslt-routing/README.md)，对照映射、未知码和歧义。 |
| 下载仓库对账报表中断后怎样按版本续传 | [Go net/http + Range](labs/go-http-range-report-download/README.md)，运行 `go -C labs/go-http-range-report-download test -count=1 -v`，核对原版本续传、版本切换和偏移超限。 |
| 为什么同一发货 CSV 重跑后 gzip 摘要会改变 | [Python gzip 可复核归档](labs/python-reproducible-gzip-export/README.md)，核对压缩头、账单金额和 CRC。 |
| 分块读取同一份清单时怎样对得上文件指纹 | [xxHash 流式指纹](labs/xxhash-shipment-stream/README.md)，对照不同读取块与费用真正变化。 |
| Go 读发货 CSV 后延迟写批次，怎样防止前面的行被覆盖 | [Go CSV 行复用](labs/go-csv-shipment-row-reuse/README.md)，对照直接追加、关闭复用与复制。 |
| 发货 CSV 怎样压缩传输并在接收端核对记录 | [Zstandard + Go](labs/zstd-warehouse-csv-export/README.md)，运行 `go -C labs/zstd-warehouse-csv-export test -count=1 -v`，核对解压、记录数和内容摘要。 |
| 单条库存事件怎样借用共享字典减少传输 | [Zstandard 字典](labs/zstd-stock-event-dictionary/README.md)，对照大小、恢复原文及错版本拒绝。 |
| 导入发货 XLSX 时怎样保留前导零和长运单号 | [openpyxl 文本运单 ID](labs/openpyxl-shipment-text-ids/README.md)，核对类型、原值和错误单元格。 |
| Excel 工作簿的日期起点不同怎样正确导入发货时间 | [openpyxl 日期系统](labs/openpyxl-warehouse-date-epoch/README.md)，核对 1462 天差值以及本地时间转换。 |
| Java 长订单号怎样安全传给 Node.js | [JSON 原文与字符串 ID](labs/node-json-java-order-id/README.md)，核对相邻 ID 不被合并。 |
| 大批发货明细怎样逐行写进 XLSX | [POI 单表行窗口与刷盘](labs/apache-poi-shipment-export/README.md) · [超限分表与同名竞争](docs/scenarios/shipment-header-pagination.md#xlsx-rollover) · [MySQL 百万运单导出与成品核对](docs/scenarios/shipment-header-pagination.md#waybill-snapshot)。 |
| 日结发货汇总怎样按仓库拆成并行步骤 | [Spring Batch Partitioner + H2](labs/spring-batch-warehouse-partitions/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/spring-batch-warehouse-partitions/pom.xml clean test`，核对分仓输出和步骤元数据。 |
| 发货 CSV 导入中途失败时怎样从上次提交处续跑 | [Spring Batch + H2](labs/spring-batch-chunk-restart/README.md)，运行 `./mvnw -B -f labs/spring-batch-chunk-restart/pom.xml clean verify` 核对失败批次回滚与续跑。 |
| 库存接口已写入却返回 503，流程怎样安全重试 | [Temporal + Go Activity](labs/temporal-activity-retry/README.md)，启动本地 Temporal 后运行 `(cd labs/temporal-activity-retry && go run -mod=readonly .)`。 |
| 发货工作流怎样等待审批并只接受当前单号 | [Temporal + Java 审批 Signal](labs/temporal-shipment-approval-signal/README.md)，运行 `./mvnw -B -ntp -f labs/temporal-shipment-approval-signal/pom.xml clean test`，用 Query 核对等待状态。 |
| 修改 Temporal 发货流程时怎样在上线前发现旧历史不兼容 | [Temporal Java 旧历史回放](labs/temporal-shipment-history-replay/README.md)，对照未保护新版、版本分支和新执行。 |
| 仓库报价插件怎样为每次运行分配执行额度 | [Wasmtime + Python](labs/wasmtime-shipment-rule/README.md)，安装实验依赖后运行 `python3 -B labs/wasmtime-shipment-rule/verify.py`，核对超量和后续请求。 |
| 调整同城快送条件时怎样先校验表达式再应用到发货单 | [CEL Java 履约判断](labs/cel-java-shipment-routing/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/cel-java-shipment-routing/pom.xml clean test`，核对规则类型和边界。 |
| 快递和自提共用校验后怎样走各自的履约步骤 | [LiteFlow + Java 履约规则](labs/liteflow-shipment-routing/README.md)，运行 `./mvnw -B -ntp -f labs/liteflow-shipment-routing/pom.xml clean test`，核对 XML 规则和节点轨迹。 |
| 发货看板怎样用短期数据库账号查订单 | [OpenBao + PostgreSQL](labs/openbao-postgres-credentials/README.md)，运行 `python3 -B -u labs/openbao-postgres-credentials/verify.py` 核对 60 秒租约和撤销后的连接。 |
| 多个日结进程怎样选出当前执行者 | [etcd 租约选主](labs/etcd-leader-election/README.md)，实测接手和旧执行者的条件写入拒绝。 |
| 派单 Worker 列表监听断线太久怎样恢复 | [etcd Watch + Go](labs/etcd-watch-compaction/README.md)，运行 `sh labs/etcd-watch-compaction/verify.sh`，核对历史压缩后重读与续接。 |
| 多个 Worker 怎样避免重复执行同一仓库的日结 | [ZooKeeper + Curator 仓库级互斥](labs/curator-warehouse-mutex/README.md)，运行 `./mvnw -B -ntp -f labs/curator-warehouse-mutex/pom.xml clean test` 核对同仓超时、跨仓并行和日结结果。 |
| 后台改门店接单上限后怎样更新本地配置 | [ZooKeeper + Apache Curator](labs/curator-zookeeper-cache/README.md)，运行 `./mvnw -B -f labs/curator-zookeeper-cache/pom.xml clean verify` 核对初始加载、更新和删除。 |
| 接单上限连改几次时 ZooKeeper Watch 怎样取最新值 | [ZooKeeper 一次性 Watch](labs/zookeeper-order-limit-watch/README.md)，核对两次写入跳过逐条通知、重新注册以及最新版本。 |
| 订单与仓库怎样分别在线调整每分钟接单上限 | [Nacos + Java SDK](labs/nacos-order-config/README.md)，运行 `sh labs/nacos-order-config/verify.sh` 核对同名配置的分组隔离与生效。 |
| 不同内部 DNS 域怎样转交给各自的上游 | [CoreDNS 条件转发](labs/coredns-conditional-forwarding/README.md)，准备 CoreDNS 和 dig 后运行 `python3 -B labs/coredns-conditional-forwarding/verify.py` 核对域匹配和响应。 |
| 多个 A 记录 TTL 不同时库存查询何时改用新地址 | [Node.js DNS](labs/node-dns-stock-ttl/README.md)，核对最短 TTL、零 TTL 及临时失败。 |
| 门店查询实例故障后怎样从可用列表摘除 | [Consul + HTTP 服务发现](labs/consul-health-discovery/README.md)，运行 `python3 labs/consul-health-discovery/verify.py --consul /absolute/path/to/consul` 验证健康筛选和恢复。 |
| 发货服务下线时怎样先摘流再让在途请求完成 | [Spring Boot + Actuator 优雅停机](labs/spring-boot-shipment-drain/README.md)，运行 `./mvnw -B -ntp -f labs/spring-boot-shipment-drain/pom.xml clean test` 核对探针、新连接与旧请求。 |
| 库存服务异常时怎样暂停发货入口并保留应用存活 | [Spring Boot Actuator 自定义就绪组](labs/actuator-warehouse-readiness/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/actuator-warehouse-readiness/pom.xml clean test`，核对实际探针 200、503 和恢复。 |
| 怎样检查应用健康和 JVM 指标 | [Actuator 健康探针](#actuator-健康探针) · [应用信息和指标](#应用信息和指标) |
| Go 报价服务怎样同时导出经典和原生延迟直方图 | [Prometheus Go Client](labs/prometheus-go-native-quote-histogram/README.md)，运行 `go -C labs/prometheus-go-native-quote-histogram test -count=1 -v`，核对实际 HTTP 文本和 Protobuf 响应。 |
| 多个实例的 P95 怎样汇总才不会算错 | [HdrHistogram 延迟分布合并](labs/hdrhistogram-replica-percentile/README.md)，对照平均 P95、合并后 P95 与慢请求尾部。 |
| Python 发货服务怎样合并多进程指标又不残留在途数 | [Prometheus Python Client](labs/prometheus-python-multiprocess-workers/README.md)，核对累计数与 Worker 退出。 |
| 已在发送 StatsD 的发货 Worker 怎样按仓区汇总计数 | [Telegraf + StatsD](labs/telegraf-statsd-warehouse-counts/README.md)，准备 CLI 后运行验证脚本，核对两批 UDP 指标在 Influx 行协议里的结果。 |
| 短命仓库对账任务退出后怎样让 Prometheus 还能抓到结果 | [Prometheus Pushgateway](labs/prometheus-pushgateway-warehouse-batch/README.md)，准备官方二进制后运行 `python3 labs/prometheus-pushgateway-warehouse-batch/verify.py /path/to/pushgateway`，核对覆盖与分组清理。 |
| 监控端能抓到指标时，怎样发现应用其实未就绪 | [Prometheus + Blackbox Exporter](labs/prometheus-blackbox-http/README.md)，准备两个官方二进制后运行 `python3 labs/prometheus-blackbox-http/verify.py`，对照抓取、探测与状态码。 |
| Java 集群的共享内存数据怎样在一个节点退出后接管 | [Hazelcast IMap + Java](labs/hazelcast-imap-backup/README.md)，运行 `./mvnw -B -f labs/hazelcast-imap-backup/pom.xml clean verify` 核对同步备份和接管。 |
| Hazelcast 成员改了库存后怎样让客户端近缓存重新读 | [Hazelcast IMap + Java Near Cache](labs/hazelcast-near-cache-invalidation/README.md)，运行 `./mvnw -B -ntp -f labs/hazelcast-near-cache-invalidation/pom.xml clean test` 核对命中、失效和新值。 |
| 两个任务更新库存展示缓存时怎样避免丢失一次更新 | [Memcached CAS](labs/memcached-cas-stock/README.md)，运行 `bash labs/memcached-cas-stock/build-and-verify.sh` 对照普通写入和 CAS 的结果。 |
| Memcached 写入 45 天活动缓存后为什么立即未命中 | [Memcached 30 天 TTL 边界](labs/memcached-coupon-expiry/README.md)，核对相对秒和绝对截止。 |
| 商品列表中多个 SKU 没有缓存时怎样合成一次价格查询 | [Caffeine getAll + JDBC](labs/caffeine-bulk-product-prices/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/caffeine-bulk-product-prices/pom.xml clean test`，核对真实 SQL 次数和每批参数。 |
| 热点商品的履约服务变慢时怎样避免同时等待回源 | [Caffeine + Java HTTP 热点刷新](labs/caffeine-refresh-http/README.md)，运行 `./mvnw -B -ntp -f labs/caffeine-refresh-http/pom.xml test` 核对异步刷新、失败和硬过期。 |
| 商品快照大小不一时怎样按总字节预算淘汰 | [Caffeine 商品缓存权重](labs/caffeine-weighted-product-cache/README.md)，运行 `./mvnw -B -ntp -f labs/caffeine-weighted-product-cache/pom.xml clean test`，核对替换重计权和 SIZE 移除。 |
| 商品改价后怎样更新多实例缓存 | [Spring Cache + Caffeine](labs/spring-cache-caffeine/README.md) · [Redis 广播失效与并发读价](labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并) |
| 多个应用实例怎样共享登录与订单草稿 | [Spring Session + Redis](labs/spring-session-redis/README.md)，准备 JDK 17、Python 和 Docker，运行 `python3 labs/spring-session-redis/verify.py` 核对跨实例写入与退出。 |
| 热点商品同时回源时怎样合并同进程查询 | [Go singleflight + HTTP 价格服务](labs/go-singleflight-price/README.md)，准备 Go 1.24 后运行 `(cd labs/go-singleflight-price && go test -mod=readonly -race -v ./...)`。 |
| 排行榜第 K 名同分时怎样避免 ID 排序误判 | [Valkey 有序集合并列](labs/valkey-warehouse-leaderboard-ties/README.md)，对照默认字典序、严格 K 名和包含并列。 |
| 商品价格怎样本地命中并跟踪改价 | [Valkey + Lettuce 客户端缓存](labs/valkey-client-cache/README.md)，核对 RESP3 失效前后的服务端 GET 次数。 |
| Java 商品索引更新后何时能搜到新的库存数 | [Apache Lucene + Java](labs/lucene-nrt-stock/README.md)，用 JDK 17+ 运行 `./mvnw -B -ntp -f labs/lucene-nrt-stock/pom.xml clean verify` 核对刷新与提交。 |
| SQLite 已有商品表怎样加全文搜索并跟随改名或删除 | [SQLite FTS5 + Python](labs/sqlite-fts5-product-index/README.md)，运行 `python3 -B labs/sqlite-fts5-product-index/verify.py`，核对历史回填、事务回滚和索引同步。 |
| 本机发货列表怎样在数据库事务提交后更新 | [PGlite + Live Query](labs/pglite-live-shipment-list/README.md)，用 Node.js 安装锁定依赖并执行 `npm run verify`，核对回滚、提交和仓库条件。 |
| 本地商品搜索怎样调标题和描述的权重并生成高亮 | [Tantivy + Python](labs/tantivy-product-relevance/README.md)，按教程运行验证，核对同一词查询的排序与片段。 |
| 商品别名怎样一起搜，又不带出其他类目 | [充电宝、移动电源与保护套](docs/scenarios/product-title-search.md#category-aliases) · [商品与包装别名组合](docs/scenarios/product-title-search.md#product-package-aliases) · [USB C 与 Type C 同义短语](labs/lucene-query-synonyms/README.md) |
| 商品索引换 Mapping 后怎样让 ES 搜索和写入使用同一个入口 | [Elasticsearch 读写别名](labs/elasticsearch-index-alias/README.md)，准备官方发行包后执行脚本，核对重建、切换后的写入以及旧索引。 |
| 商品批量同步到 ES 后，怎样只补写失败的 SKU | [Elasticsearch + Python](labs/elasticsearch-bulk-retry/README.md)，运行 `python3 labs/elasticsearch-bulk-retry/verify.py /path/to/elasticsearch-9.5.7` 核对部分失败、修正补写和搜索结果。 |
| 商品搜索怎样筛出有库存的结果并按价格排序 | [Meilisearch 商品搜索实验](labs/meilisearch-storefront/README.md)，运行 `python3 labs/meilisearch-storefront/verify.py` 核对异步写入、过滤和价格顺序。 |
| 对账导出翻页时怎样避免被新的订单变更打乱 | [OpenSearch + Python PIT 分页](labs/opensearch-pit-pagination/README.md)，运行 `sh labs/opensearch-pit-pagination/run.sh /path/to/opensearch-3.10.0`，对照快照和最新查询。 |
| 多个入口共用报价账号，怎样避免一家店耗尽其他门店的额度 | [报价请求限流](docs/scenarios/quote-request-quota.md)，比较入口隔离、进程内令牌桶与共享额度。另见[门店次数丢失后拦截超发](docs/scenarios/quote-request-quota.md#counter-integrity)。 |
| 持锁实例暂停到租约过期后怎样防止迟到扣库存 | [Redisson + Valkey + JDBC 库存写入保护](labs/redisson-fenced-inventory/README.md)，运行 `python3 -B -u labs/redisson-fenced-inventory/verify.py` 核对新旧令牌的数据库更新行数。 |
| 两次发货请求读到同一库存版本时怎样避免覆盖 | [Dapr + HTTP ETag 库存状态](labs/dapr-state-etag/README.md)，准备 `daprd` 后运行 `python3 -B -u labs/dapr-state-etag/verify.py --binary /path/to/daprd`，核对 409 和重新读取。 |
| 一个门店频繁查价时怎样保护其他门店的额度 | [Bucket4j + Java HTTP](labs/bucket4j-http-quota/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/bucket4j-http-quota/pom.xml clean verify`，核对令牌补发、429 和等待时间。 |
| 调低报价额度时怎样避免新令牌瞬间发满 | [Bucket4j 配额热更新](labs/bucket4j-quota-replacement/README.md)，实测重置为满桶、绝对继承和按比例继承。 |
| 发货落库遇暂时异常时，怎样先回滚再开新事务重试 | [Spring Framework @Retryable + JDBC 事务](labs/spring-transactional-shipment-retry/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/spring-transactional-shipment-retry/pom.xml clean test`，核对真实回滚和最后的记录。 |
| Spring 方法抛受检异常，为什么发货单仍然入库 | [Spring JDBC 受检异常回滚](labs/spring-jdbc-checked-rollback/README.md)，对照代理规则和独立连接看到的两张表。 |
| 下游报价变慢时怎样控制同时调用的数量 | [Spring Framework 并发限制](labs/spring-concurrency-limit/README.md)，运行 `./mvnw -B -ntp -f labs/spring-concurrency-limit/pom.xml clean test`，核对拒绝前后的真实 HTTP 请求数。 |
| HTTP 200 到了但面单没收全，怎样给响应体设业务截止 | [JDK HttpClient 面单下载](labs/jdk-http-label-body-budget/README.md)，分别验收头部、体和运单绑定。 |
| Go 库存探针怎样避免每次新建 TCP 连接 | [Go HTTP 连接复用](labs/go-http-inventory-connection-reuse/README.md)，先核对响应体是否完整消费。 |
| 库存接口响应很慢时怎样实测 Java 请求超时 | [Toxiproxy + Java HttpClient](labs/toxiproxy-http-timeout/README.md)，准备 JDK 17 和 Toxiproxy 2.13.0 后运行 `java labs/toxiproxy-http-timeout/HttpTimeoutDemo.java /path/to/toxiproxy-server`。 |
| 承运商接口暂时失败时，怎样验证申请运单的重试 | [WireMock + Java HttpClient](labs/wiremock-shipment-retry/README.md)，准备 JDK 17 后运行 `./mvnw -B -ntp -f labs/wiremock-shipment-retry/pom.xml clean verify`，核对 HTTP 状态、调用次数和幂等键。 |
| 库存查询被限流怎样遵守 Retry-After 和总体预算 | [JDK HttpClient 等待决策](labs/jdk-http-retry-after-budget/README.md)，核对秒数、日期、预算不足及源站次数。 |
| 承运商测试接口怎样用一个模板响应不同运单 | [WireMock + Java 响应模板](labs/wiremock-shipment-response-template/README.md)，运行 `./mvnw -B -ntp -f labs/wiremock-shipment-response-template/pom.xml clean test`，核对不同请求和日志。 |
| 异步生成面单时怎样在测试里识别就绪和明确拒绝 | [Awaitility + JUnit 面单状态](labs/awaitility-shipment-eventually/README.md)，运行 `./mvnw -B -ntp -f labs/awaitility-shipment-eventually/pom.xml clean test`，核对有界轮询与提前失败。 |
| Go 承运商询价取消后怎样归还限流预约 | [Go x/time/rate](labs/go-rate-carrier-reservations/README.md)，运行 `go -C labs/go-rate-carrier-reservations test -count=1 -v`，核对超期归还和后续等待。 |
| 承运商报价怎样区分整笔超时和单次超时 | [Failsafe Timeout + RetryPolicy](labs/failsafe-carrier-time-budget/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/failsafe-carrier-time-budget/pom.xml clean test`，核对超时中断、尝试次数及报价结果。 |
| 商品页查不到库存，怎样防止误报售罄和持续重试 | [按故障选方案](docs/scenarios/inventory-read-availability.md)，比较应用内隔离、等待预算与主备切换。[运行 Java 示例](labs/resilience4j-inventory/README.md)。 |
| 库存接口全返回 200，为什么仍会熔断 | [Resilience4j 慢成功](labs/resilience4j-slow-success-breaker/README.md)，实测慢调用率与失败率分开，以及快探测恢复。 |
| 结算页已超时，排队的运费查询怎样避免继续发出 | [多家承运商询价](docs/scenarios/carrier-quote-deadline.md)，比较信号量、专用线程池、连接等待和重试预算。 |
| 一家承运商报价变慢时怎样让其他承运商继续响应 | [Resilience4j + HTTP 承运商隔离](labs/resilience4j-shipping-bulkheads/README.md)，运行 `./mvnw -B -ntp -f labs/resilience4j-shipping-bulkheads/pom.xml clean test`，核对独立许可证和后端请求数。 |
| 发货接口怎样让普通流量加权分流、指定验收请求走灰度版 | [Envoy 加权灰度](labs/envoy-shipment-canary/README.md)，运行 `python3 -B -u labs/envoy-shipment-canary/verify.py` 核对分流、头部和实际上游。 |
| 共用出口 IP 的商户怎样各自使用报价额度 | [HAProxy + HTTP 商户限流](labs/haproxy-merchant-rate/README.md)，准备 HAProxy 后运行 `python3 -B -u labs/haproxy-merchant-rate/verify.py --binary /path/to/haproxy`，核对 401、429 和额度恢复。 |
| 主服务异常时怎样只让已同步的库存副本接管 | [HAProxy 健康检查与备节点](labs/haproxy-stock-read-failover/README.md)，核对拒绝旧版本、接管和恢复。 |
| 库存查询是排队过期，还是到了后端没回复 | [HAProxy 两阶段超时](labs/haproxy-inventory-queue-budget/README.md)，用源站计数对照 503、504 和恢复。 |
| 代理遇到 503 时怎样不自动重放已经可能执行的 POST | [HAProxy HTTP 重试按路径约束](labs/haproxy-http-retry-method/README.md)，实测写次数、响应不确定性和 GET 保留重试。 |
| 发货与退货怎样共用一个入口并转发到不同后端 | [Traefik + HTTP 路径分流](labs/traefik-shipment-route/README.md)，准备 Traefik 后运行 `python3 labs/traefik-shipment-route/verify.py /path/to/traefik`，核对真实后端与近似路径 404。 |
| 怎样让带标记的商品查询走灰度版本 | [Spring Cloud Gateway Header 路由实验](labs/spring-cloud-gateway/README.md)，运行 `./mvnw -B -f labs/spring-cloud-gateway/pom.xml verify` 核对实际转发。 |
| 订单状态怎样通过代理逐条到达客户端 | [NGINX + SSE 流式响应实验](labs/nginx-sse/README.md)，运行 `python3 labs/nginx-sse/verify.py` 核对首条事件在流结束前到达。 |
| WebSocket 后端准备下线时怎样保留旧连接 | [NGINX + Netty WebSocket](labs/nginx-netty-websocket/README.md)，构建 Netty 示例并准备 NGINX 和 Python websockets，运行 `python3 labs/nginx-netty-websocket/verify.py --nginx /path/to/nginx`。 |
| HTTP/2 服务下线怎样保住仍在传输的库存响应 | [Node.js GOAWAY](labs/node-http2-warehouse-goaway/README.md)，新流切换，旧流读完。 |
| 热门商品冷缓存怎样减少重复回源 | [NGINX 缓存锁](labs/nginx-product-cache-lock/README.md)，对照八个并发请求的源站计数。 |
| 上游 503 时怎样继续展示商品介绍，但不返回旧库存 | [NGINX 按路由使用旧缓存](labs/nginx-catalog-stale-stock/README.md)，核对错误、旧内容和恢复。 |
| 商品介绍遇持续 503 时怎样限制返回旧版的时间 | [NGINX 缓存宽限](labs/nginx-catalog-stale-deadline/README.md)，对照持续 503 与连接中断的缓存表现。 |
| 首选库存实例不就绪时怎样自动切到备用 | [Caddy + HTTP 就绪探针](labs/caddy-active-health/README.md)，准备 Python 3.10+ 和 Caddy 2.11.9 后运行 `python3 -B labs/caddy-active-health/verify.py --caddy /path/to/caddy`。 |
| 离线证书验证通过但网关握手失败，怎样判定缺了中间证书 | [OpenSSL 中间证书](labs/openssl-label-gateway-chain/README.md)，离线验证和真实握手分开。 |
| HTTPS 发货入口怎样区分证书选错、信任失败和将过期 | [OpenSSL SNI 与证书核对](labs/openssl-sni-hostname-expiry/README.md)，实跑本机双证书握手。 |
| 本地 HTTP API 怎样通过 HTTPS 入口转发 | [Caddy + Python HTTP API](labs/caddy-tls-proxy/README.md)，运行 `python3 labs/caddy-tls-proxy/verify.py --caddy /absolute/path/to/caddy` 核对证书、转发和路径匹配。 |
| 怎样让门店把对账 CSV 直接上传到对象存储 | [SeaweedFS + AWS SDK 预签名 URL](labs/seaweedfs-s3-presign/README.md)，运行 `(cd labs/seaweedfs-s3-presign && WEED_BINARY=/absolute/path/to/weed go test -count=1 -v ./...)`。 |
| 相同导出路径的月结快照为何险些丢失 | [Restic 快照分组](labs/restic-shipment-retention-groups/README.md)，预览规则并恢复最新月结。 |
| 同名对账 CSV 被重算覆盖后怎样取回原来的报表 | [Restic 历史快照恢复](labs/restic-shipment-report-restore/README.md)，准备官方二进制后运行验证脚本，核对旧版、最新版和仓库完整性。 |
| 对账程序怎样从含文本层的 PDF 运费发票提取金额 | [Apache PDFBox + Java](labs/pdfbox-freight-invoice/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/pdfbox-freight-invoice/pom.xml clean test`，核对字段及重复金额。 |
| 仓库后台怎样在一次请求上传仓区和 CSV 并限制文件大小 | [Eclipse Jetty + Servlet](labs/jetty-shipment-multipart/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/jetty-shipment-multipart/pom.xml clean test`，核对容器拒绝超限文件和后续上传。 |
| 对账服务滚动发布时怎样排空在途请求 | [Eclipse Jetty 排空](labs/jetty-reconcile-graceful-drain/README.md)，核对新请求 503、旧请求 200 和完成计数。 |
| 发货凭证怎样按实际内容校验上传格式 | [Apache Tika + Java 文件类型识别](labs/tika-upload-content-type/README.md)，运行 `./mvnw -B -ntp -f labs/tika-upload-content-type/pom.xml clean test`，核对类型、后缀和探测后的流。 |
| 大型发货对账文件怎样分段上传、完成或取消 | [SeaweedFS + AWS SDK S3 分段上传](labs/seaweedfs-s3-multipart/README.md)，准备 `weed` 后运行 Go 集成测试，核对拼接摘要、对象可见性与取消结果。 |
| 两个 Node.js 回调重叠时怎样避免日志串请求号 | [AsyncLocalStorage](labs/node-async-context-carrier/README.md)，用真实 HTTP 交错对照作用域与共享变量。 |
| Go 报价服务怎样减少大量重复的承运商超时日志 | [Zap JSON 采样](labs/zap-carrier-log-sampling/README.md)，运行 `go -C labs/zap-carrier-log-sampling test -count=3 -v`，核对采样数、级别和结构化字段。 |
| 应用日志下游变慢时，哪些日志会先被 Logback 丢弃 | [Logback AsyncAppender](labs/logback-async-overload/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/logback-async-overload/pom.xml clean test`，核对 INFO、WARN 和恢复后的写入顺序。 |
| 发货检查交给线程池后怎样把请求号写进日志 | [Micrometer Context Propagation + Logback](labs/micrometer-mdc-executor/README.md)，运行 `./mvnw -B -ntp -f labs/micrometer-mdc-executor/pom.xml clean test` 核对日志字段和异常后恢复。 |
| 多个发货 Worker 怎样共同写入和轮转同一份日志 | [Python 日志队列](labs/python-logging-worker-rotation/README.md)，核对归档、正常停机与请求号。 |
| 仓库批量导入怎样不耗尽文件句柄 | [Linux 进程描述符上限](labs/linux-fd-warehouse-batch-budget/README.md)，对照全开失败和按批回收。 |
| 仓库导出失败时怎样区分读数据和发布文件失败 | [JDK Flight Recorder 自定义事件](labs/jfr-shipment-export-phases/README.md)，核对阶段、结果和真正写出的文件。 |
| Java 发货确认变慢时怎样找出正在等待的锁 | [JDK Flight Recorder 锁竞争](labs/jfr-shipment-lock/README.md)，用 JDK 21 运行示例并打印 `jdk.JavaMonitorEnter`，核对线程、调用栈和等待时长。 |
| 两个 Java 接口卡住时怎样识别 ReentrantLock 死锁 | [JDK ThreadMXBean 锁等待环](labs/jdk-order-stock-lock-cycle/README.md)，对照 monitor-only 和完整检测。 |
| 订单导出队列满了怎样明确返回未受理 | [JDK 有界订单导出线程池](labs/jdk-bounded-order-export/README.md)，核对调用线程执行、显式拒绝与关闭后的 Future。 |
| 一个查价调用先超时时怎样不取消大家共享的结果 | [JDK CompletableFuture 调用方超时](labs/jdk-shared-quote-deadline/README.md)，核对共享失败和副本隔离。 |
| Java 21 虚拟线程怎样核对持锁阻塞占用载体线程 | [JFR 虚拟线程固定诊断](labs/jfr-virtual-shipment-pinning/README.md)，用实际事件与调用栈定位。 |
| 订单报错后怎样集中检索完整 Java 堆栈 | [Fluent Bit + Loki](labs/fluent-bit-java-multiline/README.md#搭配-loki-集中检索完整堆栈)，从文件采集到按服务查异常，也可以[单独验证多行合并](labs/fluent-bit-java-multiline/README.md#验证方法)。 |
| 发货日志怎样筛选字段并区分坏记录 | [Vector + HTTP 日志接收端](labs/vector-log-routing/README.md)，运行 `python3 labs/vector-log-routing/verify.py --vector /absolute/path/to/vector` 核对转发内容与拒绝原因。 |
| 发货日志怎样用 Alloy 采集并带上稳定标签 | [Grafana Alloy + Loki 写入](labs/grafana-alloy-shipment-logs/README.md)，准备 Alloy 后运行 Go 集成测试，解码真实写入请求并核对正文。 |
| Java 发货线程池怎样保留每笔请求的 Trace | [OpenTelemetry 执行器 Context](labs/otel-executor-shipment-context/README.md)，对照普通提交、父级继承和异常后复用。 |
| 一批发货来自多条调用链时怎样关联各个来源 | [OpenTelemetry Java Span Links](labs/otel-shipment-batch-span-links/README.md)，用 JDK 17 运行 `./mvnw -B -ntp -f labs/otel-shipment-batch-span-links/pom.xml clean test`，核对新 trace、父级和 Link。 |
| 订单服务和库存服务怎样接出同一条调用链 | [OpenTelemetry Java + JDK HTTP](labs/otel-java-http-propagation/README.md)，运行 `./mvnw -B -f labs/otel-java-http-propagation/pom.xml clean verify` 核对 `traceparent` 与 span 父子关系。 |
| 怎样保留失败发货的整条链路并减少健康轨迹量 | [OpenTelemetry Collector 尾采样](labs/otel-tail-sampling-errors/README.md)，把 Collector Contrib 加入 `PATH`，运行 `python3 labs/otel-tail-sampling-errors/verify.py` 核对错误链路。 |
| Collector 怎样把每次发货增量转换为累计计数 | [OpenTelemetry Collector 增量转累计](labs/otel-delta-to-cumulative/README.md)，准备 Collector Contrib 后运行验证脚本，核对真实 OTLP 点的值、时间区间和仓库。 |
| 下单变慢时怎样查入口和库存调用各花多久 | [OpenTelemetry Collector + Grafana Tempo](labs/otel-collector-tempo/README.md)，按一个 Trace ID 核对两段 span 的父子关系和耗时。 |

这些 Java 实验都需要 Java 17+，在仓库根目录运行自带的 Maven Wrapper。RocketMQ 事务消息的端到端演示还需要 Docker Compose，Spring Modulith 的测试使用内嵌 H2。Prometheus 固定样本可用 Docker 和 Shell 运行 `sh labs/prometheus-rules/verify.sh`。回环抓取使用本机 Prometheus、promtool 和 Python 3.11+，可全程免 Docker。

在 Python 虚拟环境安装 `labs/clickhouse-payment-rollup/requirements.txt` 中的依赖，然后运行 `python labs/clickhouse-payment-rollup/verify.py`，对账 ClickHouse 原始明细和增量报表。

使用 Go 1.24+ 和 NATS Server 2.15.3 做 Core NATS 请求应答实验。先运行 `nats-server -a 127.0.0.1 -p 14222`，再在仓库根目录运行 `(cd labs/nats-core-request-reply && go run -mod=readonly . -url nats://127.0.0.1:14222)`。

使用 Go 1.24+ 和 C 编译器，在仓库根目录运行 `(cd labs/nats-jetstream-sqlite && CGO_ENABLED=1 go run .)`，验证同事件号重投时积分只入账一次。生产者可能换号时见[按订单核查](labs/nats-jetstream-sqlite/README.md#order-reward)。

使用 Go 1.24+ 运行 `(cd labs/etcd-leader-election && go run .)`，验证 etcd 租约过期后的任务接手和写入保护。

将 Prometheus 3.16.0 和 Alertmanager 0.35.0 加入 `PATH` 后，在仓库根目录运行 `python3 labs/alertmanager-webhook/verify.py`，验证真实抓取到 Webhook 的告警链路。

gRPC 健康检查需要 JDK 17+、Python 3 和 grpc_health_probe 0.4.63。先运行 `./mvnw -B -ntp -f labs/grpc-health-probe/pom.xml clean package`，再运行 `python3 -B labs/grpc-health-probe/verify.py --probe /path/to/grpc_health_probe`。

发货耗时实验需要 JDK 17+、Python 3 和 Prometheus 3.16.0。先运行 `./mvnw -B -ntp -f labs/micrometer-actuator-timer/pom.xml clean package`，再运行 `python3 labs/micrometer-actuator-timer/verify.py /path/to/prometheus`。

Helm 参数校验实验需要 Helm 4.3.2 和 Shell。在仓库根目录运行 `sh labs/helm-values-schema/verify.sh`，无需 Kubernetes 集群。

将 Kustomize 5.8.1 和 kubeconform 0.8.0 加入 `PATH` 后，运行 `sh labs/kustomize-overlays/verify.sh`，验证预发和生产渲染，以及错误副本字段拦截。

在仓库根目录运行 `./mvnw -B -f labs/flyway/pom.xml -Dtest=OrderStartupMigrationTest test` 可实测 Spring Boot 启动迁移，使用内嵌 H2。

运行 `./mvnw -B -f labs/quartz-jdbc/pom.xml clean verify` 可验证 Quartz 用同一个 H2 文件库跨重启补跑，无需 Docker。

运行 `./mvnw -B -f labs/spring-cache-caffeine/pom.xml test` 可联调商品缓存与数据库事务，使用内嵌 H2。用本地 Redis 验证双实例时，执行 `./mvnw -B -f labs/spring-cache-caffeine/pom.xml -Dtest=RedisPriceCacheIT -Dlab.redis.port=16379 test`。

运行 `VALKEY_SERVER=/absolute/path/to/valkey-server ./mvnw -B -f labs/valkey-client-cache/pom.xml verify`，验证 Valkey 与 Lettuce 的缓存命中、改价失效和重新加载。

在仓库根目录运行 `sh labs/fluent-bit-java-multiline/verify.sh` 可验证多行采集，需要 Docker、Shell 和 `jq`。运行 `sh labs/fluent-bit-java-multiline/verify-loki.sh` 可联调 Loki 写入与查询，另需 Docker Compose 和 `curl`。

将 `otelcol` 和 `tempo` 加入 `PATH` 后，在仓库根目录运行 `python3 labs/otel-collector-tempo/verify.py` 验证 OTLP 转发和 Trace ID 查询。

</details>

## RocketMQ 事务消息实验

根项目用原生 RocketMQ 客户端模拟跨服务的订单事件投递，生产者和消费者都在同一个示例应用里，方便查看日志。生产者先发送半消息，再执行本地事务，将订单和事务结果写入 H2。Broker 收到提交结果后才投递消息，遇到未知状态时向生产者回查。消费者用消息 ID 在 `consumed_event` 表中去重。

事务消息协调本地事务与消息发布的最终一致性。下游消费有自己的事务边界，需要支持重试和幂等处理。

### Run locally

从仓库根目录启动 NameServer 和 Broker。Compose 的 `topic-init` 会创建事务主题 `order-transaction-topic`。

```bash
docker compose up -d
docker compose ps -a
```

确认 `broker` 为 `healthy`，`topic-init` 以状态码 0 退出，再启动应用。

```bash
./mvnw spring-boot:run
```

应用默认监听 `http://localhost:8088`。在另一个终端分别发送下面的请求，记录响应中的 `orderId`。

#### 1. 提交订单

```bash
curl -sS http://localhost:8088/api/orders \
  -H 'Content-Type: application/json' \
  -d '{"productName":"Mechanical Keyboard","amount":399.00,"outcome":"COMMIT"}'
```

查询订单返回 200，应用日志会记录这笔订单的消费结果。

#### 2. 模拟回滚

```bash
curl -sS http://localhost:8088/api/orders \
  -H 'Content-Type: application/json' \
  -d '{"productName":"Rollback Demo","amount":1.00,"outcome":"ROLLBACK"}'
```

查询订单返回 404，Broker 不向消费者投递这条消息。

#### 3. 触发事务回查

```bash
curl -sS http://localhost:8088/api/orders \
  -H 'Content-Type: application/json' \
  -d '{"productName":"Checkback Demo","amount":9.90,"outcome":"UNKNOWN"}'
```

本地事务已提交，监听器故意返回 RocketMQ 客户端的 `UNKNOW` 状态。Broker 回查时，生产者从 `local_transaction` 读取结果并确认提交，随后可以在应用日志中看到消费记录。

用响应中的订单 ID 查询本地状态。Broker 日志可辅助排查主题和投递问题。

```bash
ORDER_ID=replace-with-returned-order-id
curl -sS -i "http://localhost:8088/api/orders/$ORDER_ID"
docker compose logs -f broker
```

### 测试与打包

从仓库根目录运行测试并打包 JAR。根 POM 对应 RocketMQ 实验，测试本身不需要运行 Broker。

```bash
./mvnw clean verify
```

需要构建本地镜像时，在打包成功后执行下面的命令。镜像构建和检查详见 [Dockerfile 与 Compose](docs/components/docker-build.md)。

```bash
docker build -t rocketmq-transaction-lab:local .
```

### Actuator 健康探针

示例已引入 `spring-boot-starter-actuator` 并启用两个探针。按上面的步骤启动应用后，在另一终端请求默认端口 `8088`。

```sh
curl -i http://localhost:8088/actuator/health/liveness
curl -i http://localhost:8088/actuator/health/readiness
```

应用正常就绪后，两个请求均返回 HTTP 200 和 `{"status":"UP"}`。需要把必需的库存服务纳入就绪检查时，运行 [Actuator 仓库依赖实测](labs/actuator-warehouse-readiness/README.md)。[依赖与 Kubernetes 接入](docs/components/release-tools.md#搭配-kubernetes-使用-http-探针)。

#### 应用信息和指标

示例还开放 `info`、`metrics` 和 `prometheus`。分别查看应用名、单项 JVM 指标和 Prometheus 抓取格式的指标。

```sh
curl -i http://localhost:8088/actuator/info
curl -i http://localhost:8088/actuator/metrics/jvm.memory.used
curl -i http://localhost:8088/actuator/prometheus
```

运行 `./mvnw -B -Dtest=ActuatorEndpointsTest test` 可在不连接 Broker 的情况下验证上述端点和两个健康探针。[对接 Prometheus](docs/components/release-tools.md#搭配-prometheus-采集应用指标)。

### 配置

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `SERVER_PORT` | `8088` | HTTP 服务端口 |
| `ROCKETMQ_NAME_SERVER` | `127.0.0.1:9876` | NameServer 地址 |
| `ROCKETMQ_TOPIC` | `order-transaction-topic` | 事务主题 |
| `ROCKETMQ_PRODUCER_GROUP` | `order-transaction-producer` | 事务生产者组 |
| `ROCKETMQ_CONSUMER_GROUP` | `order-created-consumer` | 订单事件消费组 |
| `ROCKETMQ_ENABLED` | `true` | 是否启用 RocketMQ 客户端配置 |

接入实际业务时，使用持久数据库并保留可供回查的事务结果，监控长期未决事务，为重复发布的业务事件选择稳定的幂等键。

## Spring Modulith 订单积分实验

订单和积分是同一个应用内的两个模块。支付事务登记 `OrderPaid` 事件，提交后积分模块在独立事务中入账。集成测试验证失败后可重投原记录，同一订单和奖励类型只入账一次，以及按完成时间清理过期的已完成投递记录，保留待重投和近期完成的记录。

从仓库根目录使用独立 POM 运行实验。复现步骤和清理 API 见[实验文档](labs/spring-modulith/README.md)。

```bash
./mvnw -f labs/spring-modulith/pom.xml clean verify
```

## 许可证

[Apache License 2.0](LICENSE)

各示例的验证环境、结果和覆盖范围见[实测记录](docs/maintenance-log.md)。

