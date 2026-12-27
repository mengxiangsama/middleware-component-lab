# 可观测性工具

## JDK Flight Recorder

当 Java 接口偶发等待同一个 `synchronized` 锁时，可录制 `jdk.JavaMonitorEnter`，按对象类和线程查看争用位置。运行 [JFR 发货锁竞争](../../labs/jfr-shipment-lock/README.md)，在 JVM 中实际制造一次竞争，并用 Java 和 `jfr print` 核对等锁线程、上一持有线程和调用栈。[JDK Recording API](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.jfr/jdk/jfr/Recording.html)

如果需要定位失败发生在哪个业务阶段，而不是哪个 JVM 锁，可为读取和发布各写一条轻量自定义事件，并以诊断 ID 关联。运行 [JFR 发货导出阶段](../../labs/jfr-shipment-export-phases/README.md)，核对有效输出、失败阶段及关闭录制后的相同业务结果。

JDK 21 虚拟线程持 monitor 阻塞时，可用 JFR 的 `jdk.VirtualThreadPinned` 对照事件线程与应用栈；JDK 24 的 monitor 行为有变化。运行 [发货虚拟线程诊断](../../labs/jfr-virtual-shipment-pinning/README.md)验证版本边界内的差异。

## JDK ThreadMXBean

运行 [订单与库存锁等待环](../../labs/jdk-order-stock-lock-cycle/README.md)，查看平台线程 ReentrantLock 等待的相互归属，以及一致拿锁顺序怎样让两边都完成。

## Linux RLIMIT_NOFILE

文件、网络连接与管道会占用同一个进程的描述符额度。[仓库分片句柄预算](../../labs/linux-fd-warehouse-batch-budget/README.md)对照实际 EMFILE 和有界批量读取。

## Grafana

- **常用功能**。查询数据源、临时排查和保存仪表盘。Explore 适合交互式查询，Dashboard 用于重复查看同一组面板。 [数据源](https://grafana.com/docs/grafana/latest/datasources/) · [Explore](https://grafana.com/docs/grafana/latest/visualizations/explore/)
- **最小接入**。在 Connections 添加 Prometheus 数据源，填写 Grafana 服务端可访问的 URL 和所需认证，保存并测试连接。在 Explore 选择该数据源，查询 `up` 并缩小时间范围。新建 Dashboard，添加使用同一数据源和查询的 Time series 面板，再保存仪表盘。 [第一个仪表盘](https://grafana.com/docs/grafana/latest/fundamentals/getting-started/first-dashboards/)
- **验证**。保留 Prometheus 的抓取配置，停止一个测试目标。确认 Explore 和面板在同一时间段都显示该目标的 `up` 从 1 变为 0。连接测试成功但图表为空时，用固定时间范围验证原始查询，再检查面板数据源、变量和查询条件。

## JDK AtomicLong

单进程里按时间上报区间增量，可以用原子取走替代先读后清零。运行 [JDK 发货增量计数实验](../../labs/jdk-atomic-warehouse-counts/README.md)，核对落在清零附近的更新和总量。

## VictoriaMetrics

VictoriaMetrics 汇集多个实例的指标样本，可接在 Prometheus 的 `remote_write` 后面。看板用 MetricsQL 先对各实例的 Counter 算出窗口增量，再按环境或仓库聚合。运行 [多实例发货量实验](../../labs/victoriametrics-shipment-counter/README.md)，对照一个实例重启前后的原始样本与统计结果。[单节点读写接口](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/)

## Telegraf

使用 StatsD 的发货应用可以把计数交给 Telegraf，在采集时保留仓区标签并按标签累计。运行 [Telegraf + StatsD](../../labs/telegraf-statsd-warehouse-counts/README.md)，用两批实际 UDP 指标核对 Influx 行协议中的输出。 [StatsD 输入](https://docs.influxdata.com/telegraf/v1/input-plugins/statsd/)

## Prometheus Python Client

多进程应用可通过 mmap 共享指标样本，为退出的 Worker 清除 livesum Gauge，同时保留 Counter。运行 [发货 Worker 多进程抓取](../../labs/prometheus-python-multiprocess-workers/README.md)，对照退出钩子前后以及新目录没有样本时的结果。 [发货进程中断与未分类请求](../scenarios/shipment-success-ratio.md#worker-exit)。

## Prometheus Pushgateway

短命的仓库对账任务可把本次结果推给长期运行的 Pushgateway，再由 Prometheus 抓取它的 `/metrics`。用稳定的 job 和 warehouse 作为分组，下一次完整结果用 HTTP `PUT` 覆盖该组。运行 [Pushgateway 仓库对账任务](../../labs/prometheus-pushgateway-warehouse-batch/README.md)，检查覆盖时省略的指标被移除、删除一个仓分组保持另一个仓的数据。[Pushgateway API](https://github.com/prometheus/pushgateway/tree/v1.11.4#api)

[发货对账仍是 0 单，怎么确认结果有效](../scenarios/shipment-reconciliation-freshness.md)用实际成功时间和独立仓库名单核对。见[Pushgateway 与 Prometheus 联调](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness)，覆盖旧结果重推、缺报及空库重启。

需要发现早班漏报时，在[发货对账班次监控](../scenarios/shipment-reconciliation-freshness.md#shift-monitor)中独立抓取 MySQL 回执。[三组件联调](../../labs/prometheus-pushgateway-warehouse-batch/README.md#shift-monitor)区分最新为零、排班不符、班次缺报和账本不可读。早班重推可能改写网关值，按[最近到期班次](../scenarios/shipment-reconciliation-freshness.md#latest-due)查已提交的差异数。改班后还要[逐仓核对生效版本](../scenarios/shipment-reconciliation-freshness.md#schedule-handover)，以免旧零掩盖新版缺报。

## Prometheus 订单覆盖

[东西两个集群同名订单实例互相掩盖](../scenarios/order-service-monitoring.md#roster-cluster)时，按集群对照名单，再核查[换址时的两个抓取地址](../../labs/prometheus-rules/README.md#roster-cluster)。

[订单名单等量错人或回退](../scenarios/order-service-monitoring.md#roster-authority)：用独立批准版本和两侧精确成员来核对覆盖。

[同一批准实例换址后告警提前消失](../scenarios/order-service-monitoring.md#approved-handover)时，先保留地址标签，再用[唯一目标的抓取凭据](../../labs/prometheus-rules/README.md#approved-handover)复核告警与工单。

## Blackbox Exporter

Blackbox Exporter 从监控节点访问目标并暴露探测指标。Prometheus 将要探测的 URL 作为 `target` 传给 Exporter 的 `/probe`。用 `up` 判断指标抓取，用 `probe_success` 与 `probe_http_status_code` 判断 HTTP 端点的表现。[多目标 Exporter](https://prometheus.io/docs/guides/multi-target-exporter/) · [HTTP 探测模块](https://github.com/prometheus/blackbox_exporter/blob/v0.29.1/CONFIGURATION.md#http_probe)

运行 [Prometheus + Blackbox Exporter 就绪探测](../../labs/prometheus-blackbox-http/README.md)，核对模拟 Actuator 端点返回 503 时的探测指标，并观察恢复。

## Alertmanager

[订单覆盖告警开单后返回 500](../scenarios/order-service-monitoring.md#ticket-retry)时按每次故障去重，比较分组、重投和同一实例复发。

抑制规则的 equal 会把缺失与空标签视为相等。运行 [只在同仓时抑制](../../labs/alertmanager-warehouse-inhibition/README.md)，对照两侧非空匹配、实际回调及抑制来源。

- **常用功能**。接收 Prometheus 已触发的告警，按标签分组和路由，去重后发给通知接收方。Silence 用标签匹配和期限临时静默通知。Inhibition 在匹配的源告警存在时抑制目标告警通知，例如同一 `cluster` 的上游故障抑制次生告警。 [告警分组、抑制和静默](https://prometheus.io/docs/alerting/latest/alertmanager/)
- **最小接入**。在 `prometheus.yml` 的 `alerting.alertmanagers` 配置接收地址，用 `rule_files` 加载告警规则。在 Alertmanager 的 `route` 设置默认 `receiver`，用 `group_by: [alertname, job]` 合并同类告警，再为测试接收方配置 `webhook_configs`。按告警标签分发时，在子路由配置 `matchers`。 [Prometheus 发送配置](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#alertmanager_config) · [告警规则](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) · [Alertmanager 路由和接收方](https://prometheus.io/docs/alerting/latest/configuration/)
- **验证**。以 `up{job="demo"} == 0` 建测试规则，停止同一 job 的两个已配置目标。让两个告警在 `group_wait` 内进入同组，核对 Webhook 是否收到包含两个实例的通知。恢复目标并确认告警消除后，给其中一个实例配置短时 Silence 再演练。确认 Prometheus 仍显示两个告警，Webhook 仅通知未被静默的实例。测试恢复通知时确认接收方已启用 `send_resolved`。

订单监控出现[新失败先于旧成功送达](../scenarios/order-service-monitoring.md#probe-order)时核对探测编号。工单写入排队时，[拿到写锁再核对探测时效](../scenarios/order-service-monitoring.md#probe-lock)。

运行 [Prometheus + Alertmanager 实验](../../labs/alertmanager-webhook/README.md)，让两个订单实例同时抓取失败，核对同一分组的触发与恢复通知各包含两个实例。 [监控链路心跳](../scenarios/order-service-monitoring.md#watchdog-outage)用接收端时钟区分旧告警退出与可核实的恢复。 [工单关闭](../scenarios/order-service-monitoring.md#watchdog-closure-grace)还要求当前目标的成功证据。 [接收端重启后的关单](../scenarios/order-service-monitoring.md#watchdog-receiver-boot)保留工单和回执，拒绝上一轮启动中的探测结果。 另有[工单 Worker 强停实测](../../labs/alertmanager-webhook/README.md#watchdog-worker-hard-stop)，区分写入前丢结果和提交后状态保留。

## Grafana Tempo

[运行 Collector + Tempo 联调实验](../../labs/otel-collector-tempo/README.md)，按同一 Trace ID 查询下单和库存 span，核对父子关系及各自耗时。

- **常用功能**。保存并查询分布式请求的 trace，通过 Trace ID 定位一次请求，或用 TraceQL 找到指定服务的错误 span。 [Tracing 入门](https://grafana.com/docs/tempo/latest/set-up-for-tracing/) · [TraceQL 示例](https://grafana.com/docs/tempo/latest/traceql/construct-traceql-queries/)
- **最小接入**。在 Tempo 启用可访问的 OTLP receiver。将 [OpenTelemetry Collector](service-tools.md#opentelemetry) 的 traces pipeline 指向 Tempo 的 OTLP gRPC 或 HTTP 接收端，匹配协议与 TLS。令测试服务以 `service.name=demo-api` 导出追踪，并发出一次测试请求。在 Grafana 增加 Tempo 数据源并连接查询端，在 Explore 按 Trace ID 查看完整链路。也可以用 `{ resource.service.name = "demo-api" && status = error }` 搜索标记为错误的 span。 [Collector 接入](https://grafana.com/docs/tempo/latest/set-up-for-tracing/instrument-send/set-up-collector/otel-collector/) · [Tempo 数据源设置](https://grafana.com/docs/grafana/latest/datasources/tempo/configure-tempo-data-source/)
- **验证**。让测试接口分别成功和失败，确认错误查询命中失败请求。在 Explore 找不到已知 Trace ID 时，检查 Collector 导出日志、Tempo receiver 监听和采样结果。再用查询端的 `GET /api/traces/<traceID>` 验证数据是否能被读出。多租户部署需核对写入与查询使用同一个租户标识。 [查询 API](https://grafana.com/docs/tempo/latest/api_docs/)

## Kibana

- **常用功能**。用 Discover 搜索 Elasticsearch 文档，在结果表查看字段和原始内容，也可以保存常用查询。Data View 指定目标索引、数据流或别名。 [Discover](https://www.elastic.co/docs/explore-analyze/discover) · [Data View](https://www.elastic.co/docs/explore-analyze/find-and-organize/data-views)
- **最小接入**。确认 Kibana 已连到 Elasticsearch，并使用具有对应数据读取及 Data View 权限的账号。在 Data Views 创建 `logs-demo-*`，选择实际时间字段，例如 `@timestamp`。在 Discover 的 classic mode 选择该 Data View，设置包含样本的时间范围，用 KQL 查询 `service.name: "demo-api" AND log.level: ERROR`。字段以实际映射为准。 [KQL 筛选语法](https://www.elastic.co/docs/reference/query-languages/kql)
- **验证**。写入一条已知时间和字段的测试日志，确认切换时间范围时结果相应变化。索引已有文档但 Discover 无结果时，逐步清除 KQL 和固定筛选条件，再核对索引匹配、时间字段及文档读取权限。 [Elasticsearch 写入和刷新](search-cache.md#elasticsearch)

## HdrHistogram

实例汇总时先合并同窗口、同单位的延迟分布，再求百分位。运行 [HdrHistogram 多实例耗时](../../labs/hdrhistogram-replica-percentile/README.md)，核对真实编码、合并和请求数量。与在线抓取比较见[发货调用的 P95 和限时达标率](../scenarios/shipment-latency-slo.md)。

核对[发货 250 毫秒达标率](../scenarios/shipment-latency-slo.md#hdr-threshold)时，阈值两侧可能落进同一桶。看[按原值计数、缺报停显与批次重放](../../labs/hdrhistogram-replica-percentile/README.md#hdr-threshold)。同机换接收进程时，用[PostgreSQL 保存封窗批次](../scenarios/shipment-latency-slo.md#durable-inbox)，核对[提交前后退出与冲突](../../labs/hdrhistogram-replica-percentile/README.md#durable-inbox)。

[动态订单名单下的工单复核](../scenarios/order-service-monitoring.md#roster-ticket)由 Alertmanager 投递状态。名单失效导致告警退出时，先等 Prometheus 确认新抓取再关单。
