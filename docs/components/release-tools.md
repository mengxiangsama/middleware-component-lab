# 发布、探针与 SQL 变更工具

## Kubernetes Deployment

- **常用功能**。Deployment 的 `RollingUpdate` 分批创建新 Pod、缩减旧 Pod。`maxSurge` 控制可超出期望副本数的额外副本，`maxUnavailable` 控制滚动期间允许不可用的副本数。`minReadySeconds` 控制新 Pod 持续就绪多久后才计为可用。 [Deployment 滚动更新](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#rolling-update-deployment)
- **最小接入**。在测试命名空间给应用设好 Service 和 readiness，更新 Pod 模板的镜像标签后用 `kubectl rollout status deployment/demo` 观察进度。发布异常时用 `kubectl describe deployment demo` 和 Pod 事件排查。保留有用的修订时，可用 `kubectl rollout undo deployment/demo` 回到上一修订。 [查看发布状态与回滚](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- **验证**。保持连续请求，发布慢启动版本和无法就绪的版本。检查 ready 副本、请求错误率以及回滚完成后的实际镜像。Pod 退出期间还应核对负载均衡停止送流与应用完成在途请求的时间。 [Pod 停止流程](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination)

## Kubernetes Probes

下面的字段放在容器条目下，示例假定应用在名为 `http` 的容器端口提供 `/livez` 和 `/readyz`。按应用的实际冷启动时间、调用时延和重试阈值调整示例数值。探针也支持 TCP、exec 或 gRPC 检查，按集群版本及应用协议选择。 [官方探针配置](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)

```yaml
startupProbe:
  httpGet: {path: /livez, port: http}
  periodSeconds: 5
  failureThreshold: 24
readinessProbe:
  httpGet: {path: /readyz, port: http}
  periodSeconds: 5
livenessProbe:
  httpGet: {path: /livez, port: http}
  periodSeconds: 10
```

| 探针 | 检查什么 | 连续失败达到阈值 |
| --- | --- | --- |
| `startupProbe` | 应用是否完成启动。成功前 Kubernetes 暂不执行其他两类探针 | 重启容器 |
| `readinessProbe` | 应用当前能否接收 Service 流量 | Pod 标为未就绪，退出正常的 Service 路由，进程继续运行 |
| `livenessProbe` | 进程是否进入只能重启来恢复的状态 | 重启容器 |

**验证**。延长冷启动，检查 startup 探针期间容器没有被过早重启。分别让 readiness 与 liveness 失败，核对 EndpointSlice 就绪状态和重启计数。liveness 使用应用自身状态，避免共享数据库或缓存抖动同时重启所有实例。 [探针触发行为](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)

如果应用使用 gRPC，可复用同一个数字端口，并用 `service` 区分就绪和存活检查。运行 [gRPC Java 与官方 CLI 探针](../../labs/grpc-health-probe/README.md) 核对 Health RPC，在部署时使用[内建 gRPC 探针配置](../../labs/grpc-health-probe/README.md#搭配-kubernetes-探针)。

## Spring Boot

Spring Boot 用 starter 集中接入数据源等基础设施，通过自动配置完成应用初始化。应用配置 JDBC 数据源时，可让 Flyway 在启动阶段检查迁移历史并执行版本化 SQL。需要让新版应用就绪后能直接读取升级过的订单表时，见 [搭配 Flyway 启动时迁移](#搭配-spring-boot-启动时迁移)。[Spring Boot 启动说明](https://docs.spring.io/spring-boot/3.5/reference/features/spring-application.html)。

定时任务也能使用 Spring Boot 配好的数据源。见 [搭配 Quartz 用 JDBC 保存并恢复对账任务](scheduling.md#搭配-spring-boot-用-jdbc-恢复错过的触发)。

旧客户端需要继续读原订单字段时，见 [Spring MVC 订单 API 版本实验](../../labs/spring-mvc-api-version/README.md)，用 Spring Boot 4 的版本头配置保留旧版默认响应。

## Spring Boot Actuator

- **常用功能**。Actuator 可暴露 `/actuator/health/liveness` 与 `/actuator/health/readiness`。在 Kubernetes 之外验证时可用 `management.endpoint.health.probes.enabled=true` 启用。若管理端口独立，设置 `management.endpoint.health.probes.add-additional-paths=true` 可在主服务端口加 `/livez` 与 `/readyz`，用实际承载请求的端口做检查。 [Actuator 探针](https://docs.spring.io/spring-boot/3.5/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes)
- **优雅停机**。按版本确认 `server.shutdown=graceful`，用 `spring.lifecycle.timeout-per-shutdown-phase` 设置生命周期阶段的等待上限。容器需把 SIGTERM 送到 Java 进程，终止宽限期包含 `preStop` 和应用退出所需时间。 [Spring Boot 优雅停机](https://docs.spring.io/spring-boot/3.5/reference/web/graceful-shutdown.html) · [Pod 停止流程](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination)
- **验证**。测试环境发起一个耗时请求后发送 SIGTERM。观察就绪状态、后续请求、在途请求和实际退出时间。消息消费者、后台执行器及长连接分别核对其关闭行为。

运行 [Spring Boot + Actuator 发货排空](../../labs/spring-boot-shipment-drain/README.md)，先核对就绪 503、存活 200，再观察 Tomcat 关闭新连接与原 HTTP 请求正常返回。

### 搭配 Kubernetes 使用 HTTP 探针

用同一个健康状态同时决定是否摘流和是否重启，可能导致暂时不接流量的实例反复重启。Actuator 提供两个独立的 HTTP 端点，Kubernetes 分别据此判断是否给 Pod 分发流量以及是否重启容器。

在 Spring Boot 应用的 Maven 依赖里加入以下 starter。项目使用 Spring Boot 父 POM 或 BOM 时，版本由它管理。[官方依赖说明](https://docs.spring.io/spring-boot/3.5/reference/actuator/enabling.html)。

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-actuator</artifactId>
</dependency>
```

在 `application.yml` 启用探针，本地也能验证。

```yaml
management:
  endpoint:
    health:
      probes:
        enabled: true
```

将存活检查设为 `/actuator/health/liveness`，就绪检查设为 `/actuator/health/readiness`。端口填写容器内实际提供 Actuator 的端口。仓库根项目默认用主服务端口 `8088`，如果服务配置为 `8085`，两个探针就填 `8085`。探测超时、间隔和失败阈值由部署平台配置。

运行 `./mvnw -B -Dtest=ActuatorEndpointsTest test` 实测两条 HTTP 路径。正常时都返回 200，拒绝流量时 readiness 返回 503 而 liveness 仍为 200，存活状态异常时 liveness 返回 503。实验隔离 RocketMQ，验证范围是应用 HTTP 端点。实际摘流与重启要在目标 Kubernetes 环境核对。[运行方法](../../README.md#actuator-健康探针) · [官方探针配置](https://docs.spring.io/spring-boot/3.5/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes)。

### 把仓库依赖加入就绪组

发货接口需要库存服务才能接请求时，注册专用 `HealthIndicator`，并把 `warehouse` 与 `readinessState` 一起放入 readiness 组，liveness 继续检查进程状态。运行 [Actuator 仓库依赖就绪检查](../../labs/actuator-warehouse-readiness/README.md)，核对上游从 200 到 503 再恢复时的两个实际 HTTP 探针。[Spring Boot Actuator 健康组](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health.groups)

### 搭配 Prometheus 采集应用指标

排查订单服务的 JVM 内存变化时，Micrometer 在应用进程里收集指标，Actuator 提供 HTTP 接口供人工查看，Prometheus 则按间隔抓取指标以便查询历史趋势。

1. 在 Actuator 依赖之外加入 `io.micrometer:micrometer-registry-prometheus`。根项目由 Spring Boot 管理其版本。
2. 用 `management.endpoints.web.exposure.include=health,info,metrics,prometheus` 明确开放这四类端点。示例显式设置 `management.prometheus.metrics.export.enabled=true` 启用导出，并通过 `info.app.name` 提供应用名。
3. 在 Prometheus 的 `scrape_configs` 配置应用地址及指标路径。以下地址适用于两者都运行在同一台机器、且 Prometheus 不在独立容器内的情况。

```yaml
scrape_configs:
  - job_name: orders
    metrics_path: /actuator/prometheus
    static_configs:
      - targets: ["127.0.0.1:8088"]
```

应用侧测试读取 `/actuator/metrics/jvm.memory.used` 和 `/actuator/prometheus`，分别核对 JSON 读数和 `jvm_memory_used_bytes` 指标。接入 Prometheus 服务端后，可用 `up{job="orders"}` 确认抓取，再查询 `jvm_memory_used_bytes{job="orders"}`。[本地验证命令](../../README.md#应用信息和指标) · [Spring Boot 的 Prometheus 指标导出](https://docs.spring.io/spring-boot/3.5/reference/actuator/metrics.html#actuator.metrics.export.prometheus)。

应用需要记录发货资格检查的耗时时，增加 Micrometer 的业务 Timer，按检查结果导出累计桶，再由 Prometheus 抓取。实验同时验证应用导出、实际抓取和即时查询。[发货耗时实验](../../labs/micrometer-actuator-timer/README.md)

## Micronaut

Java 报价服务可以用 `@EachProperty` 将 `shipping.carriers` 下的子配置分别绑定，再用 `@EachBean` 为每家承运商自动建立按名称查找的客户端。运行 [Micronaut 承运商配置](../../labs/micronaut-carrier-quote-config/README.md)，用 JDK 25 核对不同费率、默认值和某组缺失必填键时的行为。[Micronaut 配置指南](https://docs.micronaut.io/5.2.x/core/)

## fsnotify

Go 发货 Worker 在本地运行时，可以用 fsnotify 监听配置文件的父目录。写入方先创建临时文件再用 Rename 替换目标，监听方收到目标路径事件后重读、校验并发布新配置。运行 [fsnotify 配置热加载](../../labs/fsnotify-worker-config-reload/README.md)，核对有效更新、无效 JSON 保留旧值及下一次更正生效。[fsnotify 文件监听建议](https://pkg.go.dev/github.com/fsnotify/fsnotify#hdr-Watching_a_file_doesn_t_work_well)

## Apache Commons Configuration

多个仓区共用发货默认参数时，可以让 Java Worker 用 `CompositeConfiguration` 先加载仓区文件，再加载默认层。运行 [Commons Configuration 发货参数](../../labs/commons-configuration-warehouse-overrides/README.md)，核对批量大小、共享超时、跨文件变量展开，以及非法高优先级值的转换错误。 [配置覆盖顺序](https://commons.apache.org/proper/commons-configuration/userguide/howto_compositeconfiguration.html)

**发货参数热更新**：运行 [Commons Configuration 快照重载](../../labs/commons-configuration-dispatch-reload/README.md)，核对无变化、拒绝预算异常、恢复和在途批次保留旧值。

<a id="coupon-toml"></a>
## Python tomllib

金额阈值从配置直接读成 Decimal，校验整分后再生效，坏配置保留旧值。[实测：TOML 优惠券阈值](../../labs/tomllib-coupon-cent-config/README.md)。重启时配置文件可能回退，见[SQLite 恢复已接受的券规则](../scenarios/coupon-scoped-threshold.md#preview-restart)。同时变更适用商品时，见[限品券一次预览只读一版](../scenarios/coupon-scoped-threshold.md#scoped-preview)。同一行重复拼入时，见[限品券预览按行号核对](../scenarios/coupon-scoped-threshold.md#cart-line-id)。

## PyYAML

修好文件仍沿用旧配额时，查[错误标签中断重载](../scenarios/warehouse-quota-reload.md#tag-reload)。仓库配额配置应先[核对仓库名和额度的节点类型](../scenarios/warehouse-quota-reload.md#quota-scalar)，在 YAML 构建映射时拒绝重复键，再做业务类型校验。运行 [PyYAML 仓库额度检查](../../labs/pyyaml-warehouse-quota/README.md)，对照静默覆盖和拒绝后保留旧额度。 [单份拣货配置核对设备上限](../scenarios/warehouse-quota-reload.md#single-file-capacity)。

[同版配额有两份不同内容](../scenarios/warehouse-quota-reload.md#concurrent-publishers)时，把两仓文件按版本和摘要分目录，再由批准键选版。见[目录交付与竞争切换](../../labs/pyyaml-warehouse-quota/README.md#concurrent-publishers)。同一份 YAML 可能被多人提交，按[独立发布号](../scenarios/warehouse-quota-reload.md#publication-receipt)核对获批请求。

[两仓配额分开更新](../scenarios/warehouse-quota-reload.md#yaml-file-release)时，先核对发布清单和各仓摘要，再让同一次拣货固定读取一份快照。见[多线程重载和中断恢复实测](../../labs/pyyaml-warehouse-quota/README.md#yaml-file-release)。仅 YAML 回退时查[独立 etcd 批准记录](../scenarios/warehouse-quota-reload.md#etcd-picking-admission)。etcd 也回档时查[独立账与快照恢复](../scenarios/warehouse-quota-reload.md#snapshot-recovery)。

YAML 别名可共享嵌套对象。运行 [PyYAML 仓级运行状态隔离](../../labs/pyyaml-warehouse-runtime-isolation/README.md)，核对直接修改、浅拷贝和逐仓深拷贝。

## SnakeYAML Engine

配置承运线路时显式选 YAML 1.2 Core Schema，再按业务规则核对文本编号和布尔开关。运行 [SnakeYAML Engine 路由类型实验](../../labs/snakeyaml-warehouse-route-types/README.md)，确认前导零、`on` 字符串、未知字段和重复键。

## Pydantic Settings

Python 发货 Worker 可用 `BaseSettings` 统一读取本地 dotenv、部署环境变量和挂载的凭据文件。先声明参数类型和边界，再在启动消费循环前完成一次加载。运行 [Pydantic Settings 发货配置](../../labs/pydantic-settings-shipment-worker/README.md)，核对部署变量覆盖部分嵌套键，以及无效配置和缺少凭据时的启动校验。[Pydantic Settings 配置来源](https://pydantic.dev/docs/validation/latest/concepts/pydantic_settings/)

## OpenFeature 与 flagd

OpenFeature 提供类型化功能开关 API，应用在请求上下文中传入业务条件，并提供失败时的默认值。flagd provider 把求值交给 flagd。flagd 按规则选择变体并返回原因，便于核对试点范围。[OpenFeature Go SDK](https://openfeature.dev/docs/reference/sdks/server/go/) · [flagd 规则定义](https://flagd.dev/reference/flag-definitions/)

运行 [Go 结算服务按门店灰度](../../labs/openfeature-flagd/README.md)，核对同一个客户在不同门店看到的运费预估版本，以及旗标不存在时的稳定行为。

## Grafana k6

Grafana k6 用 JavaScript 定义请求场景，调度虚拟用户发送实际请求，再汇总 HTTP 指标和业务检查结果。发布前可以给候选 API 设置 `http_req_failed`、`checks` 和最少完成迭代数阈值，让流水线按退出状态决定是否继续。给业务检查准备结果已知的测试数据，便于判断出错的是接口响应还是业务结果。[k6 运行阈值](https://grafana.com/docs/k6/latest/using-k6/thresholds/)

运行 [k6 + HTTP 库存 API](../../labs/k6-http-release-gate/README.md)，对照稳定版与含 503 的候选版，核对请求数、错误率和退出码。上线后的业务指标采集可参考 [Actuator + Prometheus](#搭配-prometheus-采集应用指标)。

## Argo Rollouts

- **灰度发布**。安装控制器与 CRD，使用 `Rollout` 的 `strategy.canary` 设置分步发布。下例在 10% 步骤暂停，检查后执行 `kubectl argo rollouts promote demo`，或用 `kubectl argo rollouts abort demo` 停止此次灰度。仅用副本数时，权重按副本比例近似。需要请求级流量控制时配置 stable/canary Service 和受支持的 `trafficRouting`。 [Canary 策略](https://argoproj.github.io/argo-rollouts/features/canary/) · [快速开始与操作](https://argoproj.github.io/argo-rollouts/getting-started/)

```yaml
strategy:
  canary:
    steps:
      - setWeight: 10
      - pause: {}
```

- **指标验证**。先通过响应中的版本标识抽查目标权重是否反映到实际请求。需要自动判定时，用 `AnalysisTemplate` 查询新版本错误率、延迟或其他指标，在测试中分别触发通过、失败和数据缺失，并核对暂停、晋级、中止后的真实流量。中止后核对稳定版本路由，另行检查镜像、配置和数据库实际状态。 [AnalysisRun 与判定条件](https://argoproj.github.io/argo-rollouts/features/analysis/)

## Flyway

Flyway 管理数据库结构的版本化变更，适合将建表、加列等脚本随应用版本发布并追踪执行记录。独立实验使用 `flyway-core` 11.8.2 和文件模式的 H2 2.3.232。接入其他数据库时，按目标库版本选用对应的 Flyway 数据库模块和 JDBC 驱动。

| 功能 | 教程状态 |
| --- | --- |
| 版本化 SQL 迁移和历史记录（`migrate`、`info`） | 已有教程 · [订单表版本化迁移与校验](#订单表版本化迁移与校验) |
| 已应用迁移校验（`validate`） | 已有教程 · [订单表版本化迁移与校验](#订单表版本化迁移与校验) |
| 应用启动时自动迁移和失败阻断 | 联调实测 · [搭配 Spring Boot 启动时迁移](#搭配-spring-boot-启动时迁移) |
| 可重复迁移（`R__` 脚本） | 待补 |
| Java 迁移与生命周期回调 | 待补 |
| 将现有数据库纳入版本管理（`baseline`） | 待补 |
| 修复迁移历史记录（`repair`） | 待补 |
| 清理受管 schema 中的对象（`clean`） | 待补 |

### 订单表版本化迁移与校验

**适用场景**。已有订单表和订单数据，新版服务需要新增状态列。在各环境按相同的顺序应用 SQL，并在部署检查中发现已经执行的脚本被改写。此例从 Flyway 已管理的 V1 升级到 V2，新增列的默认值设为 `PENDING`。实际发布前需确认默认值符合历史数据语义，并在目标数据库上验证 DDL 的锁和事务行为。

**接入步骤**

1. 使用 Java 17+ 和仓库的 Maven Wrapper。实验依赖及版本见 [独立 POM](../../labs/flyway/pom.xml)，首次运行需下载 Maven 和依赖。
2. 迁移目录中放置 [V1 建表脚本](../../labs/flyway/src/test/resources/db/migration/V1__create_orders.sql) 和 [V2 加列脚本](../../labs/flyway/src/test/resources/db/migration/V2__add_order_status.sql)。文件名采用 `V<版本>__<描述>.sql`。在 JDBC 客户端中配置数据源和脚本目录。

   ```java
   var config = Flyway.configure()
           .dataSource(url, "sa", "")
           .locations("filesystem:" + migrations);
   var flyway = config.load();
   flyway.migrate();
   flyway.validate();
   ```

   `url` 是指向隔离测试库的 `jdbc:h2:file:` URL，`migrations` 是脚本目录的绝对路径。Flyway 首次迁移会创建 `flyway_schema_history`。新增改动时保留已应用脚本，把变更放在后继版本中。
3. [实验代码](../../labs/flyway/src/test/java/io/github/flywaylab/OrderMigrationTest.java)用临时目录保存数据库和 SQL 副本。先将迁移目标设为 V1，插入订单 `101` 和金额 `19.90`，再将目标恢复为最新版本并执行迁移和校验。

**验证方法**。在仓库根目录执行以下命令。

```bash
./mvnw -B -f labs/flyway/pom.xml -Dtest=OrderMigrationTest test
```

| 操作 | 可观察结果 |
| --- | --- |
| 从 V1 升到 V2 | 执行 1 条迁移，当前版本为 `2`。查询结果仍只有订单 `101`，金额仍为 `19.90`，状态为 `PENDING`。 |
| 校验并重复迁移 | `validate()` 成功，重复 `migrate()` 执行 0 条迁移。 |
| 将已应用的 V2 副本中的默认值改为 `PAID` | `validate()` 抛出 `FlywayValidateException`，V2 的错误码为 `CHECKSUM_MISMATCH`。恢复脚本原文后校验通过。 |

**官方文档**

- [Flyway 11.8.2 Java API 源码](https://github.com/flyway/flyway/blob/flyway-11.8.2/flyway-core/src/main/java/org/flywaydb/core/Flyway.java)
- [版本化迁移规则](https://documentation.red-gate.com/flyway/flyway-concepts/migrations)
- [Migrate](https://documentation.red-gate.com/flyway/reference/commands/migrate)
- [Validate](https://documentation.red-gate.com/flyway/reference/commands/validate)
- [H2 驱动与 JDBC URL](https://documentation.red-gate.com/flyway/reference/database-driver-reference/h2)

### 搭配 Spring Boot 启动时迁移

新版订单服务使用新增的状态列时，[Spring Boot](#spring-boot) 先初始化数据源并调用 Flyway，Flyway 从 V1 升到 V2，业务层再用 JDBC 读取历史订单。如果已执行的 SQL 被改写，校验失败使应用启动中止。[接入配置与联调步骤](../../labs/flyway/README.md)。

发货报表视图可由 Flyway 的 `R__` 可重复迁移维护。使用 `CREATE OR REPLACE VIEW`，并由实际运行验证脚本内容变化触发重新应用。运行 [Flyway 可重复视图](../../labs/flyway-repeatable-report-view/README.md)，核对四次执行数量、视图结果和历史记录。[Flyway Repeatable Migrations](https://documentation.red-gate.com/fd/repeatable-migrations-273973335.html)

## Goose

SQLite 发货表的一次 SQL 迁移既要新增状态列又要回填已有记录时，可让 Goose 按同一个版本事务执行。运行 [Goose 发货迁移失败恢复](../../labs/goose-shipment-migration/README.md)，核对一条回填失败后列和版本记录回滚，以及修正后能按同一未完成版本继续。[Goose SQL 迁移](https://github.com/pressly/goose/tree/v3.30.2#sql-migrations)

## Liquibase

- **常用功能**。在 changelog 中用 changeset 管理变更。配置测试数据库和 changelog 后运行 `validate` 校验文件，`update-sql` 查看将执行的 SQL，`update` 应用并在 `DATABASECHANGELOG` 记录。changeset 通过 ID、作者和路径标识。 [update 命令](https://docs.liquibase.com/community/reference-guide-5-0/init-update-and-rollback-commands/update) · [validate 命令](https://docs.liquibase.com/community/reference-guide-5-0-3/database-inspection-change-tracking-and-utility-commands/validate)
- **验证**。在接近目标库版本的环境试跑迁移、核对数据与 changeset 记录，并对能回滚的 changeset 单独执行回滚演练。检查非事务 DDL 失败时数据库的实际结构。跨库持续同步的组件见 [SQL 数据同步](data-pipelines.md#sql-数据同步)。

### 仅在显式 demo 上下文写入样例发货单

本地与发布环境共用 changelog 时，把表结构和演示数据拆为不同 changeset。示例用 `contextFilter="@demo"` 要求显式提供 demo。运行 [Liquibase + H2 演示上下文](../../labs/liquibase-demo-context/README.md)，在空过滤条件、production 和重复 demo 下核对业务行与迁移表。[Liquibase 上下文](https://docs.liquibase.com/reference-guide/changelog-attributes/what-are-contexts)

### 搭配 H2 按标签回退订单表

订单表刚增加业务列时，可以先在 H2 演练回退。把旧表结构标记为 `orders-v1`，部署新列后用 `rollback-sql` 查看删列语句，再执行回退并检查旧行、表结构和 `DATABASECHANGELOG`。实验还会重跑更新，核对已应用的 changeset 是否被重复登记。[实验步骤和验证命令](../../labs/liquibase-rollback/README.md)。
