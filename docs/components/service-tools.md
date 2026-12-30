# 服务治理与可观测性组件

## Dapr

应用使用 Dapr sidecar 时，可通过统一的 State API 读写配置好的状态存储。遇到两个请求同时读到相同库存时，选择支持 ETag 的组件并提交原版本。运行 [Dapr + HTTP 库存版本实验](../../labs/dapr-state-etag/README.md)，检查旧 ETag 收到的冲突，以及重读后按新可用量计算的结果。[Dapr State API](https://docs.dapr.io/reference/api/state_api/#concurrency)

## Nacos

- **常用功能**：服务实例注册、健康实例发现和订阅，以及配置发布、读取与监听。服务按命名空间、分组和服务名组织，配置按命名空间、分组和 `dataId` 定位。
- **最小接入**：用对应版本的 Java SDK、框架集成或 API 连到 Nacos。注册测试服务的 IP 与端口并查询实例；用同一命名空间和分组发布一份测试配置，再读取并监听更新。实例类型、权限和客户端协议按实际版本配置。 [官方快速开始](https://nacos.io/en/docs/latest/quickstart/quick-start/)
- **配置灰度**。保留正式配置，在同一 namespace、group 和 dataId 下发布灰度版本。在测试环境填写一组 Beta 客户端 IP，或者按服务端与 SDK 版本使用 Tag 规则。用命中和未命中的客户端分别读取，检查内容、监听回调和真实生效值。通过后发布正式配置，或停止灰度再核对读取结果。显式请求 Tag 时，应按所用版本检查未匹配的响应。 [灰度规则文档](https://www.nacos.io/en/docs/next/manual/user/config/gray-release/) · [管理 API](https://nacos.io/en/docs/latest/manual/admin/admin-api/)
- **实例元数据**。注册同一服务的稳定实例和灰度实例，分别给 metadata 写入示例值 `version=stable` 与 `version=canary`，通过订阅或查询确认两个版本都被正确发现。调用方实际选择哪个实例取决于使用的客户端负载均衡或路由器。单独验证标签缺失、灰度实例下线和订阅更新，检查调用方是否按照所用路由规则选中目标版本。 [服务发现](https://nacos.io/en/docs/latest/manual/user/naming/overview/) · [订阅和推送](https://nacos.io/en/docs/latest/manual/user/naming/subscription-and-ops/)
- **验证**：下线测试实例，观察订阅者何时移除它。更新一项测试配置并观察通知与应用生效时间。断开客户端到服务端的连接，检查当前集成使用本地缓存还是启动失败。

请求标记、实例匹配和全链路验证见 [灰度路由组件](traffic-routing.md)。

多个服务共用同一个 `dataId` 时，按服务划分 `Group`，各 Java 客户端只监听自己的分组。运行 [Nacos + Java 接单上限](../../labs/nacos-order-config/README.md)，核对仓库组更新时订单规则保持原值，以及订单组后续发布如何改变第 136 单的接单判断。

[启动配置来源门禁](../../labs/nacos-startup-config-gate/README.md)：远端读取与 Spring 最终绑定分别核对。错 Data ID 或意外覆盖可以立即退出；保留诊断进程时，见[活着但不接流量](../scenarios/nacos-startup-config-gate.md#orders-readiness)。

[活动提示模板热更新](../scenarios/localized-promotion-template.md#nacos-listener)通过真实 Nacos 回调验证整包拒绝、修复和旧版重发。无历史的新对象仍可能接受旧版。[重启先恢复正式快照](../scenarios/localized-promotion-template.md#nacos-restart)可在同机阻止旧配置覆盖，无法排除整个快照被旧备份替换。 另见[Nacos 传输与 MySQL 批准版本](../scenarios/localized-promotion-template.md#nacos-mysql-authority)。

旧请求晚到时查[活动提示双控件清除](../scenarios/localized-promotion-template.md#view-clear)。活动门槛或剩余金额显示为零时，先查[请求金额能否精确展示](../scenarios/localized-promotion-template.md#request-amount)。只有个别请求异常时，重新发布相同的模板无法修复输入。截止时间显示 null 或空白则查[请求时窗](../scenarios/localized-promotion-template.md#request-window)。

## Consul

Consul 让应用登记各个服务实例，并按健康状态发现可调用的地址。每个实例把服务名、ID 和检查配置注册到 Agent。调用方查询健康接口中的实例地址和端口，再向该地址发起业务请求。

- **最小接入**。通过 Agent 的注册接口，为同名实例分别设置 ID 和 HTTP 检查 URL。用 `GET /v1/health/service/<服务名>?passing=true` 取得健康实例。用无筛选的健康查询核对单个实例的状态。[注册接口](https://developer.hashicorp.com/consul/api-docs/agent/service#register-service) · [健康查询接口](https://developer.hashicorp.com/consul/api-docs/health#list-nodes-for-service)
- **联调验证**。运行 [Consul + HTTP 门店查询](../../labs/consul-health-discovery/README.md)，观察一个实例的健康端点出现 503 时如何退出发现结果，以及恢复后如何重新进入。

## CoreDNS

不同内部域由不同团队维护时，可在 CoreDNS 通过 zone 匹配选择各自权威上游，并在入口保留直接服务的本地域。运行 [CoreDNS 条件转发](../../labs/coredns-conditional-forwarding/README.md)，核对三个域的 A 记录、不存在名称的 NXDOMAIN 和未配置域的处理。[CoreDNS forward 插件](https://coredns.io/plugins/forward/)

## Node.js DNS

[库存查询客户端并发刷新](../scenarios/inventory-read-availability.md#dns-refresh)时，按主机共用在途解析。解析已更新却仍读旧库存时看[长连接换池](../scenarios/inventory-read-availability.md#dns-pool)。多地址只换顺序时查[按成员变化换池](../scenarios/inventory-read-availability.md#dns-membership)。应用自身管理地址缓存时，应遵守 A 记录的短 TTL 并区分 DNS 错误。[Node.js 地址缓存](../../labs/node-dns-stock-ttl/README.md)对照地址更新与真实 UDP 请求数。

## etcd

[配额和 etcd 快照一起恢复](../scenarios/warehouse-quota-reload.md#snapshot-recovery)时，修改修订可能复用。见[独立尝试记录与事务值比较](../../labs/pyyaml-warehouse-quota/README.md#snapshot-recovery)，覆盖恢复后旧号缺回执、错误放行与纠正。

对已结束追查的历史配额发布，可[按许可回收明细并保留发布号](../scenarios/warehouse-quota-reload.md#receipt-retirement)。当前键仍在，旧号不能再次使用。若要查当时两仓的文件摘要，需保留完整回执。

[多个进程竞争发布拣货配额](../scenarios/warehouse-quota-reload.md#concurrent-publishers)时，用编辑开始时看到的批准键修订做条件切换。见[双进程竞争与批准前后强停](../../labs/pyyaml-warehouse-quota/README.md#concurrent-publishers)。如果要在换版后核实哪次请求获批，见[同一事务写批准键和发布回执](../scenarios/warehouse-quota-reload.md#publication-receipt)。

[拣货配置恢复旧备份或校验后配额收紧](../scenarios/warehouse-quota-reload.md#etcd-picking-admission)时，在同一事务中核对批准键的 `mod_revision` 和尝试号是否可用，再登记计划。见[PyYAML 与 etcd 重启、竞争和回执实测](../../labs/pyyaml-warehouse-quota/README.md#etcd-picking-admission)。

同一次路由切换的 Watch 事件需要与本地断点一起完整提交。[etcd Watch 完整修订](../../labs/etcd-route-watch-revision-group/README.md)实测提前推进会跳过同修订事件。

- **常用功能**。etcd 是分布式键值存储。应用可用事务做条件更新、用 Watch 订阅变更，并用租约关联带有有效期的注册键。[etcd API](https://etcd.io/docs/v3.6/learning/api/)
- **最小接入**。连接 etcd 端点，用 Go 客户端的 `concurrency.NewSession` 创建会续约的会话。给同一个任务的候选进程使用相同 Election 前缀，用 `Campaign` 领取执行资格。[Election API](https://etcd.io/docs/v3.6/dev-guide/api_concurrency_reference_v3/)
- **验证**。运行 [租约选主和旧任务写入拦截](../../labs/etcd-leader-election/README.md)，核对候选排队、租约过期接手，以及 etcd 条件事务拦截过期执行者的写入。

派单副本错过的 Watch 修订号已被压缩时，读取当前前缀快照并整体替换本地列表，再从快照修订号加一重建 Watch。运行 [etcd Watch 压缩恢复](../../labs/etcd-watch-compaction/README.md)，核对已经删除的 Worker 消失，以及读快照与开始 Watch 之间的写入仍能收到。

[打包台在线注册换班](../scenarios/warehouse-quota-reload.md#etcd-packing-station-lease)：把配额和租约键分开，防止普通 PUT 脱离租约、旧进程把新班次删掉。见[运行示例](../../labs/etcd-packing-station-lease/README.md)。若[旧进程已经拿到包裹](../scenarios/warehouse-quota-reload.md#station-handover)，用[SQLite 写事务](../../labs/etcd-packing-station-lease/handover.py)核对班次。

### 用 ModRevision 挡住迟到的打包路由更新

键删除重建后 Version 可能回到 1；只用这个版本比较会接受旧写入。[打包路由条件更新](../../labs/etcd-packing-route-mod-revision/README.md)用真实 Txn 对照拒绝、保留和读新值后更新。

## ZooKeeper

ZooKeeper 让分布式应用用带路径的 znode 保存小型协调数据。节点版本可用于条件修改，客户端可注册 Watch 感知变化。接入时选择业务专用路径，在两个客户端中分别写入和读取节点，核对版本的变化。Java 应用可搭配 [Apache Curator](#apache-curator) 管理会话和本地配置缓存。[ZooKeeper 开发文档](https://zookeeper.apache.org/doc/r3.9.3/zookeeperProgrammers.html)

**原生一次性 Watch**：运行 [ZooKeeper 门店接单上限](../../labs/zookeeper-order-limit-watch/README.md)，观察重新注册前的多次修改，以及用当前节点快照恢复。 [配置被删除后同名重建](../scenarios/store-order-limit-reload.md) 时，缺失或非法暂停，验证新值后恢复。若两个版本 0 导致旧页面覆盖新值，对照[管理版本与 multi 写入](../scenarios/store-order-limit-reload.md#stale-edit)。

[门店断线期间调低接单上限](../scenarios/store-order-limit-reload.md#worker-session)时，恢复连接仍需核对当前值。连接正常但刷新停滞时，按[本地快照有效期](../scenarios/store-order-limit-reload.md#snapshot-age)暂停接单。见[短断、会话过期与无通知补读](../../labs/zookeeper-order-limit-watch/README.md#worker-session)。

运营保存配置后断线，用[门店上限写回执](../scenarios/store-order-limit-reload.md#write-receipt)查原请求，另读当前值。见[原子写入、丢响应与重启实测](../../labs/zookeeper-order-limit-watch/README.md#write-receipt)。

## Apache Curator

Apache Curator 是 [ZooKeeper](#zookeeper) 的 Java 客户端，提供连接管理和缓存等常用用法。使用 `curator-recipes` 创建 `CuratorFramework` 并连接集群，再用 `CuratorCache` 观察节点。在 [门店配置实验](../../labs/curator-zookeeper-cache/README.md) 中，后台修改和删除节点后，应用核对本地值和删除事件。[官方接入示例](https://curator.apache.org/docs/getting-started/) · [CuratorCache](https://curator.apache.org/docs/recipes-curator-cache/)

同一个仓库的发货日结需要按路径竞争时，可为 Worker 使用 Curator `InterProcessMutex`。运行 [仓库级日结锁](../../labs/curator-warehouse-mutex/README.md)，核对同仓申请超时、其他仓成功获取锁，以及持久日结结果的版本。[Curator 共享可重入锁](https://curator.apache.org/docs/recipes-shared-reentrant-lock/)

## Sentinel

仓库的 Maven 配置、容器镜像和已有实验未固定 Sentinel 版本。本例使用 Java 17，选用 `com.alibaba.csp:sentinel-core:1.8.9` 和同版本的 `sentinel-parameter-flow-control`。规则和计数由应用进程内的库处理，实验无需启动控制台或集群 Token Server。 [Sentinel 1.8.9 发布记录](https://github.com/alibaba/Sentinel/releases/tag/1.8.9)

| 主要功能 | 状态 | 用途 |
| --- | --- | --- |
| 资源限流 | 待补 | 按资源的 QPS 或并发线程数限制请求。 |
| 热点参数限流 | 已有教程 | [按商品 ID 限制库存查询](#按商品-id-限制库存查询)。 |
| 熔断 | 待补 | 按慢调用比例、异常比例或异常数暂时阻断调用。 |
| 系统自适应保护 | 待补 | 按实例负载、CPU 或入口流量等信号保护应用。 |
| 集群流控 | 待补 | 通过 Token Server 协调多个实例的配额。 |
| 网关流控 | 待补 | 根据路由或自定义 API 分组限制入口流量。 |
| 控制台与动态规则 | 待补 | 查看应用指标，结合规则数据源分发或持久化规则。 |

### 按商品 ID 限制库存查询

**适用场景**　促销期间，某个商品的库存查询集中涌入。所有查询走同一个资源，按商品 ID 计量，使单个商品耗尽配额后，其他商品仍可查询。此规则适用于能从每次调用稳定提取商品 ID 的单实例服务。多实例使用本地规则时各自计量，整个服务共用一个配额时需配置集群流控。多个商品仍可能同时争用下游容量，有总量约束时还需为整个资源设置限额。

**接入步骤**　Maven 应用引入 `com.alibaba.csp:sentinel-parameter-flow-control:1.8.9`，它会带入同版本的核心库。参照 [ProductHotspotDemo.java](../../labs/sentinel/ProductHotspotDemo.java)，加载名为 `inventory.lookup` 的热点规则，令 `paramIdx=0` 对应传给 `SphU.entry` 的第一个业务参数。默认采用 QPS 模式和超额立即拒绝策略。本例把统计时长设为 60 秒，普通商品的配额为 1 次，`sku-featured` 的配额为 2 次，便于在一次短运行里观察耗尽。例外项用 `String.class.getName()` 对应实际传入的字符串类型。

每次查询在执行业务前调用 `SphU.entry(RESOURCE, EntryType.IN, 1, productId)`，成功获得 `Entry` 后在 `finally` 中用 `entry.exit(1, productId)` 退出。拦截时示例捕获 `ParamFlowException` 并输出 `BLOCK`，HTTP 接口可以据此返回 429。接入时先校验商品 ID，缺少索引对应的参数或传入 `null` 时，该热点规则会跳过检查。

**验证方法**　从仓库根目录运行。需要 Bash 或 Zsh、JDK 17、支持 `--retry-all-errors` 的 curl（7.71.0+）和 Maven Central 的网络连接。示例直接运行 Java 源文件，依赖和 Sentinel 日志写入临时目录，退出时清理。

```bash
(
  set -eu
  lab_dir=$(mktemp -d "${TMPDIR:-/tmp}/sentinel-hotspot.XXXXXX")
  trap 'rm -rf "$lab_dir"' EXIT

  central=https://repo.maven.apache.org/maven2
  for module in sentinel-core sentinel-parameter-flow-control; do
    curl -fsSL --retry 3 --retry-all-errors --max-time 30 \
      "$central/com/alibaba/csp/$module/1.8.9/$module-1.8.9.jar" \
      -o "$lab_dir/$module.jar"
  done
  curl -fsSL --retry 3 --retry-all-errors --max-time 30 \
    "$central/com/googlecode/concurrentlinkedhashmap/concurrentlinkedhashmap-lru/1.4.2/concurrentlinkedhashmap-lru-1.4.2.jar" \
    -o "$lab_dir/concurrentlinkedhashmap-lru.jar"

  java -Duser.home="$lab_dir" -cp "$lab_dir/*" labs/sentinel/ProductHotspotDemo.java
)
```

除 Sentinel 启动日志外，预期按顺序输出下列结果。示例逐次断言是否放行，任一结果不符即以非零状态退出。

```text
sku-hot PASS
sku-hot BLOCK
sku-other PASS
sku-featured PASS
sku-featured PASS
sku-featured BLOCK
```

**实测记录**　在 macOS 26.5（arm64）、Microsoft OpenJDK 17.0.16 和 curl 8.7.1 下用 Bash 运行上述命令。依赖下载遇到 TLS 错误后由 curl 退避重试成功，Java 进程退出码为 0，六次调用依次得到上述结果，临时依赖和日志目录随命令退出清理。

**官方文档**　[热点参数限流](https://sentinelguard.io/en-us/docs/parameter-flow-control.html)说明依赖、参数位置和例外项。[资源与规则](https://sentinelguard.io/en-us/docs/basic-api-resource-rule.html)说明如何进入和退出资源。[1.8.9 规则定义](https://raw.githubusercontent.com/alibaba/Sentinel/1.8.9/sentinel-extension/sentinel-parameter-flow-control/src/main/java/com/alibaba/csp/sentinel/slots/block/flow/param/ParamFlowRule.java)与 [1.8.9 检查逻辑](https://raw.githubusercontent.com/alibaba/Sentinel/1.8.9/sentinel-extension/sentinel-parameter-flow-control/src/main/java/com/alibaba/csp/sentinel/slots/block/flow/param/ParamFlowChecker.java)对应本例的统计时长、配额及参数校验行为。

## Bucket4j

应用可以用 Bucket4j 为各门店维护独立的令牌桶。报价请求消耗一个令牌，桶耗尽后返回 HTTP 429。用 `tryConsumeAndReturnRemaining` 得到接受结果和等待下一令牌的时间，再换算成 `Retry-After` 秒数。运行 [Bucket4j + Java HTTP 门店限流](../../labs/bucket4j-http-quota/README.md)，对照两家门店的额度和补发边界。[Bucket4j 接入示例](https://github.com/bucket4j/bucket4j/tree/8.23.0) 单 JVM 独占承运商账号时，按每次出站尝试重新扣额。见[503 后补查](../scenarios/carrier-quote-deadline.md#budgeted-retry)和[Bucket4j、Resilience4j 与 Apache 联调](../../labs/resilience4j-thread-pool-shipments/README.md#budgeted-retry)。

需要跨实例共享一个上游账号时，先确认按固定窗口计次还是逐步补充令牌。见[报价限流方案比较](../scenarios/quote-request-quota.md)。

**配额热更新**：运行 [Bucket4j 令牌继承](../../labs/bucket4j-quota-replacement/README.md)，查看收紧限额时三种余额策略及新补发周期。

## Spring Framework 并发限制

Spring Framework 的 `@ConcurrencyLimit` 可以限制某个受代理方法正在执行的调用。在配置类启用 `@EnableResilientMethods`，通过 Spring Bean 代理调用方法。使用 `REJECT` 策略时达到上限会立即抛出 `InvocationRejectedException`。运行 [Spring 并发限制与报价 HTTP 实验](../../labs/spring-concurrency-limit/README.md)，核对拒绝的调用没有到达供应商，以及请求结束后可再次调用。[官方配置](https://docs.spring.io/spring-framework/reference/core/resilience.html)

## Spring Framework 事务重试

发货落库偶发暂时故障时，可启用 `@EnableResilientMethods`，在经 Spring 代理调用的服务方法上配置 `@Retryable` 和 `@Transactional`。在示例的代理次序下，重试包在事务外，每次失败先完成回滚，下一次调用才开启自己的事务。运行 [Spring Framework + H2 发货重试](../../labs/spring-transactional-shipment-retry/README.md)，核对首次回滚后提交、永久异常与重试耗尽。[Spring Framework 方法韧性](https://docs.spring.io/spring-framework/reference/core/resilience.html)

## Spring JDBC 事务规则

[下单锁超时后的 Spring 正常返回](../scenarios/checkout-stock-reservation.md#spring-lock-return)用真实 MySQL 验证吞掉 1205 会留下已用券和草稿，先回滚再给出重试结果。见[编程式事务三分支](../../labs/spring-mysql-checkout-lock-return/README.md)。

[箱子发布与奖品事务](../scenarios/box-gift-transaction-boundary.md)：Spring 5.3.31 和真实 MySQL 对照两类代理、接口标注、外部调用、自调用及回滚后数据；[提交后审计新事务](../../labs/spring-mysql-box-gift-transaction/README.md#after-commit-audit)分清 SQL 执行和独立提交。进程退出漏了回调时，按[原版本待办补审计](../scenarios/box-gift-transaction-boundary.md#recover-audit)。

运行 [Spring 受检异常回滚](../../labs/spring-jdbc-checked-rollback/README.md)，用代理和两张真实 H2 表对照默认受检异常、显式回滚条件、非受检异常和成功提交。

## Go rate

Go 询价 Worker 可用 `x/time/rate` 为每个承运商账户预约请求时刻，任务超期或提前取消时归还额度。运行 [Go rate 承运商询价](../../labs/go-rate-carrier-reservations/README.md)，用固定时刻核对取消前后的预约延迟。另见[响应预算和回环询价](../scenarios/quote-request-quota.md#quote-dispatch)。 [Go rate API](https://pkg.go.dev/golang.org/x/time@v0.14.0/rate)

## Failsafe

询价服务可把 Timeout 放到 RetryPolicy 外层，限制所有尝试及等待的总时长。把 Timeout 放到内层时，每次请求单独计时，已超时的调用可以交给重试策略处理。运行 [Failsafe 承运商询价](../../labs/failsafe-carrier-time-budget/README.md)，核对实际中断、单次与两次尝试的结果。 [Failsafe Timeout](https://failsafe.dev/timeout/)

## Resilience4j

Resilience4j 是嵌入 JVM 的调用侧库，无独立服务端或容器。仓库根 POM、Spring Modulith 实验和 Compose 均未配置 Resilience4j 运行依赖或镜像。库存示例使用 Resilience4j 2.3.0，具体 JDK 以各实验说明为准。承运商隔离示例使用 [2.4.0](https://github.com/resilience4j/resilience4j/releases/tag/v2.4.0)。 [官方 2.3.0 发布记录](https://github.com/resilience4j/resilience4j/releases/tag/v2.3.0) · [2.3.0 模块与示例](https://github.com/resilience4j/resilience4j/tree/v2.3.0)

| 主要功能 | 状态 | 用途 |
| --- | --- | --- |
| Retry 重试 | 已有教程 | [按异常类型有限重试](#按异常类型有限重试) |
| CircuitBreaker 熔断 | 已有教程 | [搭配 Retry 保护库存 HTTP 查询](../../labs/resilience4j-inventory/README.md)。 |
| RateLimiter 限流 | 待补 | 按周期分配调用许可。 |
| Bulkhead 并发隔离 | 已有教程 | [用信号量限制库存查询的并发](#用信号量限制库存查询的并发) · [独立隔离多个承运商](../../labs/resilience4j-shipping-bulkheads/README.md) · [有界线程池隔离阻塞报价](../../labs/resilience4j-thread-pool-shipments/README.md)。 |
| TimeLimiter 异步超时 | 待补 | 为异步结果设置等待上限。 |
| Cache 缓存装饰器 | 待补 | 用 JCache 缓存函数结果。 |

- **常用功能**。Java 调用侧可用 CircuitBreaker 按失败率或慢调用率熔断，用 Retry 配置有限重试，用 Bulkhead 限制并发，用 TimeLimiter 给异步调用设置等待上限。各实例按名称管理。单进程内的熔断状态和并发限制各自计算。 [CircuitBreaker](https://resilience4j.readme.io/docs/circuitbreaker) · [Retry](https://resilience4j.readme.io/docs/retry) · [Bulkhead](https://resilience4j.readme.io/docs/bulkhead) · [TimeLimiter](https://resilience4j.readme.io/docs/timeout)
- **最小接入**。Spring Boot 3 项目可引入 `resilience4j-spring-boot3`、Actuator 和 Spring AOP。WebFlux 项目按实际使用情况加入 Reactor 模块。从另一个 Bean 调用被代理的 `@CircuitBreaker(name = "inventory")` 方法，用下方的同名实例先验证熔断。Java Core API 可用 `CircuitBreakerRegistry` 获取实例并包裹调用。 [Spring Boot 接入](https://resilience4j.readme.io/docs/getting-started-3) · [Java API](https://resilience4j.readme.io/docs/circuitbreaker)

```yaml
resilience4j:
  circuitbreaker:
    instances:
      inventory:
        slidingWindowSize: 10
        minimumNumberOfCalls: 4
        failureRateThreshold: 50
        waitDurationInOpenState: 5s
        permittedNumberOfCallsInHalfOpenState: 2
```

- **运行边界**。熔断关注统计与阻断，限制并发要单独使用 Bulkhead。Retry 的 `maxAttempts` 包含首次调用。核对 HTTP 客户端是否也会重试，超时后还要观察实际 I/O 或异步任务是否停止。
- **验证**。让测试调用连续抛出被计入失败率的异常，记录实际下游请求数、熔断是否打开和后续请求是否被拒绝。恢复接口后等待开路窗口，再发请求验证半开试探和恢复。若启用重试，单独记录每次业务调用到达下游的次数。 [事件与指标](https://resilience4j.readme.io/docs/getting-started-3)

[结算页同时向多家承运商询运费](../scenarios/carrier-quote-deadline.md)时，先确认是工作线程、HTTP 连接还是重试等待耗尽了时间。允许短暂排队时，运行[有界池与截止时间实验](../../labs/resilience4j-thread-pool-shipments/README.md)，按实际收到的请求核对排队过期、满载拒绝和响应体卡住后的恢复。若有额外重发或连接等待，见[一次询价两次抵达](../scenarios/carrier-quote-deadline.md#pooled-quote)与[Apache 连接池联调](../../labs/resilience4j-thread-pool-shipments/README.md#apache-transport)。

商品页[查不到库存](../scenarios/inventory-read-availability.md#read-isolation)时，先区分调用端繁忙、约定的商品不存在与读源故障。运行 [Resilience4j + Java HttpClient 库存实验](../../labs/resilience4j-inventory/README.md)。每次 Retry 尝试先获取 Bulkhead 并发许可，再由 CircuitBreaker 决定是否访问下游。对照调换顺序后的误熔断，检查服务端请求数和半开探测结果。前面已有主备代理时，[让应用仅尝试一次](../scenarios/inventory-read-availability.md#proxy-budget)，分别观察代理结果和主站健康。

### 按承运商隔离报价并发

对多个承运商发起 HTTP 询价时，用同一 `BulkheadRegistry` 按承运商 ID 获取不同的信号量，并在线程发出请求前申请许可。运行 [Resilience4j 承运商隔离](../../labs/resilience4j-shipping-bulkheads/README.md)，让 A 的请求占住许可，核对同实例第二次 A 调用在网络前被拒、B 仍正常返回，以及另一应用实例有自己的额度。[Resilience4j Bulkhead](https://resilience4j.readme.io/docs/bulkhead)

### 按异常类型有限重试

**适用场景**。库存查询遇到暂时不可用时，可以在调用方的总超时预算内少量重试。只重试明确可恢复的故障，参数错误直接返回。若用于写操作，先确保有业务幂等保障，并核对 HTTP 客户端自身的重试次数，避免两层重试放大流量。

**接入步骤**。使用 JDK 17、curl 和可访问 Maven Central 的网络。在同一个 Bash 会话中执行以下命令，依赖与 Java 源文件放在独立临时目录，退出会话时清理。实际应用可直接声明 `io.github.resilience4j:resilience4j-retry:2.3.0`，由构建工具解析传递依赖。示例使用 SLF4J NOP 绑定，输出来自示例自身。

```bash
retry_demo_dir=$(mktemp -d)
trap 'rm -rf -- "$retry_demo_dir"' EXIT

(
  set -e
  cd "$retry_demo_dir"
  central=https://repo1.maven.org/maven2
  for module in retry core; do
    jar="resilience4j-${module}-2.3.0.jar"
    curl -fsSL --retry 3 -o "$jar" "$central/io/github/resilience4j/resilience4j-$module/2.3.0/$jar"
  done
  for module in api nop; do
    jar="slf4j-${module}-1.7.30.jar"
    curl -fsSL --retry 3 -o "$jar" "$central/org/slf4j/slf4j-$module/1.7.30/$jar"
  done
)
```

将下面的代码保存为 `$retry_demo_dir/RetryDemo.java`。通过 `retryExceptions` 限定可重试异常，`maxAttempts(3)` 把首次调用也计入上限。同步调用会在两次尝试之间等待，本例配置固定间隔 50 毫秒。

```java
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.IntFunction;

public class RetryDemo {
    static class InventoryUnavailable extends RuntimeException {}

    public static void main(String[] args) {
        RetryConfig config = RetryConfig.custom()
                .maxAttempts(3)
                .waitDuration(Duration.ofMillis(50))
                .retryExceptions(InventoryUnavailable.class)
                .build();
        Retry retry = Retry.of("inventory", config);

        check(retry, "recover", attempt -> {
            if (attempt < 3) {
                throw new InventoryUnavailable();
            }
            return "in-stock";
        }, 3, "in-stock");
        check(retry, "exhaust", attempt -> {
            throw new InventoryUnavailable();
        }, 3, "InventoryUnavailable");
        check(retry, "invalid", attempt -> {
            throw new IllegalArgumentException("missing SKU");
        }, 1, "IllegalArgumentException");
    }

    private static void check(Retry retry, String scenario, IntFunction<String> inventory,
                              int expectedAttempts, String expectedOutcome) {
        AtomicInteger attempts = new AtomicInteger();
        String outcome;
        try {
            outcome = retry.executeSupplier(() -> inventory.apply(attempts.incrementAndGet()));
        } catch (InventoryUnavailable | IllegalArgumentException e) {
            outcome = e.getClass().getSimpleName();
        }
        if (attempts.get() != expectedAttempts || !expectedOutcome.equals(outcome)) {
            throw new AssertionError(scenario + ": attempts=" + attempts + ", outcome=" + outcome);
        }
        System.out.printf("%s attempts=%d outcome=%s%n", scenario, attempts.get(), outcome);
    }
}
```

**验证**。运行 Java 源文件。退出码应为 0，三个场景分别显示第三次调用成功、三次调用后将最后的异常交回调用方、参数错误在第一次调用时立即返回。示例会对调用次数和结果进行断言。

```bash
(cd "$retry_demo_dir" && java --class-path '*' RetryDemo.java)
```

2026-11-23 在 macOS 26.5（arm64）、Microsoft OpenJDK 17.0.16 上，按上述命令下载依赖并运行，退出码为 0，实际输出如下。

```text
recover attempts=3 outcome=in-stock
exhaust attempts=3 outcome=InventoryUnavailable
invalid attempts=1 outcome=IllegalArgumentException
```

**官方文档**。 [Retry 配置与 Java 用法](https://resilience4j.readme.io/docs/retry) · [2.3.0 RetryConfig 源码](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-retry/src/main/java/io/github/resilience4j/retry/RetryConfig.java)

### 用信号量限制库存查询的并发

**适用场景**。库存接口变慢时，应用中等待库存结果的请求会增多。同步调用方可以用一个共享的信号量 Bulkhead 限制单个 JVM 内同时执行的库存查询数，满载时立即交由调用方处理。信号量适用于已有调用线程的场景，受保护的查询在调用线程上执行。应用有多个副本时，每个副本独立计算许可。

**接入步骤**。使用 JDK 17、Bash、curl 和可访问 Maven Central 的网络。应用可通过构建工具声明 `io.github.resilience4j:resilience4j-bulkhead:2.3.0`。下面的独立示例在同一个 Bash 会话中运行，下载本例用到的 JAR 到临时目录，退出会话时清理。

```bash
bulkhead_demo_dir=$(mktemp -d)
trap 'rm -rf -- "$bulkhead_demo_dir"' EXIT

(
  set -e
  cd "$bulkhead_demo_dir"
  central=https://repo1.maven.org/maven2
  for module in bulkhead core; do
    jar="resilience4j-${module}-2.3.0.jar"
    curl -fsSL --retry 3 -o "$jar" "$central/io/github/resilience4j/resilience4j-$module/2.3.0/$jar"
  done
  for module in api nop; do
    jar="slf4j-${module}-1.7.30.jar"
    curl -fsSL --retry 3 -o "$jar" "$central/org/slf4j/slf4j-$module/1.7.30/$jar"
  done
)
```

将下面的代码保存为 `$bulkhead_demo_dir/BulkheadDemo.java`。`maxConcurrentCalls(1)` 允许一个在途调用，`maxWaitDuration(Duration.ZERO)` 让满载时的后续调用立即收到 `BulkheadFullException`。对同一库存接口复用一个 Bulkhead 实例。示例用两个锁存器控制调用重叠，不依赖休眠来制造满载。

```java
import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

public class BulkheadDemo {
    public static void main(String[] args) throws Exception {
        BulkheadConfig config = BulkheadConfig.custom()
                .maxConcurrentCalls(1)
                .maxWaitDuration(Duration.ZERO)
                .build();
        Bulkhead inventory = Bulkhead.of("inventory", config);
        CountDownLatch entered = new CountDownLatch(1);
        CountDownLatch finish = new CountDownLatch(1);
        var worker = Executors.newSingleThreadExecutor();

        try {
            var first = worker.submit(() -> inventory.executeCallable(() -> {
                entered.countDown();
                if (!finish.await(10, TimeUnit.SECONDS)) {
                    throw new AssertionError("first call timed out waiting for release");
                }
                return "in-stock";
            }));
            if (!entered.await(5, TimeUnit.SECONDS)) {
                throw new AssertionError("first call did not enter");
            }

            try {
                inventory.executeRunnable(() -> {
                    throw new AssertionError("second call reached inventory");
                });
                throw new AssertionError("second call was not rejected");
            } catch (BulkheadFullException expected) {
                System.out.println("second=BulkheadFullException");
            }

            finish.countDown();
            String firstResult = first.get(5, TimeUnit.SECONDS);
            String thirdResult = inventory.executeSupplier(() -> "in-stock");
            if (!"in-stock".equals(firstResult) || !"in-stock".equals(thirdResult)) {
                throw new AssertionError("unexpected inventory result");
            }
            System.out.printf("first=%s third=%s%n", firstResult, thirdResult);
        } finally {
            finish.countDown();
            worker.shutdownNow();
        }
    }
}
```

**验证**。在同一个 Bash 会话中运行以下命令。预期退出码为 0。第二个调用收到异常且未执行查询，首个调用完成后，第三个调用使用释放的许可正常返回。

```bash
(cd "$bulkhead_demo_dir" && java --class-path '*' BulkheadDemo.java)
```

2026-11-23 在 macOS 26.5（arm64）、Microsoft OpenJDK 17.0.16 上，按上述命令下载依赖并运行，退出码为 0，实际输出如下。

```text
second=BulkheadFullException
first=in-stock third=in-stock
```

**官方文档**。 [Bulkhead 配置与 Java 用法](https://resilience4j.readme.io/docs/bulkhead) · [2.3.0 Bulkhead API](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/Bulkhead.java) · [2.3.0 BulkheadConfig](https://raw.githubusercontent.com/resilience4j/resilience4j/v2.3.0/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/BulkheadConfig.java)

**慢成功也能触发保护**：运行 [Resilience4j 慢 HTTP 成功](../../labs/resilience4j-slow-success-breaker/README.md)，对照 HTTP 200、慢调用计数、真实下游请求数量及半开探测。

## Toxiproxy

Toxiproxy 在测试环境转发 TCP 连接，通过控制 API 动态添加或删除延迟等故障。创建代理后，将被测客户端的目标改为代理的监听地址，连接、请求和后端仍使用各自的协议。可以分别控制上行和下行。控制 API 应仅供实验操作访问。[代理和 toxic 配置](https://github.com/Shopify/toxiproxy/tree/v2.13.0#toxics)

运行 [Toxiproxy + Java HttpClient](../../labs/toxiproxy-http-timeout/README.md)，核对正常库存查询、仅增加响应延迟时的请求超时，以及移除延迟后恢复。实验用后端请求数确认超时的请求确实到达过后端。比较[发货回执提交时的请求和响应断流](../scenarios/shipment-task-lease-recovery.md#commit-link)，两种情况均需独立查库。

## WireMock

项目对接承运商等外部 HTTP 服务时，可以在集成测试里用 WireMock 提供本地测试接口。用路径、请求头和 JSON 匹配预设响应，用 Scenario 让首次请求返回 `503`、重试返回 `201`，再用请求日志核对应用发出的次数、请求体和幂等键。[请求匹配](https://wiremock.org/docs/request-matching/) · [状态场景](https://wiremock.org/docs/stateful-behaviour/) · [请求核对](https://wiremock.org/docs/verifying/)

运行 [WireMock + Java HttpClient 运单重试](../../labs/wiremock-shipment-retry/README.md)，核对暂时失败后恢复、参数错误和持续不可用三种结果。

预计送达时间需要随真实 HTTP 请求中的运单和服务级别变化时，用 WireMock Response Templating 渲染固定 JSON 模板。运行 [WireMock 运单响应模板](../../labs/wiremock-shipment-response-template/README.md)，验证一个 stub 支持两种合法查询，并拒绝重复参数。[WireMock 响应模板](https://wiremock.org/docs/response-templating/)

## JDK HttpClient

重发同批发货表时，不能复用已读完的流，也不能重新读同名但可能被替换的文件。用 [JDK HTTP 发货表原件重放](../../labs/jdk-http-shipment-upload-replay/README.md) 核对实际上传字节与原回执，见[发货文件导入](../scenarios/shipment-file-import.md#jdk-upload-original-bytes)。

配置含基础路径时，运行 [JDK URI 承运查询](../../labs/jdk-uri-shipment-endpoint/README.md)，区分目录末尾斜杠和相对路由开头斜杠，并核对业务响应。

库存查询收到 429 或 503 时，先[排除重复等待指示](../scenarios/inventory-read-availability.md#ambiguous-retry)，应同时尊重 Retry-After 和应用剩余预算。[只读库存重试](../../labs/jdk-http-retry-after-budget/README.md)对照服务端建议、预算不足及实际请求次数。需要同时保护并发时先比较[库存读取方案](../scenarios/inventory-read-availability.md#read-budget)。 [日期型重试提示与本机时间偏差](../scenarios/carrier-quote-deadline.md#retry-origin-clock)另验可信同源 Date 的换算限制。

### 用 If-Match 防止库存旧版本覆盖

应用写库存可直接用 HTTP `If-Match` 表达预期版本。运行 [JDK HTTP 库存版本条件](../../labs/jdk-http-if-match-stock/README.md)，核对无版本 428、旧版本 412，以及重读后重新计算剩余量。

### 库存写入丢响应后按业务 ID 找回回执

运行 [JDK HTTP + H2 库存回执](../../labs/jdk-http-h2-reservation-replay/README.md)，对照提交后丢响应、写后回滚以及按持久化业务 ID 安全重试。 见[库存预留超时和并发重试](../scenarios/checkout-stock-reservation.md#http-reservation)，另有[回执与实时余量读回](../../labs/jdk-http-h2-reservation-replay/README.md#http-reservation)。


### 把业务时限覆盖到读完整份面单

收到响应头后，流式响应可能长期未结束。运行 [JDK HttpClient 面单下载](../../labs/jdk-http-label-body-budget/README.md)，核对读取预算、取消和正确运单。 旧待打印任务见[领取复验](../scenarios/shipment-label-download.md#qr-claim)。小 PDF 换版见[下载验码再入队](../scenarios/shipment-label-download.md#qr-queue)。固定 PDF 模板可先做[面单二维码核对](../scenarios/shipment-label-download.md#qr)。两工位下载、同号换版或回执丢失时，查[面单下载与待打印入队](../scenarios/shipment-label-download.md#queue)和[分块限量、H2 复核与重开实测](../../labs/jdk-http-label-body-budget/README.md#queue)。

## Awaitility

异步面单测试需要等待读模型进入就绪状态时，用 `atMost` 限制等待总时长，配合 `failFast` 报告承运商已拒绝这类终态。运行 [Awaitility + JUnit 面单实验](../../labs/awaitility-shipment-eventually/README.md)，对照就绪返回的面单号与失败后剩余的轮询次数。[Awaitility 提前失败](https://github.com/awaitility/awaitility/wiki/Usage#fail-fast-conditions)

## Apache Seata

- **常用功能**：事务协调器管理全局事务。AT 依赖受支持的关系数据库、数据源代理和回滚日志。TCC 使用显式 Try/Confirm/Cancel，Saga 使用补偿，XA 依赖参与方支持 XA。
- **最小接入**：以 AT 为例，配置 Seata Server 和应用事务组，确认数据源与 SQL 在支持范围内。给各参与数据源创建对应版本的 `undo_log`，启用代理，在发起端使用 `@GlobalTransactional` 并验证 XID 传到参与方。 [官方快速开始](https://seata.apache.org/docs/user/quickstart/)
- **验证**：让最后一个参与方失败，核对前序变更、全局状态与回滚结果。检查全局锁冲突、事务超时和协调器重启。事务范围以登记的参与方为准，外部操作需要查对应的参与方式。 [事务模式与术语](https://seata.apache.org/docs/overview/what-is-seata/)

在订单库写入成功、库存库扣减也已经落库后，如果后续业务检查失败，可以让 Seata AT 根据同一 XID 协调两个库回滚。运行 [Seata AT + PostgreSQL 订单与库存实验](../../labs/seata-at-jdbc/README.md)，对照全局提交保留的订单，以及全局回滚后恢复的库存和撤销的订单。

## Open Policy Agent

OPA 用 Rego 根据输入求值。HTTP 网关在认证并查询业务数据后，将操作、角色和资源归属交给 OPA 的 Data API，再按返回的决策放行或拒绝。把策略与处理业务请求的代码分开，便于直接测试同仓库、跨仓库及默认拒绝的输入。[HTTP API 授权示例](https://www.openpolicyagent.org/docs/http-api-authorization) · [Data API](https://www.openpolicyagent.org/docs/rest-api#get-a-document-with-input)

运行 [OPA + Python 网关实验](../../labs/opa-shipment-authorization/README.md)，核对身份缺失、授权拒绝和策略服务不可用时的 HTTP 响应。

## SpiceDB

同时管理多个仓库和团队时，可用 SpiceDB 表达员工加入团队、团队获授仓库权限的关系，再按员工、操作与仓库调用 `CheckPermission`。运行 [SpiceDB 仓库权限实验](../../labs/spicedb-warehouse-permissions/README.md)，对照同仓和跨仓的读写权限，并在删除团队成员关系后做完全一致的复查。[SpiceDB Schema](https://authzed.com/docs/spicedb/concepts/schema) · [一致性](https://authzed.com/docs/spicedb/concepts/consistency)

## JDK Phaser

一个进程内动态登记盘点分片，等已登记分片结束后仍要检查每个结果。运行 [JDK Phaser 盘点汇总](../../labs/jdk-phaser-inventory-report/README.md)，核对任务退出、失败不发布和空批。

## JDK StampedLock

同一 JVM 里用写锁更新多个缓存字段；读者复制后校验，再按需用读锁重读。[库存展示快照](../../labs/jdk-stamped-stock-snapshot/README.md)确定性地复现实例缓存混读和正确结果。

## JDK Mac

回调入口先按协议对原始字节验签，再解析业务载荷。运行 [JDK HmacSHA256 发货回调](../../labs/jdk-mac-shipment-callback/README.md)，核对字节差异、时间窗和重复回调仍需业务幂等的边界。

## PyJWT

轮换查询服务的签名公钥时，先让查询端信新旧两把公钥，再让签发端切换。运行 [仓库订单查询轮换](../../labs/pyjwt-warehouse-key-rotation/README.md)，验证阶段性接受、旧钥退役和权限边界。

## Spring Security

同一个发货方法既需要操作权限也需要校验目标仓库时，可开启 `@EnableMethodSecurity`，通过 Spring 管理的代理对象调用带 `@PreAuthorize` 的方法。运行 [Spring Security 仓库方法授权](../../labs/spring-security-warehouse-method/README.md)，验证授权发货，以及权限不足、跨仓和缺少认证时状态未变化。[Spring Security 方法授权](https://docs.spring.io/spring-security/reference/servlet/authorization/method-security.html)

## OpenBao

服务需要短期数据库凭据时，可让 OpenBao 根据应用令牌签发带租约的账号。PostgreSQL 固定业务角色承载权限，临时登录角色只得到查询所需权限。运行 [OpenBao + PostgreSQL 只读凭据](../../labs/openbao-postgres-credentials/README.md)，分别验证应用权限、数据库读写限制、撤销后的新连接，以及已经认证的连接。[动态数据库凭据](https://openbao.org/docs/secrets/databases/)

## OpenTelemetry

[下游父采样与有效 Trace ID](../../labs/otel-java-parent-sampling-warehouse/README.md)实测 W3C 采样标记控制 ParentBased SDK 子跨度是否记录并导出。

短时任务使用 [SDK 刷出与关闭](../../labs/otel-shipment-export-flush/README.md)，核对主动刷出只涵盖已结束 Span，SDK 完成不等于后端持久化。

- **常用功能**：采集和导出追踪、指标、日志。可先用 Java Agent 自动接入常用框架，再按需用 API 增加业务 span 或指标。
- **最小接入**：启动应用时传入 `-javaagent`，设置 `OTEL_SERVICE_NAME`，选择 OTLP 导出协议和接收端。使用 Collector 时，配置 receiver、processor 和 exporter，并把它们接入对应信号的 pipeline。 [Java Agent 快速开始](https://opentelemetry.io/docs/zero-code/java/agent/getting-started/) · [Collector 配置](https://opentelemetry.io/docs/collector/configuration/)
- **验证**：发一次跨服务调用，检查上下游 trace 是否关联，检查对应指标和日志是否到达预定接收端。短暂关闭接收端，观察导出队列、重试和丢弃。采样和进程内缓冲会影响信号的完整性。

用 JDK `HttpClient` 调库存且需要手动接入追踪时，在发出请求前由 Java SDK 将 CLIENT span 的上下文写入 `traceparent`，接收端提取后建 SERVER span。 [跨 HTTP 传播实验](../../labs/otel-java-http-propagation/README.md)核对实际请求头、两侧 Trace ID、父 span ID，以及请求头缺失或无效时的行为。

[Collector 搭配 Grafana Tempo 实验](../../labs/otel-collector-tempo/README.md)实测 OTLP/HTTP 接收、OTLP/gRPC 导出，以及按 Trace ID 读回父子 span。

用 Collector 的 `tail_sampling` 等待同一 Trace 的跨度后再决定是否导出。运行 [尾采样实验](../../labs/otel-tail-sampling-errors/README.md)，核对迟到的承运商错误跨度让成功的入口跨度一起保留。多 Collector 实例部署时，按 Trace ID 把同一链路的跨度路由到同一采样实例。

### 将一个处理批次关联到多个生产链路

批处理消费者可以从每条消息的 `traceparent` 提取各自上下文，为批次独立创建消费 Span，并对有效来源分别添加 Link。运行 [OpenTelemetry Java 发货 Span Links](../../labs/otel-shipment-batch-span-links/README.md)，核对一条新消费 trace、两个真实 Span ID 与缺少来源时的行为。[OpenTelemetry Span Links](https://opentelemetry.io/docs/specs/otel/trace/data-model/#links)

### 将链路上下文传入复用的 Java 线程

在线程池提交时包装当前 Context；任务结束后须恢复原线程状态。运行 [OpenTelemetry Java 执行器传播](../../labs/otel-executor-shipment-context/README.md)，核对两个独立父链路和失败后的复用。


### 将发货指标增量转换为累计值

如果上报端每次发送最近周期的单调增量，而接收端使用累计计数，可用 Collector Contrib `delta_to_cumulative` 在同一处理实例内累计同一指标流。运行 [Collector 增量转累计](../../labs/otel-delta-to-cumulative/README.md)，核对连续上报的实际累计值与指标点时间。[OpenTelemetry 数据模型](https://opentelemetry.io/docs/specs/otel/metrics/data-model/)

## Dropwizard Metrics

装箱服务每完成一批，可用 `Histogram` 更新该批件数，并通过 `SlidingTimeWindowArrayReservoir` 查看最近窗口的分布。同时读 `Histogram.getCount()` 获取累计批次数。运行 [Dropwizard Metrics 装箱窗口](../../labs/dropwizard-rolling-packing-metrics/README.md)，核对早期峰值移出窗口、空窗及下一批到达后的样本。[Dropwizard Metrics Core](https://metrics.dropwizard.io/5.0.0/manual/core/)

## Micrometer

Micrometer 在 Java 应用内记录指标，通过 `MeterRegistry` 将计数、计时和状态交给不同的监控后端。Spring Boot 自动配置注册表。接入时可用 `Counter` 记录发生次数，用 `Timer` 同时记录操作次数、累计耗时和可选的直方图桶。检查结果可以作标签，订单或用户 ID 适合保留在日志和追踪中。[Micrometer 概念](https://docs.micrometer.io/micrometer/reference/concepts.html) · [Spring Boot 指标配置](https://docs.spring.io/spring-boot/3.5/reference/actuator/metrics.html)

运行 [Actuator + Prometheus 发货耗时实验](../../labs/micrometer-actuator-timer/README.md)，核对通过、拒绝及超过 50 毫秒的检查次数。

指标标签要控制系列数量时，可用 `MeterFilter.maximumAllowableTags` 限制特定前缀的标签值数量。运行 [Micrometer + Prometheus 标签上限](../../labs/micrometer-prometheus-tag-budget/README.md)，通过实际抓取内容确认第四个仓库未增加发货计数序列，而既有仓库仍正常计数。[Micrometer Meter Filter](https://docs.micrometer.io/micrometer/reference/concepts/meter-filters.html)

## Prometheus

[发货 P95 与 250 毫秒目标](../scenarios/shipment-latency-slo.md)比较按桶汇总和共同阈值。[经典桶示例](../../labs/prometheus-shipment-p95-bucket-merge/README.md)含分仓百分位和缺桶时暂停显示达标率的真实抓取。遇到[东仓换机但在线数没变](../scenarios/shipment-latency-slo.md#roster-handoff)，先读[独立名单、旧样本退出与恢复实测](../../labs/prometheus-shipment-p95-bucket-merge/README.md#roster-handoff)。 经典与原生直方图并行时，另用[共同达标与总次数](../scenarios/shipment-latency-slo.md#mixed-histogram-threshold)。

采集 Spring Boot 应用的 JVM 指标，见 [Actuator 搭配 Prometheus](release-tools.md#搭配-prometheus-采集应用指标)。下方告警规则实验使用官方镜像 `prom/prometheus:v3.16.0` 中的 `promtool` 直接注入样本，无需启动应用或 Prometheus 服务端。[3.16.0 发布记录](https://github.com/prometheus/prometheus/releases/tag/v3.16.0)

| 3.16.0 主要功能 | 教程状态 |
| --- | --- |
| 指标抓取、目标发现与重标记 | **联调实测** · [抓取 Actuator 静态目标](../../labs/micrometer-actuator-timer/README.md)。服务发现与重标记见 [配置参考](https://prometheus.io/docs/prometheus/latest/configuration/configuration/)。 |
| PromQL 与 HTTP 查询 API | **联调实测** · [查询 Timer 累计次数和耗时桶](../../labs/micrometer-actuator-timer/README.md#从指标回答业务问题)。 |
| 记录规则 | **本机实测** · [按请求量计算各仓成功率](#记录按请求量加权的发货成功率)。 |
| 告警规则与 Alertmanager 对接 | **联调实测**。[合并订单服务触发与恢复通知](../../labs/alertmanager-webhook/README.md)。 |
| 规则语法检查与告警单元测试 | 已有教程。[测试订单服务抓取失败告警](#测试订单服务抓取失败告警) |
| 本地时序存储、远程读写与联邦 | 待补。按部署需求设置本地保留策略、对接远程存储或从其他 Prometheus 抓取选定序列。 |

### 用 Go 客户端兼容原生和经典直方图

Go 报价服务可以在一个 Prometheus Histogram 同时配置经典桶和原生稀疏桶。运行 [Prometheus Go Client 报价延迟](../../labs/prometheus-go-native-quote-histogram/README.md)，实测通过 HTTP 协商读取文本和 Protobuf，两边使用同一组观测值。 [原生直方图抓取配置](https://prometheus.io/docs/specs/native_histograms/#scrape-configuration)

### 记录按请求量加权的发货成功率

发货看板从 99% 升到 100% 时，先查[按请求量加权与采集完整性](../scenarios/shipment-success-ratio.md)。即使抓取返回 200，也可能漏了失败分类。[本地抓取实验](../../labs/prometheus-shipment-ratio-coverage/README.md)核对单仓漏报、补报后等待和再次漏报。失败值仍在上报却没有增长时，参阅[发货完成数与结果分类核对](../scenarios/shipment-success-ratio.md#counter-freeze)。多个集群都有同名进程时，按[集群和仓隔离发货比例](../scenarios/shipment-success-ratio.md#cluster-ratio)，对照[漏标集群的停显与恢复](../../labs/prometheus-shipment-ratio-coverage/README.md#cluster-ratio)。漏登或缩容时，先查[窗口内名单外的进程](../scenarios/shipment-success-ratio.md#roster-window)，再按[名单抓取和恢复步骤](../../labs/prometheus-shipment-ratio-coverage/README.md#roster-window)判断能否展示。需要同仓合计时，先核实[独立路由范围](../scenarios/shipment-success-ratio.md#rollup)，用[合计实验](../../labs/prometheus-shipment-ratio-coverage/README.md#rollup)区分一侧空闲和整侧漏登。

[发货分类曾出现非法值](../scenarios/shipment-success-ratio.md#counter-values)时，即使抓取成功也要核对整个窗口。[诊断查询与实抓](../../labs/prometheus-shipment-ratio-coverage/README.md#counter-values)区分计数坏值、合法归零与恢复。 同仓进程在名单和抓取目标里一起消失时，查[独立派工记录与成功率](../scenarios/shipment-success-ratio.md#duty)。

先按每条 Counter 取速率，再按仓汇总分子与分母，避免用 Pod 比率平均值。[发货成功率记录规则](../../labs/prometheus-shipment-success-recording/README.md)用真实 promtool 核对 99%、全失败和无流量。

### 区分仓库积压为零和未上报

[清单换实例后缺报告警重新等待](../scenarios/shipment-reconciliation-freshness.md#roster-switch)时，先看告警身份是否带上采集来源。预期 Worker 确实上报 0 时不算缺失；没有业务样本时显式标记未知。运行 [Prometheus 仓库积压缺失告警](../../labs/prometheus-warehouse-missing-metric/README.md)，核对等待、触发和恢复。[负数和重复上报](../scenarios/shipment-reconciliation-freshness.md#queue-depth)应另标未知。

[短时发货对账任务](../scenarios/shipment-reconciliation-freshness.md)退出后，网关仍会提供上次的值。用[真实抓取与告警](../../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness)区分业务时间过期、单仓缺报和网关停机。

### 测试订单服务抓取失败告警

**适用场景**　订单服务偶发一次抓取失败时，希望等失败持续两分钟再触发告警。上线规则前，用固定样本检查等待时间、恢复行为以及告警标签和文案。这里的 `up` 表示 Prometheus 对已配置目标的抓取结果。目标从服务发现中消失时，序列可能缺失。固定名单请看[订单服务少一台却没有告警](../scenarios/order-service-monitoring.md#orders-coverage)，实测从文件发现中移除实例、重新加入后返回 503 和恢复成功。名单会增撤时另看[动态预期名单与覆盖告警](../scenarios/order-service-monitoring.md#dynamic-roster)。若接口一直返回 200 却不更新，先查[订单名单的核验时间和完整性](../scenarios/order-service-monitoring.md#roster-snapshot)，再判断缺哪台。若生产和预发共用监控，按[环境与实例名](../scenarios/order-service-monitoring.md#roster-environment)同时匹配，防止预发成功掩盖生产缺失。若生产内部跨集群重名，按[环境、集群、实例核对名单与抓取地址](../scenarios/order-service-monitoring.md#roster-cluster)，确认滚动换址后只剩一个成功地址。

**接入步骤**　准备可运行 Linux 容器的 Docker。从仓库根目录使用 [规则文件](../../labs/prometheus-rules/alerts.yml)和[测试文件](../../labs/prometheus-rules/alerts.test.yml)。规则选择 `job="orders"` 的实例，`up == 0` 持续满足 `for: 2m` 后进入 firing。测试每分钟提供一个样本并评估一次规则。接入运行中的 3.16.0 服务端时，将规则文件加入 `prometheus.yml` 的 `rule_files`，并确认抓取任务名和评估间隔符合预期。

**验证方法**　从仓库根目录运行以下命令。首次运行时 Docker 需要取得指定镜像。规则目录以只读方式挂载，容器内无需网络、Prometheus 服务进程或 Alertmanager。

```bash
docker run --rm --network none --entrypoint /bin/promtool \
  --mount "type=bind,source=$PWD/labs/prometheus-rules,target=/lab,readonly" \
  --workdir /lab prom/prometheus:v3.16.0 check rules alerts.yml

docker run --rm --network none --entrypoint /bin/promtool \
  --mount "type=bind,source=$PWD/labs/prometheus-rules,target=/lab,readonly" \
  --workdir /lab prom/prometheus:v3.16.0 test rules alerts.test.yml
```

| 模拟时间 | `up` | 预期 |
| --- | --- | --- |
| 0m | 1 | 抓取正常，无 firing 告警 |
| 1m、2m | 0 | 等待持续时间达标，无 firing 告警 |
| 3m | 0 | 一个 firing 告警，匹配测试文件中的实例、级别和摘要 |
| 4m | 1 | 抓取恢复，无 firing 告警 |

`alert_rule_test` 断言 firing 告警。空列表表示当时没有 firing 告警，等待阶段的断言可发现提前触发。通知路由和接收端送达需在 Alertmanager 中另行验证。

**实测记录**　2026-11-23 在 macOS arm64、Docker Engine 27.3.1 上使用 Linux arm64 镜像运行上述两条命令，实测命令增加了 `--pull=never` 以复用本机镜像。两条命令均以状态码 0 退出，语法检查显示 `SUCCESS: 1 rules found`，规则测试显示 `SUCCESS`，五个时间点的断言全部通过。

**官方文档**　[3.16.0 告警规则](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/alerting_rules.md) · [3.16.0 规则单元测试](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/configuration/unit_testing_rules.md)

**扩展验证**　[完整实验文档](../../labs/prometheus-rules/README.md)补充了短暂故障不触发、中途恢复后重新等待，以及健康实例和其他 job 的筛选对照。测试还查询 `ALERTS`，明确断言 `2m` pending、`3m` firing、`4m` 解除。运行 `sh labs/prometheus-rules/verify.sh` 可一次完成版本输出、五套规则检查和对应样本测试，CI 使用同一入口。回环抓取需按场景页另行运行。

### 给已触发的积压规则设置短暂保持

`for` 和 `keep_firing_for` 分别负责首次触发与随后短暂掉出，采集缺失仍须另监控。[实测：已触发的积压告警保留](../../labs/prometheus-backlog-firing-hold/README.md)。

## Python asyncio.Queue

用 [对账有界队列](../../labs/asyncio-shipment-queue-ack/README.md)核对 task_done 的计数、等待结束和业务成功是不同状态。

## Python asyncio.TaskGroup

同一业务批次统一等待和取消，失败后等待同组协程收尾。[实测：两个仓库导出影响旧报表吗](../../labs/python-taskgroup-warehouse-export/README.md)。

## JDK SubmissionPublisher

为同进程订阅者提供各自的缓冲。发布返回负数只说明部分订阅者没收到，不能盲重试整次广播。[实测：库存视图局部丢失](../../labs/jdk-submissionpublisher-partial-delivery/README.md)。

## JDK Semaphore

用许可守住单进程并发资源，零等待探测的不同 API 不同等遵守公平队列。[实测：导出资源许可](../../labs/jdk-fair-export-semaphore/README.md)。

## JDK ThreadPoolExecutor

订单导出使用独立、有界工作队列；在接口受理处用 `AbortPolicy` 明确处理满载和停机拒绝。运行 [JDK 有界订单导出](../../labs/jdk-bounded-order-export/README.md)，对照 `CallerRunsPolicy` 满载转移到提交线程，以及停机后不完成的 Future。[JDK 21 API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.html)

[发货导出强停与未启动任务](../scenarios/shipment-export-filter.md#jdk-forced-stop-pending)：接收 shutdownNow 返回项，显式结束对应 Future；另查已运行任务。

## JDK ExecutorCompletionService

导出协调线程先看完成的仓库分片，出错就保留旧版，完整核对后才发布。[实测：完成顺序与迟到分片](../../labs/jdk-completion-warehouse-result/README.md)。

## JDK CompletableFuture

[隔离结算询价的慢超时回调](../../labs/jdk-quote-timeout-callback/README.md)：不在定时线程同步写审计，保护其他独立请求的预算。

[搭配 ConcurrentHashMap 清理在途询价](../../labs/jdk-quote-flight-ownership/README.md)：上游截止后另起一轮，旧回包须按原 Future 条件删除，不能删新一轮。

[首个有效承运商报价](../../labs/jdk-first-valid-carrier-quote/README.md)：区分 anyOf 的首个完成和首个已校验成功；失败的线路不拦备用报价。

合并查价时不要在共享 future 上直接设置单次请求超时；给各调用方副本，再独立设置预算。运行 [JDK 共享报价超时隔离](../../labs/jdk-shared-quote-deadline/README.md)，对照一方超时、取消和其他等待者拿到报价。
