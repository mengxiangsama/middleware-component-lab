# 维护记录

## 2026-11-23 · Prometheus 告警的 pending 状态与等待重置

**检查范围与选题理由**　检查现有教程、组件目录和近期提交。近期 Redis 覆盖较多，RabbitMQ、NATS、Prometheus 等组件的可运行实验较少。发布前重新同步 `main`，发现 [`05bb714`](https://github.com/mengxiangsama/middleware-component-lab/commit/05bb7140a785da902b83dd7fe4e63d79cc14f4d8) 已加入 Prometheus 基础告警测试，因此本轮复用该实验，补充尚未覆盖的等待状态与重置行为。

| 组件 | 候选实用教程 | 本轮取舍 |
| --- | --- | --- |
| Prometheus | 显式 pending 断言、短暂故障与等待重置 | 本轮选择；已有 5 个基础告警断言，适合补足状态和边界验证 |
| RabbitMQ | 发布确认与 `mandatory` 不可路由返回 | 后续可用真实 Broker 对照两个结果 |
| NATS JetStream | 持久拉取消费者的确认超时、重投及恢复 | 后续需要真实服务端和客户端联调 |
| Liquibase | changeset 升级与回滚 | 近期刚补 Flyway 结构迁移，先补可观测性场景 |

**官方依据**　对照 [Prometheus 官方仓库](https://github.com/prometheus/prometheus)、[3.16.0 官方测试样例](https://github.com/prometheus/prometheus/blob/v3.16.0/cmd/promtool/testdata/unittest.yml)、[规则测试文档](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/)和[告警规则语义](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)。同时查阅了 RabbitMQ 的[发布确认教程](https://www.rabbitmq.com/tutorials/tutorial-seven-java)与[确认机制](https://www.rabbitmq.com/docs/confirms)，其发布与路由结果对照也是后续候选。

**本轮改动**　扩展 [Prometheus 实验](../labs/prometheus-rules/README.md)，保留原规则和原有五个告警时间点。增加两组故障样本、健康实例及其他 job 的筛选对照、三个显式状态断言，并提供完整教程和统一运行脚本。更新首页、组件目录和学习路线，增加独立的 GitHub Actions 规则验证 job。

**实测环境**　macOS 26.5 arm64，Docker Engine 27.3.1；容器内 `promtool 3.16.0`，平台 `linux/arm64`。镜像为 `prom/prometheus:v3.16.0`，拉取所得 RepoDigest 为 `sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06`。

| 验证 | 实际结果 |
| --- | --- |
| `sh labs/prometheus-rules/verify.sh` | 退出码 0；发现 1 条规则，三组样本全部成功 |
| 告警与状态断言 | 12 个告警断言、3 个 `ALERTS` 状态断言；持续故障于 `2m` pending、`3m` firing、`4m` 解除；健康实例和其他 job 不误报 |
| 故意改错的对照验证 | 仅在临时副本把 `for: 2m` 改为 `for: 1m`；语法检查仍退出 0，规则测试退出 1，检出 `2m`、`4m` 提前触发及状态不符；临时副本已删除 |
| 根项目回归 `./mvnw -B verify` | 使用 OpenJDK 17.0.16、Maven 3.9.11，构建成功；10 项测试中 7 项通过、3 项需要 Broker 的实验按原条件跳过，无失败或错误 |
| Shell 语法及 Git 差异检查 | `sh -n labs/prometheus-rules/verify.sh`、`git diff --check` 均退出 0 |

**验证边界**　规则实验使用合成指标样本，并由真实 `promtool` 求值；未验证真实抓取、服务发现和 Alertmanager 通知。本地只运行了 arm64 镜像，远端 CI 的结果以该提交的 Actions 记录为准。提交链接在本轮维护回复中记录。

## 2026-11-23 · Helm 环境覆盖参数校验

盘点 [`05bb714`](https://github.com/mengxiangsama/middleware-component-lab/commit/05bb7140a785da902b83dd7fe4e63d79cc14f4d8) 的组件目录、现有实验和最近 30 条提交。近期已补 Redis、RocketMQ、Netty、Spring Modulith 和 Prometheus 等主题。交付分册对 Helm 只有通用操作说明，缺少可直接运行的参数校验示例。

| 组件 | 调研到的实用缺口 | 取舍 |
| --- | --- | --- |
| Helm | 合并环境覆盖值后提前检查类型、范围和拼写 | 本轮选择，只需真实 Helm CLI 即可复现成功与失败 |
| Fluent Bit | 合并相邻的 Java 多行异常并核对事件边界 | 手册已有多行采集说明，可单独补一轮输入到输出的实测。[官方示例](https://docs.fluentbit.io/manual/data-pipeline/parsers/multiline-parsing#java) |
| RabbitMQ | 消费者拒绝后核对死信路由和 `x-death` | 需要启动 Broker 并联调实际投递。[官方死信文档](https://www.rabbitmq.com/docs/dlx) |

新增 [Helm Schema 实验](../labs/helm-values-schema/README.md)，更新组件目录、交付手册和学习路线。Schema 规则及合并次序对照了 [Helm 官方文档](https://helm.sh/docs/topics/charts/#schema-files)与 [v4.3.2 上游测试 Chart](https://github.com/helm/helm/blob/v4.3.2/pkg/cmd/testdata/testcharts/chart-with-schema/values.schema.json)。

在 macOS arm64 上运行经官方 SHA-256 校验的 Helm 4.3.2。执行 `sh labs/helm-values-schema/verify.sh`，默认和环境覆盖的 `lint` 与渲染均通过，分别得到 1 副本、端口 80 和 2 副本、端口 8080。端口类型不符、端口 65536、`service.prt` 和零副本均被 Schema 拒绝。运行根项目 `./mvnw -B verify` 成功，7 项通过，3 项按现有条件跳过。

验证范围是本地 Chart 校验与渲染。集群 API、准入和镜像运行未纳入本轮实验。

## 2026-11-23 · Fluent Bit 合并 Java 异常堆栈

盘点 [`292ec52`](https://github.com/mengxiangsama/middleware-component-lab/commit/292ec52014f5a67e23063d59cb30c9359be6c573) 的组件目录、实验和最近 30 条提交。近期补过多项消息、缓存和服务治理主题，分布式日志分册仍只有通用说明，没有可运行的多行分组实验。

| 组件 | 调研到的实用缺口 | 取舍 |
| --- | --- | --- |
| Fluent Bit | 文本文件中相邻 Java 异常的事件边界 | 本轮选择，用官方镜像核对真实 Tail 输入和 stdout 输出 |
| RabbitMQ | 拒绝消费后核对死信路由及 `x-death` 元数据 | 适合另用 Broker 与客户端联调。[官方死信文档](https://www.rabbitmq.com/docs/dlx) |
| NATS JetStream | 持久拉取消费者超时重投及重连 | 需要运行服务端与客户端并核对投递次数。[官方拉取消费者示例](https://docs.nats.io/learn/jetstream/pull-consumers) |

新增 [Fluent Bit 多行日志实验](../labs/fluent-bit-java-multiline/README.md)，同步根 README、组件目录、日志分册和学习路线。对照了 [Fluent Bit 仓库](https://github.com/fluent/fluent-bit)、[官方多行配置示例](https://docs.fluentbit.io/manual/data-pipeline/parsers/multiline-parsing#configuration-example)和 [5.2.0 的 Java 内置规则](https://github.com/fluent/fluent-bit/blob/v5.2.0/src/multiline/flb_ml_parser_java.c)。

在 macOS arm64 的 Docker Engine 27.3.1 上，用官方 Fluent Bit 5.2.0 镜像实测。镜像平台为 `linux/arm64`，拉取所得摘要为 `sha256:e2718c47aaab7d99587fdffe78818549bdd09dee5e30a9199d2ff3da6e2c7628`。运行 `sh labs/fluent-bit-java-multiline/verify.sh` 成功，12 行输入按 1、7、3、1 行分成四条事件，逐行核对无丢失。关闭多行解析的对照运行输出 12 条单行事件。根项目 `./mvnw -B verify` 构建成功，7 项通过，3 项按原条件跳过。

最初以异常堆栈结尾时，实测 `exit_on_eof` 使最后一段未输出。最终样例用一条普通日志结束缓冲。长期追踪、轮转和日志存储接收留给接入环境验证。

## 2026-11-23 · Fluent Bit 与 Loki 联调

基于 [`c0c3f6b`](https://github.com/mengxiangsama/middleware-component-lab/commit/c0c3f6b66802a7978795a5cd120ffd830e9613a2) 的 Fluent Bit 示例补齐从文件采集到集中查询的路径。组件目录和日志分册分别从 Fluent Bit 与 Loki 链到同一份[组合说明](../labs/fluent-bit-java-multiline/README.md#搭配-loki-集中检索完整堆栈)，根 README 提供入口和运行命令。

在 Docker Engine 27.3.1 的 `linux/arm64` 容器中，用 Fluent Bit 5.2.0 真实推送到 Loki 3.7.10。运行 `sh labs/fluent-bit-java-multiline/verify-loki.sh` 成功。Loki 返回四条事件，按时间排序后逐行对照原文件，12 行全部保留。LogQL 按服务、环境及错误正文筛选，命中一条结账异常并返回完整堆栈及 `SocketTimeoutException`。根项目 `./mvnw -B verify` 构建成功，7 项通过，3 项按原条件跳过。

对照 [Fluent Bit 原生 Loki 输出](https://docs.fluentbit.io/manual/data-pipeline/outputs/loki)、[Loki 3.7.10 镜像配置](https://github.com/grafana/loki/blob/v3.7.10/cmd/loki/loki-docker-config.yaml)和 [Loki 查询接口](https://grafana.com/docs/loki/latest/reference/loki-http-api/#query-logs-within-a-range-of-time)。本次验证覆盖单机写入和 API 查询，未纳入 Grafana 界面、集群及生产鉴权。

## 2026-11-23 · Spring Boot 与 Flyway 启动迁移

盘点 [`eeb5151`](https://github.com/mengxiangsama/middleware-component-lab/commit/eeb5151f63fd74c0936a0c4f96cf2fc6c56551cf) 的组件目录、实验和最近 30 条提交。对比 Spring Cache + Caffeine 的商品改价失效与 Spring Boot + Flyway 的发布前迁移。缓存近期已有多项示例，现有 Flyway 实验只覆盖手动调用，优先补齐应用启动自动迁移与失败阻断。[Spring Boot 的 Caffeine 接入](https://docs.spring.io/spring-boot/3.5/reference/io/caching.html#io.caching.provider.caffeine) · [Spring Boot 自动迁移](https://docs.spring.io/spring-boot/3.5/how-to/data-initialization.html)。

复用订单表 V1、V2 SQL，使用 Spring Boot 3.5.16、Flyway 11.8.2、H2 2.3.232 和 OpenJDK 17.0.16，启动真实应用上下文并验证同一个临时文件库。就绪时读到订单 `101`、金额 `19.90` 和状态 `PENDING`，重启仍只有 V1、V2 两条成功版本。改动已应用的 SQL 临时副本后校验失败，没有发出 `ApplicationReadyEvent`。运行 `./mvnw -B -f labs/flyway/pom.xml clean verify`，独立实验 3 项测试全部通过。

同步根 README、组件目录、Spring Boot 和 Flyway 条目及学习路线。[教程与验证命令](../labs/flyway/README.md)。实验范围为单应用上下文和内嵌 H2，无 HTTP 服务，未验证 MySQL、PostgreSQL 或多副本滚动发布。

## 2026-11-23 · Spring Cache 与 Caffeine 商品改价

盘点 [`3c58f8e`](https://github.com/mengxiangsama/middleware-component-lab/commit/3c58f8ebbc33acf91d7cc10a76aa79af6a81f917) 的组件目录、实验和最近 30 条提交。比较 Caffeine 商品改价后的缓存失效、Quartz 使用 JDBC 保存触发器和 Prometheus 联调抓取。现有 Caffeine 教程只有原生异步刷新，近期两次提交已补 Actuator 和指标端点。本轮选 Caffeine，验证数据库事务何时影响本机缓存。[Spring 缓存示例](https://github.com/spring-guides/gs-caching) · [Quartz JDBC 配置](https://docs.spring.io/spring-boot/3.5/reference/io/quartz.html)

在 OpenJDK 17.0.16、Spring Boot 3.5.16、Caffeine 3.2.4 和 H2 2.3.232 下执行 `./mvnw -B -f labs/spring-cache-caffeine/pom.xml clean verify`，3 项集成测试通过。首读回填后确实命中 Caffeine，提交后只清除商品 101 的旧缓存并读到 `24.90`，回滚时数据库和原缓存仍是 `19.90`。行为与 [Spring 事务感知缓存说明](https://docs.spring.io/spring-framework/docs/6.2.x/javadoc-api/org/springframework/cache/transaction/TransactionAwareCacheDecorator.html)一致。

已同步根 README、组件目录和学习路线。[教程与运行方法](../labs/spring-cache-caffeine/README.md)。实验使用单 JVM 和内嵌 H2，跨实例失效和并发回填顺序未验证。

## 2026-11-23 · Redis Pub/Sub 广播 Caffeine 商品改价失效

盘点 [`c707838`](https://github.com/mengxiangsama/middleware-component-lab/commit/c70783808db7effc5d92c1913562494c3ad2de55) 的组件目录、实验和最近 30 条提交。Redis 已有 CLI 广播示例，Caffeine 已有单实例提交失效。对照了广播失效、单实例同键合并和共享二级缓存，本轮侧重将前两项接成一条可验证的改价链路，回应多实例读旧价和热点同时回源的问题。[Spring Data Redis 的发布订阅](https://docs.spring.io/spring-data/redis/reference/3.5/redis/pubsub.html) · [Spring Cache 同步加载](https://docs.spring.io/spring-framework/reference/6.2/integration/cache/annotations.html#cache-annotations-cacheable-synchronized)

在 macOS arm64 和 OpenJDK 17 上使用经官方 SHA-256 核对后编译的 [Redis 7.4.12](https://github.com/redis/redis/releases/tag/7.4.12)，绑定本机回环端口。两个独立 Spring Boot 上下文各有一个 Caffeine 实例，共用真实 Redis 和内嵌 H2。改价回滚保留两份旧缓存，提交后两份都清商品 101、保留商品 102。24 个并发调用均读取 `24.90`，两份 Caffeine 各成功加载一次。单实例测试也确认事务内读取的未提交价格不会写进缓存。

两实例联调和四项单实例回归均通过。根 README、组件目录和学习路线提供了实验入口和命令。[双实例运行方法](../labs/spring-cache-caffeine/README.md#多实例改价通知与回源合并)。本轮未验证跨进程压测、Redis 断线恢复或全局只回源一次。

## 2026-11-23 · Spring Boot 与 Quartz JDBC 重启补跑

盘点 [`8f9d19c`](https://github.com/mengxiangsama/middleware-component-lab/commit/8f9d19c7aecd478f364c644a563fd74c606b217f) 的组件目录、实验和最近 30 条提交。比较了 Quartz JDBC 持久化与 Prometheus 实际抓取。仓库近期补过指标导出和告警测试，Quartz 仍只有内存调度器的并发教程，本轮补门店对账登记后如何跨重启保留计划。[Spring Boot Quartz 文档](https://docs.spring.io/spring-boot/3.5/reference/io/quartz.html) · [Prometheus 抓取配置](https://docs.spring.io/spring-boot/3.5/reference/actuator/metrics.html#actuator.metrics.export.prometheus)

使用 OpenJDK 17.0.16、Spring Boot 3.5.16、Quartz 2.5.2 和文件 H2 2.3.232 运行 `./mvnw -B -f labs/quartz-jdbc/pom.xml clean verify`，集成测试通过。原应用上下文关闭后保留了 H2 文件，第二个上下文从同库读回原计划时间和 `FireNow` 策略。启动调度后收到一次性触发器的 misfire 回调，补写一条 `store-a / 2026-11-22` 对账执行记录，触发器已清除。

教程已链接根 README、组件目录和学习路线。[实验与验证命令](../labs/quartz-jdbc/README.md)。已过去的触发时刻用于模拟错过计划，实验未验证运行中强制中断恢复或多实例故障转移。

## 2026-11-24 · 16:13–16:43 手动维护

从 `63cc7ec` 起检查组件目录、实验及近期提交。优先补缺少可运行示例的组件组合，已有教程则补一项独立能力。各实验链接首页或组件索引，教程包含适用场景、接入步骤、验证方法和官方资料。

| 组件或功能 | 选题理由 | 本地实测 | 提交 |
| --- | --- | --- | --- |
| PostgreSQL 逻辑复制 | 订单报表库需要收到增量变更。 | 两个 PostgreSQL 17.12 实例完成首次复制、增删改同步、暂停恢复和复制槽清理。 | [3570ba8](https://github.com/mengxiangsama/middleware-component-lab/commit/3570ba8c24137c49999618292d6d2d5c9344c383) |
| Meilisearch 商品搜索 | 商品列表需要按分类、库存和价格查找。 | Meilisearch 1.58.0 的索引任务和查询通过，商品下架后从可售结果中移除。 | [d97b5a3](https://github.com/mengxiangsama/middleware-component-lab/commit/d97b5a3fb0b128ba4b556017ab968c35461c87fd) |
| gRPC + Protobuf | 订单服务调用库存时需要限定等待时间。 | 两个 Java 服务完成正常库存查询，短截止时间返回 `DEADLINE_EXCEEDED`，下游观测到取消。 | [346e1ac](https://github.com/mengxiangsama/middleware-component-lab/commit/346e1ac7dd445395c45e57e68def9509b61d39f7) |
| ClickHouse + chDB | 按业务日期统计订单，需要合并多批数据和补算历史记录。 | chDB 4.0.2 中，两个写入批次与历史回填所得报表和明细查询一致。 | [a8b36c1](https://github.com/mengxiangsama/middleware-component-lab/commit/a8b36c159f071120956ab2eb934d6dc42d5b48f2) |
| SeaweedFS + AWS SDK for Go | 浏览器直传和下载需要限于指定对象。 | SeaweedFS 4.55 的预签名 PUT/GET 往返校验通过，错键和匿名请求返回 403。 | [dc45e69](https://github.com/mengxiangsama/middleware-component-lab/commit/dc45e69ddccb058d6ec849575510fac08b05cd57) |
| NGINX + SSE | 前端需要经反向代理及时看到订单状态。 | NGINX 1.30.8 在上游关闭前送达 `packed`，随后收到 `shipped` 和 EOF。 | [f36a80c](https://github.com/mengxiangsama/middleware-component-lab/commit/f36a80c5c251a1ae65c193638905f13abfb61c25) |
| Artemis + Jakarta JMS | 消息处理反复失败后需要保留内容供排查。 | 回滚两次后，Artemis 2.44.0 把原消息送入死信队列，后续正常消息一次消费即提交。 | [9d8cdae](https://github.com/mengxiangsama/middleware-component-lab/commit/9d8cdae1bb9942414ee294f604828c6acad89438) |
| Consul + HTTP 健康检查 | 调用端需要发现可用实例并避开故障实例。 | 实例 B 返回 503 后从健康发现结果移除，恢复后重新被发现，实例 A 继续响应。 | [6289793](https://github.com/mengxiangsama/middleware-component-lab/commit/62897930908a5e314838451a6e4831eaefdf2cb3) |
| Debezium + PostgreSQL | 下游服务需要读取订单的变更内容。 | 实际 `pgoutput` 连接产出快照、插入、更新与删除事件，主键和变更前后值均符合预期。 | [604c60e](https://github.com/mengxiangsama/middleware-component-lab/commit/604c60e9f0efc9490322e967aeac03b34b545ec1) |
| Flink 事件时间窗口 | 乱序订单要按事件时间汇总，过晚记录需留待核查。 | 本地 Flink 1.20.3 验得两个窗口金额为 1700 分和 1000 分，仅迟到记录 `p4` 进入侧输出。 | [9612584](https://github.com/mengxiangsama/middleware-component-lab/commit/9612584c3383d7843add87b42145bced19b5b3c0) |
| Camel File + HTTP | 批量上传需在对端确认后归档。 | 第一次 POST 返回 503，同一份 CSV 重投成功并得到 204，之后才归档，字节一致。 | [5828a42](https://github.com/mengxiangsama/middleware-component-lab/commit/5828a423594bbe6e7eadfc48d92f766fa3a346a5) |
| Quartz + H2 | 分批任务重启后需要续接处理进度。 | 调度器更换后从同一 H2 文件读出游标 3，下次执行推进到 4。 | [abc4fc6](https://github.com/mengxiangsama/middleware-component-lab/commit/abc4fc6956451d732e66be9e5384cfc82576aa0a) |
| Redisson + Valkey | 多个 Java 实例需要共用接口限流额度。 | 两个独立 JVM 各取一个配额，第三次请求被拒绝，剩余 0。 | [a1aeac4](https://github.com/mengxiangsama/middleware-component-lab/commit/a1aeac4c677d09b768652a59915c51d66531c88f) |
| DuckDB + Parquet | 核对指定日期订单时希望跳过其他日期的明细文件。 | 两个分区写入成功，所选日期两个渠道金额吻合，物理计划显示 `Scanning Files: 1/2`。 | [9435a49](https://github.com/mengxiangsama/middleware-component-lab/commit/9435a49c3b246758d1e485683756af9144847292) |

上述结果来自本地实验。SeaweedFS 和 Valkey 首次主工作区复测的进程启动不稳定，后续重跑通过。另补充了 ClickHouse 虚拟环境步骤和 S3 对象键说明。[文档修订](https://github.com/mengxiangsama/middleware-component-lab/commit/6220363fd06873e15c7b72e2b6a47826d5643ce7)

## 2026-11-24 · 17:29 起的手动维护

从 `b9ddac9` 起查阅 `main` 的组件目录、现有实验和近期提交。优先补齐覆盖较少的 SQLite、Caddy、MQTT、SFTP 和 Temporal 等组件组合，同时为只介绍了原理的 RabbitMQ、Apicurio Registry 和 OpenSearch 增加可复现的行为对照。各主题补上首页入口、适用场景、接入步骤、跑法和官方资料。

| 主题 | 选题理由 | 本地实测结果 | 提交 |
| --- | --- | --- | --- |
| SQLite + JDBC | 对账报表打开时仍需继续登记发货。 | 旧读事务始终看到 1200 分，新事务读到 2000 分。验证了两个写冲突错误码。 | [fb13b85](https://github.com/mengxiangsama/middleware-component-lab/commit/fb13b8525ad0ea55a615eaa5ec6aba0f12375155) |
| NATS JetStream KV + Go | 两个 Worker 的批次计数更新可能互相覆盖。 | 同 revision 的第二次写入被拒绝，重读再加 3 后计数为 15、revision 为 3。 | [c9991d6](https://github.com/mengxiangsama/middleware-component-lab/commit/c9991d6fc170a33da268dfac273b75a1e4d2a164) |
| Caddy + Python HTTP API | 本机 HTTP 服务需要 HTTPS 测试入口和路径转发。 | 客户端默认拒绝证书，加载本次 CA 后成功。后端收到原始 Host 和 HTTPS 转发信息，未匹配路径不进后端。 | [5062cbb](https://github.com/mengxiangsama/middleware-component-lab/commit/5062cbb12dbad8f6610eb4c4526fd13cfb9528df) |
| RabbitMQ + Java | 排查收到发布 ACK 后消息仍未到队列。 | 有路由消息收到 ACK 并入队，无路由消息也收到 ACK，同时返回 `312 NO_ROUTE`。 | [a73a8fb](https://github.com/mengxiangsama/middleware-component-lab/commit/a73a8fbabc34fdd5e80cfcdebb5bee0d92107ab5) |
| OpenFeature + flagd | 结算服务只向试点门店启用新版运费预估。 | 真实 gRPC 求值返回试点 `true`、普通门店 `false`，未找到开关时返回应用默认值和 `FLAG_NOT_FOUND`。 | [eaa2a0f](https://github.com/mengxiangsama/middleware-component-lab/commit/eaa2a0f22ca01e4d12a1a58dccff66165ce8d46b) |
| MySQL InnoDB + JDBC | 多个 Worker 从同一张表领取发货任务。 | A 持锁 101，B 跳过并提交 102，A 回滚后 C 领取并提交 101。 | [5e16647](https://github.com/mengxiangsama/middleware-component-lab/commit/5e1664746d46514f0b6e600dbf9350d6632463a8) |
| Apache MINA SSHD + SFTP | 合作方只应读到上传完成的整份文件。 | 不匹配的主机密钥被拒绝。SFTP v6 确认同目录原子更名，最终 CSV 的 42 字节完全一致。 | [1450f9a](https://github.com/mengxiangsama/middleware-component-lab/commit/1450f9ad2a22e8af5b2f9c383506511696810d7a) |
| Prometheus + Blackbox Exporter | 从应用外监控就绪端点，区分抓取异常与应用未就绪。 | 模拟 Actuator 的 HTTP 端点返回 200 → 503 → 200。真实 Prometheus 查到 `probe_success` 为 1 → 0 → 1，`up` 始终为 1。 | [e82e0b2](https://github.com/mengxiangsama/middleware-component-lab/commit/e82e0b22376f0cd3ab4fda84db217626af3feef8) |
| Vector + HTTP | 转发发货日志前限制字段，并能查出坏记录。 | 接收端收到 1 条仅含允许字段的发货事件，诊断输出为 2 条，只含分类和原因。 | [887e4c2](https://github.com/mengxiangsama/middleware-component-lab/commit/887e4c29116392f382357a942b9438e072730edd) |
| Apicurio Registry + Avro | 升级订单事件时检查以前写入的消息能否读。 | 带默认值的字段版本注册成功，无默认值的必填字段返回 400，已发布版本仍只有 1、2。 | [a1077dd](https://github.com/mengxiangsama/middleware-component-lab/commit/a1077dd673f520d13324f25e82461fd7a9124e3d) |
| OpenSearch + Python | 对账跨页期间仍会补录或更新订单。 | 原 PIT 保留 `O103=PAID`，新查询看到 `O105` 与 `O103=FULFILLED`。PIT 已关闭。 | [1050591](https://github.com/mengxiangsama/middleware-component-lab/commit/105059100d864e25ad95b950a0da1ced65155df6) |
| Mosquitto + Paho MQTT | 设备短时掉线后需要接回离线指令。 | 使用同一 Client ID 重连后收到一条 QoS 1 非保留消息 `mode=eco`，并确认清理会话后不会恢复。 | [ac17198](https://github.com/mengxiangsama/middleware-component-lab/commit/ac1719826566b953e92bb8e52dbf51702c96cf14) |
| Temporal + Go | 库存已写入却返回 503 时，工作流需要有限重试。 | 真实 Temporal 两次尝试，收到 503、200，工作流拿到原预留号，带幂等键的库存测试服务只写入一笔。 | [00ee42f](https://github.com/mengxiangsama/middleware-component-lab/commit/00ee42f042aca1dbd66d52562ab88707e80834de) |

Docker 存储在后半段发生元数据 I/O 错误。Apicurio 与 OpenSearch 使用官方发行包复测，Mosquitto 使用官方源码构建的本机 Broker 复测。每个实验的环境、运行命令和验证范围见各自教程。上轮延后的根项目 Maven 回归成功，11 项通过，3 项按原条件跳过。

## 2026-11-25 · Spring Batch 发货 CSV 分批导入续跑

同步 `a735e02` 后检查根 README、组件目录、教程与近期提交。现有 Quartz JDBC 教程已覆盖应用自行保存的游标，Temporal 覆盖远程 Activity 重试，Camel 覆盖整份 CSV 的 HTTP 重投。候选方向还包括给 Pulsar 的 `Key_Shared` 补上真实 Broker 路由验证。Spring Batch 此前缺少组件说明和可运行示例，本轮选择用本地文件库验证框架保存的读取位置，以及业务写入和检查点如何在同一 chunk 的事务中提交。[Spring Batch 官方失败重启示例](https://github.com/spring-projects/spring-batch/blob/v5.2.6/spring-batch-samples/README.md#fail-restart-sample) · [Pulsar 订阅类型](https://pulsar.apache.org/docs/concepts-messaging/#key_shared)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Spring Batch 5.2.6 和 H2 2.3.232 上执行 `./mvnw -B -f labs/spring-batch-chunk-restart/pom.xml clean verify` 两次，两次各 1 项通过。第二批写入后故意抛出异常。第一次执行状态为 `FAILED`，数据库保留 2 行，重新查询的读取检查点为 2。用相同标识参数创建新的执行，读取并写入余下 3 行，最终 5 行的编号和金额与 CSV 一致，状态为 `COMPLETED`。

验证范围为同一 JVM 内重建作业运行对象、重新打开 H2 文件库、受控失败回滚和续跑。根 README、组件索引和学习路线已补上入口，Spring Batch 与 H2 手册已互相链接。[运行教程](../labs/spring-batch-chunk-restart/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f26aea37f375da800858f755e01c4fa0bf2a97a2)

## 2026-11-26 · Pulsar Key_Shared 按订单分发发货事件

同步 `faa0e64` 后检查根 README、组件目录、现有实验和近期提交。RabbitMQ 已实测路由返回，Kafka 已实测消费位点，Pulsar 仍只有订阅模式说明。另一个候选是 Kafka Connect 的 FileStream 联调。优先选择昨日已列出的 Pulsar 缺口，因为现有消息教程尚无 Pulsar 实验，并且可以用一个真实 Broker 验证同一个订阅如何按订单分工。[Pulsar Key_Shared 语义](https://pulsar.apache.org/docs/4.0.x/concepts-messaging/#key_shared) · [Kafka Connect FileStream 官方用法](https://kafka.apache.org/44/kafka-connect/user-guide/)

在 macOS 26.5 ARM64、Docker Engine 27.3.1 和 OpenJDK 17.0.16 上运行 `sh labs/pulsar-key-shared/verify.sh`，再用 `PULSAR_LAB_PORT=16651 sh labs/pulsar-key-shared/verify.sh` 复跑。Broker 使用官方 `apachepulsar/pulsar:4.0.14` 的 `linux/arm64` 镜像，Java Client 同为 4.0.14。镜像清单摘要为 `sha256:d404b4db9b809cd4e8b65fc2120a97dbc024c222fc2d53041d900c7d5a5f1f2d`。两次各 1 项测试通过，均收到 48 条消息。两个 Java 消费者分别收到 5 和 11 个订单，每个订单的 `CREATED → PAID → SHIPPED` 完整且有序。

本轮覆盖单节点、单 Topic、稳定的两个消费者、固定范围路由和逐条确认调用。首页、组件目录、消息手册和学习路线均补上入口。[运行教程](../labs/pulsar-key-shared/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9f0698ce8621650e8e979010c338d14ae1b8b66f)

## 2026-11-27 · Kafka Connect FileStream 在 Worker 重启后续跑

同步 `6d8f6ee` 后检查首页、组件手册、实验和近期提交。Kafka 位点重放实验已覆盖 Java 消费者，Pulsar 昨日刚完成双消费者按键分发，掉线接管可另做验证。Kafka Connect 此前只有组件说明，本轮选用官方 FileStream 插件补齐 Source、Kafka 和 Sink 之间的文件传输，以及 Worker 重启后两端如何各自恢复位点。[Kafka Connect 4.4 用户指南](https://kafka.apache.org/44/kafka-connect/user-guide/) · [FileStream Source 实现](https://github.com/apache/kafka/blob/4.4.0/connect/file/src/main/java/org/apache/kafka/connect/file/FileStreamSourceTask.java)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 和 Python 3.13.7 上运行 `python3 labs/kafka-connect-filestream/verify.py /path/to/kafka_2.13-4.4.0`。Kafka Broker、Connect Worker 和 FileStream 插件均为官方 4.4.0，二进制包按 Apache 发布的 SHA-512 校验。两次实际运行均得到同样的位点和输出。Worker 正常停止前核对到 2 行、Source 位置 42、Sink 下一条位点 2。停机期间追加 2 行，重启后最终输出 `shipment-101` 到 `shipment-104` 各一行，Source 位置为 84，Sink 下一条位点为 4。

实验覆盖真实的单节点 KRaft Kafka、一个 standalone Worker、单分区、ASCII 追加文件与正常停止恢复。首页已更新运行命令，组件索引标记联调实测，Kafka 和 Connect 手册已互相链接。[运行教程](../labs/kafka-connect-filestream/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ff40952207a2cd11cf5e75c7fa4e34777c070f7)

## 2026-11-27 · 晚间半小时维护

从 `119898e` 开始，查看首页、组件手册、实验和近期提交。此前 Kafka Connect 已验证文件位点恢复，Spring Batch 已验证分批续跑，Pulsar 已验证固定分组。可观测性教程已有 JVM 指标和模拟 span，仍缺实际业务计时及真实 HTTP 传播。其余轮次优先补可在本机反复验证的任务协调、访问控制、网络故障、就绪切换和共享内存接管。各轮的官方文档、配置、运行命令和适用范围见相应教程。

| 组件组合 | 选题理由 | 实测结果 | 提交 |
| --- | --- | --- | --- |
| [Micrometer Timer + Actuator + Prometheus](../labs/micrometer-actuator-timer/README.md) | 现有 Actuator 示例只查 JVM 指标，需要练习应用业务耗时怎么进入监控查询。 | Spring Boot 3.5.16、Micrometer 1.15.12、真实 Prometheus 3.16.0。两次实测均抓取成功。通过 2 次、拒绝 1 次。通过请求在 50 ms、250 ms 和总次数分别为 1、2、2。慢检查实测约 151–155 ms。 | [92aecb5](https://github.com/mengxiangsama/middleware-component-lab/commit/92aecb51c7a6f88c5546b8c6f011d4c9fcdc78ce) |
| [OpenTelemetry Java + JDK HTTP](../labs/otel-java-http-propagation/README.md) | 原 Collector + Tempo 教程用预置 span，真实应用 HTTP 传递上下文需要单独验证。 | Java SDK 1.62.0，3 项通过。真实本机 HTTP 的 `traceparent` 连接客户端和服务端 span。两侧 Trace ID 相等，服务端指向远端父 span，缺失或无效传播头各自生成独立根 span。两侧使用内存 exporter。 | [a65f50b](https://github.com/mengxiangsama/middleware-component-lab/commit/a65f50bb93ebb2aa89bb768988e1c4aded05ad16) |
| [Pulsar Key_Shared AUTO_SPLIT + Java](../labs/pulsar-key-shared/README.md#auto_split-消费者接手) | 固定范围教程没有覆盖消费者退出后谁接手同键事件。 | Pulsar 4.0.14 官方本机包经 SHA-512 校验。三次运行均通过固定分组及接手两项测试。集成复测中 A 未确认的 `PACKED`（`6:0:-1`）在其 JVM 退出后交给 B，B 确认后收到了同键 `SHIPPED`（`6:1:-1`）。 | [10f0882](https://github.com/mengxiangsama/middleware-component-lab/commit/10f088231c3c7151d31d486054eba6d3eb1856c5) |
| [Spring Scheduling + ShedLock + JDBC](../labs/shedlock-jdbc/README.md) | Quartz 已覆盖计划持久化。普通 Spring 定时方法在多个副本上执行时，需要共享锁。 | ShedLock 7.12.0、Spring JDBC 6.2.19、H2 2.3.232。两个 Spring 上下文共享 H2 文件库，1 项测试通过并复测。A 持锁时 B 跳过且无报表写入，A 释放后新触发 B，最终按序记录 A、B。 | [6320395](https://github.com/mengxiangsama/middleware-component-lab/commit/6320395cdd5fa2c5d16409b24ba01ed208e86c6d) |
| [OPA + Python HTTP 网关](../labs/opa-shipment-authorization/README.md) | 组件目录有功能灰度，缺少按业务资源和角色做访问决策的例子。 | OPA 1.23.0，5 项 Rego 和 5 项本机 HTTP 联调通过。同仓操作员返回 200，跨仓和访客返回 403，无身份返回 401，策略服务不可用返回 503 且响应不含运单。 | [287c12f](https://github.com/mengxiangsama/middleware-component-lab/commit/287c12f677d3e8a43fed4e59226ed971dd2c62e7) |
| [Toxiproxy + Java HttpClient](../labs/toxiproxy-http-timeout/README.md) | 现有 Resilience4j 库存示例模拟 HTTP 503，补充已经到达后端但尚未收到响应的超时。 | Toxiproxy 2.13.0，注入 3,500 ms 下行延迟后约 1,001–1,002 ms 触发 `HttpTimeoutException`，后端确实收到第 2 次请求。移除延迟后 HTTP 200，累计收到 3 次请求。 | [dcd0282](https://github.com/mengxiangsama/middleware-component-lab/commit/dcd0282d03c36d7deb1fde8dd3af8b3ae89ba915) |
| [Caddy + HTTP 就绪探针](../labs/caddy-active-health/README.md) | 现有 Caddy 教程覆盖 TLS。补上探针如何驱动 HTTP 流量摘除和回切。 | Caddy 2.11.9，经过 SHA-512 校验。两次实测都得到主、备、主三个阶段各 5 次 HTTP 200。切换时主实例直连 `/inventory` 仍为 200，但 `/readyz` 为 503。 | [c6ae2c8](https://github.com/mengxiangsama/middleware-component-lab/commit/c6ae2c889c8379ec948a732994dd7786f297c8bb) |
| [Hazelcast IMap + Java](../labs/hazelcast-imap-backup/README.md) | Caffeine 教程已有各实例失效通知，补充共享分区数据的一次成员故障接管。 | Hazelcast 5.7.0 Community，三次实测。两个 TCP 成员各有独立端口，B 在 A 终止前有 1 个备份条目、0 个主条目，接手成为唯一成员及分区主成员后仍读到 `SHIPPED`。 | [5d6aa64](https://github.com/mengxiangsama/middleware-component-lab/commit/5d6aa6496c29801141ef250b96ef218e25e7805b) |
| [PostgreSQL 事务 Outbox + Debezium](../labs/debezium-postgres-outbox/README.md) | 普通 CDC 教程读取订单表行变更。发货服务还需要让业务写入与待发布的业务事件在同一个事务内生效。 | PostgreSQL 17.12、Debezium 3.2.7.Final。回滚订单与 Outbox 都是 0 行，提交后各 1 行。实际 Router 输出主题 `outbox.event.shipment`、键 `102`、事件 ID `evt-commit` 和对应 JSON。回调随后收到已提交的 `evt-barrier`，有序记录中没有回滚事件。验证到进程内 SourceRecord。 | [f5d6003](https://github.com/mengxiangsama/middleware-component-lab/commit/f5d6003167b9f1a3d7d01d8eaef2c36d40ee592d) |

本地为 macOS 26.5 ARM64，Java 实验使用 OpenJDK 17.0.16，Pulsar 本机 Broker 与客户端验证使用 OpenJDK 21.0.5，Python 使用 3.13.7。根项目 `./mvnw -B -ntp verify` 通过，11 项通过，原有 3 项需要 RocketMQ Broker 的测试按条件跳过。用官方本机 `promtool 3.16.0` 检查及执行既有告警规则，均成功。

## 2026-11-28 · Grafana k6 库存 API 发布门禁

从 `10b0d4f` 同步并盘点首页、组件目录、既有实验和最近提交。仓库已有 Toxiproxy 客户端超时、Caddy 就绪切换和 Prometheus 业务指标教程。gRPC 标准健康检查仍是可补方向，近期已做过就绪探针主题。优先选此前未收录的 Grafana k6，补齐候选 API 如何通过实际 HTTP 响应与业务断言产生可由发布流水线读取的结果。[官方阈值示例](https://grafana.com/docs/k6/latest/using-k6/thresholds/) · [2.4.0 上游仓库](https://github.com/grafana/k6/tree/v2.4.0)

在 macOS 26.5 ARM64 和 Python 3.13.7 上使用 Grafana k6 2.4.0。官方 macOS ARM64 包的 SHA-256 为 `5715745adf4e5ebc92965b26b7785e54e685a370466448cb587b383330a24f20`，下载后校验通过。带绝对路径执行 `python3 -B labs/k6-http-release-gate/verify.py --k6 /path/to/k6`，再把 k6 放进 `PATH` 复跑。两次都对照服务端记录和 k6 的 JSON 指标。稳定版 20 次 200，失败比例 0%，业务检查通过率 100%，k6 退出 0。候选版 16 次 200 与 4 次 503，失败比例 20%，业务检查通过率 80%，k6 退出 99。两版均完成 20 次迭代且没有丢弃。

再用临时脚本副本把执行上限设为 1 秒，后端在 1.5 秒后返回 HTTP 200。实测完成 2 次，丢弃 18 次，HTTP 失败比例为 0%，迭代阈值仍使 k6 退出 99。验证范围为本地库存接口、真实请求和阈值退出行为。首页、组件目录、发布手册和学习路线都补上了入口。[运行教程](../labs/k6-http-release-gate/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ac709a95297c0ac9660c6cb03ff721101777f381)

## 2026-11-28 · gRPC Java 标准健康检查

从 `9449bf0` 同步并检查首页、组件配置、已有实验和近期提交。现有 gRPC Java 实验覆盖截止时间传播，Actuator 和 Caddy 已覆盖 HTTP 就绪检查，k6 已覆盖发布门禁。优先补 gRPC 专用的健康检查，用标准 Health RPC 区分依赖未就绪与进程无法运行。[gRPC 健康协议](https://grpc.io/docs/guides/health-checking/) · [Java 1.77.0 官方示例](https://github.com/grpc/grpc-java/tree/v1.77.0/examples/src/main/java/io/grpc/examples/healthservice)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 和 Python 3.13.7 上运行 `./mvnw -B -ntp -f labs/grpc-health-probe/pom.xml clean package`，接着运行 `python3 -B labs/grpc-health-probe/verify.py --probe /path/to/grpc_health_probe`。Java 使用 grpc-java 1.77.0，官方探针为 0.4.63，macOS ARM64 二进制经 SHA-256 校验，摘要为 `95b145830d2b4040c953dcf0c78772389d8b49ef7b7c5a1f74b130d051b3d1b5`。独立运行与复测均通过。就绪和未命名检查依次退出 `4 → 0 → 4 → 0`，存活始终退出 `0`。未知服务名返回 gRPC `NOT_FOUND`，探针退出 `3`。故意让探针返回与预期不同的状态，脚本报告失败并释放实验服务端口。[探针退出码源码](https://github.com/grpc-ecosystem/grpc-health-probe/blob/v0.4.63/main.go#L348-L376)

将教程中的探针片段放入 Deployment，用 kubeconform 0.8.0 和 Kubernetes 1.35.0 严格 Schema 校验通过。把数字端口换成字符串的对照被拒绝。实际 RPC 联调在本机完成，状态变化通过命令触发。Kubernetes 流量摘除和容器重启留给目标部署环境验证。首页、组件目录、网络编程与发布手册、学习路线均补上入口。[运行教程](../labs/grpc-health-probe/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/23204f600564fcd46c605601d2d8623656ec34cc)

从 GitHub 干净检出 `4a20555` 后，以 OpenJDK 17.0.16 构建，用 OpenJDK 17.0.16 和 Amazon Corretto 21.0.5 分别复跑，全部通过。相邻 gRPC 截止时间实验的 1 项回归测试也通过。另用同一个 Java 进程持续运行 21 分 28.8 秒，执行 37 次状态切换和 111 次本地探测。就绪和空名称检查随状态变化，存活检查始终通过。测试进程退出后确认端口已释放。

## 2026-11-30 · Core NATS 库存请求应答

从 `e7347e5` 同步并检查首页、组件目录、既有实验和近期提交。现有 NATS 实例覆盖 JetStream 消费重投与 KV 版本更新，近期 gRPC 已补调用健康检查。RabbitMQ 仍可补死信路由场景，仓库已有 Artemis 死信案例作为同类参考。本轮选择此前缺少的 Core NATS 在线请求应答，解决结算方怎样区分库存实例全离线和请求已送达但未应答。[官方请求应答示例](https://examples.nats.io/examples/messaging/request-reply/go) · [队列组](https://docs.nats.io/learn/core-nats/queue-groups/) · [RabbitMQ 死信交换机](https://www.rabbitmq.com/docs/dlx)

在 macOS 26.5 ARM64、Go 1.24.2 和 nats.go 1.47.0 上联调。通过 SHA-256 校验的 NATS Server 2.15.3 发行包摘要为 `a7e25e32247024449e32dcb7129ff416dca3a2cd569fe3c205603ecf8fe5f810`。以单独进程运行 `nats-server -a 127.0.0.1 -p -1 --ports_file_dir /path/to/temp`，从端口文件读取实际地址。使用三个独立连接，运行 `(cd labs/nats-core-request-reply && go run -mod=readonly . -url nats://127.0.0.1:<port>)`。同组两实例实际只有一个收到每条查询，`SKU-42` 返回库存 7。首次应答方退出订阅后另一实例仍返回 7。两个订阅均退出时报 `ErrNoResponders`，订阅确认收到 SKU 及应答地址却保持沉默时，调用方按 600 毫秒预算得到 `ErrTimeout`。

`go vet -mod=readonly ./...` 和 `go run -race -mod=readonly . -url nats://127.0.0.1:<port>` 均通过。相邻 JetStream KV 实验也复跑成功，旧 revision 被拒绝，重读后得到最终计数 15。验证范围为单 Broker、Core NATS 在线投递和 Go 客户端错误分类。首页、组件目录、消息手册和学习路线均已加入入口。[运行教程](../labs/nats-core-request-reply/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eb2fa041d3528453451fd24732ad8b42a1948208)

## 2026-11-30 · Apache Lucene 库存索引刷新与提交

从 `35513b1` 同步并检查首页、组件目录、既有实验和近期提交。现有 Meilisearch 实验关注通过 HTTP 提交异步索引任务及查询结果，OpenSearch 实验关注服务端 PIT 分页快照。仓库尚缺 Java 进程直接管理索引时，对搜索视图刷新和文件提交进行对照的例子。本轮选择支持 Java 17 的 Lucene 9.12.3，验证同一 SKU 在不同读者中的库存值。[Lucene 9.12.3 发行版](https://github.com/apache/lucene/releases/tag/releases%2Flucene%2F9.12.3) · [SearcherManager](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/search/SearcherManager.html)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Lucene 9.12.3 上执行 `./mvnw -B -ntp -f labs/lucene-nrt-stock/pom.xml clean verify`。使用真实 `FSDirectory`，将 `SKU-42` 从库存 7 更新为 3。刷新后，新搜索器命中一条库存为 3 的记录，始终持有的旧搜索器仍读取 7。显式提交前后，分别从同一个目录新打开的读者读到 7 和 3。所有视图均只命中一条记录，JUnit 验证通过。范围为本机索引刷新、已提交版本重开及旧视图持有，崩溃与故障磁盘下的恢复留给对应环境测试。

首页、组件目录、搜索分册和学习路线均已加入入口。[运行教程](../labs/lucene-nrt-stock/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/26ebf7718dd0d6adb3831785074a894fa228b0ae)

从 GitHub 干净检出 `98bc7a0` 后，分别在 OpenJDK 17.0.16 和 Amazon Corretto 21.0.5 上重新构建和运行，均通过。对临时副本分别省略刷新和第二次提交时，测试各自在新搜索器和新目录读者处读到旧值 7，并按预期失败。另用同一进程与写入端持续运行 14 分 35.3 秒，完成 30 轮刷新与提交对照。每轮只命中一个 SKU，整个过程中最早持有的搜索器始终读到 7。

## 2026-11-30 · PostgreSQL LISTEN/NOTIFY 唤醒发货工作者

从 `4bfa1da` 盘点首页、组件目录、现有实验和近期提交。PostgreSQL 已有逻辑复制与 Debezium 事务 Outbox 实验，数据库连接与 JDBC 分册还缺少同一数据库内的事务通知。对照过 RabbitMQ 死信路由候选，该方向需要单独联调 Broker，仓库已有 Artemis 死信案例。本轮选择可在本机直接验证的 PostgreSQL + JDBC，解决提交后及时唤醒发货工作者，以及监听晚接入时从表里找回待办的问题。[LISTEN](https://www.postgresql.org/docs/17/sql-listen.html) · [NOTIFY](https://www.postgresql.org/docs/17/sql-notify.html) · [pgJDBC 上游通知测试](https://github.com/pgjdbc/pgjdbc/blob/REL42.7.14/pgjdbc/src/test/java/org/postgresql/test/jdbc2/NotifyTest.java) · [RabbitMQ 死信交换机](https://www.rabbitmq.com/docs/dlx)

在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上运行 `./mvnw -B -ntp -f labs/postgres-listen-notify/pom.xml clean verify`，由 PostgreSQL 17.12 本地进程和 pgJDBC 42.7.14 联调，1 项测试通过。监听在注册事务提交后才生效。待办 101 提交前查不到且没有通知，提交后收到 101 并按 ID 查到 `PENDING`。待办 102 回滚后查表只见 101，原监听连接的下一条通知是随后提交的 103。晚加入的连接补扫到 101，收到的第一条通知也是 103，并能按 ID 查到这条新待办。

相邻 Lucene 库存刷新实验复跑通过。根项目 `./mvnw -B -ntp verify` 有 11 项通过，3 项依赖 RocketMQ Broker 的测试按现有条件跳过。验证范围为单个 PostgreSQL 实例内的事务、在线通知和启动补扫。首页、组件目录、数据库分册和学习路线均已加入运行入口。[运行教程](../labs/postgres-listen-notify/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6ed365e79a50bb43ff0b8efdef33f1484e42447b)

## 2026-11-30 · MyBatis-Plus + Spring Boot 4 商品编辑乐观锁

从 `b18919e` 盘点首页、组件手册、实验和近期提交。按本轮指定主题补首次收录的 MyBatis-Plus。既有 MyBatis 实验覆盖手写 SQL 的库存条件扣减。对照了 MyBatis-Plus 基础 CRUD、商品分页和乐观锁，本轮用最小 `BaseMapper` 接入演示带版本保存，解决商品后台的旧表单覆盖问题。[官方安装](https://baomidou.com/getting-started/install/) · [官方乐观锁示例](https://github.com/baomidou/mybatis-plus-samples/tree/master/mybatis-plus-sample-optimistic-locker) · [3.5.18.1 发行记录](https://github.com/baomidou/mybatis-plus/releases/tag/v3.5.18.1)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 上运行 `./mvnw -B -ntp -f labs/mybatis-plus-optimistic-lock/pom.xml clean verify`。Spring Boot 4.2.0、MyBatis-Plus 3.5.18.1 和 H2 2.5.252 联调，1 项测试通过。三次更新 SQL 均包含 `WHERE id=? AND version=?`，影响行数为 `1 → 0 → 1`。旧表单被拒绝时，入参实体已被回填版本 1，数据库仍保留 A 的名称和旧描述。重新读取并确认修改描述后，两人的变更均已落库，数据库版本为 2。

临时副本移除 `@Version` 和拦截器后，旧表单更新了 1 行，商品名称被覆盖回旧值，断言按预期失败。只移除拦截器时，第一次更新报原版本参数缺失。

相邻 MyBatis 库存扣减用例复跑通过。仓库根项目验证有 11 项通过，3 项依赖 RocketMQ Broker 的测试按现有条件跳过。新增实验用一个 Spring Boot 应用和 H2 中的一条商品记录验证持久层行为。首页、组件目录、数据库分册和学习路线均已加入入口。[运行教程](../labs/mybatis-plus-optimistic-lock/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b75abd08388610c118d0fc74fe8d297092a6174b)

## 2026-11-30 · MyBatis-Plus 多租户订单与雪花 ID

从 `c346df9` 检查首页、组件手册、实验和近期提交。现有 MyBatis-Plus 示例只覆盖商品版本控制。本轮按指定内容，把同表租户隔离与应用生成订单主键放入一个实验，让同一次新增同时验证租户归属与主键回填。[多租户文档](https://baomidou.com/plugins/tenant/) · [官方租户样例](https://github.com/baomidou/mybatis-plus-samples/tree/master/mybatis-plus-sample-tenant) · [主键注解](https://baomidou.com/reference/annotation/#tableid)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 上运行 `./mvnw -B -ntp -f labs/mybatis-plus-tenant-id/pom.xml clean verify`。Spring Boot 4.2.0、MyBatis-Plus 3.5.18.1、JSQLParser 5.4 和 H2 2.5.252 联调，两项测试通过。新增两笔订单时，分别对租户 101 和 202 自动生成不同的 `Long` ID，JDBC 复核数据库主键及租户归属。租户列表各返回一条，跨租户按 ID 查询为 0 条，更新与删除各影响 0 行，同租户更新影响 1 行。缺少上下文的查询被拒绝，异常后恢复外层上下文，退出外层后清理。

另以 `worker-id=9`、`datacenter-id=4` 进行单实例复跑，两项测试通过，两个订单主键的节点位均为 `(9, 4)`。既有 MyBatis-Plus 乐观锁用例通过。仓库根项目回归有 11 项通过，3 项依赖 RocketMQ Broker 的测试按现有条件跳过。首页、组件目录、数据库分册、乐观锁教程和学习路线均已加入入口。[运行教程](../labs/mybatis-plus-tenant-id/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0a0f906b46e5bd3535efcdbba8cb32bd028fc280)

## 2026-11-30 · Apache Seata AT 订单与库存两库事务

从 `a55d799` 盘点首页、组件手册、实验和近期提交。RocketMQ 已有订单延时检查与事务消息的运行教程，Seata 分册已有模式概览和接入步骤。本轮选择补 Seata AT 的两库联调，展示订单与库存完成本地写入后，怎样依据全局结果保留或撤销变更。首页及组件目录同时补上既有延时消息的直接入口。[RocketMQ 延时与定时消息](components/messaging.md#订单定时消息) · [RocketMQ 事务消息](components/messaging.md#订单事务消息) · [Seata AT 官方示例](https://github.com/apache/incubator-seata-samples/tree/master/at-sample)

在 macOS 26.5 ARM64 使用 Apache Seata 2.6.0 官方二进制包。SHA-512 校验通过，摘要为 `8240366802761c7263186497f79334172613d1b5adc63b9b8bea69f6d7d73fdf8e4df9ec14cde57de517f3e4dd6e248171d25696cf6391f5094c91e2fe7c0752`。以 OpenJDK 25 启动文件存储模式协调器，JDBC 客户端以 OpenJDK 17.0.16 和 25 分别执行 `./mvnw -B -ntp -f labs/seata-at-jdbc/pom.xml -Dservice.default.grouplist=127.0.0.1:38091 clean verify`，均通过。[官方二进制包与校验文件](https://seata.apache.org/download/seata-server/)

两个独立的 PostgreSQL 17.12 实例分别登记为订单库和库存库，pgJDBC 为 42.7.14。全局状态 `Committed` 时订单 101 保留，库存 10 → 7。订单 102 的两个本地分支提交后，订单可见、库存为 5、两库各有一条该 XID 的 `undo_log`。主动触发业务异常后，协调器返回 `Rollbacked`，订单 102 撤销、库存恢复为 7、两条日志清理，订单 101 保留。根项目回归有 11 项通过，3 项依赖 RocketMQ Broker 的测试按现有条件跳过。实测范围为单协调器、单 Java 客户端、两个 PostgreSQL 数据源。[运行教程](../labs/seata-at-jdbc/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ceea38b9d4d33ecd6d74c084c37361b29d30a115)

## 2026-12-01 · WireMock 校验发货客户端重试

从 `c0c5e22` 盘点首页、组件目录、现有实验和近期提交。Toxiproxy 已覆盖网络延迟与超时，Resilience4j 已覆盖库存调用的重试和熔断。对照 MockServer 的请求匹配和场景后，本轮首次收录 WireMock，演示如何固定承运商响应顺序，并验证发货客户端每次提交的幂等键和 JSON。[WireMock 状态场景](https://wiremock.org/docs/stateful-behaviour/) · [3.13.2 上游测试](https://github.com/wiremock/wiremock/blob/3.13.2/src/test/java/com/github/tomakehurst/wiremock/ScenarioAcceptanceTest.java) · [MockServer 请求匹配](https://www.mock-server.com/mock_server/creating_expectations.html)

在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上运行 `./mvnw -B -ntp -f labs/wiremock-shipment-retry/pom.xml clean verify`。WireMock 3.13.2 启动本地 HTTP 服务，Java HttpClient 实际发送 `POST /waybills`，3 项测试通过。返回 `503 → 201` 时实际调用 2 次，拿到 `WB-101`，两次请求的幂等键与原始 JSON 相同。返回 `400` 时只发送 1 次，持续返回 `503` 时发 2 次并交回最终状态。实际请求日志逐条核对了方法、路径、请求头、请求体和响应状态。

根项目回归 11 项通过，3 项依赖 RocketMQ Broker 的测试按现有条件跳过。本轮实测范围为发货客户端和本地模拟 HTTP 服务，承运商的幂等存储由对方测试环境验证。首页、组件目录、服务治理分册和学习路线均已加入入口。[运行教程](../labs/wiremock-shipment-retry/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/386c3bb552f5006064d7750adcd71cee7fb53561)

## 2026-12-01 · jOOQ 订单列表游标分页

从 `58d7443` 盘点首页、组件目录、现有实验和近期提交。MyBatis 示例已覆盖条件更新和乐观锁，OpenSearch 有服务端快照分页，关系数据库列表的双字段游标仍缺运行示例。Kafka 共享消费组也值得补充，本轮优先收录此前没有的 jOOQ，通过真实 JDBC 查询比较新订单插入后的两种分页结果。[jOOQ SEEK](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/seek-clause/) · [3.21.10 源码](https://github.com/jOOQ/jOOQ/tree/version-3.21.10)

在 macOS 26.5 ARM64 上使用 Corretto 21.0.5 和 OpenJDK 25 分别运行 `./mvnw -B -ntp -f labs/jooq-seek-pagination/pom.xml clean verify`，两项测试均通过。jOOQ 开源版 3.21.10 搭配 H2 2.5.252。第一页为 `[105, 104]`，另一 JDBC 会话提交订单 106 后，以行数偏移查询第二页得到 `[104, 103]`。用订单 104 的创建时间和 ID 继续读取，得到 `[103, 102]`、`[101]` 后结束。同时间戳用例以每页一条读取，依次得到 `[3]`、`[2]`、`[1]`。

验证范围为固定排序下的新订单插入和相同时间戳的边界。根项目 JDK 17 回归 11 项通过，3 项依赖 RocketMQ Broker 的测试按既有条件跳过。首页、组件目录、数据库分册和学习路线均已加入入口。[运行教程](../labs/jooq-seek-pagination/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/503d2a920c97dce06dd5bef7b7d1f3cc281c5821)

## 2026-12-01 · Kafka Share Group 同分区领用和释放重投

从 `1944695` 检查首页、组件手册、现有实验和近期提交。Kafka 现有教程覆盖普通消费组的位点续读、历史重放和 Connect。RabbitMQ 与 JetStream 已有各自的确认场景，Kafka 共享组还有逐条确认的使用缺口。本轮选择单分区发货任务，验证一个 Worker 持有记录时，同组另一 Worker 仍可取得该分区的其他记录。[Kafka 4.4 Java API](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaShareConsumer.html) · [上游投递测试](https://github.com/apache/kafka/blob/4.4.0/clients/clients-integration-tests/src/test/java/org/apache/kafka/clients/consumer/ShareConsumerDeliveryTest.java)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 使用 Apache Kafka Broker 与 Java 客户端 4.4.0。官方二进制包的 SHA-512 校验通过，摘要为 `f5ceba8a265ab6bb2d68362b1f6859a95e15d60ef92ba83b43fdf065b557dc18e98d6383c15b9977320e25b3a2c8b6f11decb17b0fa6c0f163423793a0eb95cb`。单节点 KRaft 的 `share.version` 为 2，按教程在本机 `19092` 运行并用 `./mvnw -B -ntp -f labs/kafka-share-group/pom.xml -Dkafka.bootstrap.servers=127.0.0.1:19092 clean verify` 实测通过。[下载与校验](https://kafka.apache.org/community/downloads/)

A 保持占用分区 0 的 offset 0 时，B 取得同分区 offset 1 并提交 `ACCEPT`。A 提交 `RELEASE` 后，B 收到同一 offset 0 和相同订单 ID，投递次数从 1 变为 2，随后提交 `ACCEPT`。三次确认均检查了分区级返回结果。另在同版本的单节点 Broker 用独立主题和消费组复跑，结果一致。首页、组件目录、消息手册和学习路线均已加入入口。[运行教程](../labs/kafka-share-group/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/62815825e5d27e98c8b3245e707824f2b01c9d2e)

## 2026-12-01 · Spring MVC 订单 API 版本路由

从 `5f3b298` 检查首页、组件手册和近期提交。现有 Spring Boot 教程集中在数据源、探针和发布，Gateway 已覆盖流量路由，HTTP 接口层缺少使用版本条件保持旧字段的例子。本轮补 Spring MVC 7.1 自带的 API 版本配置，用同一路径为两代客户端提供不同的订单 JSON。[Spring Boot 配置](https://docs.spring.io/spring-boot/4.2/reference/web/servlet.html#web.servlet.spring-mvc.api-versioning) · [Spring MVC 版本配置](https://docs.spring.io/spring-framework/reference/7.1/web/webmvc/mvc-config/api-version.html) · [ApiVersionConfigurer 源码](https://github.com/spring-projects/spring-framework/blob/v7.1.0/spring-webmvc/src/main/java/org/springframework/web/servlet/config/annotation/ApiVersionConfigurer.java)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 上运行 `./mvnw -B -ntp -f labs/spring-mvc-api-version/pom.xml clean verify`，Spring Boot 4.2.0 / Spring MVC 7.1.0 / Tomcat 11.0.27 的 4 项真实 HTTP 集成测试通过。再以前台运行打包后的 JAR，请求同一订单地址。缺省版本和显式 1.0 返回旧 `status` 字段，2.0 返回 `state` 对象，三种响应均为 200 且包含 `Vary: API-Version`。3.0 和格式无效的版本均返回 400。测试覆盖本机应用的版本路由、响应结构和响应头。

首页、组件目录、网络编程与发布分册和学习路线均已加入入口。[运行教程](../labs/spring-mvc-api-version/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f43def0593955684614c725590c187d7961d2475)

## 2026-12-01 · Go singleflight 合并热点商品回源

从 `c422451` 检查首页、已有缓存教程和近期提交。Spring Cache + Caffeine 已覆盖 Java 进程内合并加载，Redis Pub/Sub 已覆盖多实例改价失效。本轮选仓库尚未收录的 Go `singleflight`，补发起者取消时如何让同键的等待者继续共享一次查价结果。[包文档与示例](https://pkg.go.dev/golang.org/x/sync@v0.19.0/singleflight) · [v0.19.0 源码](https://github.com/golang/sync/blob/v0.19.0/singleflight/singleflight.go)

在 macOS 26.5 ARM64、Go 1.24.2、`golang.org/x/sync v0.19.0` 下运行 `go vet -mod=readonly ./...` 与 `go test -mod=readonly -race -count=50 -timeout=60s -v ./...`，均通过。在真实本机 HTTP 测试服务上，首个调用取消时得到 `context.Canceled`，其他两个调用随后共享 `1280` 分的价格，上游只收到 1 次 GET。上一轮结束后再查得到 `1290` 分，总请求数增到 2。临时对照把回源上下文改绑首个调用方，测试按预期检出共享查询随首个调用被取消。

验证范围为一个 Go 进程、同一商品键的在途请求与单调用方取消。首页、组件目录、搜索与缓存分册及学习路线均已加入入口。[运行教程](../labs/go-singleflight-price/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fbb7811237e066366575726a58045b08bab54009)

## 2026-12-01 · 本次手动维护的持续复验

- **Kafka Share Group**。15:28:39 至 15:38:39（北京时间），在同一个 Kafka 4.4.0 单节点 Broker 上使用不同主题和共享组持续执行 14 轮，全部通过。逐轮核对 B 在 A 占用 offset 0 时仍能接受 offset 1，以及 A 释放后同一个 offset 0 以投递次数 2 被 B 接受。
- **Spring MVC**。15:34:40 至 15:42:40（北京时间），保持同一个打包应用运行，每 20 秒请求五种版本输入，共 25 轮、125 次 HTTP 请求。缺省版本和 1.0 返回旧 JSON，2.0 返回新 JSON，三个成功响应均带 `Vary: API-Version`，未知与非法版本均为 400。
- **对照和整体验证**。从 GitHub 干净检出 `3bccffb`，四个新教程、根项目和 WireMock 回归均通过。临时副本删除 jOOQ 游标的第二个排序键，两个测试都检出相同时间戳的订单被跳过。把 Spring MVC 缺省版本改成 2.0，兼容旧客户端的断言按预期失败。
- **CI**。`3bccffb` 的首次验证遇到 Maven Wrapper 从 Central 下载 Maven 3.9.11 失败。同一提交重跑失败任务后通过。[GitHub Actions](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/46599451628)

## 2026-12-01 · Bucket4j 门店报价限流与 Retry-After

从 `e57db9f` 盘点首页、组件目录、现有实验和近期提交。Sentinel 已覆盖商品热点参数规则，Redisson + Valkey 已覆盖多个报价服务实例共用总额度，仓库尚缺用令牌桶按门店返回 HTTP 重试时间的示例。本轮收录 Bucket4j，验证进程内门店额度、突发请求和连续补发。[8.23.0 发行记录](https://github.com/bucket4j/bucket4j/releases/tag/8.23.0) · [ConsumptionProbe](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/ConsumptionProbe.java)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Bucket4j 8.23.0 上运行 `./mvnw -B -ntp -f labs/bucket4j-http-quota/pom.xml clean verify`。3 项测试通过。真实 HTTP 中，同店 3 次成功后第 4 次返回 429 和 `Retry-After: 2`，另一门店仍成功。时钟到 1.999 秒还会收到 429，等待提示为 1 秒。到 2 秒正好恢复一笔。冻结时钟向同店并发发送 8 次，3 次为 200、5 次为 429。

在临时对照中，把连续补发改为整周期补发，测试检出等待时间从 2 秒变为 6 秒。两家店误用同一个桶时，测试检出第二家也被限流。根项目回归 11 项通过，3 项依赖 RocketMQ Broker 的用例按既有条件跳过。首页、目录、服务治理分册和学习路线均已加入入口。[运行教程](../labs/bucket4j-http-quota/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c713e0f682b18e87e5e227c472830e2ca7f9fef4)

## 2026-12-01 · Spring for GraphQL 批量查询订单仓库

从 `dd1525d` 检查首页、组件目录和已发布实验。Spring MVC 已覆盖版本路由，gRPC/Protobuf 已覆盖服务调用，仓库尚无 GraphQL 按请求选择字段和批量关联的示例。本轮收录 Spring for GraphQL，通过真实 HTTP 和 H2 SQL 统计验证订单列表的仓库查询次数。[BatchMapping 说明](https://docs.spring.io/spring-graphql/reference/controllers.html) · [官方请求执行示例](https://docs.spring.io/spring-graphql/reference/request-execution.html)

用 macOS 26.5 ARM64、OpenJDK 17.0.16、Spring Boot 4.2.0、Spring for GraphQL 2.1.0、GraphQL Java 26.1、H2 2.5.252 和 Tomcat 11.0.27，运行 `./mvnw -B -ntp -f labs/spring-graphql-batch-orders/pom.xml clean verify` 通过。三个真实 HTTP 请求的仓库 SQL 增量依次为 0、1、1。订单 101、102 共用 North Hub，103 使用 South Hub，两个仓库在一次 `IN` 查询中返回。

隔离对照改为逐单查仓，返回相同数据时实际执行 3 次点查，测试按预期失败。独立启动打包 JAR 也返回正确的关联数据。首页、组件目录、网络分册和学习路线均加入入口。[运行教程](../labs/spring-graphql-batch-orders/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/441b5c5401f07fad49cd5da911922b4ea6a740ec)

## 2026-12-01 · Jib Maven 直接构建分层 OCI 镜像

从 `9dddd40` 盘点首页、容器构建分册和近期提交。仓库已有 Dockerfile、BuildKit 和 Compose，Java 服务通过 Maven 导出镜像并核对业务类与依赖层的示例还缺少。本轮收录 Jib，实测固定基础镜像后重复构建的摘要，以及仅改变应用类时的层复用。[Jib Maven 3.5.2](https://github.com/GoogleContainerTools/jib/releases/tag/v3.5.2-maven) · [本地归档示例](https://github.com/GoogleContainerTools/jib/tree/v3.5.2-maven/jib-maven-plugin#build-an-image-tarball)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 使用 Jib Maven 3.5.2，运行 `python3 labs/jib-java-layered-tar/verify.py` 两次。每次用经固定摘要的 Distroless Java 17 基础镜像构建 Linux ARM64 OCI 归档，首次在线、后两次离线复用隔离缓存。两次同输入构建的镜像摘要均为 `sha256:15681e353294c624521d113da6e63d55d896bcf4e99e536bc4dfcc4a2a830967`。将订单状态从 `ready` 改为 `shipped` 后，镜像摘要变为 `sha256:4ff74e66954cdb453f39b6bcf102327f59de31f510836a5c3a38463a8483f1d3`，只有类层摘要发生变化，依赖层仍以 `bc18212b03d9` 开头。

脚本重新计算实际归档的 manifest、配置和校验到的应用层摘要，并用宿主 Java 执行归档中的类与 Gson，得到 `ready`、`ready`、`shipped`。验证范围是 OCI 构建产物和应用入口，临时归档及缓存已清理。首页、组件目录、构建分册和学习路线均已链接。[运行教程](../labs/jib-java-layered-tar/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/36b01ddfb1757bcf5f7c81a115c75ac018ebe0cb)

## 2026-12-01 · Buf CLI 检查 Protobuf 订单事件变更

从 `9def97d` 检查首页、目录、消息与网络分册。已有 Apicurio + Avro 版本兼容教程，以及 gRPC 的 Protobuf 接口生成。仓库还缺 Protobuf 提交前的兼容性检查。本轮收录 Buf CLI，并用同一业务事件区分生成接口和二进制格式的要求。[Buf 1.75.0 发行记录](https://github.com/bufbuild/buf/releases/tag/v1.75.0) · [规则说明](https://buf.build/docs/breaking/rules/)

在 macOS 26.5 ARM64 用官方 Buf 1.75.0 和 Python 3.13.7 运行 `python3 labs/buf-protobuf-breaking/verify.py --buf /path/to/buf`。官方 Darwin ARM64 二进制的 SHA-256 校验通过，摘要 `f71b009ebd8530b12fd85b060c6c245e15d6e5110ccc8da48d8b6fa71e59330b`。四份协议的 lint、build 均通过。新增 `optional trace_id` 在 FILE 和 WIRE 都通过。tag 1 从 `string` 改为 `uint64` 时，两种规则各自报类型兼容错误。仅改字段名时，FILE 检出字段名和 JSON 名称变化，WIRE 通过。脚本按用例核对了拒绝退出码 100、诊断文件和规则 ID。

另用 `buf build -o` 固化已发布基线的二进制描述符，添加可选字段仍可通过检查。把应失败的类型改回原类型，脚本按预期检出拒绝条件未触发。首页、组件目录、网络分册和学习路线均已链接。[运行教程](../labs/buf-protobuf-breaking/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2946e73c1d4174968d967694385c3a9fd67347dc)

## 2026-12-01 · Elasticsearch Bulk 商品失败条目补写

从 `7b8e860` 检查首页、搜索分册和现有实验。Lucene 已有进程内索引刷新实验，OpenSearch 已覆盖 PIT 分页，ES 只有用法手册。本轮回应商品索引实测需求，补 ES 服务端批量写入，并说明如何接入 PostgreSQL Outbox 与 Kafka 的商品同步流程。[9.5.7 发行记录](https://github.com/elastic/elasticsearch/releases/tag/v9.5.7) · [Bulk API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-bulk) · [刷新参数](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/refresh-parameter)

在 macOS 26.5 ARM64 用 Elasticsearch 9.5.7 官方发行包、自带 JDK 和 Python 3.13.7，运行 `python3 labs/elasticsearch-bulk-retry/verify.py /path/to/elasticsearch-9.5.7`，两次从临时单节点实测通过。Darwin ARM64 发行包官方 SHA-512 校验通过，摘要为 `a2c6ff3bffcb47d09c31763f90efb3539c29e90b2fc0334c4f993553e2706a110a98f9c5aab12c8dd6024087f28d40a60dbbf080d13a9e86c2dcdce0e58b4925`。

首批 Bulk 的 HTTP 状态为 200，`errors=true`，SKU-101 为 201，SKU-102 因 `stock` 违反 Mapping 为 400。第一次搜索只见 SKU-101。修正库存，并用响应中的失败结果组装补写批次，仅发送 SKU-102。第二次搜索返回两件商品，SKU-101 的版本、序列号和主分片任期保持不变。本机剩余空间触发默认磁盘水位，本次只对临时环回节点关闭该检查。脚本自动停止节点并清理运行目录。首页、组件目录、搜索分册和学习路线均加了入口。[运行教程](../labs/elasticsearch-bulk-retry/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cf92c1875a53057f0d40b96a6f2409a90aa4ea59)

## 2026-12-01 · 本次五项维护的持续复验

- **Spring for GraphQL**。在同一个应用和 H2 进程持续 725 秒，30 轮共发出 90 次 HTTP 请求。每轮只查订单字段、关联仓库和下一次关联请求分别新增 0、1、1 次仓库 SQL，总数为 60。
- **Elasticsearch**。17:42:51 至 17:49:17（北京时间），同一个 Elasticsearch 9.5.7 临时节点用独立索引通过 20 轮验证，包含 40 次 Bulk 调用和 40 次搜索。对照组额外重写已成功的 SKU，版本和序列号断言按预期检出。
- **整体验证**。从 GitHub 干净检出 `86e5922`，Bucket4j、Spring for GraphQL、Jib、Buf 和 Elasticsearch 均按教程复跑通过。根项目 11 项通过，3 项依赖 RocketMQ Broker 的测试按既有条件跳过。核对 42 个相对链接和 5 段 Shell 命令的语法。[通过的 GitHub Actions](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/46618862682)

## 2026-12-02 · PgBouncer 让多个发货服务共用 PostgreSQL 连接

从 `dfdbeaa` 检查首页、组件目录、既有实验和近期提交。HikariCP + H2 已覆盖单应用池耗尽，PostgreSQL + JDBC 已覆盖提交后通知和补扫。本轮收录此前未覆盖的 PgBouncer，用发货状态更新验证多个客户端如何共享 PostgreSQL 后端，以及后端被事务占用时如何确认排队。[PgBouncer 1.26.1](https://github.com/pgbouncer/pgbouncer/releases/tag/pgbouncer_1_26_1) · [事务池配置](https://www.pgbouncer.org/config.html#pool_mode) · [SHOW POOLS](https://www.pgbouncer.org/usage.html#show-pools)

在 macOS 26.5 ARM64、Docker Engine 27.3.1 和 Python 3.13.7 上运行 `python3 labs/pgbouncer-transaction-pool/verify.py`。PgBouncer 1.26.1 编译自官方源码，构建校验 SHA-256 为 `00886a2994b4844cd37110970df777772cfc42a74c400522c82fba509a3f42d9`，数据库为 PostgreSQL 17.12。首次运行和干净检出复跑均通过。A 将订单 101 改为 `READY` 并保持事务打开，独立观察连接仍读到 `PENDING`，PgBouncer 报告 `cl_waiting=1`、`sv_active=1`。提交后 A 的前端保持打开，B 分别在两次运行中复用了 PID 123、128，并读到 `READY`。

本轮实测覆盖 PgBouncer 与 PostgreSQL 的真实连接及 SQL 结果。Spring Boot JDBC 地址和不同会话特性的用法作为接入说明。根项目回归 11 项通过，3 项依赖 RocketMQ Broker 的用例按既有条件跳过。首页、组件目录、数据库分册和学习路线均加入入口。[运行教程](../labs/pgbouncer-transaction-pool/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a16cdf947ba33259d85bcaa6d0668e1e35ddc1ef)

## 2026-12-02 · ProxySQL 复用 MySQL 发货事务连接

从 `b59b54d` 检查首页、已有实验和近期提交。PgBouncer 实验覆盖了 PostgreSQL 事务连接池，MySQL 已有行锁和任务领取示例。本轮选 ProxySQL，验证使用 MySQL 的多个发货服务能否共享后端连接，以及如何通过管理端定位占用与等待。[ProxySQL 3.0.13](https://github.com/sysown/proxysql/releases/tag/v3.0.13) · [后端配置](https://proxysql.com/documentation/backend-server-configuration/) · [连接复用](https://proxysql.com/documentation/multiplexing/)

在 macOS 26.5 ARM64、Docker Engine 27.3.1 和 Python 3.13.7 上运行 `python3 labs/proxysql-mysql-multiplexing/verify.py`，使用固定镜像摘要的 ProxySQL 3.0.13 和 MySQL 8.4.13。首次通过与干净检出复跑均观察到 A 持有 MySQL 连接 11 时 `ConnUsed=1`、`ConnFree=0`，B 显示为 `Connect` 且后端为空，直连查询读到 `PENDING`。A 提交并保留前端连接后，B 的原查询复用连接 11 并读到 `READY`。

实测范围为 MySQL CLI、ProxySQL 和 MySQL 的真实联调。Spring Boot、MyBatis 与 HikariCP 的连接参数用于应用接入说明。根项目 11 项通过，3 项依赖 RocketMQ Broker 的用例按既有条件跳过。首页、组件目录、数据库分册和学习路线均加入入口。[运行教程](../labs/proxysql-mysql-multiplexing/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/740636cb4e60275b1300c3e6eb813fa3730396b3)

在同一个 ProxySQL 和 MySQL 进程上按 18 秒间隔持续复验 7 轮。每轮使用新的客户端会话并重建发货表，所有轮次均确认 A 持有事务期间 B 等待，提交后 B 复用后端连接 12，`ConnOK` 始终为 1。

## 2026-12-03 · MySQL 发货流水的复合索引与执行计划

从 `57fc6a1` 检查首页、组件目录和近期提交。MySQL 已有发货任务行锁及 ProxySQL 连接复用实验，缺少用同一业务查询核对索引收益的方法。本轮选择按门店与日期查询发货流水，用相同数据对照实际访问行数及返回记录。[MySQL EXPLAIN ANALYZE](https://dev.mysql.com/doc/refman/8.4/en/explain.html#explain-analyze) · [复合索引](https://dev.mysql.com/doc/refman/8.4/en/multiple-column-indexes.html)

在 macOS 26.5 ARM64、Docker Engine 27.3.1 和 Python 3.13.7 上运行 `python3 labs/mysql-shipment-index/verify.py`，用固定镜像摘要的 MySQL 8.4.13 生成 20,000 条模拟记录。首次与干净检出复跑均通过。原计划的全表扫描节点分别估算 19,982 和 19,704 行，实际均为 20,000 行。添加 `(shop_id, shipped_at)` 后，优化器自行选择范围扫描，节点实际行数均为 29，前后的查询记录和排序逐行一致。

实测覆盖 MySQL CLI 与 InnoDB，MyBatis 和迁移脚本作为接入说明。根项目 JDK 17 回归 11 项通过，3 项依赖 RocketMQ Broker 的用例按既有条件跳过。首页、组件目录、数据库分册和学习路线均加入入口。[运行教程](../labs/mysql-shipment-index/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8827ef314ccb6c270c1f506bd59b9f9e1210cd67)

## 2026-12-03 · NGINX 摘除 WebSocket 后端并保留旧连接

从 `a228454` 盘点首页、路由分册、近期提交和实验。仓库已有 NGINX 代理 SSE 以及 Netty 直连 WebSocket，本轮补网关升级握手和计划下线一个后端的使用场景。[WebSocket 代理](https://nginx.org/en/docs/http/websocket.html) · [上游状态](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#server)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、NGINX 1.30.8、Netty 4.2.21.Final、Python 3.13.7 和 websockets 16.0 上，运行 `./mvnw -B -ntp -f labs/netty-websocket/pom.xml clean verify` 与 `python3 labs/nginx-netty-websocket/verify.py --nginx /path/to/nginx`。原版 Netty 两项测试通过。用 NGINX 官方源码构建，SHA-256 为 `f867314ada32e717b949930859656c48a72dc6657aec598db58af2f98a40e1c1`。

四次实测与一次干净检出复跑均通过。初始两个 HTTP 101 分别命中 A、B。将 A 标记为 `down` 并重载后，三次新握手均返回 101 并命中 B，原有 A 连接仍回显中文文本。测试范围为计划摘除与平滑重载，首页、组件目录、路由分册和学习路线均已加入口。[运行教程](../labs/nginx-netty-websocket/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ab1e2ad2952478e41eb6ea10891a052a3819a36f)

## 2026-12-03 · RabbitMQ 发货发布者与消费者分权

检查首页、消息分册和既有发布确认实验。仓库已有确认和无路由返回，缺少按资源拆分发货发布者、消费者及拓扑管理者的真实授权示例。本轮在单独的 `shipping_lab` vhost 把写交换机、读队列和声明拓扑拆给不同账号。[RabbitMQ 4.4.1](https://github.com/rabbitmq/rabbitmq-server/releases/tag/v4.4.1) · [权限表](https://www.rabbitmq.com/docs/access-control#authorisation-how-permissions-work)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 与 Docker Engine 27.3.1 下，用 RabbitMQ 4.4.1 官方镜像和 Java Client 5.38.0，运行 `sh labs/rabbitmq-shipment-permissions/verify.sh` 两次均通过。发布者读队列、消费者写交换机、两者主动声明队列，四个操作分别收到 AMQP `403 ACCESS_REFUSED`，且只关闭相应 Channel。

使用同样的连接新开 Channel，发布方收到 `order-101` 的确认，消费方读到原始消息并手动 ACK，随后队列为空。覆盖 AMQP 0-9-1 的资源授权与真实读写。首页、组件目录、消息分册和学习路线均已加入口。[运行教程](../labs/rabbitmq-shipment-permissions/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ec94beec3b9db0a2dca7a1815925d3d2f94d0cbf)

## 2026-12-03 · Spring Session 与 Redis 跨实例共享登录

检查首页、缓存分册和近期提交。已有 Redis 广播缓存失效与 Caffeine 多实例缓存实验，缺少跨实例读写 HTTP 会话和统一退出的示例。本轮用登录后编辑订单草稿验证 Spring Session、Spring Security 与 Redis 的分工。[Spring Session 官方示例](https://docs.spring.io/spring-session/reference/guides/boot-redis.html) · [Spring Security 退出](https://docs.spring.io/spring-security/reference/servlet/authentication/logout.html)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Python 3.13.7、Docker Engine 27.3.1 上，运行 `python3 labs/spring-session-redis/verify.py`。Spring Boot 4.2.0、Spring Session 4.2.0、Spring Security 7.2.0、Tomcat 11.0.27 搭配固定摘要的 Redis 8.12.0。两次实测加一次干净检出复跑均通过。A 登录轮换 Cookie，B 用同一会话和有效 CSRF 令牌把草稿数量改为 2，A 读到 2。Redis 会话 hash 存有草稿且 TTL 为 300 秒。

从 B 退出后 Redis hash 删除，主动重放原 Cookie 时，A、B 均返回 401。实测为同一 Redis 与两个独立 JVM 的顺序 HTTP 请求，首页、组件目录、缓存分册和学习路线均加入口。[运行教程](../labs/spring-session-redis/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/23df6d71dbb6fc1370a54ac321c2f286e94b0e8e)

## 2026-12-03 · Druid 归组 MySQL 发货查询与慢查询统计

查看数据库分册、MySQL 索引实验与 HikariCP 池耗尽实验。MySQL 已能定位单次查询的访问行数，仓库缺少从 Java 连接池统计一类查询执行频率和慢调用的示例。本轮收录 Druid 的 `StatFilter`，比较实际业务返回和池内统计。[Druid 1.2.28](https://github.com/alibaba/druid/releases/tag/1.2.28) · [StatFilter 源码](https://github.com/alibaba/druid/blob/1.2.28/core/src/main/java/com/alibaba/druid/filter/stat/StatFilter.java)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 与 Docker Engine 27.3.1 下，用 Druid 1.2.28、Connector/J 26.10.0 与 MySQL 8.4.13，运行 `sh labs/druid-mysql-stat/verify.sh`。两次实测和一次干净检出复跑均通过。绑定不同订单号并使用不同格式的 SQL，分别得到 `READY` 和 `SHIPPED`。固定条件 `deleted=0` 被转成占位符，发货查询模板的成功计数为 2，错误为 0。

独立的 `SLEEP(0.75)` 查询返回 0，测得 754–755 ms，500 ms 阈值回调触发一次。关闭 JDBC 连接后池中借出数为 0、空闲数为 1。实测覆盖 JDBC 与 MySQL，观察数据为 SQL 模板与计数。首页、组件目录、数据库分册和学习路线均已加入口。[运行教程](../labs/druid-mysql-stat/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2b83bd67d5749d3e5dc4b63b26de2c26913a50ee)

## 2026-12-03 · ShardingSphere-JDBC 路由 MySQL 订单分表

检查首页、数据库分册、已发布的 MySQL 行锁、连接复用、复合索引和 Druid 查询统计实验。仓库缺少对同一个逻辑表核对实际物理分表范围的示例。本轮收录 ShardingSphere-JDBC，比较订单号查询和后台状态筛选。[5.5.3 发布记录](https://github.com/apache/shardingsphere/releases/tag/5.5.3) · [分片路由文档](https://shardingsphere.apache.org/document/5.5.3/en/reference/sharding/route/)

在 macOS 26.5 ARM64、OpenJDK 17.0.16 与 Docker Engine 27.3.1 下，运行 `python3 labs/shardingsphere-mysql-orders/verify.py`，使用 ShardingSphere-JDBC 5.5.3、HikariCP 6.3.3、Connector/J 9.7.0 和真实 MySQL 8.4.13。两次实测和一次干净检出复跑均通过，直连物理表确认订单 1001 位于 `t_order_1`，1002 位于 `t_order_0`。

JDBC 从逻辑表按两个订单号分别查询，每次 MySQL 只收到访问对应分表的一条 SELECT。只筛选 `NEW` 状态时，MySQL 分别收到访问两张表的查询，应用按订单号合并返回 1001 和 1002。物理访问范围由临时数据库的查询日志验证。首页、组件目录、数据库分册和学习路线均已加入口。[运行教程](../labs/shardingsphere-mysql-orders/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/adc3d95ef5703b6da564a9d97d601b5c062d2d37)

## 2026-12-03 · 五项实验的持续复验

- **整体验证**。从 GitHub 干净检出 `ed03fed`，NGINX + Netty、RabbitMQ、Spring Session、Druid 和 ShardingSphere-JDBC 五个新实验复跑通过。核对 35 个相对链接和 6 段 Shell 命令。根项目 JDK 17 回归 11 项通过，3 项依赖 RocketMQ Broker 的用例按既有条件跳过。
- **对照验证**。在临时检出修改单一条件，五个实验分别检出了 NGINX 漏传升级头的 400、Spring Session 命名空间不同的 401、Druid 关闭归组后变成两条 SQL 统计、RabbitMQ 发布者被错误授予读取权限，以及取模规则反转导致订单进错分表。
- **NGINX + Netty**。平滑重载后持续 300.020 秒，同一条 A WebSocket 完成 13 次回显。期间新建的 13 条连接均通过 B 获得 HTTP 101 和回显。
- **Spring Session**。同一对 Spring JVM 和一个 Redis 持续运行 390.425 秒，完成 11 轮登录、跨实例读写和退出。22 次旧 Cookie 重放全部返回 HTTP 401，每轮退出后 Redis 会话键数量为 0。
- **会话自然过期**。另用原配置登录 A，在 B 确认会话可用后停止请求。Redis 会话键约在 300.3 秒空闲后过期，原 Cookie 随后在 A、B 均收到 HTTP 401。
- **RabbitMQ**。同一个 Broker 持续 361.8 秒，按 45 秒间隔用新客户端完成 9 轮。36 次被拒的资源操作均返回 403，9 条合法订单消息正常发布并确认。随后另建库存 vhost，两个发货账号都收到 Connection 级的 530。扩展后的两项 JUnit 用例通过。[vhost 验证提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e4367f266c139b302bb3c0e2e327e116390eb44d)
- **CI**。`ed03fed` 首次遇到 Maven Wrapper 下载 Maven 3.9.11 失败。同一提交重跑失败任务后通过。[GitHub Actions](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/47019060438)

## 2026-12-03 · Spring Framework 限制承运商报价并发

从 `630199d` 检查首页、服务治理分册和近期提交。Bucket4j 已验证门店额度，Resilience4j 已验证下游重试和熔断，Spring 原生的代理方法并发限制还缺实测。本轮选 `@ConcurrencyLimit` 的快速拒绝策略，用真实 HTTP 请求验证到达供应商的数量。[Spring Resilience](https://docs.spring.io/spring-framework/reference/core/resilience.html) · [7.1.0](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Spring Framework 7.1.0 上运行 `./mvnw -B -ntp -f labs/spring-concurrency-limit/pom.xml clean test`。两个请求在本机 HTTP 服务端保持在途，第三次调用立即抛出 `InvocationRejectedException`，供应商计数仍为 2。放行后两个旧报价均正常返回，随后新的报价也成功，总请求数为 3。范围为单个 Spring Bean 的代理调用与实际下游 HTTP。首页、组件目录、服务治理分册和学习路线均有入口。[运行教程](../labs/spring-concurrency-limit/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9df7c0e1efe7b56f0a098171817d7d0f92864f38)

## 2026-12-03 · MySQL 补写运费时保留人工备注

检查首页、数据库分册、现有 MySQL 索引与发货任务实验。按外部运单号重复写入时，仓库还缺少主键、备注和审计记录的验证。本轮用同样的运费更正对照 `REPLACE` 与按列更新。[REPLACE](https://dev.mysql.com/doc/refman/8.4/en/replace.html) · [唯一键更新](https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html)

在 macOS 26.5 ARM64、Docker Engine 27.3.1 与固定摘要的 MySQL 8.4.13 上运行 `sh labs/mysql-callback-upsert/verify.sh` 两次通过。两笔运费均为 1,200 分。替换写入改了主键，人工备注回到默认值，真实触发器依次记录删除旧主键和插入新主键。按列更新保留主键和人工备注，只记录一次更新。验证范围为单个唯一键冲突与单机 InnoDB。首页、组件目录、数据库分册和学习路线已同步。[运行教程](../labs/mysql-callback-upsert/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e6bfec86c3953d14b4227b0506bbdeaadd48edb4)

## 2026-12-03 · Nacos 同名接单配置按服务热更新

检查首页、服务治理分册和近期的协调配置实验。Nacos 已有灰度和实例元数据说明，缺少 Java 服务分别监听同名配置、并检查规则实际生效的例子。本轮在同一命名空间用两个分组分别管理订单与仓库每分钟接单的上限。[Nacos Java SDK](https://nacos.io/en/docs/latest/manual/user/java-sdk/usage/) · [Nacos 3.3.1](https://github.com/alibaba/nacos/releases/tag/3.3.1)

在 macOS 26.5 ARM64、Docker Engine 27.3.1、OpenJDK 17.0.16 上运行 `sh labs/nacos-order-config/verify.sh`。Nacos 3.3.1 服务端与同版 Java SDK 的初测和独立复跑通过。先把仓库上限从每分钟 48 单改到 30 单，订单组仍为 120 单。再把订单组上限改为每分钟 180 单，第 136 单可从拒绝变为接收，仓库仍为 30 单。两个独立客户端均核对读值与回调。首页、目录、服务治理分册和学习路线已更新。 [运行教程](../labs/nacos-order-config/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9599b888a63f821f8c9bbbdc9137453641fabee4)

## 2026-12-03 · MongoDB 恢复离线订单消费者的读位点

检查首页、数据同步分册和近期 CDC 实验。现有续读示例主要覆盖关系库和 Kafka Connect。MongoDB 订单状态保存在文档集合时，可以直接订阅 MongoDB 变更流，本轮验证独立消费者重启和投影追平。[变更流](https://www.mongodb.com/docs/v8.0/changeStreams/) · [PyMongo 续读](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/monitoring-and-logging/change-streams/)

在 macOS 26.5 ARM64、官方 MongoDB 8.0.38 单节点副本集、Python 3.13.7 与 PyMongo 4.20.2 下，依教程运行 `verify.py --mongod /path/to/mongod`，初测和独立复跑通过。第一个消费者以 PAID 保存检查点并退出。离线期间三次写入包含 PACKED、备注与 SHIPPED。第二个消费者从磁盘令牌续读，依次应用 PACKED 和 SHIPPED，备注被筛掉，最终仅有一条 SHIPPED 投影，新令牌对应最后一次状态事件。首页、目录、数据同步分册和学习路线已更新。 [运行教程](../labs/mongodb-change-stream-resume/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/96198e11979d819df4861b2a7eba1a1e7009478c)

## 2026-12-03 · OpenBao 给发货看板签发短期只读账号

检查首页、服务治理分册以及 PostgreSQL 日结和连接池实验。已有业务授权和连接复用验证，缺少动态数据库账号发放、回收和连接切换。本轮收录 OpenBao 数据库 Secrets Engine，通过 PostgreSQL 验证实际权限与撤销边界。[OpenBao PostgreSQL 插件](https://openbao.org/docs/secrets/databases/postgresql/) · [租约 API](https://openbao.org/docs/api/system/leases/)

在 macOS 26.5 ARM64、Python 3.13.7、Docker Engine 27.3.1、固定摘要的 OpenBao 2.7.3 与 PostgreSQL 17.12 上，运行 `python3 -B -u labs/openbao-postgres-credentials/verify.py` 实测及复跑通过。应用可申请 60 秒租约，读数据库配置返回 HTTP 403。临时账号读到订单 101 的 READY，错误密码登录失败，UPDATE 返回 SQLSTATE 42501。同步撤销删除账号并拒绝新认证，原连接仍执行 SELECT 1。首页、目录、分册和学习路线已更新。 [运行教程](../labs/openbao-postgres-credentials/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f842c25227a67d464dc4dcd46c973171e8937799)

## 2026-12-03 · ClickHouse 更正发货金额后按最新版本汇总

检查首页、缓存分析分册和既有 ClickHouse 支付汇总。原示例验证增量聚合与去重，本轮补同一发货记录的重复投递、旧版本迟到和金额更正，观察普通报表和当前值查询的差异。[ReplacingMergeTree](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree) · [chDB 4.0.2](https://github.com/chdb-io/chdb/releases/tag/v4.0.2)

macOS 26.5 ARM64、Python 3.13.7、chDB 4.0.2 内置 ClickHouse 25.8.2.1。运行 `python -B labs/clickhouse-versioned-shipments/verify.py`，真实 ClickHouse 表在合并前普通聚合为 4 行 4,800 分，FINAL 为 2 行 2,300 分，保留门店 101 的更正 1,500 分和门店 202 的 800 分。恢复并执行实验合并后，普通聚合也为 2 行 2,300 分。首页、目录、分册和学习路线已更新。 [运行教程](../labs/clickhouse-versioned-shipments/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/42386e0884007f0b8de55cb1caf8a490cf0fb544)

## 2026-12-03 · etcd Watch 历史压缩后恢复派单 Worker

核对首页、服务治理分册和既有 etcd 租约选主实验。选主验证执行资格，派单副本的本地 Worker 列表还需要能处理断线期间的覆盖和删除。本轮补足旧 Watch 修订号不可用后的完整恢复过程。[etcd 历史压缩](https://etcd.io/docs/v3.6/dev-guide/interacting_v3/#compacted-revisions) · [一致性保证](https://etcd.io/docs/v3.6/learning/api_guarantees/)

macOS 26.5 ARM64、Go 1.24.2、校验过的 etcd 3.6.8 官方二进制与同版客户端，运行 `sh labs/etcd-watch-compaction/verify.sh` 初测和独立复跑通过。Watch 从修订号 3 开始时返回 CompactRevision=4。修订号 4 的全量快照移除了已删除 Worker；从 5 恢复收到读取和建连之间的更新，修订号 6 的事务再删除一个 Worker 并新增一个。端口冲突对照中独立已有实例留在修订号 1，未写入实验键。首页、目录、分册和学习路线已更新。 [运行教程](../labs/etcd-watch-compaction/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e1989df961af5a2c8ae62c0626ea0b99caec9214)

## 2026-12-03 · OpenTelemetry 尾采样保留出错的发货链路

核对首页、服务治理分册、Java 链路传播和 Tempo 查询。现有实验覆盖生成、传递与查询，缺少按完整链路决定保留哪些 Trace 的 Collector 验证。本轮用承运商出错、发货入口仍返回成功的链路，核对诊断所需的父子跨度同时导出。[官方尾采样配置](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/v0.166.0/processor/tailsamplingprocessor) · [Collector Contrib 0.166.0](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0)

在 macOS 26.5 ARM64、Python 3.13.7 和摘要校验过的 Collector Contrib 0.166.0 上，运行 `python3 -B labs/otel-tail-sampling-errors/verify.py --collector /path/to/otelcol-contrib`，初测和独立复跑通过。三个 OTLP HTTP 请求分别提交 3 个跨度，采样计数保留 1 条、舍弃 1 条。真实导出两个跨度，同一 Trace ID 下成功父跨度与 ERROR 子跨度的父子 ID 匹配，健康 Trace 未导出。改成只匹配 OK 时验证器能检出异常计数。首页、目录、分册和学习路线已更新。 [运行教程](../labs/otel-tail-sampling-errors/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e79995d74cff5de41aed2b73ebca1d1b93891cca)

## 2026-12-03 · Caffeine 热点履约时间异步刷新与硬过期

检查首页、缓存分册和现有 Caffeine 实验。现有配置样例演示刷新，Spring Cache 实验展示改价事务和 Redis 通知。本轮补上真实慢回源、并发读、后台失败与过期后的行为，区分展示可接受的短时旧值和必须重新查的状态。[Caffeine Refresh](https://github.com/ben-manes/caffeine/wiki/Refresh) · [3.3.1](https://github.com/ben-manes/caffeine/releases/tag/v3.3.1)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Caffeine 3.3.1 和 Java HTTP 客户端上运行 `./mvnw -B -ntp -f labs/caffeine-refresh-http/pom.xml clean test`，实测和三次干净检出复跑均通过。暂停真实 HTTP 响应时，24 个并发读都获得 48 小时的旧值，下游只收到一次刷新。成功更新到 72 小时。后一轮 HTTP 503 保留旧值，距上次成功写入 21 秒后同步回源并收到 503。后端恢复后重新获得 96 小时。首页、目录、分册和学习路线已更新。 [运行教程](../labs/caffeine-refresh-http/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5ec82bc317a1baf5bdf82ded43e972b85334bc78)

## 2026-12-03 · MySQL 运费更正保留已有签收单

复查运费补写的真实关系数据。在相同的触发器与同一唯一键冲突下增加签收单子表，用 `ON DELETE CASCADE` 核对两种写入是否会影响原主键引用。[MySQL 外键动作](https://dev.mysql.com/doc/refman/8.4/en/create-table-foreign-keys.html)

固定摘要的 MySQL 8.4.13 实测通过。两笔各有一张签收单。`REPLACE` 触发父行删除，按原主键查询确认签收单被级联删除。按列更新保留原主键和 `receipt-upsert-101`，金额与审计结果仍正确。首页、目录、分册和学习路线已补入口说明。 [运行教程](../labs/mysql-callback-upsert/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83a0ca135b0bad64a501782774ef54472f02ed73)

## 2026-12-03 · VictoriaMetrics 对多实例发货计数去重置后汇总

检查首页、Prometheus 探针和告警规则、Micrometer 耗时示例。现有验证关注抓取和告警，缺少多实例计数器重置时的看板聚合。本轮收录 VictoriaMetrics，比较先按实例计算与先求和，并核对预发标签过滤。[单节点接入](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/) · [MetricsQL increase](https://docs.victoriametrics.com/victoriametrics/metricsql/#increase)

在 macOS 26.5 ARM64、Python 3.13.7 与校验过的官方 VictoriaMetrics v1.157.0 上，通过本地写入和查询 API 导入并核对 3 条序列的 12 条固定样本。生产实例 A 重置一次，生产总量 80，其中东仓 20、西仓 60。直接期末减期初为 -30，先求和再算增量为 57，漏掉生产环境筛选为 230。初测与干净检出复跑通过。首页、目录、分册和学习路线已更新。 [运行教程](../labs/victoriametrics-shipment-counter/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a285c563728b41c3a8237e9808dd90248e95e74e)

## 2026-12-03 · Memcached CAS 避免并发覆盖库存展示值

检查首页、缓存分册和 MySQL 库存教程。已有 Redis 和 JVM 缓存，缺少 Memcached 版本条件写入的真实示例。本轮用独立连接验证两个展示任务同时读改写的结果，并核对失效后的处理。[文本协议](https://docs.memcached.org/protocols/basic/) · [Memcached 1.6.46](https://github.com/memcached/memcached/wiki/ReleaseNotes1646)

在 macOS 26.5 ARM64、Python 3.13.7 与按官方摘要验证构建的 Memcached 1.6.46、libevent 2.1.13 上实测。两条临时 Unix socket 连接各用 SET 修改从 10 读到的值，最终只到 9。改用 GETS 与 CAS 时，旧标识收到 EXISTS，重新读取后写入成功，最终为 8。清除键后 CAS 返回 NOT_FOUND，键仍缺失。首页、目录、缓存分册和学习路线已更新。 [运行教程](../labs/memcached-cas-stock/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/93e1c1ba6a376ae2631709d1e3e3e32833a59930)

## 2026-12-03 · Caffeine 两份缓存各自刷新同一 SKU

补出热点刷新在多副本使用时的下游次数。用两份独立 LoadingCache 和刷新执行器连接同一个实际 HTTP 服务，核对每份缓存的本地请求合并范围。[Caffeine 刷新说明](https://github.com/ben-manes/caffeine/wiki/Refresh)

JDK 17 与 Caffeine 3.3.1 的两项测试通过，干净检出连续三次通过。每份缓存 12 个同步发起的读，全都在响应放行前得到 48 小时。共享 HTTP 实收两次异步刷新请求。放行后两份缓存各更新至 72 小时，含冷启动共收到四次 HTTP 请求。 [运行教程](../labs/caffeine-refresh-http/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a607cc7c704b022fbe48f890ff90058d91764ee0)

## 2026-12-03 · ClickHouse 跨分区的更正金额对照

在已有运费更正示例增加独立的按上报日分区表，核对业务键的两个版本跨天时，存储合并与查询设置对总金额的影响。[ClickHouse FINAL 分区设置](https://clickhouse.com/resources/engineering/clickhouse-optimize-table-final)

chDB 4.0.2 内的 ClickHouse 25.8.2.1 实测通过。用相同门店与运单把旧版本和更正分别写入连续两天，实验合并后普通查询仍为 2 行、2,500 分。允许跨分区的 FINAL 为 1 行、1,500 分，按分区分别运行 FINAL 又是 2 行、2,500 分。 [运行教程](../labs/clickhouse-versioned-shipments/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9efadfb27861096f6909fa61215b78d9b997671c)

## 2026-12-03 · Prometheus 把两个发货实例的样本写入 VictoriaMetrics

补出计数器示例中的真实采集和传输接法。固定导入适合复现重置数值，本轮同时启动 Prometheus 和 VictoriaMetrics，从两个 `/metrics` 端点实际抓取并经 remote_write 写入，验证看板所需的标签。[Prometheus remote_write](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#remote_write) · [VictoriaMetrics 写入接口](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/#how-to-import-time-series-data)

官方 ARM64 Prometheus 3.16.0 与 VictoriaMetrics 1.157.0 实测、干净检出两次复跑均通过。VictoriaMetrics 导出两个真实抓取地址的生产序列，仓库和远程写入标签均保留。东仓读到 100、102，西仓至少有 1000、1003；采到的点数随抓取时刻变化。原固定样本仍得到生产总量 80。 [运行教程](../labs/victoriametrics-shipment-counter/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/44937ca8e4f0572892f6ae18b997e05614ad1968)

## 2026-12-03 · Spring Kafka 在死信主题隔离坏发货事件

检查 Kafka 续读、共享消费组和 Artemis 死信实验。原有 Kafka 示例关注进度与逐条确认，缺少 Spring Kafka 的阻塞重试、DLT 原始位点和同分区继续处理过程。[Spring Kafka 错误处理](https://docs.spring.io/spring-kafka/reference/kafka/annotation-error-handling.html) · [Kafka 4.4.0](https://github.com/apache/kafka/releases/tag/4.4.0)

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Python 3.13.7、Docker Engine 27.3.1、Spring Kafka 4.2.0 与固定摘要的 Kafka 4.4.0 上运行 `python3 -B -u labs/spring-kafka-shipment-dlt/verify.py`，初测及独立复跑通过。监听器先执行三次 shipment-101，再处理同一分区 offset 1 的 shipment-102。实际死信只有一条，保留原键与 carrier=UNKNOWN，原主题 shipment-events、分区 0、位点 0 均匹配。首页、目录、消息分册和学习路线已更新。 [运行教程](../labs/spring-kafka-shipment-dlt/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d58d8c2af99df456d3af55c14fc2f550e95dbc37)

## 2026-12-03 · Spring Kafka 死信恢复后核对重启位点

在原来的真实 Kafka 死信实验补消费组提交和重启验证，确认失败记录隔离后后续进度已经由 broker 持久化。[Kafka 消费者提交](https://kafka.apache.org/44/javadoc/org/apache/kafka/clients/consumer/KafkaConsumer.html)

相同 Kafka 4.4.0 与 Spring Kafka 4.2.0 环境再次通过。Kafka Admin 查询得到 shipping-worker 的下一位点为 2。关闭原容器，追加 shipment-103 后启动独立的同组容器，只收到位点 2 的这条新记录。DLT 仍只有一条原失败记录，原 topic、partition 和 offset 的断言均通过。 [运行教程](../labs/spring-kafka-shipment-dlt/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/80ec8f2c9233dbf5ae96e6a4d9edf31fe08eb4ca)

## 2026-12-03 · 十二项中间件实验持续复验与清理

本轮从 `630199d` 开始，新增 12 个可运行场景。首页列出各实验的验证命令，组件目录、分册和学习路线都能找到相应入口。

- GitHub 干净检出 `fa2cd2f` 复跑前 11 项实验，`5123d1e` 补验 ClickHouse 跨分区与真实 Prometheus 远程写入，`4b960f5` 复跑 Spring Kafka 死信和同组续读。根项目在 JDK 17 下通过 11 项测试，3 项依赖 RocketMQ Broker 的用例按条件跳过。核对 106 个仓库内相对链接与 79 个官方文档及发布地址。[功能提交的 CI](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/47025849780)
- Spring 并发拒绝及 Caffeine HTTP 刷新对照各连续复跑 10 次，持续 292.05 秒。临时将 Spring 并发上限改为 3 时，第三次请求到达下游并取得 504，实验检出了差异。临时去掉 Caffeine 的刷新配置时，两项测试都检测到实际 HTTP 刷新未开始。
- 同一 Nacos 实例和两个 SDK 客户端运行 270.246 秒。订单组与仓库组各更新 10 次，两个分组的回调与服务端复读均匹配。每轮按当前上限重新检查第 136 单的接单结果。
- 同一 MongoDB 副本集和检查点文件持续复验 351.73 秒。首次处理后重启消费者 10 次，保存 11 个不同的令牌。每轮只应用预期状态，备注被过滤，最终仍只有一条 `DELIVERED` 投影。
- 同一 OpenBao 和 PostgreSQL 运行 240.370 秒，完成 5 次自然到期轮换。旧用户约 60.059–60.221 秒后从 `pg_roles` 消失，旧凭据的新连接均被拒绝，已建立的连接仍能 `SELECT 1`。每次重叠期用新凭据读取的发货状态均为 `READY`。
- 同一 Collector 运行 335.033 秒，接收 36 个跨度，保留 12 条错误链路并舍弃 12 条健康链路。共导出 24 个跨度，每条故障链路的成功父跨度与错误子跨度均匹配。
- Prometheus 以 1 秒间隔抓取两仓，持续远程写入同一 VictoriaMetrics。在初次收到样本后的 280.010 秒内，两仓最终各累计 282 个样本，各轮时间序列与仓库、环境、实例标签均匹配。
- MySQL 对照中，将签收单外键改为 `ON DELETE RESTRICT` 后，`REPLACE` 返回错误 1451。原教程的 `ON DELETE CASCADE` 场景实测删除原签收单，按列更新保留原签收单。
- 同一 Kafka Broker 与 Spring Kafka 消费组持续处理 400.297 秒。10 组发货记录产生 30 次失败调用、10 次正常调用及 10 条独立死信。原分区为 0，原位点依次为 0、2 至 18，最终已提交的下一位点为 20。
- 本轮下载的 MySQL 8.4.13、OpenBao 2.7.3、PostgreSQL 17.12、Nacos 3.3.1 和 Kafka 4.4.0 镜像在各自实测结束后删除。本轮本地 JAR 产物为 0，临时容器、网络、构建目录和下载的原生验证工具已清理。

## 2026-12-03 · DuckDB 合并改版前后的 Parquet 订单导出

检查根 README、数据同步学习路线、现有 DuckDB 日期分区实验与近期提交。既有示例处理同一结构的日期分区，本轮补充订单导出新增字段及改变顺序时，如何保留历史订单并按已知值核对优惠。[合并结构](https://duckdb.org/docs/lts/data/multiple_files/combining_schemas) · [Parquet 读取](https://duckdb.org/docs/stable/data/parquet/overview)

在 macOS 26.5 ARM64、Python 3.13.7 与 DuckDB 2.0.1 上实际写入两份 Parquet 并连续两次运行 `python -B labs/duckdb-parquet-schema/verify.py`。普通读取以旧文件为首时结果保留旧列。启用 `union_by_name` 后交换文件顺序，五条明细与两个渠道汇总均一致。app 有 3 单、4,700 分，2 单优惠已知、合计 200 分；web 有 2 单、4,300 分，优惠已知数为 0、合计为 NULL。旧记录缺字段保持 NULL，新记录明确填写的 0 保持为 0。示例限于增列和列换序，首页、组件目录、分册和学习路线均有入口。 [运行教程](../labs/duckdb-parquet-schema/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b077217e47872ac1b65373c29e49db171920a8d2)

## 2026-12-03 · Litestream 从文件副本恢复 SQLite 发货数据

检查 SQLite 报表快照、进度持久化和现有主库示例。单机发货服务需要在原文件不可用时恢复已复制提交，仓库缺少真正的 WAL 同步和独立恢复流程。[文件复制](https://litestream.io/guides/file/) · [SQLite WAL](https://www.sqlite.org/wal.html)

macOS ARM64、Python 3.13.7 内的 SQLite 3.50.4 与官方 Litestream 0.5.19 实测，初测、两次干净检出及独立复跑均通过。首次恢复 101 和 102。主库文件摘要保持不变时提交迁移 101 至 SHIPPED 和新增 103 PACKED；复制后将原库移开，副本恢复三条记录，回滚的 CANCELLED 与 104 未进入。两次完整性检查均为 ok。跳过第二次复制的对照只能恢复旧状态。验证结束后清理原生二进制和临时目录，本轮镜像和 JAR 产物均为 0。 [运行教程](../labs/litestream-sqlite-restore/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dff248e4a686ff7e64451dc8541f2e38f9814710)

## 2026-12-03 · pgvector 推荐当前门店当前仓库的在售商品

检查搜索分册和近期推荐、订单与缓存实验。原有全文检索示例覆盖文本和商品筛选，已有商品表需要同一个 SQL 完成业务范围过滤和向量排序。本轮选 PostgreSQL 与 pgvector 的精确余弦距离查询。[pgvector 距离和筛选](https://github.com/pgvector/pgvector/tree/v0.8.7#querying)

macOS 26.5 ARM64、Docker Engine 27.3.1、摘要固定的 PostgreSQL 19.0 与 pgvector 0.8.7 通过初测、两次干净检出和独立复跑。Top 3 为 sku-a、sku-b、sku-c，距离 0.2、0.2、0.4；更近的三条不合格候选被过滤，Top 1 以 SKU 决定并列顺序。来源商品不在范围时返回空。实验限精确查询，无 HNSW 性能测量。已清理容器、临时数据和本轮下载的镜像，JAR 产物为 0。 [运行教程](../labs/pgvector-product-search/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7dcaa0f34543d29913300e524a5c16401c914991)

## 2026-12-03 · Spring R2DBC 保持写订单和扣库在同一事务

检查 MyBatis 库存条件更新和数据库分册。已有同步 SQL 的影响行数检查，响应式订单服务还需要验证在事务边界内外处理拒绝信号的实际区别。[Spring R2DBC](https://docs.spring.io/spring-framework/reference/data-access/r2dbc.html) · [TransactionalOperator](https://docs.spring.io/spring-framework/reference/data-access/transaction/programmatic.html#tx-prog-operator)

OpenJDK 17.0.16、Spring Framework 7.1.0、R2DBC H2 1.1.0.RELEASE 与 H2 2.4.240，用 `./mvnw -B -ntp -f labs/spring-r2dbc-stock-transaction/pom.xml clean test` 实测及独立复跑均通过。一次成功扣减后库存从 4 到 2。库存不足时，事务外处理拒绝，刚保存的订单回滚。对照把拒绝转换放在事务内，库存仍为 2，但对照订单被提交。验证范围为单库和一种业务错误。两份临时构建目录已清理，镜像和 JAR 产物均为 0。 [运行教程](../labs/spring-r2dbc-stock-transaction/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83b3b7cf5ec03ccf5315106c6d42b71bdef012b3)

## 2026-12-03 · Envoy 让发货流量按权重灰度并保留验收入口

检查路由分册、Spring Cloud Gateway Header 匹配及 Caddy 主备实验。既有教程覆盖有标记的确定性路由，缺少采用权重的普通流量、精确验收覆盖以及上游实收 Header 的联调。本轮使用 Envoy 和两个 HTTP 发货上游。[Envoy 路由](https://www.envoyproxy.io/docs/envoy/v1.40.2/api-v3/config/route/v3/route_components.proto)

在 macOS 26.5 ARM64、Docker Engine 27.3.1、Envoy 1.40.2、Python 3.15.2 下实测两次及独立复跑均通过。每次 16 个 QA 请求全部命中灰度，普通请求每批 800 个，分别有 176、169、155 个命中灰度。精确条件与前缀不相同的标记照常加权，无关路径得到 404。上游按实际请求 ID 核对内部标记已删除。三个容器、临时网络和本轮下载的 Envoy 与 Python 镜像已清理，JAR 产物为 0。 [运行教程](../labs/envoy-shipment-canary/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/977c3d4803ef8d27a18f49c2e7561c9d6d1ae958)

## 2026-12-03 · JetStream 发布确认丢失后的窗口内重发

检查 JetStream 消费去重、发货任务和批次 KV 实验。消费端已有业务去重流程，发布端缺少用同一个 ID 重试、核对原内容和测试窗口边界的验证。[JetStream 发布者去重](https://docs.nats.io/using-nats/developer/develop_jetstream/model_deep_dive#message-deduplication)

macOS ARM64、Go 1.24.2、nats.go 1.49.0 与官方 NATS Server 2.15.3 实测、独立复跑和两次干净检出均通过。无确认订阅的首条完整消息被存为序号 1，同 ID 在 5 秒窗口内重发返回 duplicate=true 和序号 1，仍保留原 east 内容。不同 ID 获得序号 2；窗口过后重发原 ID 获得序号 3，真实 Stream 包含三条消息。试验进程、原生二进制及 JetStream 数据均已清理，镜像和 JAR 产物为 0。 [运行教程](../labs/nats-jetstream-publish-dedup/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4ca6eef27c914308fde2b05392f2e95691074d39)

## 2026-12-03 · gRPC 读请求在后端重启时等待连接恢复

检查 gRPC 的健康探针、截止时间传播和现有调用示例。待补场景为后端已经停机时送来的读请求怎样在单次时限内等连接恢复，并核对后台从未恢复时的结果。[gRPC Wait-for-Ready](https://grpc.io/docs/guides/wait-for-ready/) · [gRPC 截止时间](https://grpc.io/docs/guides/deadlines/)

OpenJDK 17.0.16、gRPC Java 1.86.0、Protobuf 4.33.0，真实环回服务和 Maven 两项测试通过，初测、两个独立干净检出和集成复跑均验证。集成复跑中默认 RPC 在连接 TRANSIENT_FAILURE 时立即返回 UNAVAILABLE，Wait-for-Ready 在服务恢复后约 1,027 毫秒读到 SHIPPED，后端只执行一次。服务始终缺席时约 512 毫秒返回 DEADLINE_EXCEEDED。移除 Wait-for-Ready 的对照触发提前失败。临时构建目录清理完毕，本轮没有镜像，JAR 产物为 0。 [运行教程](../labs/grpc-wait-for-ready/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6db48c8bed771d4a6716f0ccebf7e29726afcfb5)

## 2026-12-03 · Curator 按仓库协调发货日结

检查 CuratorCache、etcd 选主和已有发货用例。已有配置监听和全局选主，仓库批次需要同仓互斥、跨仓独立与持久去重。本轮使用 Curator 和 ZooKeeper 实测路径锁行为。[Curator 共享可重入锁](https://curator.apache.org/docs/recipes-shared-reentrant-lock/) · [ZooKeeper 锁协调](https://zookeeper.apache.org/doc/r3.9.3/recipes.html#sc_recipes_Locks)

JDK 17.0.16、Curator 5.9.0、嵌入式 ZooKeeper 3.9.3，通过初测、两次干净检出和独立复跑。两个独立会话中 A 持有东仓锁，B 用 300 毫秒预算申请超时，结果保持 PENDING 版本 0。西仓仍可获锁。A 释放后 B 写入 CLOSED:worker-b 版本 1，重复操作返回 ALREADY_CLOSED。用错锁路径的对照被验证器抓到。验证结束已清理构建目录和临时服务，镜像和 JAR 产物均为 0。 [运行教程](../labs/curator-warehouse-mutex/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5e9e72458f46c5a848caefd1b105ef163d69209d)

## 2026-12-03 · 线程池里的 Logback 发货日志关联号

检查日志采集、链路传播和近期指标实验。现有示例验证集中采集与跨 HTTP 链路传播，应用将发货查询提交给本地线程池时，还要核对请求内日志字段的捕获与异常退出后的恢复。[Micrometer Context Propagation](https://docs.micrometer.io/context-propagation/reference/purpose.html)

macOS ARM64、JDK 17.0.16、Micrometer Context Propagation 1.2.1、Logback 1.5.38 初测和独立复跑通过。锁住工作线程直到主线程提交两个任务并清空 MDC，真正的 Logback 事件仍分别写出 shipment-101 和 shipment-102；第二个任务抛出异常，下一条普通任务的日志没有这两个编号。四条记录都保留工作线程的 stock-pool 字段。两份构建目录已清理，镜像和 JAR 产物均为 0。 [运行教程](../labs/micrometer-mdc-executor/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4a214a6bd3b4c8a1b09fb5f7559df2ea27c91a9f)

## 2026-12-03 · CUE 在扩容前核对数据库连接预算

检查 Helm 参数校验与 Kustomize 清单。现有验证关注单字段和渲染清单，扩容时副本数与应用连接池上限的乘积可能超过数据库预算。本轮增加 CUE 跨字段检查。[CUE 校验 YAML](https://cuelang.org/docs/howto/validate-yaml-using-cue/)

macOS ARM64、官方 CUE 0.18.0 原生二进制已通过摘要校验，初测、两个干净检出与独立复跑均通过。6×12=72 通过，10×12=120 被拒，报告 plannedConnections 超过预算 100。10×10=100 在边界通过。三个最小值为 0 的字段被分别拒绝，删去上界的对照被验证脚本捕获。原生验证工具和归档已清理，镜像和 JAR 产物为 0。 [运行教程](../labs/cue-database-budget/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1b6b4137f3b63af0c5623c1fbf1377aa99ca3ae0)

## 2026-12-03 · Cassandra 条件更新预占最后一件仓库库存

检查已有 MyBatis 条件扣减、Memcached CAS 及数据库分册。加入 Cassandra 存储单 SKU 的条件预占，核对两个独立的真实客户端并发操作以及补货对旧版本请求的影响。[Cassandra 条件更新](https://cassandra.apache.org/doc/5.0.9/cassandra/developing/cql/dml.html#update-statement)

macOS ARM64、Docker Engine 27.3.1、Cassandra 5.0.9 与镜像内置驱动 3.29.0 初测、两个干净检出及独立复跑通过。两人同时读到库存 1、版本 1，只有一人成功。普通 QUORUM 复读得到 0、版本 2 和实测获胜订单。补货后库存 1、版本 3，带版本 1 的请求仍被拒。范围为单节点、复制因子 1 和单分区，已清理容器、数据与本轮下载镜像，JAR 产物为 0。 [运行教程](../labs/cassandra-single-unit-lwt/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/520480ee58893067a06fc8a976160081f9cda472)

## 2026-12-03 · Spring Boot 下线时保留在途发货请求

检查已有 Actuator 启动探针、发布分册和 NGINX 长连接实验。缺少 Spring Boot 实例先拒收流量，再关闭 Tomcat 时仍能完成旧 HTTP 请求的端到端验证。[Spring Boot 优雅停机](https://docs.spring.io/spring-boot/reference/web/graceful-shutdown.html) · [Actuator 探针](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes)

macOS ARM64、JDK 17.0.16 与 Spring Boot 4.2.0，独立两次实测通过。就绪由 HTTP 200 变为 503，存活仍为 200。关闭上下文后新回环 TCP 被拒绝，旧查询放行后返回 HTTP 200 与 shipment-101:READY。临时设为 immediate 时关闭先结束，验证器检出没有等待旧请求。范围为应用上下文关闭和本机探针，临时构建已清理，镜像与 JAR 产物为 0。 [运行教程](../labs/spring-boot-shipment-drain/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0d57aa73511269285fc99a9ecb22e5c90b618a48)

## 2026-12-03 · RabbitMQ 限制慢发货 Worker 持有的未确认任务

检查发布确认、vhost 分权和发货 Worker 示例。现有实验覆盖是否入队与访问权限，快慢任务共用队列时还需核对每个消费者的未确认额度。本轮采用手动确认和预取 1。[RabbitMQ 消费者预取](https://www.rabbitmq.com/docs/consumer-prefetch)

JDK 17.0.16、RabbitMQ Java Client 5.38.0、RabbitMQ 4.4.1 与 Docker Engine 27.3.1 初测、两次干净检出与独立复跑通过。慢 Worker 保留一条未确认时，Broker 待投递与未确认分别为 3 和 1。快 Worker 完成另三条后为 0 和 1；慢 Worker 确认后两者归零，再接收并确认下一个任务。已清理本轮容器、镜像和构建目录，JAR 产物为 0。 [运行教程](../labs/rabbitmq-worker-prefetch/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/01258b13ce7b4e287f29fd410b6a0d9742268dba)

## 2026-12-03 · Iceberg 保留发货结账前后的金额快照

检查 Parquet 扫描、更正对账和数据同步示例。缺少在接收迟到记录后按原数据版本复算报表的功能。本轮用 Iceberg 快照、PyIceberg、SQLite catalog 和 PyArrow 验证本地提交及历史读取。[Iceberg 表规范](https://iceberg.apache.org/spec/) · [PyIceberg API](https://py.iceberg.apache.org/api/)

macOS ARM64、Python 3.13.7、PyIceberg 0.12.0、PyArrow 26.0.1、SQLAlchemy 2.1.9、SQLite 3.50.4 两次实际验收和独立复跑均通过。结账快照 2 条事件为 200 元。迟到订单新增 45 元且已有订单调减 12 元，当前快照 4 条事件为 233 元。两份均重新打开 SQLite catalog 后从真实本地 Parquet 读出，结账标签仍指向第一份。原生依赖下载包、虚拟环境与临时数据已清理，镜像和 JAR 产物为 0。 [运行教程](../labs/iceberg-shipment-snapshots/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a3ee36067860d995c97296455c3ba2a811c54d5d)

## 2026-12-03 · PostgreSQL 在共用订单表上执行行级隔离

检查 MyBatis-Plus 的租户过滤、OpenBao 临时读权限和数据库分册。本轮补 PostgreSQL 在数据库层按普通应用角色限制行的示例，用实际普通登录验证读、改和新增三条路径。[PostgreSQL 行级安全](https://www.postgresql.org/docs/19/ddl-rowsecurity.html) · [CREATE POLICY](https://www.postgresql.org/docs/19/sql-createpolicy.html)

macOS ARM64、Docker Engine 27.3.1 与锁定摘要的 PostgreSQL 19.0 初测、两次干净检出和独立复跑通过。shop_a 和 shop_b 各自只看见 101 与 202。A 执行无 WHERE 的更新，仅 101 变为 SHIPPED；A 插入自己的 303 成功，替 B 插入 404 得到 SQLSTATE 42501，B 的 202 仍为 PACKED。放宽写入策略的对照触发验证失败。已清理容器、匿名卷和本轮新增镜像，JAR 产物为 0。 [运行教程](../labs/postgresql-rls-store-orders/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4f4ee09b9b5a814353b43a32a3fcab38e9d7b874)

## 2026-12-03 · Apache Artemis 按仓库与承运属性消费

检查 Artemis 死信及 RocketMQ Tag 示例。共享 ANYCAST 队列里的发货 Worker 需要按两个业务属性筛选消费，本轮验证 Jakarta Messaging selector 和未匹配消息的实际去向。[Artemis 消费者过滤](https://artemis.apache.org/components/artemis/documentation/latest/address-model.html) · [Artemis 2.57.0](https://artemis.apache.org/components/artemis/download/release-notes-2.57.0)

macOS ARM64、JDK 17.0.16 与 Apache Artemis 2.57.0 嵌入式真实 Broker 初测和干净检出复跑通过。先投三个不匹配的发货任务，再投 shipment-104。东仓加急 Worker 仅收到 104，其余三条由随后启动的普通消费者全部读到，含正文有 EXPRESS 但未设承运属性的记录。临时移除 selector 的对照错误收到 101，被测试检出。已清理构建和嵌入式临时数据，镜像和 JAR 产物为 0。 [运行教程](../labs/artemis-shipment-selector/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cdc032a1be38be537bf45d81e0b6d62444316a03)

## 2026-12-03 · MyBatis-Plus 批量导入库存时整批提交或回滚

检查 MyBatis-Plus 租户、雪花主键与乐观锁示例，以及 Spring Batch 按块续跑。仓库缺少 MybatisBatch 执行与外层事务提交不同步的真实对照。本轮用一次库存导入的多次 flush 验证重复 SKU 的回滚。[MyBatis-Plus 批量操作](https://baomidou.com/guides/batch-operation/)

macOS ARM64、JDK 17.0.16、Spring Boot 4.2.0、MyBatis-Plus 3.5.19 和 H2 2.5.252 初测、两个干净检出和独立复跑通过。两次 flush 后事务内看见 3 条，独立连接提交前 0 条、提交后 3 条。第二批库存导入在后一次 flush 遇到重复 SKU，SQLSTATE 23505，JDBC 返回 [1,-3]。回滚后独立连接仍只有前一批的 3 条。去掉外层事务的对照写入了 3 条额外记录并被测试检出。构建已清理，镜像与 JAR 产物为 0。 [运行教程](../labs/mybatis-plus-batch-stock-import/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83774e3cad6105322f0d0df3b9b019a70f6e0a35)

## 2026-12-03 · CoreDNS 为发货与退货域使用各自 DNS 上游

检查 Nacos、Consul 和服务发现章节。仓库缺少把不同内部域分派给独立权威 DNS 的配置，以及不存在名称和未配置域的真实回应。本轮用三个原生进程验证 CoreDNS 条件转发。[CoreDNS forward](https://coredns.io/plugins/forward/) · [CoreDNS file](https://coredns.io/plugins/file/)

macOS ARM64、官方 CoreDNS 1.15.0 原生二进制通过摘要校验，两次干净复跑和独立复跑均通过。发货与退货分别从独立回环权威服务器收到 192.0.2.10、198.51.100.10，本地域直出 203.0.113.10。不存在名称均由对应域返回带 AA 与正确 SOA 的 NXDOMAIN，未配置域返回 REFUSED，发货域 TCP 查询返回相同记录。临时监听和原生工具已清理，镜像与 JAR 产物为 0。 [运行教程](../labs/coredns-conditional-forwarding/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/513ba2eba621ec29f4cfc113943b305ede3d9834)

## 2026-12-03 · Camel 用 JDBC 仓库跨重启去重订单事件

检查 Camel File→HTTP 重试、MQ 消费去重及数据同步示例。已有故障重试与文件归档，缺少通过持久去重仓库在重启后避免重复写业务历史的案例。[Camel Idempotent Consumer](https://camel.apache.org/components/4.22.x/eips/idempotentConsumer-eip.html)

macOS ARM64、OpenJDK 17.0.16、Camel 4.22.3 LTS 与 H2 2.5.252，初测、两次干净检出和独立复跑通过。第一个 Camel Context 保存 PAID，关闭后另一个 Context 使用同一 H2 文件，跳过重复的 PAID，接受同一订单的 SHIPPED。JDBC 业务表和去重仓库最终各有两条。禁用跳过重复的对照导致重写 PAID 并被验证脚本检出。范围为正常重启，独立业务写入与去重存储的崩溃间隙需在项目中处理。临时数据库与构建目录已清理，镜像和 JAR 产物为 0。 [运行教程](../labs/camel-jdbc-event-dedup/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4b33dd77c49aa80125c188f2512db868b6e75d82)

## 2026-12-03 · Flyway 可重复迁移维护发货报表视图

检查 Flyway 版本迁移、校验失败与 Spring Boot 自动迁移。已有示例核对 V 脚本，本轮增加使用校验和控制 R 脚本何时重新创建视图的实际场景。[Flyway 可重复迁移](https://documentation.red-gate.com/fd/repeatable-migrations-273973335.html)

macOS ARM64、OpenJDK 17.0.16、Flyway 13.13.0 与 H2 2.5.252 初测、两次干净检出和独立复跑通过。首次迁移 V1、V2 与 R 视图共 3 个脚本，再次为 0。只更新 R 文件后执行 1 个脚本，校验和从 241186614 变成 -369309460，报表东仓从 7 到 4，西仓从 16 到 6；版本历史保留 V1/V2，四条源数据可复读，旧视图记录显示 Superseded。再次运行是 0。临时数据库与构建已清理，镜像与 JAR 产物为 0。 [运行教程](../labs/flyway-repeatable-report-view/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2bd6f998121d978c49451d59aa2c07cefec4b86e)

## 2026-12-03 · Micrometer 限制仓库标签的指标基数

检查发货计时指标、线程池 MDC 与 Prometheus 示例。监控可随仓库标签被动态创建许多序列，本轮用定向的 MeterFilter 配合真实 Prometheus 注册表验证新增标签上限和既有指标。[Micrometer Meter Filter](https://docs.micrometer.io/micrometer/reference/concepts/meter-filters.html)

macOS ARM64、OpenJDK 17.0.16 与 Micrometer 1.18.0。真实注册表初测、两次干净检出和独立复跑通过。发货指标抓取只有 east=5、north=3、west=2。第四个仓库的计数器为 Noop，上报 7 次未进入抓取结果。拒绝后 east 仍可累加；另一个健康检查指标保留 unexpected 标签并为 1。将上限放宽到 4 的对照检测到意外记录。构建目录已清理，镜像与 JAR 产物为 0。 [运行教程](../labs/micrometer-prometheus-tag-budget/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/35d515c0aa2d37877c32d2475362f35dd104852a)

Redisson + Valkey 拒绝过期持锁者扣库存

ZooKeeper + Curator 已覆盖日结同仓互斥，Redisson + Valkey 已覆盖跨实例限流，缺少持锁进程暂停后数据库如何拒绝迟到写入的实验。本轮用 RFencedLock 取递增令牌，由 JDBC 库存更新原子比较与写入 last_fence。[Redisson Fenced Lock](https://redisson.pro/docs/data-and-services/locks-and-synchronizers/#fenced-lock)

Java 17、Redisson 4.8.0、Valkey 9.2.1、H2 2.5.252 三次实测通过。A 的 2 秒租约实际剩 1998–1999 ms，过期后 B 取得令牌 2 并更新 1 行。迟到的 A 持令牌 1、库存余量充足，仍更新 0 行，最终库存 7、last_fence=2。临时容器、测试目录和本轮下载的专用 Valkey 镜像均已清理。 [运行教程](../labs/redisson-fenced-inventory/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e632f994e5b98da2939dfe380fa651e1103ab48)

Aeron + Java 同机发货信号背压

Netty 已覆盖长连接和空闲回收，NATS 与 RabbitMQ 已覆盖 Broker 投递控制。现有分册缺少同机共享日志回压的实测，本轮收录 Aeron Publication 与 Subscription 的显式返回码。[Aeron 发布与订阅](https://aeron.io/docs/aeron/publications-subscriptions/)

Aeron 1.54.3、JDK 17 三次实测通过。暂停轮询时成功提交 1–29，记录 30 返回 BACK_PRESSURED（-2）且发布位置未推进。恢复轮询再提交记录 30 后按序收到 1–30。将重试改为 ID 31 会触发顺序断言。测试验证 IPC 驱动目录已删除，Maven 输出已清理，未生成镜像或打包 JAR。 [运行教程](../labs/aeron-ipc-back-pressure/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/72181eafac3f0a4409a8cebf9df07b1c45ef1081)

JobRunr + H2 接手待执行拣货任务

Quartz 已覆盖触发器、补跑和定时作业检查点，Temporal 已覆盖工作流调用重试。收录一次性后台方法持久化，演示发货接口退出与后台 Worker 启动之间怎样交接任务。[JobRunr 入队](https://www.jobrunr.io/en/documentation/background-methods/enqueueing-jobs/)

JDK 17、JobRunr 9.1.0、Gson 2.15.0、H2 2.5.252 四次测试通过。先退出的登记进程留下 ENQUEUED 和零拣货单，后启动的独立 JVM 找到同一 Job ID，状态经历一次 PROCESSING 并最终 SUCCEEDED。第二进程退出后独立 JDBC 查得唯一一条拣货单。测试数据库和构建输出已清理，未打包 JAR。 [运行教程](../labs/jobrunr-persistent-shipment-job/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2a09193819beb32bf92fd04178ee39c07eb6d86f)

HAProxy + HTTP 同一来源 IP 按商户限流

Bucket4j 已覆盖应用实例内的门店额度，Redisson 已覆盖跨 JVM 共享总额度，代理分册尚缺入口按已认证商户限流。本轮收录 HAProxy，用单实例 stick table 验证报价转发与身份归属。[HAProxy Stick Tables](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/proxying-essentials/custom-rules/stick-tables/)

macOS ARM64 原生 HAProxy 3.5.0 三次联调通过。A 获得 200、200、200、429，客户端附带 B 的内部商户头仍获 429；同 IP 的 B 正常返回 200，未认证请求返回 401。上游未收到内部头和测试凭据，A 静默两个统计周期后恢复 200。临时进程、源码构建目录和专用二进制已清理。 [运行教程](../labs/haproxy-merchant-rate/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1a57c23bb3cebb80525036cbf68418fa66136a6c)

Lucene + Java 查询时展开商品同义短语

Lucene 已覆盖近实时库存刷新与提交，商品搜索现有实验尚缺多词同义写法和位置校验。本轮用同一 Lucene 索引对照普通短语和查询时图展开。[Lucene 10.6.0](https://github.com/apache/lucene/releases/tag/releases%2Flucene%2F10.6.0)

JDK 21、Lucene 10.6.0 三次实测通过。普通 USB C 和 Type C 查询各命中自己的标题，展开后两种查询均命中两条，夹有 Fast 的第三条仍被排除。增大 slop 到 1 后第三条也命中，原断言如预期失败。索引只存内存，临时 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/lucene-query-synonyms/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ddcbcbb4fe7abe9d81d3ac2b2cc530c8606f28a)

Resilience4j + Java 隔离承运商报价并发

组件分册已有单接口的并发限制、实际库存 HTTP 重试和熔断教程，缺少不同下游之间的隔离及多实例限额实测。本轮用两个本地 HTTP 承运商端点验证按名称分配信号量。[Resilience4j Bulkhead](https://resilience4j.readme.io/docs/bulkhead)

JDK 17 与 Resilience4j 2.4.0 四次实测。A 的首个请求占用唯一许可，同实例第二次 A 在 HTTP 前被拒，B 正常返回，另一 Registry 仍可访问 A。首请求成功及后续 HTTP 503 都归还许可，A 后续正常。测试端点和临时 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/resilience4j-shipping-bulkheads/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/95008667ebdf44b874e4bd179c13d585184187cb)

Netty + TCP 发货终端长度字段分帧

Netty 已覆盖 WebSocket 与读空闲回收，分册把 TCP 自定义协议的帧边界列为待补。本轮用发货扫描终端消息演示带限长的长度字段解码。[Netty 长度字段解码器](https://netty.io/4.2/api/io/netty/handler/codec/LengthFieldBasedFrameDecoder.html)

JDK 17、Netty 4.2.21.Final 三次实测，每次三项测试通过。分段输入到齐后产出消息，合并输入按序拆成两条。1024 字节正文正常、声明 1025 字节立即拒绝。真实 TCP 验证超长帧只关闭该连接，服务仍可响应。构建输出与临时监听已清理，未打包 JAR。 [运行教程](../labs/netty-length-field-framing/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/feaec78ff0b727a513e0615ead0bd0601f1f52d8)

RoaringBitmap + Java 计算优惠券发放人群

现有 Redis Bitmap 教程验证每日签到和交集，缺少 Java 进程中稀疏编号集合的精确交并差及可移植快照。本轮收录 RoaringBitmap，验证同意、回访和三类排除名单。[Java 官方仓库](https://github.com/RoaringBitmap/RoaringBitmap)

JDK 17 与 RoaringBitmap 1.6.29 三次实测通过。交集有 7 人，剔除退款、测试和人工排除后剩 4 人。48 字节序列化往返保留精确编号，包含 1500000001。省略差集的对照失败。构建输出已清理，未打包 JAR。 [运行教程](../labs/roaring-bitmap-coupon-audience/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ad12796bd28956e8e0a2f1fd10ab3d6f810292c)

RocksDB + Java 原子保存累计件数和消费位点

消息教程覆盖 Broker ACK 和数据库幂等，SQLite 教程覆盖报表快照与恢复。仓库尚缺嵌入式键值数据库把事件处理结果和消费进度写入同一个原子批次。本轮收录 RocksDB WriteBatch。[RocksDB 原子写入](https://github.com/facebook/rocksdb/wiki/Basic-Operations#atomic-updates)

JDK 17、RocksDB JNI 11.12.0 两次执行，每次两项测试通过。批次提交后重开得到 5 件和位点 41，重放不变，下一事件得到 7 件和位点 42。分步更新在提交位点前重开得到 5 件和位点 40，重放误增到 8 件。临时数据库和 Maven 构建输出已清理，未打包 JAR。 [运行教程](../labs/rocksdb-shipment-checkpoint/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/333b72b9a20df597c88e328ab9399774464749fe)

Jdbi SQL Object + H2 订单与审计共用事务

MyBatis 已演示 Mapper 绑定，Spring R2DBC 已演示响应式事务，仓库尚缺 Jdbi 命名参数 SQL Object 和同一 Handle 的多 DAO 事务。收录使用 H2 主键约束对照独立调用和同一事务。[Jdbi 托管事务](https://jdbi.org/releases/3.55.0/#_managed_transactions)

JDK 17、Jdbi 3.55.0 与 H2 2.5.252 四次实测。首个订单和审计一起提交，重复请求号返回 SQLState 23505，事务中的第二个订单回滚。两次独立 onDemand 调用遇到同样的错误，已提交的第三个订单仍存在。独立 JDBC 核对了订单和审计内容，临时数据库及 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/jdbi-order-transaction/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ffcb0aff3aa0a175df464d9bd8bd77cc13316e53)

Caffeine + Java 按商品缓存快照权重淘汰

Caffeine 已覆盖改价失效、慢刷新和硬过期，组件表里的权重淘汰及移除通知仍待补。本轮用实际 UTF-8 商品快照以不同大小占用同一 JVM 预算。[Caffeine 淘汰策略](https://github.com/ben-manes/caffeine/wiki/Eviction)

JDK 17、Caffeine 3.3.1 三次实测通过。替换不可变快照后总权重从 4096 增至 6144 字节。再提交 4096 字节时触发 SIZE 移除，维护后回到 8192 字节预算内。测试核对已留与已移除权重，同一负对照省略替换会失败。Maven 构建输出已清理，未打包 JAR。 [运行教程](../labs/caffeine-weighted-product-cache/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5730aac09989cab4b67f90776ef64a4ad66f46f2)

SeaweedFS + AWS SDK 分段上传并取消发货对账文件

对象存储分册已有预签名直传，缺少大型对象的分段完成与中断取消。本轮使用 SeaweedFS 原生 S3 网关与 AWS SDK for Go v2 验证两条路径。[S3 分段上传](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html)

SeaweedFS 4.56、Go 1.24.2、AWS SDK S3 1.95.0 三次实测。两段 5242880 和 1024 字节合成 5243904 字节，下载摘要一致。另一上传先登记一段再取消，上传 ID 返回 NoSuchUpload，对象始终 404。列表仅有已完成对象且无未完成上传。二进制、应用数据与专用 Go 缓存已清理，未打包 JAR。 [运行教程](../labs/seaweedfs-s3-multipart/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d95e0e2125de056c9bd1ddd6bb708515c9f18956)

Apache Arrow + DuckDB 进程管道汇总发货流

DuckDB 教程已有 Parquet 结构合并和本地文件查询，缺少进程间流式传输与十进制类型保留。本轮收录 Arrow IPC stream，把独立导出进程的管道直接注册为查询来源。[DuckDB 查询 Arrow](https://duckdb.org/docs/stable/guides/python/sql_on_arrow)

Python 3.13.7、PyArrow 26.0.1、DuckDB 2.0.1 两次实测输出一致。独立进程发送两批六行，消费端核对 schema，east 金额 0.30、west 12.35，均为 DECIMAL(38,2)。去掉第二批对照时余额降为 0.10、12.30，精确断言失败。临时虚拟环境已清理，未生成镜像或打包 JAR。 [运行教程](../labs/arrow-duckdb-shipment-stream/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b934e1963d286a2f410c0c7db62a5badb5fa24d9)

NetworkNT + JSON Schema 校验订单事件后发布

已有 Apicurio 版本兼容和 Helm 配置 Schema 示例，缺少 Java 订单事件的条件校验与错误位置。本轮收录 NetworkNT，使自提和配送共用同一份 Draft 2020-12 JSON Schema。[NetworkNT 校验器](https://github.com/networknt/json-schema-validator)

JDK 17、NetworkNT 3.0.9 三次实测通过。两条合法事件到达发布回调；配送缺地址、未知顶层字段和未知地址字段均被拦截，错误分别定位根对象或 /shippingAddress。移除条件规则后缺地址配送被接受，负对照如预期失败。Maven 构建输出已清理，未生成镜像或打包 JAR。 [运行教程](../labs/json-schema-order-validation/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/98422fef9e9738cbda66e08fb62b6682ad71e057)

LiteFlow + Java 按履约方式选择处理节点

现有任务和工作流分册覆盖定时执行、补跑和外部 Activity 重试，缺少 Java 进程内以声明规则组合校验和互斥业务分支。本轮收录 LiteFlow 的 IF 与 SWITCH。[LiteFlow 官方仓库](https://github.com/dromara/liteflow)

JDK 17、LiteFlow 2.16.3 三次验证，各三项通过。快递执行 validate、chooseMethod、shipOrder，自提执行 validate、chooseMethod、authorizePickup；零箱记录仅执行 validate 与 rejectOrder。响应实际轨迹及上下文状态均匹配。Maven 构建输出已清理，未生成镜像或打包 JAR。 [运行教程](../labs/liteflow-shipment-routing/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3f9b01a4d5b9de2917b99e1c8fe43a61acb5079d)

SpiceDB + HTTP 仓库团队权限和撤销

OPA 教程已验证按请求输入求值，仓库还缺 Zanzibar 风格关系授权和团队成员撤销的实测。本轮收录 SpiceDB 的 Team member 引用和权限检查一致性。[SpiceDB Schema](https://authzed.com/docs/spicedb/concepts/schema)

SpiceDB 1.57.1、Python 3.13.7 三次原生联调通过，每轮核对 10 个决策。东仓查看组只可读，管理组可读写，东仓身份跨仓被拒。删除东仓主管团队成员关系后，两项权限在完全一致查询中均被拒，查看组仍可读。运行进程、临时数据和原生二进制已清理，未打包 JAR。 [运行教程](../labs/spicedb-warehouse-permissions/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/14f9936ae8c6bd0de12b589a4c65bdeab598c18d)

WireMock + Java 按请求渲染运单响应

WireMock 已用 Scenario 验证 HTTP 重试，尚缺一个模版复用到多笔运单及严格匹配查询参数的教程。本轮用 Response Templating 渲染动态字段并读取真实请求日志。[WireMock 响应模板](https://wiremock.org/docs/response-templating/)

JDK 17、WireMock 3.13.2 三次联调通过。同一条规则为 STANDARD 及 EXPRESS 请求分别返回 120 与 45 分钟，两个重复 service 值返回 404，共 3 条实际 HTTP 日志。把严格的 havingExactly 改为宽松匹配，重复参数返回 200 并触发断言。临时服务及 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/wiremock-shipment-response-template/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/76af3ac083c76ab242c40cc26f4b5ff39558a6a0)

Dapr + HTTP 按 ETag 防止库存旧写覆盖

现有库存条件更新主要通过 JDBC、MyBatis 或 Redisson。仓库尚缺 sidecar 状态 API 和跨存储抽象下的 ETag 验证，本轮收录 Dapr 原生 standalone 状态服务。[Dapr State API](https://docs.dapr.io/reference/api/state_api/#concurrency)

Dapr 1.19.3、Python 3.13.7 原生 HTTP 实测。A 和 B 均读得 10 件及相同 ETag。A 提交后库存 7，B 的旧版本返回 409 且库存仍 7。B 重读再提交后库存 5。省略 ETag 的对照返回 204 并触发冲突断言。已删除发行包、可执行文件、日志夹和运行进程，未打包 JAR。 [运行教程](../labs/dapr-state-etag/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/819cabac55050d32fe51bd843895d19cef3cc069)

Temporal + Java 等待匹配发货单的审批 Signal

现有 Go 实验覆盖 Activity 遇到 HTTP 故障后的重试，本轮补 Workflow 等待外部业务事件与状态查询。使用 Java SDK 测试服务、实际 Worker 和类型化 Signal/Query。[Temporal Java 测试](https://docs.temporal.io/develop/java/best-practices/testing-suite)

Temporal Java SDK 1.41.1、JDK 17 三次测试通过。初始 Query 为 WAITING/0，发送 SHIP-404 后为 WAITING/1，匹配 SHIP-101 后流程完成且查询为 APPROVED/1，审批人和单号均匹配。已关闭测试服务和 Worker，Maven 输出已清理，未打包 JAR。 [运行教程](../labs/temporal-shipment-approval-signal/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/418f2c53be3f054a5ff602517f1a1d3ab986f156)

Spring HTTP Service Client + Jackson 声明式物流查询

Spring MVC 已覆盖服务端 API 版本，仓库尚少 Spring Framework 的出站声明式接口、状态处理及请求映射。本轮用 RestClientAdapter、代理工厂和 Jackson 调真实回环 HTTP 服务。[Spring 客户端](https://docs.spring.io/spring-framework/reference/integration/rest-clients.html)

JDK 17、Spring Framework 7.1.0、Jackson 3.1.8 三次实测，每次三项通过。真实 GET 带运单路径、warehouse 查询、X-Request-Id 与 Accept，200 映射 IN_TRANSIT。404 返回保留 URI 的业务异常，503 保留状态与上游响应体。监听和构建输出已清理，未打包 JAR。 [运行教程](../labs/spring-http-service-client-shipment/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fca2ffb56dd69b6e0c967e5c49dd120a74d0329b)

TypeSpec + OpenAPI 生成并核对物流接口契约

Buf 已覆盖 Protobuf 的协议演进，Spring MVC 已覆盖运行时 API 版本，缺少从类型定义生成 HTTP OpenAPI 的独立实践。本轮用 TypeSpec 和实际 emitter 验证物流查询契约。[TypeSpec OpenAPI emitter](https://typespec.io/docs/emitters/openapi3/openapi/)

Node.js 24.22.3、npm 10.9.2、TypeSpec 1.18.0 实际编译通过。确认生成 OpenAPI 3.1.0、getShipment、必填路径和可选布尔参数、200 的枚举及可选轨迹、404 固定错误码。对照改成 410 后 404 检查失败。已清理本轮 npm 依赖、下载缓存和生成的 OpenAPI 文件，未打包 JAR。 [运行教程](../labs/typespec-shipment-openapi/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bf956aab921940da4ba90a3ccff66c9975953290)

Hazelcast + Java 客户端 Near Cache 失效

Hazelcast IMap 教程已覆盖同步备份与接管。Caffeine 和 Redis 教程覆盖独立本地缓存的失效。本轮补 Hazelcast 自带 Near Cache 的实际成员更新、失效通知和客户端读取。[Hazelcast Near Cache](https://docs.hazelcast.com/hazelcast/5.7/cluster-performance/near-cache)

JDK 17、Hazelcast 5.7.0 三次真实客户端与成员联调。先两次读到 7，成员改成 3 后客户端收到一次失效、条目清零，后两次读到 3，最终命中和未命中各 2 次。关闭失效的对照在等待旧条目清除时按预期失败。服务及 Maven 输出清理，未生成镜像或打包 JAR。 [运行教程](../labs/hazelcast-near-cache-invalidation/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/909866f391d468ae45c1a2ba62aa4183426d743d)

Syft + npm 锁文件提取和对比发布依赖

现有 Jib 和 Harbor 教程覆盖镜像层与仓库，缺少交付时归档软件物料清单并核对依赖范围的实测。本轮收录 Syft，比较两份固定 npm 锁文件。[Syft JavaScript 扫描](https://oss.anchore.com/docs/capabilities/javascript/)

Syft 1.57.2 原生扫描三次实测。运行清单各 4 条，加入开发依赖各 5 条，保留 strip-ansi 到 ansi-regex 的关系；运行清单只有 picocolors 从 1.1.0 变为 1.1.1。已删除下载归档、生成的 SBOM 和专用二进制，未打包 JAR。 [运行教程](../labs/syft-service-sbom/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ffc0adec134b6b06ac74726183511cb099ce9d2d)

Pulsar Shared + Java 用重试主题和死信隔离失败发货事件

现有 Pulsar 实验覆盖 Key_Shared 同键路由与掉线接手，现有死信实践使用 Kafka。本轮补 Pulsar Shared 的独立重试主题、持久计数和死信复读。[Pulsar 重试与死信](https://pulsar.apache.org/docs/5.0.x/concepts-messaging/#retry-letter-topic)

Pulsar 5.0.1、Java 17 和客户端 4.0.14 三次隔离联调。订单 101 在主主题收到一次、重试计数 1 和 2 后进入死信，原始主题、ID、键和正文一致；订单 102 正常消费且收到 broker 确认。经镜像 ID 与容器检查后删除本轮镜像，临时编译目录已清理，未打包 JAR。 [运行教程](../labs/pulsar-shipment-dead-letter/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d4ffaae45772fd7e6ed99cb89037e6e6fefc625)

MapStruct + Java 按字段白名单部分更新运单

HTTP 示例覆盖请求版本和客户端响应。应用模块册缺少生成式 DTO 到业务对象映射。本轮用 MapStruct 注解处理器验证可写字段、缺省字段和已加载业务对象。[MapStruct 参考文档](https://mapstruct.org/documentation/1.6/reference/html/)

JDK 17、MapStruct 1.6.3 编译实际 Mapper，多次实测，两项断言全部通过。地址和电话分别更新，未更新字段保持，运单编号、仓库和状态保留原值。分别去掉白名单与 null 忽略的对照均失败。已清理生成类、构建目录和本轮专用 Maven 缓存，未打包 JAR。 [运行教程](../labs/mapstruct-shipment-patch/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/adb49e4ca80e8042c82ddf1edb2d2dbe1e3b0938)

Cosign + SHA-256 签名并校验发布清单

制品分册已有构建及 SBOM，缺少可离线实测的发布文件签名校验。本轮用临时自管密钥签名合成发布清单，在独立公钥下验证文件与发布清单。[Cosign 文件签名](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/)

Cosign 3.1.6 原生二进制在网络禁用环境三次验证。原始清单验签通过且文件摘要一致，单独修改文件触发摘要不匹配，再改清单返回 invalid signature，退出码 1。测试密钥、清单、签名包及下载二进制已清理，未打包 JAR。 [运行教程](../labs/cosign-release-manifest/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/911657ab7ae6badeed29a188ebfd911d38c20c04)

Apache Tika + Java 校验发货凭证格式

SeaweedFS 已覆盖直传和分段上传，仓库缺少在应用保存附件前识别实际内容并保持原输入流可读的例子。本轮收录 Tika Core，不需外部存储服务。[Tika Java API](https://tika.apache.org/4.2.x/using-tika/java-api/index.html)

JDK 17、Tika 4.2.0 至少三轮实测，三项用例均通过。PNG 正常，HTML 取名 .png 仍识别为 text/html 并拒绝，PNG 用 .txt 也被后缀规则拒绝。探测后完整读到原字节，并由调用方关闭源流。已清理生成类及本轮专用 Maven 缓存，未打包 JAR。 [运行教程](../labs/tika-upload-content-type/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cda546f193efcb260482c02f41d2d30c227f0067)

JDK Flight Recorder 录制发货确认锁竞争

现有可观测性分册有 HTTP 指标、日志上下文和分布式 Trace，缺少从 JVM 事件定位同步锁等待的实测。本轮收录 JFR `jdk.JavaMonitorEnter` 和命令行复读。[OpenJDK 事件定义](https://github.com/openjdk/jdk/blob/master/src/hotspot/share/jfr/metadata/metadata.xml)

Corretto 21.0.5 两次录制读到约 127–128 ms 的真实锁等待。监视器 ShipmentDesk、等待 shipment-confirm、上一持有者 shipment-import，方法 confirmShipment 均匹配；JDK CLI 复读一致。将阈值改为 2 秒后预期未录到目标事件。临时 JFR 文件已删除，未打包 JAR。 [运行教程](../labs/jfr-shipment-lock/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0662d3ca5bf8ddc5f100142dd7ec667b692269ab)

Traefik + HTTP 发货与退货路径分流

Envoy 已覆盖加权灰度，HAProxy 已覆盖按商户限制请求。本轮收录 Traefik file provider，把路径段匹配与 StripPrefix 在真实 HTTP 转发中联调。[Traefik StripPrefix](https://doc.traefik.io/traefik/reference/routing-configuration/http/middlewares/stripprefix/)

Traefik 3.8.0 ARM64、Python 3.13.7 三次真实转发通过。发货两个请求、退货一个请求分别进入各自后端，查询保留且请求头记录原前缀。两个相似名称路径及未知路径均为 404，上游计数不增加。临时监听、下载归档和原生二进制已清理，未打包 JAR。 [运行教程](../labs/traefik-shipment-route/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5d4f89dcda6c3c2c2c56576cc03d4feeb3f9d60f)

Awaitility + JUnit 等待异步面单及提前失败

现有 Quartz 和缓存测试中有条件等待，缺少明确演示成功状态、测试总时间上限和失败终态的教程。本轮收录 Awaitility，连接独立消费线程与只读状态查询。[Awaitility 提前失败](https://github.com/awaitility/awaitility/wiki/Usage#fail-fast-conditions)

JDK 17、Awaitility 4.4.0 三次实测，每次两项通过。正常分支观测 PENDING 到 LABEL_READY，并取到 LBL-101。拒绝分支抛出含业务原因的 TerminalFailureException，检测拒绝后就绪检查增量为 0。线程与 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/awaitility-shipment-eventually/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1bca90b88c255ed9c3d212073720b5e02fcdac1c)

Apache Commons CSV + Commons IO 导入发货费用文件

Spring Batch 教程覆盖分批写入与续跑，缺少真实 CSV 的 BOM、引号、换行、表头和金额解析实测。本轮收录 Commons CSV 与 Commons IO。[Apache Commons CSV](https://commons.apache.org/proper/commons-csv/)

JDK 17、Commons CSV 1.14.1、Commons IO 2.22.0 多次实测，各三项通过。带 BOM、乱序表头和跨行备注的文件读取两条，费用 0.10 加 0.20 得 0.30。重复或缺少 fee_cny 的文件在处理坏金额前被拒。保留 BOM 的对照找不到首列。已清理构建输出及专用 Maven 缓存，未打包 JAR。 [运行教程](../labs/commons-csv-shipment-import/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d811efe09a97ba62cfd74a8b9c2e81ddc67ab374)

jOOQ MULTISET + H2 查询发货单与有序明细

jOOQ 已有游标分页示例，仓库缺少一条 SQL 返回父记录及嵌套明细集合的实测。本轮对照 H2 实际 SQL 与一次执行计数。[jOOQ MULTISET](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/multiset-value-constructor/)

jOOQ 3.21.10、H2 2.5.252，在 JDK 21 与 25 多次实测。一次查询返回三张发货单。101 有四条有序明细，两条同 SKU 同量均保留；102 有一条，103 为空列表。H2 实际执行有序 JSON_ARRAYAGG 与空集合回退。临时构建已清理，未打包 JAR。 [运行教程](../labs/jooq-shipment-multiset/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2c8aa84c938d445867d0fdb193cbc1546ec398ae)

Undertow + XNIO 将阻塞报表移交 Worker

网络分册已覆盖 Netty TCP 分帧及 Spring HTTP，缺少已进入 HTTP handler 的阻塞 I/O 如何移交工作线程的实测。本轮收录 Undertow dispatch。[Undertow 请求生命周期](https://undertow.io/undertow-docs/undertow-docs-2.1.0/undertow-request-lifecycle.html)

JDK 21、Undertow 2.4.4.Final、XNIO 3.8.16.Final 两次真实 HTTP 测试通过。Worker 阻塞报表时，唯一 I/O 线程返回状态 200；放行后报表返回 200 和 east:42。把相同等待留在 I/O 线程的对照导致状态请求超时。监听及 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/undertow-report-dispatch/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d925f2865cddaf8eba2ec68fd90e44b093c940ba)

Grafana Alloy + Loki 写入协议采集发货日志

Fluent Bit 已覆盖多行日志与 Loki，Vector 已覆盖字段路由，缺少 Alloy 原生文件采集和实际 Loki 写入格式。本轮收录 Alloy，使用本机接收端从真实请求解码。[Grafana Alloy](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.file/)

Alloy 1.22.0 原生 ARM64、Go 1.24.2 三次通过。空文件及新 positions 就绪后分别追加 S101 接单与 S102 发货，实际收到两次 Loki push。通过 Snappy 和官方 PushRequest 解码核对完整正文及 service/warehouse 标签。专用 Go 缓存、下载包、二进制和临时进程已清理，未生成镜像或打包 JAR。 [运行教程](../labs/grafana-alloy-shipment-logs/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/17092db74cea9c307bd0ee98d8ce7cee389b9fa6)

Apache POI SXSSF + Java 导出发货 XLSX

已有 CSV 解析及 Parquet 报表，缺少在 JVM 中逐行生成供业务使用的 Excel 明细。本轮收录 POI SXSSF，对照写入窗口、磁盘与最终读回。[Apache POI SXSSF](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf)

JDK 17、POI 6.0.0 多次实测，8 行窗口写 250 条明细，最后刷出索引 242，旧行不可再编辑。临时文件从 1 降到 0；XSSF 读回 251 行并核对首尾运单和包裹数。关闭窗口限制的对照未刷旧行。工作簿、临时文件及专用 Maven 缓存已清理，未打包 JAR。 [运行教程](../labs/apache-poi-shipment-export/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ada77beb0f5567b8e4d879944c1b3e42210055c3)

TinkerGraph + Gremlin 查找已启用仓配线路

仓库已覆盖关系型游标分页、行权限与向量检索，缺少按方向和最大跳数查询多层关系的属性图示例。本轮选择嵌入式 TinkerGraph 与 Gremlin。[TinkerPop Gremlin](https://tinkerpop.apache.org/docs/3.8.3/reference/#repeat-step)

JDK 17、TinkerPop 3.8.3 三次实测。WH-EAST 到 STORE-OPEN 返回直达和经 HUB-NORTH 的路径，停用门店、反向路线和仅可经三跳到达的门店均返回空。测试进程和 Maven 输出已清理，未生成镜像或打包 JAR。 [运行教程](../labs/tinkergraph-warehouse-lanes/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1c10bb2af567d9892de8ccd71c8544ec5bb8c9bd)

Project Reactor 并发订阅仓库报价并保留顺序

Spring R2DBC 已用 Reactor 验证事务，Undertow 已覆盖移交阻塞操作。本轮补 Reactor 自身组合异步报价流的并发和输出顺序，对照同一个可控下游。[Project Reactor Flux](https://projectreactor.io/docs/core/release/api/reactor/core/publisher/Flux.html)

JDK 17、Reactor 3.9.0 两次执行，每次两项测试通过。两组均先订阅 east、west。west 提前结束时 flatMap 立刻输出并订阅 north，最终 west、north、east。flatMapSequential 等到 east 后依次输出 east、west、north。Maven 输出已清理，未打包 JAR。 [运行教程](../labs/reactor-warehouse-quote-order/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/81435c476d0db2e3ab419cf8d3600e3711b6988f)

NSQ + Go 延迟重试并继续处理下一笔发货

现有 NATS 与 Pulsar 实验分别覆盖发布去重及重试主题。仓库缺少 NSQ topic/channel、REQ 延迟重投和 FIN 的真实统计。本轮收录原生 nsqd 与 go-nsq。[NSQ TCP 协议](https://nsq.io/clients/tcp_protocol_spec.html#req)

NSQ 1.3.0、go-nsq 1.1.0、Go 1.24.2 三次通过。shipment-101 首次 REQ 后进入延迟队列，shipment-102 在其等待期间 FIN。原单第二次投递的 ID 和正文一致并完成。最终 2 条消息、1 条重投，deferred/in-flight/depth/timeouts 都为 0。下载归档、原生二进制及专用缓存已清理，未生成镜像或打包 JAR。 [运行教程](../labs/nsq-shipment-requeue/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bb6b254f6086f8eaa1102cdba5fcc76e95ca96db)

Hibernate Validator + Jakarta Validation 运单创建与修改校验

JSON Schema 教程覆盖原始事件，MapStruct 已覆盖更新赋值，仓库缺少同一 Java DTO 在创建和修改时使用分组并验证嵌套地址。本轮收录 Hibernate Validator。[Hibernate Validator 9.2 文档](https://docs.hibernate.org/validator/9.2/reference/en-US/html_single/)

JDK 17、Hibernate Validator 9.2.0.Final、Expressly 6.0.0 三次实测，每次四项通过。创建缺少电话和地址会被拒；部分修改允许省略，已提交的错误电话与邮编精确报告路径和约束。移除 PATCH 分组转换的对照漏掉地址检查并触发断言。构建与本轮专用 Maven 缓存已清理，未打包 JAR。 [运行教程](../labs/hibernate-validator-shipment-request/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d89a2d6708e676c003878eed5c196e1cadd4eb4c)

MyBatis-Plus + H2 用数据权限限制仓库订单查询

MyBatis-Plus 已覆盖租户、雪花 ID、乐观锁和批量导入，缺少单租户中员工可访问仓库的联表过滤。本轮收录 DataPermissionInterceptor 与带别名的 SQL 条件。[MyBatis-Plus 数据权限插件](https://baomidou.com/plugins/data-permission/)

JDK 17、MyBatis-Plus 3.5.19、JSQLParser 5.4、H2 2.5.252 实测。东仓返回 101、103，西仓 102，两仓管理员返回 101、102、103，无权或缺少上下文返回空。保留业务状态过滤，异常后恢复外层权限并清空调用上下文。两项测试通过，构建目录已清理，未打包 JAR。 [运行教程](../labs/mybatis-plus-warehouse-row-permission/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1f7974c458af930ea7a25ffb13fee1c7db10d9fc)

SQLite FTS5 + Python 同步已有商品表全文索引

SQLite 已覆盖 WAL 读快照与恢复，全文检索常见示例使用 Lucene 或 Elasticsearch。本轮补 SQLite 应用原表的外部内容搜索、历史回填和事务同步。[SQLite FTS5 外部内容表](https://sqlite.org/fts5.html#external_content_tables)

Python 3.13.7 与 SQLite 3.50.4 两次实测通过。历史商品在 rebuild 后才命中，未提交的改名只对写连接可见，回滚恢复旧词项。提交改名与删除后，独立连接只查到新词项且通过 integrity-check。去掉更新触发器的对照未查到新关键词。临时数据库已清理，未生成镜像或打包 JAR。 [运行教程](../labs/sqlite-fts5-product-index/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6ee511e406dc7336074a77f20a64416567b3244c)

QuestDB + HTTP ILP 乱序写入与分钟汇总

Flink 已用事件时间窗口，DuckDB 与 Iceberg 覆盖文件和快照，仓库缺少时序库原生写入、指定时间戳和 SQL 时间桶联动。本轮收录 QuestDB。[QuestDB 指定时间戳](https://questdb.com/docs/concepts/designated-timestamp/)

QuestDB 10.2.0、OpenJDK 25 ARM64 三次实测。HTTP ILP 依次提交并确认 103、102、104、101 可见；SQL 按时间排序为 101、102、103、104。指定 event_time、DAY 及 WAL 检查通过；UTC 两个分钟桶分别 18 和 38 件。数据库、下载包与本轮运行 JAR 已清除。 [运行教程](../labs/questdb-shipment-event-time/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e67ff4f19078d38100ccc71e30d704ac1240d8a9)

Spring Security 发货方法同时校验操作权限和仓库

OPA 与 SpiceDB 已覆盖独立策略服务，MyBatis-Plus 数据权限覆盖读查询。本轮补 Spring 服务方法的代理授权，联合角色权限和仓库归属后再执行写入。[Spring Security 方法授权](https://docs.spring.io/spring-security/reference/servlet/authorization/method-security.html)

JDK 17、Spring Security 7.2.0、Spring Framework 7.1.0 三次实测，各四项通过。真实代理允许东仓操作员发送东仓运单，同仓仅查看、跨仓和无认证上下文均拒绝且订单状态未改。测试服务和 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/spring-security-warehouse-method/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/15c1f6ea7e8f77408fbb00834a10048792db133f)

Apache Calcite + Java 自定义发货表过滤下推

jOOQ 展示构造关系库 SQL，DuckDB 与 QuestDB 使用内建表。本轮收录 Calcite FilterableTable，把自定义数据源支持的过滤和交还给引擎的条件用实际 JDBC 核对。[Calcite FilterableTable](https://calcite.apache.org/javadocAggregate/org/apache/calcite/schema/FilterableTable.html)

JDK 17、Calcite 1.42.0 三次实测，各三项通过。单仓库等值完整下推；混合 AND 时先筛出东仓三行，完整 AND 由 Calcite 计算后返回两行。错误移除整个 AND 会多返回 SHP-101，负对照失败。临时 Maven 依赖和构建目录已清理，未打包 JAR。 [运行教程](../labs/calcite-shipment-filter-pushdown/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7e4912d2300704580e47c014ee3f6c16770e13e6)

gRPC + Java 手动控制服务端流的入站配额

已有 gRPC 截止时间、健康、Wait-for-Ready，缺少服务端流与客户端应用处理进度的联调。本轮用真实本机 gRPC 端点验证手动入站请求。[gRPC 流控](https://grpc.io/docs/guides/flow-control/)

JDK 17、gRPC Java 1.86.0、Protobuf 4.33.0 两次联调。服务端提交三条后应用先获得 SHIP-101，逐次 request(1) 得到 102 与 103 并结束。自动请求的对照在继续申请前已交付 102，故意未通过断言。临时监听与代码生成输出已清理，未打包 JAR。 [运行教程](../labs/grpc-shipment-stream-flow/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0788285d89463e2dba91daffb0519a26f74a81f1)

OpenTelemetry Collector + OTLP 转换发货累计指标

Collector 已覆盖追踪转发和尾采样，指标教程已有 Prometheus。仓库缺少 OTLP 指标两种时间语义之间的真实转换，本轮收录 Contrib 的有状态处理器。[OpenTelemetry 指标模型](https://opentelemetry.io/docs/specs/otel/metrics/data-model/)

Collector Contrib 0.166.0 原生 ARM64 三次联调通过。两次增量 2、3 发往真实 HTTP 指标管道，后端收到累计 2、5，结束时间各自保留、开始时间共用 T0，保持单调整数与仓库、服务等属性。进程、临时目录、归档和原生二进制已清理，未生成镜像或打包 JAR。 [运行教程](../labs/otel-delta-to-cumulative/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/81a4ae440338e40c50b1a4d12e42a7c861392641)

PGlite + Live Query 在事务提交后更新发货列表

SQLite 教程覆盖本机数据文件和全文索引，PostgreSQL 教程覆盖服务端通知。本轮收录 WebAssembly PostgreSQL 的进程内 Live Query，验证绑定条件和事务回调。[PGlite Live Queries](https://pglite.dev/docs/live-queries)

Node.js 24.22.3、PGlite 0.6.1 多次实测。东仓初查为 PENDING，取消状态回滚后没有进入回调。提交打包事务后收到 PACKED，事务同时写入的西仓单不进入结果。扩大查询条件的对照多返回西仓 ID 并触发断言。进程内数据库、本轮 npm 依赖与下载缓存已清理，未打包 JAR。 [运行教程](../labs/pglite-live-shipment-list/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0c105779203c3e2f3e980cda07c0d80fe9042bd6)

HikariCP + Micrometer Prometheus 观察连接排队

现有 HikariCP 教程验证获取超时和连接恢复，Micrometer 已覆盖 HTTP 指标。本轮验证实际数据源排队如何通过指标导出，核对抓取内容和池名。[HikariCP 指标](https://github.com/brettwooldridge/HikariCP/wiki/Metrics)

JDK 17、HikariCP 7.1.0、H2 2.5.252、Micrometer 1.18.0 多次实测。等待时 active/pending/idle 为 1/1/0，另一借用者查到发货单并归还后为 0/0/1，三项使用同一池标签。省略指标工厂的对照没有生成指标而按预期失败。连接池、H2 临时数据和 Maven 输出已清理，未打包 JAR。 [运行教程](../labs/hikaricp-prometheus-pool-metrics/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e65727e239de9f559e458a6fc48880dbf0b19794)

Kafka + Java 验证提交与中止事务的读取差异

仓库已覆盖 RocketMQ 事务消息、Kafka 消费位点与 Spring Kafka 死信，缺少 Kafka 生产者事务和消费者隔离的真实对照。本轮验证同一个分区实际记录的可见性。[Kafka isolation.level](https://kafka.apache.org/44/configuration/consumer-configs/#isolation.level)

Kafka 4.4.0、Java 客户端 4.4.0、JDK 17 三次真实联调。中止 shipment-101 处于位点 0，提交 shipment-102 位点 2。两个消费者都读到分区末尾 4；read_committed 只读到 102，read_uncommitted 读到 101 与 102。实验镜像、容器和编译目录已清理，未打包 JAR。 [运行教程](../labs/kafka-shipment-transaction-visibility/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/38e6595102c0699e133c7876d93b5d63baea9bfb)

Apache Dubbo Triple + Java 直连查询仓库运费

已有 Dubbo Tag Router 说明，尚缺实际 Triple 服务提供者和直连消费端的配合。本轮使用 Java 服务接口与两个隔离进程验证回环 RPC。[Dubbo Triple Java 接口](https://dubbo.apache.org/en/overview/mannual/java-sdk/tasks/protocols/triple/interface/)

JDK 17、Dubbo 3.3.7 三次实测通过。东仓和西仓三箱报价分别 1100 与 1800 分，提供者观察到两个实际 IPv6 回环请求。关闭后子 JVM 正常退出，原地址可重新绑定。临时进程、生成类和构建输出已清理，未打包 JAR。 [运行教程](../labs/dubbo-triple-shipment-quote/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e1f0bbdc3a97577e0d666266fa99e5d17d14e34d)

Fastify + JSON Schema 校验参数并约束运单响应

TypeSpec 实验验证生成的 HTTP 契约，Spring MVC 已覆盖版本路由。本轮收录 Node.js 的 Fastify，实测运行时请求校验及按响应状态序列化字段。[Fastify 校验与序列化](https://fastify.dev/docs/latest/Reference/Validation-and-Serialization/)

Node.js 24.22.3、Fastify 5.12.8 两次本地 HTTP 实测通过。合法单返回 200 和两个公开字段，格式错误返回 400 且不查询，未知合法单返回 404。去掉 200 Schema 后合成内部字段也被序列化，负对照失败。测试监听、npm 依赖与专用缓存已清理，未打包 JAR。 [运行教程](../labs/fastify-shipment-response-schema/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0ca2f02a3c5e0c876eb6e2064a264e1deefc0ce6)

Helidon SE + Java 21 实测 HTTP 虚拟线程处理器

Undertow 已演示 XNIO Worker 移交，现有代码缺少 Java 21 虚拟线程 WebServer 的真实请求验证。本轮收录 Helidon SE，检测进程内处理线程及两个请求的顺序。[Helidon WebServer](https://helidon.io/docs/v4/se/webserver/webserver)

JDK 21、Helidon 4.5.7 三次真实 HTTP 验证。承运商调用等待时状态请求返回 READY，释放后承运商返回 carrier-confirmed，两次均为 200，实际线程标志为虚拟。提前放行的反例触发顺序断言。回环监听、构建输出及专用 Maven 缓存已清理，未打包 JAR。 [运行教程](../labs/helidon-virtual-shipment-requests/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/25ef61243e996295acd13d60ad1f4ccbb54a1f53)

ZeroMQ + JeroMQ 按仓库前缀分发即时通知

现有消息分册多通过独立 Broker 演示确认和重试，缺少直接 Java 消息套接字与 XPUB 订阅可见性的实际用法。本轮收录 ZeroMQ 与 JeroMQ。[ZeroMQ Pub/Sub](https://rfc.zeromq.org/spec/29/)

JDK 17、JeroMQ 0.6.0 两次真实 TCP 通过。发布端先收到东仓和西仓订阅帧，再发送主题与正文，两个订阅端各仅得到自己的状态。加宽西仓前缀的对照收到东仓消息并触发断言。套接字和 Maven 构建输出已清理，未生成镜像或打包 JAR。 [运行教程](../labs/zeromq-warehouse-subscription/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ae492f9b1f2d7aea0774d52100d43c834f9415b2)

Apache Artemis + Jakarta JMS 同队列延时提货提醒

已验证 Artemis 消费者选择器及死信，RocketMQ 教程已有定时事件。本轮补 Artemis 的 JMS 发送延迟与 Broker 调度状态，验证同队列即时和延时消息。[Artemis 调度消息](https://artemis.apache.org/components/artemis/documentation/latest/scheduled-messages.html)

JDK 17、Artemis 2.57.0 三次真实内嵌 Broker 验证。先发送的 SHIP-101 在调度记录中，后发送的 SHIP-202 先到；到期前查询为空，SHIP-101 达到到期时间后收到，调度数量归零。Broker、临时数据及编译目录已清理，未打包 JAR。 [运行教程](../labs/artemis-scheduled-shipment-delivery/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6dc58bd9be4ef7ee4972ea9ad8ae7706e428b807)

Mosquitto + Paho MQTT 5 遗嘱报告意外掉线

现有 MQTT 实验覆盖设备持久会话和离线指令，本轮补 Broker 代设备报告意外断开及正常维护下线时的区别。[MQTT 5.0 规范](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html)

Mosquitto 2.1.4 macOS ARM64、Paho 2.1.0 三次真实联调。普通维护发送 DISCONNECT，异常终端关闭 TCP 后监控收到该终端 QoS 1 离线遗嘱。收到后续标记时整个观察序列中没有维护遗嘱。构建源码、专用二进制、虚拟环境和临时进程均清理，未生成镜像或打包 JAR。 [运行教程](../labs/mosquitto-warehouse-last-will/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e56283f408573e962d8005a673aaa28bb8c7aa3)

Hibernate ORM + H2 发货单与货品明细抓取

目录已有 jOOQ 的嵌套明细查询和 MyBatis 的映射示例，Hibernate ORM 尚无实际教程。选取发货单列表展开一对多货品明细的读取场景，说明在保留实体映射的情况下如何控制查询次数。

macOS arm64 上用 JDK 17、Hibernate ORM 7.4.17.Final 和 H2 2.5.252 在独立 Session 中实测。延迟加载执行 4 条 JDBC 语句，HQL `LEFT JOIN FETCH` 执行 1 条。两组结果均为 101→[1001, 1002]、102→[2001]、103→[]。单独改用内联结时，空明细发货单断言失败。已删除实验构建产物和独占 Maven 依赖。 [运行教程](../labs/hibernate-shipment-fetch-plan/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/df7c08b89b898f30c3ab3fb84a873a4db99c6dce)

Quartz 按仓库时区跳过停业日

已有 JobKey 并发限制、JDBC 补跑和任务进度恢复。调度指南的 Cron 时区及日历排除尚无实测，补上仓库按北京时间做工作日对账并排除临时停业的接法。

用 JDK 17 和 Quartz 2.5.2 注册实际 CronTrigger、HolidayCalendar 和 RAMJobStore。固定时间窗口内，基本工作日计划为北京时间 2025-12-05、08、09 的 10:00，排除 08 日后仅剩 05、09 日。两个 JVM 默认时区下计算结果一致，已清理实验构建产物。 [运行教程](../labs/quartz-holiday-calendar/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d37f720bdb26919fa5b0a027c06f8b046822a615)

MySQL JSON_TABLE 拆分发货费用

现有 MySQL 教程涵盖事务行锁、索引、回调冲突写入和复制。缺少对供应商回调 JSON 中多项费用展开、合计和异常字段核对的实测。

在 ARM64 Docker 运行官方 MySQL 8.4.13.1 镜像，SELECT VERSION() 为 8.4.13。展开 7 项，前两单合计 16.55 和 1.75。第三单金额缺失标记为 0，显式 JSON null 标记为 1，汇总返回 SQL NULL。金额为对象的合法 JSON 被金额转换拒绝，收到 3666 (2203F)。验完清理本轮容器、数据卷及镜像。 [运行教程](../labs/mysql-json-table-shipment-fees/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/53efcae7647fadf2992f5209b267d2c8f107d962)

OkHttp + HTTP ETag 重新验证商品价

已有 Spring 声明式出站调用、回源合并和应用内缓存。补上 OkHttp 按 HTTP 规则管理磁盘响应并重验商品价格的接法。

JDK 17、OkHttp JVM 5.5.1 用回环 HTTP 和真实磁盘缓存实测。源站依次返回 200、304、200、304，收到的标签依次为空、v1、v1、v2。两次网络 304 均由调用方读到带缓存价格的 200。改价 4900→5200 后重验使用 v2。实测 4 次网络请求、2 次缓存命中，已清理两个构建目录和隔离依赖。 [运行教程](../labs/okhttp-product-cache-revalidation/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5f1371ae5e184e0b09f65601d98019468367faea)

jsoup 导入供应商商品目录

现有文件导入示例包含 CSV 和 JSON 结构校验，供应商只提供 HTML 目录时还没有接入实例。选择按商品区域抽取结构化数据、保留说明中约定格式的用法。

用 JDK 17 和 jsoup 1.24.1 从本地样例抽取 CRATE-42 与 PAD-08 两件商品，价格分别为 29.90 和 8.05，排除侧栏。说明保留 p、strong、em、a 及允许的 HTTPS 链接，移除无关标签和属性。相对地址转换为供应商绝对 HTTPS 地址。独立复跑 2 项通过，构建目录已清理。 [运行教程](../labs/jsoup-supplier-catalog/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4c46cb36284eef15b511c1aea17051be8036343b)

ArchUnit 校验发货模块分层

仓库已有 Spring Modulith 的业务模块约束。补上 ArchUnit 在原生 Java 项目中检查 Web、应用、领域和存储层依赖的接法。

JDK 17 和 ArchUnit 1.5.1 读取真实编译类。正常 Web→应用→领域端口流程读出发货单 42 的 READY 状态，测试定位应用层 DirectShipmentLookup.find(long) 对存储实现 InMemoryShipmentStatus.statusOf(long) 的调用。移除该约束的反例使预期违规断言失败。2 项测试通过，所用构建目录及独占 Maven 缓存已清理。 [运行教程](../labs/archunit-shipment-layering/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/93b903a649bc4d12c6a3c10a78d07c883cf7a886)

Go decimal 整单优惠分摊与分币尾差

近期多为 Java 与数据库。已有费用精确求和教程，缺少 Go 订单结算把整单优惠分摊到商品行并复用到对账的实测。

Go 1.24.2 和 shopspring/decimal 1.6.0 实测。1.00 元按固定行 ID 分成 0.34/0.33/0.33，2.53 元分为 2.02/0.51/0.00，反转输入顺序结果一致。三行独立舍入的对照为 0.99。五种无效输入被拒绝，测试、go vet 和独立复跑通过，临时 Go 缓存已清。 [运行教程](../labs/go-decimal-invoice-discount/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/71b0447a612024ef12487fd1405a5b1e4eface78)

Logback AsyncAppender 在日志过载下的保留规则

日志分册已有 Logback 和 Micrometer 传播 MDC 的做法，缺少业务线程异步写日志时的队列过载实测。补上慢下游与队列丢弃阈值的应用方式。

JDK 17 和 Logback 1.6.8 用真实 AsyncAppender 和可控阻塞的下游。10 槽队列剩 1 槽时下一条 INFO 被丢弃，WARN 作为第 10 条入队。释放下游后，含已经处理中的 INFO，共 11 条被接收事件按 FIFO 写出，队列清空。独立 JUnit 复跑通过，构建输出已清。 [运行教程](../labs/logback-async-overload/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/87148b5b6c9451abcec338b71dfb07ee4aa3c064)

Spring Integration 按运单聚合包裹扫码

现有消息教程主要验证 Broker 投递、消费和重试，应用层在相同运单的包裹全部扫齐时才输出结果的聚合场景尚无实测。

JDK 17 和 Spring Integration 7.2.0 使用真 DirectChannel 与 Aggregator。42、43 两单交错，重复 A-2 时无齐件输出。补齐 A-1 后输出 42 的 [A-1, A-2]，补齐 B-2 后独立输出 43。迟到重复和错单包裹走丢弃通道。以消息条数作反例会提前输出 42，断言能拦住。独立 2 项通过，构建和独占依赖已清。 [运行教程](../labs/spring-integration-shipment-aggregator/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8579f8a30af1c53a51f8c5fe84d220cd734f9687)

Woodstox 分批读取 XML 发货清单

现有教程覆盖 CSV、HTML 和 XLSX，缺少读取 XML 清单且在文件截断时保留导入状态的演示。选用 Woodstox 和 StAX 模拟按批写暂存。

JDK 17 和 Woodstox 7.3.0 用实际 XML 解析实测。有效文件 5 单 12 件，按 2、2、1 暂存后标记可用一次；截断第三单时仅暂存前两单，可用导入为 0；无效件数返回运单和第 2 行位置。两次运行均 3 项通过，清掉构建输出和独占 Maven 依赖。 [运行教程](../labs/woodstox-shipment-manifest/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eed0fcc0dac9f3c3172fd75a91cb7cbcef391938)

Apache Pekko Typed Actor 按运单安排箱位

目录已有消息 Broker 和应用内事件，尚无 Java Actor 并发更新同一业务对象的示例。选取多工作者争用同一张发货单箱位的场景，说明信箱、状态和生命周期。

JDK 17 和 Apache Pekko 2.0.0 启动真实 Typed ActorSystem。对同张 3 箱余量运单并发申请 2+2，始终只有一笔成功且剩 1。两次独立跑的获胜工作者不同。收到该 Actor 终止通知后，另一单仍正常申请 4 箱，余量 0。独立复跑通过，ActorSystem 和构建目录已清理。 [运行教程](../labs/pekko-shipment-reservation/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b0c7311bfc9ca12716f3936cf389a7b1b24264a4)

Pydantic Settings 校验 Python 发货 Worker 启动配置

已有 Java 配置监听和 Go 功能灰度，缺少 Python Worker 把本地 dotenv、容器设置和凭据文件合成类型化启动配置的示例。

Python 3.13.7、Pydantic 2.14.4、pydantic-settings 2.16.3 复跑。环境变量把队列从 shipment-dev 改为 shipment-east、批次 20 改为 50，间隔保留 8 秒。挂载文件提供凭据，默认模型 JSON 遮盖值。批次 0 与缺失凭据精准定位字段。两次各 3 项通过，pip check 无依赖异常，独占虚拟环境已删除。 [运行教程](../labs/pydantic-settings-shipment-worker/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5c909776454cdfb1931a9b9821a63407f20796a6)

bbolt + Go 按租户续读本地发货快照

已有 RocksDB 双键原子写和 jOOQ 数据库游标页。补上 Go Worker 扫描本地键值存储时，先固定读事务的一致视图、再按租户边界续读的用法。

Go 1.25.11 与 bbolt 1.5.0 用真实临时数据库。首次读 010 后独立写事务提交 020，原快照仍续读 030/040，新快照沿同一游标读到 020/030、随后 040。跨租户游标被拒绝，删掉上一页末键后继续读取 030 没少一行。3 项测试和 go vet 通过，已清理临时数据库、独占工具链及 Go 缓存。 [运行教程](../labs/bbolt-tenant-shipment-scan/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1795384266ec2481e787685ece80ac9d9cb76543)

jte 预编译发货通知 HTML 模板

现有模块教程涵盖 DTO 映射、校验和事件投递，缺少 Java 通知服务用类型化数据生成发货邮件的示例。选择 Maven 构建期生成并编译 HTML 模板的用法。

JDK 17 和 jte 3.2.5 生成 Java 再编译，运行时加载已编译模板。实际显示运单 42、包裹 2，收件人的符号和引号按正文及属性上下文转义。将整数误作字符串调用的独立反例由 javac 在构建时报错。干净检出复跑通过，模板编译产物及独占依赖已清。 [运行教程](../labs/jte-shipment-email/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/738d0280b1b442b9743e0affb739ce3e9f3694a7)

Polars 按北京时间统计各仓运费周报

此前 DuckDB、Arrow 和 Calcite 已覆盖结构、输入批次以及 SQL 过滤。补上 Python Polars 按业务时区跨多个物流 CSV 统计周报，并检查实际计划。

Python 3.13.7、Polars 2.2.0 对两个 CSV 惰性扫描。11 月 23 日周 EAST/WEST 分别 2 单 1399 分、1 单 350 分；11 月 30 日周分别 1 单 500 分、2 单 2350 分。先按 UTC 划周和把结束零点算入的对照均被断言捕获。优化计划实际只扫 4/6 列并下推状态筛选，独立 2 项通过，虚拟环境和下载轮子均已清。 [运行教程](../labs/polars-shipment-weekly/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0021cfeee44450285bca37912eab46979ce8c0cb)

Spring Framework 重试与 JDBC 事务边界

已有 Spring 并发限制和 Resilience4j 对 HTTP 调用的重试。补上 Spring Framework 7 代理在本地发货事务失败后回滚，再独立开始下次尝试的接入示例。

JDK 17、Spring Framework 7.1.0 与 H2 测试用实际 JDBC 写入和事务完成回调。暂时异常首次写入后回滚，第二次用同一主键提交 1 条 READY。业务异常仅尝试 1 次；连续暂时异常共尝试 3 次并全部回滚。禁用事务的对照失败。独立 3 项通过并清理构建。 [运行教程](../labs/spring-transactional-shipment-retry/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/af020ae9c0e7650c522ccf163af160c6eed7ee71)

ClickHouse ASOF JOIN 匹配发货时供货成本

ClickHouse 已有增量汇总和多版本更正去重，缺少以实际发生时间关联供应商历史报价。选发货商品成本对账，验证缺失历史与真实零价。

使用 Python 3.13.7、chDB 4.5.1 和 ClickHouse 26.11.1.1 实跑六笔。刚生效用 11.20 两件计 22.40，随后生效的 13.45 三件计 40.35，未来价 99.00 未用。无早期同供应商和货品价格为 NULL，匹配零价仍是 0.00。独立复跑通过，临时会话目录和专用虚拟环境均已清。 [运行教程](../labs/clickhouse-asof-shipment-cost/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f79067b953291fe3f21afd4fbfecbb139f7d1d74)

Caffeine getAll + JDBC 批量回源商品价

Caffeine 已有热点刷新、权重和跨实例失效，尚无商品列表在一轮请求中把不同缺失 SKU 合并查询的实测。补上 getAll 与 JDBC 批量读取的用法。

JDK 17、Caffeine 3.3.1 和实际 H2 JDBC。第一轮 A, A, B 只查询 A/B，第二轮 B, C, UNKNOWN 只查询 C/UNKNOWN 并保留命中 B，第三轮 A/C 全部命中。数据库实际只有两条 SQL，不存在商品未出现在结果。两次复跑通过并清理构建和隔离依赖。 [运行教程](../labs/caffeine-bulk-product-prices/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3e9bfb2a0b9fe7cc6de5a1bb2fe1b727c68e0fb6)

SQLGlot SQLite 发货日报迁移到 DuckDB

已有 DuckDB 报表、Calcite SQL 读适配器及各数据库的业务例子，尚无用 Python 做方言转换后两边执行验证。选 SQLite 日报迁移 DuckDB，保留日期分组、NULL 和金额样本。

Python 3.13.7、SQLGlot 30.37.0 与 DuckDB 2.0.1 对实际 SQLite/DuckDB 两端执行。方括号变双引号，STRFTIME 参数换序，报表 3 行完全相同，运费 775/420/900 分。原方言直接执行的对照被 DuckDB 拒绝，缺表名在转换时被拒绝。两次各 2 项测试通过，独占 venv 已删。 [运行教程](../labs/sqlglot-shipment-report/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b51612e66f220bb7cf27d39e9923d73559726ca0)

CEL Java 校验并执行当日快送规则

已有 CUE 部署校验、OPA 仓库授权和 LiteFlow 履约工作流。补上同一 Java 进程中编译带明确输入类型的运营业务表达式，再复用到多笔发货的用法。

JDK 17 和 CEL Java 0.15.0 实测。东仓、4 箱、12000 克、商家开启时返回当日快送，错仓、多一箱、重一克和未开启各自返回标准配送。整数和字符串比较及返回字符串的两个配置在编译阶段被拒绝。独立 3 项通过，临时 Maven 缓存和构建输出已清。 [运行教程](../labs/cel-java-shipment-routing/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/714fdc76173cf3aee4e205bcd207730aaee61424)

H3 配送点网格归组与合单候选

已有 Redis 地理坐标查询，缺少用固定分辨率空间网格为运单分桶、圈出近邻并按距离筛选的应用例子。选仓库配送的合单候选。

Python 3.13.7 与 H3 Python 4.5.1、Core 4.5.0 实测。5 点落入 4 格，中心格有 2 点。一圈候选 4 个；按 0.65 公里球面距离保留 3 个，分别为 0.131、0.250、0.598 公里。邻格中 1.013 公里的点被距离筛除，另一点没进入候选。独立 2 项通过，临时 Python 环境已清。 [运行教程](../labs/h3-shipment-neighborhood/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7d3034e8a4f891ba92492e62480baded634ebf10)

Spring Batch 本地并行分仓发货汇总

已有 Spring Batch CSV 分块重启，用一个 worker。选有独立分仓数据的日结，用 Spring Batch 6 的本地分区和 H2 元数据实测并行步骤及完成状态。

JDK 17、Spring Batch 6.1.0 和 H2 2.5.252。三个工作线程在同一屏障会合，东仓 2 单 1500 分、北仓 0 单 0 分、西仓 1 单 2000 分。JDBC 作业库记录 manager 与 3 个 worker 均 COMPLETED，重读可见各自仓库上下文。去掉仓库条件的对照导致误汇总并被断言捕获。独立复跑通过，构建目录和隔离缓存已清。 [运行教程](../labs/spring-batch-warehouse-partitions/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ae574119f164e2ffda0093d36e39ab1a74e3bbf6)

Liquibase 显式 demo 上下文限制样例数据

已有 Liquibase 标签回退验证，尚无多个环境共用 changelog 时隔离演示种子数据的实测。选 @ 上下文加 H2 验证省略过滤条件时的行为。

Liquibase 5.0.4、JDK 17、H2 2.5.252 实测，无上下文及 production 都执行建表，样例数为 0。显式 demo 连续更新两次只有一条样例和两条已执行迁移记录。去掉 @ 的对照在无上下文时意外写入，断言检测到。独立两项测试通过，三个构建目录及隔离依赖已清。 [运行教程](../labs/liquibase-demo-context/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/01a7acb74a23a4a6ed217590b450017a8e031314)

Apache PDFBox 读取运费发票并核对金额

已有 Apache Tika 核对上传文件的 MIME，缺少将固定版式文本 PDF 提取为对账字段的独立示例。选 PDFBox 的页面位置排序与金额校验。

JDK 17 和 PDFBox 3.0.8 实际生成并解析两份合成发票。按位置排序得到 FRT-DEMO-101、CNY、BigDecimal 138.40；两条合计字段被拒绝。关闭排序的对照因发票号无法正确提取而失败。独立两项通过，合成 PDF、字体缓存、Maven 依赖和构建输出已清。 [运行教程](../labs/pdfbox-freight-invoice/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c61cdf7b15483cc5cc31644c9c08f51729dcb993)

fsnotify 热加载 Go Worker 本地配置

已有 Nacos 远端配置和 Pydantic 进程启动读取，缺少 Go 进程用文件事件重读部署侧原子替换后的配置并保留有效值。

Go 1.24.2、fsnotify 1.10.1 在 macOS ARM64 用真实文件事件。连续三次原子替换触发目标重读，生效批次 16→32，损坏 JSON 返回 SyntaxError 且保留 32，下一次有效替换生效为 64。独立 `go test -count=3` 与 `go vet` 通过，临时文件和隔离 Go 缓存已清。 [运行教程](../labs/fsnotify-worker-config-reload/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a83073f8f7cf5f392b9229042dc96e87ef27749a)

Dropwizard Metrics 装箱件数滚动直方图

已有 Micrometer 耗时桶和指标标签预算。补上应用端按时间窗口观察仓库每批装箱件数，并区分窗口样本与累计计数的做法。

JDK 17 与 Dropwizard Metrics 5.0.8 实测 5 秒窗口。t3 样本 10/20/60/90，中位数 40，累计 4；t6 剩 10/20，中位 15，累计仍 4；t9 窗口空，追加 30 后窗口仅 30，累计 5。错误的 60 秒窗口被断言捕获。独立复跑通过，构建和隔离 Maven 依赖已清。 [运行教程](../labs/dropwizard-rolling-packing-metrics/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8856fd20daef38b3449515aeb3e988d9c64e703f)

Zap 按级别与消息采样承运商超时日志

近期有 Java Logback 的队列过载实验，缺少 Go 报价应用根据重复消息做时间窗采样并核对结构化字段的示例。

Go 1.24.2 与 Zap 1.28.0 用真实 JSON Core 和可控时间。单秒 8 条重复 WARN 保留第 1/2/5/8 条，变更级别或文本后分别放行。推进 1.1 秒，同类型超时重新放行。11 条共实际写出 7 条，回调记录 4 条丢弃。独立 `go test -count=3`、`go vet` 通过，专用模块与编译缓存已清。 [运行教程](../labs/zap-carrier-log-sampling/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8d0a86ab3cf742daa265b13c94de1cdc2c23510e)

Jackson 3 通过类型字段映射发货事件

现有 Spring HTTP 和 JSON Schema 教程已用 Jackson 做简单映射或校验，缺少同一 Topic 中多个 Java 业务类型的命名合约。补上打包和承运交接的用法。

JDK 17、Jackson 3.3.0 实测同一 JSON 列表解析出 3 箱的打包 record 与 east-courier 的交接 record。序列化写出 shipment.packed 并能往返同一值。未登记的 shipment.rerouted 和缺少类型字段均抛 InvalidTypeIdException。独立两项通过，目标目录和隔离依赖已清。 [运行教程](../labs/jackson-shipment-event-types/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/81c5dee5b43513df3f0f77edc2c8339fff15c10f)

Prometheus Pushgateway 暴露短命仓库对账结果

已有 Prometheus 应用抓取、Blackbox 外部探测和告警规则。补上退出很快的服务级批任务推送结果，并实测稳定分组的更新和下线清理。

用官方 Pushgateway 1.11.4 macOS arm64 实跑两仓分组。上海 PUT 使未匹配数 3→1，移除未随本次推送的耗时值，北京仍 7 和 0.75 秒。DELETE 上海返回 202，轮询 /metrics 到只剩北京。独立复跑通过；已按 SHA 清理下载归档、二进制和实验进程。 [运行教程](../labs/prometheus-pushgateway-warehouse-batch/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1cb46d5e9d5cb646593ea96c4a25e672d46c8f9c)

Maven Enforcer 构建前拦截依赖版本冲突

已有运行前的 Kubernetes 和数据契约校验，缺少 Java 构建验证阶段检查直接与传递依赖收敛的实例。用实际 Commons Text 的传递路径演示。

JDK 17、Maven Wrapper 3.9.11、Enforcer 3.7.0 实跑。Commons Text 1.15.0 与直接依赖都选 Lang 3.20.0 时通过。将直接版本改为 3.12.0 后 `validate` 返回非零并报告两条路径。独立干净检出两种情况一致，未打包 JAR，隔离 Maven 依赖已清。 [运行教程](../labs/maven-enforcer-dependency-convergence/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/566b923bd1d2a10a79de7c05e615679ed7155304)

OpenAPI Generator 生成 Java 运单查询客户端

仓库已有 TypeSpec 生成契约和 Spring HTTP 声明式手写接口，没有消费既有 OpenAPI 并在 Maven 构建生成客户端后实际调用的教程。

JDK 17、OpenAPI Generator 7.28.0 的 java/native 模板生成并编译客户代码。实际回环 HTTP 验证 SHIP-42 返回 200、READY、2 个包裹，缺失运单返回 404 与 SHIPMENT_NOT_FOUND。独立测试通过，生成代码、编译输出及专用 Maven 依赖已清，仓库保留契约、配置和测试源码。 [运行教程](../labs/openapi-generator-shipment-client/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cd04327eb4763f7937b7213ebc3bbde14e7705e6)

Kafka Streams 订单与运单的事件时间关联

近期 Kafka 教程覆盖位点、事务可见性和死信，还没有流处理的晚到消息关联。选相同订单键的确认和运单，用 TopologyTestDriver 验证窗口和 grace。

JDK 17、Kafka Streams 4.4.0 的实际拓扑测试。流推进至 10:06 后同一条 10:04 运单输出 order-101→confirmed|tracking-101，保留 10:04 事件时间；推进至 10:08 时原订单窗口状态已过期，输出 0 条。独立两项通过，本机状态目录、构建和 Maven 隔离依赖已清。 [运行教程](../labs/kafka-streams-shipment-join/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/91ed32bfec079e9b61a8f6fe4d9105f2f83c8e9e)

Restic 恢复发货对账导出的历史快照

已有 Litestream 恢复 SQLite 副本，用独立文件目录保存和复核反复覆盖的 CSV 是另一个真实任务。选 Restic 加密快照、按版本恢复和完整性检查。

使用核验官方校验和的 Restic 0.20.0 macOS ARM64 原生程序。创建两份不同快照，旧快照恢复 101/1120 分，最新恢复 101/1345 分和 102/890 分。新目录下字节一致，原报表未被改写，check --read-data 通过，错误测试密码被拒。独立复跑成功，已删除测试仓库、归档与二进制。 [运行教程](../labs/restic-shipment-report-restore/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7c926833662abf5081e15d09cd6d3ffab4a813ae)

Resilience4j 有界线程池处理阻塞报价

Resilience4j 分册已有信号量并发控制与多承运商隔离，待补有界线程池模式。选承运商阻塞报价，用返回阶段和实际队列状态验证调用方、工作线程及等待槽。

JDK 17、Resilience4j 2.4.0。一个专用线程和一个队列槽时，S101 在 bulkhead-carrier-quotes-1 执行，S102 等待，S103 同步抛 BulkheadFullException 并记录一次拒绝。释放首笔后实际执行顺序 S101/S102，队列清零。独立复跑通过，关闭线程池并清理构建与隔离依赖。 [运行教程](../labs/resilience4j-thread-pool-shipments/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/168dd97c858ad44dddc688fec3df2fe0aea13e8c)

Goose SQLite 发货迁移失败回滚与重跑

已有 Flyway 和 Liquibase Java 迁移，缺少用独立 Goose CLI 与 SQLite 核对 DDL 和数据回填在同一次失败后的一致性。

校验官方 SHA256 的 Goose v3.30.2 macOS arm64 原生 CLI 实测。v2 的新增列后写入重复主键失败，新增列与 v2 记录都回滚，运单 101 仍为 READY。修正未完成的 v2 后出现 PENDING_LABEL，版本为 0/1/2；重复 up 不变。独立复跑通过，临时数据库和 Goose 可执行文件已删除。 [运行教程](../labs/goose-shipment-migration/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b0b6c1e57d21370431f95e7c979ba09fed0e603e)

Parsson 与 JSON Merge Patch 区分省略和显式删除

已有 MapStruct 更新 Java 对象的部分字段，尚缺传入 JSON 时清楚区分省略、显式删除及整体替换数组的教程。选运单备注和通知渠道。

JDK 17、Parsson 1.1.9、JSON-P 2.1.3 实跑 12 项。只传渠道保留备注；显式 null 删备注、空数组保留字段并清空渠道。非法字段和顶层数组被拒绝。把 null 当省略的反例被断言捕获，独立复跑通过，隔离 Maven 依赖和构建目录已清。 [运行教程](../labs/parsson-shipment-merge-patch/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/76335552a70f20db60df6ca0243ec443177137dc)

CloudEvents Go SDK 对比两种包裹 HTTP 事件格式

已有 Broker 投递、Dapr 状态和 Jackson 业务类型映射，尚无独立 CloudEvents SDK 在 HTTP 上验证事件信封和头部的例子。

Go 1.24.2、CloudEvents SDK v2.16.2 用真实回环 HTTP 运行。同一个 evt-parcel-101 以 structured JSON 信封或 binary ce-* 请求头加业务 JSON 送达，均返回 204。缺 ce-id 返回 400 且未接收包裹业务事件。独立 go test 和 go vet 通过，临时 Go 模块/编译缓存已清。 [运行教程](../labs/cloudevents-http-parcel/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a406f1e8ccea32c032a207dfd6ea52767638094b)

Spring WebFlux SSE 导出进度断线续接

已有 NGINX SSE 转发，缺少 WebFlux 应用保存历史事件并让客户端按已接收的 SSE ID 续接的做法。选仓库导出进度，验证历史补发与持续实时更新。

JDK 17、Spring WebFlux 7.1.0 与 Reactor Netty 1.4.0 用真实本机客户端验证。客户端收到事件 1 后断开，重连带 Last-Event-ID: 1 后补收 2，同连接继续收新事件 3 并结束。坏游标 400、未知任务 404。独立两项通过，监听、目标目录和专用 Maven 缓存均清理。 [运行教程](../labs/webflux-export-progress-sse/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8c0ba8ae7ff33bf5944623cef4d6eca8a33e2ec3)

Apache HttpClient 5 按路由给承运商分配连接

已有 OkHttp 响应缓存及 JDBC 池指标，缺少在同一个 HTTP 连接池内限制某个承运商路由占用并验证另一个还能响应的例子。

JDK 17 与 Apache HttpClient 5.6.5 使用两个真实回环端口。全局 2、每路由 1 时，东仓 1 条已租用且 1 条等待，西仓先返回，释放东仓后两单按序响应，等待为 0。放大东仓路由上限的对照观测到 2 租用、0 等待，断言拒绝。独立复跑通过，监听、构建输出和专用 Maven 依赖已清。 [运行教程](../labs/httpclient5-carrier-route-pool/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/43352dffe7d775b0b91b820aef04d90fd94f8ad9)

APScheduler 合并或逐期执行积压的仓库对账

已有 Quartz Java 的一次性任务补跑，尚无 Python 调度器在多次到期时控制合并并观察原计划时间的例子。

Python 3.13.7、APScheduler 3.11.3 用实际后台调度器注册四次已到期运行。设宽限 600 秒时，coalesce=True 仅执行最后一次，coalesce=False 按计划时间顺序执行四次。两次独立运行均 2 项通过，已关闭调度器和执行线程并删除独占 venv。 [运行教程](../labs/apscheduler-reconciliation-coalescing/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8198bc8c9c81fcefe1e959e74c38063413119e93)

FastAPI Lifespan 管理 HTTPX 仓库连接

已有 Python Pydantic 启动配置、Java HTTP 客户端及 Node.js 路由示例，缺少 Python API 在一个实例内按生命周期共用客户端并关停释放的教程。

FastAPI 0.165.0、HTTPX 0.29.0、Python 3.13.7。入站经 ASGITransport 和 LifespanManager，出站用真实回环仓库端点。两次 200 和一次上游 503 共复用同一条 TCP，503 映射为 502，停机关闭客户端和连接。独立复跑通过，临时 venv 和本机测试资源已清。 [运行教程](../labs/fastapi-httpx-lifespan/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/faedc9d7a9f7663bfbf6284de002cb32f90220b2)

Vert.x Event Bus 请求 worker 核对发货库存

已有 Core NATS 跨进程请求应答及 Spring Integration 分组聚合。补上 Vert.x 本地 Event Bus 调用阻塞库存逻辑的线程归属和回报结果。

JDK 17、Vert.x 5.2.3 的真实本地 Event Bus。库存 6 时申请 2 件通过，申请 7 件收到 RECIPIENT_FAILURE 409，件数 0 收到 400。卸载 worker 后同地址返回 NO_HANDLERS。核对库存读发生在 worker 线程，独立复跑 4 条路径通过，线程、构建目录与隔离缓存已清。 [运行教程](../labs/vertx-shipment-eligibility/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6529f68b6baba57ef034143bd8c5079032f2f1af)

Micronaut 按承运商绑定配置及创建客户端

已有 Python 启动配置和 Go 热加载，缺少 Java 框架把同一前缀下多个业务配置生成独立命名客户端的用法。选不同承运商的费用配置。

JDK 25 与 Micronaut 5.2.27 实际编译生成 Bean 定义和启动 ApplicationContext。2 公斤 express 报价 1310 分，economy 使用默认费率报价 600 分。未知 Bean 以及缺少起步价的配置组均被发现，完整组仍可报价。独立两项通过，生成代码与专用依赖已清。 [运行教程](../labs/micronaut-carrier-quote-config/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3bdd9285208303ff36720d2557c28e1f162d7e4c)

Delta Lake 与 PyArrow 重放发货增量批次

已有 Iceberg 结账快照和 DuckDB Parquet，缺少用轻量 Python/Arrow 批次合并 Delta Lake 并验证重复批次、晚到旧版本和实际事务日志的例子。

Python 3.13.7、deltalake 1.7.0 与 PyArrow 26.0.1 对实际 Parquet 和 Delta 日志验证。首次 MERGE 更新 1 插入 1，3 条费用共 4799 分，提交至版本 1。重放和较旧版本均 0 更新/插入并停在版本 1。独立复跑通过，临时表数据、pip 临时目录和 venv 已清。 [运行教程](../labs/delta-rs-shipment-merge/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/813e1319f851ca707a64ce6b943ff3efb3260670)

Go errgroup 取消并查中的其他仓库请求

已有 Reactor 并发输出顺序和 Java 调用链时限，尚无 Go 并行 HTTP 请求用同一 context 做首个错误传播与取消的例子。

Go 1.26.11、x/sync v0.25.0 实际回环 HTTP。西仓 503 后，组合结果为空，东仓处理器观察到请求 context 取消。两仓正常时返回 4900、5200 分。独立 test -count=3、go vet 和 test -race 均通过，隔离 Go 工具链、依赖、编译缓存和本机 listener 已清。 [运行教程](../labs/go-errgroup-warehouse-cancel/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d792e6a49e62c29a928adfe275498cd6037766c1)

HikariCP 归还连接时回滚未提交发货记录

已有连接池满载和指标监测，缺少真实 JDBC 归还连接时未提交 SQL 与状态恢复的实测。用 H2 单槽池跟踪同一会话，比较显式提交的结果。

JDK 17、HikariCP 7.1.0 与 H2 2.5.252 同一会话三次借用。未提交 1250 分归还后 0 行，autoCommit 恢复 true；同一单号显式提交 1600 分可见，重复插入返回 23505 原记录保留。提前提交或去掉应有提交的反例均被断言捕获。独立复跑通过，构建目录已清。 [运行教程](../labs/hikaricp-transaction-cleanup/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0ea5e5709f777b2ce8a323601b43525cdde8b126)

Apache Avro decimal 精确传递发货费用

已有 Avro 与 Apicurio 的兼容性验证，缺少 Java 生产及消费侧直接处理精确金额和编码限制的演示。选费用与冲减事件的 decimal 逻辑类型。

JDK 17 和 Apache Avro 1.12.2 真实二进制往返。精度 8、小数 2 时 138.40、-12.30、0.00 保留精确值；49.999 和 1000000.00 在写入抛 AvroTypeException。两次各 2 项通过，临时 Maven 依赖和构建产物已清。 [运行教程](../labs/avro-shipment-fee-decimal/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/05522fd90152db277fd635b84f7061b505f77d08)

Psycopg Pipeline 的批次回滚与同步恢复

已有 PostgreSQL 事务通知、复制与访问规则，缺少 Python 客户端 Pipeline 的提交分组及错误恢复实测。选发货写入，核对失败组和后续组的可见数据。

实际 PostgreSQL 19.0 ARM64、Psycopg 3.3.9、libpq 18.6。第二组错误 23505，103 回滚、104 跳过，Sync 后同一 Pipeline 可提交 105。独立 SQL 连接只看到 101、102、105。三次及独立复跑通过，清理本轮 PostgreSQL 镜像、容器、临时数据和 venv。 [运行教程](../labs/psycopg-pipeline-shipment-batches/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bb098706673c6d5b5a9aa01614532c98881a78a7)

Netty ByteBuf 异步交接与引用计数

Netty 已覆盖分帧和读空闲，引用计数表项待补。选择发货终端帧交给异步业务线程的场景，核对入站自动释放及 worker 或拒绝分支分别归还引用。

JDK 17 与 Netty 4.2.21.Final 实测池化 ByteBuf 和真实单线程 worker。入站处理器返回时引用数为 1，读取 PCK-101 并完成后为 0。关闭池后提交立即被拒，引用数也为 0。两次各 2 项通过，启用 paranoid 检查，工作线程、构建目录和独占 Maven 依赖均清。 [运行教程](../labs/netty-retained-frame-worker/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/67e358b5fde1b55043babdb1529f1fd468063e51)

Elasticsearch 新旧商品索引的读写别名切换

已有 Elasticsearch 批量失败补写，索引换 Mapping 后保持同一读写地址的操作还没有真实 ES 实验。选通过别名完成复制、切换及历史核对。

校验官方 SHA-512 的 Elasticsearch 9.5.7 macOS ARM64 发行包，实际启动回环 ES。复制 SKU-101 后一次 _aliases 把 products-live 切到唯一 v2，title.raw 精确搜索命中。之后仍按别名改库存到 9，旧 v1 直接查询仍为 5。独立复跑成功，归档、内置 JDK、测试数据目录及进程已清。 [运行教程](../labs/elasticsearch-index-alias/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/de8fbf38fc786d59571527ccfd38adb94efba252)

gRPC Reflection + grpcurl 检查本地发货查询

已有 gRPC 健康检查、截止时间、恢复和流控，仍缺少依据服务反射在无本地 proto 时完成开发环境接口检查的示例。

JDK 17、gRPC Java 1.86.0、Protobuf 4.33.0 和校验过的 grpcurl 1.9.4。实际回环 HTTP/2 服务从空目录支持 list、describe 并读出 SHP-42 READY；关闭反射时 grpcurl list 失败，已有类型的 Java 客户端仍读到 READY。独立两项通过，停止监听并清理生成代码、原生二进制、归档和 Maven 依赖。 [运行教程](../labs/grpc-shipment-reflection/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/45281afca82aa5454329cdbc1a220f5797f0e648)

Drizzle ORM 与 SQLite 库存预留和审计

已有 Java DAO 事务与 SQLite 查询教程，缺少 Node.js 的 TypeScript schema、原子库存扣减与审计共同提交的应用。

Node.js 22.16.0、Drizzle 0.45.4、better-sqlite3 13.2.0 与 SQLite 3.54.1。实际预留 3 件使 10→7 并新增一条审计；同审计 ID 失败先回滚扣减，库存不足也维持 7 和一条审计。独立锁定依赖安装、类型检查和复跑通过，原生 Node 驱动、依赖、缓存和临时库均已清。 [运行教程](../labs/drizzle-sqlite-inventory-audit/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/09e6bbd2ccf68177da24e78c2a0bd7289ed2f162)

SQLAlchemy 版本列保护过期库存对象

已有 Java 与 Node.js 事务及库存条件写入，没有为 Python ORM 的版本检测和失败后重新读取设计实测。选真实文件 SQLite 中两个会话保留相同库存对象的场景。

Python 3.13.7、SQLAlchemy 2.1.9 与文件 SQLite。两会话读 10 件版本 1，东仓扣 3 后为 7/2，西仓凭旧对象写入被 StaleDataError 拒绝，独立读仍为 7/2。失败会话回滚重读再扣 4 后为 3/3。独立测试与依赖核对通过，临时数据库和 venv 已清。 [运行教程](../labs/sqlalchemy-stock-version/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5059359ee8be4b9e950c735a046837facc8ead16)

Spring Boot Actuator 把仓库接口加入 readiness

仓库已有基本 liveness/readiness、Maven 依赖和优雅停机实验，补上必需 HTTP 仓库依赖主动失败时的实际健康组与流量恢复。

Spring Boot 4.2.0、Tomcat 11.0.27、JDK 17 对两个真实回环 HTTP 服务实测。仓库 200→503→200，readiness 200→503→200，liveness 全程 200、访问仓库 0 次，内建 readinessState 在仓库异常时仍 UP。关键信息配置反例均失败，独立复跑通过，构建产物已清。 [运行教程](../labs/actuator-warehouse-readiness/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cd87a056c8ff32b61c01991114467b95fad35623)

Tantivy Python 商品标题权重与匹配高亮

已有 Elasticsearch、Meilisearch 和 Lucene，补上 Python 进程内索引按字段权重调整同一关键词排序、并生成匹配片段的例子。

Python 3.13.7、Tantivy 0.27.0 本地实际索引。搜索 steel 时标题与描述权重 6:1 先排 bottle-01，改为 1:6 先排 carrier-02；不匹配文档排除，描述给出 <b>Steel</b> shell for cold storage。独立复跑通过，校验过的 wheel、私有安装和临时索引已清。 [运行教程](../labs/tantivy-product-relevance/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e1ab5dc0c690eed36d82b87d6467eebf04c0ad7c)

Conftest 校验 Service 与 Deployment 的选择器关系

已有 Kustomize/kubeconform 检查字段结构和独立 OPA 网关权限。补上发布前用 Conftest 同时读取两类 YAML 资源，验证 Service 的标签范围有目标。

校验官方原生 Conftest 0.71.1、OPA 1.21.1 的归档后在 macOS arm64 实跑。正确标签和命名空间返回 0，标签错误或命名空间不同时返回 1 并定位对应 Service。多文件合并和多文档 YAML 均验证，独立复跑通过，临时清单、归档和可执行文件已清。 [运行教程](../labs/conftest-service-deployment-selector/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/771dae80b82fcc32aff6047e156935ce0773fc88)

OpenTelemetry Span Links 关联发货批次与多个生产链路

已有 HTTP 链路传递、尾采样和增量指标实验，缺少一批消息由多个独立 trace 产生时的关联方式。用 Java SDK、W3C traceparent 和内存导出验证。

JDK 17 和 OpenTelemetry Java 1.68.0 实跑。三条发货消息中两条携带 traceparent，消费 Span 是新 root、批次大小为 3，没有父级，实际导出的两个 Link 各对应原始 Trace/Span ID 与运单号。无 traceparent 的消息计入批次。最终干净复跑通过，构建与隔离依赖已清。 [运行教程](../labs/otel-shipment-batch-span-links/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8621ae762b46b36a4d8caf502a2b4881a715773b)

MCP Java SDK + Tomcat 提供只读库存工具

已有 gRPC 和 HTTP 服务调用实验，缺少内部助手发现并调用具有参数和返回结构的只读工具示例。用 Java SDK 和 Tomcat 通过 HTTP 完成联调。

JDK 17、MCP Java SDK 2.2.0 和 Tomcat 11.0.29 实跑。回环 HTTP 发现 get_warehouse_stock 并核对 SKU 参数，BIKE-42 返回 17，新客户端查 EMPTY-18 得到 0，未知 SKU 与数字参数均返回工具错误。在独立检出复跑通过并清理构建目录。 [运行教程](../labs/mcp-java-warehouse-stock/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a06a8ae4da942cf2312f910bb91c3d00285c2cec)

Zstandard + Go 压缩与校验仓库 CSV

已有 CSV 读取和 SFTP 交付流程，缺少大批发货记录在发出和接收时边处理边核对的例子。用 Go Zstandard 流、encoding/csv 和 SHA-256 验证。

Go 1.26.11 和 klauspost/compress v1.20.5 实跑。512 条合成记录从 31,792 压至 579 字节，带换行备注仍是同一记录，解压后 SHA-256 与原稿一致。帧尾截断、错误摘要和错误记录数均拒绝。独立检出复跑与 go vet 通过，隔离工具链及缓存已清。 [运行教程](../labs/zstd-warehouse-csv-export/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/defe0398eb89631887f204b79a491309f4343e71)

Armeria 同端口承载 HTTP 和 gRPC 运单查询

已有 gRPC 独立服务、健康与反射示例，缺少保留 HTTP 运维入口时在同一个 Java 服务和端口部署 gRPC 的验证。用 Armeria、Protobuf 和两种真实本机客户端。

JDK 17 和 Armeria 1.43.1 实跑。一个回环监听上，HTTP/1.1 GET /ops/status 返回 200 与 ok，gRPC HTTP/2 查 shipment-101 返回 packed，未知运单返回 NOT_FOUND。独立检出复跑一项网络测试通过，构建和隔离缓存已清。 [运行教程](../labs/armeria-http-grpc-shipment/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1187d3ad1f4b579485c5f2feba25dd1ef80711e7)

Hypothesis + unittest 验证发货库存状态

已有单步订单与库存示例，缺少预占、取消、发货和重复请求交错时自动生成操作序列的测试。用 Hypothesis 状态机和独立订单模型逐步核对。

Python 3.13.7 和 Hypothesis 6.170.27 实跑，两项测试通过。状态机最多每个样例 25 步，核对可用、预占、已发和总量。故意把取消回补改成两倍后，缩短到初始库存 1、预占 1、取消，观察实际可用 2、应为 1。未修改版本复跑通过，临时环境已清。 [运行教程](../labs/hypothesis-stock-state-machine/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/25f920688b252d75fd563900d6e13f39f3ee45ef)

Go net/http 按文件版本续传仓库报表

已有 S3 分段上传与 HTTP ETag 缓存示例，缺少下载一半遇到连接中断或报表重算的处理。用 Go ServeContent、Range 和 If-Range 验证。

Go 1.24.2 本地 HTTP 服务实跑。保存 29 字节后同版返回 206，下载 26 字节后与原文件逐字节相同。旧 ETag 对新版返回 200 与完整 71 字节，偏移超限返回 416，错误 206 起点被客户端拒绝。独立检出复跑和 go vet 通过，测试临时文件已清。 [运行教程](../labs/go-http-range-report-download/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f916b7c9235326037e6d4cf74dbaa40f25fc3139)

Failsafe 区分承运商询价的总超时和单次超时

已有重试配合熔断及隔离实验，缺少策略顺序如何决定总调用超时与单次尝试超时的对照。用 Failsafe 和可中断的只读询价夹具实测。

JDK 17 和 Failsafe 3.3.2 实跑两项。400 毫秒 Timeout 在外层时中断一次只尝试一次后失败；Timeout 在内层时同样中断一次，等待 700 毫秒后第二次返回 860 分。独立检出两项测试通过，构建和隔离依赖已清。 [运行教程](../labs/failsafe-carrier-time-budget/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dfcee040ceca0776467c211bc5b5ac3dad3f2214)

Eclipse Jetty + Jakarta Servlet 接收发货文件

现有 CSV 和文件类型教程处理附件内容，缺少 Servlet 接收入参、单文件限制和失败后正常上传。通过嵌入 Jetty 与 Java HTTP 客户端实测。

JDK 17、Jetty 12.1.15 与 Servlet 6.1 实跑。64 字节 east 文件返回 200，65 字节在容器解析时返回 400 且无新增业务记录，新连接上传 west 的 64 字节文件返回 200，两个接收摘要一致，临时目录为空。独立检出测试通过并清理构建目录。 [运行教程](../labs/jetty-shipment-multipart/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0dd7ca2228caadf36804e68b4a883869b0c863ee)

JSONata + Node.js 统一承运商状态回调

已有 JSON Schema 校验和数据传输，缺少多个供应商以不同字段、状态码与时间表达同一发货事件时的映射。用 JSONata 与 Node.js 测试执行。

Node.js 22.16.0 和 JSONata 2.3.0 实跑四项。两个合成来源的揽收与签收各自归一成相同状态、运单与 UTC 时间，未知来源或状态及无效运单号或时间均拒绝。按锁文件在干净目录复跑通过，临时依赖已清。 [运行教程](../labs/jsonata-carrier-webhook/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0357e6369cbadeeedd3bcc880ce4d1c7c6de080c)

goleak 检测 Go 库存 Worker 退出残留

已有 errgroup 请求取消示例，缺少单独的 Worker 收尾检查和 goroutine 栈定位。用 Go Context 和 goleak 验证调用方是否等待退出。

Go 1.24.2 与 goleak v1.3.0 实跑。接收仓库库存 17 件后，未取消时找到阻塞中的 RunStockWorker 栈，取消并等待 done 后无新增 goroutine。独立检出 -race 复跑和 go vet 均通过，隔离缓存已清。 [运行教程](../labs/goleak-stock-worker-shutdown/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e63f6f4e93b4caf447ceea463c9dd07468de7792)

Hibernate Envers + H2 查询库存的已提交历史

已有 ORM 实体关联和库侧更新教程，缺少用同一个业务事务管理库存历史，以及回滚后怎样查询的例子。用 Envers、Hibernate ORM 和 H2 验证。

JDK 17、Hibernate ORM 与 Envers 7.4.17.Final、H2 2.5.252 实跑。两次提交的快照分别为 5 和 9；第三笔刷新到库时本事务读到 13，回滚后新会话仍读 9，AuditReader 仅找到前两笔。独立检出通过，构建与隔离缓存已清。 [运行教程](../labs/envers-stock-history/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/acd2723dae1ed0d4430bf3aad06d953f8146bf78)

Apache Commons Configuration 按仓区覆盖发货参数

已有远程监听、Go 文件重载及 Python 部署配置示例，缺少 Java 两层配置组合和跨层变量展开。用真实 properties 文件验证不同仓区和非法覆盖。

JDK 17 和 Apache Commons Configuration 2.15.1 实跑两项。西仓批量 80、默认超时 12 秒、报表路径 /warehouse/reports/west；东仓沿用 50 和默认路径；非法西仓批量 eighty 触发明确配置项的 ConversionException。独立检出复跑通过，构建与缓存已清。 [运行教程](../labs/commons-configuration-warehouse-overrides/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3640f7c932f686272d8393ff8ab5796f78380248)

dbt Core + DuckDB 按修订号增量更新发货费用

已有 DuckDB 文件查询、方言迁移和表格式的合并例子，缺少把增量运费 SQL 模型与数据测试交给 dbt 运行的示例。使用实际 dbt build 和文件数据库验证。

Python 3.13.7、dbt Core 1.12.8、dbt-duckdb 1.11.1 与 DuckDB 2.0.1 实跑四批，各一模型和两项数据测试通过。最高修订覆盖旧值，晚到的旧修订被忽略，同批重放仍是 4 张运单、4350 分。去掉修订判断后观察到 1500 分被迟到的 1300 分覆盖。干净复跑通过，数据库与环境已清。 [运行教程](../labs/dbt-duckdb-shipment-revisions/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ae2828f57c9c6e52684aa56323fc51f82061c6a)

NATS NKeys + Go 验证库存 Worker 身份

已有请求应答、持久化和键值示例，缺少 Worker 连接时如何使用 NKey 的实测。用嵌入式 Broker、Go 客户端和临时密钥。

Go 1.26.11、NATS Server 2.15.3、Go 客户端 1.56.0 和 NKeys 0.4.17 实跑。已登记密钥签署一次质询，收到可用量 17 的消息；无凭据和签名密钥不匹配均被拒绝。独立检出和 go vet 通过，密钥只在内存中使用，隔离工具链与缓存已清。 [运行教程](../labs/nats-nkey-stock-auth/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/919728c52724c3cd2b01e594eaeeb620825d79b2)

ICU4J 中文仓库名称按拼音稳定分页

已有 Java 参数、对象映射及应用结构，缺少业务后台用中文语言规则排序并稳定分页的示例。用 ICU4J 和 ID 次排序键验证同名仓库。

JDK 17 和 ICU4J 79.1 实跑。六条合成记录每页两条，安庆和第一个北京在第 1 页，第二个北京和广州在第 2 页，杭州和上海在第 3 页；把输入反转后结果仍一致。独立检出复跑通过，构建与隔离缓存已清。 [运行教程](../labs/icu4j-warehouse-pinyin/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6370c87fa701db45099c6f185042644ba2fee06d)

Retrofit + OkHttp 流式下载发货 CSV

已有 ETag 和 Range 示例，缺少 Java 声明式接口在同一次请求内边接收边写出的实验。用 Retrofit Streaming、OkHttp 和可控制尾部发送的本机服务器。

JDK 17、Retrofit 3.0.0 和 OkHttp 4.12.0 实跑两项。尾行未发时流式客户端已写出 32 字节，完成后 47 字节及 SHA-256 与原文相同；默认方法在尾行闸门未打开的 250 毫秒内未返回。独立检出通过，下载与构建已清。 [运行教程](../labs/retrofit-shipment-streaming/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/92afc2cbc96058f0776c2ac175c51159293cf855)

uv + HTTPX 区分库存 Worker 的开发与运行依赖

Java 有构建依赖校验，多个 Python 教程只安装各自的 requirements，缺少部署和测试如何共享锁文件并按需同步。用 uv、HTTPX 和 pytest 验证隔离。

Python 3.13.7 和 uv 0.13.12 实跑。开发组一项 pytest 通过，运行环境可加载 HTTPX 0.29.0 且无 pytest；只改依赖下界后 uv lock --check 报过期，锁文件字节一致。用缓存离线复跑通过，临时环境、CLI 和隔离缓存已清。 [运行教程](../labs/uv-warehouse-dependency-groups/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/920b00c5520cce9e0a8552540853381a88c127ef)

gocron 忙时跳过重叠的库存快照

已有 Java Quartz 并发和 Python APScheduler 补跑示例，缺少 Go 单进程按固定周期刷新当前库存且忙时跳过的实测。用 gocron 和调度状态验证。

Go 1.24.2 和 gocron v2.23.2 实跑。首轮处理期间，后两次触发上报 singleton_rescheduled，任务只进入一次；完成后后续周期正常运行，两次快照合计各 17 件。独立检出带 -race 连续复跑三次和 go vet 通过。 [运行教程](../labs/gocron-inventory-snapshot-singleton/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d0fae75dcbde5a8823eb0e12473b4bb804c08bf)

Go x/time/rate 预约并归还承运商询价额度

已有服务限流和调用超时示例，缺少本地令牌桶中已预约请求取消后如何释放额度的验证。用 Go x/time/rate 及固定时刻对照保留预约。

Go 1.24.2 和 x/time v0.14.0 实跑两项。超期预约取消后下一笔等 1 秒，保留对照要等 2 秒；已接受预约在 250 毫秒后取消时，下一笔等待 750 毫秒。独立检出测试和 go vet 通过，隔离缓存已清。 [运行教程](../labs/go-rate-carrier-reservations/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8885df57cf5ad3c6f1fb8b610d2be41fd8a63891)

OpenTofu 用 moved 重命名仓库对账资源

已有部署清单和发布校验，缺少基础设施重构时配置地址变动与资源状态的关系。用本地内置资源对照计划，再验证无新增删除的迁移。

OpenTofu 1.13.11 实跑。单改地址的计划含一次删除和一次创建，仅查看该计划。补充 moved 后变为 no-op 并记录旧地址，应用后新地址保留原 ID 和输入。官方 ARM64 包核对 SHA-256，干净复跑通过，CLI、归档和临时状态已清。 [运行教程](../labs/opentofu-warehouse-resource-move/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3dd5d2d9610fd3e51507edd3e125a538f3d4964f)

JavaMoney 与 Moneta 按单据汇总发货费用

已有发货费用的消息精度和 Go 订单优惠分摊，缺少 Java 单据的币种、结算规则和汇总舍入顺序。用 Moneta 验证同币种和混币。

JDK 17、JavaMoney 1.1 和 Moneta 1.4.5 实跑三项。USD 2.325 与 1.325 整单得 3.65、逐行得 3.66，JPY 两笔 100.25 整单 HALF_UP 得 201，混加 USD 与 JPY 抛币种不匹配。独立检出复跑通过，构建与缓存已清。 [运行教程](../labs/javamoney-shipment-invoice-rounding/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ff10124b1e86ca9159f96fc45897ac9d9c0f516)

Badger 持久化承运商报价和原有效期限

已有 Go 本地扫描和磁盘写入批次示例，缺少重启后仍保留逐条到期时间的报价缓存。用 Badger 真实磁盘库、短长报价与无 TTL 配置验证。

Go 1.24.2、Badger v4.9.6 实跑。标准报价 1299 分重新打开后仍可读且绝对到期时间一致，过期返回 ErrKeyNotFound；快递报价 2499 分和长期币种 CNY 仍可读。独立检出复跑与 go vet 通过，数据库临时目录和缓存已清。 [运行教程](../labs/badger-carrier-quote-ttl/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dd1771fede061e388844c92d37582a46852ae093)

Go Task 编排仓库出入库报表的共享依赖

已有发布清单与构建校验，缺少并行报表作业如何共用一次校验并等待汇总出齐的例子。用真实 Task CLI、Taskfile 和两份合成流水验证。

Task 3.55.0 与 Python 3.13.7 实跑。有效流水只校验一次，入库 10、出库 4 并生成清单；非法方向使两份汇总和清单均未生成。取消 run: once 的对照实际校验两次。独立检出复跑通过，校验过 SHA-256 的 CLI 和临时产物已清。 [运行教程](../labs/taskfile-warehouse-reports/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/647b3203f6b8742b4c1143c76c801e7014156e11)

cron-utils 预览仓库定时任务和夏令时时刻

已有 Quartz 实际调度和停业日，缺少运营后台保存前预览多个方言及地方时区执行时间。用 cron-utils、Java 时区规则和固定日期验证。

JDK 17 与 cron-utils 9.2.1 实跑三项。纽约当地 09:00 不变，转为 UTC 在 3 月 7 至 9 日依次为 14:00、13:00、13:00，前两次相隔 23 小时。错方言及未知时区均拒绝。独立检出复跑通过，构建和隔离缓存已清。 [运行教程](../labs/cron-utils-warehouse-schedule-preview/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/13f5b1c3f4e92e1fccc34d3251b39254e7ae2156)

Redpanda Connect 发货事件校验和隔离

已有 JSONata 独立映射和多种消息管道，缺少实际数据流边解析边把坏消息发往独立输出的例子。用 Redpanda Connect、Bloblang、catch 与 switch 验证。

Redpanda Connect 4.120.0 与 Python 3.13.7 实跑六条。两条正常事件归一并写入有效文件，未知状态、坏 JSON、缺失或数组运单号四条分别带原文与原因进入隔离文件。配置 lint 和干净复跑通过，官方包核对 SHA-256，CLI 与输出已清。 [运行教程](../labs/redpanda-connect-shipment-quarantine/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1669faa8b63a72dd8a6e7f3483dd20b8314caa84)

Prometheus Go Client 同时导出报价延迟直方图

已有 Micrometer 耗时桶、Prometheus 告警和 Pushgateway，缺少同一 Go 指标在 HTTP 文本及原生稀疏桶两种格式下的验证。用真正的客户端 Registry 和回环抓取。

Go 1.26.11、client_golang v1.25.0 实跑。HTTP 文本五个经典桶计数为 0、2、3、4、4；Protobuf 原生 schema 3、四个正向稀疏桶。两种格式均为四次观测合计 0.28 秒。独立检出复跑与 go vet 通过，隔离工具链和缓存已清。 [运行教程](../labs/prometheus-go-native-quote-histogram/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/94cf168a199e083600d2c2e0c23579ea065b79a1)

确定性 CBOR 为库存快照生成可复现的摘要

已有 Avro、Protobuf 和文件摘要示例，缺少 CBOR 消息因字段顺序产生不同字节时如何核对同一业务快照。用 fxamacker/cbor 和 SHA-256 验证。

Go 1.24.2 与 fxamacker/cbor v2.10.0 实跑两项。两种字段顺序重编码字节和 SHA-256 一致，库存或修订号改变时指纹不同；重复、未知、缺失字段及截断均拒绝。独立检出复跑与 go vet 通过，隔离缓存已清。 [运行教程](../labs/cbor-stock-fingerprint/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/193b76a22d87f2d1e9bfae25e7fb7f6eb2062769)

Picocli 验证发货对账命令的仓区范围

已有 Taskfile 流水线和后台任务，缺少 Java 运维命令在生成执行计划前校验日期与互斥范围的例子。用 Picocli 参数组和退出码验证。

JDK 17 与 Picocli 4.7.7 实跑五项。单仓和全仓成功输出各自计划，缺少范围、重叠范围和非法日期退出码均为 2、无计划输出，帮助返回 0。独立检出复跑通过，构建、CLI 进程和隔离缓存已清。 [运行教程](../labs/picocli-shipment-reconciliation-scope/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/67f7159f416396e6d780a4e5efee608c83952f2e)

Telegraf + StatsD 按仓区采集发货计数

已有 Prometheus 直接抓取和日志管道，缺少仓库 Worker 已发 StatsD 指标时如何按标签采集的例子。用 Telegraf、UDP 和 Influx 行协议验证。

Telegraf 1.40.4 与 Python 3.13.7 回环联调。第一批输出东仓 3、西仓 1，下一批东仓加 2 后文件输出东仓 5、西仓仍为 1。干净目录连续复跑三次通过，实际 CLI、官方归档与临时指标已清。 [运行教程](../labs/telegraf-statsd-warehouse-counts/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1dfee6cc86eeb2ecefefcb803c1d5c547c9f7fcb)

Polars 多对一关联校验防止运费重复

已有 Polars 时间区间与懒执行，缺少财务对账关联档案时防止重复记录放大金额的对照。用 Polars 复合键、左连接和基数校验验证。

Python 3.13.7 和 Polars 2.2.0 实跑两项。合法档案保留四行合计 4509 分，缺档案的 700 分仍入对账；重复档案在无约束时变六行 7808 分，开启 m:1 后明确拒绝。独立检出复跑通过，隔离环境已清。 [运行教程](../labs/polars-shipment-join-cardinality/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/661109830481dac84a8d18622c5cef8a6b6d9a29)

Wasmtime 为仓库报价规则设置请求执行预算

已有宿主语言表达式，缺少把报价逻辑编译一次并在 WebAssembly 宿主中为每次请求单独限制执行量的例子。用 Wasmtime Python 与合成规则验证。

Python 3.13.7 与 Wasmtime 51.0.0 实跑。500 fuel 的 3 件报价 605 分，1000 件触发 OUT_OF_FUEL，下一次独立 Store 仍得 605 分；增加到 100000 fuel 时 1000 件得 35500 分。独立检出复跑通过，隔离原生运行时已清。 [运行教程](../labs/wasmtime-shipment-rule/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9332a893c502153374891b481a4c3df2c656dc6c)

Guice MapBinder 按发货履约方式选择策略

已有命名客户端和规则组件，缺少独立 Java 模块将不同履约处理贡献给同一个策略表的示例。用真实 Guice 注入器核对自提、承运、未注册键及重复注册。

JDK 17 和 Guice 7.0.0 实跑三项。同一发货单按自提或承运分别到 pickup-desk 和 carrier-handoff，未注册的 LOCKER 被拒绝，两模块占用 PICKUP 触发 CreationException 与 DuplicateMapKey。独立检出复跑通过，构建和隔离缓存已清。 [运行教程](../labs/guice-fulfillment-mapbinder/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c390782179bf5888c5e5bf691c70f4808f84fcf1)

## 2026-12-04 · RxJava Flowable 保留导出任务的最新进度

**选题理由**　对照根 README、组件目录和近期提交。现有 Reactor 教程覆盖并发查询后的输出顺序，WebFlux SSE 覆盖断线按 ID 补发，仓库还没有 RxJava 的订阅需求和快照覆盖实验。MyBatis-Plus 已有批量写入、租户与雪花 ID、乐观锁和仓库行权限教程，本轮选择覆盖较少的 RxJava。

**实测**　macOS 26.5 ARM64、OpenJDK 17.0.16、RxJava 3.1.12。用 `./mvnw -B -ntp -f labs/rxjava-latest-export-progress/pom.xml clean test` 执行 2 项测试。快订阅者收到 0、10、30、70、100，慢订阅者依次收到 0、70、100，并在取得 100 后完成。取消后上游移除订阅。对照副本去掉操作符后，慢订阅者因无请求额度收到 `MissingBackpressureException`。实验验证进程内的 Flowable 与 JUnit 订阅行为。

**回归与清理**　根项目 Maven 测试 11 项通过、3 项因需要 Broker 跳过。运行前 Docker 镜像基线为 `clickhouse/clickhouse-server:22.8`。本轮生成 0 个 JAR、下载 0 个镜像，已清掉本轮构建目录、对照副本和隔离 Maven 目录。 [运行教程](../labs/rxjava-latest-export-progress/README.md) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/44e2161aeb1921368dd46dbd525a590261027447)

## 2026-12-04 · Python zoneinfo + SQLite 发货日报的自然日边界

**选题理由**　对照根 README、组件目录、既有教程和近期提交。已有 Polars 北京时间周费汇总、cron-utils 触发时间预览和多种 SQLite 用法；缺少把多仓自然日换成可绑定到 SQL 的 UTC 秒范围，并对照夏令时下固定 24 小时误差的示例。选独立覆盖较少的 Python zoneinfo，搭配真实的 SQLite 查询。

**实测**　Debian 13 x86_64 云电脑，Python 3.12.16、SQLite 3.53.1、系统 IANA 时区数据 2026c。以 `TZ=UTC`、`TZ=Asia/Tokyo` 分别执行 `python3 -B -m unittest discover -s labs/zoneinfo-shipment-day -v`，各 3 项通过。上海月界查询得到 2 单、200 分；洛杉矶 23 小时日正确为 100 分，固定 24 小时误得 250 分；25 小时日正确为 290 分，固定 24 小时只得 210 分。核对运单 ID、金额、两个重复的当地 01:30 和半开边界。仅验证本机 Python 时区转换和内存 SQLite，不涵盖生产数据库或看板。新增文档入口及教程相对链接已检查。

**清理**　从独立临时检出开始，新增 JAR 0 个、拉取镜像 0 个；本环境没有 Docker 或 Podman，未创建容器。内存 SQLite 连接已关闭，没有数据库文件或 Python 字节码产物；未安装依赖，未改共享缓存或既有镜像。 [运行教程](../labs/zoneinfo-shipment-day/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d70dc9b74e22bb1ebda6dda3eb8b289c3dcb4da8)

## 2026-12-04 · JDK Flight Recorder 记录发货导出的读入与发布阶段

**选题理由**　核对根 README、组件目录和近期提交。已有 JFR 锁竞争诊断，以及 RxJava 和 SSE 进度教程；尚缺少用自定义 JVM 事件区分导出业务阶段、再以实际文件确认结果的示例。选 JFR，不更改已有锁竞争教程和导出逻辑。

**实测**　Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。按教程用 `java labs/jfr-shipment-export-phases/ShipmentExportRecording.java "$work_dir"` 在干净检出复跑 5 次。每次启用录制得到 5 条预期事件，禁用时为 0 条。有效输入发布原样两条运单、合计 200 分；坏输入没有发布文件；发布失败保留目标目录原内容，也不残留临时文件。移除发布阶段的事件提交作为反例，验证器按预期拒绝缺失事件。旧 JFR 锁竞争示例复跑成功。

**验证边界与清理**　独立示例验证真实 JDK 录制文件及 Java NIO 文件行为，不涵盖生产负载。额外的仓库根 Maven verify 因无法解析 Maven Central 域名，未能取得 Spring Boot 父 POM，未开始根项目测试；不将其记为通过。测试录制、CSV、对照与隔离 Maven 依赖目录已删除并复查，无新增 JAR 或镜像；未改共享缓存。 [运行教程](../labs/jfr-shipment-export-phases/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/897313a1c11423a2cef8a8d8de890ceda61a2dfd)

## 2026-12-04 · Node.js Worker Threads 移交发货清单字节

**选题理由**　已有 Go 导出续传、JFR 导出阶段及 RxJava 进度，暂缺跨语言服务将清单交给 Node.js Worker 校验时的字节所有权示例。选 Node.js Worker Threads，分开验证复制和移交。

**实测**　Debian 13 x86_64 云电脑、Node.js 24.22.3。运行 `node --test labs/node-worker-shipment-bytes/report.test.mjs`，复跑 5 次，每次 3 项通过，随后独立执行同一命令再次通过。移交时发送端主视图和别名长度归零，Worker 收到 42 字节、核对两条运单及 200 分；克隆后修改原缓冲区不影响 Worker 的 SHA-256；重复运单返回失败且无金额。不包含压测或真实生产文件。

**清理**　每项测试均终止本轮 Worker；测试只使用内存数据，无构建产物、JAR、容器、镜像或依赖安装；未动共享缓存。 [运行教程](../labs/node-worker-shipment-bytes/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a0bcad59e40c7e77331de151896f89f866952847)

## 2026-12-04 · Java JAXP + XSD 承运商清单校验

**选题理由**　已有 JSON Schema 的订单场景，缺少传统承运商 XML 的命名空间、重复业务键和整数金额校验例子。用 JDK 自带 JAXP，无需新下载依赖。

**实测**　Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。干净检出运行 `java labs/jaxp-carrier-manifest-schema/ManifestValidation.java labs/jaxp-carrier-manifest-schema/manifest-v1.xsd` 5 次。有效输入和失败后的有效重试各得两条运单、200 分；重复、空 ID、缺运费、负金额、小数金额及错误命名空间分别被拒绝。去掉唯一约束的对照错误接受重复 ID，被验证器报出。只实测单份 XML、XSD、DOM 明细，不连接生产或承运商。

**清理**　独立对照目录已删除并复查。源文件模式未在仓库生成 class 或 JAR，未创建容器、下载镜像或安装依赖。 [运行教程](../labs/jaxp-carrier-manifest-schema/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e4379557a73e6acfd1fe50293db9de2a4ca8f526)

## 2026-12-04 · Python heapq.merge 合并多仓发货清单

**选题理由**　已有 CSV 导入、运费对账连接和 MySQL 单仓排序实验，缺少把各仓已排序的流安全地合为一份的示例。选择 Python heapq，并用真实 CSV 和临时文件核对结果。

**实测**　Debian 13 x86_64 云电脑、Python 3.12.16；`python3 -B -m unittest discover -s labs/python-heapq-shipment-export -v` 连跑 5 次并在干净检出复跑。三项均通过：同秒按 ID 排序，4 行合计 320 分；逆序输入保留已有报表；相同完整键拒绝并未发布。未做生产吞吐或跨时间业务 ID 去重。

**清理**　测试 CSV 和对照检出已删；无 JAR、容器、镜像或新增依赖。 [运行教程](../labs/python-heapq-shipment-export/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/45e45c58048fcc6441a9df1c339b5fa2b1faa048)

## 2026-12-04 · Node.js AsyncLocalStorage 隔离承运商回调日志

**选题理由**　Java 已有 MDC 线程池上下文，Node.js 尚缺少 HTTP 回调跨 await 保持请求号的对照。用两条真实回环请求验证日志归属而不仅看状态码。

**实测**　Debian 13 x86_64 云电脑、Node.js 24.22.3。干净检出运行 `node --test labs/node-async-context-carrier/carrier-context.test.mjs` 五次，每次两项通过。东仓先等待，西仓先回 503，东仓后回 200。共享变量错误地把东仓成功日志标成西仓；AsyncLocalStorage 两边标识正确，请求外无上下文。未验证 Worker 或跨进程传播。

**清理**　临时检出已删除，测试服务器与连接已关闭；无 JAR、容器、镜像或新增依赖。 [运行教程](../labs/node-async-context-carrier/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/be7cec0652be711feb7127a89564af38babcbf70)

## 2026-12-04 · SQLite Online Backup 备份 WAL 发货库

**选题理由**　已有 SQLite WAL 读快照及 Litestream 恢复，缺少不引入服务、直接用 Online Backup API 核对单机逻辑副本的例子。

**实测**　Debian 13 x86_64 云电脑、Python 3.12.16、SQLite 3.53.1。运行 `python3 -B -m unittest discover -s labs/sqlite-online-shipment-backup -v`，重复 3 次及干净检出复跑均通过。主文件复制可打开但只有 120 分；带 WAL 的在线备份得到已提交 200 分，排除尚未提交的 160 分；提交后新备份为 360 分，旧副本不变。另核对目标存在拒绝覆盖、失败目标清理。

**清理**　临时 SQLite 主文件、WAL、备份及对照检出由测试清理并核对；无新增 JAR、容器、镜像或第三方依赖。 [运行教程](../labs/sqlite-online-shipment-backup/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cd895d5576d932c09d9838753a356e887b1deb5a)

## 2026-12-04 · JDK HmacSHA256 校验发货回调原文

**选题理由**　已有回调入库与 OAuth 方法鉴权，缺少 Java 回调入口对原始字节做共享密钥验签、再交给业务的最小示例。使用公开测试向量和隔离的假回调，不用真实密钥。

**实测**　Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。运行 `java labs/jdk-mac-shipment-callback/ShipmentCallbackMac.java` 3 次并在干净检出复跑。RFC 向量通过；原文通过，去空格、密钥错误和签名格式非法被拒；时钟差 ±300 秒通过而 ±301 秒拒绝。同一份回调可在时间窗内再次验签通过，另需业务幂等。未接生产回调、密钥管理或数据库。

**清理**　对照检出已删除，未生成 JAR 或镜像，未安装额外依赖。 [运行教程](../labs/jdk-mac-shipment-callback/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e5a023bbeecd6318b37ea5cb317257bd365247fd)

## 2026-12-04 · JDK 定时线程池替换订单检查

**选题理由**　已有 Quartz、cron 预览与 RocketMQ 的持久调度，缺少不依赖外部组件的单进程定时队列取消和正在执行时的边界验证。

**实测**　Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。以 `java labs/jdk-scheduler-replace-timeout/ReplaceTimeoutCheck.java` 复跑 5 次，干净检出再通过。替换 100 次后，默认队列有 101 个条目，打开取消移除后仅剩 1 个；已启动回调在取消后完成但不关闭已付款订单，未付款对照关闭一次。实测 JVM 和模拟状态，不包含数据库或重启恢复。

**清理**　线程池通过终止检查，独立检出已清；无 JAR、容器、镜像或依赖安装。 [运行教程](../labs/jdk-scheduler-replace-timeout/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5f6df168d1ae48654b212825d2183b225dcc19d7)

## 2026-12-04 · Python subprocess 限时发货导出

**选题理由**　已有 Taskfile 编排和 HTTP 超时验证，缺少本机导出命令带助手进程时的安全终止与文件交付。通过真实 Linux 进程组核对，而不只检查退出文字。

**实测**　Debian 13 x86_64 云电脑、CPython 3.12.16。以 `python3 -B -m unittest discover -s labs/python-subprocess-export-timeout -v` 运行 3 次，干净检出复跑通过。成功输出 120 分报表，退出码 3 不发布；超时助手收到 TERM，原报表不变，临时输出删除。未验证 KILL 升级、外部进程脱组或 Windows。

**清理**　测试进程回收，临时输出和对照目录已清；无 JAR、容器、镜像或新增依赖。 [运行教程](../labs/python-subprocess-export-timeout/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c4662e106f026fea3d4dcb53c469a85b72314aba)

## 2026-12-04 · AnyIO 线程配额与同步导出取消

**选题理由**　已有异步进度和本机命令超时，但缺少 Python 异步服务取消等待后，实际同步工作仍占资源的具体对照。采用已经可用的真实 AnyIO。

**实测**　Debian 13 x86_64 云电脑、CPython 3.12.16、AnyIO 4.14.2 的 asyncio 后端。 `python3 -B labs/anyio-export-thread-limit/verify.py` 重复 5 次及干净检出复跑。容量设为 1，默认取消策略实际线程峰值 1，提前放弃等待的分支峰值 2；两个模式下释放线程后都得到两份内容符合各自任务预期、各 200 分的独立文件。未测试 Trio 或生产部署。

**清理**　工作线程退出、测试文件及独立目录已清；没有新装依赖、生成 JAR 或拉镜像。 [运行教程](../labs/anyio-export-thread-limit/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/79b10b4da1f61293016e2ec6f267cf9fe4496159)

## 2026-12-04 · Java NIO 报表首次发布不覆盖

**选题理由**　已有导出阶段观测和单作业临时文件发布，缺少两个重试 Worker 竞争同一不可变下载路径的对照。用真实文件和摘要核对是否覆盖。

**实测**　Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1、tmpfs。按教程运行 `java labs/jdk-nio-first-publisher/FirstReportPublisher.java "$work_dir"` 五次并在干净检出复跑。200 和 201 分的等长输出连续原子移动都成功，摘要被替换；两线程竞争硬链接只有一个发布成功，最终摘要始终对应胜出者。未验证断电或远程文件系统。

**清理**　复查两批报告、临时文件和验证检出已清，不含 JAR、容器或镜像。 [运行教程](../labs/jdk-nio-first-publisher/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/63abeccb8688941dc1570830cbaa221b1cc4a82d)

## 2026-12-04 · HTTPX 分段读取与报表下载总预算

**选题理由**　已有 HTTPX 连接复用和 Java 注入整体超时场景，缺少连接保持有响应、但下载总时间仍超标的读超时对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、HTTPX 0.28.1、HTTP Core 1.0.9，真实回环 HTTP。以 `python3 -B labs/httpx-report-network-budget/verify.py` 复跑 3 次及干净检出复检。每 150 ms 分段的流超过 600 ms 仍可完整成功；设置 350 ms 总预算则超时；单段间隔超出 600 ms 得 ReadTimeout。后两种都保留旧文件并清理临时输出。

**清理**　测试服务与连接停止，临时报告与对照检出已清。无新增 JAR、容器、镜像或依赖下载。 [运行教程](../labs/httpx-report-network-budget/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/64203fd2881a3473b785492e69cde77284f635f5)

## 2026-12-04 · Linux flock 协调本机仓库对账

**选题理由**　已有 ShedLock 多副本调度，缺少不引入外部存储、协调同机定时与人工补跑的例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、tmpfs。以 `python3 -B labs/python-flock-warehouse-reconcile/verify.py` 复跑 5 次并从干净检出再验证。锁持有期间另一个进程以 75 退出且不写对账。正常退出、仅测试进程被终止两种路径都释放内核锁，下一进程在原 inode 追加一条 120 分记录。未验证共享卷、多主机或业务幂等。

**清理**　等测试进程退出后删除本轮临时锁、日志和验证检出；无 JAR、容器、镜像和新增依赖。 [运行教程](../labs/python-flock-warehouse-reconcile/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f2d784c90f39ab1c9b0a06585d1c7ac10722e0b0)

## 2026-12-04 · PyYAML 拒绝重复仓库配额

**选题理由**　已有 Helm 结构及 Pydantic 类型校验；若 YAML 解析先覆盖重复键，后续校验看不到原始冲突。用仓库并发额度给出解析阶段的对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、PyYAML 6.0.3。以 `python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v` 复跑 5 次并从干净检出再验证，4 项均通过。普通加载将东仓 2 覆盖为 50；严格加载在第 3 行报错，已生效配置仍是 2；另验证库的布尔转义及别名、合并和布尔额度拒绝。仅针对开发环境配置子集。

**清理**　本轮样例 YAML 和临时检出已清，未安装新依赖或生成 JAR、容器、镜像。 [运行教程](../labs/pyyaml-warehouse-quota/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/253b23c6d2d870557661f56f8ae6e9f8a32ae18a)

## 2026-12-04 · openpyxl 发货 XLSX 的文本运单号

**选题理由**　已有 Apache POI 导出和 CSV 导入，缺少第三方 XLSX 的原始 ID 类型核对，尤其是前导零、相邻长号与带后缀编号。

**实测**　Debian 13 x86_64、CPython 3.12.16、openpyxl 3.1.5。 `python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v` 五次及干净检出复跑，4 项通过。五条文本 ID 及数量准确；格式设为文本的数值长号仍失真，拒绝并定位 A3；补零显示、公式及小数数量也拒绝。实测 openpyxl 生成再读取文件，不是 Excel GUI 或生产库。

**清理**　临时 XLSX、验证目录已清；无新增依赖安装、容器、镜像或 JAR。 [运行教程](../labs/openpyxl-shipment-text-ids/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b0ad8982642590cbae4c889b50bdbc1e69ee83b7)

## 2026-12-04 · scikit-learn 商品类目预览与人工复核

**选题理由**　已有数据库向量查询，但缺少中文商品标题无模型 API 的可复现检索基线，以及高分仍需复核的跨类别歧义。

**实测**　Debian 13 x86_64、CPython 3.12.16、scikit-learn 1.8.0。以 `python3 -B -m unittest discover -s labs/sklearn-catalog-category-review -v` 复跑 3 次，干净检出再通过。球星签名标题得到球星卡候选及准确参考题名；陌生输入分数 0；同名在两个类目均为约 1，送复核而非选定。数据合成、未接真实商城或评估生产准确率。

**清理**　未安装新依赖，临时检出已清，无 JAR、镜像或数据产物残留。 [运行教程](../labs/sklearn-catalog-category-review/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0860a6358d82ded0401122a84b7f9dfbf9f09a1a)

## 2026-12-04 · AtomicLong 原子取走发货增量

**选题理由**　已有单实例指标采集与多实例聚合，缺少一个 JVM 内「读数再清零」为何丢量的确定性对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。以 `java labs/jdk-atomic-warehouse-counts/DrainWarehouseCounter.java` 复跑 5 次及干净检出复检。独立 get/set 只能得到 5/7，原子边界前后分别 7+0 和 5+2。四个生产者累计准确 100000，最终余额为 0。没有验证跨 JVM 或传输落库。

**清理**　测试执行器退出，验证检出已清；无 JAR、容器、镜像或新依赖。 [运行教程](../labs/jdk-atomic-warehouse-counts/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d25a35433a1a01631b4ff9d2f5f737afe4193937)

## 2026-12-04 · jq 发布门禁校验完整实例集合

**选题理由**　已有模板 Schema 检查和探针配置，缺少下游门禁在快照缺失／为空时仍错误通过的 jq 对照。

**实测**　Debian 13 x86_64、jq 1.7。以 `sh labs/jq-warehouse-rollout-gate/verify.sh` 五次运行及干净检出复验。有效双仓乱序放行，空集合会骗过朴素 all() 对照而被严格门禁拒绝；缺仓、旧版、重复、布尔类型错误、空输入、多份输入和 malformed JSON 均阻断。未连真实集群。

**清理**　验证目录已删除，无测试镜像、容器、JAR 或新下载依赖。 [运行教程](../labs/jq-warehouse-rollout-gate/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/58510452cdf1d690f0692e56df83c96a42b025e9)

## 2026-12-04 · pandas 固定注册分母和 LTV 观察窗

**选题理由**　已有快照日期和关联基数示例，但缺少即使关联基数正确，也会因观察窗口或分母不一致而算错商城首日消费的验证。

**实测**　Debian 13 x86_64、CPython 3.12.16、pandas 2.2.3。 `python3 -B -m unittest discover -s labs/pandas-cohort-day-window -v` 三次及干净检出复检。7 人首日 9 分，累计到次日 207 分，LTV0=1.29、LTV1=29.57 分/人；跨上海零点的支付分日，注册前与窗外支付排除，未观测日拒绝出数。合成数据，不代表用户真实队列。

**清理**　验证目录已删除，无新装依赖、镜像、容器或 JAR。 [运行教程](../labs/pandas-cohort-day-window/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a266f98d0da1f7a8657e612685afea598d7fffde)

## 2026-12-04 · SQLite 连接初始化与运单外键

**选题理由**　已有 WAL、在线备份和订单去重，缺少把同一实体的包裹和运单头分别到达时，验证连接初始化和提交边界的例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1。 `python3 -B -m unittest discover -s labs/sqlite-shipment-foreign-keys -v` 五次复跑及干净检出通过。延迟外键允许先插包裹后补头；缺头提交失败且回滚；连接重置后验证外键启用，旧孤立行仍能查出，事务中临时开启不生效。仅测试隔离 SQLite。

**清理**　临时数据库和对照检出已清，无 JAR、容器、镜像或新装依赖。 [运行教程](../labs/sqlite-shipment-foreign-keys/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1c0a9e69c708cc0148d7ddb01ed43ebb8341b320)

## 2026-12-04 · Valkey 排行榜分数边界与并列

**选题理由**　已有 Valkey 缓存失效和 Redis/Valkey 限流，缺少并列时按业务数字 ID 排序及包含末位并列的榜单验证。

**实测**　Debian 13 x86_64、GCC 14.2.0、Python 3.12.16，从官方 Valkey 8.1.12 tag 构建 server/cli；`python3 -B labs/valkey-warehouse-leaderboard-ties/verify.py /path/to/valkey-server /path/to/valkey-cli` 五次及干净检出复检。完全相同的分数下，默认前二为 1、9，业务数字前二为 1、11，末位并列全部保留则为 1、11、10、9；空榜和不足 K 也核对。Unix socket 受环境限制，改用已验证归属的独立回环 TCP 实例，未改系统设置。

**清理**　本轮 Valkey 服务已回收，官方源码构建目录、二进制、日志及对照检出均删除并复查；无 JAR、容器、镜像或共享缓存变更。 [运行教程](../labs/valkey-warehouse-leaderboard-ties/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/68f3f35a94cb8cfda5eea378369bc2fa4f302c36)

## 2026-12-04 · OpenSSL 区分 SNI、域名、信任与过期

**选题理由**　已有 Caddy HTTPS 反代，但缺少同地址两张证书时，排查 SNI 选证、主机名和有效期的独立对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、OpenSSL CLI 3.5.9。以 `python3 -B labs/openssl-sni-hostname-expiry/verify.py` 三次及干净检出复跑。真实回环握手验证目标 SNI 正确时通过；无 SNI 选默认且目标名不匹配；错误信任库拒绝；两天证书的 1 天窗口通过、3 天提示过期。未访问实际网关、域名或续签系统。

**清理**　测试服务、证书、私钥、临时目录和验证检出已清；无 JAR、容器、镜像或第三方依赖。 [运行教程](../labs/openssl-sni-hostname-expiry/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b516fd56df4cb089a2b7ec14ec900680befdda74)

## 2026-12-04 · gzip 固定发货 CSV 归档头

**选题理由**　已有 Zstandard 内容校验和 HTTP 断点续传，缺少同一业务内容只因 gzip 归档头改变而产生不同摘要的对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、zlib 1.3.2；`python3 -B -m unittest discover -s labs/python-reproducible-gzip-export -v` 五次及干净检出复检。改头导致压缩摘要变而 CSV 不变；固定头压缩字节一致；实际运费变化和损坏 CRC 都被发现。只验证固定运行时与压缩参数。

**清理**　所有临时 CSV、gzip 文件与对照目录均清，未下载依赖、JAR 或镜像。 [运行教程](../labs/python-reproducible-gzip-export/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/43c492bcd6cd2019bab86a88dcc52480c9af3573)

## 2026-12-04 · Mosquitto MQTT 5 保留库位状态

**选题理由**　已有 MQTT 持久会话和遗嘱教程，缺少把当前快照交给新订阅者以及快照失效的真实 broker 对照。

**实测**　Debian 13 x86_64、GCC 14.2.0、CPython 3.12.16，官方 Mosquitto v2.0.22 源码构建，Paho v2.1.0 从官方源码导入。以 `python3 -B labs/mosquitto-warehouse-retained-state/verify.py /path/to/mosquitto` 三次及干净检出复检。最新 1 覆盖旧 3；发布空 retained 或2 秒寿命到期，新订阅者仅收到实时探针。实验是单 broker 回环和 MQTT 5，不接生产。

**清理**　已回收各轮测试 broker 和客户端，删除临时配置、下载的两个源码树、二进制、日志和验证目录；无 JAR、容器、镜像或共享缓存更改。 [运行教程](../labs/mosquitto-warehouse-retained-state/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9b58d1d05a9d7f0abe0c31f4bc4733fe9087a14e)

## 2026-12-04 · NumPy 盘点整数分防溢出

**选题理由**　已有小数型金额和舍入用法，缺少数组乘积在汇总前已经回绕的库存价值例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、NumPy 2.3.5；`python3 -B -m unittest discover -s labs/numpy-inventory-cent-overflow -v` 五次及干净检出复跑。后置提升仍得到 −694967196，乘法前提升得到 3600000100 分；合计超过有符号 BIGINT 拒绝，边界值原样返回。未接生产数据。

**清理**　临时检出已清，无 JAR、镜像、容器或新的依赖安装。 [运行教程](../labs/numpy-inventory-cent-overflow/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4adaf425365d13197872aa4ff8d99272515b6914)

## 2026-12-04 · xxHash 跨分块核对发货 CSV

**选题理由**　已有 CBOR 规范化和 gzip 归档校验，缺少为完整字节流持续累计一个快速非加密指纹的例子。

**实测**　Debian 13 x86_64、GCC 14.2.0、官方 xxHash v0.8.3。以 `sh labs/xxhash-shipment-stream/verify.sh /path/to/xxHash-v0.8.3` 三次运行并干净检出复检。1/17/4096 字节分块的指纹相同且与官方 xxhsum -H2 相符；改变一笔运费则不同；块长 0 报错。未测试真实负载、吞吐或安全攻击场景。

**清理**　编译的参考 CLI、本轮上游源码及实验临时输出和检出均清，无 JAR、镜像、容器或共享缓存改动。 [运行教程](../labs/xxhash-shipment-stream/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9dff406663ec8f43c1a438923919e121fe0ab927)

## 2026-12-04 · Python jsonschema 组合仓库发货事件

**选题理由**　仓库已有 NetworkNT 单对象的条件校验，缺少跨发货事件复用基础字段、又不放行未知扩展的例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、jsonschema 4.26.0。运行 `python3 -B labs/jsonschema-warehouse-event-compose/verify.py` 三次并在干净暂存检出复跑，四组测试全过。基础规则的 false 误拒仓库字段，显式 true 又会放行拼写错误；组合到外层后仅合法事件进入回调，字符串运单号 000423 原样保留。没有真实消息队列或业务数据。

**清理**　两个一次性检出已删；无 JAR、镜像、容器或依赖缓存变更。 [运行教程](../labs/jsonschema-warehouse-event-compose/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4ad4d87d7df9dc469a88e6f51daf478c394f378a)

## 2026-12-04 · LMDB 原子切换离线仓库计价表

**选题理由**　已有 SQLite 关系型报表快照、RocksDB 消费位点；补充本地键值库同时切换完整业务版本、不中断已开始的查询。

**实测**　Debian 13 x86_64、GCC 14.2.0、LMDB 0.9.36（官方标签，028f61b）。运行 `sh labs/lmdb-warehouse-price-generation/verify.sh /path/to/lmdb` 三次和干净检出复检。中止的 v2 第一条不可见；成功提交后旧读依旧为 1299/2099，新读及重开后是 1199/1899。单进程直接使用官方 C 库，不验证断电、并发吞吐或网络同步。

**清理**　实验脚本四次均自动清掉二进制、数据文件及锁文件，已删除上游源码和暂存检出，没有 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/lmdb-warehouse-price-generation/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b226567ba1c8d3bf81ddb6e26c898b94ce749866)

## 2026-12-04 · curl 下载失败保留旧发货报表

**选题理由**　已有 ETag 缓存和 Range 续传，但缺少命令行下载时把传输错误、HTTP 状态和内容校验组合成发布门禁的例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、curl 8.14.1。运行 `python3 -B labs/curl-shipment-report-safe-refresh/verify.py` 三次并在干净检出复跑。实收 503/22、截断 200/18、302/0、200 错误 JSON 均保留旧 CSV；只有完整且校验通过的 200 更换文件。采用回环 HTTP 和同目录替换，未验证生产完整性、断电或并发。

**清理**　四轮回环监听正常结束，临时报表与暂存检出已清；无 JAR、镜像、容器或共享缓存改动。 [运行教程](../labs/curl-shipment-report-safe-refresh/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/124ff990913e41e01ebfd6747b89b497b0f98e7b)

## 2026-12-04 · Zstandard 字典压缩独立库存事件

**选题理由**　已收录整份 CSV 流式压缩；库存实时事件要单独传输，补充字典压缩的收益、分发成本和滚动切换约束。

**实测**　Debian 13 x86_64、CPython 3.12.16、官方 zstd CLI 1.5.7。运行 `python3 -B labs/zstd-stock-event-dictionary/verify.py` 三次并在干净检出复跑。48 条独立留出样本普通 zstd 11153 字节；字典帧 1931 字节，含一次下发字典共 6027 字节，逐条还原原文；缺失和错误字典均失败。样本合成，未测生产流量、延迟或消息队列。

**清理**　各轮临时样本、字典和暂存检出已清；无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/zstd-stock-event-dictionary/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/729ffe44b9053acf2770eeb7872aa5559b1bdffb)

## 2026-12-04 · NGINX 商品冷缓存只回源一次

**选题理由**　已有 SSE 缓冲、WebSocket 平滑摘除，缺少批量访客读取同一公开商品的缓存击穿对照。

**实测**　Debian 13 x86_64、GCC 14.2.0、CPython 3.12.16，官方 NGINX 1.28.0 源码构建（481d28c）。用 `python3 -B labs/nginx-product-cache-lock/verify.py --nginx /path/to/nginx` 独立运行三次并干净检出复跑。开关锁的八个请求结果内容一致，源站计数从 8 减到 1；缓存预热后无新增回源。真实本机代理与 HTTP 源站，不验证超时、分布式或个性化响应。首次极简构建的配置缺 rewrite 模块，换用静态健康检查后通过。

**清理**　代理和源站进程均已退出，已删除测试缓存、构建二进制、上游源代码及一次性检出；无 JAR、镜像、容器或共享缓存改动。 [运行教程](../labs/nginx-product-cache-lock/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9666d092a9a3cf2c262d7498cbe2f7d921d87ea7)

## 2026-12-04 · Git bisect 定位满额券边界回归

**选题理由**　仓库有上线门禁和测试校验，缺少用固定业务断言在好坏提交之间自动找首个回归，以及报告不可测区间的例子。

**实测**　Debian 13 x86_64、Git 2.56.1、CPython 3.12.16。运行 `sh labs/git-bisect-coupon-boundary/verify.sh` 三次及干净检出复检。9999/10000/10001 分定位到把大于等于改成大于的提交；缺入口的相邻版本退出 125，Git 只给出两个候选。两套临时仓库均 reset 返回 main。未检查生产仓库及其他分支历史。

**清理**　只删除本轮合成 Git 历史、日志及临时检出，无 JAR、镜像、容器、全局 Git 配置或共享缓存变更。 [运行教程](../labs/git-bisect-coupon-boundary/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/49f8a7b48bdf0adfa3a3a4ac732e9ed0e184aad1)

## 2026-12-04 · Prometheus Python Client 对照 Worker 退出

**选题理由**　已有 Java/Go 抓取、Pushgateway 及多实例查询，缺少 Python 多进程在同一个应用实例中的聚合和退出钩子。

**实测**　Debian 13 x86_64、CPython 3.12.16、官方客户端 0.23.1 源码（8746c49）。通过 PYTHONPATH 使用独立源码运行 `python3 -B labs/prometheus-python-multiprocess-workers/verify.py` 三次并干净检出复检。HTTP 抓取时两个 Worker 计数 8、在途 6；退出未标记仍为 8/6；标记后 8/4；新空目录两个指标均未出现。未运行 Gunicorn 或 Prometheus 服务端。

**清理**　所有测试子进程与回环监听已结束，临时 mmap 文件、源码、暂存检出均已清，无 JAR、镜像、容器或共享缓存更改。 [运行教程](../labs/prometheus-python-multiprocess-workers/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/52d8bd3ad2918436fcb24c4a134c3c147f0eb0b9)

## 2026-12-04 · Node.js 保留 Java 的 64 位订单号

**选题理由**　已有 Excel 文本运单和消息契约示例，缺少 Java 传出 BIGINT 后在 JavaScript 普通 JSON 解析中碰撞的跨运行时验证。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Node.js 24.22.3。运行 `node --test labs/node-json-java-order-id/verify.mjs` 三次及干净检出复跑，两个测试均过。普通数字解析使三个订单只留两个索引键；用 reviver 原始文本或新字符串契约恢复三个。拒绝指数、溢出及非法文本格式；未接生产接口或数据库。

**清理**　两份临时检出已清，未生成 class 或 JAR 文件，无镜像、容器或共享缓存改动。 [运行教程](../labs/node-json-java-order-id/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/268d42389d434bc09cd77586c9180e8c0b66fd2a)

## 2026-12-04 · PyJWT 仓库查询签名公钥轮换

**选题理由**　已有 Spring 方法授权和 HMAC 回调，缺少跨签发端与验签端的正常公钥轮换顺序和验证边界。

**实测**　Debian 13 x86_64、CPython 3.12.16、PyJWT 2.13.0、cryptography 50.0.0。运行 `python3 -B labs/pyjwt-warehouse-key-rotation/verify.py` 三次并干净检出复检。分别核对只信旧钥、双钥期、退役旧钥；过期、错误受众和缺查询权限依旧拒绝。真实本地签发与验签，未验证生产部署、JWKS 缓存或真实业务数据。

**清理**　测试密钥仅在进程内存，进程已结束，暂存检出已清；无 JAR、容器、镜像或共享缓存变更。 [运行教程](../labs/pyjwt-warehouse-key-rotation/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1d18ba6f5720d03da8f5ff8394406b053d0a9ac3)

## 2026-12-04 · SQLite 唯一有效运单与取消重建

**选题理由**　已有 SQLite 外键、备份和报表快照，缺少保留取消历史时仍按商家和订单限制唯一有效运单的例子。原拟验证 PostgreSQL，官方源码下载超时且云环境没有该服务；只发布已用真实 SQLite 验证的替代场景。

**实测**　Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1。运行 `python3 -B labs/sqlite-shipment-active-unique/verify.py` 三次及干净检出复跑。两个连接仅一个创建成功；取消 101 后创建 102，重放旧取消不影响新单；不同商家独立；冲突目标漏谓词时报错。未验证物理打印、承运商及 PostgreSQL。

**清理**　测试 DB/WAL 及暂存检出已清；未成功下载的 PostgreSQL 临时目录为空且已删。无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/sqlite-shipment-active-unique/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f722e5118caec086b7a174f78b425c34448214a5)

## 2026-12-04 · JDK StampedLock 核对库存展示快照

**选题理由**　已有 AtomicLong 单计数和库存持久化，缺少同一 JVM 内把多个缓存字段成组读取、不返回跨版本组合的例子。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。执行 `java labs/jdk-stamped-stock-snapshot/Verify.java` 三次及干净检出复跑。无写入时为 (10,0)，写到一半无保护读成 (6,0)；读锁回退得到 (6,4)；复制后再写则 invalidate、重读 (3,7)。通过同步屏障固定交错，未测性能、跨实例或真实扣减库。

**清理**　已清暂存检出，未生成 class、JAR 或镜像，无容器和共享缓存改动。 [运行教程](../labs/jdk-stamped-stock-snapshot/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3c21abef3b44032fafe92029f1c991375c79a3f2)

## 2026-12-04 · lxml XSLT 转换承运商 XML 状态

**选题理由**　已有 JAXP 结构校验、Woodstox 流式导入和 JSONata 回调，缺少对 XML 报文按承运商与源状态联合映射，并隔离未知码的例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、lxml 6.1.1、libxslt 1.1.43。执行 `python3 -B labs/lxml-carrier-xslt-routing/verify.py` 三次与干净检出复跑。A/10 和 B/10 输出不同状态，未知码单列，仓库隔离、前导零不丢；歧义匹配导致转换失败。未联调生产承运商、导入或大文件。

**清理**　清除暂存检出，转换结果只在进程内存，无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/lxml-carrier-xslt-routing/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/02979b0dca2632382f68806dc5275360662579f0)

## 2026-12-04 · aiohttp 核对运单请求的等待阶段

**选题理由**　已有连接池分配与整体下载预算，缺少用追踪事件证明请求根本未到上游，以及响应头和读完整正文不能等同的复现。

**实测**　Debian 13 x86_64、CPython 3.12.16、aiohttp 3.14.5。执行 `python3 -B labs/aiohttp-shipment-queue-telemetry/verify.py` 三次及干净检出复跑。报表已得到响应头但未结束，占用唯一连接；查询在池中超时且源站 0 次；释放后排队的查询到达源站一次并得到 S-102 READY。使用回环 HTTP，不验证生产网络或 TLS。

**清理**　全部会话及回环监听已结束，暂存检出已清，无 JAR、容器、镜像或共享缓存变更。 [运行教程](../labs/aiohttp-shipment-queue-telemetry/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e08d896a246f080b32836d85821b4f864d6c7b1c)

## 2026-12-04 · Node.js Streams 写侧背压保护发货导出

**选题理由**　网络编程目录明确缺写缓冲水位与背压。已有 RxJava 只要最新进度和 Aeron 信号重试，缺少报表要求保留每段内容、按下游速度读取的基本例子。

**实测**　Debian 13 x86_64、Node.js 24.22.3。执行 `node --test labs/node-stream-export-backpressure/verify.mjs` 三次和干净检出复跑。首段写入暂停时，忽略背压排队 16384 字节，pipeline 仅 256 字节，读端产生 8/256 段；放行后原始顺序与摘要一致，写失败使 pipeline 拒绝且销毁源。未测生产磁盘、网络或 RSS。

**清理**　临时检出已清，输出和流状态只在内存，无 JAR、容器、镜像或共享缓存更改。 [运行教程](../labs/node-stream-export-backpressure/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e8ee242959f169121d153b49e9dc0936f214a070)

## 2026-12-04 · sse-starlette 导出游标过期时恢复快照

**选题理由**　已有 Spring WebFlux 普通历史补发和 NGINX 流式转发，未覆盖历史已被淘汰、不能连续重放时怎么重建页面状态。

**实测**　Debian 13 x86_64、CPython 3.12.16、sse-starlette 3.4.8、Starlette 1.6.0、Uvicorn 0.52.1、SQLite 3.53.1、HTTPX 0.28.1。执行 `python3 -B labs/sse-starlette-progress-resync/verify.py` 三次并干净检出复跑。读游标 42 补 43/44，过期 41 只拿快照 44，随后 44 增量接到 45，未来 99 拒绝。真回环 HTTP 和本地 SQLite，未运行浏览器自动重连及跨实例持续订阅。

**清理**　ASGI 监听已退出，测试数据库和暂存检出已删除；无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/sse-starlette-progress-resync/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c7ba992b0d57ebb50b340b08e16d817e40e519ae)

## 2026-12-04 · JDK BigInteger 核对分次退货总额

**选题理由**　已有整单优惠分摊到商品行，未覆盖商品行净额已经固定后，同一行分多次退怎样守住总额。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。执行 `java labs/jdk-biginteger-partial-refund/Verify.java` 三次并干净检出复跑。1000 分分三次得到 333/333/334 分、分两次 666/334 分，超余量被拒，Long.MAX_VALUE 的乘除不溢出；1000 组固定种子分批均保持累计边界。未验证真实退款、数据库或支付渠道。

**清理**　暂存检出已清，未生成 class、JAR、容器或镜像，未修改共享缓存。 [运行教程](../labs/jdk-biginteger-partial-refund/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5f43ed78d8dc56ab0b36313de24a38d78063e7f2)

## 2026-12-04 · HAProxy 库存只读备节点按就绪版本接管

**选题理由**　HAProxy 已收录商户限流，缺少主备路由配合应用层副本就绪检查，避免返回落后库存的真实代理例子。

**实测**　Debian 13 x86_64、GCC 14.2.0、CPython 3.12.16。官方 Git 标签 v3.2.0（e134140）源码构建，运行 `python3 -B labs/haproxy-stock-read-failover/verify.py --haproxy /path/to/haproxy` 三次与干净检出复跑。主备健康只走主；主不可用且备版本 16 时代理 503；备追到 17 后回库存 6；主恢复后回切。实际 HTTP 和 HAProxy，版本变化由本机夹具控制，未进行数据库复制、写入或生产部署。

**清理**　测试代理、两个上游均已退出；测试配置、日志、构建二进制及独立源码和暂存检出已清。无 JAR、镜像、容器或共享缓存变更。 [运行教程](../labs/haproxy-stock-read-failover/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/344b7520599201acb11d5598f91ae3ef80592ba7)

## 2026-12-04 · Python 多进程发货日志单写入轮转

**选题理由**　已有采集、异步丢弃、上下文和日志采样，缺少多进程共享一份轮转日志时的单写入与正常关停。

**实测**　Debian 13 x86_64、CPython 3.12.16。运行 `python3 -B labs/python-logging-worker-rotation/verify.py` 三次与干净检出复跑。两真实 spawn Worker 经 QueueHandler 写入 40 条，单监听端产生 8 份文件，从最旧到当前回放无缺失或重复、每仓顺序正确。未验证崩溃、磁盘满及外部采集器。

**清理**　工作子进程和监听线程结束，队列关闭，临时轮转文件和验证检出已清，没有 JAR、镜像、容器或共享缓存改动。 [运行教程](../labs/python-logging-worker-rotation/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8a1bcfebb812c1189850e8dcfbd637c412d0997f)

## 2026-12-04 · Mosquitto 共享订阅分配发货索引任务

**选题理由**　已有 MQTT 遗嘱、保留快照与离线会话，未覆盖多个同组 Worker 分工，同时让独立监控查看全量。

**实测**　Debian 13 x86_64、GCC 14.2.0、CPython 3.12.16，Mosquitto v2.0.22（766fa2c）编译，Paho v2.1.0（af64a43）从源码运行。运行 `python3 -B labs/mosquitto-shared-shipment-indexers/verify.py /path/to/mosquitto` 三次及干净检出复跑。组内共收到 8 个 ID，实测各 4，监控独立收到 8；A 确认退组后 S-109 到 B 和监控。只验证回环正常交付，不保证公平、恰好一次或离线与故障恢复。

**清理**　Broker 和四客户端已退出，本轮配置、日志、两份外部源码、构建品、暂存检出均已清；无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/mosquitto-shared-shipment-indexers/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4eb0aab91afc367bc5ddd0274477e04dae44122f)

## 2026-12-04 · JFR 诊断 Java 21 虚拟线程持监视器阻塞

**选题理由**　已有 JFR 等锁、自定义业务阶段和 Helidon 虚拟线程取证，缺少区分虚拟线程被固定在载体上与等锁的实例。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。执行 `java labs/jfr-virtual-shipment-pinning/Verify.java` 三次及干净检出复跑。实际 JFR 记录显示持 monitor 的虚拟线程产生一次 VirtualThreadPinned 且堆栈指向 monitorHeld；ReentrantLock 和未持锁的两条测试线程无该事件。实际虚拟线程加模拟等待，未测试吞吐、生产 I/O 或 JDK 24。

**清理**　独立录制文件与暂存检出已清，未生成 class、JAR、镜像或容器，未修改共享缓存。 [运行教程](../labs/jfr-virtual-shipment-pinning/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e631375557a797c92d549fdb27eeb726b1faa024)

## 2026-12-04 · Node.js DNS 库存服务地址 TTL

**选题理由**　已有 CoreDNS 服务端条件转发，缺少应用端实际读取 A 记录 TTL、及时放弃旧地址并区分临时解析失败的对照。

**实测**　Debian 13 x86_64、Node.js 24.22.3、CPython 3.12.16、dnslib 0.9.26 官方源码。执行 `python3 -B labs/node-dns-stock-ttl/verify.py` 三次及干净检出复跑。30/10 秒按最短到期，TTL 0 下一次仍查，SERVFAIL 后恢复，NXDOMAIN 单独辨别；权威夹具查询总数 3/2/1。真实回环 UDP，推进的是应用测试时钟，不验证生产解析和系统缓存。

**清理**　DNS 监听和 Node 子进程都结束，独立源码和暂存检出已清；无 JAR、镜像、容器或系统 DNS 配置更改。 [运行教程](../labs/node-dns-stock-ttl/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7137381e7d8991c4d5d7ac7131211044015de420)

## 2026-12-04 · Node.js HTTP/2 GOAWAY 排空库存响应

**选题理由**　已有 WebSocket 和应用就绪摘流，缺少 HTTP/2 同会话已接流和新流如何分离的协议级对照。

**实测**　Debian 13 x86_64、Node.js 24.22.3。执行 `node --test labs/node-http2-warehouse-goaway/verify.mjs` 三次及干净检出复跑。旧流 1 未结束即收到 GOAWAY，新会话完成后旧流仍能完整读完。先试用 request 同步抛错判断排空不可靠，最终明确按 goaway 事件停发新流。真本机 HTTP/2 明文，未测生产代理、TLS 或写入重试。

**清理**　两套回环监听及会话已关闭，暂存检出已清，无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/node-http2-warehouse-goaway/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/51f6515ada43bb2e22464269d39aa1905944d41e)

## 2026-12-04 · pip 验证离线规则包是已批准的构建

**选题理由**　已有 uv 锁文件与容器签名工具，缺少 Python 同名同版本分发包实际字节不同、部署前用摘要拒绝的对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、pip 26.2.2。运行 `python3 -B labs/pip-wheel-hash-warehouse-rules/verify.py` 三次和干净检出复跑。只锁版本时真实安装后导入 HZ-B；若摘要固定为 HZ-A 则拒绝 HZ-B，对应目录无该模块；批准包安装后导入 HZ-A。完全离线，未验证签名及生产分发。

**清理**　本轮生成的 wheel、目标包目录和暂存检出已删，禁止 pip 缓存且未改站点目录；无 JAR、镜像或容器。 [运行教程](../labs/pip-wheel-hash-warehouse-rules/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7ecd8fd5d306421c51215cdde8c4947b09b00b20)

## 2026-12-04 · openpyxl 按工作簿日期系统导入发货时间

**选题理由**　已有 XLSX 文本 ID 导入，缺少同一发货时间在不同日期系统的序列号差异，以及时间列与显式仓库时区的组合检验。

**实测**　Debian 13 x86_64、CPython 3.12.16、openpyxl 3.1.5。执行 `python3 -B labs/openpyxl-warehouse-date-epoch/verify.py` 三次和干净检出复跑。真实工作簿 1900/1904 的原始序列号相差 1462 天，均读成对应北京时间零点的同一 UTC 值；数字、公式和缺失按单元格拒绝。未接真实业务表或多时区数据。

**清理**　全部生成 XLSX 与独立暂存检出已删，没有 JAR、容器、镜像及共享缓存变更。 [运行教程](../labs/openpyxl-warehouse-date-epoch/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dd2968bd048746bd968263f897890c83ec706bf1)

## 2026-12-04 · JDK HttpClient 遵守 Retry-After 和库存查询预算

**选题理由**　已有服务端限流提示、通用重试和熔断，缺少客户端解析两种 Retry-After、预留下一次请求时间并拒绝过早发出的验证。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。运行 `java --add-modules jdk.httpserver labs/jdk-http-retry-after-budget/Verify.java` 三次并干净检出复跑。秒数 2、HTTP 日期 3 秒均安排一次重试且第二次 200；30 秒、非法头和 POST 均只发一次。回环 HTTP 的请求和响应真实，测试注入固定时钟记录等待而非真实睡眠；不验证生产时钟或支付重试。

**清理**　客户端及源站退出，暂存检出已删，没有 class、JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/jdk-http-retry-after-budget/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ae1584d7932af7892714eb51cdbf9ec41c67102b)

## 2026-12-04 · Linux 文件描述符上限与仓库文件分批导入

**选题理由**　已有日志轮转和连接池容量，缺少应用进程共享文件描述符耗尽时如何定界、按批收回并完整处理的实测。

**实测**　Debian 13 x86_64、Linux 6.18.64、CPython 3.12.16。运行 `python3 -B labs/linux-fd-warehouse-batch-budget/verify.py` 三次及干净检出复跑。仅子进程降软上限到 32，全开 29 个文件后收到 EMFILE，关闭后回到基线；每批 4 个时 96 份按序收齐，父进程上限未变。未测生产、网络套接字或系统范围。

**清理**　子进程退出，生成分片与暂存检出均清；系统上限、JAR、容器、镜像和共享缓存均未改动。 [运行教程](../labs/linux-fd-warehouse-batch-budget/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0f7a698ac8dd9f41bd2b70976f5c37586a019ffa)

## 2026-12-04 · Pydantic 运单旧新字段迁移

**选题理由**　已有 JSON Schema 组合和 Pydantic Settings 配置校验，缺少在旧名与新名共存期间识别两个冲突运单号的例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、Pydantic 2.13.4。执行 `python3 -B labs/pydantic-shipment-alias-migration/verify.py` 三次及干净检出复跑。旧名、新名、相等双写都统一为字符串 000123；冲突不同值、数字 ID 和未知字段拒绝。未接真实承运商、仓储系统或队列。

**清理**　已删暂存检出，未生成 JAR、容器或镜像，未改共享缓存。 [运行教程](../labs/pydantic-shipment-alias-migration/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cc9c0723204831172f6b483d92c6436817daf62e)

## 2026-12-04 · SQLite SAVEPOINT 隔离出库导入坏行（傍晚追加）

**选题理由**　已有 SQLite 外键和唯一约束教程，缺少一条业务记录涉及多次写入时如何部分回滚并保留其余记录。

**实测**　Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1。执行 `python3 -B labs/sqlite-shipment-savepoint/verify.py` 三次。真实文件库与另一连接核对：提交前不可见；0 件坏行的明细未残留，其余 2 条正常行和 1 条拒绝记录提交；后一批遇到重复主键时，该批已写成功行和拒绝记录均回滚。未测真实 CSV、并发写者或远端数据库。

**清理**　验证关闭连接并断言本轮临时数据库目录已删除。运行前未使用 Docker；本轮无 JAR、容器或下载镜像，不改共享缓存。 [运行教程](../labs/sqlite-shipment-savepoint/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6b047c2898d2c0f11a2292a8de6147475de912ae)

## 2026-12-04 · JDK Phaser 动态盘点汇总（傍晚追加）

**选题理由**　已有定时任务和并发限制，缺少动态发现分片后等齐、区分结束和结果成功的独立示例。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。运行 `java labs/jdk-phaser-inventory-report/Verify.java`。门闩放行前分片未到齐，汇总未发布；3 个正常分片合计 9，单分片失败时不发布部分汇总，空批按约定为 0。实测同 JVM 调度，不验证跨进程或持久发布。

**清理**　Java 源文件模式运行，进程退出，测试目录没有生成 class/JAR；无容器、镜像或共享缓存改动。 [运行教程](../labs/jdk-phaser-inventory-report/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e71dd60de542886222bb6b83e7f0d20cc1dc70d)

## 2026-12-04 · Jackson 3 发货 ID 别名冲突（傍晚追加）

**选题理由**　已有 Java 事件类型分派和 Python 字段迁移，缺少同一 Java mapper 下双写字段按输入顺序覆盖的实测对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Jackson Databind/Core 3.3.0、Annotations 2.23。运行 `sh labs/jackson-shipment-alias-conflict/verify.sh`。仅用别名时两个顺序分别保留最后出现的 ID；解析前置校验被两种冲突顺序触发。正常 3、拒绝 8，字符串 `000123-1` 从输入到标准输出保持一致。未接真实消息队列、业务数据库或承运商。

**清理**　独立下载目录和本轮 3 个依赖 JAR 已由脚本退出钩子移除，隔离目录测试确认无残留。无共享 Maven 缓存、容器或镜像变更。 [运行教程](../labs/jackson-shipment-alias-conflict/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/614ed82b42b489dfcb16c1a62b6d29a0d83e5283)

## 2026-12-04 · pandas 发货明细关联校验（傍晚追加）

**选题理由**　已有 XLSX 文本 ID 和 pandas 用户批次统计，缺少跨承运商同号、重复订单头和空键误匹配的发货对账例子。

**实测**　Debian 13 x86_64、CPython 3.12.16、pandas 2.2.3。运行 `python3 -B labs/pandas-shipment-join-guard/verify.py`。正常合并 3 行 4 件；未经校验的重复头扩大成 5 行 7 件；多对一校验拒绝重复，同时独立拒绝缺头、空键和空白键。真实 pandas 解析内存 CSV，未连接业务库或平台。

**清理**　CSV 在内存，无生成数据文件、JAR、容器或镜像；未安装依赖、未改共享缓存。 [运行教程](../labs/pandas-shipment-join-guard/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dc0360dfd8f711abf7fd8bae8c582b8a0e18403a)

## 2026-12-04 · Valkey Streams 库存事件接管（傍晚追加）

**选题理由**　已有 Valkey 缓存和排行榜，以及其他 Broker 的重投教程，缺少 Valkey 待确认列表、接管游标和业务幂等完整对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1、官方源码构建 Valkey 8.1.12（38316e6c）。运行 `python3 -B labs/valkey-stream-stock-reclaim/verify.py /path/to/valkey-server /path/to/valkey-cli`。A 实际提交 SQLite 后不确认；B 不从新消息读到旧条目，模拟闲置时间后接管；两次投递只扣一次，独立连接观察 7→5→5。确认后待确认 0，Stream 保留 1 条。未测试生产故障、修剪或集群。

**清理**　各次检查关闭自建 Valkey 进程和 SQLite 文件，由临时目录校验确保已删。源码及编译产物仅在独立工作区供复测；无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/valkey-stream-stock-reclaim/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/87a5db9c397200c55bc8f27c7318410e0a2098bd)

## 2026-12-04 · NGINX 推荐价快照缓存键（傍晚追加）

**选题理由**　已有同键冷缓存锁实验，缺少价格更新横跨单品与混合响应、旧请求晚到后能否隔离的对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、官方源码构建 NGINX 1.28.0（481d28cb）。运行 `python3 -B labs/nginx-recommendation-cache-generation/verify.py /path/to/nginx`。真实回环源站用事件确定顺序，单品和混合的旧无版本键仍 199 元；版 17 的慢请求晚于版 18 结束，版 18 仍命中 219 元。版本切换由测试夹具控制，未测真实版本发布、数据库或生产流量。

**清理**　源站和本轮 NGINX 进程退出，断言临时代理缓存目录已删。编译产物仅在独立工作区供复测；无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/nginx-recommendation-cache-generation/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bc0362a0c205fe20a803c7732f41c8a99cc0e92c)

## 2026-12-04 · JDK HTTP If-Match 库存更新（傍晚追加）

**选题理由**　已有 Dapr 状态 ETag 和 HTTP 读缓存再验证，本轮补不依赖 sidecar 的应用写入契约与 428/412 区分。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。运行 `java --add-modules jdk.httpserver labs/jdk-http-if-match-stock/Verify.java`。两个真实 HTTP 客户端都读 7；无版本被拒（428）；A 写 5 后旧版本 B 收到 412、状态仍 5；B 重读并重新计算后写入 4。固定交错与单 JVM 锁，未测真实库存库、订单幂等或分布式压力。

**清理**　HTTP 客户端和本轮回环服务器均关闭；Java 源文件运行无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/jdk-http-if-match-stock/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ce3615cdd5e0d99db45300d6e63a619aae2214fa)

## 2026-12-04 · OpenSSL Ed25519 发货 CSV（傍晚追加）

**选题理由**　已有 TLS 证书检查及回调 HMAC，缺少批量导入文件用供应商信任公钥验原始字节的路径。

**实测**　Debian 13 x86_64、CPython 3.12.16、OpenSSL 3.5.9。运行 `python3 -B labs/openssl-ed25519-shipment-csv/verify.py`。签过的原件读取 2 行共 7 件，改件数、改换行、错公钥、截断签名均拒绝；输入大小受限并复用验过的同一份数据。未覆盖真实供应商、私钥管理或防重放。

**清理**　临时密钥对、签名、CSV 和暂存副本均随隔离目录删除。无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/openssl-ed25519-shipment-csv/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d9bddffe6b514b434161be0bfcba0c691398111)

## 2026-12-04 · Prometheus 仓库积压指标缺失（傍晚追加）

**选题理由**　已有抓取不可达和告警等待规则，缺少明确上报 0 与预期 Worker 没有业务样本的并列对照。

**实测**　Debian 13 x86_64，Prometheus 官方 promtool 3.16.0；发布包 SHA-256 校验通过。运行 `promtool check rules labs/prometheus-warehouse-missing-metric/rules.yml` 和 `promtool test rules labs/prometheus-warehouse-missing-metric/rules.test.yml`。两条规则通过；0 单不算缺失，A 失效后独立等待，4m 只报 A，恢复上报 0 时解除。真实规则求值器、合成时间序列，无生产抓取或通知链路。

**清理**　无容器、镜像、JAR 或共享缓存改动，验证只使用独立目录内下载的发布包和提取的 promtool。 [运行教程](../labs/prometheus-warehouse-missing-metric/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/408ccdb536286146084b5e6a9f7815c037fd14f1)

## 2026-12-04 · Kafka 暂停失败仓的分区（傍晚追加）

**选题理由**　已有消费位点恢复、死信和共享消费，缺少一个分区可暂缓但其他分区继续、提交位点不跨过失败消息的对照。

**实测**　Debian 13 x86_64、CPython 3.12.16、OpenJDK 21.0.13.1、Apache Kafka 4.4.0 官方发行包（SHA-512 校验通过）。运行 `python3 -B labs/kafka-warehouse-partition-pause/verify.py /path/to/kafka_2.13-4.4.0`。真 KRaft 和两分区，P0 的 0 模拟处理失败后暂停，P1 连续处理并提交到 2，P0 未提交。恢复后重读 0、1 并提交，重新创建同组客户端从 2 继续。固定分区，不模拟多机重平衡或库存库。

**清理**　本轮 Broker 子进程和独立日志、KRaft 数据随临时目录清理；发行包只解至独立目录以支持复验，无容器、镜像或共享组件缓存变更。 [运行教程](../labs/kafka-warehouse-partition-pause/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c570d758ac6fd3d1b623264c3e7602150f920240)

## 2026-12-04 · Lucene SmartCN 中文商品标题（傍晚追加）

**选题理由**　已有商品索引刷新与英文同义词，缺少中文实际词项、查询端分词不一致和精确业务标识对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Lucene 10.6.0。运行 `sh labs/lucene-smartcn-catalog-title/verify.sh`。SmartCN 为「苹果」「手机」，标准分词为四个单字；真实内存索引只在分析一致时命中 `000123-1`，SKU 精确查询保留前导零和后缀。未测试生产词典、搜索集群或向量性能。

**清理**　本轮测试内存索引随进程关闭，3 个依赖 JAR 下载至独立目录并清除；无容器、镜像或共享 Maven 缓存变更。 [运行教程](../labs/lucene-smartcn-catalog-title/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/332368db8c2169936b97b96516d2b93dc594b9a6)

## 2026-12-04 · MyBatis 生成主键与发货明细（傍晚追加）

**选题理由**　已有库存条件更新和批量导入，缺少两张头含相同 SKU 时根据不同新主键关联明细的对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、MyBatis 3.5.19、H2 2.3.232。运行 `sh labs/mybatis-shipment-generated-keys/verify.sh`。真实 JDBC 回填两个主键，独立连接核对 3 条明细；第三张第二行约束失败，整单回滚且对象仍有分配过的 ID。BATCH 头对象直到 flush 才分别回填，仍未提交；最终关联正确。未验证 MySQL、ProxySQL 或其他驱动批处理行为。

**清理**　内存库和连接关闭；两个 JAR 由脚本精准清理，无容器、镜像或共享 Maven 缓存变化。 [运行教程](../labs/mybatis-shipment-generated-keys/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ed8285cee5d83efe9fcfa351ebeaa93d2a62539f)

## 2026-12-04 · Apache POI SAX 稀疏列发货导入（傍晚追加）

**选题理由**　已有 POI 流式导出及 Python XLSX 日期与 ID 教程，缺少 Java 事件式读取稀疏行时按坐标避免错列的实测。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Apache POI 6.0.0。运行 `sh labs/poi-sax-shipment-sparse/verify.sh`。初稿按旧 API 用 XSSFComment 无法编译，改为 6.0.0 的 Comment 后通过。真实测试文件的稀疏行只回调 A3、C3，B3 缺失；零件数和缺件数分别定位 C4、C5。读取正确行 `000123-1 / SKU-A / 2`；不测试公式、大表或生产接入。

**清理**　测试 XLSX 和独立下载的依赖 JAR 已由脚本清理；编译失败尝试也清理，验证临时目录无残留。无容器、镜像或共享 Maven 缓存变化。 [运行教程](../labs/poi-sax-shipment-sparse/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/06ef182b71792953e2a3a18063c3f651b377884e)

## 2026-12-04 · HikariCP 软驱逐库存连接（傍晚追加）

**选题理由**　已有连接池容量与监控，缺少软驱逐后在途事务及已空闲连接分别怎样退役的实际对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、HikariCP 6.3.3、H2 2.3.232。运行 `sh labs/hikaricp-soft-evict-stock/verify.sh`。旧借用者在同一会话提交 7→5，独立读连接提交前看到 7；满池仍超时。归还旧连接后拿到不同会话，空闲会话也可软驱逐再换。未测试生产配置传播、网络或凭据变更。

**清理**　池和内存数据库关闭，独立的依赖 JAR 全部删除，无容器、镜像或共享 Maven 缓存改动。 [运行教程](../labs/hikaricp-soft-evict-stock/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/616d66e65891c2e9bf651fddbadc30cb8f289d33)

## 2026-12-04 · Artemis 发货发布去重缓存（傍晚追加）

**选题理由**　已有 Artemis 消费过滤、延时和死信；本轮补发布端重发在地址范围、正常重启与容量逐出下的对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、CPython 3.12.16，Apache Artemis 2.57.0 发布包 SHA-512 验证。执行 `python3 -B labs/artemis-shipment-duplicate-cache/verify.py /path/to/apache-artemis-2.57.0`。同地址重复抑制；另一地址入队；复用持久目录正常重启仍抑制；容量 2 写入两个新 ID 后原 ID 可重新入队。用真实 Broker 和 JVM 内连接，未模拟网络结果丢失或非正常关机。

**清理**　初次断言通过但测试 JVM 未退出；确认是 InVM 连接器公共线程后加入隔离测试专用清理，复测进程正常退出，持久目录随临时路径移除。未用容器、镜像或共享 Maven 缓存；官方发行包解压在独立目录以复验。 [运行教程](../labs/artemis-shipment-duplicate-cache/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e8367ef1b88b9ceb0c8cd04a19b96bd6e3f406d2)

## 2026-12-04 · Python gzip 发货报表完整性（傍晚追加）

**选题理由**　已有可复现 gzip 输出，缺少接收下载中断、整段缺失时保护已发布报表的操作对照。

**实测**　Debian 13 x86_64、CPython 3.12.16。运行 `python3 -B labs/python-gzip-report-completeness/verify.py`。尾部截断但首行可读，完整读失败且旧报表未变；第一段单独合法但只有 1000 行，由预期 1001 行拒绝；完整两段发布 1001 行，末件数为 3。真实本地 gzip 与同目录替换；未测网络、并发和断电持久性。

**清理**　每次尝试的暂存文件及测试输入、输出均从独立临时目录移除。无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/python-gzip-report-completeness/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2c8c396865dc026d4be77cec28578d1899156443)

## 2026-12-04 · RocketMQ SQL92 东仓优先任务（傍晚追加）

**选题理由**　RocketMQ 组件目录已列 SQL92 为待补；已有 Tag 过滤但没有两个业务属性组合和缺值语义的真实对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、CPython 3.12.16、Apache RocketMQ 5.5.1 已验官方 SHA-512。执行 `python3 -B labs/rocketmq-sql92-warehouse-priority/verify.py /path/to/rocketmq-all-5.5.1-bin-release`。真实自建 NameServer 和 Broker，组一收 5 条；另一组仅收优先级 7 和 10 的东仓两条，西仓、低优先级和缺值均不匹配。仅 Remoting 客户端，不验证阿里云、gRPC、真实调度或消费幂等。

**清理**　自建服务均由脚本关停，实际临时数据和日志删除；发行包和依赖只放隔离目录以便复跑，无容器、镜像或共享 Maven 缓存改动。 [运行教程](../labs/rocketmq-sql92-warehouse-priority/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dfa73ef2ef95eef5a99885cfa54f911ff7b9ae4c)

## 2026-12-04 · Caffeine AsyncCache 报价调用超时隔离（傍晚追加）

**选题理由**　已有批量价格缓存和后台刷新，缺少同 SKU 共享加载时，单个等待者超时如何不污染共享结果的对照。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Caffeine 3.3.1。运行 `sh labs/caffeine-async-caller-timeout/verify.sh`。共享 Future 上直接超时使两名等待者都失败；复制独立视图后，仅短预算等待者失败，后续两个读取仍得 219，加载次数为 1。真实 Caffeine、受控异步回源，不测生产 HTTP。

**清理**　本轮独立下载的一个 Caffeine JAR 已删，内存缓存随 JVM 退出，无容器、镜像或共享 Maven 缓存改动。 [运行教程](../labs/caffeine-async-caller-timeout/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/359e05e7517b4936d3b9567b3571261804c86c2c)

## 2026-12-04 · openpyxl 发货结算公式缓存（傍晚追加）

**选题理由**　已有日期和文本运单导入，缺少 Excel 已保存公式缓存与服务端重算不同的实测。

**实测**　Debian 13 x86_64、CPython 3.12.16、openpyxl 3.1.5。运行 `python3 -B labs/openpyxl-shipment-formula-cache/verify.py`。夹具预置旧缓存，真实读取时 D2 是缓存 10 或原公式；以 7×2 分的可信字面量重算 14，B3 输入公式和 D4 合计不符均拒，正常字面量通过。未运行 Excel/LibreOffice 或实际结算流程。

**清理**　本轮两个合成 XLSX 与临时目录均移除，无 JAR、容器、镜像或共享缓存变化。 [运行教程](../labs/openpyxl-shipment-formula-cache/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/01ab682879bb61534b98e192262370a322ae364c)

## 2026-12-04 · 傍晚追加维护：最终验证和清理

**核对**　以 `b5b6db340eb36c3f1420b8f46916bc5227104c62` 为基线，本时段新增 19 个各自实测的教程。重新检出，核对 19 个根 README 入口、对应组件页和可达的示例提交；独立抽测 SQLite 保存点、JDK Phaser 与 If-Match、pandas、OpenSSL、gzip、openpyxl 和 Caffeine，八项通过。

**验证边界**　Apache Kafka、RocketMQ 以及 Artemis 是本机隔离运行；Valkey 与 SQLite、NGINX 与 HTTP 源站实际联调。未使用云厂商实例或生产数据。

**清理实况**　已删除本次下载的 Kafka、RocketMQ、Artemis 与 promtool 发布包及解压文件（含依赖 JAR）、Valkey 和 NGINX 本地源码与编译产物，以及每轮生成的 XLSX、测试密钥、临时数据库、Broker 数据和缓存文件。只停止本次启动的子进程。未创建 Docker 容器或拉取镜像，未清共享 Maven 缓存；最终抽测无临时产物残留。

## 2026-12-05 · JDK HTTP + H2 库存预留回执

**选题理由**　检查首页、组件手册、336 个实验目录和最近提交。已有 JDK 条件写保护陈旧版本、Valkey + SQLite 保护消息重投，仍缺少 HTTP 响应丢失而相同库存版本对应两种请求历史的对照；较纯算术退款例更适合本轮实测可达的数据边界。

**实测**　OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21.0.13.1、H2 2.3.232。运行 `timeout 65 sh labs/jdk-http-h2-reservation-replay/verify.sh`、`sh -n labs/jdk-http-h2-reservation-replay/verify.sh`、`git diff --check`，均成功。真实回环 HTTP 读同为 5/v18。A 提交后关闭连接，新服务进程对象重开文件库后，陈旧版本和更新版本的重复请求仍只返回 A 原回执；另一条历史 A 回滚无回执、B 提交后，A 旧版本获 412、缺版本获 428、刷新后仅一次降至 3/v19。同 ID 改 SKU 或数量返回 409。独立 JDBC 连接核对回执。未验证线上、跨 JVM 崩溃或并发压测。

**清理**　验证脚本删除独立下载的 H2 JAR、两个数据库及临时目录；父目录扫描确认无残留。开跑前独立检出无 JAR，云电脑无 Docker，未创建容器、拉镜像或动共享 Maven 缓存。 [运行教程](../labs/jdk-http-h2-reservation-replay/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/56368e0b1ad9ac7618b6a9d233cd54443c551877)

## 2026-12-05 · DuckDB GROUPING SETS 渠道去重与全站总计

**选题理由**　近期程序级库存测试较多；检查 DuckDB 组件页与实验，已有 Parquet 裁剪和结构合并，缺少运营报表中支付用户跨渠道去重和区分未知渠道的导出。ClickHouse ASOF 已覆盖历史报价，不做重复选题。参考 [DuckDB LTS 官方 GROUPING SETS 示例](https://duckdb.org/docs/lts/sql/query_syntax/grouping_sets) 和 [1.4.4 源码](https://github.com/duckdb/duckdb/tree/v1.4.4)。

**实测**　Debian 13 x86_64、CPython 3.12.16、DuckDB 1.4.4。执行 `timeout 95 sh labs/duckdb-distinct-buyer-rollup/verify.sh`、`sh -n labs/duckdb-distinct-buyer-rollup/verify.sh` 和 `git diff --check`。真实 DuckDB 查询：5 笔、全站 3 名会员、3900 分，各渠道去重人数直接相加错误得到 4；未知渠道 1 笔，其 NULL 与总计 NULL 用层级码区分，空日期金额 NULL。未接真实 BI 或支付，未实测报表性能。

**清理**　20.4 MB wheel 非持久下载，临时依赖目录已删除，父目录检查无残留。无 JAR 或 Docker 镜像新增；未动共享缓存。 [运行教程](../labs/duckdb-distinct-buyer-rollup/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9a526e5920b024b1f56221fed32fb6cd14e9e34e)

## 2026-12-05 · Commons Configuration 发货参数的校验式热重载

**选题理由**　检查首页、组件目录和最近提交。配置组件现有教程测试启动加载与仓区覆盖，缺少运行中跨字段预算的拒绝、恢复，以及在途任务保留旧参数的对照。采用官方 [重载示例](https://commons.apache.org/proper/commons-configuration/userguide/howto_reloading.html) 和 [文件探测器源码](https://commons.apache.org/proper/commons-configuration/xref/org/apache/commons/configuration2/reloading/FileHandlerReloadingDetector.html)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Commons Configuration 2.15.1。执行 `timeout 100 sh labs/commons-configuration-dispatch-reload/verify.sh`；`sh -n` 与 `git diff --check` 通过。真实临时 properties 原子替换，以显式 mtime 触发。批量 4、重试 2 超过 8 次预算被拒，保留 2+2+1；合法修复后新批次为 3+2，旧快照不变；未改变无新快照。未验证远程配置、真实发货或多副本。

**清理**　7 个下载 JAR 和变更后的临时配置均随临时目录删除，父目录确认无残留；无容器或镜像新增，未触碰共享 Maven 缓存。 [运行教程](../labs/commons-configuration-dispatch-reload/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ae8daf8b3823da7671520189ce580740730cc5aa)

## 2026-12-05 · Apache Avro 发货状态枚举回退

**选题理由**　核对首页、数据组件目录及近期提交。已有 Avro 金额精度和 Apicurio 字段兼容性，缺少新枚举符号的旧消费者业务回退。对照 [Avro Schema Resolution](https://avro.apache.org/docs/1.12.0/specification/#schema-resolution) 和 [1.12.2 Resolver](https://github.com/apache/avro/blob/release-1.12.2/lang/java/avro/src/main/java/org/apache/avro/Resolver.java)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Apache Avro 1.12.2。执行 `timeout 110 sh labs/avro-shipment-status-enum/verify.sh`，`sh -n` 和 `git diff --check` 通过。对同一段真实 Avro 二进制：旧严格 reader 拒绝 CUSTOMS_HOLD，UNKNOWN 转人工且保留运单号，SHIPPED 默认反例误入通知分支；已知 SHIPPED 正常，新 reader 可恢复原符号。未发实际通知，未连 Broker 或 Registry。

**清理**　6 个临时下载 JAR 及目录删除，父目录无残留；二进制只在内存。无容器、镜像或共享缓存改动。 [运行教程](../labs/avro-shipment-status-enum/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/70731d1688299810efa53779f87c7c58ba2be319)

## 2026-12-05 · Jetty 排空已接收的对账请求

**选题理由**　翻查首页、网络编程组件页和最近提交。Jetty 示例原只覆盖 multipart 上传，发布手册有集群工具概述，缺少嵌入式 HTTP 服务在途请求与新请求的业务验证。对照 [Jetty graceful 模块](https://jetty.org/docs/jetty/12.1/operations-guide/modules/standard.html#graceful) 与 [GracefulHandler 源码](https://github.com/jetty/jetty.project/blob/jetty-12.1.15/jetty-core/jetty-server/src/main/java/org/eclipse/jetty/server/handler/GracefulHandler.java)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Jetty 12.1.15。执行 `timeout 105 sh labs/jetty-reconcile-graceful-drain/verify.sh`、`sh -n` 和 `git diff --check`。真实回环 HTTP；显式排空时旧响应还未结束，future 未完成；新请求 503，处理器未再进入；释放后旧请求 200、受控完成计数只有 1，future 完成。只测试连接器仍可访问时的行为，不测负载均衡、数据库、实际发布或超时终止。

**清理**　真实服务器与 HTTP 客户端已关，6 个临时 JAR 删除，父目录检查无残留。无容器、镜像或共享 Maven 缓存改动。 [运行教程](../labs/jetty-reconcile-graceful-drain/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/df0d65c51407acd3e4544ccf54b71d8b4c90690d)

## 2026-12-05 · Apache POI 发货行号原始文本校验

**选题理由**　检查首页、组件手册、POI 稀疏行和 openpyxl 缓存实验，已有缺列归位、陈旧金额缓存；缺少外观相同但文本、数据格式和公式三种原始类型不同的运单导入验收。对照 [POI 事件读取](https://poi.apache.org/components/spreadsheet/how-to.html#xssf_sax_api) 和 [6.0.0 回调源码](https://github.com/apache/poi/blob/REL_6_0_0/poi-ooxml/src/main/java/org/apache/poi/xssf/eventusermodel/XSSFSheetXMLHandler.java)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Apache POI 6.0.0。执行 `timeout 90 sh labs/poi-shipment-literal-id/verify.sh`，`sh -n` 和 `git diff --check` 通过。真实生成和读取 XLSX：文本、六位格式数值和缓存公式的 SAX 回调同为 000123。类型契约只接收 A2 和 A5（保留 000123-1），报 A3 数字、A4 公式、A6 缺失。仅构建合成夹具时求值，不执行待导入公式；未跑 Office、生产表或大文件。Log4j 缺少实现提示未影响断言。

**清理**　本轮下载 12 个依赖 JAR 和生成的 XLSX 随隔离目录删除，父目录检查无残留。无容器、镜像或共享 Maven 缓存改动。 [运行教程](../labs/poi-shipment-literal-id/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1ee11e610c99dc76b5d35c66493ba3dc7bb605e2)

## 2026-12-05 · jOOQ JDBC 嵌套发货事务

**选题理由**　检查首页、数据库组件页、jOOQ 两个查询实验及已有 SQLite 保存点实验。已有 SQLite SQL 手动保存点，Java 应用还需验证 jOOQ 的局部事务 DSL、异常捕获位置以及两连接可见性。依据 [jOOQ 事务管理](https://www.jooq.org/doc/latest/manual/sql-execution/transaction-management/) 和 [3.21.10 DefaultTransactionProvider](https://github.com/jOOQ/jOOQ/blob/version-3.21.10/jOOQ/src/main/java/org/jooq/impl/DefaultTransactionProvider.java)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、jOOQ 3.21.10、H2 2.5.252。执行 `timeout 75 sh labs/jooq-h2-shipment-nested-transaction/verify.sh`，`sh -n` 和 `git diff --check` 通过。两条真实 JDBC 连接：嵌套块部分写入后重复主键 23505 触发保存点回滚，外层捕获后提交两个合法组；外层提交前旁路连接见 0 行。另一轮不捕获内层失败，外层新写全部撤回。仅 JDBC 默认 provider 和 H2；源文件编译的 JAXB 可选注解提示不影响测试。

**清理**　6 个临时依赖 JAR 删除、父目录空，内存数据库随连接关闭；无容器、镜像或共享缓存变动。 [运行教程](../labs/jooq-h2-shipment-nested-transaction/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/93d5a284b424745e7ede430eccd871e941dc2d61)

## 2026-12-05 · ZooKeeper 原生一次性 Watch 与门店接单上限

**选题理由**　核对首页、组件页和近期提交；已有 Curator 缓存和锁的联调，但缺少标准 ZooKeeper Watch 在重新安装前连续修改时的对照。查阅 [官方 Watch 指南](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html#ch_zkWatches) 和 [3.9.7 服务器工厂源码](https://github.com/apache/zookeeper/blob/release-3.9.7/zookeeper-server/src/main/java/org/apache/zookeeper/server/ServerCnxnFactory.java)。

**实测**　Debian 13 x86_64、OpenJDK 21、Apache ZooKeeper 3.9.7。执行 `timeout 125 sh labs/zookeeper-order-limit-watch/verify.sh`，校验官方 SHA-512、脚本语法与 Git 差异均通过。真实单节点与两个独立回环客户端；旧 Watch 只触发一次，间隔写入版本 2、3 后重新读取 0/v3，重新安装 Watch 后下一次触发并读取 4/v4。未实际下单，未验证重连、权限、集群或审计。

**清理**　本轮服务器和客户端已停止，下载的约 23 MB 包、解压目录（含 JAR）及 ZooKeeper 快照和事务日志均删除；临时父目录检查为空，无镜像、容器或共享缓存改动。 [运行教程](../labs/zookeeper-order-limit-watch/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5e92b6feb33726cee5654592d05a00b7dca07710)

## 2026-12-05 · Spring Kafka 混合批次单分区失败与同组接续

**选题理由**　检查首页、消息组件页和近期提交；已有原生 Kafka 单条 poll 固定 assign 和 Spring Kafka 单分区 DLT，缺少同一次 poll 内已经拉到后续东仓记录时的安全跳过、按分区提交和组成员交接。参考 [Spring Kafka 分区暂停](https://docs.spring.io/spring-kafka/reference/4.0/kafka/pause-resume-partitions.html)、[确认与 nack](https://docs.spring.io/spring-kafka/reference/kafka/receiving-messages/message-listener-container.html) 和 [4.2.0 批监听源码](https://github.com/spring-projects/spring-kafka/blob/v4.2.0/spring-kafka/src/main/java/org/springframework/kafka/listener/BatchAcknowledgingConsumerAwareMessageListener.java)。

**实测**　Debian 13 x86_64、OpenJDK 21、CPython 3.12.16、Spring Kafka 4.2.0、Kafka 4.4.0。执行 `timeout 260 sh labs/spring-kafka-mixed-poll-failure/verify.sh`、`sh -n` 和 `git diff --check`。首次 SHA-512 清单格式解析未识别 Apache 的分组十六进制，未启动 Broker；改为验证文件名并拼接 128 位十六进制，重新下载并核对后实际通过。真实 KRaft 与 Spring 批监听器一次取得 E0/E1/W0/W1，东仓失败暂停、西仓写入两条，Broker 位点 E=0/W=2。结束旧监听器后，同组新成员只读取 E0/E1，最终 E=2/W=2。不测同时抢占、实际数据库或 nack 对照。

**清理**　两次下载各自的临时目录均移除；正式运行的一个 Broker 已关，发行包、解压及依赖 JAR、Broker 元数据与日志均删除，临时父目录检查无残留。无容器、镜像或共享缓存变动。 [运行教程](../labs/spring-kafka-mixed-poll-failure/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4cb046ac226dbd9640c6e2fe358693b75cc69b0e)

## 2026-12-05 · MySQL 退款闸门选题暂缓（未推送样例）

官方 GPG 签名及 pin 指纹验证通过，隔离的 MySQL 8.4.8 完成 InnoDB 初始化；两次启动均在监听前出错：`Can't start server: UNIX Socket : Operation not permitted`。未连上 JDBC、未测试 MySQL 业务结果，不发布待验证代码。各次下载包、JAR、解压目录、初始化数据和日志已清理，仅用云电脑。

## 2026-12-05 · ShedLock JDBC 租约过期与日报重复保护

**选题理由**　核对首页、调度组件页和近期提交。已有正常持有、跳过和释放，补超过租约时接手以及单独保护业务结果的实测。查阅 [ShedLock 7.12.0](https://github.com/lukas-krecan/ShedLock/tree/shedlock-parent-7.12.0#usage) 的超时警告及数据库时钟。

**实测**　Debian 13 x86_64、OpenJDK 21、ShedLock 7.12.0、Spring JDBC 6.2.19、H2 2.3.232。执行 `timeout 90 sh labs/shedlock-jdbc-lease-expiry/verify.sh`、`sh -n`、`git diff --check`。首次缺 shedlock-sql-support，补齐后通过。真实 DB 时间下 A 持锁时 B 跳过；3 秒租约到期后 B 拿锁并先写日报，原 A 仍在运行。A 后写触发唯一约束，独立连接只见 B 一行。未验证反向提交顺序的版本正确性、不宣称 fencing，未测 K8s 或生产库。

**清理**　临时下载 JAR 及目录均删除，内存库关闭；无容器、镜像或共享缓存变化。 [运行教程](../labs/shedlock-jdbc-lease-expiry/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/96437aecca5605a7aab906b7f1b740576aac1fd0)

## 2026-12-05 · H2 JDBC 退款未决与尾差

**选题理由**　检查已有分币退款算术教程：它没有覆盖两个申请交错、外部响应不明及终态重复确认。MySQL 服务在云环境无法启动，另改用真实 H2 和独立 JDBC 连接测试同一业务不变量，只报告 H2 结果。参考 [H2 锁文档](https://h2database.github.io/html/features.html#locking) 和 [2.3.232 FOR UPDATE 实现](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/command/query/Select.java)。

**实测**　Debian 13 x86_64、OpenJDK 21、H2 2.3.232。执行 `timeout 80 sh labs/h2-refund-pending-line/verify.sh`、`sh -n` 和 `git diff --check`。实际 JDBC 两写连接交错、第三条连接观察：A 冻结 333 分时 B 不能新建。明确失败后 B 为 666、尾笔 334；延迟成功时 B 为 667；两种路径最终 1000，重复确认不变，同 ID 改件数拒绝。渠道返回是合成夹具，无实际退款，未测试 MySQL 或付款级多行额度。

**清理**　独立下载 H2 JAR 和临时目录删除，内存库随进程释放，未启动容器、拉镜像或动共享缓存。 [运行教程](../labs/h2-refund-pending-line/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c134f4764d7e42b67dfa2f1f47fe92d058de9984)

## 2026-12-05 · ClickHouse 当前商品版本与下架

**选题理由**　同步 main、核对首页、ClickHouse 组件和既有分区更正教程；缺少高版本下架和迟到低版本在售并存时的过滤对照。依据 [PREWHERE 与 FINAL](https://clickhouse.com/docs/reference/statements/select/prewhere)、[ReplacingMergeTree](https://clickhouse.com/docs/en/engines/table-engines/mergetree-family/replacingmergetree)、[chDB](https://github.com/chdb-io/chdb)。

**实测**　OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16、chDB 4.5.1、chdb-core 26.11.1、ClickHouse 26.11.1.1。运行 `sh labs/clickhouse-catalog-delisting-order/verify.sh` 两遍（第二遍显式固定核心版本），及脚本语法／Git 差异检查。真实引擎：高版本 3 下架在低版本 2 迟到后仍不可见；显式 PREWHERE 却复活 v2=18900 分；FINAL 后过滤和 tuple argMax 均保留门店 2 同名 SKU，并且在门店 1 明确追加 v4 时返回 21900 分。未验证旧版本、生产执行计划或分布式表。

**清理**　各轮 wheel 带出的临时安装目录、ClickHouse 数据库及临时父目录删除；无 JAR、容器、镜像或共享缓存变动。 [运行教程](../labs/clickhouse-catalog-delisting-order/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d77093a3d01adb5c0d538b9c98fedad7454cec9d)

## 2026-12-05 · SnakeYAML Engine 承运线路类型校验

**选题理由**　同步 main，查看配置组件、现有 PyYAML 重复键和近期热重载。补 Java 配置的标量类型和前导零，不重复 Python 字典覆盖试验。对照 [SnakeYAML Engine](https://bitbucket.org/snakeyaml/snakeyaml-engine/src/master/) 与 [2.10 类型配置](https://javadoc.io/static/org.snakeyaml/snakeyaml-engine/2.10/org/snakeyaml/engine/v2/api/LoadSettingsBuilder.html)。

**实测**　OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21、SnakeYAML Engine 2.10。执行 `timeout 65 sh labs/snakeyaml-warehouse-route-types/verify.sh`、`sh -n` 与差异检查。真实 YAML 1.2 Core Schema：引号文本 00123 保留，裸 00123 为整数 123，on 作为服务名是文本而不是布尔，只有 true/false 开关通过；重复、拼错字段被拒。未测经典 SnakeYAML、Spring/Nacos 发布或真实承运接口。

**清理**　一个下载 JAR 与父目录移除，无容器、镜像或共享缓存变动。 [运行教程](../labs/snakeyaml-warehouse-route-types/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/35397bea46922cc35c38b40e3c964e18d8edcae6)

## 2026-12-05 · Resilience4j 慢成功也会熔断

**选题理由**　同步 main 并核对 503 重试、并发隔离和线程池教程，已有错误率熔断，没有成功但过慢的 HTTP 样例。对照 [CircuitBreaker 慢调用配置](https://resilience4j.readme.io/docs/circuitbreaker) 和 [2.3.0 源码](https://github.com/resilience4j/resilience4j/tree/v2.3.0)。

**实测**　Debian 13 x86_64、OpenJDK 21、Resilience4j 2.3.0。执行 `timeout 95 sh labs/resilience4j-slow-success-breaker/verify.sh` 及脚本语法、差异检查。真实 JDK 回环 HTTP：预热一次后两次延迟 480 ms 的 200 均返回库存 42，慢成功 2、失败 0，熔断已开且不再向服务端发下一笔；人为切到半开、两次快探测后关闭，服务端共收到 5 笔（含预热）。不验证冷却计时、线上库存、压测或多副本。

**清理**　HTTP 服务和客户端关闭，独立下载的依赖 JAR 和父目录删除，无容器、镜像或共享缓存。 [运行教程](../labs/resilience4j-slow-success-breaker/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/25eda3424a365b899c504e0e48ad1e6fb143467f)

## 2026-12-05 · RapidFuzz 球星卡候选匹配和价格归属

**选题理由**　同步 main、核对 Lucene 标题分词、搜索组件与近期提交。新增文本满分碰撞的下游业务防护：同基卡的图像变体和不同评级不能混入一个成交价序列。[RapidFuzz process](https://rapidfuzz.github.io/RapidFuzz/Usage/process.html) · [token_set_ratio](https://rapidfuzz.github.io/RapidFuzz/Usage/fuzz.html#rapidfuzz.fuzz.token_set_ratio)。

**实测**　Debian 13 x86_64、CPython 3.12.16、RapidFuzz 3.14.7。执行 `timeout 65 sh labs/rapidfuzz-card-catalog-gate/verify.sh`、`sh -n` 和 Git 差异检查。真实匹配组三个 100 分，且同名不同编号不会进组；缺变体或评级不自动绑，图像版 PSA 10 和裸卡分别指向自己的 ID，未知版本进入复核，前导零不改写。全部为合成目录，未接真实识别、交易或报价。

**清理**　一个临时 wheel 安装及父目录清理，无 JAR、容器、镜像或缓存改动。 [运行教程](../labs/rapidfuzz-card-catalog-gate/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1e42eeb192e79ad08f5ea0f36456f2fb308ca5ff)

## 2026-12-05 · Netty 导出写缓冲水位

**选题理由**　同步 main、核对 Netty 帧解码、引用计数和 WebSocket 练习，补待写缓冲与业务生产节奏的关系。对照 [WriteBufferWaterMark](https://netty.io/4.2/api/io/netty/channel/WriteBufferWaterMark.html) 和 [4.2.21.Final NIO Handler](https://github.com/netty/netty/tree/netty-4.2.21.Final)。

**实测**　Debian 13 x86_64、OpenJDK 21、Netty 4.2.21.Final。执行 `timeout 85 sh labs/netty-export-write-watermark/verify.sh` 两次，第二次切换到推荐的 MultiThreadIoEventLoopGroup；脚本语法与 Git 差异检查通过。真实 TCP：先排队 2048 字节 A，不刷新时高水位事件 false，B 未生成；刷新后客户端准确收到 A、低水位事件 true，随后收到 B，顺序及数据正确。未压满 OS 发送队列，不测试实际导出流量、TLS 或并发指标。

**清理**　服务、TCP 客户端及 event loop 关停，临时依赖 JAR 删除，无容器、镜像或缓存变化。 [运行教程](../labs/netty-export-write-watermark/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/16dade9df3c25b901fd795052ff8899140b46efb)

## 2026-12-05 · Temporal Java 历史回放与版本化发货流程

**选题理由**　同步 main，查看调度手册和 Temporal 审批 Signal、Activity 重试示例。缺少改 Workflow 命令次序后，旧历史如何在发布前发现中断。依据 [Temporal Java 版本化](https://docs.temporal.io/develop/java/versioning)、[测试套件](https://docs.temporal.io/develop/java/testing-suite)、[SDK v1.41.1 WorkflowReplayer](https://github.com/temporalio/sdk-java/blob/v1.41.1/temporal-testing/src/main/java/io/temporal/testing/WorkflowReplayer.java)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Maven Wrapper 3.9.11、Temporal SDK／测试服务 1.41.1。运行 `timeout 185 sh labs/temporal-shipment-history-replay/verify.sh`（通过当前云电脑已配置的代理注入临时 Maven settings）、脚本语法及 Git 差异检查。解决直接 DNS、精简 JDK 缺少旧 release 签名及 SDK 异常包装断言后，JUnit 1/1 通过。真实旧测试历史回放：首事件是 TIMER_STARTED，未保护的新版却先安排 Activity，实际诊断为非确定性；版本保护后旧路通过。新执行登记 Activity 只运行一次，新历史也成功回放。验证本机 SDK 测试服务，不声称生产部署或真实仓库集成。

**清理**　各次临时 Maven Wrapper、隔离依赖仓库、编译类与 surefire 输出、代理配置及 SDK 测试进程或内存状态均已关闭／删除；未动共享 Maven 缓存，无容器或镜像。 [运行教程](../labs/temporal-shipment-history-replay/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a7bd836f38ca289587f57a5f66af3f3f28fd6924)

## 2026-12-05 · Bucket4j 配额收紧与令牌余额继承

**选题理由**　同步 main 后对照已有门店 HTTP 429 和全局 Redisson 限流。当前缺额更新时继续使用原桶与重建满桶的实际差别。参阅 [Bucket API](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/Bucket.java) 与 [继承策略](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/TokensInheritanceStrategy.java)。

**实测**　Debian 13 x86_64、OpenJDK 21、Bucket4j 8.23.0。执行 `timeout 60 sh labs/bucket4j-quota-replacement/verify.sh`、脚本语法和差异检查。实际令牌桶容量 100→20：旧余额 5 时 RESET/AS_IS/PROPORTIONALLY 分别可用 20/5/1；旧余额 50 时 AS_IS/PROPORTIONALLY 为 20/10。可控时钟 2.999 秒仍拒，3 秒后补 1 枚。仅独立 JVM，不验证 HTTP、分布式同步或生产限流阈值。

**清理**　临时下载 JAR 和父目录均移除，无容器、镜像或缓存改动。 [运行教程](../labs/bucket4j-quota-replacement/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4a0253115757a5fa04d58f36cc81024ce3788e98)

## 2026-12-05 · Java Protobuf 未知字段与 JSON 中转

**选题理由**　同步 main，检查 Buf WIRE/FILE、gRPC 及 Avro 状态教程。它们不验证旧 Java 网关把新版 Protobuf 变成 JSON 时的业务信息丢失。依据 [Proto3 Unknown Fields](https://protobuf.dev/programming-guides/proto3/#unknown-fields)、[ProtoJSON](https://protobuf.dev/programming-guides/json/) 和 [Protobuf v33.2](https://github.com/protocolbuffers/protobuf/tree/v33.2)。

**实测**　Debian 13 x86_64、OpenJDK 21、protobuf-java 与 protobuf-java-util 4.33.2。执行 `timeout 75 sh labs/protobuf-json-forwarding/verify.sh`、脚本语法和差异检查。实际新版编号 2 经过旧二进制解析／重编码后保留 CUSTOMS，编号 1 的文本 000123-1 保留。老 JSON 读者默认拒绝，允许未知字段时新版再读看到空值；旧 Binary 转 JSON 也丢失。验证 Java 动态 schema，不测生产网关、Broker、其他运行库。

**清理**　独立下载 JAR 与父目录删除，消息只留在 JVM 内存；无容器、镜像或共享缓存改动。 [运行教程](../labs/protobuf-json-forwarding/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b6afdf5feff1e7635ea9ef8aaff82b1ed657466c)

## 2026-12-05 · Java DateTimeFormatter 严格对账日

**选题理由**　同步 main 后查看 Python 跨时区业务日、Excel 日期和现有 Java 教程。此前没有验证非法日被 SMART 移到另一天，或混用周所属年导致年末文件名错年。参考 [ResolverStyle](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/ResolverStyle.html)、[日期格式符](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/DateTimeFormatter.html) 和 [OpenJDK 21 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/time/format/ResolverStyle.java)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。分别运行 `TZ=UTC timeout 25 java labs/jdk-strict-settlement-date/Verify.java` 和 `TZ=Asia/Tokyo timeout 25 java labs/jdk-strict-settlement-date/Verify.java`，两次均通过。SMART 把 2026-02-29 改为 02-28，LENIENT 改为 03-01，STRICT 拒绝；合法闰日通过，业务年份和格式不合规拒绝。固定 UTC 时间换成上海日期 2025-12-28，Locale.US 的 YYYY（反例）输出 2026 年，日历年保持 2025。无真实账务或数据库。

**清理**　源码模式运行，确认没有产生类、JAR、报告、容器或镜像，未动依赖缓存。 [运行教程](../labs/jdk-strict-settlement-date/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cc07aff57f088b5c3d19b7d10ab424b9aa444921)

## 2026-12-05 · DuckDB 首次付费口径与月界

**选题理由**　同步 main 并检查已覆盖的渠道去重、订单分区、汇总日期。缺乏首次付费须查历史，以及新用户、全站首付、品类首付的业务区别；选此范围而非重复渠道人数示例。参考 [DuckDB TIMESTAMPTZ](https://duckdb.org/docs/stable/sql/functions/timestamptz.html)、[窗口函数](https://duckdb.org/docs/stable/sql/functions/window_functions.html) 和 [1.4.4](https://github.com/duckdb/duckdb/tree/v1.4.4)。

**实测**　Debian 13 x86_64、CPython 3.12.16、DuckDB 1.4.4。执行 `timeout 90 sh labs/duckdb-first-payment-scopes/verify.sh`、脚本语法与差异检查。真实查询：12 月 1 日付费 3、全站首付 2、抽赏首付 1、商城首付 2、注册日付费 1；12 月 2 日有两项品类首付而全站首付 0。先截断至本月会把老买家误算，真实引擎确认 2/1 错变 3/2。合成支付与用户，不验证实际统计口径、渠道覆盖、实时时效或生产看板。

**清理**　20.4 MB wheel 的隔离安装和父目录均移除，内存库随进程关闭；无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/duckdb-first-payment-scopes/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3906577b906136ecf3706373f2ae82ad39634685)

## 2026-12-05 · Spring JDBC 受检异常与回滚边界

**选题理由**　同步 main、核对组件手册、已有 JDBC 重试和 Spring 数据库实验。缺少受检异常默认提交已写发货单、显式规则恢复两表一致性的验证。依据 [Spring 回滚](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/rolling-back.html) 与 [6.2.19 源码](https://github.com/spring-projects/spring-framework/tree/v6.2.19)。

**实测**　Debian 13 x86_64、OpenJDK 21、Spring Framework 6.2.19、H2 2.3.232。执行 `timeout 135 sh labs/spring-jdbc-checked-rollback/verify.sh`、脚本语法及差异检查。依赖首次超时后重试；源码模式的代理类加载问题改用临时 classpath 编译后通过。真实 Spring 代理、JdbcTemplate 与独立查询：默认受检异常有主单无分配，显式 rollbackFor 与默认运行时异常均无残行，成功调用两表都写入。未测外部接口、自调用、Spring Boot 默认值或分布式回滚。

**清理**　各次临时 JAR、编译类和父目录移除，H2 内存状态随 JVM 释放；无镜像、容器或共享缓存变动。 [运行教程](../labs/spring-jdbc-checked-rollback/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/457fe1eebb2d0c3cb4861d3dc598f90da1b66fd0)

## 2026-12-05 · PyArrow 对账 CSV 严格类型与 Parquet 读回

**选题理由**　同步 main 并检查 Arrow 流式批次、Parquet 分区和 Java XLSX 运单；补 CSV 推断误丢文本编号与金额精度、阻止坏批次覆盖旧对账文件的实际联调。对照 [Arrow ConvertOptions](https://arrow.apache.org/docs/python/generated/pyarrow.csv.ConvertOptions.html) 和 [DuckDB Parquet](https://duckdb.org/docs/stable/data/parquet/overview)。

**实测**　Debian 13 x86_64、CPython 3.12.16、PyArrow 26.0.1、DuckDB 1.4.4。执行 `timeout 115 sh labs/arrow-csv-settlement-parquet/verify.sh`、脚本语法和差异检查。默认推断实际把 000123 读成 123、金额 float64；指定 String／Decimal 后产生真实 Parquet，DuckDB 读回四个 ID、四条金额与合计 15.20。19.999、空金额和空运单均拒绝，旧文件字节不变。只测试合成输入校验，不测磁盘故障、外部付款或对象存储。

**清理**　两个 wheel 的隔离依赖、真实临时 Parquet 和父目录删除，无 JAR、镜像、容器或共享缓存变动。 [运行教程](../labs/arrow-csv-settlement-parquet/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ead81d0471d4793df62aeb3b80af086ae7673ee5)

## 2026-12-05 · RocketMQ SQL92 消息体与用户属性

**选题理由**　同步 main 并核对已有优先级 SQL92 筛选和 Canal 教程。旧样例证实属性筛选，但未让消息体带完全相同或冲突的值。结合 [RocketMQ 过滤官方说明](https://rocketmq.apache.org/docs/featureBehavior/07messagefilter/) 与 [Canal 1.1.8 生产者](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/rocketmq-connector/src/main/java/com/alibaba/otter/canal/connector/rocketmq/producer/CanalRocketMQProducer.java#L210-L288)，验证消费者看到的实情而非假设端口对应 SDK。

**实测**　Debian 13 x86_64、OpenJDK 21、CPython 3.12.16、Apache RocketMQ 5.5.1，发行包 SHA-512 通过。执行 `timeout 230 sh labs/rocketmq-sql92-body-vs-properties/verify.sh`、脚本语法与差异检查。真实 NameServer/Broker、Remoting 单队列和两组：相同 tag 下全量收到 A/B/C/D，SQL92 仅 B/D；A 字段只在 JSON、C 仅 body 匹配、D 属性匹配却与 body 相反，实际交付仍按属性。未跑 MySQL、Canal、托管 Broker、gRPC 或生产数据。

**清理**　隔离进程停止，发行包、解压 JAR、存储和日志删除，临时父目录空；无镜像、容器或共享缓存使用。 [运行教程](../labs/rocketmq-sql92-body-vs-properties/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/855bd9eff5124011a0e6895befd8e362b02deb76)

## 2026-12-05 · PostgreSQL 日报 advisory lock 的事务范围

**选题理由**　同步 main，检查 PostgreSQL RLS、LISTEN/NOTIFY、Psycopg 及 JDBC 锁教程。日报同仓互斥常误用会话锁，补提交、断开和业务唯一键的实际对照。参考 [PostgreSQL 17 advisory locks](https://www.postgresql.org/docs/17/explicit-locking.html#ADVISORY-LOCKS)、[锁函数](https://www.postgresql.org/docs/17/functions-admin.html#FUNCTIONS-ADVISORY-LOCKS) 与 [Zonky 发行包](https://github.com/zonkyio/embedded-postgres-binaries)。

**实测**　Debian 13 x86_64、CPython 3.12.16、Zonky 分发 17.8.0、实际 PostgreSQL 17.8、Psycopg 3.3.2。执行 `timeout 115 sh labs/postgres-advisory-report-scope/verify.sh`、脚本语法与差异检查。校验发行包官方 Maven 校验文件；实际 TCP 服务拒绝同仓并行锁而允许另仓，提交释放事务锁、结果唯一键拦截二次写；会话锁提交后仍阻挡，断开后可获得。未接真实代理池、实际报表或集群。

**清理**　关闭真实 PG 进程与连接，测试发行 JAR、解压、数据目录、日志和 Python 依赖均删除，临时父目录为空；无 Docker 或共享缓存改动。 [运行教程](../labs/postgres-advisory-report-scope/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/45b424f7e345f873446251b609645081d4491d68)

## 2026-12-05 · HAProxy 503 重试的请求边界

**选题理由**　同步 main、检查只读主备和商家限流教程。新增 HTTP 503 并不证明 POST 没写入、读写分开重试的业务联调。依据 [HAProxy 3.2 retry-on](https://docs.haproxy.org/3.2/configuration.html#4-retry-on)、[disable-l7-retry](https://docs.haproxy.org/3.2/configuration.html#http-request%20disable-l7-retry) 和 [官方 v3.2.0](https://github.com/haproxy/haproxy/tree/v3.2.0)。

**实测**　Debian 13 x86_64、CPython 3.12.16，官方源码 e134140d282c006417945d78e7964cc8fa14586a 构建的 HAProxy 3.2.0。执行 `timeout 135 sh labs/haproxy-http-retry-method/verify.sh`，配置检查、脚本语法和差异检查通过。实际 HTTP 小请求：宽泛 503 重试返回 200 但后端已写 2 次；禁止该 POST 的 L7 重试后返回 503 且后端只写 1 次；两种配置 GET 均保留一次重新尝试。只测合成写入计数和回环 HTTP，不测真实订单、客户端重试或网络失联。

**清理**　各次隔离源检出、二进制和对象文件、构建及运行日志、配置与临时目录均删除；代理和 Python 伺服线程关闭，无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/haproxy-http-retry-method/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/92989962e3a9c7d9e94c7922ecb9d368c44ac8c6)

## 2026-12-05 · HdrHistogram 合并实例延迟分布

**选题理由**　同步 main、检查 Prometheus 原生桶、JFR 和业务 Timer，补只上报各副本 P95 无法恢复全量百分位时的 Java 编码与实测。参考 [HdrHistogram 官方仓库](https://github.com/HdrHistogram/HdrHistogram) 和 [2.2.1 API](https://www.javadoc.io/doc/org.hdrhistogram/HdrHistogram/2.2.1/org/HdrHistogram/AbstractHistogram.html)。

**实测**　Debian 13 x86_64、OpenJDK 21、HdrHistogram 2.2.1。执行 `timeout 65 sh labs/hdrhistogram-replica-percentile/verify.sh`、脚本语法和差异检查。真实压缩编码和解码合并 1000 条 10 ms 与 10 条 500 ms；副本 P95 直接平均错误是 255 ms，合并的 1010 样本 P95=10 ms，P99.9=500 ms，慢请求仍有 10 条。合成耗时，不测生产压测、上报网络或 Prometheus。

**清理**　临时下载 JAR 和父目录已移除，记录仅在 JVM 内存；无容器、镜像或共享缓存改动。 [运行教程](../labs/hdrhistogram-replica-percentile/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ad301157056af1ef303a718fb9b76c7d98ef4dd1)

## 2026-12-05 · JDK ThreadMXBean 订单与库存锁等待环

**选题理由**　同步 main，查看 JFR monitor 竞争、虚拟线程固定及并发实验；补平台线程持有可独占同步器时，monitor-only 漏报和一致锁顺序的对照。依据 [Java 21 ThreadMXBean](https://docs.oracle.com/en/java/javase/21/docs/api/java.management/java/lang/management/ThreadMXBean.html) 和 [ReentrantLock](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/locks/ReentrantLock.html)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。运行 `timeout 20 java labs/jdk-order-stock-lock-cycle/Verify.java` 两次及差异检查。真实两个平台线程各持一把 ReentrantLock 形成等待环，monitor-only 没发现，完整检测返回两 ID，所等锁持有者互相对应。只中断示例线程，修复统一顺序后两个合成更新完成。未测生产 JVM、数据库锁、分布式或虚拟线程。

**清理**　四个工作线程均退出，源码模式无 .class 或 JAR，未使用容器、镜像或共享缓存。 [运行教程](../labs/jdk-order-stock-lock-cycle/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8122b3842f3004bf8e3d5d6c3034e43bdb4facfe)

## 2026-12-07 · Redis Streams 多消费组确认裁剪

**选题理由**　同步 main，查看 Redis 7.4 历史裁剪、消息接管和 Valkey 库存去重。补库存先确认、通知待重读时两组确认如何影响正文的实验，不重复接管教程。参考 [XTRIM](https://redis.io/docs/latest/commands/xtrim/) 和 [XREADGROUP](https://redis.io/docs/latest/commands/xreadgroup/)，官方 [Redis 8.4.9 源码](https://github.com/redis/redis/tree/8.4.9) 和 [发行校验值](https://github.com/redis/redis-hashes/blob/master/README)。

**实测**　Debian 13 x86_64、GCC 14.2.0、Python 3.12.16、实际 Redis 8.4.9 和同版 CLI。执行 `JOBS=4 timeout -k 12s 360s bash labs/redis-stream-trim-acks/verify.sh`。两组都确认了第一条，只有库存组确认了第二条。首次精确裁剪 `ACKED` 删除 1 条、通知仍能读到订单 102 正文，补确认后再删 1 条；`KEEPREF` 删除 2 条且订单 102 待确认记录没有正文；`DELREF` 删除 2 条且订单 102 不在通知待确认列表。核对两组 ID、实际重读和删除计数。未测试生产实例、真实通知、集群、近似裁剪或吞吐。

**清理**　回环 Redis 进程已退出，官方源码包、编译对象与二进制、日志及专用临时父目录已删除，JAR 基线为 0 且未新增；无容器、镜像或共享缓存改动。 [运行教程](../labs/redis-stream-trim-acks/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e3815cc19a06457b0c12e3196d71af1947ad6cd6)

## 2026-12-07 · JDK 有界订单导出线程池

**选题理由**　同步 main，查看 Resilience4j 有界报价隔离、JDK 定时任务替换和 JVM 锁实验。补未引入治理库时接口线程被转去执行导出，以及池停止后提交不抛异常也未完成的对照。参考 [JDK 21 ThreadPoolExecutor](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.html)、[CallerRunsPolicy](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.CallerRunsPolicy.html) 和 [AbortPolicy](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.AbortPolicy.html)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。执行 `timeout 15s java labs/jdk-bounded-order-export/Verify.java`，初版独立目录 3 次及移入仓库后 1 次通过。一 worker 加一等待位，第三单在 CallerRunsPolicy 下转到提交线程并在 submit 返回前完成，关闭时提交只返回未完成 Future；AbortPolicy 两次都直接拒绝且任务未执行。放行前两单后均由专用 worker 完成。未启动实际 HTTP 服务、未测持久队列或真实导出。

**清理**　等待并关闭两个本次线程池，取消停机时留下的未完成 Future，Java 源码模式无 .class 或 JAR；无容器、镜像或共享缓存改动。 [运行教程](../labs/jdk-bounded-order-export/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a29ae568540dca6e8cbc92cc0a5d07cb7a808b75)

## 2026-12-07 · SQLite 类目路径发布检查

**选题理由**　同步 main，已有 SQLite 延迟外键处理包裹引用以及商品类目近似匹配，但父记录都存在也可能互相指向。本轮补商品类目审计，区分缺父级、环和遍历限制。参考 [SQLite WITH](https://sqlite.org/lang_with.html)、[窗口函数](https://sqlite.org/windowfunctions.html) 和 [字符串函数](https://sqlite.org/lang_corefunc.html)。

**实测**　Debian 13 x86_64、Python 3.12.16、真实 SQLite 3.53.1。执行 `timeout 15s python3 -B labs/sqlite-category-path-audit/verify.py`。11 个合成类目中 1 个缺父级，4 个在环上或走向环，低深度返回 depth_limit。审计不过时不写正式目录，保留原数据；修复并重新检查后发布 11 个，核对「商城 / 潮玩 / 盲盒 / 系列」。不测并发导入、规模和搜索索引联动。

**清理**　内存连接显式关闭；无数据库文件、Python 字节码、JAR、镜像或共享依赖缓存改动。 [运行教程](../labs/sqlite-category-path-audit/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/17e43c10005ec8aea5c83a0bd426f3f689b89bef)

## 2026-12-07 · Node.js TextDecoderStream 运单 UTF-8 清单

**选题理由**　同步 main，现有 Node Streams 讨论导出背压，Netty 讨论协议分帧，未覆盖 UTF-8 字符跨字节块与整批保留旧值。参考 [Node.js TextDecoderStream](https://nodejs.org/docs/latest-v24.x/api/webstreams.html#class-textdecoderstream) 和 [WHATWG 编码标准](https://encoding.spec.whatwg.org/#interface-textdecoderstream)。

**实测**　Debian 13 x86_64、Node.js 24.22.3。执行 `node --check labs/node-shipment-utf8-stream/verify.mjs` 与 `timeout 15s node labs/node-shipment-utf8-stream/verify.mjs`，独立两次和仓库内一次通过。使用真实 Web Streams 和严格解码，92 个两块分界及逐字节输入均保留中文、表情、带零的两个运单号；普通逐块解码会产生替代字符。合法首行后的截断、内部损坏和数字 ID 各被拒绝，旧批次不变。未测线上 HTTP、数据库事务或性能。

**清理**　本机测试只分配内存流和结果，无生成文件、Node 依赖安装、JAR、容器或镜像。候选目录已移入隔离检出、不留其他副本。 [运行教程](../labs/node-shipment-utf8-stream/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d7128044a415519d6ded0e3027e2a40175043820)

## 2026-12-07 · HTTPX 运单 POST 的 302 与 307

**选题理由**　同步 main，检查 HTTPX 下载预算、连接生命周期、curl 安全下载和 HAProxy 重试。补应用写请求被重定向时，第二跳实际收到的方法、运单正文和授权头。参考 [HTTPX 重定向](https://www.python-httpx.org/compatibility/#redirects)、[HTTPX 0.28.1 源码](https://github.com/encode/httpx/blob/0.28.1/httpx/_client.py) 与 [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.4)。

**实测**　Debian 13 x86_64、CPython 3.12.16、HTTPX 0.28.1、httpcore 1.0.9；预装及独立环境均执行 `timeout 15s python3 -B labs/httpx-shipment-redirect-contract/verify.py` 对应示例入口。两个真实回环 HTTP 地址查证：默认 307 不发第二跳，同源 302 改 GET 且无正文，同源 307 保留 POST、正文和测试授权头，异源 307 保留 POST 和正文但不带授权头。无真实凭据、订单、TLS、代理或线上接口。

**清理**　两端 HTTP 服务、线程和客户端关闭，独立 venv 及本次安装依赖已删，安装使用 --no-cache-dir；未生成 Python 缓存、JAR、容器或镜像。 [运行教程](../labs/httpx-shipment-redirect-contract/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bea454a97dd3b8d617055ac2240b3d48a2a75ff8)

## 2026-12-07 · PostgreSQL 扣库存行锁超时与回滚

**选题理由**　同步 main，已有 PostgreSQL 报表 advisory lock、Psycopg 批次错误和 MySQL 任务跳锁，但未核对库存行等待预算、失败事务以及新事务重做后的库存和流水。参考 [PostgreSQL 17 连接选项](https://www.postgresql.org/docs/17/runtime-config-client.html)、[错误码](https://www.postgresql.org/docs/17/errcodes-appendix.html)、[ROLLBACK](https://www.postgresql.org/docs/17/sql-rollback.html) 与 [Zonky 发行包](https://github.com/zonkyio/embedded-postgres-binaries)。

**实测**　Debian 13 x86_64、Python 3.12.16、Psycopg 3.3.2，核对 Maven 发行包校验值后实跑 PostgreSQL 17.8。执行 `timeout -k 12s 120s sh labs/postgres-stock-lock-timeout/verify.sh`、脚本语法及差异检查。起始 10；持锁连接扣 3 未提交。第二连接得到 55P03，下一语句得到 25P02，回滚后预写流水为 0；独立语句超时 57014。第一连接提交后库存 7，第二连接新事务提交后为 5 且一条流水，第三连接分别核对。中途曾修正启动脚本 Path.open 不支持 opener，修正后两次联调通过。未测 JDBC 连接池、死锁或线上库存。

**清理**　第一失败及后续通过轮的发行 JAR、解包、驱动临时目录和日志均清理；成功轮的 PostgreSQL 服务、数据目录、一次性口令文件和临时父目录已清理。无容器、镜像或共享依赖缓存改动。 [运行教程](../labs/postgres-stock-lock-timeout/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0172c3c78e6c2e97a0671a3449d76aa367d59657)

## 2026-12-07 · PyArrow Hive 目录中的仓库编码

**选题理由**　同步 main，检查既有 PyArrow 对账文件类型、DuckDB 按名合并和 Delta Lake。补仓库编码来自目录时的类型推断与缺分区键，而非重复 CSV 内容字段的精度实验。参考 [HivePartitioning](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.HivePartitioning.html)、[partitioning](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.partitioning.html) 与 [dataset](https://arrow.apache.org/docs/python/generated/pyarrow.dataset.dataset.html)。

**实测**　Debian 13 x86_64、Python 3.12.16、真实 PyArrow 26.0.1。执行 `timeout -k 10s 90s sh labs/arrow-hive-warehouse-key/verify.sh`，三份实际 Parquet。自动推断 int32 后数字 42 汇总 3790 分，显式字符串后 000042 为 1190 分、42 为 2600 分。缺仓库的旧文件保留 NULL、金额 500 分。首次断言发现缺键目录仍可出现在分区候选列表，修正区分候选与扫描结果后两次通过。未使用对象存储、生产报表或压测。

**清理**　失败和通过轮均删除临时 wheel 安装目录、三个生成文件和父目录；使用 --no-cache-dir，不改共享依赖，无 JAR、容器或镜像。 [运行教程](../labs/arrow-hive-warehouse-key/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e89bdbe3a8e5f2edda7a233f32a8d377cef34044)

## 2026-12-07 · JDK BigDecimal 付款回调重投

**选题理由**　已有 Avro 金额、报表定点读取及 Go 优惠分摊，补 Java 入账边界如何区分同一金额的不同写法、真实金额改变和分币以下错误。参考 [JDK BigDecimal](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html) 与 [RoundingMode](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/RoundingMode.html)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。三次 `timeout 15s java labs/jdk-decimal-callback-replay/Verify.java` 通过。19.9 与 19.9000 原始 equals 不等但数值相同，规范为分后同事件重投不落第二笔；19.91 或同事件错订单判冲突，19.901、错币种与科学计数格式不入账。两渠道/三合法事件总金额 59.70，旧记录未改。实测为单 JVM 合成数据，不测真实付款、数据库、验签或并发。

**清理**　Java 源码模式没有生成 .class、JAR、依赖或容器镜像，隔离检出外没有产物。 [运行教程](../labs/jdk-decimal-callback-replay/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f64a0bc7ffc92c4e0c5606f12c2c3cf9f822dae8)

## 2026-12-07 · PostgreSQL 并发构建运单唯一索引

**选题理由**　已有 PostgreSQL 行锁和报表锁、SQLite 按状态唯一约束，补发布门禁不能把已有同名的无效索引当成功。查阅 [CREATE INDEX](https://www.postgresql.org/docs/17/sql-createindex.html)、[pg_index](https://www.postgresql.org/docs/17/catalog-pg-index.html) 和 [DROP INDEX](https://www.postgresql.org/docs/17/sql-dropindex.html)。

**实测**　Debian 13 x86_64、Python 3.12.16、Psycopg 3.3.2、真实 PostgreSQL 17.8。执行 `timeout -k 10s 120s sh labs/postgres-concurrent-shipment-index/verify.sh` 对应的独立候选脚本，同版制品及校验值。已有重复返回 23505，系统目录两标志 false，同名 IF NOT EXISTS 仍 false；修复测试数据、移除失败对象重建后两标志 true，同商家重复被拒，其他商家仍能用原运单号。未测试线上热写、迁移框架或大表耗时。

**清理**　回环服务已退出，发行 JAR、驱动、解包、配置、日志、数据和临时父目录已精确清理，无容器、镜像或共享缓存改动。 [运行教程](../labs/postgres-concurrent-shipment-index/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cc48e3b76b73972b728b76a85b5d06ba508d6610)

## 2026-12-07 · NGINX 公开介绍旧缓存与实时库存

**选题理由**　已有版本化缓存键与冷填充锁，补上游 503 时公开介绍允许降级但库存必须暴露失败。参考 [NGINX 代理旧缓存](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_use_stale) 和 [缓存状态](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#var_upstream_cache_status)。

**实测**　Debian 13 x86_64、GCC 14.2.0、Python 3.12.16，从官方源码构建真实 NGINX 1.28.0。执行 `JOBS=4 timeout -k 10s 145s sh labs/nginx-catalog-stale-stock/verify.sh` 对应独立候选脚本，配置 `-t` 通过。回环 HTTP 中先 MISS/HIT；上游已 503 且缓存过期，介绍响应 200/STALE v1 而库存返回 503、不提供旧 7 件。上游恢复返回 EXPIRED v2 后 HIT，库存返回实时 2 件。未测 Ingress、CDN、生产流量或硬性陈旧上限。

**清理**　只退出本轮 NGINX、上游和本地 HTTP 连接；源码包、对象、二进制、构建日志、缓存文件及临时目录删除，无 JAR、容器、镜像或共享缓存改动。 [运行教程](../labs/nginx-catalog-stale-stock/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d1e08b8defebb44a396de7cf2dba804dc0c6007)

## 2026-12-07 · Memcached 优惠活动缓存 30 天边界

**选题理由**　已有 Memcached CAS 库存并发，补缓存协议相对与绝对过期参数混用导致“写成功却立即未命中”。参考 [基本协议](https://docs.memcached.org/protocols/basic/) 和 [Meta 协议](https://docs.memcached.org/protocols/meta/)。

**实测**　Debian 13 x86_64、GCC 14.2.0、Python 3.12.16、校验后本机构建 Memcached 1.6.46、libevent 2.1.13、pkgconf 3.0.11。执行 `timeout -k 12s 200s bash labs/memcached-coupon-expiry/verify.sh` 对应的独立候选脚本。用真实回环文本连接确认 2592000 返回约 30 天 TTL；2592001 与错误填写的 3888000 都 STORED 后未命中；服务器当前 Unix 秒加 3888000 后可读取 rule 且剩余 TTL 3888000。未测试 Java 客户端、缓存逐出或真实活动。

**清理**　关停专用 Memcached，源码归档、源码树、构建对象、可执行文件、日志及专用父目录已删。无 JAR、镜像、容器或共享缓存改动。 [运行教程](../labs/memcached-coupon-expiry/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0e2d3839cef0467e68b7d30e9be1545552b0ddf3)

## 2026-12-07 · Apache Avro 运单字段分步改名

**选题理由**　已有 Avro 枚举默认值和 Registry 新增列兼容，补重命名时的方向性与空默认值隐性丢主键。参考 [Aliases](https://avro.apache.org/docs/1.12.0/specification/#aliases)、[Schema resolution](https://avro.apache.org/docs/1.12.0/specification/#schema-resolution) 和 [Apache Avro Java](https://github.com/apache/avro)。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1、Avro Java 1.12.2。运行 `timeout -k 8s 90s sh labs/avro-shipment-field-rename/verify.sh` 对应独立候选脚本。实际编码/解码两代二进制样本：带旧名别名的新 reader 保留 000021；未修改旧 reader 读新失败；保留旧应用字段的桥接 reader 加新名别名，两代消息均保留 000021；只有默认空串的新 reader 在解码旧事件时丢 ID。仓库字段稳定。未联调 Broker、Registry、真实发布或其他语言解析器。

**清理**　临时 JAR 下载目录已删；源码模式未在检出留下类文件或生成 JAR，未用容器、镜像或共享缓存。 [运行教程](../labs/avro-shipment-field-rename/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48dfb269ac2e8f93f89b8450c02479e442e6a57c)

## 2026-12-07 · Redis Streams 未投递与待确认积压

**选题理由**　已有 8.4.9 多组裁剪与 Valkey 接管，补 Redis 7.4 系列的运行监控，区分新组还未读取与已投递待确认。参考 [XINFO GROUPS](https://redis.io/docs/latest/commands/xinfo-groups/)、[XGROUP CREATE](https://redis.io/docs/latest/commands/xgroup-create/) 与 [XPENDING](https://redis.io/docs/latest/commands/xpending/)。

**实测**　Debian 13 x86_64、GCC 14.2.0、Python 3.12.16、校验官方源码并构建 Redis 7.4.2 与同版 CLI。执行 `JOBS=4 timeout -k 10s 190s bash labs/redis-stream-group-lag/verify.sh` 对应独立候选脚本。从头建组初始 lag/pending=3/0，拉两条变 1/2，确认变 1/0，最后回到 0/0；从尾建组会略过三条历史，首次追加后实际 lag=NULL，修正原以为会读到 1 的断言，再拉取只得到第四条。任意中间起点初始 lag=NULL，拉到最后后恢复为 0、仍有两条待确认。未测真实消息消费、监控部署或生产数据。

**清理**　两次运行均停止回环 Redis，归档、源码、编译制品、日志和专用临时目录均已删除；无 JAR、容器、镜像或共享依赖缓存改动。 [运行教程](../labs/redis-stream-group-lag/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e242b6bf628869985924fb00b738f4d1a954aa2e)

## 2026-12-07 · JDK 共享报价的单请求超时

**选题理由**　仓库已有进程内回源合并、队列拒绝与 Go 调用方取消，补 Java CompletableFuture 的超时方法会修改同一实例这一差异。参考 [JDK CompletableFuture](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) 及其 orTimeout、copy 契约。

**实测**　Debian 13 x86_64、OpenJDK 21.0.13.1。执行 `timeout 12s java labs/jdk-shared-quote-deadline/Verify.java`，独立三次及放入仓库后一次通过。直接 orTimeout 返回同一对象、两方均超时，后到报价不再能完成共享结果；副本超时及另一副本取消独立，仍能交付 SKU-42、1190 分、版本 28。真实 JDK 语义，合成报价，不测真实网络、锁、缓存或负载。

**清理**　仅源码模式，运行进程退出，无 .class、JAR、依赖、容器、镜像或其他生成物。候选目录已移入独立检出。 [运行教程](../labs/jdk-shared-quote-deadline/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3bc2d8bf7a200334ec7e25d0c22b3fe6f413dd8c)

## 2026-12-07｜NGINX：响应头宽限不等于 HTTP 503 回退窗口

- 选题：旧例程只核对恢复，不核对故障持续到超出宽限时的状态。[官方指令说明](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_use_stale)说明指令优先；[1.28.0 源码](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_upstream.c)分开处理错误响应与连接错误。例程 [NGINX 旧缓存宽限](../labs/nginx-catalog-stale-deadline/README.md)，[提交 3867e535b7b4f62767887281668f0866395a6732](https://github.com/mengxiangsama/middleware-component-lab/commit/3867e535b7b4f62767887281668f0866395a6732)。
- 实测：OpenAI 托管 Debian 13 x86_64，官方源码 NGINX 1.28.0、GCC 14、Python 3.12.16；运行 `JOBS=8 sh labs/nginx-catalog-stale-deadline/verify.sh`。源站 `max-age=3, stale-if-error=7`，真实代理到回环 HTTP。首次假设只用头部也能回退源站 503，实测断言失败；看源码后改为三路对照重测。4.51 秒：仅头部遇 503 返回 503 EXPIRED，指令与断开路线都 200 STALE。12.00 秒：指令仍送 v1，断开路线返回 502 EXPIRED，仅头部遇 503 仍 503。库存故障时保持 503，恢复后介绍全为 v2、库存 2，三类源站计数 8/4/4。未测第二上游、CDN 或生产环境。
- 清理：两次均停止临时代理和源站，删除本轮源码包、编译产物、配置、缓存和日志；空临时目录已移除。JAR 基线 0，未生成 JAR、没有 Docker 镜像或共享缓存改动。

## 2026-12-07｜SQLite：按 RETURNING 行号重查触发器计算后的件数

- 选题：主目录已有延迟外键的提交示例，未验证 AFTER 触发器对返回数据与已落盘值的区别。[SQLite 官方限制](https://sqlite.org/lang_returning.html#limitations_and_caveats)及[官方测试](https://github.com/sqlite/sqlite/blob/master/test/returning1.test)。示例 [发货件数与 outbox](../labs/sqlite-returning-trigger-outbox/README.md)，[提交 ef72354201ad775bcc6fc70bb12fefd231984f82](https://github.com/mengxiangsama/middleware-component-lab/commit/ef72354201ad775bcc6fc70bb12fefd231984f82)。
- 实测：托管 Debian 13 x86_64、Python 3.12.16、SQLite 3.53.1，运行 `python3 -B labs/sqlite-returning-trigger-outbox/verify.py`。实际触发器把 3 包×4 件写成 12，但 RETURNING 的件数为 0；直接用它写待发记录后得到明细 12/事件 0，事务内重查、再写 outbox 得到 12/12。独立读连接在每次提交前均看不到事件，提交后核对运单与 SKU 前导零、件数和外键。没有测试实际投递和生产数据库。
- 清理：两种候选测试的本轮临时数据库及目录均删除，未生成 JAR、镜像和共享缓存。

## 2026-12-07｜Kafka：未结束的事务挡住同分区后续普通订单

- 选题：已有实验测最终提交和中止的过滤，未在事务未结束时对照真实高水位和最后稳定偏移量。参见 [Kafka 消费者配置](https://kafka.apache.org/44/configuration/consumer-configs/#isolation.level)、[KRaft 快速启动](https://kafka.apache.org/44/getting-started/quickstart/)和[官方源码](https://github.com/apache/kafka/tree/4.4.0)。[例程](../labs/kafka-open-transaction-visibility/README.md)，[提交 aeb15d5185292a6077e929c5d98c6a0f42b751bb](https://github.com/mengxiangsama/middleware-component-lab/commit/aeb15d5185292a6077e929c5d98c6a0f42b751bb)。
- 实测：托管 Debian 13 x86_64，OpenJDK 21、Apache Kafka 4.4.0 二进制与同版 Java Client；`sh labs/kafka-open-transaction-visibility/verify.sh` 下载后核对官方 SHA-512，启动回环独立 KRaft，写入前核对集群 ID。打开事务时西仓高水位 3、稳定偏移 1，位点 2 的 west-102 已写但未交付，东仓仍能读；主动中止后西仓位置推进到 4，后续 west-102 交付，事务内 west-101 不交付。仅单节点两分区、无故障注入、无外部数据库、无生产环境。
- 清理：只停止本轮 broker，校验脚本删除本轮分发包、解包 JAR、日志与 KRaft 数据根目录；无镜像、共享 Maven 缓存或系统环境变更。

## 2026-12-07｜Go CSV：延迟写入时保留各条运单快照

- 选题：现有 Go CSV 用法只计数不留行，补齐缓冲到批量写入或入队的所有权场景。[标准库 Reader](https://pkg.go.dev/encoding/csv#Reader) · [Go 1.26.2 Reader 实现](https://go.googlesource.com/go/+/refs/tags/go1.26.2/src/encoding/csv/reader.go)。[示例](../labs/go-csv-shipment-row-reuse/README.md)，[提交 2f2a26a04d447c453e15987d922dc018feb4aa67](https://github.com/mengxiangsama/middleware-component-lab/commit/2f2a26a04d447c453e15987d922dc018feb4aa67)。
- 实测：托管 Debian 13 x86_64，从 Go 官方下载 `go1.26.2.linux-amd64.tar.gz` 并核对官方 SHA-256，隔离且禁用依赖网络，运行 `go test -count=3 -v ./verify_test.go` 并另跑一次。真实 `encoding/csv` 开启复用后直接保留每行，三个运单都变成 `000017`；关闭或复制后各种字段保留，修改第一行不串改第二行；后续坏行缺列返回 `ErrFieldCount` 且无半批。不覆盖实际 DB、并发和内存基准。
- 清理：删除本轮下载的 Go 工具包、解包目录、独立编译缓存和 Go 临时目录；无 JAR、镜像和共享缓存改动。

## 2026-12-07｜JDK HttpClient：面单响应头与完整响应体的不同期限

- 选题：仓库有重试预算/其他 HTTP 客户端的下载实验，缺 JDK 21 收到头部后仍等响应体及业务回执核对。[官方 BodyHandlers](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpResponse.BodyHandlers.html#ofInputStream())、[客户端源码](https://github.com/openjdk/jdk21u/tree/master/src/java.net.http)。[面单下载例程](../labs/jdk-http-label-body-budget/README.md)，[提交 6546311526229570aae51aa498a9b2ee42b35dd3](https://github.com/mengxiangsama/middleware-component-lab/commit/6546311526229570aae51aa498a9b2ee42b35dd3)。
- 实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1，运行 `java --add-modules jdk.httpserver labs/jdk-http-label-body-budget/Verify.java`。实际回环 HTTP/1.1；`ofInputStream` 先取得 200 和首字节，1200 ms 请求预算之后依然在读，解除闸门才到齐；等待完整缓冲的业务预算到期则取消，不使用部分内容。完整但运单错的 200 拒绝；有效数据接受 `label:000031:000042`。最终版本重跑两次。未验证 HTTPS、HTTP/2、真实远端取消和大响应缓冲。
- 清理：所有本轮 HTTP 源站、客户端及 Java 虚拟线程关闭；源码模式不生成磁盘 class/JAR，未新增镜像和共享依赖。

## 2026-12-07｜Core NATS：排空订阅不等于应用线程池完成

- 选题：已有 Core NATS 请求应答和存储篇，缺已到本地 Dispatcher 的消息在下线时的边界。[NATS 官方文档](https://docs.nats.io/learn/) · [JNATS 2.27.0 drain](https://github.com/nats-io/nats.java/blob/2.27.0/src/main/java/io/nats/client/Consumer.java)。[例程](../labs/nats-dispatcher-drain/README.md)，[提交 a4f32731cc7676244203e86846e09dd9a9415baa](https://github.com/mengxiangsama/middleware-component-lab/commit/a4f32731cc7676244203e86846e09dd9a9415baa)。
- 实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1、NATS Server 2.11.8 官方二进制（按官方 SHA-256 校验）、JNATS 2.27.0。设置 `NATS_SERVER`、`JNATS_JAR` 后运行 `sh labs/nats-dispatcher-drain/verify.sh`，最终版本三个独立实例重复通过。保持第一条回调阻塞，确认 2 条本地排队；直接关闭只有 000031 开始，排空完成 000031/000032/000033；若回调转交执行器，排空成功时 000034 仍未完成，须另等应用。仅 Core NATS 单节点，无持久化、真实订单或外部数据库。
- 清理：仅停止各轮回环 broker 和 Java 客户端，删除本轮官方压缩档、解包、临时 JAR、查阅的源码副本、日志与进程端口文件。未触及镜像及共享缓存。

## 2026-12-07｜Lucene：只改排序价格不会更新搜索过滤和展示

- 选题：已有 Lucene 库存刷新示例，未对照同一业务价格有三种字段表达时的结果。[官方 IndexWriter](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/index/IndexWriter.html) · [NumericDocValuesField](https://lucene.apache.org/core/9_12_3/core/org/apache/lucene/document/NumericDocValuesField.html) · [例程](../labs/lucene-price-representation-update/README.md) · [提交 9995bb5c0fadd6479f4033f8bb4cacb50d8ddaed](https://github.com/mengxiangsama/middleware-component-lab/commit/9995bb5c0fadd6479f4033f8bb4cacb50d8ddaed)。
- 实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Lucene 9.12.3 Maven Central jar（核对仓库 SHA-1），`java -cp /path/to/lucene-core-9.12.3.jar labs/lucene-price-representation-update/Verify.java` 用真实 Lucene 内存索引。只更新排序列后 SKU 000042 以 200 分排首，但展示 700、300 分以内未命中；按 SKU 完整替换后排序、展示均为 200，仅该 SKU 命中 300 分以内。每次都刷新 NRT 搜索视图，检查完整两行及唯一 SKU。本例不涉及服务、持久化恢复或生产系统。
- 清理：关闭本轮搜索器、索引器与内存目录，删除本轮下载的 jar、校验文件和依赖临时目录；无镜像或共享缓存改动。

## 2026-12-07｜ClickHouse：四位价格报表先补起点前最近一笔

- 选题：只在查询时段内跑 `lagInFrame` 会丢失第一笔前价。已有商品版本与价格匹配教程没有核对该窗口和相同毫秒。[ClickHouse lagInFrame](https://clickhouse.com/docs/reference/functions/window-functions/lagInFrame) · [Decimal](https://clickhouse.com/docs/sql-reference/data-types/decimal) · [chDB](https://github.com/chdb-io/chdb)。[例程](../labs/clickhouse-price-window-predecessor/README.md)，[提交 c9c6d7e564f512e118c272c46e9b9ca2da93ac6c](https://github.com/mengxiangsama/middleware-component-lab/commit/c9c6d7e564f512e118c272c46e9b9ca2da93ac6c)。
- 实测：OpenAI 托管 Debian 13 x86_64、Python 3.12.16、chDB 4.5.1 与 chdb-core 26.11.1，实际 `version()` 为 26.11.1.1。运行 `sh labs/clickhouse-price-window-predecessor/verify.sh`。直接过滤使 SKU 000042 的第一笔缺前价；补入前值 12.3401 后对 12.3499 得 0.0098，同毫秒按序号再得 0.0050，随后降 -0.0049，不变行 0.0000；另一 SKU 无前值保持 NULL；排除 10:00 的样本。仅嵌入式 MergeTree 合成事件，不推断生产引擎版本、分布式成本或仪表盘状态。
- 清理：两次真实运行各自关闭 chDB 会话并删除本轮依赖解包、临时本地数据库、目录及下载；pip 禁用持久缓存，无 JAR 或镜像。

## 2026-12-07｜JDK ProcessBuilder：等待子进程前安排 stdout 与 stderr

- 选题：已有 Python 导出任务组超时用法，补充 Java 不消费子进程诊断管道导致等待、及日志与 CSV 分流。[JDK Process 官方管道约束](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Process.html) · [重定向](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/ProcessBuilder.html) · [例程](../labs/jdk-shipment-process-pipes/README.md) · [提交 401ed463e4b8c1e4226f413a57e85f84a5e96ddd](https://github.com/mengxiangsama/middleware-component-lab/commit/401ed463e4b8c1e4226f413a57e85f84a5e96ddd)。
- 实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1，`f=labs/jdk-shipment-process-pipes/Verify.java; java "$f" "$f"` 使用四个受控 JDK 子进程。未消费管道的一次在子进程准备写诊断后 700ms 仍未退出；分别重定向时输出确为运单 000031/货号 000042/2 件并另存 1 MiB 日志；合并输出退出 0 仍拒绝；输出正确但退出 7 仍拒绝。只验证已知直接子进程及临时业务文件，未发布正式文件或测进程树。
- 清理：回收当前 4 个子进程，删除对应临时 CSV、日志及状态文件；无 JAR、镜像及共享缓存更改。

## 2026-12-07｜Redis Hash：改数量时保存活动条目的原到期时间

- 选题：已有购物车 Hash 数量用法，未核对对字段 TTL 的副作用。[Redis HSETEX](https://redis.io/docs/latest/commands/hsetex/) · [HEXPIRE](https://redis.io/docs/latest/commands/hexpire/) · [HPEXPIRETIME](https://redis.io/docs/latest/commands/hpexpiretime/)。[例程](../labs/redis-cart-field-expiry/README.md)，[提交 c5d7bc278718c04f32253dd953ee52e4cb18e441](https://github.com/mengxiangsama/middleware-component-lab/commit/c5d7bc278718c04f32253dd953ee52e4cb18e441)。
- 实测：托管 Debian 13 x86_64，GCC 14、Python 3.12.16，Redis 8.4.9 官方源码/CLI，核对源码包 SHA-256。`JOBS=8 bash labs/redis-cart-field-expiry/verify.sh`；初测 Unix Socket 被云端拒绝，后续修正独立构建与 INFO 读取，最终真实本机 Redis 通过且写前核对 PID。HSET 后字段到期 -1，HSETEX FXX KEEPTTL 与 HINCRBY 保持原绝对毫秒值，两字段随时间移除而普通条目保留，过期后 FXX 返回 0。未测库存和集群逻辑。
- 清理：失败与成功测试均停止本轮 Redis、删除本轮源码包、解包与编译物及临时工作区。无 JAR/镜像/共享缓存改动。

## 2026-12-07｜OpenTelemetry：在同一工作线程保留各自的父链路

- 选题：之前覆盖 HTTP 与批量 Span 链接，未覆盖 Java 本地线程池复用。[OpenTelemetry Java Context](https://opentelemetry.io/docs/languages/java/api/#context) · [正式实现](https://github.com/open-telemetry/opentelemetry-java/blob/v1.68.0/context/src/main/java/io/opentelemetry/context/Context.java) · [例程](../labs/otel-executor-shipment-context/README.md) · [提交 1ef356fe549e0225cfa4acacf8a25dcdf533336b](https://github.com/mengxiangsama/middleware-component-lab/commit/1ef356fe549e0225cfa4acacf8a25dcdf533336b)。
- 实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1、OpenTelemetry Java 1.68.0，`sh labs/otel-executor-shipment-context/verify.sh`。最初漏引 SDK 类位置和 common JAR，并遇下载超时，补全依赖重跑通过。真实 SDK 导出 5 个 Span：原始执行器的任务新根 trace；包装后同一线程上从两个已退出 Scope 分别传播正确 Trace ID 和直接父 Span ID；第二笔异常后普通探针无有效残留上下文。未测试自动插桩、Collector 或网络传播。
- 清理：执行器与 SDK 已关闭；各次临时 JAR 与依赖目录已删除；未更改系统/共享 Maven 缓存或镜像。

## 2026-12-07｜HAProxy：库存查询队列过期和后端响应超时

- 选题：已有 HAProxy 读写重试用法，缺容量占满与后端已经开始处理的区别。[HAProxy 3.2 配置](https://docs.haproxy.org/3.2/configuration.html) · [v3.2.0 源码](https://github.com/haproxy/haproxy/tree/v3.2.0) · [实际例程](../labs/haproxy-inventory-queue-budget/README.md) · [提交 8e8d53da98cc04f3a6492cb90ee0776c6b4ceabe](https://github.com/mengxiangsama/middleware-component-lab/commit/8e8d53da98cc04f3a6492cb90ee0776c6b4ceabe)。
- 实测：托管 Debian 13 x86_64、GCC 14、HAProxy 3.2.0 按 tag 与源码提交构建、Python 3.12.16。`JOBS=8 sh labs/haproxy-inventory-queue-budget/verify.sh`。首次包装脚本没传临时路径，修正后真实代理与回环源站通过。唯一名额被占后，第二条约 0.502 秒 503、源站未收到；独占名额的另一条约 2.543 秒 504、源站已收到；释放后 200、实际返回库存在 2。禁用重试后验证阶段边界，不推断写业务或生产配置。
- 清理：失败与成功均清理本轮检出、编译物和测试目录，关闭测试代理与源站；无镜像、JAR、共享缓存。

## 2026-12-07｜OpenSSL：区分离线证书验证与服务端实际发送的证书链

- 选题：已有 SNI/有效期篇但没排查中间证书缺发。[openssl verify](https://docs.openssl.org/3.5/man1/openssl-verify/) · [Python SSL](https://docs.python.org/3/library/ssl.html#ssl.SSLContext.load_cert_chain) · [例程](../labs/openssl-label-gateway-chain/README.md) · [提交 594bce82178401327eec0987984521f329b1e09c](https://github.com/mengxiangsama/middleware-component-lab/commit/594bce82178401327eec0987984521f329b1e09c)。
- 实测：托管 Debian 13 x86_64、OpenSSL 3.5.9、Python 3.12.16，`python3 -B labs/openssl-label-gateway-chain/verify.py`。真实本机 TLS，用当轮自签根、中间证书和短期叶子；离线带中间证书 OK，在线仅叶子报错误 20；服务端附正确中间证书后实际收到标签，故意请求错主机名仍拒绝（62）。不触碰真实域名、证书和生产网关。
- 清理：连接与线程退出，移除测试 CA、私钥、证书和专用目录；无 JAR、镜像、共享缓存。

## 2026-12-07｜Go net/http：读完响应体再复用库存探针连接

- 选题：已有连接池等待，缺 Go HTTP/1.1 正文关闭和复用对照。[Go Client.Do](https://pkg.go.dev/net/http#Client.Do) · [httptrace](https://pkg.go.dev/net/http/httptrace#GotConnInfo) · [例程](../labs/go-http-inventory-connection-reuse/README.md) · [提交 409eec6c9e1244c89f9fdc8816a7877138085705](https://github.com/mengxiangsama/middleware-component-lab/commit/409eec6c9e1244c89f9fdc8816a7877138085705)。
- 实测：托管 Debian 13 x86_64、Go 1.26.2 官方工具链 SHA-256 核对，`go test -count=5 -v ./verify_test.go`，实际回环 HTTP/1.1/64 KiB。只读头并关闭组两条 TCP 连接，有界 GET 读完后关闭和 HEAD 组各一条；总计 6 请求/4 连接，逐组核对复用和状态头。未测试 HTTP/2、代理、生产负载或实际库存数。
- 清理：关闭本轮连接和源站，移除本轮 Go 工具包、私有编译缓存和临时目录；无 JAR、镜像、共享缓存。

## 2026-12-07｜Node.js：异步 CPU 工作与文件读取使用同一线程池

- 选题：已有 Worker 字节移交，却未区分异步文件任务和事件循环的资源占用。[Node UV_THREADPOOL_SIZE](https://nodejs.org/api/cli.html#uv_threadpool_sizesize) · [Worker Threads](https://nodejs.org/api/worker_threads.html) · [例程](../labs/node-inventory-libuv-contention/README.md) · [提交 a579abef0ff86333a93a88aea434fa9c6160178b](https://github.com/mengxiangsama/middleware-component-lab/commit/a579abef0ff86333a93a88aea434fa9c6160178b)。
- 实测：托管 Debian 13 x86_64、Node.js v24.22.3，`UV_THREADPOOL_SIZE=1 node labs/node-inventory-libuv-contention/verify.mjs` 三次重复。受控合成 CPU 工作先占唯一线程，事件循环先响应、然后 CPU、之后读文件；相同计算在专用 Worker 同步执行时，文件先读到并匹配原内容，计算结果不变。未测试生产默认并发、性能、真实密码或业务库。
- 清理：各次 Worker、临时目录与库存测试文件退出并删除；无 npm 依赖、JAR、镜像或共享缓存。

## 2026-12-07 · Git archive 按审核提交交付发货接口

- 选题：已有 Git 二分，无固定提交的发货文件交付门禁。[git archive](https://git-scm.com/docs/git-archive) · [export-ignore](https://git-scm.com/docs/gitattributes#_export_ignore)。
- 实测：OpenAI 托管 Debian 13 x86_64，Git 2.56.1、Python 3.12.16；`python3 -B labs/git-archive-shipment-contract/verify.py` 最终版连过 3 次。原标签和只在工作树写属性的 HEAD 都含合成评审文件，发布门禁拒绝；新标签恰好三个常规文件，三份内容字节吻合、运单 000021 保留。旧标签依旧拒绝。只验本机 Git tar，不验托管自动归档或签名。
- 清理：临时仓库及临时工作目录为空后清除；归档流在内存，不产生 tar、JAR、容器或镜像，不动共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d460eef03b37d22b750b963933909a8b0f84c6de) · [运行教程](../labs/git-archive-shipment-contract/README.md)。

## 2026-12-07 · Caddy 发货 CSV 原文和预压缩输出一致性

- 选题：Caddy 已有 TLS 与探针，缺少静态文件更新后仍有旧旁挂 gzip 的对照。[官方 file_server](https://caddyserver.com/docs/caddyfile/directives/file_server) · [v2.11.9 源码](https://github.com/caddyserver/caddy/blob/v2.11.9/modules/caddyhttp/fileserver/staticfiles.go)。
- 实测：OpenAI 托管 Debian 13 x86_64，Python 3.12.16；Caddy 2.11.9 官方 Linux amd64 归档用 SHA-512 校验（先尝试 SHA-256 命令不适用，校验完成前未运行）。`python3 -B labs/caddy-shipment-precompressed/verify.py --caddy /absolute/path/to/caddy` 连跑 3 次均通过。每阶段均 200、含 Vary；改原文后 identity 7 件、gzip 2 件；删旧文件后 gzip 客户端收无压缩 7 件；重建后双方均 7 件且逐字节一致。只验环回 HTTP 单节点与合成导出，不验证 CDN、并发切换或自动压缩。
- 清理：本次 Caddy 进程已等退出，测试 CSV、gzip、日志和 XDG 目录由脚本删除；官方包、二进制、摘要文件与专用目录核对后删除。无 Docker/JAR/共享缓存改动。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/735c71515a8da5f0ae06116698fb13e12b78b25c) · [运行教程](../labs/caddy-shipment-precompressed/README.md)。

## 2026-12-07 · Restic 月结与日报快照的保留预览

- 选题：已有单一系列的历史恢复，同路径日报和月结却可能在默认分组下相互挤掉。[Restic 保留规则](https://restic.readthedocs.io/en/stable/060_forget.html) · [v0.20.0 源文件](https://github.com/restic/restic/blob/v0.20.0/cmd/restic/cmd_forget.go)。
- 实测：OpenAI 托管 Debian 13 x86_64，Restic 0.20.0 官方 Linux amd64 包通过 SHA-256，Python 3.12.16。运行 `python3 -B -u labs/restic-shipment-retention-groups/verify.py /absolute/path/to/restic` 两次通过。真实临时仓库两日报、两月结，默认只保留最新日报；加 tags 分组各留最新；只选月结不触及日报。按完整 ID 恢复并验证月结 11 件、源日报 13 件，四快照仍在。只用 dry-run，不执行实际删除、prune 或远程备份。
- 清理：临时密码、快照仓库、输入、恢复目录、发行包及二进制均删除；禁用共享 Restic 缓存，无容器、镜像或 JAR。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0f5653dd539a1da488f5b084bb3f9d80e7416d8b) · [运行教程](../labs/restic-shipment-retention-groups/README.md)。

## 2026-12-07 · ICU4J 面单标题的 UTF-8 字节和字素边界

- 选题：ICU4J 有排序，缺少面单对接时既限制编码字节又保住可见字符的例子。[字符边界文档](https://unicode-org.github.io/icu/userguide/boundaryanalysis/) · [ICU 79.1](https://github.com/unicode-org/icu/releases/tag/release-79.1)。
- 实测：OpenAI 托管 Debian 13 x86_64，OpenJDK 21.0.13.1、ICU4J 79.1（切换至官方发布 API 下载后按资产 SHA-256 核对）。`java --class-path /absolute/path/to/icu4j-79.1.jar labs/icu4j-shipment-label-byte-limit/LabelPrefix.java` 连跑 3 次。10 字节码点写法拆掉 emoji 簇，字素方法保留 6 字节的仓库；完整组合分别在 20 字节放不下、21 字节刚好、22 字节容纳尾字母。组合重音、零和负预算、未配对代理项均核对。未调用承运商、数据库或打印机。
- 清理：官方下载 JAR/发布元信息与专用目录已删除；源码模式无库内 JAR/class，无容器、镜像或共享缓存修改。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/921156a5862d34d8d0aafa2dfc04bc2be2a6db93) · [运行教程](../labs/icu4j-shipment-label-byte-limit/README.md)。

## 2026-12-07 · Redis 购物车预留身份校验及期限保留

- 选题：已有 Redis 8 的字段 TTL 用法，但字段存在不代表同一次预留；补 Redis 7.4 的业务身份回归。[官方 7.4.2](https://github.com/redis/redis/releases/tag/7.4.2) · [HPEXPIRETIME](https://redis.io/docs/latest/commands/hpexpiretime/) · [HPEXPIREAT](https://redis.io/docs/latest/commands/hpexpireat/)。
- 实测：OpenAI 托管 Debian 13 x86_64、Python 3.12.16、Redis 7.4.2 官方源码归档 SHA-256 核对，GCC 14。运行 `python3 -B -u labs/redis-cart-hold-identity/verify.py --server /absolute/path/to/redis-server --cli /absolute/path/to/redis-cli`，最终版 3 次通过。R1 过期不重建；只校验存在误覆盖 R2 且 TTL 看起来不变；身份校验拒绝两次旧写、新写 1→2 且绝对毫秒期限相同，读回常驻条目不变。异常值和缺 HPEXPIREAT 的本地实验账户均拒绝且不写。不验库存库、支付、故障切换。
- 清理：PID 核对的环回实例已停，临时配置/日志、源包、编译树、二进制及专用目录清完；无 Docker、镜像/JAR、共享缓存修改。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6a2f5f173dbf4b578c2c05631662b7d2bceb9698) · [运行教程](../labs/redis-cart-hold-identity/README.md)。

## 2026-12-07 · Go Scanner 长行与发货报表完整性

- 选题：已有 Go CSV 行复用，不涉及逐行发货数据中长行让读取循环提前停止。[Scanner.Buffer](https://pkg.go.dev/bufio#Scanner.Buffer) · [Scanner.Err](https://pkg.go.dev/bufio#Scanner.Err) · [Go 1.26.2 源码](https://github.com/golang/go/blob/go1.26.2/src/bufio/scan.go)。
- 实测：OpenAI 托管 Debian 13 x86_64，Go 1.26.2 官方发行包 SHA-256 校验。用隔离缓存执行 `GO111MODULE=off go test -count=3 -v`。默认读取到 1 行/2 件后报 token too long；查 Err 及 64 KiB 上限拒绝整批；128 KiB 边界下 3 行/14 件，前导零不变。超过上限、坏 JSON、零件数仍整体拒绝。只验真实 Go 标准库和本地 NDJSON，不测试线上接口或并发上传。
- 清理：逐行文件及测试目录自动清除，官方工具包、解包、编译缓存和临时工作路径已精准删除；无 JAR、镜像或共享依赖修改。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a64dad5fd389b3828ed29a178c571076e9ec5f1b) · [运行教程](../labs/go-scanner-shipment-report/README.md)。

## 2026-12-07 · DuckDB 最新运单修订的显式空值

- 选题：已有 DuckDB 结构演进和注册/首付报表，没有同一订单最新修订明确清空运单号后拒绝复用旧值。[官方聚合文档](https://duckdb.org/docs/stable/sql/functions/aggregates)。
- 实测：OpenAI 托管 Debian 13 x86_64、Python 3.12.16、DuckDB 1.4.4 官方 PyPI wheel。直接执行验证和 `sh labs/duckdb-shipment-cleared-label/verify.sh` 均通过，各跑正反两个导入顺序。普通 arg_max 错留 A 的 000021；arg_max_null 保留修订 2 的 NULL，只有 B 的 000052 可用。区分无历史和已知无号，拒绝重复修订。同为本机内存合成状态，未验生产源或发货。
- 清理：关闭所有内存库，临时安装、下载与临时工作目录已删，pip 不缓存，无 JAR、容器、镜像或共享依赖变更。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9945b4ca23a4b8729bbdcc95180ecd9dddf8f9af) · [运行教程](../labs/duckdb-shipment-cleared-label/README.md)。

## 2026-12-07 · jq 仓区显式关闭与继承配置

- 选题：已有就绪出口门禁，无仓区覆盖 false 不被默认吞掉的例子。[jq 1.7 手册](https://jqlang.org/manual/v1.7/) · [官方测试](https://github.com/jqlang/jq/blob/jq-1.7/tests/jq.test)。
- 实测：OpenAI 托管 Debian 13 x86_64、jq 1.7、Python 3.12.16；`python3 -B labs/jq-warehouse-scan-overrides/verify.py` 连过三次。双默认方向分别对照，naive // 会将明确关闭的东仓错开；has 只在缺字段时继承。null、不合法类型、坏 JSON、重复仓区、多输入均非零且无部分输出。只验证本机渲染，不调用部署或扫码设备。
- 清理：输入输出全经管道和内存，没有配置文件、JAR、镜像、第三方包或共享缓存生成。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/da8c5261530bc274c1bbf05f340fc1857fa7e1ad) · [运行教程](../labs/jq-warehouse-scan-overrides/README.md)。

## 2026-12-07 · SQLite data_version 库存缓存刷新

- 选题：已有 WAL 快照、备份和约束，无本地服务缓存感知外部提交及标记顺序对照。[官方 data_version](https://www.sqlite.org/pragma.html#pragma_data_version) · [隔离](https://www.sqlite.org/isolation.html) · [官方测试](https://github.com/sqlite/sqlite/blob/master/test/dataversion1.test)。
- 实测：OpenAI 托管 Debian 13 x86_64，Python 3.12.16、SQLite 3.53.1，`python3 -B labs/sqlite-inventory-cache-data-version/verify.py` 连过三次。真实 WAL 文件双连接：本连接提交 5 不变标记；另一连接回滚 6 不影响；提交 8 改标记。控制顺序重现先读 8、再写 9、旧数据错标新信号；正确刷新拿到 9。禁止在长事务内复用此缓存，重开连接无条件重建。不验集群或生产。
- 清理：关闭连接，临时主文件/WAL/SHM 和父工作目录已空并删除；无新增依赖、JAR、镜像或共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca083b161c87eaeeac79f56fd2d66637be39fe8e) · [运行教程](../labs/sqlite-inventory-cache-data-version/README.md)。

## 2026-12-07 · OpenSSL 客户端设备证书吊销和网关验收

- 选题：已有服务端证书呈现/信任链和签名，没有退役设备仍处于证书有效期时的撤销验收。[openssl-ca](https://docs.openssl.org/3.5/man1/openssl-ca/) · [OpenSSL 校验选项](https://docs.openssl.org/3.5/man1/openssl-verification-options/)。
- 实测：OpenAI 托管 Debian 13 x86_64，Python 3.12.16、OpenSSL CLI 与 Python 链接均 3.5.9。运行 `python3 -B labs/openssl-scanner-client-revocation/verify.py` 连过三次，真实环回 mTLS 1.2。启用检查后有效客户端获确认，合成退役证书被 23 拒绝；只载入未启用检查时退役证书会过；启用却缺 CRL 时有效证书报 3。未验 OCSP、链路升级、会话恢复或生产。
- 清理：每次只用本轮的一次性 CA，线程/套接字均退出，临时数据、证书、私钥和 CRL 已清，独立目录已空；无 JAR、镜像、出站服务或共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0a8a109969ec5167e88ab9ff4a0ca13307b780d5) · [运行教程](../labs/openssl-scanner-client-revocation/README.md)。

## 2026-12-07 · flock --close 与对账作业子进程继承

- 选题：已有 Python 文件锁重叠/退出回归，未覆盖前台已退出但无关子进程继承锁的实际状态。[util-linux 2.41.5 flock](https://github.com/util-linux/util-linux/blob/v2.41.5/sys-utils/flock.1.adoc) · [实现](https://github.com/util-linux/util-linux/blob/v2.41.5/sys-utils/flock.c)。
- 实测：OpenAI 托管 Debian 13 x86_64、Python 3.12.16、flock 2.41.5。运行 `python3 -B labs/flock-reconcile-child-inheritance/verify.py`，最终版三过。真实子进程继承时，前台已正确写出 8 件但锁冲突仍返回 75；打开 --close 后，前台期间仍 75，前台完而无关助手未退出时返回 0。只验同机临时文件和合成作业，不验 NFS 或真实通知。
- 清理：后台助手发出退出标记，只有本次拥有的进程组和锁；报告、锁及临时目录已清，未操作实际生产锁、JAR、镜像或共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/93549b88bee21ee3435ab3306cedbc41e6b6eae2) · [运行教程](../labs/flock-reconcile-child-inheritance/README.md)。

## 2026-12-07 · Python zipfile 发货归档成员唯一性

- 选题：已有 gzip 完整性及工作簿应用，缺少 ZIP 重打包留下两版同名 CSV 的验收。[Python zipfile](https://docs.python.org/3.12/library/zipfile.html) · [CPython 3.12](https://github.com/python/cpython/blob/3.12/Lib/zipfile/__init__.py)。
- 实测：OpenAI 托管 Debian 13 x86_64、Python 3.12.16，`python3 -B labs/python-zip-shipment-members/verify.py` 三次通过。真实 ZIP 按名返回后版 7 件；分别读成员则确有 2/7 件两版本，严格按全量目录拒绝。合规包两运单 7 件，缺清单/额外成员拒绝。只验合成归档和导入门禁，不连生产。
- 清理：ZIP、测试目录由脚本删除，专用父目录为空；无额外依赖、JAR、容器、镜像或缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6fe3bf3b39d0550012bd40592b30ca766a9cf293) · [运行教程](../labs/python-zip-shipment-members/README.md)。

## 2026-12-07 · JDK 周期库存轮询的暂时失败与恢复

- 选题：原有 JDK 定时任务讲取消后清理队列，不覆盖周期任务异常后静默不再排期。[Java 21 定时执行器](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ScheduledThreadPoolExecutor.html) · [OpenJDK 21 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/ScheduledThreadPoolExecutor.java)。
- 实测：OpenAI 托管 Debian 13 x86_64，OpenJDK 21.0.13.1。运行 `java labs/jdk-periodic-inventory-poll-failure/Poller.java` 连过三次。真实执行器原始命令遇暂时不可用只跑一次、保留 4、同池独立任务成功；显式处理已知错误后保留 4 并恢复到 8；随后真实 future 异常结束且仍是 8。来源与异常为合成值，不验真实库存或框架。
- 清理：线程池确认停止，临时工作路径清理；源文件模式不生成库内 JAR/class，无镜像或共享缓存变更。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8e219ab6b31ce6adf12b4084719e62a8ef51a757) · [运行教程](../labs/jdk-periodic-inventory-poll-failure/README.md)。

## 2026-12-07 · PyYAML 锚点与仓级运行时规则隔离

- 选题：PyYAML 已有重复映射键验收，未处理锚点共享使东仓临时额度污染西仓。[YAML 锚点别名标准](https://yaml.org/spec/1.2.2/#3222-anchors-and-aliases) · [PyYAML 6.0.3 官方实现](https://github.com/yaml/pyyaml/blob/6.0.3/lib/yaml/composer.py)。
- 实测：OpenAI 托管 Debian 13 x86_64，Python 3.12.16、预装 PyYAML 6.0.3，`python3 -B labs/pyyaml-warehouse-runtime-isolation/verify.py` 跑三次。真实 safe_load 中两仓与默认共对象；浅拷贝仍共享嵌套，整图深拷保住原图但内部仍共对象；逐仓深拷后东仓 9 有补充路线，西仓与默认仍 15。只验本机合成规则，你的生产配置未读取或部署。
- 清理：只读合成 YAML，运行态在进程内；无新依赖缓存、JAR、镜像或临时产物。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bfd5fc1caebd7661893064d89455dbd42cb465ce) · [运行教程](../labs/pyyaml-warehouse-runtime-isolation/README.md)。

## 2026-12-07 · Java StAX 运单字段跨文本事件的完整读取

- 选题：既有 Excel、CSV、JSON 解析不覆盖承运商 XML 文本跨多个事件时的运单号截断。[Java 21 XMLStreamReader](https://docs.oracle.com/en/java/javase/21/docs/api/java.xml/javax/xml/stream/XMLStreamReader.html#getElementText()) · [XMLInputFactory](https://docs.oracle.com/en/java/javase/21/docs/api/java.xml/javax/xml/stream/XMLInputFactory.html)。
- 实测：OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1。运行 `java labs/jdk-stax-shipment-tracking/Tracking.java` 三次通过。真实 StAX 首事件只有 000，完整字段得到 000021；正确 URI 的默认和命名空间前缀均支持；错误 URI、内嵌标签、重复、空值及末尾多根都拒绝。仅验证合成 XML，不测试生产承运商、落库或吞吐。
- 清理：XML 为内存合成，reader 关闭，独立临时父目录为空并清理，未生成 JAR/class、镜像或共享依赖。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8297f7bbb82793316c64a4b77bb07eac1f6323dc) · [运行教程](../labs/jdk-stax-shipment-tracking/README.md)。

## 2026-12-07 · Git 浅克隆的发布祖先门禁

- 选题：已有二分及归档，不覆盖流水线浅检出、单独拉旧标签后祖先检查假阴性。[git merge-base](https://git-scm.com/docs/git-merge-base) · [fetch](https://git-scm.com/docs/git-fetch) · [shallow](https://git-scm.com/docs/shallow)。
- 实测：OpenAI 托管 Debian 13 x86_64、Git 2.56.1、Python 3.12.16；`python3 -B labs/git-shallow-release-ancestry/verify.py` 三次通过。真实 file:// 克隆缺已上线对象为 128，单独补对象仍因浅历史对真祖先返回 1，补全同一候选历史后结果 0，完整预览分支的真正非祖先为 1；核对修订从 1 到 3。只验合成仓库，无生产动作。
- 清理：临时 Git 仓库及父目录清理，无其他仓库引用、产物、镜像或共享缓存修改。发布首次创建对象遇 GitHub 422，独立读取原 main 不变、候选树与本地一致后仅再试一次。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a6ef8660864c846c6ef445ec3506a5d607d87697) · [运行教程](../labs/git-shallow-release-ancestry/README.md)。

## 2026-12-07 · HTTPX 发货下载解码体与导入预算

- 选题：既有 HTTPX 时间预算，缺少传输压缩长度与业务导入体积上限的分离。[HTTPX 流式响应](https://www.python-httpx.org/quickstart/#streaming-responses) · [0.28.1 解码器](https://github.com/encode/httpx/blob/0.28.1/httpx/_decoders.py)。
- 实测：OpenAI 托管 Debian 13 x86_64、Python 3.12.16、预装 HTTPX 0.28.1。`python3 -B labs/httpx-shipment-decoded-budget/verify.py` 三次通过。真实环回 HTTP，gzip 246 字节、原文 1,945；两编码都在 1,944 拒绝、保留原对象，在 1,945 验收 80 行/240 件和 000021。503 不导入。仅测应用累计解码预算，不保证解码器内部空间、生产或 CDN。
- 清理：测试服务及客户端显式关闭，数据、压缩结果和输出均在内存；无 JAR、镜像、临时下载或共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6bff17ab66eef0bc449f66c442f744c8aae2ca38) · [运行教程](../labs/httpx-shipment-decoded-budget/README.md)。

## 2026-12-07 · 补充既有 ICU4J 面单教程的 JDK 内置对照

- 选题：现有教程适用于 ICU4J。对近期常用的 JDK 21，实测能否不加依赖满足原语料，并明确特定 Unicode 版本差异。此项为已有教程补充，不计新篇。[Java 21 BreakIterator](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/BreakIterator.html) · [Unicode 15.1 GB9c](https://www.unicode.org/reports/tr29/tr29-43.html#GB9c)。
- 实测：OpenAI 托管 Debian 13 x86_64。此段 `java labs/icu4j-shipment-label-byte-limit/CompareJdk21.java` 不带额外 JAR，OpenJDK 21.0.13.1 三过，原中文、组合 emoji 与重音边界一致。此前同台实际对照（UTC 07:10）：ICU4J 79.1 SHA-256 校验后，对 U+0915 U+094D U+0924 在 6 字节时返回空，JDK 留两个码点；9 字节都完整。先前对照不计本段时长，也不宣称其他 JDK 或所有语言等同。
- 清理：本轮源码模式无 JAR/class，独立工作目录清理；先前 ICU 封包也已删。本次没有镜像或共享依赖改动。 [对照提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c4a76b97ab8b46b774fe2ed87ad5e2c0162a459f) · [原教程和补充](../labs/icu4j-shipment-label-byte-limit/README.md)。

## 2026-12-07 · NGINX 发货入口重载验收

- 选题：已有成功重载和旧 WebSocket 对照，缺少校验、发信号均成功但新监听未生效的业务验收。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16、官方 NGINX 1.28.0 源码（SHA-256 `c6b5c6b086c0df9d3ca3ff5e084c1d0ef909e6038279c71c1c3e985f576ff76a`），`./configure --without-http_rewrite_module --without-http_gzip_module && make -j4`；执行 `NGINX_BIN=/path/to/nginx python3 -B labs/nginx-shipment-reload-confirmation/verify.py`，三次通过。
- 结果：真实 master 遇自建回环 socket 占用新监听，`-t` 和 `-s reload` 均为 0；日志报告无法绑定，原端口新连接仍读 v1、000021、4 件。关闭本轮 socket 后重载完全相同文件，两个地址均读 v2 和 7 件。仅测试隔离静态响应，未验证编排、TLS 或外部服务。
- 清理：本轮 NGINX master 与 worker 停止、回环 socket 释放，配置、日志、源码包和单独构建目录删除；未生成 JAR 或使用镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c496fc8f2dab17c75cd45f221e95aa5dd0f4e9ca)。

## 2026-12-07 · GNU sort 发货分片排序验收

- 选题：同一运单可横跨分仓分片，流式合并的 0 退出码不证明满足预排序前提。
- 环境：OpenAI 云电脑 Debian 13 x86_64、GNU coreutils 9.7、CPython 3.12.16；运行 `python3 -B labs/gnu-sort-shipment-merge-check/verify.py` 两次。
- 实测：带旧无序西仓分片的真实 `sort -m` 退出 0，运单 000021 被拆为 2 与 7 件，映射只剩 7。相同比较规则逐个 `sort -c` 拦下失序，原文件字节保持；修复后合并并核对为 9/4/3 件、总数 16，保留运单前导零。用合成 TSV，未验证通用 CSV、事件完整性、海量文件或并发。
- 清理：分仓输入、临时及发布用合成文件均随独立目录删除；未生成 JAR、未使用镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ac8cc2ae8f30bfaa99f4a3e63b46019ef9a14db9)。

## 2026-12-07 · logrotate 发货日志轮转后重开

- 选题：已有 Python 内部单写入轮转，未覆盖外部改名后程序仍写旧描述符、采集当前文件漏看后续记录的情形。两种机制不应同时轮转同一文件。
- 环境：OpenAI 云电脑 Debian 13 x86_64、logrotate 3.22.0（官方 Debian amd64 包及 libpopt0，均核对 Debian 页面 SHA-256，仅提取隔离运行）、CPython 3.12.16。执行 `LOGROTATE_BIN=/path/to/logrotate python3 -B labs/logrotate-shipment-file-reopen/verify.py` 三次通过。
- 实测：真实 `logrotate -f -s` 对隔离配置轮转。create 加普通 FileHandler 时新 inode 无新行，归档含 000021/000042；换 WatchedFileHandler 后两文件各一条；copytruncate 保持原 inode，本例串行两次写均可见，未测复制与截断中的竞争、系统采集器或真实业务。
- 清理：三个分支的日志、状态文件、配置和本轮 Debian 解包/下载删除；未执行系统配置、不装系统包、无 JAR 或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8f7a04f1e1ed3f7d6d100b63aae9903084e7cee2)。

## 2026-12-07 · JDK Properties 面单配置编码

- 选题：面单配置读取不报错但中文或首键错误，既有运单文本教程未覆盖 Properties 字节流/字符流差异。
- 环境与命令：OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21.0.13.1，执行 `java labs/jdk-properties-shipment-charset/Verify.java` 两次，通过源文件启动。
- 实测：UTF-8 原字节用 `load(InputStream)` 无异常但标题错误；严格 Reader 保留北仓-当日达/000021，带 BOM 若不剥离导致首键不匹配。适量剥离一次后结果相同；旧 ASCII Unicode 转义走旧路径仍正确；畸形 UTF-8 拒绝。合成内存数据，不涉及 Spring、实际供应商与打印机。
- 清理：内存流关闭，工作树没有生成 class/JAR/缓存，无镜像或容器。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e1dcb1b7cc8cf5a3a0a6b944e4dd884dfca106f9)。

## 2026-12-07 · Go net/url 发货查询筛选

- 选题：报表允许省略筛选查合计，错误 URL 编码不能按省略处理；已有 Go HTTP 续传与连接测试未覆盖查询解析。
- 环境：OpenAI 云电脑 Debian 13 x86_64、Go 1.26.2（官方 Linux amd64 SHA-256 核对），仅标准库，执行 `go -C labs/go-shipment-query-parse test -count=1 -v ./...` 和 3 次复验。
- 实测：两个真实回环 HTTP 实例。旧 Query 对错误转义返回 200/10 件；ParseQuery 拒绝错误、部分参数、空筛选和重复等合成用例。明确不筛选返回 10，北仓或正确编码 LAB+000021 返回 3，裸加号变空格后返回 400。未验反向代理、真实权限、仓库或数据库。
- 清理：两个 HTTP 实例和连接关闭，隔离 Go 压缩包、工具链、GOCACHE 与临时目录删除；未清理共享缓存、无 JAR 或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1ec628d8efd5a655d9c1e1caba03e9b4d627d57a)。

## 2026-12-07 · Node.js events.once 发货确认

- 选题：参考进程内事件的实际监听顺序，已有 Node.js 流和 HTTP 示例未覆盖两个同步结果发出时顺序等待漏掉第二条。
- 环境：OpenAI 云电脑 Debian 13 x86_64、Node.js v24.22.3，标准库。执行 `node --test labs/node-shipment-event-once/shipment.test.cjs` 两轮五个用例均通过。
- 实测：真实 EventEmitter 的一次 nextTick 内 counted 有监听、stored 无监听，逐个 await 未发布。先注册再启动时同一 000021 发布 7 件；第二事件 4 件、暂存或启动错误及显式取消均失败并移除监听。测试暂存为进程内事件，不表示实际持久化或分布式消息交付。
- 清理：等待和监听释放，测试进程退出；无 npm 安装、文件产物、JAR 或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ffb8e58ce03ad82ff016617f0424e4b86aeeb962)。

## 2026-12-07 · Python zoneinfo 发货重复小时

- 选题：仓库日报已覆盖回拨日零点边界，小时图层仍可能按当地时间键把两个真实小时误合；总金额相同掩盖错误。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16、IANA 系统数据 2026c；`TZ=UTC python3 -B labs/zoneinfo-shipment-repeated-hour/verify.py` 和 `TZ=Asia/Tokyo python3 -B labs/zoneinfo-shipment-repeated-hour/verify.py` 各跑两次。
- 实测：洛杉矶当日 01:30 的 fold 0/1 相隔 3,600 秒，但同一 ZoneInfo 的当地 datetime 键相等。旧 3,790/500 两桶；UTC 起点保留 1,190/2,600/500 三桶，显示含 -07/-08，双方总额均 4,290 分；逆序一致，无偏移来源拒绝。仅固定 UTC 整点桶和本例时区，不泛化半小时偏移或生产报表。
- 清理：合成数据均在内存，未生成文件产物、JAR 或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fa037b6dbb74a2fef94ece087505eee1b4759ecb)。

## 2026-12-07 · SQLite UPSERT 保留既有发货明细

- 选题：已有外键延迟检查、部分索引与保存点，缺少同主键的替换也会触发级联删除的发货回调实测。
- 环境：OpenAI 云电脑 Debian 13 x86_64，CPython 3.12.16 / SQLite 3.53.1，两次执行 `python3 -B labs/sqlite-shipment-upsert-preserve-parcels/verify.py`。
- 结果：两个真实临时数据库均逐连接开启外键并用独立连接读提交。替换和 UPSERT 都显示 ID 501/运单 000021/扫描状态/版本 2，`foreign_key_check` 均空；前者包裹 0 条/0 件，后者保留 101/102 共 7 件，旧版本 1 到达后状态及明细不变。不涉及真实数据、其他数据库或生产连接池。
- 清理：数据库、事务副文件和独立目录删除，连接关闭。未生成 JAR，未用容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8983dace45bd7f4d5d14f7db660878f79fca9ea8)。

## 2026-12-07 · GNU Make 发货报表失败产物

- 选题：与 Task 依赖编排不同，Make 依据目标时间戳，非零退出不一定自动去掉半成品。
- 环境：OpenAI 云电脑 Debian 13 x86_64、GNU Make 4.4.1、CPython 3.12.16，执行 `python3 -B labs/gnu-make-shipment-failed-target/verify.py` 两次成功。
- 实测：三组实际 Makefile 初始旧版 1 件。默认失败后留 2 件、重试 0 但跳过；DELETE_ON_ERROR 删除目标，重试写齐 7；原子临时发布失败仍为原有 1 件，重试 7 件。仅合成数据和单写入者，无断电/并发保证。
- 清理：Makefile、旧报表、临时和成功合成报表均随独立目录删除，无 JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/892dd3c8ac5c3bff848f2fca3a777a18bfedb717)。

## 2026-12-07 · DuckDB 发货 PATCH 字段存在性

- 选题：已有全量状态保空示例，增量合同不能把缺键当清空。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16、DuckDB 1.4.4；执行 `sh labs/duckdb-shipment-patch-presence/verify.sh` 两轮，临时 wheel。
- 实测：A 备注更新保留 000021（单 2、运单 1）；B 明确清除、C 清除后省略仍空；D 无事件，E 有事件但从未上报，F 替换为 000072。倒序一致，冲突修订和数字运单拒绝。只验合成增量语义，不表明第三方数据协议。
- 清理：内存库关闭，临时 wheel 及安装目录删除，无共享缓存、JAR、容器或镜像改动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7eee68ebf2e9d55c39f6e1e2485c1731b6f9360c)。

## 2026-12-07 · Python decimal 按单入账佣金

- 选题：已有发货单据汇总舍入，本例按付款逐笔截分且隔离运行时精度；不能月底重算当作同一结果。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16，`python3 -B labs/python-decimal-referral-credit/verify.py -v` 两次，各三项通过。
- 实测：两笔 1.99 的逐笔奖励 0.01/0.01，汇总 0.02，直接按 3.98 重算 0.03。外部精度 2 的对照单笔变 0.02，本例局部精度正常为 0.01；示例全额冲回 -0.01 后余 0.01。合成业务合同，不推断真实退款，未连接账本或支付。
- 清理：数据只在内存，退出测试进程，未生成 JAR 或使用镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f4625bb7b9b3848ffb77d38b12a9edb9833f7fd6)。

## 2026-12-07 · etcd 打包路由条件写

- 选题：已有选主和 Watch，补齐单键寿命重建后局部 Version 重用、同一寿命内编辑也需检测的业务场景。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16、etcd 3.6.8 官方 Linux amd64（SHA-256 `cf9cfe91a4856cb90eed9c99e6aee4b708db2c7888b88a6f116281f04b0ea693`）。`ETCD_BIN=/path/to/etcd python3 -B labs/etcd-packing-route-mod-revision/verify.py` 三次真实网关事务通过。
- 实测：旧 Version=1 在重建后接受并覆盖西仓 7 为东仓 2。旧 ModRevision 拒绝保留西仓 7，新修订更新西仓 9；原 CreateRevision 下也拒绝迟到修改。仅隔离单节点与合成路由，无真实集群、灾备或跨库。
- 清理：停止本轮 etcd、释放回环端口，临时状态日志、数据、二进制和压缩包删除，未生成 JAR 或使用镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f858ec0d8d2389c4eae16e65857c59716594bff5)。

## 2026-12-07 · Python csv 发货批次模板验收

- 选题：与 Java Commons CSV 读费用的教程互补，验证 Python strict 仅管格式，仍须守表头、行宽与父子明细关联。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16；`python3 -B labs/python-csv-shipment-schema-gate/verify.py` 两次通过。
- 实测：重复订单编号即使 strict 也被后一列覆盖。校验通过的换序 BOM CSV 保留 19 位父单及后缀 -1/-2，SKU 分别为 SKU-002/009、2/5 件，引用换行备注完整。重名/缺列、长/短行和重复明细均拒绝并保持上次结果。不涉实际合作方、Excel 或 Java 导入。
- 清理：合成 CSV 和批次全部在内存，流关闭，未生成文件、JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/57c5af078691825e16d14954436c319cda95143d)。

## 2026-12-07 · NATS JetStream 共享拉取逐条确认

- 选题：已有发布去重与持久处理，本例核对共享 pull consumer 的确认范围并对照实际件数。
- 环境：OpenAI 云电脑 Debian 13 x86_64、nats-server 2.12.6（官方 Linux amd64 SHA-256 `77fe7dd69ff5144126026b78355900be0ab0bb4339dc61a7621dcc9b9e9d07a6`）、nats-py 2.13.0、CPython 3.12.16。一次直接执行 verify.py、两次 `NATS_BIN=/path/to/nats-server sh labs/nats-jetstream-pull-ack-scope/verify.sh` 通过。
- 实测：两个真实客户端共享同一测试 durable，后一条 5 件确认后 AckAll pending=0 且旧 2 件不重投，只应用 5；AckExplicit 保留 pending=1，第二次投递旧单而后确认，应用 7。只验隔离单节点与合成内存结果，并非数据库幂等、集群或迁移结论。
- 清理：客户端、Broker、回环端口、存储、临时 Python 依赖和服务端下载均清理，无 JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b89fe374ca2fe0623f33520e4613fd17a020a26d)。

## 2026-12-07 · JDK FileLock 发货报表协调

- 选题：已有工具级 flock 与分布式调度，本例对比 Java 同 JVM 线程和同机不同 JVM 的 tryLock 契约。
- 环境：OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21.0.13.1、源文件模式，两次 `java labs/jdk-filelock-shipment-report/Verify.java` 通过。
- 实测：不同线程裸调用抛重叠异常，JVM 本地锁正常跳过；持有文件锁时独立 JVM 获得 null、不造报表。释放后新的 JVM 写 000021/2 和 000042/5，总 7 件。单机隔离文件，不涵盖跨主机、NFS、崩溃或与 flock 混用。
- 清理：本轮子 JVM、线程和锁关闭，报表及锁文件删除，无 class/JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/61c5a2b4fe035e95cee686605d4768dccc55146b)。

## 2026-12-07 · PostgreSQL 发货件数分阶段约束

- 选题：已有并发唯一索引，下一个问题是允许调查过去的坏行但不放行新的错误写入。
- 环境：OpenAI 云电脑 Debian 13 x86_64、真实 PostgreSQL 17.8（Zonky Linux amd64 包，SHA-256 核对）、psycopg 3.3.2、Python 3.12.16；运行 `sh labs/postgres-shipment-check-not-valid/verify.sh`，两个真实连接。
- 实测：加 CHECK NOT VALID 后旧 0 可见、新 0 返回 23514、合法 2 件写入；初次全量验证失败且目录保持 false。把合成 000021 核实为 3 件后验证 true，读 3/5/2 共 10 件，新坏写入仍拒绝。无真实数据、负载或迁移锁性能结论。
- 清理：停掉本轮 PostgreSQL，回环端口、临时数据库、JAR 包、解包、临时 Python 依赖和日志均随本次目录删除，无共享缓存或镜像操作。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0a65ec121dc4d1af79a1577b8288489ced755cb4)。

## 2026-12-07 · Python Counter 仓库盘盈盘亏

- 选题：既有并发计数，不覆盖同总数时按仓 SKU 的差异及 Counter 减法丢弃非正值。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16，两次 `python3 -B labs/python-counter-inventory-balance/verify.py`。
- 实测：期望和实扫均 12，却有 -3/+3/-2/+2 四组差异；减号只列正数，subtract 保留两侧各 5，零差不列，反序不变。只验合成聚合，不涉及业务事件去重或库存调整。
- 清理：内存计数随测试退出，无临时文件、JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b483fd2ec8e444a615165b111b6fbd9d17dd51e0)。

## 2026-12-07 · 本段候选 MySQL CHECK 暂不发布

- 官方 MySQL 8.0.46 Debian amd64 包及本轮 libaio 解包后真实初始化成功，但启动需要 Unix socket；云测试权限返回 `Operation not permitted`，TCP 回环配置的实例也在 Unix socket 阶段退出。未执行约束 SQL，不以 PostgreSQL 结果替代。未写教程代码；已确认关闭并删除临时数据库、依赖和软件包，无镜像。

## 2026-12-07 · Python ElementTree 发货批次释放节点

- 选题：已有 StAX 读取内容与多片文本，本例核对流式内存引用和批次完整性。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16，两次 `python3 -B labs/python-elementtree-shipment-detach/verify.py`。
- 实测：5000 单、10001 件，首尾 000001/005000。不移除时根仍有 5000 空引用，移除后根有 0。截断文件报错且不替换原汇总。仅可信合成直接子节点，未测进程内存峰值或生产。
- 清理：完整和截断测试文件随独立目录删除，无 JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a8856610d9ce37c682c8725ee5094864c7b2defe)。

## 2026-12-07 · Node.js FileHandle 发货件数头定位

- 选题：已有流量控制、UTF-8 分块和报表发布，缺少固定头补写在追加模式和中文偏移下的区别。
- 环境：OpenAI 云电脑 Debian 13 x86_64、Node.js v24.22.3，两次 `node labs/node-fs-shipment-header-offset/verify.mjs`。
- 实测：Linux a 忽略指定位置，4 字节写成功但落尾、头 0000；r+ 用字符长度定位破坏 UTF-8。正确字节偏移改头为 0007、长度和 000021/2、000042/5 不变，超过四位提前拒绝。只验本机、合成文件和单写入者。
- 清理：关闭全部句柄，移除独立报表目录，无依赖包、JAR 或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bc2303f8fde5fe187230eb917fe84bac5923ef27)。

## 2026-12-07 · Prometheus 发货成功率记录规则

- 选题：组件页记录规则尚无实例。多 Pod 看板可能错误平均比率；无流量也不等于全部失败。
- 环境：OpenAI 云电脑 Debian 13 x86_64、官方 promtool 3.16.0 Linux amd64（SHA-256 `68727009472a2c02e1ff7f062fd5b3e637285bffc8fc2d340c76fb449d6e0f34`），两次 `promtool check rules labs/prometheus-shipment-success-recording/rules.yml` 及 `promtool test rules labs/prometheus-shipment-success-recording/rules.test.yml` 成功。
- 实测：3 个记录规则，真实 PromQL 计算同仓加权 0.99、错误平均 0.75；北仓有量无成功显示0，西仓零速率无比例。只验注入样本求值，未验长期开机、抓取、告警或真实业务。
- 清理：下载包及单独解压的 promtool 已移除，无 JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c1584c9c6b189a539e4fbcfb720619017711a228)。

## 2026-12-07 · GNU timeout 报表完成门禁

- 选题：已有 Python 子进程超时和 Make 半成品，本例强调 GNU preserve-status 可能令超时报表的退出码仍为 0。
- 环境：OpenAI 云电脑 Debian 13 x86_64、GNU coreutils 9.7、CPython 3.12.16，三次 `python3 -B labs/gnu-timeout-shipment-publish-gate/verify.py`。
- 实测：TERM 处理完退出 0。默认超时返回 124、不替换旧 1 件；保留子状态则返回 0，错误门禁发布半份 2 件。核对回执和明细仍保留 1；完整正常作业才替换为 7。仅合成独立任务，不涵盖脱离进程组或远程作业。
- 清理：子进程退出，本轮报表、回执、脚本和独立目录均删除，无 JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1a4e4850766d999b80fa97dfe549faaaa103c6e3)。

## 2026-12-07 · Memcached Meta 冷库存回填

- 选题：已有普通 CAS 及 TTL，本例覆盖冷键占位、回填竞争和合法售罄值。
- 环境：OpenAI 云电脑 Debian 13 x86_64、CPython 3.12.16、Memcached 1.6.38（Debian 包 SHA-256 `bbf47b5f9cf76f14b3ced095fb37f5efff7df9d68caf1c68cbe1e0524cbd1606`，仅临时解包）。`MEMCACHED_BIN=/path/to/memcached python3 -B labs/memcached-stock-meta-recache/verify.py` 三次通过。
- 实测：真实两连接 W/Z 共享零字节占位和 CAS，胜者存 7。迟到旧 CAS 写 2 返回 EX，仍为 7；实际售罄为一字节 0、不含 W/Z。未验查库、占位过期/驱逐、多节点或真实扣库存。
- 清理：客户端、子服务和回环端口关闭，包和临时解包删除，不装系统包、无 JAR、容器或镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/959eebbbd040b802efac32177c3ed2b15e9d8a9e)。

## 2026-12-07：商家月结日遇到短月后恢复原约定

- 选题：已有 Java 严格日期解析与延时队列场景，尚未覆盖每月业务规则被上次截断日期改写。参考 Oracle JDK 21 API 与 OpenJDK 源码。
- 实测：OpenAI 云电脑 Linux，OpenJDK 21.0.13.1，运行 `java labs/jdk-monthly-settlement-anchor/SettlementSchedule.java`。上期串加把 2026 年 3 月改成 28 日；保留配置的 31 日时四期为 31/28/31/30。另核对闰年 29 日、四月固定 29 日、跨年、拒绝 32。仅日期夹取与规则边界，未接调度器、真实结算或数据库。
- 清理：基线无 JAR/Docker；独立 JVM 临时目录退出即删除，无类文件/JAR、镜像或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2ff6fda2c071db087391b480bce6b8f0e64aa1ca)。

## 2026-12-07：对运单清单核对漏扫、计划外及重复扫描

- 选题：GNU sort 的现有示例按货运分片验证顺序，未覆盖扫描事件重复与运单成员差异的区别。参考 GNU comm 手册及 coreutils 9.7 源码。
- 实测：OpenAI 云电脑 Linux，GNU coreutils 9.7，`sh labs/gnu-comm-shipment-reconcile/verify.sh`。相同但未排序的两份输入默认返回空差集，显式检查拒绝；直接比多重集合把 `000042,9000` 归入实扫独有。固定 C 规则排序，重复扫描独立统计后，漏扫 `000070`、计划外 `9000`、重复 `000042`、相符 `000042,42`。只验证本机生成的单批文本 ID。
- 清理：脚本退出自动删除精准命名的临时清单；无 JAR、镜像、签收数据或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3b682131852fae1972c9568da52e77564ee405a5)。

## 2026-12-07：Redis 活动奖励分界同分怎么处理

- 选题：已有有序集合基础加分和索引排名，未核对奖励线恰好同分时，固定五席、数值 ID 次序和并列全发的业务差异。参考 Redis 官方命令和 7.4.12 上游 sorted-set 测试。
- 实测：OpenAI 云电脑 Linux，按上游 SHA-256 校验和从官方源码编译 Redis/CLI 7.4.12（libc）；`python3 -B labs/redis-award-cutoff-ties/verify.py redis-server路径 redis-cli路径` 在新建回环实例核对 PID、分值与排名。原始 `REV` 前五末位 `9`；按 `100` 分含下界查询得六人，`9/10` 均第 5 名，排除 90 分的 `1`；固定名额按数值 ID 大者优先末位为 `10`。只测试单节点冻结样例和应用层策略，不接发奖、实时并发、生产数据或集群。
- 清理：本轮 Redis 子进程关闭，临时数据目录、日志、源码归档、解包及自建二进制均已删除。无容器、镜像、JAR 或共享依赖缓存变动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dce5f4278c9b8a3f2eb8ab8faf127c0641d5eb69)。

## 2026-12-07：发货 XLSX 使用范围异常时按批次清单重扫

- 选题：已有 Excel 单元格类型、公式缓存和日期系统例程，未核对 openpyxl 只读依赖声明范围时悄悄漏行。参考 openpyxl 官方优化模式文档和上游发布。
- 实测：OpenAI 云电脑 Linux，CPython 3.12.16 / openpyxl 3.1.5 / et-xmlfile 2.0.0，`python3 -B labs/openpyxl-shipment-dimension/verify.py`。正常 `A1:B4` 有三条八件；构造的 `A1:A1` 错范围默认只读到一个表头格，重扫恢复 `000042,42,000070` 和八件；真正缺记录的表重扫只有两条七件，按清单拒绝。真实库读写本轮合成 XLSX，未接业务工作簿或数据库，不保证覆盖全部尺寸错误。
- 清理：测试工作簿、ZIP 副本和本轮的临时目录均删除；依赖来自环境运行前基线，未更改可共享依赖，无 JAR、容器或镜像。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c2a32433849462813e3a003801486c76ec8da348)。

## 2026-12-07：仓库无请求不能输出非标准 NaN 给看板

- 选题：指标计算与**发布格式**故障分开；已有 Prometheus 加权率示例，但未验证 Python 报表默认 NaN 会导致标准 JSON 消费者拒绝整份数据。参考 Python 3.12 JSON 文档、CPython 测试和 ECMAScript 的 JSON.parse。
- 实测：OpenAI 云电脑 Linux，CPython 3.12.16 与 Node.js 24.22.3，`python3 -B labs/python-json-warehouse-nonfinite/verify.py`。默认 JSON 含 NaN，Node 实际解析失败；严格序列化拒绝 NaN、正无穷、负无穷并保持旧报表；修正后 Node 读到东仓 0、西仓 null、南仓 0.75。仅合成数字、本地单写者与实际两运行时，不涉及线上看板、并行/断电或采集链路。
- 清理：自建临时报表、暂存路径和一次性测试根目录均删除，无 JAR、容器、镜像或依赖缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ab85955f6194bf5e06e58513b3b4629616628f06)。

## 2026-12-07：按下单时点回查已生效的报价

- 选题：现有 pandas 表连接案例覆盖主键和多对一限制，未覆盖时间最近误命中尚未生效的报价。参考 pandas merge_asof 官方文档与上游测试。
- 实测：OpenAI 云电脑 Linux，CPython 3.12.16 / pandas 2.2.3，`python3 -B labs/pandas-effective-price-at-order/verify.py`。nearest 把 1490 分未来价匹配给旧订单；backward 取 1190 分（同一生效时刻修订 2）；西仓独立取 990 分，30 秒有效、31 秒未知，无历史也是未知。按仓后时间排序被拒绝。仅合成报价表及合并结果，未接线上报价、支付或订单。
- 清理：只在进程内生成 DataFrame，依赖运行前已存在，无临时构建、JAR、镜像或共享依赖变化。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e11a129cc3eaeb34b54a3f493a0cbb08f551950e)。

## 2026-12-07：单 JAR 里保留所有承运商服务声明

- 选题：已存在 Java 运行时调度、配置和部署验证，缺少对最终归档里的 SPI 注册资源检查。参考 JDK 21 ServiceLoader 源码/API 与 Maven Shade 官方资源合并说明。
- 实测：OpenAI 云电脑 Linux，OpenJDK 21.0.13.1，`sh labs/jdk-serviceloader-carrier-packaging/verify.sh` 实际用 JDK 编译、组包和启动。分包东仓 900 分西仓 1500 分；覆盖描述的归档经 jar 列表证明两个类都在，但只发现西仓，启动拒绝；合并后恢复两仓报价。未运行 Maven Shade、JPMS 或第三方承运商。
- 清理：脚本退出删除专有临时目录和本轮五个 JAR、class、清单与输出；仓库无生成物，没有改共享缓存、容器或镜像。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b9da8920677124dfabb2b8b21b8234cdaa411cc2)。

## 2026-12-07：批量库存快照遇到同键多版本时先合并

- 选题：库里已有 PostgreSQL 部署约束、并发索引与行锁案例，未覆盖批量 ON CONFLICT 同语句触及同一目标两次。参考 PostgreSQL 17 官方 INSERT/SELECT 文档及冲突回归例程。
- 实测：OpenAI 云电脑 Linux amd64，校验 Maven Central 上游嵌入包 17.8.0，回环 PostgreSQL 17.8、Python 3.12.16、psycopg 3.3.2，`sh labs/postgres-stock-batch-revision-merge/verify.sh`。直接插入报 21000，独立读连接确认东仓仍 11/1 件而西仓没写入；先选高版本后东仓 13/7 件、西仓 8/5 件。重复重投和迟到旧版均影响 0；批内或已落库同版本数量冲突拒绝整批，已提交行保持。实际数据库单写者合成数据，不外推到并发生产或 MySQL。
- 清理：仅本轮 PostgreSQL 子进程、回环实例、数据和日志，下载 JAR、解包及隔离 pip 目录全部清理；无容器镜像、仓库产物或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ad06ceba11b87acc9dd946a873bb3bffa5454dca)。

## 2026-12-07：清理报表工作区先量实际分配，别重复算硬链接

- 选题：任务有清理构建及报表产物的需求，已有排序/退出码案例，尚未区分看见的文件长度、分配块及多个路径。参考 GNU du/cp 官方手册与 coreutils 9.7 文档源。
- 实测：OpenAI 云电脑 Linux、GNU coreutils 9.7，`sh labs/gnu-du-report-staging-bytes/verify.sh`。两个内容完全相同的 8,388,608 字节报表，稀疏和写实分别分配 4,096 / 8,388,608；同一文件的两个硬链接默认合计 8,388,608，显式计重变 16,777,216，解除一个后另一条仍占 8,388,608；限定当前测试文件系统，不作配额、账单、打开句柄或其他 FS 保证。
- 清理：稀疏和写实报表与自有硬链接均随测试临时目录删除；没有全局清理、JAR、容器、镜像或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/39edde9575996b9bdc07b5e038e58848006504c3)。

## 2026-12-07：跨平台检出后的脚本行尾要看工作区

- 选题：已写 Git 浅克隆等发布检查，未覆盖提交内容相同但检出行尾改变导致 Linux 入口失败。参考 Git 官方属性、归一化与上游行尾测试。
- 实测：OpenAI 云电脑 Linux / Git 2.56.1，`sh labs/git-shell-checkout-line-endings/verify.sh`。同一合成脚本索引始终 LF，在无属性且 `core.autocrlf=true` 的检出成 CRLF、直接启动失败；加 `*.sh text eol=lf` 后相同配置检出工作区 LF、实际返回 `shipment_batch=7`、两个 Git blob 内容精确相同。只覆盖 Linux 对照检出，不使用或声称验证用户 Windows/Mac。
- 清理：三个仅用于测试的独立临时 Git 仓库/检出及输出均删除；未改项目的 `.gitattributes`、全局配置、容器、JAR、镜像或共享资源。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/47d96f19120aa3cc63ee69cf37b818059f7ef14f)。

## 2026-12-07：NumPy 批量库存归集不能覆盖重复索引

- 选题：现有 NumPy 例程校验金额乘积溢出，没有覆盖不同事件命中同一仓/SKU 数组位置时，普通高级索引赋值丢掉增量。参考 NumPy ufunc.at、官方索引说明与上游测试。
- 实测：OpenAI 云电脑 Linux，CPython 3.12.16 / NumPy 2.3.5，`python3 -B labs/numpy-repeated-stock-index/verify.py`。合成库存接收 7 条、身份去重后 6 条，普通高级索引输出 [-1,3,-4]，逐事件 add.at 得到 [6,3,0] 合计 9；保留文本 SKU 000042/42 与仓库区别，同一身份不同载荷拒绝。仅内存归集，不测并发、持久化幂等或溢出。
- 清理：测试数组随进程退出，无下载或临时文件；保留运行前 NumPy 依赖，无 JAR、容器、镜像或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9fa14ee3140a4639670aa894e0f5629b65d49003)。

## 2026-12-07：一仓失败后等待其他协程收尾，不发布半批报表

- 选题：调度和发布门禁已有进程/线程案例，未覆盖 asyncio 默认 gather 抛首错时兄弟协程仍在用暂存文件。参考 CPython TaskGroup、gather 文档与真实上游测试。
- 实测：OpenAI 云电脑 Linux、CPython 3.12.16，`python3 -B labs/python-taskgroup-warehouse-export/verify.py`。通过事件同步，两仓 gather 案例报错时西仓仍写，显式等完；TaskGroup 异常返回前西仓已取消且清理，旧报告 1 不变；两仓完整才发布 7。仅标准库同进程协程及临时文件，不覆盖线程、子进程、外部提交或实际账目。
- 清理：每个例程只清理自己的暂存文件，独立临时目录退出即删除；无 JAR、容器、镜像或共享依赖调整。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b71479e0fc218f3e41916726998571c08cab865c)。

## 2026-12-07：库存只读查询在主 503 时有界切换备用

- 选题：已有 NGINX 旧缓存和路由重载，未覆盖没有缓存的只读查询如何显式允许 HTTP 503 后切换备用并停止重试。参考 nginx.org proxy_next_upstream 指令与上游回归。
- 实测：OpenAI 云电脑 Linux，用 nginx.org 发布密钥验证 1.30.8 源包签名（签名指纹 D6786CE303D9A9022998DC6CC8464D549AF75C0A；临时 keyring 不建立 Web of Trust），实际编译并执行 `sh labs/nginx-stock-read-fallback/verify.sh`。真实 NGINX 和两个回环 GET 服务；健康 200 不碰备用，关闭回退时 503 不碰备用，放开 503 后实际序列 503,200 返回备用库存 7；两边 503 时只命中两次并返回 503。未测写操作、连接超时、数据同步或线上网关。
- 清理：本轮 NGINX 和 HTTP 子服务停止，源归档、签名、临时 keyring、构建产物、独立配置及日志均删除；无容器、镜像、JAR 或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/519d7536b13c6b8b855124b3bd60ec5b584ebef1)。

## 2026-12-07：改发货环境变量配置时，部署清单要指向新版本

- 选题：已有 Kustomize 环境覆盖和 schema 校验，未覆盖 ConfigMap 内容更新时是否改变 Pod 模板。参考 Kubernetes Kustomize generators、环境变量更新和上游 v5.8.1。
- 实测：OpenAI 云电脑 Linux，官方 Linux amd64 v5.8.1 发布包按 GitHub SHA-256 校验，CPython 3.12.16、PyYAML 6.0.3，`python3 -B labs/kustomize-carrier-config-rollout/verify.py kustomize路径` 触发四次真实 build。启用默认哈希，规则从 v1 到 v2 时名字 `carrier-rules-4h8hb69h29` 至 `carrier-rules-742chcgftg`，Pod 引用对应更改且镜像不变。关哈希时虽然配置值更新，名字和模板完全没变。只验证渲染和业务标记，不部署、不接 Kubernetes 或容器。
- 清理：解包、可执行文件、下载包和四份生成清单目录均清理，未修改预装 PyYAML、JAR、镜像和共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0a22328b1d395e8f87dcc2965d27b4732c6ba529)。

## 2026-12-07：采集掉队时 100% 发货成功率不可信

- 选题：已有固定输入的加权比率和单个队列指标缺失案例，补上真实 PromQL 在目标缺失后重新计算比率的误报边界。参考官方记录规则、测试文档和 up 行为。
- 实测：OpenAI 云电脑 Linux，官方 promtool 3.16.0 发布包按 GitHub SHA-256 校验，`promtool check rules labs/prometheus-shipment-ratio-coverage/rules.yml` 查过 5 条，`promtool test rules labs/prometheus-shipment-ratio-coverage/rules.test.yml` 全部通过。东仓完整时比率 99%；Worker 掉采集时原始 100%，覆盖 1/2 后正式比例不显示；Worker 离开发现仍只有 1/2。西仓覆盖完整、请求为零，无比率；名单外样本被排除。只在本机真实求值器注入合成数据，不接实际采集或监控。
- 清理：精确删除本轮 promtool、发布包和解包目录；无服务、JAR、容器、镜像或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d603811af0ebc5df18554e3904028e9bb50d2f90)。

## 2026-12-07：导出信号量的零等待获取并不都遵守公平队列

- 选题：Java 已有线程池、计划任务与超时例程，未覆盖公平 Semaphore 两种无等待调用对大批导出的不同影响。参考 JDK 21 API 与 OpenJDK 源。
- 实测：OpenAI 云电脑 Linux，OpenJDK 21.0.13.1，`java labs/jdk-fair-export-semaphore/Verify.java`。排队任务需要两个许可，只还一个时公平的带 0 时限探测为 false，普通 tryAcquire 为 true。随后归还两个许可，排队导出完成，剩余许可复原为 2。只核对真实两线程的本机信号量，不宣称业务并发吞吐、分布式限流或生产行为。
- 清理：Java 源文件运行和私有临时目录均结束，无生成 JAR/class、镜像、容器或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7c715926dcfbfe2d6b471b1278e1d119eba4f721)。

## 2026-12-08：Java 内存广播部分丢失，不可把整次发布当没发生

- 选题：线程池与许可例程已覆盖队列和关闭，未覆盖同一广播给多个订阅者时部分丢弃的意义。参照 JDK SubmissionPublisher API 和 OpenJDK 21 源。
- 实测：OpenAI 云电脑 Linux，OpenJDK 21.0.13.1，`java labs/jdk-submissionpublisher-partial-delivery/Verify.java`。真实 SubmissionPublisher 容量 1 与同线程执行器，第二版 offer 返回 -1 且仅慢审计丢弃，快视图已处理；整次重试让快视图见 rev-2 两次，慢方补请求后仍只有 rev-1。仅内存订阅者对照，无生产库存、持久化和多线程性能结论。
- 清理：源文件方式及私有 JVM 临时目录，退出后无 JAR/class、镜像、容器或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f41b5e2b5a22097b39149e0389d3dbce30672795)。

## 2026-12-08：覆盖扫码开关为 false 时检查 Helm 最终清单

- 选题：已覆盖 Helm values 的 schema 校验，未覆盖类型正确而模板 default 把 false 又恢复 true。参考官方模板函数、values 合并及上游发布。
- 实测：OpenAI 云电脑 Linux，校验 Helm 官方 SHA-256，实际运行 Helm 4.3.2+g8346aaa、Python3.12.16、PyYAML 6.0.3，`python3 -B labs/helm-explicit-false-switch/verify.py helm路径`。关闭配置 lint 通过，文件 false 或 --set false 时错误模板输出 true、直接引用输出 false；默认均 true；--set-string false 被布尔 schema 拒绝。仅本地渲染与产物检查，未应用集群或连接真实仓库。
- 清理：本轮 Helm 下载、解包、专有配置/缓存等目录清理，不修改预装依赖、共享缓存、容器镜像或 JAR。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/001bb669ac0c3bcac77e25a864f77ed10fa7eceb)。

## 2026-12-08：自然顺序分页要用唯一 SKU 破同序

- 选题：已有排序、字符串运单和奖励名次用法，尚未覆盖 ICU 数字排序相等却为不同记录时的下一页漏行。参考 Intl.Collator 规范、Node 国际化和上游测试。
- 实测：OpenAI 云电脑 Linux，Node 24.22.3 / ICU 78.3、zh-CN，`node labs/node-sku-collation-cursor/verify.mjs`。自然位次相同的 SKU-000042/42 身份不同；第一页 2、10、000042，旧游标下一页只给 103，按主排序+原始 ASCII 唯一键比较后得到 42 与 103，全集五条无重无漏。仅固定本地快照，未测试数据库规则、跨 ICU 或在线并发更新。
- 清理：只在 Node 进程内分配本轮样本，未生成文件、JAR、镜像或修改共享依赖。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8d00f9b2328ec4d7bf5db08676521fdd23af6f97)。

## 2026-12-08：SQLite 普通 ANY 仍会折叠数字样式运单号

- 选题：已有 SQLite 唯一约束和 UPSERT，未覆盖普通 ANY 与 STRICT ANY 在文本身份上的差异；参考 SQLite 官方严格表、类型亲和性及回归测试。
- 实测：OpenAI 云电脑 Linux / Python 3.12.16 / SQLite 3.53.1，`python3 -B labs/sqlite-strict-any-shipment-identity/verify.py`。普通 ANY 把 000042 转整数 42，后插入文本 42 被当重复；STRICT ANY 保留两个不同文本以及整数 42 三行；STRICT TEXT 仍把整数 7 转为文本。应用边界拒绝数值并用绑定参数保留 000042、42 和原样 19 位整数样式 ID。仅内存 SQLite，不接业务导入器或 MySQL。
- 清理：本轮内存连接关闭，未生成 SQLite 数据文件、JAR、镜像或共享缓存改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f49918f8cdb14c63e5da5926c06af24b9f3d9257)。

## 2026-12-08：CSV 返回部分数据也不能放行发货批次

- 选题：已有 DuckDB Parquet 和库存 PATCH，未覆盖 CSV 的 store_rejects 扫描成功与业务完整性不同。参考 DuckDB 官方异常 CSV 和导入参数与上游测试目录。
- 实测：OpenAI 云电脑 Linux，Python 3.12.16，隔离安装 DuckDB wheel 1.5.0，`python3 -B labs/duckdb-shipment-csv-rejects/verify.py`。严格模式拒绝 x；容错解析有 1 个错误行，读 3 行且另有 1 条负件数，旧批 1/1 保留；修正后接受 4/11，缺一行但语法全对时 3/9 且零解析错，清单退回。实际 DuckDB 内存数据库和本轮 CSV，未落真实订单、没有并发承诺。
- 清理：临时 CSV、独享 wheel 安装目录与进程内 DuckDB 已清理；pip 不写缓存，无 JAR、镜像、容器或共享依赖变化。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fa339cc5120dcbfec1a587f4f5f2004b98b0e9e6)。

## 2026-12-08：整链预警不能只看叶子证书的到期日

- 选题：已有 SNI/单证书窗口和漏传中间证书示例，未覆盖链全但中间寿命短。参考 OpenSSL verify/attime/x509 官方文档；一并更正本段 SQLite 组件入口的章节锚点。
- 实测：OpenAI 云电脑 Linux、OpenSSL 3.5.9，`sh labs/openssl-intermediate-expiry-window/verify.sh`。用专用根/中间/叶子，目前核对信任、用途和主机名通过；叶子在 48 小时窗口通过，中间告警；`verify -attime` 未来验证整链出错，depth 1 过期。只测试合成离线链和时间，不连接真实域名、网关或系统信任库，不涉及真实用户证书或替代链。
- 清理：删除本轮专属私钥、证书、CSR 和诊断文件；无共享配置、系统时间、JAR、容器或镜像改动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8ae5a57dad73cf9dccf35e613c0fe51a3acc36e8)。

## 2026-12-08：JetStream 长任务进度续期与最终 ACK 分开

- 选题：已有 AckAll/显式确认范围和持久去重，未测每条长任务的 AckWait 到期及 in_progress。参考 NATS 官方交付、nats.py 和服务端源码。
- 实测：OpenAI 云电脑 Linux，使用官方发布页文件并核对 GitHub SHA-256（API 资产下载 403，公开发布链接取得同一文件）；真实回环 NATS 2.12.6、Python 3.12.16 / nats-py 2.13.0，`NATS_BIN=本轮路径 sh labs/nats-jetstream-ack-progress-export/verify.sh`。两独立连接共用 durable；不续期时重投同一号且交付次数 2；每 0.2 秒进度续期时，备用等待 1.6 秒不重投，待确认仍 1；模拟应用 7 件后 ack_sync，待确认才到 0。未连生产、事务库、网络故障或集群。
- 清理：只关闭本轮 Broker 和客户端，删除 JetStream 根目录、下载包、二进制、日志与隔离 pip 目录；无 JAR、镜像、容器或共享缓存变化。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/43dae3e801126d45bca772243d0d8ddfe33d2f67)。

## 2026-12-08：SQLite 长报表与 WAL 检查点

- 选题：已有 WAL 快照例程讲读写可见性和竞争，补齐运维判断：PASSIVE 返回 0 并不代表 WAL 已回收。参考 SQLite 官方 WAL、PRAGMA 与上游测试。
- 云端 Debian 13 x86_64，Python 3.12.16 / SQLite 3.53.1；`python3 -B labs/sqlite-wal-checkpoint-report/verify.py`。三条独立本机连接：旧读事务 1 行 2 件，新连接 2 行 7 件；PASSIVE=(0,2,0)，TRUNCATE=(1,2,0)，仍 8272 字节；释放读事务后 TRUNCATE=(0,0,0)、0 字节，业务仍为 2 行 7 件。只测本地合成文件和可控事务，不覆盖生产吞吐、备份或真实读者生命周期。
- 清理：全部连接关闭，TemporaryDirectory 收回 SQLite DB/WAL/SHM；无 JAR、镜像、容器或共享依赖变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/66de3ac586dd3515f007293655006112ebce741d)

## 2026-12-08：PostgreSQL 自然日与实足 24 小时的发货截止

- 选题：已有时区教程偏归属日期和重复小时，发货承诺还需要区分隔日同钟点和实足 24 小时，避免把数据库会话时区当业务时区。参考 PostgreSQL 17 日期时间函数和上游测试。
- 云端 Debian 13 x86_64，真实 PostgreSQL 17.8 / Python 3.12.16 / psycopg 3.3.2；`sh labs/postgres-shipment-sla-clock/verify.sh`，Zonky 包校验固定 SHA-256。样例 3 行：春季 82800 对 86400 秒，截止判断是/否；秋季 90000 对 86400 秒，判断否/是；普通日均 86400 秒，均到期。会话从 America/New_York 切到 UTC 后，显式时区两项判断都不变；隐式自然日两笔切换单不再等于约定时点。只测独立真实数据库和合成午间时间，未测业务规则落在歧义时点、真实服务或作业投递。
- 清理：回环 PostgreSQL 已关闭，临时数据目录、认证文件、下载的发行包 JAR、解包二进制、私有 pip 和本次根目录删除；没有容器、镜像或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b0b9f8e5d668619fa47542a502b48709f4b0759f)

## 2026-12-08：Redis 订单回执的复制与 AOF 确认门槛

- 选题：已有复制读副本、AOF 重启例程，补齐实际应用如何区分“副本能看见”和“主副确认 AOF 持久化”，以及计数不足不能当作未执行。核对 Redis 官方 WAIT/WAITAOF 与上游测试。
- 云端 Debian 13 x86_64 / Python 3.12.16，Redis/redis-cli 7.4.12 官方固定源码经 SHA-256 验证编译。`sh labs/redis-receipt-aof-quorum/verify.sh`；同一应用连接 SET、WAIT、WAITAOF；副本无 AOF 时均读 rev-1，WAIT=1、WAITAOF=[1,0]，不达门槛；副本启 AOF 后从 rev-1 到 rev-2，双方可读，WAIT=1、WAITAOF=[1,1]。只测有界独立回环主副与 ACK，不测宕机重启、云服务、故障切换或绝对不丢数据。
- 清理：两次副本和主进程均关闭并等待退出，临时源码、二进制、私有 RDB/AOF、日志和工作区删除；无 JAR、镜像、容器和共享依赖更改。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8cbe05b1fab508291b39463576c677ad37e07c0e)

## 2026-12-08：Python 承运商线程中的追踪号与任务上下文

- 选题：组件手册已有 Node MDC 类用途与 Python 日志输出，本轮补 Python 同步 SDK 切换线程时的关联信息，不改运单及件数的显式传参。参考 asyncio、contextvars 与 CPython 测试。
- 云端 Debian 13 x86_64／CPython 3.12.16；`python3 -B labs/python-carrier-thread-trace/verify.py`。两真实线程由 barrier 确认重叠；普通 executor 追踪为 None/None，to_thread 分别是 east-42、west-57，2 行 7 件，线程内临时设置未改变父任务，外层仍 None。推迟执行的协程看到 execution 而非 creation。无真实承运商 SDK、日志服务、取消或进程池。
- 清理：`asyncio.run` 收尾线程池；仅内存运行，`-B` 不产生 Python 字节码；不下载依赖、不生成 JAR、镜像或容器。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/81927329ba4aad4113ef8363391e50f598c37622)

## 2026-12-08：Pydantic 运单部分更新与显式清除

- 选题：已有入站别名迁移，部分更新另需区分字段没传、显式关闭、显式清空；参考 Pydantic 字段输出规则和上游测试。
- 云端 Debian 13 x86_64／CPython 3.12.16／Pydantic 2.13.4；`python3 -B labs/pydantic-shipment-field-patch/verify.py`。空请求保留自提和备注；显式 false 改布尔而不动备注；显式 null 清备注而不碰自提；同传两个只改这两项。普通 dump 会套默认值，对照 exclude_defaults/none 分别吞掉关闭/清空。拒绝四份坏值/不可改字段，运单 000042 仍 7 件。仅内存数据，无真实接口及事务。
- 清理：使用既有 Python 依赖，不生成字节码，不下载新包、JAR、镜像或访问容器。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/682923a30f65fc51f906ed51436866152f0d5ce0)

## 2026-12-08：Kustomize 容器重排后复核资源补丁目标

- 选题：已有渲染类型校验与 ConfigMap 版本教程；类型相同的两个容器字段仍可能被位置补丁改错。本轮核对 JSON Patch test 和内置 Deployment 按容器名合并。参考 Kubernetes 官方文档、RFC 6902 和 Kustomize 源仓示例。
- 云端 Debian 13 x86_64，官方 Kustomize v5.8.1 release 资产 SHA-256 核对，Python 3.12.16／PyYAML 6.0.3。`python3 -B labs/kustomize-container-target-guard/verify.py /path/to/kustomize`：两种顺序、五次真实渲染；裸位置补丁错误得到主 200m／指标 500m，守卫遇错非零且无输出；按名在两种顺序都得到主 500m／指标 100m，镜像和内存不变。没有访问 Kubernetes、拉镜像或核对上线资源。
- 清理：临时输入文件、发行包和独立二进制目录都清理；无 JAR、容器、镜像或共享依赖变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fb96e63a54c366663ac19c352584caf0d40b2308)

## 2026-12-08：JDK 完成顺序与发货报表发布门槛

- 选题：已有线程池容量与 Phaser 汇总，本篇对照提交顺序等待导致慢仓挡住可用结果，用完成顺序及时处理已完成分片，同时不发布部分总数。参考 JDK 21 API 和 OpenJDK 回归。
- 云端 Debian 13 x86_64／OpenJDK 21.0.13.1；`java labs/jdk-completion-warehouse-result/CompletionExport.java`。真实线程池和闩锁：按提交顺序第一项不可用而西仓已得 5；完成顺序可先报 5，公开仍 1；东仓 2 齐后才发布 7。错误场景西仓先抛异常，取消尚可中断的东仓，公开仍 1。无真实仓库、文件、HTTP 或不可中断任务。
- 清理：各 executor 已关闭，一次性 JVM 目录删除，源码启动无落地 class/JAR，无镜像、容器和依赖变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ae845868d995f194f650a33ebb2792732c17d6d6)

## 2026-12-08：Apache Arrow 两批账单的分块字典编码

- 选题：已有 Arrow 读写和目录类型保真，合并分批字典列时总额正确仍会校错仓，本轮核对原始编码与业务名称。参考 PyArrow ChunkedArray API 和上游测试。
- 云端 Debian 13 x86_64／Python 3.12.16／PyArrow 26.0.1；`sh labs/arrow-warehouse-dictionary-codes/verify.sh`。真实 Arrow 拼接两张表共四行，两个字典顺序相反。直接按码得 0=1890、1=3100；解码和统一字典后都得 east=1690、west=3300，总额均 4990 分。只测内存列与分组核对、未访问 Parquet 文件、仓库或实际结算。
- 清理：本次临时 wheel 解包目录和临时工作根均已清，pip 无缓存写入，无 JAR、容器或镜像。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fccc1a1dce2779760ceae54ccd5acd864a8c2d31)

## 2026-12-08：PostgreSQL 月台占用区间排他约束

- 选题：已有发货期限和行锁，尚缺开始时间不同但相交的月台预约。核对 PostgreSQL 区间约束、btree_gist 和上游测试。
- 云端 Debian 13 x86_64／真实 PostgreSQL 17.8／btree_gist 1.7／Python 3.12.16／psycopg 3.3.2；`sh labs/postgres-dock-slot-exclusion/verify.sh`。初始 1 条，同月台交叉拒绝约束 no_overlap/23P01；相邻同月台和重叠时间的不同月台均通过，最终 3 条；空区间和双闭区间拒绝 half_open_finite/23514。没做真实迁移、生产业务或并发压测。
- 清理：回环服务、Zonky JAR、私有认证与数据库目录、解包二进制和隔离 pip 均清，无 Docker、镜像或共享缓存写入。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2d0c67c584699db3dd78970a85a47d6e8d88ffbd)

## 2026-12-08：Python Zstandard 多帧发货归档校验

- 选题：现有 Go CSV 流与 Zstandard 字典教程，缺 Python 一次性解码可能只读取第一帧、保留部分结果的示例；参考 python-zstandard 接口和 Zstandard 帧格式。
- 云端 Debian 13 x86_64，Python 3.12.16、python-zstandard 0.25.0、libzstd 1.5.7；`python3 -B labs/zstd-warehouse-frame-boundaries/verify.py`。默认单帧返回 1 行 2 件，单帧严格接口拒绝多余数据；跨帧读到 2 行 7 件。双帧门槛检查帧 EOF、剩余字节和清单摘要，截去最后两字节或追加第三帧都保留旧 1 行 1 件。无真实归档、文件写入、生产和解压资源上限。
- 清理：只用已安装库和内存数据；无临时包、JAR、容器、镜像或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c5e5a95f9df11c78dd3ef562d171e1d6584ec07b)

## 2026-12-08：月台预约的缺省边界与显式 infinity

- 同一已收录教程的后续核对，不计新增篇。PostgreSQL 区间的缺省边界与时间点类型的 infinity 是两回事；仅检查 upper_inf 不能拒绝显式 infinity，实测上界该标志为 false，同时 isfinite 也为 false。
- 同一云端 Debian 13 x86_64，真实 PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2，重跑 `sh labs/postgres-dock-slot-exclusion/verify.sh`。半开有限约束现拒绝空区间、双闭、缺上界与显式 infinity（全为 23514）；同月台重叠仍 23P01，相邻与异月台保留，最终 3 条。无生产库、真实数据或并发压测。
- 清理：回环 PostgreSQL、下载的临时 JAR、数据库、凭据、解包目录、独立 Python 依赖全部清理，没有镜像/容器或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3717168db8611b8a9ca09a7e0c2b4ac1254f694f)

## 2026-12-08：Vector Remap 错误与中止输出各自做字段白名单

- 选题：现有 Vector 手动分类转发；当内建 reroute_dropped 接管错误时原始字段可能回到诊断分支。参考 Vector Remap 文档、v0.62.0 实现与官方发布。
- 云端 Debian 13 x86_64，官方 Vector 0.62.0 musl b78d987、资产 SHA-256 已核对，Python 3.12.16。`python3 -B labs/vector-shipment-dropped-sanitize/verify.py /path/to/vector`。两次本机真实 Vector；原样连接的负对照接到两条拒绝原文，经过独立 remap 后是 1 条合格事件 7 件、2 条只有固定原因的拒绝，无原始备注/message。解析异常和件数为 0 的中止都测；不涉及网络 sink、生产和进程日志全链路脱敏。
- 清理：Vector 子进程退出，临时配置、发行包、二进制与私有目录均已清；无镜像/JAR/容器和共享缓存变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3f2f400f9b4beeab2f0a64533869cd0e959eeb25)

## 2026-12-08：Node.js fetch 发货回执的正文仍在总预算内

- 选题：已有 HTTP 响应长度和连接复用例程，补 Node fetch 先收到头、正文仍需中止的调用边界。参考 Node fetch、WHATWG Fetch 和 Undici 测试。
- 云端 Debian 13 x86_64 / Node v24.22.3，`node labs/node-fetch-shipment-body-deadline/verify.mjs`。真实回环 HTTP：头 200 已观察到，半截 JSON 等到 2 秒总预算中止，旧 1 件不动；503 即使正文像成功也拒绝；完整 200 使回执变 7 件且运单仍为 000021。无真实承运商、代理、吞吐或大响应测试。
- 清理：结束定时器、关闭回环 server 和连接；无 JAR、npm 依赖、镜像、容器或临时下载。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4ac139b0a81a347a6ec092fd31494f6d382c373b)

## 2026-12-08：GNU Make 发货报表与校验清单分组目标

- 选题：已有失败时删除半成品的例程，还需处理命令成功但两份制品不配对。参考 GNU Make 多目标规则和上游 grouped_targets 测试。
- 云端 Debian 13 x86_64／GNU Make 4.4.1／Python 3.12.16；`python3 -B labs/gnu-make-shipment-grouped-outputs/verify.py`。独立目标分别生成 2 次且批次/摘要错配；&: 分组并行请求只生成 1 次，输入未变无新执行；依次删清单、删报表都整组重建，保持批次和 SHA-256 对应及 2 行 7 件。未测生产发布指针、外部读者或构建进程异常退出。
- 清理：make 子进程已结束，临时 CSV、清单、计数文件和检验目录已清；无 JAR、镜像、容器或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8dede9c73deabf80a071c8d65317af516b280402)

## 2026-12-08：lxml 月台清单的 XML Schema 键与引用

- 选题：JAXP 类型校验和 lxml XSLT 已有；补单份清单内部的存在性和复合唯一性，区分不同月台同号。参考 lxml 文档、W3C 身份约束和上游测试。
- 云端 Debian 13 x86_64／Python 3.12.16／lxml 6.1.1／libxml2 2.14.6。`python3 -B labs/lxml-dock-manifest-keys/verify.py`。不存在的月台、同月台重复运单、重复月台声明均按对应约束拒绝，旧东 1 不变；不同月台的文本运单号 000021 合法，汇总东 2/西 5。只测合成单文件 XML 和真实校验器，无生产数据、签名或并发写入。
- 清理：使用既有库，内存运行，无临时包、字节码、JAR、容器、镜像或共享缓存更改。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/11cb555ffba583f8cbdf86177613cc359938d796)

## 2026-12-08：Prometheus 发货积压告警何时保持及解除

- 选题：已有告警采集缺失和 for 触发基础，补 keep_firing_for 对已 firing 的作用与 pending 不受影响，对照 stale 并不证明恢复。参考官方告警规则、测试格式及 v3.16.0 实现。
- 云端 Debian 13 x86_64，Prometheus 官方 promtool 3.16.0/e2e28ad，发行包经 SHA-256。`promtool test rules labs/prometheus-backlog-firing-hold/verify.yml` 为 SUCCESS（26 个 alert 状态断言和 2 个 pending 查询）。分钟 1 至 2 pending 重置；分钟 6 短回零普通规则解除、保持规则不解除；分钟 8 持续回零后 10 解除；分钟 14 stale 保持到 16 解除。只验证合成时间序列与真实规则求值，无线上抓取或通知。
- 清理：发行包、独立 promtool 临时目录删除，未改运行服务、JAR、共享缓存、镜像或容器。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8548cc2f40072311b1ad241dc1e37edb101cf610)

## 2026-12-08：OpenSSL 同签发链下区分网关与设备证书用途

- 选题：已有 TLS 链、有效期、撤销的独立例程，补部署前不把通用链验证当成对应角色的验证。参考 OpenSSL verify、验证选项与上游测试。
- 云端 Debian 13 x86_64 / OpenSSL 3.5.9；`sh labs/openssl-shipment-cert-purpose/verify.sh`。签发两份不同 EKU 的合成叶子，链验证均通过；网关的 sslserver+主机名和设备的 sslclient 通过；交换角色均因 unsuitable certificate purpose 拒绝。在本机离线验证，未做 mTLS 握手、真实域名、设备授权、系统信任库或生产 CA 验证。
- 清理：仅本轮合成 CA/叶子私钥、证书、CSR、配置和日志全部删除，不修改系统信任、JAR、镜像或容器。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/244bf00cbf12b976ee8a436507789eda811002f7)

## 2026-12-08：DuckDB 写入运单时按业务列名匹配

- 选题：已有 CSV/Parquet 输入校验，补暂存表字段同类型且顺序重排仍能成功但语义错位的写入。参考 DuckDB INSERT 文档与上游用例。
- 云端 Debian 13 x86_64，Python 3.12.16，隔离 DuckDB 1.5.0；`sh labs/duckdb-shipment-insert-names/verify.sh` 实跑。两运单按位置为 1690 件/7 分，回滚后按名 7 件/1690 分且文本 ID 保留。错误列名和漏掉必填列均拒绝，正常表不变；未传来源取默认 carrier，显式 NULL 仍为 NULL。只验内存库，无生产、并发或磁盘文件导入。
- 清理：关闭 DuckDB，临时 wheel 解包及私有目录删除，pip 无共享缓存改动；无 JAR、镜像或容器。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1173c7c6be272247021b15adc15a3a805d45d9fe)

## 2026-12-08：tomllib 读取优惠券配置时保留整数分

- 选题：已有 Decimal 业务计算及 YAML 类型教程；补 TOML 到优惠券阈值的输入边界，保留字符串表示的十进制精度并拒绝坏配置。参考 Python tomllib、TOML 数值规范与上游测试。
- 云端 Debian 13 x86_64 / Python 3.12.16 标准库，`python3 -B labs/tomllib-coupon-cent-config/verify.py`。默认读 0.29 后乘 100 截断是 28；Decimal 路径得 29，拒 28/许 29，尾零与整数元均正确。拒 7 份非法配置且仍用旧阈值；仅内存配置和合成金额，未改线上优惠券、支付或配置文件。
- 清理：不下载依赖，无私有制品、JAR、镜像、容器或共享缓存变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d9c6b182435512b46da0540863436a4c8375e74f)

## 2026-12-08：Python sqlite3 发货批次完整回滚

- 选题：已有 SQLite 外键、保存点、UPSERT 用法，缺 Python 驱动执行脚本与业务事务的交界。对照 CPython 驱动和 SQLite 官方事务说明。
- 实测：隔离 Debian 13、CPython 3.12.16、SQLite 3.53.1，运行 `python3 -B labs/sqlite-python-shipment-script-transaction/verify.py`；独立读连接确认 legacy `executescript()` 失败仍留下 READY 与 2 件；参数化写法失败无新批次且旧 1 件保留，修正后新批次 7 件。仅合成数据，不含并发压测或真实运单。
- 清理：临时数据库与测试目录自动清除，无 JAR、镜像、容器或共享依赖改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83cda90ed0d361a79c7881aea8d9d12a1a445909)

## 2026-12-08：jsonschema 扫码时间格式校验

- 选题：已有 Schema 组合和未知字段门禁，未覆盖写了时间格式仍被 Python 检查器放过。对照 Draft 2020-12 与 jsonschema 官方实现。
- 实测：Debian 13、CPython 3.12.16、jsonschema 4.26.0 与 RFC 3339 validator 0.1.4；用两组隔离 wheel 和 `python3 -S -B labs/jsonschema-shipment-timestamp/verify.py` 对照。仅安装基础包时启动自检退出 2，补足可选检查器后拦截缺时区、2 月 30 日、错误偏移和数值类型，只有 `000021` 及其 +08:00 时间进入内存接收端。无真消息队列或真正业务数据。
- 清理：两组隔离 Wheel 解包目录和验证临时目录已删除，没有镜像、容器、JAR 或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fcd3b5ae99f8caa6dfc37d4c7a35ade8b3b4dc7e)

## 2026-12-08：PostgreSQL 跳锁领取与回执代数

- 选题：既有 MySQL 跳锁、PostgreSQL 行锁超时与通知例程；缺 PostgreSQL 发货任务的一次领取、不同工作者连线与到期后的回写门槛。依据 PostgreSQL 17 SELECT/UPDATE 和上游隔离测试。
- 实测：Debian 13 x86_64、实际 PostgreSQL 17.8 和 psycopg 3.3.2；`sh labs/postgres-shipment-lease-claim/verify.sh`。三个工作者和独立读连接确认锁住 000021 时 000022 先提交，首事务回滚后可领取 000021；到期边界代数 1→2，旧代与重复回执均更新 0，最终两单 DONE。未验证外部发货副作用、吞吐或队列公平性。
- 清理：停止本轮回环数据库，校验后使用的 PostgreSQL 包、解包、数据、日志、隔离依赖与临时凭据已删除；无容器、镜像、共享依赖变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/df1ca5e295fed3cd4d55ccd595ff24ccb3cf9a00)

## 2026-12-08：GNU findutils 发货分片门禁

- 选题：已有 Make 目标失败和成对生成，缺落地分片路径的无歧义传递，以及两个命令退出结果的共同门槛。检查 GNU findutils 4.10.0 发布源码的 xargs 手册、Bash 管道文档。
- 实测：Debian 13 / Bash 5.2.37 / GNU findutils 4.10.0；`bash labs/findutils-shipment-batch-gate/verify.sh`。空格和换行文件名均正确；坏分片触发 xargs 123，两个已暂存但旧 1 件未改；目录错误关闭/开启 pipefail 返回 0/1，空批次拒绝；修正后 2 条、7 件。只用单行简化样本，无真实报表、并行或掉电场景。
- 清理：GNU 手册源码压缩包、所有暂存分片和临时报表已清除，无 JAR、镜像、容器或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/430dc053f6cf7addebb11597f1f2df2cf045b644)

## 2026-12-08：Git bundle 离线发货契约增量

- 选题：已有 archive 和浅克隆祖先核对，缺有前置对象的 bundle 在隔离仓库如何接收。对照 Git 官方手册与 v2.56.1 实际前置对象测试。
- 实测：Debian 13 / Git 2.56.1；`sh labs/git-bundle-shipment-contract/verify.sh`。空仓列得到增量头却验证失败、确切缺基线提交且无 release ref；完整基线导入后读修订 1，增量只取到候选，核对祖先、独立文件摘要和已审 SHA 后才快进到要求仓库字段的修订 2。仅临时本地仓库，不验证签名或部署。
- 清理：两份测试仓库、bundle、摘要和拒绝日志自动删除，无 JAR、容器、镜像或共享依赖修改。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca7c5368952c7dd54592ece04755d43460295c3a)

## 2026-12-08：Caddy 发货入口路径合约

- 选题：已有 Caddy TLS、主动健康与预压缩，缺统一入口前缀和旧上游资源路径如何衔接。对照 handle_path、handle 及 v2.11.9 重写代码。
- 实测：Debian 13 / Python 3.12.16 / 官方 Caddy 2.11.9 Linux amd64，发布包 SHA-512 核对通过。`python3 -B labs/caddy-shipment-path-contract/verify.py` 接本轮绝对二进制路径，两次运行均通过。真实回环 Caddy + Python 上游：原前缀 HTTP 200 实为兜底；剥离后同为 200、000021/east/7 件，核对上游记录的查询，裸前缀与相邻路径 404 且未到后端。无生产、TLS 或压测。
- 清理：两次启动的试验代理/HTTP 上游已退出，日志和配置临时目录、官方压缩包、SHA-512 清单与二进制均已删除，无容器、JAR 或共享依赖操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/255845326ee2af2a3d41129c04ad907d1888477f)

## 2026-12-08：Alertmanager 发货告警的同仓抑制

- 选题：已有 Webhook 分组合并，缺 equal 把缺失标签和空值视为相等时的漏报对照。比对官方 inhibit_rule、Alerts API 和抑制源码。
- 实测：Debian 13 / Python 3.12.16 / Alertmanager 0.35.0（8cf67a8，Linux amd64 发布包 SHA-256 已核对）。`python3 -B labs/alertmanager-warehouse-inhibition/verify.py` 接本轮 alertmanager 与 amtool 的路径，两种配置均通过检查；先提交源再提交目标，独立 API 核对 inhibitedBy，真实回环 Webhook 仅收西仓；加两个非空匹配后收西仓、空标签、缺标签，东仓仍被抑制。最终脚本连续两次通过。早期同时投递的实验出现过已开始通知的竞争，所以未宣称同时到达必然抑制。不测试 Prometheus 采集、HA 或值班平台。
- 清理：本轮 Alertmanager 与 Webhook 进程退出，临时配置/日志、校验清单、压缩包和两个二进制删除，无镜像、容器、JAR 或共享依赖修改。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d99353b3b031c9f11cfbc59a3a58dddc9ff64118)

## 2026-12-08：pandas 仓库到账覆盖核对

- 选题：已有 pandas 的时间和连接例程，缺值班常见的未上报、真实零、金额未知以及缺仓金额在汇总时如何区分。核对 pandas 2.2 API 和分类测试。
- 实测：Debian 13 / CPython 3.12.16 / pandas 2.2.3，`python3 -B labs/pandas-warehouse-coverage/verify.py`。对照传统参数东/西/南均为零且漏金额，修正后东实收 0、西金额未知、南无行，缺仓 1190 分；4 条均纳入覆盖核对。仅内存样本，不接生产数据或看板。
- 清理：进程退出后无持久生成物，未安装共享依赖，无镜像、容器或 JAR。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9823ac2a0881350915d0d5a683e160fd353477ae)

## 2026-12-08：ClickHouse 事件数组与运单重试率

- 选题：已有发货版本、价格和历史成本查询；缺 ARRAY JOIN 后事件粒度与运单粒度的差别。核对 ClickHouse ARRAY JOIN 文档、上游数组示例和 chDB。
- 实测：Debian 13 / Python 3.12.16 / chDB 4.5.1 / ClickHouse 26.11.1.1，隔离 wheel 后以 `python3 -B labs/clickhouse-shipment-array-grain/verify.py` 两次跑同一入口；普通展开 4 事件/2 重试/2 张可见单；左展开 5 行含占位/3 单/1 张有重试；原运单粒度 3/1/1（总/重试/无事件）。不推断旧生产引擎、性能或集群。
- 清理：隔离 wheel、临时引擎工作区已删除；无共享缓存、容器、镜像或 JAR。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/30a33c41998634e88bcf0e55ef2f641f45b3e7da)

## 2026-12-08：Caffeine 单条报价有效期

- 选题：已有异步刷新、批量回源、权重和 HTTP 失败用法；缺新报价换入时不能沿用旧有效期。对照 Caffeine 3.2.3 Expiry 和时间淘汰说明。
- 实测：隔离 Debian 13 / JDK 21.0.13.1 / Caffeine 3.2.3；`sh labs/caffeine-quote-validity/verify.sh`。真实库+可控 ticker，t=3 更新至 t=5、t=4 读取不续期；t=5 旧规则仍读 1290 分，新规则不命中；其他商品 t=12 独立过期，已失效报价无返回。仅 JVM 内合成场景。
- 清理：示例和复跑的 JAR 与独立下载目录已删，未改共享 Maven 缓存，无容器或镜像。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ef4202fa0f0cc650b4c0ee84037f0939f1bbbb0b)

## 2026-12-08：Jackson 3 整数库存快照门禁

- 选题：Jackson 已有运单别名与事件类型例程，缺字段类型变更时 Java 可能不报错地截断库存。对照 3.x 反序列化特性。
- 实测：Debian 13 / JDK 21.0.13.1 / Jackson Databind 与 Core 3.3.0、Annotations 2.23，`sh labs/jackson-stock-quantity-coercion/verify.sh`。默认 3.75→3、字符串 5→整数 5；严格绑定及业务校验拒 6 条、均保留 7 件；有效 SKU 000021 整数 0 更新为售罄。仅 JVM 合成快照，不含 Broker、生产、并发或旧 Jackson 版本。
- 清理：三个 JAR 与临时安装路径删除，未动共享依赖或任何镜像。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/64e77765418220e1273dbd31c33902d9e0e2f7b6)

## 2026-12-08：Protobuf FieldMask 部分更新库存

- 选题：已有 Protobuf JSON 转发与 Buf 兼容，缺二进制默认零和 repeated 追加行为影响 PATCH。对照官方字段掩码规范。
- 实测：Debian 13 / Python 3.12.16 / protobuf 6.33.5，隔离 wheel 跑 `python3 -B labs/protobuf-stock-field-mask/verify.py` 两次。正文无零值字节，units 掩码仍 7→0、SKU与仓库不动；默认追加东+西，指定替换只留西且显式空可清空；空、未知、只读和负数均保留先前快照。仅真实消息运行时，无 RPC/数据库。
- 清理：隔离 wheel 解包目录删除，没有容器、JAR、镜像或共享缓存使用。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ec4c47bb121427a2eafa7f97245b47b1577e0626)

## 2026-12-08：JDK URI 基础地址的版本目录

- 选题：已有服务端 Caddy 路径重写与 JDK 重试/正文预算，缺客户端 URI 合成丢版本路径的实测。对照 JDK URI 和 OpenJDK 实现。
- 实测：Debian 13 / JDK 21.0.13.1，`java --add-modules jdk.httpserver labs/jdk-uri-shipment-endpoint/Verify.java` 两次通过。真正回环 HTTP 客户端与服务端收到三条请求，都是 200，缺尾斜杠丢 v1、相对路由有前导斜杠丢目录，两次均兜底；正确目录加相对路由保留完整版本路径/warehouse=east，返回 000021,7。未接真实承运或 HTTPS。
- 清理：本轮两个 JDK 组件已关闭，无编译包、JAR、日志、容器、镜像或共享依赖改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48b4630c8d5790a9821a4e664152d2447ac73744)

## 2026-12-08：Reactor 报价订阅上下文

- 选题：已有 Reactor 报价顺序与 OTel 线程跨接入，缺 Reactor Context 可见方向、同线程不同订阅的隔离。参照官方 Context 参考及 deferContextual 实现。
- 实测：Debian 13 / JDK 21.0.13.1 / Reactor 3.9.0 / Reactive Streams 1.0.4，`sh labs/reactor-carrier-request-context/verify.sh`；实际切工作线程入口 ThreadLocal 不在，错误方向读不到。共享同一 worker 上两个订阅各取 quote-east/quote-west，新订阅不继承。仅 JVM，不含 WebFlux、MDC 或实际下游。
- 清理：两个 JAR 和本轮临时目录删，Scheduler 已释放，无镜像、容器或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b9e1382b3410d2cd79f459c6199310def5112dab)

## 2026-12-08：Arrow 首行缺运费时固定 Parquet 列

- 选题：已有 Arrow 字典分块与 IPC，缺字典转 Table 时按首行推断导致整列丢失。核对 from_pylist 和 Parquet 读写官方说明。
- 实测：Debian 13 / Python 3.12.16 / PyArrow 26.0.1 隔离 wheel，`python3 -B labs/arrow-parquet-late-fee/verify.py` 两次通过；首行缺字段时自动推断只保留运单号。显式类型后读回未知、1190、0 分和原样文本号；拼错键、非整数、缺运单号均保留上一份文件。只验证本地真实 Parquet，不做生产兼容或掉电耐久判断。
- 清理：临时 Parquet、隔离 wheel 与目录均已删除，没有镜像、JAR 或共享依赖变动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/281e139f4c21af6071eb620db41fcc4af8975228)

## 2026-12-08：asyncio Queue 确认与对账发布

- 选题：已有 TaskGroup 和线程取消示例，缺有界队列 get/task_done 与报表提交的不同语义。依据 CPython 3.12 Queue API 和实现。
- 实测：Debian 13 / CPython 3.12.16，`python3 -B labs/asyncio-shipment-queue-ack/verify.py` 两次。漏 task_done 即使队列空依然超时；确认拒绝的 000022 后队列真正排空，旧报表 1 件不动；修正后 3 单 10 件。仅单进程内存，不验证崩溃恢复或 Broker。
- 清理：工作者均退出，无持久改动、镜像、容器、JAR 或共享缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d575f6ae8e50c71f3e7d0d102d948e219bad2a2e)

### 同段未发布选题：Maven 资源过滤占位符

- 用 JDK 21.0.13.1 启动 SHA-512 核验后的 Maven 3.9.11；隔离空本地仓库无法从 Maven Central 解析 maven-resources-plugin:3.3.1，Java 报 DNS 暂不可用，资源目标未执行。未绕过云端限制、未发布未验证教程、未计教程数。独立解包、临时仓库和试验夹具已清理，未使用共享 Maven 缓存。

## 2026-12-08：Lucene 商品命中数下限

- 选题：已有刷新、价格字段和同义词，缺 TopDocs 命中数为何不是精确总数。读取 10.6.0 IndexSearcher 和 TopScoreDocCollector。
- 实测：Debian 13 / JDK 21.0.13.1 / Lucene 10.6.0，`sh labs/lucene-match-count-threshold/verify.sh`。真实 2400 项内存索引：scanner 返回 5 项、总数下限 1001，同读者 count 为 2205；shelf 明确 EQUAL_TO 195。不测试集群/真实目录、性能或生产索引。
- 清理：索引与读写器关闭，临时两份 JAR 与目录清理，无容器、镜像或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c86cef5df977c9598d4631f2014758d713c50b73)

## 2026-12-08：PostgreSQL 跨行月台约束

- 选题：已有行锁等待、队列租约和排他区间，缺两事务更新不同行时仍存在的全局约束偏斜。对照 PostgreSQL 17 事务隔离说明。
- 实测：Debian 13 / PG 17.8 / psycopg 3.3.2，`sh labs/postgres-last-dock-serializable/verify.sh`。真实回环 PostgreSQL 两工作连接先各见 2；Repeatable Read 独立行双提交，活跃 0；Serializable 一次 40001，全量重试发现只剩 1 并拒绝，观察连接确认仍为 1。无真实货仓、性能或外部副作用。
- 清理：本轮 PostgreSQL 进程停止、下载的已校验 JAR、隔离依赖、数据目录与日志删除，无容器、镜像或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/aa4b578fa0295163b3479cc39b0d4be6346a01ff)

## 2026-12-08：OpenTelemetry 短时发货批次刷新与关闭

- 选题：已有上下文传播与批次链接，缺批处理器未到时间时短任务如何区分结束 Span 和导出。核对 OTel Trace SDK 与 Java 1.68.0 BatchSpanProcessor。
- 实测：Debian 13 / JDK 21.0.13.1 / OTel Java SDK 1.68.0，`sh labs/otel-shipment-export-flush/verify.sh`。真实批处理器定时未到，输出 0；forceFlush 接收已结束 load+pack 两条，仍活动 dispatch 没有；end 后 shutdown 接收第 3 条并关闭导出器。接收器在内存，不是 OTLP 后端确认。
- 清理：SDK 关闭，JAR 和隔离下载目录清除，不动共享依赖、镜像或容器。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/37e02a7ef5780bef403d995b66e949ddf36d2a97)

## 2026-12-08：JDK 停机时取消尚未到期的补发

- 选题：已有取消/替换订单定时器和失败轮询，缺旧实例正常关闭时未到期补发的执行差异。比对 JDK 21 实现与关闭文档。
- 实测：Debian 13 / JDK 21.0.13.1，`java labs/jdk-delayed-shipment-shutdown/Verify.java` 两次。默认已有延时任务仍执行一次；关闭执行策略后 Future 取消，补发 0，两次正在运行的工作皆完成，关闭后新提交均拒绝。仅本 JVM 的尚未到期待办，不验证已到期取消、服务集群或外部投递。
- 清理：线程池关停并确认终止，源码模式未生成 JAR、日志或构建目录，无镜像或共享依赖改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b8e6bd17abf076818d564ee6d644196f71c010c2)

## 2026-12-08：H2 发货测试夹具生命周期

- 选题：已有 H2 对账数据与 Spring Batch 示例，缺关闭最后 JDBC 连接后同名内存库为何变空。核对官方 in-memory / SET DB_CLOSE_DELAY。
- 实测：Debian 13 / JDK 21.0.13.1 / H2 2.5.252，`sh labs/h2-shipment-fixture-lifetime/verify.sh`。两个专用随机名内存库；重叠连接读到 2 件，默认最后关闭后 IFEXISTS 90146。设置 delay=-1 重连仍为 7，显式 SHUTDOWN 后再次 90146。不测试文件库、重启或真实连接池。
- 清理：专用 H2 内存库释放，临时 JAR 与目录删除，无容器、镜像或共享依赖更改。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ea86e1c0a54cdd4edc4d7982dbccdea714ab7b10)

## 2026-12-08：Loki 新旧发货日志混写

- 选题：已有 Fluent Bit 多行与 Loki 查询概要，缺 LogQL 指标拒绝错误管道且坏日志仍可查的真实对照。核对官方管道错误与 Loki 查询/推送 API。
- 实测：Debian 13 / CPython 3.12.16 / 官方 Loki 3.7.10（c792f585，Linux amd64 压缩包 SHA-256 核对）。`python3 -B labs/loki-shipment-json-errors/verify.py` 接绝对二进制路径两次。合成混合日志经真实回环写入，未过滤指标 HTTP 400 JSONParserErr；先筛无错再聚合，东1西1；另跑日志查询仍见一条原始坏行。未连 Grafana、生产采集或其他 Loki。
- 清理：本轮 Loki 进程退出，二进制、压缩包及校验清单、测试存储和日志目录均删除，无镜像、容器、JAR 或共享依赖操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ea87b8f6154f194b7b03dcbf448201257702ad4)

## 2026-12-08：Maven 资源过滤与运行时地址

- 选题：接续前面的 Maven 资源过滤候选，已有 Enforcer 依赖检查但无构建与运行时占位符隔离。对照 Maven Resources 过滤说明、3.3.1 参数实现。先前 Java 直接解析仓库失败；本次用正常 Maven proxy 设置复用云电脑已提供的批准网络，并用独立本地仓库，未改系统或共享设置。
- 实测：Debian 13 / JDK 21.0.13.1 / Maven 3.9.11 官方包 SHA-512 校验通过 / Resources Plugin 3.3.1，`sh labs/maven-resource-delimiters/verify.sh` 使用本轮临时 settings。两构建成功，版本均 1.2.3；默认分隔符会固化假地址 https://build.invalid，禁默认分隔符后输出仍为 `${WAREHOUSE_ENDPOINT}`。只核对真实插件产出的文本，不使用真实端点或测试 Spring 绑定。
- 清理：临时 settings、Maven 分发包及解包、隔离依赖仓库、输出资源全部清理；未写共享 Maven 缓存，无容器或镜像。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4150b8f62e638afae20ea15a0035eae4a8b71648)

## 2026-12-08：SQLite 库存审计迁移按业务结果验收

- 选题：现有 SQLite RETURNING 例程关注触发器运行后返回的值，本轮覆盖 DDL 可成功但触发器因 UPDATE OF 错列未运行。
- OpenAI 云 Debian 13 x86_64，Python 3.12.16 / SQLite 3.53.1，运行 `python3 -B labs/sqlite-warehouse-trigger-columns/verify.py`。独立读连接实见错列时已提交 6 件但审计 0；改用 AFTER UPDATE + WHEN 后备注及同值无审计，6→0 恰 1 条；未提交的 0→2 与对应记录均回滚。未验证并发、历史回填或投递。
- 临时数据库目录退出后不存在；未生成 JAR 或下载镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7c6f06c96c258b0cc40246309cbe04e4d7ebb3a1)

## 2026-12-08：GNU Make 输出目录为顺序依赖

- 选题：与已有的失败产物、分组目标不同，本例覆盖批任务同用输出目录时的无关 mtime 变化。
- Debian 13 x86_64 / GNU Make 4.4.1 / CPython 3.12.16，运行 `python3 -B labs/gnu-make-warehouse-stage-order/verify.py`。两个目标首次建目录和生成，内容 8 件；随后新旁文件使普通依赖多执行 1 次，顺序依赖 0 次；只在真实 CSV 更新后两个各重跑 1 次，读回 0 件。用 make -q 和调用记录交叉校验。未验证并发发布或远端文件系统。
- 临时 CSV、目录和记录自动清理，无 JAR、容器或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b10bd571af47101d5aa8fe75b221a80067a6a6a9)

## 2026-12-08：etcd 切换路由按完整修订提交

- 选题：前有 Watch 压缩重建与 ModRevision 防旧写，补同一修订含多个事件时的客户端断点风险。
- Debian 13 x86_64 / etcd 3.6.8 官方 Linux 包 SHA-256 cf9cfe91a4856cb90eed9c99e6aee4b708db2c7888b88a6f116281f04b0ea693 / CPython 3.12.16 / SQLite 3.53.1；`ETCD_BIN=... python3 -B labs/etcd-route-watch-revision-group/verify.py`。真实 Watch 一次返回 4/4/5。过早使用 4+1 只能取后续标记；在断点 3 恢复得完整两条。故意中断半组后读回东开西关、断点 3，完整应用后东关西开、断点 4。无集群故障、分片或真实接单测试。
- 真实单节点、数据目录、SQLite 和日志随验证清理；本段隔离发行包仅留至独立重跑，无 JAR 或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1067377c06d01eb3030e0ef325f84723825e04b6)

## 2026-12-08：Jayway JsonPath 对账不要分别抽列再按位置配对

- 选题：现有 JSONata 做字段映射、JSON Schema 做输入约束，本次补 Java 通配投影因缺字段缩短导致的行身份风险。
- Debian 13 x86_64 / JDK 21.0.13.1 / JsonPath 2.10.0 / json-smart 2.6.0；`sh labs/jsonpath-shipment-fee-alignment/verify.sh`。输入 4 张，默认金额仅 `[1190,null,0]`；填充 `[1190,null,null,0]` 不区分缺失，REQUIRE_PROPERTIES 拒绝缺字段；按原行得 000042=1190、000043 缺字段、000044 未知、000045=0。只测本机合成 JSON，不接真实结算。
- 一次性 JAR 由脚本删除，已核对本段目录无 JAR；无容器或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/72fc5c906b63396dd90ad24f45f9e206958a1ce7)

## 2026-12-08：SQLAlchemy 嵌套路由配置以独立会话重读

- 选题：已有 SQLAlchemy 版本列处理并发覆盖，本轮处理单编辑者下嵌套 JSON 修改没有被 ORM 跟踪的问题。
- Debian 13 x86_64 / CPython 3.12.16 / SQLAlchemy 2.1.9 / SQLite 3.53.1；按 requirements 安装至本轮目录，再运行 `python3 -B labs/sqlalchemy-carrier-nested-config/verify.py`。对象就地改 5，commit 后新会话仍为 3；顶层开关可持久化；复制、改副本并整值赋回后真实读到 5；flush 8 后回滚仍读 5。不是跨会话刷新或并发合并测试。
- 临时 SQLite 库与连接随脚本关闭；安装依赖仅留独立目录等本段重跑后精准清理，不动共享缓存。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ab29fb8b06c1d81cedfc6e4a3fb5ed78a3cebb01)

## 2026-12-08：Python configparser 仓区必填配额不静默继承

- 选题：已有配置例程关注 YAML 解析类型和 Java 优先级；这里覆盖 INI 多层加载能在缺必选文件/字段时成功，以及坏语法的半修改影响。
- Debian 13 x86_64 / CPython 3.12.16；运行 `python3 -B labs/configparser-picker-required-layer/verify.py`。普通读缺文件/字段时退到 80，语法损坏虽报错但解析器已显示 40；严格每层独立加载拒绝缺文件、坏语法、越界、缺字段与 DEFAULT，生效值始终 12；修复后实读 18。未验证并发加载或真实仓调度。
- 所有本轮临时 INI 实际清理；无共享缓存、JAR、镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d9d393c3d35e1f4ae824649790b9a590b78d25e9)

## 2026-12-08：FastAPI 实际响应与公开模型边界

- 选题：已有 FastAPI 生命周期/连接复用与 Fastify Schema 示例，本轮聚焦 FastAPI 手写 Response 和默认数据返回两条通路。
- Debian 13 x86_64、CPython 3.12.16、FastAPI 0.141.1 / Starlette 1.6.0 / Pydantic 2.13.4 / HTTPX 0.28.1，`python3 -B labs/fastapi-carrier-response-boundary/verify.py`。四个应用的 OpenAPI 同样只列三个公开字段；真实 ASGI 默认返回仅公开字段并保留 0，直接 JSONResponse 反例多出合成标签，先 validate/dump 后手写返回恢复公开结果；错误字符串件数为 HTTP500。无外网服务、真实数据或鉴权测试。
- 内存测试未生成 JAR、镜像或运行产物，不动共享依赖。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/229094368e3908d9d0a36dc8236e90bcb8d64c5b)

## 2026-12-08：SQLite 分块发货缓存验完整后换版

- 选题：SQLite 既有审计、回滚和备份教程没有覆盖通过 incremental BLOB 按块写入、精确长度校验和预分配零的问题。
- Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.53.1，`python3 -B labs/sqlite-shipment-blob-staging/verify.py`。真实文件库中，截短/越界/摘要不符均被拒；第二连接始终读回旧版本 7 和旧字节。正确 5 字节分块后读到版本 8、24 字节，含 NUL，SHA-256 为 43d31d0d05c5e92f5e5872439818d29273be468b0c0d012b456dbfb7a6b3a981。未验证网络、并发写入和断电。
- 临时 SQLite 文件已删除，不生成 JAR 或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/630e83e86fd152c96c5c96d005b36d5e3d0bae79)

## 2026-12-08：Surefire 空测试门禁暂未收录

- Apache Maven 3.9.11/JDK 21 已启动，但在解析 maven-resources-plugin 3.3.1 时，云端为 Java 配置的本机代理拒绝连接，尚未执行 Surefire，本段不收录未验证示例。单段独立 Maven 下载、仓库和配置不进入共享缓存，在收尾时删除。

## 2026-12-08：Prometheus 经典直方图先按桶汇总再计算 P95

- 选题：现有记录规则覆盖成功率与缺测，也有 native histogram；补经典累计桶聚合与平均分位数的差异。
- Debian 13 x86_64 / 官方 promtool 3.16.0，Linux x86_64 包 SHA-256 `68727009472a2c02e1ff7f062fd5b3e637285bffc8fc2d340c76fb449d6e0f34`。`promtool check rules .../rules.yml` 加 `promtool test rules .../tests.yml` 均通过。实际 PromQL 四舍五入毫秒断言：总体 96、东 1900、西 95、错误平均 998；250ms 示例阈值正确总体不报警，错误平均超线，东仓单独仍可见。合成 counters，未接真实指标、native 或混合桶版本。
- 发行包和 promtool 留独立目录至精确检出重跑后删；未启动服务，无 JAR 或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/21bec5db744d769c3de5f37e389ddf65373d85d9)

## 2026-12-08：PostgreSQL 全局默认作用域唯一

- 选题：已有库约束、索引与租约示例；本轮补业务把 NULL 明确定义成全局作用域时普通唯一键对 UPSERT 的陷阱。
- Debian 13 x86_64，PostgreSQL17.8（Zonky 17.8.0 Linux SHA-256 5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810）、CPython3.12.16、psycopg3.3.2；`sh labs/postgres-carrier-default-quota/verify.sh`（云端复用本段已验临时二进制和驱动）。真实库两次 NULL 默认写在普通 UNIQUE 得 12、18 两条；NULLS NOT DISTINCT + UPSERT 后新连接实见 A 全局18、A 东仓6、B 全局5。随后冲突 INSERT 返回 23505。单节点回环，无线上迁移、鉴权体系或并发顺序测试。
- 每个实际实例/数据已删除；独立下载 JAR、解包二进制及依赖仅留到最终检出重跑后删，无镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eed6441db16911ca6f552a4063440871b1c71753)

## 2026-12-08：Python lru_cache 冷报价同键重复加载

- 选题：已有 Caffeine 与 Go singleflight 等方案；补 Python 标准库缓存线程安全仍可能重复查询，测试不同仓不被同一把锁串行。
- Debian 13 x86_64 / CPython3.12.16，`python3 -B labs/functools-warehouse-quote-cold-load/verify.py`。真实 Python 两线程屏障验证默认同键加载2次，报价各1190；仓锁放到缓存函数外以后调用1次且返回不变；独立仓的两个实际加载能同时过屏障，各得1190/1290。合成内存下游，不测试多进程、异常恢复或真实报价接口。
- 无文件、JAR、镜像或运行残留。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2e155103f89a2ba2e4c2c284d5507c1db6a01cc9)

## 2026-12-08：Python packaging 按已验证补丁线选规则包

- 选题：现有 pip 摘要和 uv 锁分别解决制品完整性和依赖复现，本例帮助业务更新器限制候选版本范围。
- Debian 13 x86_64 / CPython3.12.16 / packaging26.4，`python3 -B labs/packaging-warehouse-patch-selection/verify.py`；预装与独立 pip 目录均实跑。词法错选1.4.9；PEP 440 限1.4.2补丁线的稳定上游版本选1.4.10，另隔离坏版本；同批只有 RC、本地补丁或1.5.0时保留正在用的1.4.9；宽 `~=1.4` 会放行1.5.0。未安装任何例程规则包、未验证 pip 完整解析或真实制品库。
- 单轮隔离的 packaging 下载和依赖目录，最终检出复跑后删。无 JAR、容器或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e4038f03ec0739e31cba099744b3b0fd32fde709)

## 2026-12-08：Python 日志队列满时独立计数丢弃

- 选题：现有单写端轮转演示能完整回放足够容量的日志；本轮测有界缓冲满时默认处理器的真实行为及可观测性。
- Debian 13 x86_64 / CPython3.12.16，`python3 -B labs/python-logging-bounded-shipment-queue/verify.py` 连跑三次。两条合成业务运单均完成，真实 QueueListener 在非阻塞默认和计数处理器中都只收到 000042；加独立计数后报告精确 1。只验证单进程真实队列与监听，不是磁盘审计、跨进程或崩溃测试。
- 监听线程正常退出；无临时文件、JAR 或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f5b0ce34830dfbd1b444f8fbf498b55e25c6f98e)

## 2026-12-08：HTTPX 合成回环代理路由区分相同 HTTP200

- 选题：已有 HTTPX 下载预算/重定向，补应用启动环境所选代理与状态码不代表实际源站。仅本轮两回环合成接收端，第二端不转发，不改部署实际代理。
- Debian 13 x86_64 / CPython 3.12.16 / HTTPX 0.28.1，`python3 -B labs/httpx-warehouse-proxy-environment/verify.py`。最初继承无关 SOCKS 配置使缺 socksio 初始化错误，改为在测试作用域明确指定全部合成代理变量并恢复原环境，不装 SOCKS。实测合成代理收到绝对 URL 一次，专用 NO_PROXY、隔离客户端让真实合成源两次收到路径且返回 6 件，三个 HTTP200。未测 HTTPS、外部代理、真实生产规则或证书。
- 两个临时 HTTP 服务线程退出，无 JAR、容器、图片或共享文件。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8af51908ccfb40e4b4efdf3936b9f1839e146358)

## 2026-12-08：H2 JDBC 带偏移扫码时间与 UTC 截止

- 选题：已有 H2 内存夹具、事务与 PostgreSQL 日报时段，本轮补 H2 JDBC 的同表对照与读会话变时区。
- Debian 13 x86_64 / OpenJDK21.0.13.1 / H2 2.5.252（JAR SHA-256 `90b11dc413da82070ef15fc943282c1408e6ffd34fa68998335fea8603b5ff20`），`sh labs/h2-warehouse-scan-offset/verify.sh`。实际两笔 wall 均09:00，换 -04:00 的读连接仍读回东京 +09:00、上海 +08:00，按绝对时刻返回东京00:00Z后上海01:00Z，严格小于00:30Z只有东京。不是其他数据库、地区规则或真实业务迁移验证。
- Java 源码运行使用临时内存库，进程结束释放；隔离 JAR 留待最终独立重跑之后删除。无容器或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6bba3e1c2640b84cee5e19184d3f1de7e8ed8751)

## 2026-12-08：PostgreSQL 17 发货过账的整笔事务时限

- 选题：已有发货截止时钟、锁与租约教程，本轮验证只限单句仍可能超业务时限并真实提交。
- Debian 13 x86_64 / PostgreSQL17.8（Zonky 17.8.0 Linux SHA-256 5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810）/ CPython3.12.16 / psycopg3.3.2，使用本轮已核二进制执行 `sh labs/postgres-shipment-transaction-budget/verify.sh`。单句 1 秒、两次 650ms 实际过账；整事务 1100ms 在第二步触发 25P04 且连接关闭，新读连接看到对照已过账1、限时批次未过账0。未验证连接池、真实业务和跨服务作用。
- 每次回环服务器/隔离数据库已清理，阶段 JAR、解包二进制和独立驱动待最后重跑再删；无镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/61bee1e49449f28c5adbd9cf6cfecfb476fa11ba)

## 2026-12-08：JaCoCo 优惠券阈值的行与分支覆盖

- 选题：现有测试门禁组件还没有本地对照关键方法行覆盖与结果分支，补货币边界中“已运行此行”的误读。
- Debian 13 x86_64 / JDK21.0.13.1 / JaCoCo 0.8.14，`sh labs/jacoco-coupon-branch-coverage/verify.sh` 用官方 agent + CLI 独立 exec/XML；100.00 合格的单测试 LINE 1/1、BRANCH 1/2，再跑 99.99 不合格后 LINE 仍1/1、BRANCH 2/2。校验方法级 XML，不声称联合业务、其他分支或 Maven Surefire 已验证。
- 本次 exec、class、XML 随脚本临时目录删除；agent/CLI 独立 JAR 留至最终检出复测后清除。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/82b10913c0e56637f06cdc218b0502bca620e139)

## 2026-12-08：Redis Streams 接管后的迟到确认

- 选题：已有 Redis Streams接管/进度/裁剪，本轮补接管后普通 XACK 不按客户端所有权校验的 PEL 风险。
- Debian 13 x86_64 / CPython3.12.16 / Redis7.4.12（官方源码 SHA-256 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924，本轮 make -j4 MALLOC=libc OPTIMIZATION=-O1），`python3 -B labs/redis-stream-owner-ack-guard/verify.py ...redis-server ...redis-cli`。真实回环单实例：接管后旧普通 XACK 意外返回1，PEL/后继接管为空，XRANGE 有原记录；脚本检查 owner 与实际投递次数后旧 owner 和旧次数均0且保留 B/2，持久化合成结果后正确 ACK 1、重复0。仅 ACK 栅栏，不证明旧 Worker 数据库写入被拦或业务恰好一次。
- 真实临时 Redis 进程、数据与日志已清；源码/编译仅留独立目录待最终重跑后删，无 Docker、镜像或共享缓存处理。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c61721a6b34369b443e6a305cac44f9ed688b080)

## 2026-12-08：Python JSON Patch 副本提交与精确指针

- 选题：已有 Kustomize 下标保护，补原生运行时库的 in_place 与业务快照提交。
- Debian 13 x86_64 / CPython3.12.16 / jsonpatch1.33/jsonpointer3.0.0，隔离依赖目录，`python3 -B labs/jsonpatch-warehouse-atomic-candidate/verify.py`。真实库执行旧修订测试前已就地改额度 9 而版本仍7；先副本后整体提交拒绝旧版本或 JsonPointerException 时均保留 4/7，正确转义路径到 9/8，保留南仓5，旧补丁重投拒绝。不推断 HTTP PATCH 服务、数据库 CAS 或真仓规则。
- 纯内存，Python 依赖只装本段独立路径，最终复测后删；没有 JAR 或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d1199318df7151bce5f78db4b714e23126a8b726)

## 2026-12-08：OpenTelemetry Java ParentBased 与下游未记录

- 选题：已有尾采样与跨服务传播，补上游标记有效但 SDK 本身未采样时的实测证据，不把 Collector 当恢复方案。
- Debian 13 x86_64 / OpenJDK21.0.13.1 / SDK 1.68.0；`sh labs/otel-java-parent-sampling-warehouse/verify.sh`。真实 W3C 提取与 Java ParentBased(alwaysOn 根) + 内存 exporter：标记00保留有效同一 Trace ID 但不记录亦不导出；标记01保留 Trace/parent 并导出；无父对照另有 Trace ID 且记录。旧版 getter deprecation 非功能错误。未验生产 SDK、Collector 或网络。
- 五个独立校验的 JAR 仅留待最终检出重跑；无后台进程、容器或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b5644436ccef76540ea7417d6e1770c7d73f3a23)

## 2026-12-08 10:00 例行：SLF4J MDC 嵌套恢复

- 选题：既有 Micrometer + Logback 例程验证不同线程之间的传播；本轮只补同一线程内 putCloseable 关闭后会删除键而非恢复旧值，避免承运商调用返回后订单日志失去关联。
- OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21.0.13.1、SLF4J 2.0.17 / Logback 1.5.38。运行 `sh labs/logback-shipment-mdc-nested-scope/verify.sh`，校验三个 JAR SHA-256。真实 Logback PatternLayout 实见关闭默认作用域后 `default-after|missing|east`；手动 finally 恢复时预期异常后 `restoring-after|order-42|east`；无原值时仅移走临时字段，下一请求复用同一线程仍 `missing|missing`。只验证本机同线程嵌套和格式化日志，不验证采集器或生产运行。
- 默认入口专用临时 JAR 已自动删除，第一轮隔离副本仅保留至干净检出复测再精准删除；无容器、镜像或共享缓存变更。本例为独立 10:00 例行，不计入周末补跑。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/413deddbc42c8151b63990e2c8dc155acc111760)

## 2026-12-08 手动试跑：业务方案库首场景「未付款订单到期关单」

- 选题：建立可从业务问题进入的首个场景；复用已有 JDK 本机到期检查例程，新增实际 PostgreSQL 条件关单和库存归还。场景索引、Skill、根入口、组件反向关联及候选待办已接通。
- **组件实测（独立、不等于组合联调）**：OpenAI 自有云 Debian 13 x86_64 / CPython 3.12.16 / PostgreSQL17.8（Zonky 17.8.0 Linux 包 SHA256 5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810）/ psycopg3.3.2，`sh labs/postgres-order-timeout-close/verify.sh` 使用本轮隔离二进制与驱动。实际扫描 30 分钟边界；第三连接通过 pg_blocking_pids 观测两个竞争方向。支付先提交→PAID/7，关单先提交→CLOSED/10，仅归还一次；回滚回到 PENDING/7、后续可重试；未到期仍 PENDING/7。本机现有 `java labs/jdk-scheduler-replace-timeout/ReplaceTimeoutCheck.java` 在 JDK21.0.13.1 复跑，队列101对1、已付不关，状态为本机夹具。没有验证真实支付渠道、调度平台、RocketMQ 或跨库库存；候选组合留待办。
- **Skill 检索与语法（单独）**：quick_validate 通过；检查条目、链接、组件反向入口与证据，按仓库路径演练「订单超过30分钟未付款」「付款和关单同时发生」均命中 order-unpaid-timeout，未知清关问题返回库内缺口。未安装或调用用户客户端，此结果不是客户端集成测试。
- 每次回环 PostgreSQL 实例、数据库和输出随脚本清理；发行包 JAR、解包目录与独立依赖留待干净检出重跑，完成后定向清理并记录在 Activity。无 Docker 镜像或共享缓存变动。此为手动一轮，11:00 整点计划不变。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9c2d659a430a41beb5f1e7a66b08006717c3616c)

## 2026-12-08 临时续跑：发货任务超时重领与迟到回执

- 选题：用一个真实运营问题串起现成 PostgreSQL 任务租约和 Redis Streams 接管入口，不重复制作用例。场景新增可推荐方案、适用条件、边界、组件反向索引与待验证组合。
- Debian 13 x86_64 自有云、CPython3.12.16：`sh labs/postgres-shipment-lease-claim/verify.sh` 用 PostgreSQL17.8/psycopg3.3.2 实测锁住000021时仍领000022、同秒到期重领 epoch1→2、旧代和重复回执均0行。`python3 -B labs/redis-stream-owner-ack-guard/verify.py <server> <cli>` 用官方源码 7.4.12 SHA256 56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924 构建的隔离实例，旧普通 ACK 清除 PEL 而原记录仍在，有归属的旧确认返回0、B 正确确认1、重复0。两个组件分别复跑，未联调真实发货、故障转移或者跨库副作用。
- Skill 格式通过，测试两条发货接管问题命中、新旧场景互不冲突、无对应问题返回缺口；链接与证据边界核对通过，不代表客户端 Skill 调用。
- PostgreSQL 和 Redis 实例分别关闭且临时数据被清理。Redis 编译、源包和本轮检出只保留于本轮工作区，最终复测后精准清理并留 Activity 证据，无共享缓存或 Docker 镜像变更。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f8135effab142996c4448842e1ac15dfce2a9d07)

## 2026-12-08 临时续跑：发货落库后发布事件的状态核对

- 选题：业务从「先落库再发消息」查到能复用的 Outbox 方案，集中说明事务提交、实际触发器值和外部投递是三个不同核对点。
- Debian 13 x86_64 / CPython3.12.16 / SQLite3.53.1，`python3 -B labs/sqlite-returning-trigger-outbox/verify.py` 实跑：000031 直接引用 RETURNING，已提交业务12件/事件0；000032 按主键重读后明细12/事件12，独立连接在提交前没有看到 outbox。此轮仅验证真实 SQLite 写入；Debezium 历史证据保持原日期，未复跑；RocketMQ/外部 Broker 与消费幂等均未联调。
- Skill 格式和仓库索引演练通过，发货落库与待发件数两条查询命中，新旧场景不串路，无匹配返回缺口；本地路径和组件入口核对，不是客户端已安装或实际调用。
- SQLite 一次性数据库和运行数据随入口清理，前轮 Redis 解包和编译已删除；临时检出复核后删，不动 Docker、共享缓存。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fac63f100b192205aac4047d7a33fd75e214e7e2)

## 2026-12-08 11:00 整点：支付回调重复与冲突

- 选题：既有关单与待发事件场景以及 JDK 金额内存例程，补已归一化通知的真实数据库并发、回滚和一笔订单最多一条待履约记录。
- **真实组件**：Debian 13 x86_64 / CPython3.12.16 / PostgreSQL17.8（Zonky 17.8.0 Linux SHA256 5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810）/ psycopg3.3.2；`sh labs/postgres-payment-notify-idempotency/verify.sh` 用本轮已校验临时二进制和驱动。第三观察连接确认两种并发回调等待行锁；同 ID 重投一条 outbox，另一 ID 命中已付转待核查；异额/换单及币种不符被拒；CLOSED 保持，提交前异常令订单、inbox/outbox 一起回滚，重试才落一次。JDK21.0.13.1 独立复跑 `java labs/jdk-decimal-callback-replay/Verify.java`，19.9/19.9000 同值，非法精度与冲突拒绝。**未联调**支付网关、退款、Broker、Redis 或外部履约。
- **Skill 检查单列**：格式、双向入口、证据和六个查询演练通过；重复通知/改金额命中本场景，三条既有场景不回归，未知清关返回缺口。未验证用户客户端安装或调用。
- 每次回环实例及数据随脚本清理；本轮隔离 JAR、解包与驱动留至干净检出复测再定向清理，不改变共享缓存、容器或本轮外资源。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bc306c3c182d6f547f464441a56b649e21edc64e)

## 2026-12-08 11:20 临时续段：仓区配额热更新

- 选题：已有 INI 必填层和 YAML 重复键两套实验，按「坏配置上线后怎保留上一份额度」统一入口，说明适用条件、读取路径和冷启动限制，不复制旧例程。
- Debian 13 x86_64 / CPython 3.12.16，`python3 -B labs/configparser-picker-required-layer/verify.py`：普通读取可从 12 误到 80，坏语法后解析器可留 40；严格方案五项无效修订均保留 12，修好后 18。PyYAML 6.0.3，`python3 -B -m unittest discover -s labs/pyyaml-warehouse-quota -v` 四项通过：普通重复仓键得 50，严格拒绝并保留 2；另拒绝布尔配额、非字符串键以及别名/合并键。分别运行，不是格式之间联调；没有验证配置中心、挂载或真实发货。
- Skill 格式通过；两条新命中、两条历史回归、一条缺口通过，检查仓库入口和页面相对链接。未在用户客户端安装或调用。
- 两个试验使用独立临时文件，均已删除；无新 JAR、容器、镜像或 Maven 修改。临时检出留到远端读回后清理。 [场景提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4cfede5d2387496878399f3c9f18a0bbafef42b4)

## 2026-12-08 12:00 整点：关闭通知不能直接当成未付关单

- 选题：对照支付宝 App 支付官方状态说明，填补已有支付幂等与订单关单之间的缺口；同样的 TRADE_CLOSED 可能是未付超时或全退，证据不足或冲突不执行资金/库存动作。
- Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.53.1，`python3 -B labs/sqlite-closed-payment-reconciliation/verify.py`：合成且已归一化的未付、全退和仅状态进入不同分类；错交易拒绝、异额/错币转待核查；低证据不覆盖已确认结果，冲突需人工消解。两个并发调用各用独立连接，单笔只留一条分类；回滚后另一连接看到零条，重试一条，7 笔内部订单及预留均与原值相同。
- 没有跑真实支付宝验签、查单/查退款、执行退款或关单、履约、跨库或与既有 PostgreSQL 实验联调；SQLite 只实测本地分类持久化。只用合成数据。
- Skill 格式及仓库检索演练：全退与仅状态先命中对账、能链接原关单方案；支付重放、超时关单、仓区配额和未覆盖查询均符合预期。未在用户客户端实际安装或调用。
- 临时数据库随示例自动删除，无 JAR、容器、镜像或缓存改动；两份临时检出待远端读回复测后精准移除。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8556b390882fb2058c21fffc4123f44d770c9a2b)

## 2026-12-08 13:00 整点：快递下单结果未知，先查原号

- 选题：现有发货租约与待发事件保护本地状态，却不能说明承运商在请求断开前是否给单。按发货意图保存稳定引用并区别已创建、已交接与平台已确认。对照顺丰丰桥官方历史规范；真实商户权限和可见性待验。
- Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.53.1，`python3 -B labs/python-carrier-create-unknown/verify.py`。真实回环 HTTP 与 SQLite 本地联动，承运端为合成夹具。第一票先创建后真实断开连接，本地未知；两次查询（空、503）后仍未知，第三次按原号恢复，创建总计 1 次。第二票 HTTP 200 / 外层 A1000 / 内层 8016 且无运单，不记成功，按该引用查出。错引用和缺主单拒绝；子单先返回仍按类型解析，接受规范中字符串类型与示例整数。同一销售单两票，用独立引用，各保留一条创建结果。
- 未接真实顺丰/平台接口，未跑真实交运、进程宕机或 PostgreSQL/Redis 租约组合；不能把合成承运端当作服务商实测。同键再次尝试创建仅在渠道合约明确支持时考虑，本例不重发。
- Skill 格式、场景和组件相对入口、两条新问题、三条既有问题、一条未覆盖验证通过；未实际调用用户客户端。回环监听与临时数据库自动关闭并清空，无 JAR、容器、镜像或共享缓存变更，两份检查检出待远端读回复测后移除。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca6b1f5c3047a32949efa0675c31722e2c9f7bf6)

## 2026-12-08 14:00 整点：佣金结算重放不能少流水或多转余额

- 选题：仓库已有按单取整算术，补业务操作与双流水的持久化边界；结算是待结算转可提现，不是新赚佣金或实际提现。
- Debian 13 x86_64 / CPython 3.12.16 / PostgreSQL 17.8（Zonky 17.8.0 Linux JAR 摘要 5a57b56942ed55dcbbec750d22369655e64f9c1c92f40a7e0ff1c66597271810）/ psycopg 3.3.2，`sh labs/postgres-commission-settlement/verify.sh` 默认入口真实实例通过。两笔 199 分各截取 1 分，支付不同投递 ID 的重放不多入账；第一条腿之后异常，独立连接仍读待结算/可提现 2/0、操作与明细零。重试与同键并发获得 0/2、一次结算两腿；异额重投拒绝。不同结算号抢同余额时晚到不足整笔回滚；两组竞争都由第三连接确认真实阻塞。月报只合计 EARN 得 2，不是先汇总重算的 3。
- `python3 -B labs/python-decimal-referral-credit/verify.py -v` 三项独立算术检查通过；只复用算术证据。未连 MySQL、真实支付、提现、Broker、费率阶梯或退款流程，不代表退款政策。
- Skill 格式、双向链接和六问演练通过（三条新命中、两个回归、一个缺口），未安装用户客户端。默认入口的临时实例、驱动、解包和 JAR 由脚本清理，隔离复测件和检出留到精确读回后定向清理；不动共享缓存或容器。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5e698dd1b140d92923a3a9fdf6399de958316da8)

## 2026-12-08 15:00 整点：MySQL 8.0 / InnoDB 佣金结算

- 选题：给现有佣金结算场景补真实 MySQL 方案；PostgreSQL 路径保留独立证据，不当作 MySQL。两种锁法和重复键处理分开说明。
- Debian 13 x86_64 / CPython 3.12.16 / 官方 MySQL Community 8.0.46 / PyMySQL 1.1.2。默认 `sh labs/mysql-commission-settlement/verify.sh` 下载校验固定发行包，TLS 回环及隔离临时实例；按原版服务端配置 `--socket=` 不开 Unix listener、关闭 X Plugin，无 Docker、无生产连接。独立读取确认表引擎 InnoDB、会话 REPEATABLE READ；真实等待用 performance_schema.data_lock_waits 验证。
- 两笔 ¥1.99 按示例费率计提 2 分；余额 2/0，第一腿之后失败时两张表零结算记录。重试同键并发只完成一次、0/2、两条腿；不同键同时争同一余额时第二笔不足且回滚；同键异额不修改、月报 2 分不是 3 分。未验证退款、真实支付、真实提现、复制、事务超时或死锁注入。
- 仓库 Skill 格式、六问（3 新／细化、2 回归、1 缺口）及场景/组件链接通过，未在用户客户端安装或调用。默认入口临时 DB、发行解包与驱动随运行精准清理；独立复验 checkout 与本轮隔离下载包留到远端读回后清理，无 JAR、镜像或共享缓存改动。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c4b4bd1e6c4e589959fd2ff2390538ac8bc6fd51)

## 2026-12-08 16:00 整点：Connector/J 判重不能只看受影响行数

- 选题：在已实测的 MySQL 佣金结算方案里补 Java 应用的驱动边界，不重复新增场景。推荐普通 INSERT + 1062 锁定读比较原始业务金额，避免把 no-op upsert 的返回 1 误当作首次结算。
- OpenJDK 21.0.13.1 / Connector/J 8.4.0（JAR SHA256 d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5）/ MySQL 8.0.46 InnoDB / Debian 13 x86_64；`sh labs/mysql-commission-settlement/verify.sh --jdbc` 实跑 TLS 回环。禁用预处理计数补偿：useAffectedRows=false 在客户端及服务端预处理均是首插/重放 1/1，true 均是 1/0。安全分支两种计数设置分别只入一次操作，两条流水、余额 0/2，同键改额拒绝。
- 真 1205 负例里，先前未提交的操作标记仍可被本连接读到，旁观者不可见；显式回滚后无孤立标记或流水，同键重试后恰好两条流水。未验证 1213 死锁、连接池或外部支付提现。既有 PyMySQL 默认链路独立复跑通过。
- Skill 格式、两条细化提问、三条原场景回归和一条库内缺口验证；未在用户客户端安装或运行。默认入口精确清理临时库、TrustStore、发行文件及 JAR，隔离复验下载及检出待远端读回后再删，不动共享缓存或镜像。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eb4e6fbcb4dca6c834de8d48685cc427e2a0d1b7)

## 2026-12-08 17:00（北京时间）· MySQL 限品券按行计算门槛

同步 `main` 后检查根 README、组件目录、场景 Skill、近期提交和优惠券实验；既有分值边界、资格名单和分支覆盖无法回答“整车 100 元、限品仅 10 元能否用券”。这一轮选择 MySQL 8.0，对照[官方手册的 EXISTS](https://dev.mysql.com/doc/refman/8.0/en/exists-and-not-exists-subqueries.html)和[同版本上游测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/subquery_exists.test)，将[场景](scenarios/coupon-scoped-threshold.md)与[MySQL 示例](../labs/mysql-coupon-scope/README.md)双向接入。复用既有 MySQL 临时实例启动器，不改变佣金实验的入口。

OpenAI 托管 Linux x86_64、CPython 3.12.16，`sh labs/mysql-coupon-scope/verify.sh` 在真实 MySQL 8.0.46/InnoDB 与 PyMySQL 1.1.2 的回环 TCP/TLS 上通过：10 元合资格 + 90 元其他商品仅允许全场满百券（零门槛券最多仍减 10 元）；两条同价合资格行合计 100 元，同折扣先取较小 ID；改价后 99.99 元，满百券消失。未勾选行、其他用户的行及券、空限品范围和零价匹配均未误用；整车求和和 `SUM(DISTINCT ...)` 两个错误对照均暴露。原佣金脚本默认和 `--jdbc` 也复测通过。未跑 Java Mapper、真实核销、并发下单、叠券或线上库。

Skill 校验通过；按索引、场景、证据演练 6 个问法（两种优惠券问题、关单、佣金、承运商和无匹配），未在用户客户端安装/调用。相对链接、Shell 语法和 Git 差异检查通过。Docker 不可用、无镜像或容器，初始检出无 JAR；临时 MySQL 实例、运行目录和 JDBC JAR 在验证退出时已清，专用复测依赖和检出等远端核对后清理。未清共享缓存或历史产物。[本轮例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9277906febf70c8cd8e9b1fd1fc7f8426dc10866)。

## 2026-12-08 临时验证 · MySQL 到期关单与多 SKU 归还

同步 `main` 的场景优先首页，视作起点并保留；旧关单方案为 PostgreSQL 和本机 JDK，未覆盖用户既有 MySQL 及一单多 SKU。对照 [InnoDB 锁定读说明及会话示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)和[官方仓库](https://github.com/mysql/mysql-server)；在原场景增加 [MySQL 8.0 例程](../labs/mysql-order-timeout/README.md)、组件导航和首页选型行，不复制场景。

`sh labs/mysql-order-timeout/verify.sh` 在 OpenAI 托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB REPEATABLE READ / TCP TLS 通过；第三连接用 `data_lock_waits` 确认真实等待。支付先赢两 SKU 保留 7/11；关单先赢 10/15 只一次。两个关单竞争在首个提交和回滚两种路径分别验证；第一 SKU 后故障全回滚、重扫才恢复；同秒分页、到期边界与未到期不关通过。没验证真实调度器、Broker、支付、退款或跨库库存。

Skill 格式、6 个索引到证据的检索演练（含一条缺口）、相对链接、Shell 语法和差异检查通过；未作用户客户端安装调用。临时数据库已关闭且运行目录已清，无 Docker 或镜像变更；本轮专用下载和检出保留到临时窗口结束再删，不接触共享缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5150e2ae091ecccbc08cce01d902e0c5f6bd6719)。

## 2026-12-08 临时验证 · JetStream 延迟检查与 MySQL 兜底

在刚补齐的订单 MySQL 方案基础上验证现有 NATS 项目可选的组合，回答“消息到点叫醒，没发出去或 Broker 停机靠什么补”。核对 [官方排程消息头](https://docs.nats.io/reference/jetstream/api/headers/)和 [2.15.3 官方发布](https://github.com/nats-io/nats-server/releases/tag/v2.15.3)。新增 [两组件联调](../labs/nats-mysql-order-timeout/README.md)，从原场景与组件能双向查到。RocketMQ 是不同组件，仍标未联调。

默认 `sh labs/nats-mysql-order-timeout/verify.sh` 下载并校验两份固定二进制，在托管 Linux x86_64 / CPython 3.12.16 / nats-py 2.13.0 / PyMySQL 1.1.2、真实 JetStream 2.15.3（本地文件流）和真实 MySQL 8.0.46（TCP/TLS）通过：提前、已付款均不关；同单两排程只归还一次；DB 回滚 NAK 后第二次投递才关；DB 提交后不 ACK 的第二次投递不多归还；漏发由扫描找到；Broker 到期前停止，停机时扫描补齐，按原存储重启后消费迟到唤醒无副作用。符合业务断言的关闭订单都只从 7/11 增到 10/15。未验证实际支付、退款、消息提交与下单双写、Broker 断电与复制或真实调度集群。

Skill 格式、六个问法和相对链接通过（含一条缺口）；未安装/调用用户客户端。默认入口实例、驱动和解包存储退出时均清，专用复测下载和独立检出在窗口结束后清；无镜像、无缓存变更。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/52b9d8f72fb3f0f14b4cdb5bb077aaeeaafc3f46)。

## 2026-12-08 临时验证 · 发货 Outbox 发送断点与入账幂等

旧 [发货落库后发布事件](scenarios/shipment-outbox-event.md) 有 SQLite 读回与 PostgreSQL CDC 独立证据，但没有验证主用 MySQL 从业务提交到 Broker 再到独立消费事务。补 [MySQL / JetStream 联调](../labs/nats-mysql-shipment-outbox/README.md)，复用上游 NATS 官方 [发布去重](https://docs.nats.io/learn/jetstream/publishing)、[消费确认](https://docs.nats.io/learn/jetstream/delivery-and-acknowledgment)与 MySQL [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)的边界。原 NATS 关单联调复跑通过。

`sh labs/nats-mysql-shipment-outbox/verify.sh` 在真实 JetStream 2.15.3 / MySQL 8.0.46 InnoDB TCP/TLS、nats-py 2.13.0、PyMySQL 1.1.2、CPython 3.12.16 和托管 Linux x86_64 实测。发货与 Outbox 一起提交，注入失败两者一起回滚；同一记录持锁时第二连接跳过，独立投递短事务以 READ COMMITTED 领取；确认之前退出，窗内 Broker 序号 1/1，窗外序号 2，旧代数无权确认。Inbox 写后故障回滚；真实重投及新序号都只入账 12 件一次；同 ID 99 件进冲突表，12 不变、待 ACK 为 0。没有外部发货操作、严格一次投递、CDC、生产集群或两数据库物理独立验证。

Skill 六问、格式、链接、Shell 与 Git 差异检查通过；未操作用户客户端。独立临时实例与运行目录已清，专用包及检出在时间窗结束后清；没有镜像、全局清理或缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5c8acf6b03f5c36f5e1c772313fffd06f7f2bba8)。

## 2026-12-08 临时验证 · Java + MySQL 结算不超卖

商城两人可能预览同一最后一件，现有库讲了缓存或 Cassandra，未给出用户主用 MySQL 的下单事务示例。同步现有业务方案索引，参考 [UPDATE 官方语义](https://dev.mysql.com/doc/refman/8.0/en/update.html)、[InnoDB 死锁处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-deadlocks-handling.html)和 [Connector/J](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-jdbc-url-format.html)。新增 [结算场景](scenarios/checkout-stock-reservation.md)，关联 [可运行示例](../labs/mysql-checkout-reservation/README.md)，另链到单独验证的到期归还，不声称两个实验已联调。

`sh labs/mysql-checkout-reservation/verify.sh` 使用本轮已下载并对照 SHA 校验的 MySQL 8.0.46 与 Connector/J 8.4.0 资产实测（自动下载路径一度连接超时）；OpenJDK 21.0.13.1、InnoDB REPEATABLE READ、真实 TCP/TLS。两个买家预览都读 1、库存真实争锁仅成一单；同买家同键另一连接真实等待唯一索引，重放拿原号只扣 1，同键异额拒绝；第二 SKU 缺货使整个订单和第一 SKU 回滚，补货后同键可重试；下架商品不扣，重复 SKU 行合并为 2 件预留。最终 4 笔订单、5 条预留。没有生产、支付、Spring 容器、跨库、1213/1205 重试和负载实测。

6 个 Skill 问法（含库内缺口）、格式、相对链接、Shell 语法和差异检查通过，未安装/调用用户客户端。临时实例、信任库与程序中间产物已清，轮内 JAR 和检出随时间窗结束清理；无共享缓存或镜像变化。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d689266cc0bd36da610fd852bd36d0c0ea755a44)。

## 2026-12-08 临时验证 · RocketMQ DELAY + MySQL 补漏

按现有首页的选型问题，给 RocketMQ 用户补同场景真实证据，而不是外推此前 JetStream 验证。阅读 [RocketMQ 官方延时消息文档](https://rocketmq.apache.org/docs/featureBehavior/02delaymessage/)、[5.3.4 发行](https://rocketmq.apache.org/release-notes/2025/11/26/5.3.4/)及[本版本 Message 源码](https://github.com/apache/rocketmq/blob/rocketmq-all-5.3.4/common/src/main/java/org/apache/rocketmq/common/message/Message.java)。用 Apache 发布的 SHA‑512 校验官方二进制发行；隔离命名空间只含回环。补 [RocketMQ Java → 本机 HTTP → MySQL 联调](../labs/rocketmq-mysql-order-timeout/README.md)，保留两个 Broker 的独立证据。

`sh labs/rocketmq-mysql-order-timeout/verify.sh` 以轮内已校验解包资产复跑；Debian 13 x86_64 / OpenJDK 21.0.13.1 / CPython 3.12.16 / PyMySQL 1.1.2 / 官方 RocketMQ 5.3.4 NameServer 与 Broker（DELAY、Remoting）/ MySQL 8.0.46 InnoDB TCP/TLS。真实 DELAY 消费未早于 Broker 预约，同一订单主动发两条只关一次；已付和 DB 未到期分别不动。第一 SKU 后回滚、HTTP 503，真实重投计数从 0 到 1 后关到 10/15；未发消息的订单由独立扫描补齐。未测云 ONS、gRPC Proxy、RocketMQ 断电/复制、真实调度集群、订单与排程可靠双写或支付退款。

Skill 格式、6 问与相对链接、Shell 语法差异均通过；未装用户客户端。退出已停止本轮 Broker、NameServer、HTTP 与 MySQL，临时存储已清；固定包及检出等手动窗口结束时删。未使用 Docker 或共享缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/56fcc90fe1fbd1e65a843bbc4ba225da911fd322)。

## 2026-12-08 临时验证 · Skill 场景匹配与证据链回归

用户要求描述业务场景时直接拿到方案。仓库已有购物车、付款、快递、关单和多 Broker 数据库实测，容易被「下单超时」「发了没确认」之类相似措辞混淆。在 [Skill](../skills/middleware-solutions/SKILL.md) 增加按实际栈选型和只在歧义时查的[路由说明](../skills/middleware-solutions/references/routing.md)。对原结构不迁移，不增加未实测场景。

托管 Linux x86_64 / CPython 3.12.16：`python3 skills/middleware-solutions/scripts/check-catalog.py` 校验 9 个场景、9 个标注问法、索引对应文件与相对证据路径。真实负例在独立检出运行：删掉库存场景索引行报 unregistered；把到期关单证据改为虽然存在但无关的优惠券实验，被拒绝。通过 Skill 格式和 Git 差异检查。这是确定性的结构回归，不是模型或用户客户端调用验证，也不假称每种自然语言写法都能命中。

负例与运行仅在临时检出，待窗口结束和读回后清；无新增镜像、JAR 或全局缓存。[本轮改动提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b7151cd7a262f8188e86de8d50996f8e505f4206)。

## 2026-12-08 临时验证 · 订单有界补扫与坏单隔离

真实 Broker + MySQL 的消息联调已覆盖「漏发」，但扫描始终从第一条失败订单开始会饿死后面的项目。在现有 [关单场景](scenarios/order-unpaid-timeout.md) 添加单页预算、稳定到期截止和独立订单事务，不新建近义场景。对照 [官方 MySQL SELECT](https://dev.mysql.com/doc/refman/8.0/en/select.html)和[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

`sh labs/mysql-order-timeout/verify.sh --bounded-scan` 使用本轮固定发行包，在 OpenAI Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 实测；真实本机 `sched` 执行 6 tick，以可控的业务时间输入验证每页最多 2 条。坏单 1 无预留导致整单回滚，正常 2、3 按进度关闭；排在游标之前才写入的 9 下一整轮处理，未来到期的 4 同样等截止时间；修复 1 后再次命中且只关一次，最终 5 笔均正确且无到期未关。原无参数竞争实验复跑通过。未验证生产调度/选主、断连、不同订单共用 SKU 的高并发或补扫 SLA。

实测与 Skill 校验分开：目录的 9 场景、10 个标注问法、相对链接与 Skill 格式通过，未调用用户客户端。临时实例已退出清理，无全局资源操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a160a30dfb417a01eb9bb97aa7f628daf3db6e2c)。

## 2026-12-08 19:00 · 限品券在下单事务中核销

已有活动商品范围和满百报价，但两个购物车可能同时看到同一张券可用；仅重新报价不能阻止两次下单。补齐 [原场景](scenarios/coupon-scoped-threshold.md)的同库方案，并从 [MySQL 组件](components/database-connectivity.md#mysql-innodb)反查。在共享购物车根锁下防旧报价，当前事务锁用户券，条件标为已用再写订单；重复提交读取已保存结果。对照 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

托管 Linux x86_64、CPython 3.12.16、MySQL Community 8.0.46 / InnoDB、PyMySQL 1.1.2、独立 TCP/TLS。原 `sh labs/mysql-coupon-scope/verify.sh` 复跑；`sh labs/mysql-coupon-scope/verify.sh --redeem` 三次重复和一次干净下载均通过。实际观察购物车与用户券主键记录锁等待；旧版本先被拒，刷新后 9999 分仍不满足；两个不同购物车抢同券仅 30 建单，31 失败，重放仍是 10000−1500=8500 分；故障注入后独立连接看到券未占用、订单 0 笔，重试成功。未覆盖可变规则竞争、锁超时、真实发券或支付、库存、跨库、叠券和退款。

Skill 检索沿“同券并发下单 / 核销后失败回滚”命中原场景和实际示例；9 场景、11 个标注用例及 Skill 格式通过，不等同用户客户端调用。临时数据库、测试进程、隔离下载包和解包已清；无 Docker、无新增 JAR，未清共享缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/49247946820406b07a282c47de6462f9eb304f3a)。

## 2026-12-08 20:00 · Java 下单和 MySQL 关单共用库存预留

原两个例程分别实测，下单的订单和预留并未真正送给关单代码。对 [下单库存](scenarios/checkout-stock-reservation.md)和 [到期关单](scenarios/order-unpaid-timeout.md)增加 [同表模式](../labs/mysql-checkout-reservation/README.md#下单和到期还库存用同一套表)。结算时在同一事务写到期时间；关单以生成的 ID 更新状态和归还本单实扣的数量，沿用固定 SKU 顺序。见 [InnoDB 行锁与顺序](https://dev.mysql.com/doc/refman/8.0/en/internal-locking.html)。

托管 Linux x86_64 / OpenJDK 21.0.13.1 / Connector/J 8.4.0 / MySQL 8.0.46 / InnoDB REPEATABLE READ / TCP TLS。原 `sh labs/mysql-checkout-reservation/verify.sh` 回归通过；`sh labs/mysql-checkout-reservation/verify.sh --lifecycle` 三次复测及一次完整下载冷运行通过。从真实结算后库存 5/10 起，第一项归还后注入异常仍 5/10、订单仍可重试；另一个 JDBC 连接确实观察到锁等待，随后重复关单不命中。实际归还 3/4 到 8/14，不动其它单的共享 SKU；旧结算重放保留原 ID 和到期时间，不重开。下一截止时间释放另一订单一件，最终 8/15；本地标记已付的 2 件仍扣着。支付是本地状态夹具；未运行真实渠道、生产定时、跨库、同时关闭不同订单的负载或死锁重试。

Skill 分路径检查“下单关单同表／实际预留”可到同一实验；目录 9 场景、12 个标注用例、相对证据和 Skill 格式通过，不是客户端调用。临时 MySQL、信任库、下载包和本轮 Connector/J JAR 已清，无 Docker 镜像或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/39ac176f5a2582a645e52261296458e372a42407)。

## 2026-12-08 21:00 · 一笔付款的部分退款额度

现有 JDK/H2 实验回答单行按件分摊和待决门禁；不能给不同商品行共享的原付款设总上限。新增 [部分退款额度](scenarios/partial-refund-budget.md)及 [MySQL 实验](../labs/mysql-partial-refund-budget/README.md)，从首页和 MySQL 组件反查。全程按原付款记录锁住额度操作，已退与未决一起占用；渠道操作不放在数据库锁内。读 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) 和 [隔离级别](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html)。

`sh labs/mysql-partial-refund-budget/verify.sh` 三次复测加一次完整下载冷运行。托管 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB READ COMMITTED，独立 TLS 连接。真实锁等待后，已实付 9999 分不能同时接受 6000 和 4000；UNKNOWN 仍占 6000，用原请求键回放同一退款号，改金额或对不上证据不变。回滚不吞额度；明确拒绝释放 3999，冲突的后续成功转待查，合成终态最终合计 9999。真实渠道、签名、网络断连、商品行分摊、消息投递与跨库未验，只有本地数据库状态与金额。

Skill 问法走付款总额而非回调重投/未付款关单，10 场景、13 标注用例和格式通过，未调用用户客户端。独立数据库、下载包和解包已清，无 Docker、无新增 JAR 或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/116d36c27a0c86715b546e3234bee83fc19e391c)。

## 2026-12-08 22:00 · Redis 接管发货消息，PostgreSQL 回执已提交未 ACK

原两个组件各自实测，但未把业务租约、唯一回执和 Redis 待确认状态接起来。补 [发货任务接管](scenarios/shipment-task-lease-recovery.md) 的 [组合实验](../labs/redis-postgres-shipment-lease/README.md)，组件入口能反查。消息只携带稳定任务 ID；数据库租约与代数防旧写入；确认只给实际现任投递，并要求在独立连接看见已经提交的回执。参考 [XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) 与 [XACK](https://redis.io/docs/latest/commands/xack/)。

`sh labs/redis-postgres-shipment-lease/verify.sh` 三次重复及完整下载构建冷运行。托管 Linux x86_64 / CPython 3.12.16 / Redis 7.4.12 / PostgreSQL 17.8 / psycopg 3.3.2，两个真实回环进程。Redis 提前接管时拿不到业务代数，也不 ACK；精确业务时间边界后代数 1→2，旧代写 0、旧 ACK 0。第一笔 12 件写入回滚后另一连接仍看不到回执，Redis 仍待确认；重试真实提交 12 后故意不 ACK，第 3 次投递只读回执并确认，重复或另一个消息 ID 都不重复写。无外部承运商、真实断电、持久化恢复、流裁剪或主从切换；测试时指定消息空闲为 0 与受控的业务时间，不是线上阈值。

Skill 区分已有接管任务和首次发送 outbox，10 场景、14 个标注问法及 Skill 格式通过，未验证用户客户端调用。Redis/Pg 已退出，临时数据、Redis 编译产物和本轮 PostgreSQL JAR 均已清；无 Docker 或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f5889acd57200957972ed85e6d52cb048319a4de)。

## 2026-12-08 23:00 · Skill 能发现、能回答、答案有证据，分开验收

场景知识已经可检索，但原 14 个问法夹具不调用客户端。本轮按用户的实际目标增加 [Skill 验收清单](../skills/middleware-solutions/references/smoke-checks.md) 和原生项目发现检查；明确“第三方商家平台 × 指定操作 × 授权范围”没有直接证据时，只给邻近方案，不编造接口，不把合成承运商或 Outbox 说成平台已验。对照 [OpenAI Skill 评估指南](https://developers.openai.com/blog/eval-skills)。

托管 Linux x86_64 / Python 3.12.16 / Codex CLI 0.172.0-alpha.2。实际运行 `python3 -B skills/middleware-solutions/scripts/check-discovery.py`：原生 app-server `skills/list` 认出项目内链接；移掉链接后不出现；项目目录复制最新版也能识别；复制件过期时检查失败。测试不读取用户客户端、不开模型会话，发现检查用无账号临时状态。

`python3 -B skills/middleware-solutions/scripts/check-catalog.py` 通过 10 个场景、15 个标注问法；新测试区分近邻场景与实际证据。把真实存在的通用承运商链接强加给平台缺口、把缺口关键词注册为当前场景或删掉已标注相邻场景，三个负例均被拒。Skill 文件格式及 Git 差异通过。按文档人工核对三个问法的来源链，不等价模型回答。

**实际生成回答未验证。** 在此云电脑尝试只读、无会话落盘的 Codex CLI；其认证运行在 app-server 初始化阶段返回 `Read-only file system (os error 30)`，隔离日志和状态目录后仍失败；本机 stdio app-server 在认证配置下也没有完成初始化。未产生模型输出。不用真实商家账号、未改用户设置或使用用户机器。临时链接、测试副本和独立状态目录已清；未下载 JAR 或 Docker 镜像。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2d81e7db3253ec079eb91222ae49c44900b9cd9e)。

## 2026-12-09 00:00 · 发货 CDC 只在提交边界保存位点

已有 MySQL + JetStream 轮询版和 PostgreSQL + Debezium 的独立证据；新增 [真实 MySQL 行级 binlog + SQLite 下游](../labs/mysql-binlog-shipment-outbox/README.md)，补同事务多行在读中断、目标失败时的恢复边界。[发货 Outbox 场景](scenarios/shipment-outbox-event.md)区分原始 CDC、轮询和不同连接器。参考 [MySQL 提交回滚与二进制日志](https://dev.mysql.com/doc/refman/8.0/en/commit.html) 和 [mysql-replication 1.0.17](https://pypi.org/project/mysql-replication/1.0.17/)。

`sh labs/mysql-binlog-shipment-outbox/verify.sh` 三次重复＋一次完整下载冷运行。托管 Linux x86_64 / CPython 3.12.16 / MySQL 8.0.46 InnoDB ROW/完整元数据 / mysql-replication 1.0.17 / PyMySQL 1.1.2 / SQLite 3.53.1。源端两条 3/9 件同一次提交，回滚的 99 不出现；只读到第一条时关闭真实复制连接，目标 0 行、原位点不变。SQLite 首条后注入异常也一起回滚。重连从同一提交边界恢复 12，再读下一笔到 17 件；冷运行源提交位点 3362、3916（只是示例输出），和目标一致；错误 UUID 及过期批次不能推进。没有验证轮转、源切换、历史快照、生产 Canal 或其他 Broker、网络故障转移和外部副作用。

10 场景、16 个标注问法、Skill 格式通过；未进行模型客户端调用。清理本轮独立源数据库、目标 SQLite、下载和使用的发行包；无 Docker、无 JAR 或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b92f74ea9e7f9d6e60a38ed371191aab28373754)。

## 2026-12-09 01:00 · 支付宝 App 支付的签名串、支付有效期与库存关单分开

此前库内有 MySQL 条件关单和支付宝关闭对账，但没验证 App 支付串如何带有效期，容易把查不到交易误判成可以安全归还最后一件库存。新增 [EasySDK 实验](../labs/alipay-easysdk-app-timeout/README.md)，补 [支付对账](scenarios/payment-notify-idempotency.md#alipay-app-orderstring) 与 [库存关单](scenarios/order-unpaid-timeout.md) 的衔接；不新建重复场景。对照 [EasySDK 官方接口示例](https://github.com/alipay/alipay-easysdk/blob/master/APIDoc.md#手机app支付) 和 [支付宝支付串说明](https://aipay.alipay.com/article/4334)。

托管 Debian Linux x86_64，OpenJDK 21.0.13.1，Maven Central 正式发布的 EasySDK 2.2.3 / Kernel 1.0.12。独立 JAR 先试运行，再冷运行 `sh labs/alipay-easysdk-app-timeout/verify.sh`，9 项校验和通过。3 份签名独立验过；首单 `biz_content` 中商户单号 LAB-APP-001、`timeout_express=15m`、金额字符串 19.90 元，改为 16m 后原签名失效；新客户端不继承、复用实例仍带 15m；配置的回环网关收到 0 个连接。没有证实支付串签发时就建单、支付有效期起算、实际支付、回调、关闭、退款或 MySQL 联调。

Skill 目录/格式和 Git 差异通过，10 场景、17 个标注问法；混合问法能定位两页及各自证据，不是客户端生成回答。起始仓库 JAR 为 0，脚本临时目录和独立下载的两批各 9 个 JAR 均清理，未生成留存的 class 或 JAR；云端无 Docker，未触碰共享缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4729f7ea70e83aeceb788c7eebad9dfb080c3a28)。

## 2026-12-09 02:00 · 旧订单迟到付款，最后一件已被下一单预留

接续 App Pay 离线签名的本地业务阶段。已有 PostgreSQL 回调防重和 SQLite 关闭分类，但没有验证同一套 MySQL 订单、库存、预留在下一买家占货后的迟到收款。为 [真实 Java + MySQL 结算实验](../labs/mysql-checkout-reservation/README.md#late-payment) 加可运行模式，与支付/关单场景及 MySQL 组件入口互链。查单不存在不触发状态写入；选择本地到期先释库的业务才适用这一分支，不能把该选择解释为资金终态。参考 [MySQL 锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[唯一约束](https://dev.mysql.com/doc/refman/8.0/en/constraint-primary-key.html)及[支付宝 App 支付串](https://aipay.alipay.com/article/4334)。

托管 Debian Linux x86_64，OpenJDK 21.0.13.1，MySQL 8.0.46/InnoDB REPEATABLE READ，Connector/J 8.4.0，TLS。运行 `sh labs/mysql-checkout-reservation/verify.sh --late-payment` 两次隔离重跑和一次冷下载；另跑原始命令及 `--lifecycle` 回归。可卖库存 1→0→1→0，前后卖给不同订单的预留是真实事务。查不到、异额、异商户时待核查为 0，插入后回滚也为 0；另一连接实际等待 InnoDB 锁，重试提交和重投后只留 1 条 1990 分/CNY 待核查，同渠道交易改绑另一支付尝试被拒。原订单保持 CLOSED，新订单 PENDING 且只保留自己的预留，库存仍 0。渠道证据为夹具，未连支付宝、未验真实回调、退款、外部履约或启动对账 Worker。

Skill 区分 App 签名、渠道结论和库存状态，10 场景、18 标注问法、格式与差异通过，未调用认证客户端。五个独立测试实例都退出；本轮两份 Connector/J JAR、解包、测试信任库和临时目录均已清，未触碰 Docker、共享 Maven 缓存或用户电脑。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/db82e5fb4836470b06aa881d4a4ed7cafd745f9e)。

## 2026-12-09 03:00 · Canal Protobuf 的一条变更有两行，RocketMQ 重投仍记 7 件

接续原始 MySQL CDC 位点恢复。本轮只验证 [Canal 格式和 RocketMQ 消费段](../labs/canal-rocketmq-shipment-replay/README.md)，不重复实现上游。缺口是同一 Entry 有多个 RowData，不能用文件/位置或批次当业务唯一键。官方 [Canal MQ 配置](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart)、[1.1.8 非 raw-entry 序列化](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/core/src/main/java/com/alibaba/otter/canal/connector/core/util/CanalMessageSerializerUtil.java)、[RocketMQ 进度](https://rocketmq.apache.org/docs/featureBehavior/09consumerprogress/)区分源、消费组与业务事务。

托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / Canal 1.1.8 官方编解码 / 真实 RocketMQ 5.3.4 Remoting 单 Broker / SQLite JDBC 3.51.2.0、库 3.51.2。预取后运行 `python3 -B labs/canal-rocketmq-shipment-replay/run.py`，再全新下载运行 `sh labs/canal-rocketmq-shipment-replay/verify.sh`。构造时批次 41/99，用官方同一非 raw-entry 分支两份字节一致，解码均为 0；同一 Entry 位点的 3、4 两行均被读取。第一次首行写入后回滚，独立连接读 0/0；真实重投第一次提交后返回重试，读 2 行 7 件；再次重投和以新 Broker 消息重发后均仍 2/7。暖跑关停后独立打开 SQLite 再核对 SHIP-A=3、SHIP-B=4。有同 ID 改件数时，直接运行相同消费事务验证上一条新写也一起回滚。没有测试 Canal Server、实际源 MySQL 及其位点、消费组重启/位点恢复、云 ONS、死信耗尽、真实出库或高并发。

Skill 10 场景 / 19 标注问法、格式及 Git 差异通过；未调用认证客户端。两套 NameServer、Broker、测试 JVM 均退出，清理两套解包、JAR（167+166）、本机 SQLite、日志和临时文件；无 Docker、共享缓存或本地电脑操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a3969266c2be14241beb3c0d7b01f63023f062ea)。

## 2026-12-09 04:00 · 从实际 MySQL 提交，经 Canal Server 和 RocketMQ 核对发货明细

接续 03:00 的 Protobuf 消费重投，补 [实际源表到下游的验证](../labs/canal-rocketmq-shipment-replay/README.md#real-source)：不由测试程序代发二进制包，只让 Canal Server 从真实 ROW binlog 发布，消费端按原案例入账。参考 [Canal RocketMQ 配置](https://github.com/alibaba/canal/wiki/Canal-Kafka-RocketMQ-QuickStart)、[MySQL 复制账号](https://dev.mysql.com/doc/refman/8.0/en/replication-howto-repuser.html)及 [COMMIT/ROLLBACK](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。

`sh labs/canal-rocketmq-shipment-replay/verify.sh --source` 在托管 Debian Linux x86_64 / JDK 21.0.13.1 / MySQL 8.0.46 InnoDB ROW/FULL / Canal Server 正式发行包 1.1.8 / RocketMQ 5.3.4 Remoting / SQLite JDBC 3.51.2.0（库 3.51.2）跑通过预取和冷下载。最初夹具的 44 字符复制口令在 Register Slave 报 report-password 过长，缩为随机 24 字符的回环测试口令后复跑通过，不能视作生产认证建议。等到真实 Binlog Dump 后，源回滚 99 不在下游；两条 3 和 4 同一 INSERT、同一真实 Entry（冷运行 binlog.000001:1945），后续提交 5 为核对点。源、目标都读回三个事件 ID 对应 3/4/5，SQLite 共 12。默认消费重投模式独立回归通过，最终仍 2/7。没有验证生产、轮转、GTID、重启/源确认丢失、云 ONS、死信或外部履约，也不把两个模式合成端到端故障恢复结论。

Skill 10 场景 / 20 标注问法，格式和 Git 差异通过，未调用认证客户端。所有测试进程退出；清掉独立下载、解包、SQLite、日志、JAR（预取目录 242 份，冷运行解包一并清理）；无 Docker 和共享缓存变动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/aeb169fdf8cc7e4615163d0d97b4d6f32a6585d9)。

## 2026-12-09 05:00 · Canal 进程重启，补齐停机时提交的发货事件

接续 04:00 真实源链路。消费者幂等及源库提交正确，均不能证明 Canal 重启用了正确的保存位点；为[发货场景](scenarios/shipment-outbox-event.md)添加 [Canal 文件位点恢复](../labs/canal-rocketmq-shipment-replay/README.md#source-restart)，补组件和 Skill 入口。参考 Canal 1.1.8 [file-instance](https://github.com/alibaba/canal/blob/canal-1.1.8/deployer/src/main/resources/spring/file-instance.xml)和[文件位点实现](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)。

托管 Debian Linux x86_64、OpenJDK 21.0.13.1、MySQL 8.0.46 InnoDB/ROW/FULL、Canal Server 1.1.8、RocketMQ 5.3.4 Remoting、SQLite JDBC 3.51.2.0（库 3.51.2）。首次发现旧 MySQL Binlog Dump 记录不一定随测试 JVM 被杀而立即消失，改用新连接 ID 确认重连，不手动干预源。随后 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-restart` 用预置依赖和完整冷下载各跑通过最终断言。先到 3 行 12 件；源初始化为 binlog.000001:1725，等文件位点 2312 到达末笔提交事件才 SIGKILL，原配置与文件保留。停机期间提交 6 件时目标仍 12；新连接补读，后续 8 件到达后源与目标均五行、26 件，消费用原始行计数核对五个 ID 各出现一次，回滚的 99 不出现。

原 `--source` 与默认重投模式回归通过，分别仍 12 件、7 件。只重启 Canal，且已观察到位点文件落下，未测刷盘前中断、MQ 成功但 Canal 未确认、文件损坏、日志轮转、GTID、Pod 替换、云 ONS 或其他组件重启。

Skill 10 场景、21 个标注问法、格式和 Git 差异检查通过，未运行认证客户端。所有本轮测试进程退出；各次脚本的独立解包与临时数据库均清理，另删本轮重复运行依赖快照的 166 个 JAR 及发行包，仓库无生成 JAR、Docker 未安装、未触碰共享依赖缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eeb50c5ddbafc346e31bbe4bf772a19cb69c7770)。

## 2026-12-09 06:00 · Canal 已发送但文件位点仍旧：重发不重复记发货件数

接续已保存位点的重启案例。新增 [位点未刷新后重发](../labs/canal-rocketmq-shipment-replay/README.md#source-unflushed)，回答重启后为什么会收到内容相同但偏移不同的两条消息；补发货场景、Canal 组件与 Skill 关键词。不从下游总数推断没有重发。对照 Canal 1.1.8 [发送回调](https://github.com/alibaba/canal/blob/canal-1.1.8/server/src/main/java/com/alibaba/otter/canal/server/CanalMQStarter.java)、[定时刷文件](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)及 [RocketMQ 消费重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。

托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / MySQL 8.0.46 ROW/FULL / Canal Server 1.1.8 / RocketMQ 5.3.4 Remoting / SQLite JDBC 3.51.2.0（库 3.51.2），`sh labs/canal-rocketmq-shipment-replay/verify.sh --source-unflushed` 预取跑两次、完整冷下载跑一次。冷跑源到 2651，下游已提交 4 行 19 件，文件仍在 binlog.000001:2313；这时才 SIGKILL 独立 Canal JVM，确认停后文件不变。停机时提交 6，目标仍 19；原配置重启且出现新复制连接，后续提交 8 作核对点。夹具中的 7 件事件前后源位置同为 binlog.000001:2562，RocketMQ 队列 0 位置 1、3，两次重试计数均为 0；是两条新的队列记录中的同一业务事件，不是消费失败重投。同 ID 第二份不新增；最终实收 6 行 33 件、全部对上、回滚 99 缺席。测试把文件刷新周期放到 30 秒扩大窗口，不是部署建议，也未验证 Canal 内部 ACK 丢失、文件损坏、掉电、轮转、Broker 重启或云 ONS。

`--source-restart`、`--source`、默认模式回归仍为 26、12、7 件。Skill 10 场景、22 标注问法、格式及 Git 差异检查通过，没有调用认证客户端。脚本结束并核对本轮进程退出，临时目录、数据库、解包均已清理，另移除预取的 166 个 JAR 和相关归档；无 Docker，不触碰共享缓存。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48c0d476cd5ea29bae62a86d7fdbd1682cef7826)。

## 2026-12-09 07:00 · 订单关单入口统一证据口径，CI 检查场景目录

首页展开索引曾把已经联调的延时消息方案写成未验证。统一成：没有 MQ 时先用 MySQL 扫描 + 条件关单；已经有 RocketMQ 或 JetStream 时参考各自与 MySQL 的唤醒 + 补扫案例。保留原两个 Broker 实测日期，未把它们写成云 ONS 或真实支付实测。接续 [未付款订单到期关单](scenarios/order-unpaid-timeout.md)和 [MySQL 实验](../labs/mysql-order-timeout/README.md)。

托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB REPEATABLE READ 与 TLS，复跑 `sh labs/mysql-order-timeout/verify.sh`：付款先赢时库存 7/11 不变、关单先赢只恢复到 10/15 一次；并发实际等待，首个 SKU 后触发失败仍 PENDING、7/11，补扫再到 CLOSED、10/15；不启动 Broker、真实支付或调度器。

根据 [GitHub Actions Python 测试指南](https://docs.github.com/en/actions/tutorials/build-and-test-code/python)，CI 新增独立 Python 3.12 只读作业。用原样命令 `python3 -B skills/middleware-solutions/scripts/check-catalog.py` 跑 10 场景 / 22 个标注问法；新增首页本地链接检查。独立副本将首页链接写错、移走 RocketMQ 实验的场景链接、给无匹配问法加错误关键词，三个都以状态 1 失败且命中预期报错；恢复后通过。actionlint 1.7.12 和 Skill 格式均通过。以上不是 GitHub 托管运行结果，也不校验外链、锚点、文案语义或模型生成回答。

本轮 MySQL 退出，独立下载、数据库、检查副本与 actionlint 均清除；无新增 JAR 或镜像，共享缓存未动。[改动提交](https://github.com/mengxiangsama/middleware-component-lab/commit/16ecfa834af754a9073dbb9e5994e80a968fbf65)。

## 2026-12-09 08:00 · 一张券叠全单满减，按最终应付选

接续 [限品优惠券](scenarios/coupon-scoped-threshold.md)的报价阶段，新增[一张券 + 全单满减](../labs/mysql-coupon-scope/README.md#order-promotion)，保留原用户券资格算法并比较「不选券」。区分券适用商品门槛和活动整单门槛，按可信业务口径决定采用券前还是券后，不能把示例当线上规则。参考 [MySQL CTE](https://dev.mysql.com/doc/refman/8.0/en/with.html) 与 [定点数](https://dev.mysql.com/doc/refman/8.0/en/fixed-point-types.html)。

托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community 8.0.46 / InnoDB / TCP TLS，`sh labs/mysql-coupon-scope/verify.sh --promotion` 两次干净下载执行。110 元订单、全单满百减 20：券前选 15 元券得 75.00；券后选 10 元券得 80.00，券后基数正好 100.00，15 元券应付 95.00；非适用商品减一分后不选券 89.99 最省；合资金额只有 49.99 时两张限品券均不出现。不选券与券同价时保留券，两个券同价按稳定 ID；排除已用券、避免负应付、拒绝非法活动参数。核对没有订单和核销写入。

原始限品报价及 `--redeem` 回归通过，后者实观察到购物车和用户券的行锁。它不验证整单活动并入核销事务，不声称生产、Java Mapper、改规则并发、互斥活动、多档满减或退款分摊已验。格式、Git 差异与 Skill 10 场景、23 个标注问法检查通过，未运行认证客户端。所有 MySQL 退出，独立临时库、解包、下载均清除；无 JAR、镜像或共享缓存操作。[改动提交](https://github.com/mengxiangsama/middleware-component-lab/commit/26a35179c1d4299d66eb0d66dff746d4e2a0bcb5)。

## 2026-12-09 09:00 · 活动改价后，旧报价不下单、不核销

接续 08:00 的整单活动报价，补到[同库订单提交](../labs/mysql-coupon-scope/README.md#promotion-checkout)：购物车和活动各带版本，同请求回放订单快照，版本变更要求重新确认，用户已选券不被自动替换。活动主键 `FOR SHARE`，购物车与所选用户券各自按主键加锁；官方 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与 [锁等待表](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)用于核对。

`sh labs/mysql-coupon-scope/verify.sh --promotion-checkout`，托管 Debian Linux x86_64，CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB，READ COMMITTED、回环 TCP/TLS。两次冷下载：初验活动先写与核销回滚，最终版补测订单先锁后运营改规则。第三连接实际观察两种 InnoDB 主键锁等待。活动由券前改券后后，旧 ¥75 报价不建单、不核销。新版建议 ¥80，用户重新确认后仍按手选 101 建单 ¥95；核销后故障注入并回滚，券和订单都没留下。购物车降一分拒绝旧版本，确认不选券实际建单 ¥89.99；并发改活动只能等建单提交并推进版本，最新规则下同一篮子不选券变为 ¥104.99，重试旧两单仍为 ¥95 和 ¥89.99。最终两单，一次 101 核销、102 保持未用。拒绝不适用券和已用券，未改变依赖或预览行为。

原 `--promotion`、`--redeem` 和默认模式回归通过，Skill 10 场景 / 24 个标注问法、格式及 staged/unstaged diff 验证；没有认证客户端调用。不覆盖可变的优惠券政策、多活动、退款分摊、支付和库存、跨服务或生产，也无并发吞吐结论。所有测试 MySQL 退出并清理独立临时目录、下载、数据库；无生成 JAR 或镜像操作，不动共享缓存。[改动提交](https://github.com/mengxiangsama/middleware-component-lab/commit/511b5000c14bd1ba8d5fdd61d7801c808a0cb05a)。

## 2026-12-09 10:00 · 发货和库存怎么用 Canal 分 Topic

现有发货链路固定单表、单 Topic 和 Protobuf；遇到两个不同消费方，原示例不能验证动态路由或默认规则。给 [发货落库场景](scenarios/shipment-outbox-event.md)补 [Flat JSON 分 Topic](../labs/canal-rocketmq-shipment-replay/README.md#source-routing)，提供 Canal 组件回链和 Skill 问法；不需要隔离时可以单 Topic 按业务字段分流。核对 [Canal 1.1.8 实例模板](https://github.com/alibaba/canal/blob/canal-1.1.8/deployer/src/main/resources/example/instance.properties)及[路由源码](https://github.com/alibaba/canal/blob/canal-1.1.8/connector/core/src/main/java/com/alibaba/otter/canal/connector/core/producer/MQMessageUtils.java)。

托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 ROW/FULL / Canal Server 1.1.8 / RocketMQ 5.3.4 Remoting。用单独预取并校验的官方包分别执行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-routing` 和 `--source-routing-broad`。正常发货 S-100=3、库存 I-100=4、默认 A-100=5 各进目标队列。宽规则在前，发货队列只有标记，库存同时有 I-100 和 S-100，默认不变；实际通过 Java Properties 的转义和 JSON 解析。MySQL 独立查询确认过滤表的 X-100=99 已提交、ROLLBACK-100=90 已回滚；两次都核查三个队列从偏移 0 到各自后置标记的精确行集合，前述两行未出现。只测隔离单源单 Broker 增量 INSERT，不测真实业务入账、更新删除、跨 Topic 顺序/原子性、生产 ACL 或云 ONS。

原二进制 `--source`、`--source-restart`、`--source-unflushed` 和默认模式回归均通过，分别核对 SQLite 件数 12、26、33、7。 Skill 10 场景、25 个标注问法、格式、Shell 语法与 staged/unstaged Git 差异检查通过；没有认证客户端调用。本轮所有服务退出，独立运行目录与临时库、发行包和预取的 166 个 JAR 已清；没有 Docker、没有镜像或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7378cc784a8059004f618283e6f026c7bd4e3a82)。

## 2026-12-09 11:00 · 用券后分次退货，按原行实付补齐尾差

接续单券加整单满减的报价/落单，以及单原付款退款预算。新增[按行分摊和部分退款](../labs/mysql-partial-refund-budget/README.md#line-allocation)，链接退款、优惠券场景和 MySQL 组件。只做独立售后夹具，不把该示例当作下单服务联调或线上规则。先将限品券按原适用行、整单满减按券后净额分摊；余数相同按稳定 ID，保存整笔付款与行快照。售后锁原付款、复用金额台账，按行守住件数和未决槽。参考 [MySQL 精确数学](https://dev.mysql.com/doc/refman/8.0/en/precision-math.html) 与 [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

`sh labs/mysql-partial-refund-budget/verify.sh --line-allocation` 使用已验预取包与冷下载各跑一次。托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB READ COMMITTED / 回环 TCP TLS。实付 8001 分，快照 3601/3601/799 分；付款差一分拒绝，反转结算输入仍给同一行尾差。真实观察到第二连接等待原付款主键，并核对未提交金额及行申请不可见。A 的 1800 分未知仍占用，同一行不放行另一请求；B 两件实际在本地台账确认 2400 分。A 明确拒绝后，重新申请得 1800，最后一件 1801；B 最后一件 1201，C 全退 799，最终各行总金额、数量都对齐，已退 8001。验证重复终态、同 ID 改行/数量、金额预算不足、失败回滚没有孤立金额或行申请；超件数、额外 1 分及夹具未支持的零现金申请不落新账。所有渠道终态为合成证据，不涉及真实退款、修改当前活动规则、跨库、真实退券、运费或税费。

原退款预算不带参数回归仍通过 9999 分上限、未知不释放和明确拒绝后重新申请。Skill 首页/索引/格式通过（10 场景、26 个标注问法），Shell 与 Git 差异检查通过，没有调用认证客户端。本轮 MySQL 都退出，独立下载、解包、数据库已清；无新增 JAR 或镜像、无共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ac91b1e1718d2c5c00d0a08b08f4df1c08b7bbea)。

## 2026-12-09 手动轮 · Redis 停机时保留登录凭据，恢复后重验

**选题与价值**　用户问「Redis 登录要是 Redis 挂了，是重新登录还是咋搞」。同步 main `91c8fec` 后查看首页、场景索引、Skill、缓存分册、待办和最近维护记录；已有 Spring Session 正常跨实例共享，却没有登录态存储故障的场景入口。新增 [登录会话故障与恢复](scenarios/login-session-availability.md)及 [HTTP + Redis 例程](../labs/redis-session-outage/README.md)，链接 Redis、Spring Session、首页及 Skill 路由。比较原生会话适配器与已有 Spring Session 接法，JWT 撤销/刷新仍列待办，不将独立签名实验写成完整方案。参考 [Redis 会话](https://redis.io/docs/latest/develop/use-cases/session-store/)、[SET](https://redis.io/docs/latest/commands/set/)、[持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)和 [redis-py 5.2.1 重试源码](https://github.com/redis/redis-py/blob/v5.2.1/redis/retry.py)。

**实际验证**　按用户本轮变更授权使用 Mac，独立干净检出；macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2。没有启动 Docker。官方 Redis 归档固定 SHA256，编译和 Python 依赖都在独立临时目录。`sh labs/redis-session-outage/verify.sh` 初测后补退出恢复和进程归属控制，最终版完整下载复跑，并由主维护者独立完整下载复验通过。实际 HTTP 核对：停机时 `/me`、合法新登录、退出均 503，无新令牌或 Set-Cookie，每次不足 2 秒；显式 SAVE 的原目录重启，同一有效令牌恢复 200；重试未确认退出为 204，再次为 204，读取为 401。重新登录并确认另一个令牌有效后，再从空目录启动，才核对旧令牌 401、新登录 200。真实一秒 TTL 删除后为 401。Redis 就绪必须先确认 INFO 中的进程 ID 等于本轮子进程，再允许写入。

只覆盖真实单 Redis 和 Python HTTP 的连接拒绝、受控 RDB 重载、空库、退出重试及过期；没有验证网络黑洞、命令成功应答丢失、掉电持久性、并发压测、Sentinel/Cluster、Spring Session 故障映射、JWT 或真实用户源。Spring 正常路径继续保留 2026-12-03 原日期与版本。默认 503 是本例应用协议，不是组件默认行为。

**Skill 与仓库检查**　Skill 格式校验通过（隔离 PyYAML 6.0.2）；`python3 -B skills/middleware-solutions/scripts/check-catalog.py` 通过 11 场景、28 个标注问法及本地文件链接。另按 Skill 实际阅读四问：登录故障、Redis 发货租约、RocketMQ 漏发补扫、JWT 踢人/刷新缺口，命中与证据范围正确；修正场景页和待办的中间态。标注夹具检查、只读检索演练与客户端安装/调用分别记录，未安装或调用用户客户端。Shell 语法、Python AST、Git staged/unstaged 差异通过。仓库根 `./mvnw -B -ntp verify` 使用 JDK 25 和隔离 Maven 依赖目录通过：14 项报告、0 失败、0 错误、3 跳过；跳过的外部 Broker 测试不计作联调证据。

**互斥、清理与发布**　实际启动北京时间 11:25，使用工作区外的本任务共享状态目录保存本机排他 flock、运行者/PID、基线及检查点；应用活动列表未见其他正在运行的同仓库聊天，上一轮远端记录已收尾。本机锁不宣称跨主机协调。GitHub 写入权限和 Git 推送预检通过；推送前再次 fetch，采用普通快进推送，不覆盖远端更新。测试 HTTP 线程及所有自建 Redis 进程均退出，临时数据、venv、下载、源码与编译输出已清；另已保存 Maven 验证结果并移除本轮 target/JAR、隔离 Maven 包和 Wrapper，未碰共享缓存。Docker daemon 不可用，未能枚举镜像基线，也未创建或操作任何镜像/容器。独立检出及校验环境保留到远端提交确认后清除；最终远端 SHA、实际结束时间和该部分清理结果写入本任务检查点。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e807e5fabba61680dc9ce4cd4c52e72870263df2)。

## 2026-12-09 手动续轮 · Redis 已执行，但登录或退出收不到成功应答

**选题理由与新增价值**　从 `f74d228` 同步，检查首页、场景、Skill、待办、Redis 组件和前轮记录。接续 [登录会话故障与恢复](scenarios/login-session-availability.md)，补前轮明确未覆盖的成功响应丢失窗口；复用同一 [HTTP + Redis 例程](../labs/redis-session-outage/README.md)，不另建近义场景。首页、Redis 回链、索引关键词和两条业务问法随之更新。官方依据为 [redis-py 5.2.1 命令执行](https://github.com/redis/redis-py/blob/v5.2.1/redis/client.py#L500-L535)、[读取异常后断连](https://github.com/redis/redis-py/blob/v5.2.1/redis/connection.py#L540-L573)、[Redis SET](https://redis.io/docs/latest/commands/set/)与 [DEL](https://redis.io/docs/latest/commands/del/)。

**真实联调**　北京时间 11:39 开始，在用户授权的 Mac 独立检出运行；macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2，固定官方源码归档摘要、隔离编译与 Python 依赖。`sh labs/redis-session-outage/verify.sh` 完整下载实跑，最终版本由主维护者独立完整下载复验。新增 [RESP2 中继](../labs/redis-session-outage/fault_relay.py)逐帧转发到真实 Redis，收到完整成功响应后只丢弃指定的一次响应并关闭客户端连接，不用假 Redis 或模拟返回值。应用命令计数、真实 RESP 回复与独立直连键状态分别核对。

- 登录：中继收到 SET `+OK`，HTTP 仍为 503、没有令牌；只转发一次 SET。独立连接比基线多一个会话，值和正 TTL 正确；把该隔离键 TTL 缩为一秒后等到删除，未声称等待默认 120 秒。
- 鉴权：GET 成功回复丢失后 HTTP 503，计数仅增一，直连数据仍在；同令牌的下一次显式请求重连后返回 200。
- 退出：DEL 的真实 `:1` 被丢弃，HTTP 503、`logout_unconfirmed`，直连键已不存在，原令牌查询 401。再用同令牌退出两次，各自真实收到 `:0` 并返回 204，DEL 总计三次，区分一次失败命令与两次显式重试。

原停机、受控 RDB 重载、空库重登、退出重试与真实过期均回归通过。另用真实 Redis PING 建连接，确认两端 socket 仍活跃后注入上下文异常，在客户端主动关闭前断言中继的接收/转发线程和连接已清理。独立审查指出旧探针先关客户端导致证据偏弱，修正后完整复跑通过。只验证顺序 RESP2、单实例、主动断连式成功应答丢失；不代表保持连接的读取超时、网络黑洞、Pipeline/RESP3、掉电持久性、Sentinel/Cluster、Spring Session 或 JWT 联调。零自动重试不妨碍后续显式请求重新连接。

**Skill 检查与验收**　格式通过（隔离 PyYAML 6.0.2）；目录脚本通过 11 场景、30 个标注问法和文件链接。独立按 Skill 读取两条应答丢失问法，均命中登录场景与对应例程；抽查 Redis 发货租约仍走发货场景。上述分别为格式/链接检查、检索演练，未安装或调用客户端。Python AST、Shell 语法、Git staged/unstaged 差异通过。按贡献规范运行仓库根 Maven verify（JDK 25、独立 Wrapper 与依赖目录）通过：14 项报告、0 失败、0 错误、3 跳过；未将跳过的 Broker 用例视为实测。

**清理、互斥与发布**　复核前轮检查点已结束、本机锁实际可取得后，持有工作区外共享状态目录的同一排他 flock，记录运行者、PID、基线和接续步骤。Docker daemon 不可用，未枚举镜像 ID/标签，也未启动或操作任何容器/镜像。所有本轮 Redis、HTTP 线程和中继线程/连接均停止，临时数据、下载、归档、venv、源码和编译输出已清；仓库回归生成的 JAR/target 与隔离 Maven 包在保存证据后移除，不碰共享缓存。独立检出和校验环境只保留到远端确认，推送后清理并写最终检查点。推送前再次 fetch，以普通快进发布；实际远端 SHA、结束时段与后续清理结果写本任务检查点，结果仅发当前对话。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/22be680743ae88990e6f97cc44c05b217457bf94)。

## 2026-12-09 手动续轮 · 同引用两份运单回执，冲突不能冒充幂等成功

**选题与价值**　同步 `6c1d063` 后复核前轮检查点、互斥状态及场景待办，并横向检查下单、退款和发货方案。发现 [承运商结果未知](scenarios/carrier-create-unknown.md)的 `accept()` 在条件更新后只确认状态为 `WAYBILL_CREATED`：先接受 A 运单，再接收同引用的 B 运单，也返回 True，虽然数据库保留 A。用独立 SQLite 夹具复现旧行为后，优先修复已有方案误报，复用[原例程](../labs/python-carrier-create-unknown/README.md)，不新增近义场景。首页、场景、HTTP/SQLite 组件回链和 Skill 问法同步更新。

**修复与实测**　macOS 26.5 ARM64、CPython 3.13.7、SQLite 3.50.4；`python3 -B labs/python-carrier-create-unknown/verify.py` 通过实现者运行及根维护者独立最终复跑。条件更新后同时读取状态与分类运单快照，只有完整主单/子单/签回单号码集合一致才接受。每类列表排序、号码字符串精确比较；兼容原有整数/字符串类型表示，不自行改号码。

两个查询线程各自先用独立连接读 UNKNOWN，并取得真实回环 HTTP 的不同合法回执，Barrier 确认两份都已返回后才写入；Event 在 A 事务提交后放行 B。实际 A=True、B=False，独立重读完整快照仍是 A。同集合乱序及类型表示变化 True；分别改主单、子单、签回单均 False 且旧快照不变；旧版未排序快照用 HTTP 同集合重放仍 True，原始 JSON 不被重写。原提交后断连、空结果/503 保持 UNKNOWN、8016 查原引用、两票及类型分类全部回归通过。

**边界**　HTTP 和 SQLite 是真实本机组件，承运端继续是合成夹具，未连接真实顺丰。受控在途查询交错不等于数据库锁等待或并发负载验证；未模拟 Worker 进程宕机。`reconcile()` 对已完成意图仍短路，不持续发现渠道后来改号；False 表示拒绝接收，未实现持久化冲突队列、告警或人工工单。只比较本例保存的分类运单集合，不是整个渠道响应逐字段相等。原 2026-12-08 验证日期和环境保留。依据：[SQLite 条件 UPDATE](https://sqlite.org/lang_update.html)、[独立连接隔离](https://sqlite.org/isolation.html)、[Python 事务上下文](https://docs.python.org/3.13/library/sqlite3.html#how-to-use-the-connection-context-manager)。

**Skill 与检查**　格式有效（隔离 PyYAML 6.0.2）；目录脚本通过 11 场景、32 个标注问法与文件链接。独立按 Skill 读取同引用冲突、同集合乱序两问，都命中承运商场景及代码；支付通知金额变更仍命中支付场景。以上分别为格式/链接检查和检索演练，未安装或调用客户端。Python AST、Git 差异检查通过。根 Maven verify 使用 JDK 25、隔离 Wrapper 和依赖目录通过：14 项报告、0 失败、0 错误、3 跳过；跳过的 Broker 用例不作为联调实测。

**清理与发布**　使用工作区外的共享本机 flock，记录运行者/PID/开始时段和检查点；本轮按手动请求执行，无定时任务变更。保存验证输出后移除本轮 target/JAR、隔离 Maven 下载与 Wrapper；HTTP 服务、查询线程、SQLite 连接及临时数据库均关闭清除。Docker daemon 不可用，无法枚举镜像基线，未创建或操作容器/镜像，不碰共享缓存。另有未发布的 Spring Session 源码补丁、恢复清单和验证日志归档在本任务状态目录，所需运行进程与构建资源已清，未混入本轮提交。独立检出、校验环境和剩余本轮日志在远端确认后删除；最终远端 SHA、结束时间和后清理结果写入检查点，结果仅发当前对话。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/98bc3e3a14ba6c70cfdda02a87ec0f4a3dd957d2)。

## 2026-12-09 12:00 · 多 SKU 结算遇到锁超时或死锁，原键整笔重试

现有结算验证缺货回滚和同键幂等，但没有真实跑 1205/1213。扩展 [同库结算场景](scenarios/checkout-stock-reservation.md)中的 [Java/MySQL 锁错误重试](../labs/mysql-checkout-reservation/README.md#lock-retry)，按执行阶段错误做有界重试；从外层开启独立事务，同请求清单和请求键，提交结果未知不走这个分支。参考 [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)及[死锁处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-deadlocks-handling.html)。

`sh labs/mysql-checkout-reservation/verify.sh --lock-retry`，托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / Connector/J 8.4.0 / MySQL Community 8.0.46 InnoDB，REPEATABLE READ、回环 TCP/TLS，`innodb_rollback_on_timeout=OFF`、`innodb_deadlock_detect=ON`。第一次跑后完善独立物理连接和缺货不重试断言，完整冷下载跑一次；同步并保留 main 的其他更新后另复跑。第三连接实际观察第一个库存行的主键 X 锁和第二个库存行等待。1205 与 1213 回滚后都无新订单或预留、库存仍 5/7；释放竞争方，用原键在另一物理连接成功提交一次，扣成 3/6，两个预留共 3 件；同键回放不再扣。死锁是测试中故意倒序加锁，事务重量只用于控制本夹具的受害者。持续 1205 恰好尝试两次，失败不留单；缺货只执行一次，第一行库存还原。未测提交响应丢失、Spring、热点吞吐、跨库、连接池及真实支付。

原默认模式、`--lifecycle` 和 `--late-payment` 回归均通过。Skill 11 场景 / 33 标注问法与格式、Shell 和 Git 差异通过；没有认证客户端。扣库存验证结束后测试 MySQL 全部退出、独立运行目录和预取依赖已移除，JDBC 驱动 JAR 预取一份、冷跑下载一份均清理，无 Docker 镜像或共享缓存操作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/52e0321aa67a27ac1bb376d333e1bf0fd42ba34d)。

## 2026-12-09 13:00 · 佣金首页显示待发摘要但不计总数

现有佣金场景已验写侧转账和双流水，本轮补 [发放列表的读侧合同](../labs/mysql-commission-settlement/README.md#grant-page)：查询 `RELEASE` 操作而非双流水，50 条真实发放与待发摘要单独计数，游标使用末条实发的日期与稳定引用。补 [佣金场景](scenarios/commission-settlement-replay.md)、MySQL 组件入口和 Skill 问法。参考 [MySQL LIMIT 与稳定排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html)和 [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

`sh labs/mysql-commission-settlement/verify.sh --page` 预取夹具和独立冷下载各一次；托管 Debian Linux x86_64 / MySQL 8.0.46 InnoDB / CPython 3.12.16 / PyMySQL 1.1.2 / 回环 TCP TLS。一百条实发均从现有写侧入账函数取得。取首页列表之后、查总数之前，第二连接真实提交 ID101，待发从 1 分变 0：同一只读快照仍为 50 个实发 ID 100…51、1 条摘要、总数100。再翻页以日期+引用取 50…1，新请求总数101；旧 `OFFSET 50` 重复 51，到 2 就停；只用日期漏 50。刷新首页才见 101；无实发只有待发时总数0，空账户和恰好50条时无下一页，跨账户游标被拒。冷跑另加入旧日期的 ID102，落到游标之后，第二页纳入它并由下一页取得 ID1，表明这不是跨页冻结。EXPLAIN 实际是 `grant_page` / range / Using index condition，没有 filesort；不外推性能、生产接口、分页签名、跨页快照或实际提现。

原默认结算模式回归仍通过回滚、同键重放、并发与月报 2 分。Skill 11 场景 / 34 标注问法、格式、Shell 语法及 Git 差异通过；未运行认证客户端。MySQL 测试实例及其本轮解包、临时数据和下载已清，无 JAR、Docker 镜像或共享缓存改动。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/595df259762382159535079bdff92de54515ab71)。

## 2026-12-09 手动续轮 · 未决退款在正常 JVM 重开后仍保留原金额

**选题理由与新增价值**　从 `22e66e9` 同步，检查首页、Skill、场景与待办，以及近期下单锁重试、佣金分页和退款方案。原 [H2 退款未决槽](../labs/h2-refund-pending-line/README.md)只验证同 JVM 内存库，不能作为重启恢复证据。本轮补 [部分退款场景](scenarios/partial-refund-budget.md)的正常进程退出后文件库重开步骤，复用原 `reserve()`、`settle()` 金额及事务规则；首页、H2 组件回链、场景和 Skill 问法同步更新。已有 MySQL 的项目仍优先同库付款级预算，不把 H2 单行门禁当多行总额度或迁移建议。

**真实验证**　用户授权的 Mac、macOS 26.5 ARM64、OpenJDK 25，H2 JDBC 实际报告 `2.3.232 (2024-08-11)`。`sh labs/h2-refund-pending-line/verify.sh --restart` 在独立临时目录下载固定 H2 JAR、编译 classes；实现者与根维护者分别运行最终版本通过。父 JVM 依次启动四个不同子 JVM，确认前一进程正常关闭 JDBC 并退出 0，才启动下一进程，共用同一绝对路径文件库。只有首阶段执行 schema，后续 `IFEXISTS=TRUE` 且不建表或重置记录。

A 冻结 1 件/333 分提交后退出；第二个子 JVM 读到 A=PENDING/333、pending_id=A，同 ID 回放仍 333，改件数拒绝，B 被挡且无申请残留，UNKNOWN 结果不释放。第三个子 JVM 只在合成明确 FAILED 后释放 A；B 两件 666 分、C 一件 334 分分别 SUCCESS，重复成功无增量。第四个 JVM 独立重开核 A FAILED/333、B SUCCESS/666、C SUCCESS/334，成功 3 件/1000 分、未决 ID NULL、PENDING 冻结合计 0。原内存并发、A 迟到成功后 B=667 的分支一并回归；无参数原命令另独立复跑通过。

**覆盖边界**　这些是正常提交、关闭连接及进程退出后重开，不是 SIGKILL、掉电、文件损坏或同时多 JVM 共享文件库。数据库仍把结果未知的申请记为 PENDING，UNKNOWN 是本例结算输入，不虚构新增持久化状态。终态由合成输入提供，没有真实退款渠道、付款级多行预算、MySQL 联调、集群或自动发送/查单 Worker 恢复。参考 [H2 2.3.232 内存库与文件关闭说明](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/docsrc/html/features.html)、[官方发行](https://github.com/h2database/h2database/releases/tag/version-2.3.232)与 [JDBC Connection](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html)。

**Skill 和仓库检查**　格式有效（独立 PyYAML 6.0.2）；目录脚本通过 11 场景、36 个标注问法及本地文件链接。独立按 Skill 查 H2 正常重启、强杀/掉电证据缺口，并抽查 MySQL 同付款多行退款仍先命中付款级预算；格式/链接检查、检索演练与实际客户端调用分开记录，本轮未安装或调用客户端。Shell 语法、Git staged/unstaged 差异通过。根 Maven verify（JDK 25、隔离 Wrapper/依赖目录）通过：14 项报告、0 失败、0 错误、3 跳过；跳过的 Broker 测试不算联调。

**互斥、清理及发布**　手动轮实际 13:35 开始，取得工作区外共享本机 flock，记录运行者、PID、基线及检查点；无定时任务变更。各次 H2 父子 JVM 均退出，运行脚本清掉本轮 H2 JAR、classes 和文件数据库；保存证据后清除根 Maven target/JAR、隔离下载及 Wrapper，不动共享缓存。Docker daemon 不可用，无法枚举镜像基线，未创建或操作任何容器/镜像。独立检出、格式校验环境与本轮日志在远端确认后清理；原有未发布源码草稿仍归档保留。推送前再次 fetch，使用普通快进发布，最终远端 SHA、结束时段和后清理结果写本任务检查点，结果仅发当前对话。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a06398e64b3ac612096d819f9337222af518f48c)。

## 2026-12-09 14:00 · 发货 Excel 的长订单号和前导零，原样落库

已有 POI 类型验证、CSV 和分批独立示例，但没有同一工作簿到 MySQL 的整批接入。新增 [发货文件导入场景](scenarios/shipment-file-import.md)和 [POI＋MySQL 联调](../labs/poi-shipment-literal-id/README.md#mysql-import)，从首页、场景、组件和 Skill 可到。参考 [POI 读取单元格](https://poi.apache.org/components/spreadsheet/quick-guide.html#Getting+the+cell+contents)和 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

`sh labs/poi-shipment-literal-id/verify.sh --mysql` 两次完整冷跑；托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / Apache POI 6.0.0 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB 回环 TCP/TLS。独立连接确认真实 XLSX 的 19 位订单、行号 -1/-2 保留，运单 000123 与 123 不混。同一行引用可在不同订单或不同供应商下共存；同文件重放新增零条，原批三条都识别为重放。后行与已存运单冲突时，前一条新行一起回滚；显示为 000123 的数值格、公式格、缺格在 C3 拒绝，原库不动；修正后新增 1、重放 1，最终 5 条。仅验隔离小 XLSX、数据库事务和文本绑定，未接供应商、商城或真实发货，未测跨库、权限实现、并发和大表分批。

原 POI 类型模式回归通过。Skill 12 场景 / 37 个标注问法、格式及 Git/Shell 差异检查通过，未运行认证客户端。所有 MySQL 正常退出，三次的独立工作区、JAR、XLSX、数据库和 TLS 文件已清，无 Docker 或共享缓存动作。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/03631b315983613ab686f06f361623d8ed891e42)。

## 2026-12-09 15:00 · 仓区配额整版发布，不混读新旧值

从 `e747d9c` 同步首页、场景待办、组件、Skill、近期 XLSX 导入和退款等验证。本场景已有 INI/YAML 严格解析，没有后台一次发布多个仓、请求跨版本的独立证据。为已有 MySQL 的项目补 [整版发布与固定版本](../labs/mysql-warehouse-quota-revision/README.md)，不替代文件方案。参考 [MySQL 8.0 锁定读及示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与[一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)，官方仓库核对 `mysql-8.0.46` 标签。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB，回环 TCP/TLS。运行 `sh labs/mysql-warehouse-quota-revision/verify.sh`（独立冷下载、以及仅本轮临时发行包各一次）。验证冷启关闭读取，缺项、重复仓、越界和布尔配额不替换活动版；候选明细与活动指针写入后回滚，独立连接始终看旧 v1=12/30，v2 无残留。真实两发布连接争锁由 performance_schema 观测；旧编辑等待后被拒绝，无 v3。READ COMMITTED 请求重查活动指针读出混搭 12/24；固定 v1 读 12/30，下一请求 v2 为 18/24。不把合成配额测试视为实际派单；未验证 Java Mapper、缓存、只读副本、旧版删除及提交响应未知。

按 Skill 从“整版发布、活动指针、请求不混读”定位原仓区场景、MySQL 命令与证据，复核严格文件路径；目录 12 场景/38 标注问法、Skill 格式、Shell 语法和 Git 差异检查通过，未运行客户端。INI 和四项 YAML 原测试回归通过。本轮两个 mysqld 正常退出，独立数据库、安装包、TLS 和试验目录已清；JAR 基线与结果均无，环境无 Docker，未使用镜像或共享缓存。仅在推送确认后清理一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8fb45fe01a2d10f6c2907296564bc6b37a9531ec)。

## 2026-12-09 16:00 · 下单提交断线，用原结算键确认而不重复扣库

从 `8ed7d91` 同步首页、场景目录、Skill、待办、组件和近期提交。已有 1205/1213 明确回滚重试，没有提交请求或响应丢失的直接证据。选择 [下单结算提交断线](../labs/mysql-checkout-reservation/README.md#commit-gap)，沿用原订单、预留和唯一键，不另建订单方案。参考 [Connector/J 官方提交排查](https://dev.mysql.com/doc/connector-j/en/connector-j-usagenotes-troubleshooting.html)及核对 [8.4.0 ConnectionImpl 源码](https://github.com/mysql/mysql-connector-j/blob/8.4.0/src/main/user-impl/java/com/mysql/cj/jdbc/ConnectionImpl.java)。

托管 Debian 13 x86_64 / OpenJDK 21.0.13.1 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB REPEATABLE READ。运行 `sh labs/mysql-checkout-reservation/verify.sh --commit-gap` 两次（同轮临时下载和独立冷跑各一次）。不解密 TLS 的回环转发器仅在 JDBC 提交阶段切断选定方向：截断请求时独立连接查无订单与预留、库存 5/7；截断回包时独立连接确认已有原单、两条预留、库存 3/6。两种实际 JDBC 异常均为 08S01，均未走 1205/1213 原地重试。用新连接沿用同一买家、原键及原内容，分别建单或返回原单，最终各一单、两条预留、可用量 3/6。重放仍是同一单号，改数量拒绝。未验证真实商城、支付、连接池、主从切换或线上代理。仓库示例的读空只代表当次查询不可见，不授权换键补单。

无参数、`--lock-retry`、`--lifecycle`、`--late-payment` 回归通过。按 Skill 用“提交断线、08S01、按原键查订单”找到现有结算场景和本实验，区分锁错误与提交未知。目录 12 场景 / 39 标注问法、Skill 格式、Shell 语法和 Git 差异通过，未运行认证客户端。六个 MySQL 夹具退出；下载、生成 JAR、独立数据库、TLS 与临时文件已精准清理，未用 Docker 或共享缓存。远端确认后清独立检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/306a4d572ddd4e4ed44cf49460f95f7840473f82)。

## 2026-12-09 17:00 · 商品下架后，迟到库存不能让展示恢复可售

从 `ffd11f2` 同步并检查首页、场景索引、待办、Skill、Redis/MySQL 分册和近期提交。原下单方案负责防超卖；已有 Memcached CAS 只检查覆盖当前缓存项，不代表真实 MySQL 乱序事件。新增[库存展示防乱序](scenarios/stock-display-out-of-order.md)，同库写版本和待发快照，真实 Redis 用 Lua 拦截旧消息和旧回填。参考 [Redis 原子脚本](https://redis.io/docs/latest/develop/programmability/eval-intro/)、[7.4.12 上游测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/scripting.tcl)与 [MySQL InnoDB 锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking.html)。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / redis-py 5.2.1，真实 MySQL 8.0.46 InnoDB 回环 TLS + Redis 7.4.12 回环 TCP。最终 `sh labs/mysql-redis-stock-view/verify.sh` 以冷下载构建及同轮临时发行包各跑一次。完整快照的相邻 BIGINT 版本 9007199254740992/3 可精确区分；晚到库存 5 不复活下架商品，重投忽略、同版异状态拒绝。DEL 后旧事件不建键；主库回填仍下架。读到旧快照但落缓存前已见上架 2 的事件，脚本提高版本下限，拒绝旧快照，查询重读后才显示 2。旧加载标识不能覆盖重建后的下架结果。测试从真实 MySQL 待发记录取值并手工安排重放顺序；未提交/回滚的记录对独立连接不可见。未连 Broker 或商城，DEL 非真实淘汰；未验复制、漏发补偿和消息延迟上界。

从商品下架/旧库存/迟到回填命中新场景、SQL 与 Lua，再核对最后一件库存仍路由到结算、退出异常仍路由到会话。目录校验 13 场景 / 40 标注问法，格式、Shell 和 Git 差异检查通过；无真实客户端生成回答。各次 Redis 和 MySQL 均退出；独立下载、二进制编译产物、TLS、数据库和临时目录已清，无 Docker 或共享缓存动作。远端确认后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/67a16e7c24c85508815195fc46054905299baf25)。

## 2026-12-09 18:00 · MySQL 发货任务超时重领与锁后拒绝过期回执

从 `3a84060` 同步首页、现有发货场景、待办、Skill、MySQL 分册和近期提交。MySQL 基础 SKIP LOCKED 例程只验领取，PostgreSQL 已有租约而 MySQL 尚无。新增 [MySQL 单库租约](../labs/mysql-shipment-lease-claim/README.md)作为已有 MySQL 的简化路径，不要求 Redis。参考官方 [SKIP LOCKED 多连接示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[日期时间语义](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)与 [8.0.46 时间函数源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_timefunc.cc)。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB READ COMMITTED，TCP/TLS 回环。运行 `sh labs/mysql-shipment-lease-claim/verify.sh` 两次（一次临时下载复用、一次从头下载）。A 未提交锁住 101 时 B 取到并完成 102；A 的暂存领取回滚后，101 领取代数 1。真实行锁等待在到期前由 performance_schema 观测，释放时已过期，锁后独立 SQL 重验拒绝回执。B 重领为 2；旧 A 拒绝，B 初次写入回滚无回执，再写只落一条，原票据同内容重放与改内容冲突分开。201 的负对照在锁前就发起 UPDATE，UTC_TIMESTAMP 仍取语句开始值，到期后错误命中一行，该写入回滚。业务回执为合成值，未验承运商、Redis、吞吐、续租、主从切换及应用框架。

按 Skill 查“单库租约、等锁跨过到期、旧 Worker 拒绝回写”，区分 MySQL 路径、PostgreSQL/Redis 组合及真实承运商结果。目录 13 场景 / 41 标注问法、Skill 格式、Shell 与 Git 差异检查通过，没有运行客户端；早期 MySQL JDBC/其他数据库例程仅补关联，不重新标注运行日期。两个隔离 mysqld 正常退出；临时 MySQL/Python 下载、数据目录、TLS 和日志已清，无 Docker 或 JAR 操作，不动共享缓存。远端确认后删除独立检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/06334f1080d398251d17296f9fa33085708d4356)。

## 2026-12-09 19:00 · 同笔支付换通知与同单第二笔收款分开

核对 `3436003` 的首页、Skill、既有支付方案、组件和待办。已有 PostgreSQL 的通知门禁，但缺用户常用 MySQL 的同库实现，以及按交易号区分同笔重投和第二笔成功。新增 [MySQL 双键和待对账](../labs/mysql-payment-notify-idempotency/README.md)，补入现存场景，不另建支付渠道或退款发送器。参考 [MySQL 唯一约束](https://dev.mysql.com/doc/refman/8.0/en/constraint-primary-key.html)、[锁定读示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与 [8.0.46 InnoDB 插入源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB READ COMMITTED，TCP/TLS 回环。运行 `sh labs/mysql-payment-notify-idempotency/verify.sh`，准备阶段做隔离预跑，19:00 到点另冷下载完整复测通过。¥19.90 的 101 订单在首笔事务强制回滚后仍 PENDING，通知/交易/待履约皆为零。实际观测第二条成功通知等待订单行锁；T-1 标为首笔，T-2 入待对账，仅 T-1 产一条待履约。相同通知重投，或换通知 ID 对应相同的首笔/额外交易，不重复产生业务结果。同通知改金额/订单、错币种或交易换绑拒绝，102 仍 PENDING；第二合成商户同文本 ID 可在本例作用域独立入账。以已归一化的合成通知测试，不代表实际验签、渠道编号范围、付款、退款、关单、消息发送或履约。

按 Skill 用“同笔支付换通知 ID、同单第二笔收款、渠道交易号”找到 MySQL，以及原 PostgreSQL、签名或迟到付款路径的边界。目录 13 场景 / 42 标注问法、格式、Shell 语法和 Git 差异通过，无认证客户端实际调用。所有隔离 MySQL 退出，临时下载、TLS、数据库及日志已清；无 Docker/JAR，不动共享缓存。远端确认后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/42e807c7b368b94f93a368358cc6170451496eb0)。

## 2026-12-09 20:00 · 首页未登录访问次数与跨天登录人数

从 `8ec2c47` 同步首页、场景/待办、Skill、MySQL 与 Redis 分册和近期提交。Redis 已有跨日 HLL 估计，但没有「匿名只算次数、选区间精确登录人数」的场景。新增[访问次数与登录人数](scenarios/visit-pv-uv.md)，同一 SQL 提供日报和区间卡片。参阅 [MySQL 聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)、[日期序列 CTE](https://dev.mysql.com/doc/refman/8.0/en/with.html)和 [8.0.46 聚合上游测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/func_group.test)。Redis HLL 为独立实验；ClickHouse 仅链接官方函数，本场景未联调。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB，TCP/TLS 回环。运行 `sh labs/mysql-visit-pv-uv/verify.sh` 最终版冷下载和同轮临时发行包各通过一次。合成首页事件按北京日期 7/8/9 日访问 5/3/0 次，未登录 2/1/0 次，登录人数 2/2/0；全区间 8 次＝登录 5＋未登录 3，登录人数 3 而非日人数之和 4。核对首日零点纳入、排除止日零点、微秒边界、连接时区 -05:00 不漂移、页面过滤/改日期、空日、事件重放和成员 0 拒绝。同事件事后改会员不覆盖原匿名记录。未连真实 Quick BI、ClickHouse 或埋点；未验证采集完整性、吞吐或带夏令时时区。

按 Skill 由“未登录访问次数、跨天登录人数、日 UV 不相加”找到场景和 SQL，目录 14 场景 / 43 标注问法、Skill 格式及 Shell/Git 差异检查通过，无认证客户端生成答案。MySQL 均正常退出；下载、数据库、TLS 和临时文件已清，无 Docker 或 JAR，不动共享缓存。远端确认后删除独立检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3cfea9c62f923d5f8bb0cf9f160c86c1a96c01fc)。

## 2026-12-09 21:00 · ClickHouse 匿名访问次数与区间精确人数

从 `5fd689a` 同步首页、场景、待办、Skill、ClickHouse 分册与近期提交。上一轮 MySQL 与已有 Redis 近似结果不能直接代替已落 ClickHouse 的埋点，因此在同一[访问场景](scenarios/visit-pv-uv.md)补数据库内精确方案，不重复建档。对照上游 [chDB](https://github.com/chdb-io/chdb) 及 ClickHouse [uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)、[DateTime64](https://clickhouse.com/docs/sql-reference/data-types/datetime64)和 [GROUPING](https://clickhouse.com/docs/sql-reference/aggregate-functions/grouping_function)。

托管 Debian 13 x86_64 / CPython 3.12.16、chDB 4.5.1 / ClickHouse 26.11.1.1 嵌入式 MergeTree。`sh labs/clickhouse-visit-pv-uv/verify.sh` 先用同轮下载验证，再冷下载复测。真实 SQL 按北京半开区间处理微秒边界、页面筛选、缩窄日期和无访问。合成首页日志直接数 10 行；规范化并折叠重投后 8 次（登录 5、匿名 3）。同一会员同一微秒的两个真实事件保留。日人数 2+2，区间重新去重是 3，不是 4；把匿名变成普通 ID 则错误得到 4。只折叠规范化后同内容；同事件 ID 冲突需入口门禁。未验独立 Server、旧版 22.8 或 Quick BI、真实采集、分布式和性能。

按“ClickHouse 埋点精确人数、未登录访问次数、日 UV 不相加”路由到对应 SQL，并与 MySQL 和 Redis HLL 区分。14 场景 / 44 标注问法、Skill 格式、Shell 语法、Git 差异检查通过；无客户端生成验证。两次独立会话正常关闭，数据库、wheel 解包及临时运行目录已清，无 Docker 或 JAR，不动共享缓存。远端确认后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7ee5a7058676303b6849adfc5f84094de4583e42)。

## 2026-12-09 22:00 · ClickHouse 22.8 访问日报与区间行兼容

从 `7652de2` 同步首页、场景、Skill、组件分册、待办与近期提交。21:00 仅验证嵌入式 26.11；历史技术栈的 22.8.5.29 是有明确验收条件的兼容性缺口。使用 [22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)，对照 [ClickHouse GROUP BY](https://clickhouse.com/docs/sql-reference/statements/select/group-by) 与 [HTTP 参数](https://clickhouse.com/docs/interfaces/http)，仍复用[同一访问场景](scenarios/visit-pv-uv.md)进出数据和运行验证。

托管 Debian 13 x86_64 / CPython 3.12.16。用 SHA-512 校验官方 tgz，`sh labs/clickhouse-visit-pv-uv/verify-server.sh` 冷下载及本轮包复用均通过。真实 22.8.5.29 Server 仅回环 HTTP，验证页面和日期参数。负对照中旧 SQL 能运行，却把整段 8 次标成 1970-01-01 的日行，把两个日行错标为区间。修复后以 `group_by_use_nulls=1` 产生的空日期判断汇总行，日期源非空。日行 5/3 次、登录人数各 2；区间 8 次、未登录 3、登录人数 3；另验重投、空页、页面过滤、日期与微秒边界。chDB 4.5.1 / 引擎 26.11.1.1 冷下载运行 `sh labs/clickhouse-visit-pv-uv/verify.sh` 同结果。旧版仅隔离复现，不是部署建议；无真实 Quick BI、生产表映射、真实采集、集群或性能证据。

按 Skill 从“22.8 日期汇总行错位”回到原场景、SQL、Server 验证，再核对原 MySQL 与 Redis HLL 仍独立。14 场景 / 45 标注问法、Skill 格式、Shell 与 Git 检查通过，未实际调用客户端。Server 退出，临时发行包、解压二进制、数据库、日志和 Python wheel 已清；无 Docker/JAR，不动共享缓存。远端确认后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6b70240f244ae3c91fca8952609dd8e1bc10ad65)。

## 2026-12-09 23:00 · 运营改限品券规则，旧报价不建单

从 `87b84a5` 同步首页、Skill、MySQL 分册、场景、待办和近期记录。现有活动版本只验全单活动，券范围和面额原先假定不可变。复用[限品券核销](../labs/mysql-coupon-scope/README.md#coupon-policy-version)，补原子发布、一致预览、下单锁规则和版本回放。对照 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)与 [8.0.46 UPDATE 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/sql_update.cc)。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB 回环 TLS。`sh labs/mysql-coupon-scope/verify.sh --redeem` 同轮包和冷下载各通过；基础报价、`--promotion`、`--promotion-checkout` 回归通过。合成购物车 60+50 元，券从 SPU 11 改到 SPU 22、面额 15 变 10，旧 ¥95 被拒且不建单不核销，重新报价 ¥100；已开只读预览仍见一致旧版。用 `performance_schema` 观测两个方向的真实行锁等待；过期后台编辑与注入回滚保留版本 2，下单先锁时运营等待 ¥100 落单，版本 3 改到 SPU 11 满 ¥61，另一买家不合资格，原请求重试仍回 ¥100。仅单券同库，未验证券和活动共同改版、真实发券、库存支付、锁超时、生产迁移和跨库。

按 Skill 查“运营改券门槛或适用 SPU”命中核销，区别于活动规则。14 场景 / 46 标注问法，格式、Shell、Git 差异通过；无实际客户端调用。所有测试 mysqld 退出，下载、解包、驱动、库文件和 TLS 已清，无 Docker/JAR，不动共享缓存。远端确认后删除一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/391d9bc85f687d2b72c45bdf90907d3b9ab4762b)。

## 2026-12-10 00:00 · 中文发货 Excel 同名表头先拒绝，整批不写

从 `99fedb5` 同步首页、Skill、场景、POI 分册、待办和维护记录。现有英文模板已验长编号和重放，却不覆盖一行标题后的同名中文列。复用[发货导入](scenarios/shipment-file-import.md)及已有 POI/MySQL 例程，给明确的合成模板加表头歧义门禁，不猜未验证的供应商映射。参阅 [POI 6.0 Cell](https://poi.apache.org/apidocs/6.0/org/apache/poi/ss/usermodel/Cell.html)、[Quick Guide](https://poi.apache.org/components/spreadsheet/quick-guide.html)和 [Apache POI 上游](https://github.com/apache/poi/tree/REL_6_0_0)。

托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / POI 6.0.0 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB 回环 TLS。`sh labs/poi-shipment-literal-id/verify.sh --mysql` 两次冷下载均通过；基础 `verify.sh` 类型回归也通过。A2、B2 同名，报工作表与两个坐标、无写入；修正表头后，B4 数值长号仍拒绝且第一条有效记录也不落库。两条完整字符串保留 `-1/000042` 与 `-2/000043`，新增 2，重传新增 0、重放 2。原英文小表、冲突整批回滚、公式和缺格验证继续通过。只用合成中文模板，未验证聚米原件、EasyPOI 注解、多文件、并发或真实发货。

从“重复订单编号表头、同单两条发货行”命中现有场景并打开代码和证据。14 场景 / 47 标注问法、Skill 格式、Shell 和 Git 差异通过，未实际调用客户端。所有隔离 MySQL 退出；依赖 JAR、XLSX、数据库、TLS、下载与临时目录都已清，无 Docker 或共享缓存操作。远端确认后删除一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9619e3b8023f15b7d5638c51bc274d6210a528e7)。

## 2026-12-10 01:00 · 卡价四位小数：找来源、保整数位、对账回填

从 `a8a984d` 同步首页、Skill、场景与待办、ClickHouse 分册和近期记录。已有四位价格窗口看的是“上一笔在时段外”，未验证“已存精度丢失”。新增[定点精度场景](scenarios/card-price-precision.md)，区分精确源、窄列历史、独立变动额、仅展示；复用旧版 Server 启动器。依据 [MySQL DECIMAL](https://dev.mysql.com/doc/refman/8.0/en/fixed-point-types.html) 与[取整](https://dev.mysql.com/doc/refman/8.0/en/precision-math-rounding.html)、[ClickHouse Decimal](https://clickhouse.com/docs/sql-reference/data-types/decimal)、[22.8.5.29 上游发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 TLS → ClickHouse 22.8.5.29 回环 HTTP / MergeTree。`sh labs/mysql-clickhouse-card-price/verify.sh` 用同轮发行包及冷下载验证，改变共享启动器之后的 22.8 访问报表回归也通过。精确 12.3401→12.3499 的旧 ClickHouse 二位文本截断路径就是 12.34→12.34，真实 ALTER 加宽仍差 0。另一条真实 MySQL 窄端点做了取整，端点算 0.0100，但原样复制的独立变动额保留 0.0098。由独立可信四位源写影子表还原 0.0098，并保住 99,999,999.9900 的八位整数范围。传输由 Python 文本绑定，不是 CDC；未连真业务、Quick BI 或分片，未验生产 DDL、切换或 Java。

按“卡价四位小数、扩列不恢复旧精度、前后价与独立变动额”查到新场景、SQL 及双库实验，区分历史窗口例程。15 场景 / 48 标注问法，Skill 格式、Shell、Git 差异通过，未实际调用客户端。两库回环实例、下载、解包、临时数据与 TLS 已清，无 Docker/JAR 或共享缓存操作。远端确认后清独立检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/189aa161208c5b93e20a4c849be1339ee34801b2)。

## 2026-12-10 02:00 · 邀请贡献榜付款后上升，固定版本才不漏

从 `6682a62` 同步首页、分册、Skill、近期记录、场景与待办。已有发放记录用结算日期和引用翻页；邀请排的是变化的月支付贡献，不能照搬。新增[邀请贡献榜](scenarios/invite-contribution-ranking.md)：已确认支付构成实际榜单，固定月版本才保证一次浏览不漏。依据 [MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[降序索引](https://dev.mysql.com/doc/refman/8.0/en/descending-indexes.html)及 [8.0.46 查询范围源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/range_optimizer/range_optimizer.cc)。

托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-invite-ranking/verify.sh`，同轮包和冷下载均通过。初看 A/B，C 从 ¥9 涨到 ¥11、E 首付 ¥1；实时旧游标下一页 D/E 漏 C，固定版返回 C/D；旧版 E 仍属未付，刷新得到 A/C/B/D/E。同额 ID、版本头与行的事务可见性、回滚、跨用户/月/筛选/版本拒绝及北京时间跨月均通过。商城 699 分＋抽盒 501 分，合计 1200，而已存佣金 6+5=11 分，不按月合计重算 12 分。合成已支付事件；无真实账本、用户接口/鉴权、退款、并行发布或快照过期清理。并未修改既有页码 API。

Skill 从“月贡献榜翻页、付款后排名上升、固定榜单版本”命中邀请记录，与发放流水分开；16 场景 / 49 标注问法、Skill 格式、Shell 和 Git 检查通过，无实际客户端调用。MySQL 实例、解包、驱动、库文件和 TLS 均已清，无 Docker/JAR，不动共享缓存。远端确认后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f64f12370059e74f060350a17c2344840a826a45)。

## 2026-12-10 03:00 · 同源 binlog 轮转与旧文件缺失

从 `74fba2e` 同步首页、Skill、场景/待办、CDC 分册和近期提交。现有发货 CDC 同一文件已验提交中断与目标回滚，Canal 恢复又有独立同文件证据；跨日志仍缺真实验证。复用 [MySQL → SQLite](../labs/mysql-binlog-shipment-outbox/README.md#rotation)，按源的保留文件序列核对文件，再看文件内偏移。参考 [MySQL Binary Log](https://dev.mysql.com/doc/refman/8.0/en/binary-log.html)、[FLUSH](https://dev.mysql.com/doc/refman/8.0/en/flush.html)、[PURGE](https://dev.mysql.com/doc/refman/8.0/en/purge-binary-logs.html)和 [8.0.46 mysqlbinlog 上游](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/client/mysqlbinlog.cc)。

托管 Debian 13 x86_64 / CPython 3.12.16 / MySQL 8.0.46 ROW/FULL / mysql-replication 1.0.17 TLS / SQLite 3.53.1。`sh labs/mysql-binlog-shipment-outbox/verify.sh` 两次冷验证。已有 17 件，再在旧日志提交 4 件，真实 FLUSH 后新日志提交 6 件。最终一次旧 4470 → 新 711，单纯比偏移会误拒；真实续读到新文件。目标注入失败只保留旧文件和 21 件，重试后 5 行/27 件；反向写入和旧读者不能回退。实验源 PURGE 后旧断点被拒、良好断点还能读，件数不变。未测源或日志重置、运行中清理竞态、Canal/RocketMQ、GTID、HA、线上接入或实际补数。

按 Skill 从“binlog 轮转偏移变小、旧日志清理拒绝跳读”找到本实验，区别 Canal 证据。16 场景 / 50 标注问法、格式、Shell 和 Git 检查通过，无客户端调用。MySQL 和 SQLite、发行包/驱动、TLS 与运行目录已清；无 Docker、JAR 或共享缓存。远端确认后删除独立检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ff1186f6351d70012ab7d33b13367d0780634ead)。

## 2026-12-10 04:00 · Canal 重启：新消息正常不代表停机积压补齐

检查 main 的首页、Skill、场景索引、待办、已有 Canal 文件位点及重发例程，并对照 [Canal 1.1.8 起点选择源码](https://github.com/alibaba/canal/blob/canal-1.1.8/parse/src/main/java/com/alibaba/otter/canal/parse/inbound/mysql/MysqlEventParser.java#L377-L474)和 [file-instance 配置](https://github.com/alibaba/canal/blob/canal-1.1.8/deployer/src/main/resources/spring/file-instance.xml)。此前只验证了游标保留与落后，这次补齐“换了空目录，后续同步正常却漏停机窗口”这一反例。[场景入口](scenarios/shipment-outbox-event.md)和[数据同步分册](components/data-pipelines.md)都可找到[接入建议与双模式复现](../labs/canal-rocketmq-shipment-replay/README.md#source-empty-meta)。

**真实联调**　OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Python 3.12.16；MySQL 8.0.46 ROW/FULL → Canal Server 1.1.8 → RocketMQ 5.3.4 Remoting → Java/SQLite JDBC 3.51.2.0（库 3.51.2）。运行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-empty-meta` 和 `--source-retained-meta`，两边分别使用独立夹具：停机提交 6 件、恢复后写 8 件，MySQL 都是 5 个 ID、26 件。无预设起点且新目录为空时，日志走当前末尾且选中真实水位 `binlog.000001:2650`，旧游标未修改；RocketMQ 消费及下游只有 4 个 ID、20 件，唯独停机的 6 件缺失。保留原目录时走历史位点 `binlog.000001:2313`，五个事件消费各一次，26 件全部入账。回归原 `--source-restart` 与 `--source-unflushed`。只验同一源、同文件、非 GTID；未验位点损坏、实际卷重建与云 ONS 等，未连接生产系统。

**Skill 与清理**　静态检查及目录完整性通过（16 个场景、51 个带标注案例）；人工从“重启后只同步新消息”走到发货场景、对照例程与证据，不等同于客户端调用。验证后清理本轮独有的发行包、依赖 JAR、解包目录、测试实例与临时数据；镜像/JAR 基线已记录，云端无 Docker，未下载镜像或修改 Maven 缓存。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ab82c5d31499c15ca2ae957608cfd8ed54d6f88)。

## 2026-12-10 05:00 · 优惠券与满减一起改版，防止拼出未发布价

同步检查首页、场景索引、待办、近期提交与 Skill。已有场景分别实测券政策和活动变更，不证明联动。对照 [InnoDB 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)和[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)，在[限品优惠券场景](scenarios/coupon-scoped-threshold.md)加入[同库组合版本模式](../labs/mysql-coupon-scope/README.md#promotion-bundle)，仅在规则必须一起生效时采用。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB TCP/TLS。运行 `sh labs/mysql-coupon-scope/verify.sh --promotion-bundle`：购物车 110 元，分次读跨过真实提交，旧活动搭新券得到未发布的 80 元；老快照是 75 元，新快照是 70 元。第三连接确认两个方向的主键锁等待：管理员先发布时旧提交不建单、不核销；订单先拿锁则以版本 2 的 70 元提交，版本 3 发布后同一请求只回放，不再用券。发布回滚、过期编辑 CAS、不同提交不复用也通过。无参数、`--redeem`、`--promotion`、`--promotion-checkout` 四个旧模式均回归通过。未测多活动、跨库缓存、锁超时吞吐、Java Mapper、实际售后/支付。

**Skill 分层与清理**　静态校验、16 个场景/52 条带标注案例及手工检索路径通过。Codex CLI 0.172.0-alpha.2 原生项目发现通过；一次 `--ephemeral` 只读显式调用在模型前因 app-server 初始化遇只读文件系统退出，未得到回答，不能算客户端回答验收。只清理本轮部署的临时 Skill 链接、库实例、解包依赖及临时文件；基线及试验目录已核验，无 Docker 镜像或共享 Maven 缓存改动。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9b25fd99998cc29dea5684ee28f4ab5924196faa)。

## 2026-12-10 06:00 · 结算页可用、不可用券只分类一次

同步并复核首页、场景、待办、Skill 和近期改动。此前例程验证报价与下单提交，不保留无法用券的候选行，不能直接生成两个 UI 列表。依据 [MySQL EXISTS](https://dev.mysql.com/doc/refman/8.0/en/exists-and-not-exists-subqueries.html)及[一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)，在[限品券场景](scenarios/coupon-scoped-threshold.md)添加[独立的统一预览](../labs/mysql-coupon-scope/README.md#coupon-lists)，不改变报价、确认下单或核销契约。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB/TLS。运行 `sh labs/mysql-coupon-scope/verify.sh --coupon-lists`。真实 SQL 执行两个旧条件的合成负对照，A100+B1、A10+B90 两组都进入两个标签；新模式下只进一个列表，第一组可用，第二组还差 90 元，纯 B 不匹配而不是差 0 元。覆盖两数组互斥与集合并集、未勾选/零价/同价多行、空限品范围、全场、已核销和其他买家排除；一次规则改为限 B 后，同一旧快照保持原可用标签，新快照读到版本 2 并显示差 99 元。未写订单或核销；五个原模式回归通过。未连接真实 Mapper、前端、商品名、缓存、有效期或生产系统。

**Skill 和清理**　16 场景/53 带标注案例、格式及人工按“两列表重复”到 SQL 和运行证据的路径通过。未执行实际客户端回答。语法及 Git 差异检查通过。无 Docker、无镜像下载，JAR 和无存留实例已按基线核对，专用依赖和本轮临时目录已清理，不修改共享缓存。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9be8cd5f9d77c2ac1fa85649fab5c67df5a5fa8c)。

## 2026-12-10 07:00 · 发货 Excel 单文件合同，拒绝多文件只导第一份

检查首页、场景索引、待办、现有 POI/MySQL 实验和近期提交。旧实验验证单个工作簿的行和表头，没检验一次请求里到底有几份工作簿。对照 [Spring 6.1.21 文件映射源码](https://github.com/spring-projects/spring-framework/blob/v6.1.21/spring-web/src/main/java/org/springframework/web/multipart/support/AbstractMultipartHttpServletRequest.java#L80-L99)与 [Servlet multipart 解析器](https://docs.spring.io/spring-framework/docs/6.1.21/javadoc-api/org/springframework/web/multipart/support/StandardServletMultipartResolver.html)，在[发货文件导入场景](scenarios/shipment-file-import.md)加[单工作簿联调](../labs/poi-shipment-literal-id/README.md#multipart-single-workbook)。只在产品约定一请求一份工作簿时采用；多文件应另选批处理合同。

**实测**　托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Spring 6.1.21、嵌入式 Tomcat 10.1.62、POI 6.0.0、Connector/J 8.4.0、MySQL 8.0.46 InnoDB TLS。运行 `sh labs/poi-shipment-literal-id/verify.sh --upload`，通过回环 TCP 发送真实 multipart：同名两份实际收 2、旧扁平 Map 为 1；异名两份 Map 为 2、旧提前返回对照只访问 1。新入口两种均 HTTP 400，零份/错字段/空文件也拒绝，均不调用导入器、库仍空；一份异常类型工作簿 422 且不落库。一份合法文件返回 200，插入两条独立发货行，运单分别为 000042、000043；重传新增 0、重放 2。无参 SAX 类型和原 `--mysql` 均回归。没有使用实际 Spring Boot 控制器、外部供应商文件或账号，不涉及外部发货、真实 MVC/Boot 项目、并发、认证和多文件事务。

**Skill 与清理**　格式检查、16 个场景/54 例静态校验及人工按“传两份只导第一份”回查代码与证据通过；没有实际客户端回答，未宣称远端 CI。退出后核对本轮 Servlet/MySQL 实例、专用 XLSX、编译结果和依赖目录/JAR 已清理，未修改共享 Maven 缓存，无 Docker 镜像。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1f5554317a677f5b6d022691f3833d3089c49513)。

## 2026-12-10 08:00 · 按箱子筛选时区分访问未知与零次

同步检查首页、场景索引、待办、ClickHouse 分册和已有页面 PV/UV 例程。页面计数并不证明访问能归属到箱子；用空产品键加零值拼表后，箱子筛选会误把缺失当作零。依据 [ClickHouse JOIN](https://clickhouse.com/docs/sql-reference/statements/select/join)、[UNION](https://clickhouse.com/docs/sql-reference/statements/select/union)及 [22.8.5.29 发行版](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)，增加[箱子访问和实付场景](scenarios/box-visit-sales-scope.md)：键或渠道不明时拆开两张图，有可靠映射及覆盖才并列。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、ClickHouse Server 22.8.5.29 回环 HTTP。运行 `sh labs/clickhouse-box-visit-sales/verify.sh`，混合粒度的 SQL 筛 B 得访问 0/实付 20 元；新查询为访问未知/20 元。第 1 天 A=2 次/0 元、C=0 次/7 元，页面通用计数 5、缺键或无法映射 2，不硬归属。A 第 1 天创单第 2 天支付的 9 元归第 2 天；选两天时 A 未完全覆盖，PV 保留 NULL，C 两天完整、PV 为 0。另一渠道两次访问与两笔 99 元直接拼明细误报 4 行与 198 元，分别聚合后回到 2/99。覆盖其他渠道、未付、北京时间端点、精确重投和未知箱子；原页面 PV/UV Server 检查仍为 8 PV/3 登录 UV。本例仅合成资料且独立假设实付账本完整；未联实际采集、产品映射、BI、生产指标或用户级转化。

**Skill 与清理**　17 场景/55 条标注案例、格式检查和人工检索通过；首页登录统计仍走独立场景，不把静态检查当客户端调用。脚本和 Git 检查通过，两轮服务器均停止，清除本轮校验发行包、解包二进制及运行目录；无 Docker 镜像、无 JAR 或共享缓存改动。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d618217f597e8dca3fbd623dc27b07402bca29d8)。

## 2026-12-10 09:00 · 循环任务领奖重试固定在原轮次

同步复核首页、场景、已有相关教程、待办、近期提交与 Skill。既有结算避免同一操作多写，不覆盖累计够领多轮却只想点一次的窗口。依据 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与 [MySQL 提交/回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)，新增[循环任务领奖](scenarios/repeatable-reward-claim.md)及 [MySQL 例程](../labs/mysql-repeatable-reward-claim/README.md)，首页、场景索引和组件分册均可找到。示例约定一点击领同轮全部奖励，不假定一键领取所有轮。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL Community 8.0.46/InnoDB 回环 TLS。运行 `sh labs/mysql-repeatable-reward-claim/verify.sh`（默认依赖准备和解包依赖路径均通过）。旧做法持行锁且每轮每项奖励唯一，第 1 轮提交后丢弃答复，原点击重发仍推进到 110/30、真库留下两轮四条明细。新做法固定请求键和目标轮次，一个事务写明细、进度、回执；同键同轮返回原 110/20，同键改轮或新键点旧轮均不写。第 2 轮插第一项后注入异常，进度、明细和回执都未变；主动用新键领第 2 轮到 110/30，旧键仍回原 110/20，不回拨最新进度。第三连接用 `performance_schema.data_lock_waits` 看到实际等待，两键抢同一轮一成一拒；9/10 不发。答复丢弃是应用夹具，不是 HTTP 断连；不验证 Java 框架、外部发奖、规则热改、迁移或负载。

**Skill 与清理**　18 场景/56 标注案例及 Skill 格式通过，人工用“领奖回包没到、重试误领下一轮”找到场景、事务顺序和测试证据，不等同真实客户端调用。脚本与 Git 检查通过。两次测试实例及运行目录已退出并清理，删除本轮专用发行包、解包依赖及驱动目录；无 Docker、无新增 JAR 或共享缓存变更。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4e6d032e4e5595831eaec59ea82b3de2988b440a)。

## 2026-12-10 10:00 · 历史付款补录后重算首付日期

同步检查首页、场景索引、待办、Skill、近期提交和已有 DuckDB 口径。旧例解决截断历史，不覆盖 MySQL 项目的补录后多日期订正。按 [MySQL 窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html)、[UNION](https://dev.mysql.com/doc/refman/8.0/en/union.html)新增[首次付费统计与补录](scenarios/first-payment-cohort.md)，保留 DuckDB 作为独立离线选择。全站、品类、注册日付费分别统计。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL Community 8.0.46 InnoDB/TLS。运行 `sh labs/mysql-first-payment-backfill/verify.sh`：合成旧数据在 12 月 1 日全站首付 3，错误地先截取历史得到 4。补进一笔北京时间 11 月 30 日最后一微秒支付的商城交易，11 月 30 日全站首付 1→2、12 月 1 日 3→2、12 月 2 日商城首付 1→0；抽赏首付和注册日指标保持各自口径。保留旧的排他接收截止能重现旧报表；只重建 12 月 2 日起仍有两个历史日错误；完整重建两遍都与真库查询匹配，含零覆盖。额外覆盖同会员多笔、不同来源交易 ID 相同、时间边界及未付、零金额、无会员键排除。旧 `sh labs/duckdb-first-payment-scopes/verify.sh` 在 DuckDB 1.4.4 回归通过，仅为原口径。未联看板、实际支付、真实退款、跨库或并发发布/恢复，未实测自动确定补算范围与负载。

**Skill 与清理**　19 场景/57 问法及格式通过；人工从“补进十一月底支付、只刷新今天”定位 MySQL 查询和重算证据，DuckDB 另列，不等同客户端调用。移除当轮实例、发行包、DuckDB 临时安装及对应运行目录；无 Docker、无新 JAR、共享缓存未动。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/85cd0aa3fc318ec89d6e8c286f12cec2e020d013)。

## 2026-12-10 11:00 · 下架事件漏发时，旧库存热键到期回主库

同步检查首页、场景、待办、Skill、组件分册、相关维护记录及近期提交。已有实测保护已见到的新版；旧策略让热键完成后 `PERSIST`，没有收到下架时可能一直显示可售。在[库存展示场景](scenarios/stock-display-out-of-order.md)完善[过期回源方案](../labs/mysql-redis-stock-view/README.md#missed-delist)：MySQL 依然权威；新的缓存键空间里仅成功回源可设有效期，读命中和事件写入不延长，回填标识一次使用。依据 [Redis EXPIRE](https://redis.io/docs/latest/commands/expire/) 的哈希写入行为、[PEXPIRE](https://redis.io/docs/latest/commands/pexpire/)和[PEXPIRETIME](https://redis.io/docs/latest/commands/pexpiretime/)。需要立即生效时仍主库直读，不以缓存判断交易。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46 TLS、Redis 7.4.12、PyMySQL 1.1.2、redis-py 5.2.1。先对源码发布包校验并编译 Redis，再以 `LAB_REDIS_SERVER` 指向该二进制运行 `sh labs/mysql-redis-stock-view/verify.sh`。MySQL 写下架和待发记录，但测试不发送该条；仿旧持久键仍可售 3 件，新键在命中、真正更新为较新库存和消息重投后绝对截止不变。Redis 真正过期后，迟到库存返回 COLD、未写冷键，回主库确认下架，之后迟到事件仍被拒。测试配置 3000ms；验证无效 TTL 不写、回填标识不复用，原乱序、超 2^53 版本、回填竞争及回滚回归通过。没有真实 Broker、严格延迟上界、主库故障、部署迁移、真实内存淘汰或负载验证。

**Skill 与清理**　19 场景/58 问法、格式、脚本和 Git 检查通过；人工用“漏掉下架、旧热键不续期”找到场景及实测段，不等同客户端调用。Redis/MySQL 均停止，清除源码包、编译产物、解包驱动和临时运行目录；无 Docker 镜像、新 JAR 或共享缓存修改。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/507adfa1507e08a6609eb3ee1e20fa0f7dbb2431)。

## 2026-12-10 12:00 · 销售日报按北京零点归日，验证索引范围

同步检查首页、场景索引、待办、Skill、近期提交、MySQL 首页统计与 ClickHouse 支付汇总、MySQL 首付历史教程。销售日报日期归属和可索引时间范围是两项独立问题，不能靠改变一个 GROUP BY 表达式同时宣称修好。按 [MySQL 日期函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)、[范围优化](https://dev.mysql.com/doc/refman/8.0/en/range-optimization.html)、[索引条件下推](https://dev.mysql.com/doc/refman/8.0/en/index-condition-pushdown-optimization.html)新增[销售日报场景](scenarios/daily-sales-day-boundary.md)及[原始 epoch SQL](../labs/mysql-daily-sales-range/daily.sql)，首付历史仍走独立方案。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、MySQL Community 8.0.46 InnoDB/TLS、PyMySQL 1.1.2。运行 `sh labs/mysql-daily-sales-range/verify.sh`：合成 7 元、11 元、13 元跨 11 月 30 日晚及 12 月 1 日 00:00/08:00。即便会话为 +08:00，按 UTC 秒取模也把两天算成 18/13 元；按业务日得到 7/24 元，且 +08、UTC、-05 三会话一致，完整空日补零、末端零点排除。36,000 条合成填充记录加边界行，两种正确的 WHERE 均合计 31 元，默认原始列范围使用索引状态+时间，包日期函数只用状态作为索引界限；默认 ICP 会先筛，初次测试发现两个迭代器都只输出 3 行，不能作为扫描量。仅测试会话里的两种查询关 ICP 后，真实迭代器给过滤层的输入分别 3 与 18005。没有从诊断推导生产耗时或建议关 ICP；未验证现网、Quick BI、索引迁移、退款、宽时间窗及历史多时区。

**Skill 与清理**　20 场景/59 问法、格式、脚本和 Git 检查通过；人工按“凌晨付款串日、时间戳取模”定位日界与执行计划，不等同实际客户端调用。诊断前后两次实例及独立发行包、驱动和运行目录均清；无 Docker、无新增 JAR、共享缓存不动。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/41e7361f5f1f307e761fcbce1914b1db0a5e5703)。

## 2026-12-10 13:00 · 注册留存区分真实 0% 和待统计

同步复核首页、场景索引、待办、Skill、近期提交、访问 PV/UV、首付和 pandas LTV。它们不能替代“注册后第 N 天是否恰好回来”的观察完成判断。依据 [MySQL COUNT DISTINCT](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)和[一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)，新增[注册留存场景](scenarios/signup-cohort-retention.md)与[单库查询](../labs/mysql-cohort-retention/retention.sql)：逐日完成标记、精确日期去重、只用已观察分母；有缺日时不用最大成功日当水位。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、MySQL Community 8.0.46 InnoDB/TLS、PyMySQL 1.1.2。运行 `sh labs/mysql-cohort-retention/verify.sh`。11 月注册的 D30 可查到 12 月访问，重复访问只算一次，前一天来过不算当天。真库负对照把前四队列当全完成，得到 50%、0%、0%、33.33%，汇总 2/7；加门禁后仅前两个为 50%、0%，过去缺批次、今日部分数据、未来日均为 NULL，汇总 1/3（33.33%）。独立连接在回补事务未提交、回滚后均见 (0 条事件, 0 完成标记)，提交后为 (2,1)，缺批次队列为 100%，总计 2/4。覆盖 D1 命中且 D2 不纳入、D3 全未观察、没有注册不造行。首跑 SQL 脚本分隔遇到注释分号，改正后真库入口重跑通过。未接真实 BI、采集链路、生产数据或加载版本更正，不宣称生产性能。

**Skill 与清理**　21 场景/60 问法、格式、脚本和 Git 检查通过；人工从“D30 一片 0% 但批次没到”走到正解与证据，未调用实际客户端。两次临时实例均退出，移除本轮发行包、驱动与运行目录；无 Docker、无新增 JAR，未改共享缓存。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/25e6e975dbe0e9ac936b08034c4b1c7e95d409fa)。

## 2026-12-10 14:00 · 实付和退款按发生日，回调时间不代替

同步检查首页、场景索引、待办、Skill、近期提交、日界和支付回执教程。已有秒级范围例程证明怎样切日，未验证交易在下单、扣款、回调、退款分属不同日期时怎样取源时间。在[销售日报场景](scenarios/daily-sales-day-boundary.md)完善[毫秒资金活动例程](../labs/mysql-daily-sales-range/README.md#movement-clock)，保留订单量、毛收款、退款、回调日志的不同口径。依据 [MySQL 日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)与[整数类型](https://dev.mysql.com/doc/refman/8.0/en/integer-types.html)。不替代财务结算入账、退款冲回或实际支付处理。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、MySQL Community 8.0.46 InnoDB/TLS、PyMySQL 1.1.2。运行 `sh labs/mysql-daily-sales-range/verify.sh --movement`：合成订单 11 月 30 日 23:59:57 创建，12 月 1 日 00:00:00.001 收款 7 元，12 月 2 日看到确认通知。实付只归 12 月 1 日且一次；重复观察不追加，改变同流水生效时点被判冲突。12 月 3 日/4 日各退 3/2 元，不改原毛额、首笔退款重试不多计。已成功但缺生效时点的 5 元到独立待对账，未付款和待确认退款不纳入；两时区相同。另用真库验证毫秒半开区间含起点与末毫秒、排除下一日零点，误用秒边界漏行。无参日界及执行计划回归通过。未使用真实支付退款、真实 BI、跨库、并发摄取、现网字段或结算账。

**Skill 与清理**　21 场景/61 问法、格式、脚本及 Git 检查通过，人工用“晚下单、早扣款、晚回调、退款归哪天”定位方案及实测，没有调用实际客户端。两轮实例及临时发行包、解包驱动、运行目录已清；无 Docker、无新 JAR 或共享缓存修改。核对后非强推 main：[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83acf7cacf107ead8f4a476173199b1de3bd9d42)。

## 2026-12-10 15:00（北京时间）· 发货单列表先分页再展开运单

检查 main 首页、场景索引、待办、MySQL 组件入口、相近的发货导入/事件和近期提交。它们不解决列表的一对多行数膨胀；本轮新增[发货单方案](scenarios/shipment-header-pagination.md)与[实测例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fcb70e5af08ca0e305b486115601333219b8d590)。比较同条 SQL、批查明细以及包裹粒度导出，明确后两种不是本例实测。

在 OpenAI 托管 Linux x86_64 / CPython 3.12.16，用 MySQL Community 8.0.46 / InnoDB 与 PyMySQL 1.1.2 经回环 TCP/TLS 执行 `sh labs/mysql-shipment-header-page/verify.sh`。复用本轮下载包与脚本独立下载两次通过；首次与下载并行预试因驱动未就绪未启动实例，待安装完成后复跑。错误对照把 103 的 A/B 与 C 拆到两页；连接 SUM 得 3600 分，SUM(DISTINCT 费用) 又错得 1200 分。先选发货单时首页 103/A、B、C 与 102/D，次页 101 空明细，总计 3 张、2000 分；按 B 仍带齐三条运单，计 1 张、800 分；越界保留总计，完全无匹配才为 0/0。未测真实 Mapper、插件、权限、并发翻页、生产性能、奖品估值或外部承运商。

Skill 按“一单多运单 / 发货单运费重复 / 按运单筛单保留明细”从索引找到方案及直接 SQL 和运行证据；目录 22 个场景与 62 个问法、Skill 格式、Shell 语法、Git 差异检查通过；未调用实际客户端生成回答。发布前停止本轮临时数据库并移除两次运行的临时目录和下载文件，JAR 基线不变；无 Docker、容器或镜像，不动共享缓存。

## 2026-12-10 16:00（北京时间）· 奖品价值筛单：历史价、当前价与缺价

盘点主分支首页、发货页、MySQL 入口、待办与近期提交。已有发货单分页只验证运单和费用，没定义奖品价值筛选。本轮沿用该[场景页](scenarios/shipment-header-pagination.md#按奖品价值范围筛单)的发货单粒度，区分可追溯的历史单价与随目录变化的当前估值，按实际件数算值，未知单价单独列待核对，先筛后分页并复用统计口径。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c2cdda51a6a3fe8be67fe4b9f754be09fff3803b)。

在 OpenAI 托管 Linux x86_64 / CPython 3.12.16 上用隔离的 MySQL Community 8.0.46/InnoDB、PyMySQL 1.1.2、回环 TCP/TLS 执行 `sh labs/mysql-shipment-header-page/verify.sh --value` 及原命令。新模式 12 组结果断言另有旧查询对照：单价只加一次误得 2000 分；同一单历史 3750、当前 6000。3000–5000 分闭区间历史命中 3 张、当前命中 2 张；边界命中，5001 分排除；错误先分页时得到两个不在区间的单。两件缺价时 6 件仍全数保留，价值 NULL；已知零价单可按 0–0 检索。仅补当前目录并改价后当前口径两单 4998 分，历史 3750 分与待核对均不变。原运单补齐、计数和运费对照回归通过。未验生产 Mapper、有效行口径、历史回填、大表性能或跨页面一致性。

人工从“奖品价值范围/发货历史单价/缺价不是零”命中方案及 SQL；目录 22 个场景 / 63 个问法、Skill 格式、脚本语法、Git 差异检查通过；未调用真实客户端。两次独立下载的临时安装包、解包、回环实例与运行目录已清；无 Docker、无镜像和新 JAR，不动共享缓存。

## 2026-12-10 17:00（北京时间）· 同用户每日限购与跨天取消

同步 main，盘点首页、下单场景、组件目录、待办与近期提交。已有库存条件扣减和重试只能守库存/请求身份，不能防两个新键抢同一买家额度；故增加单 SKU、每人每日限购这个可实测步骤，复用下单场景，比较 InnoDB 同库与独立 Redis 预筛的适用边界。[方案](scenarios/checkout-stock-reservation.md#每人每天限购跨天取消不动当天额度) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/69ac357562f7e5ba3a58cbcfd7c6e698c9c105ba)。

OpenAI 托管 Linux x86_64 / CPython 3.12.16，经回环 TCP/TLS，在 MySQL Community 8.0.46/InnoDB 和 PyMySQL 1.1.2 上两次运行 `sh labs/mysql-daily-purchase-limit/verify.sh`，含独立下载。合成每人每 SKU 每日 1 件：独立连接证实第二单在 `daily_use` 锁上等待，A 成功 B 拒绝，库存仍有 2 且没有 B 半单；23:59:59.999 到 00:00:00 跨日，重试 A 仍返回昨天原单，新键 C 占今天；取消 A 两次只归还昨天一次，两个日期用量 0 / 1，D 仍限购；E 因缺货回滚订单和额度，不同买家用同键 C 可独立成功。没有连接生产、API、支付或 Redis，未验多 SKU、规则改版、真实取消资格、吞吐和接入框架。

按“每日限购并发 / 跨天取消还原日 / 重试键不代替额度”手动核对场景、DDL 和证据。Skill 格式、22 场景 / 64 问法、Shell 及 Git 检查通过；没有实际客户端生成结果。两次临时实例、下载包、解包、驱动及运行目录已清；JAR 基线不变，无 Docker、无镜像，未清共享缓存。

## 2026-12-10 18:00（北京时间）· 沉默 30 天后的回访付费

检查首页、MySQL 分册、场景索引、留存/首付教程、待办和近期改动。注册留存以注册日为锚，首付以支付历史为锚，都不能回答回流。新增[回流付费场景](scenarios/dormant-user-return-payment.md)，比较同库窗口与待验证的增量事实，提供[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cd16fc6672fae3c5f867e0e1337e9e44a14aa8a5)。

OpenAI 托管 Linux x86_64 / CPython 3.12.16、MySQL Community 8.0.46/InnoDB、PyMySQL 1.1.2，隔离回环 TCP/TLS。运行 `sh labs/mysql-dormant-return/verify.sh`，复用本轮校验过的发行包及独立下载各通过一次；一次独立下载遇连接超时，随后复试通过。数据使用已归北京时间的合成访问/正额收款。11 月 1 日至 12 月 2 日间隔内有 30 个完整无访日，11 月 2 日至 12 月 2 日只有 29 个。回访后 1ms 实付计入，提前 1ms、同一毫秒、无可证上次访问者均不计；多条访问及收款仍只计一人。缺一天访问标记或未关账时不公布最终人数，补齐后得到 1；无候选用完成标记区分真零与待统计。报表起始日先于窗口过滤的对照抹掉全部历史。未验实际埋点、Quick BI、时区转换、退款、多源或数据规模。

人工按“沉默30天回流付费 / 回访后成功收款 / 断档不是沉默”找到正确场景和 SQL；23 个场景 / 65 个问法、Skill 格式、Shell、Git 检查通过；未实际调用客户端生成答案。下载、解包、临时实例和运行目录已清，JAR 基线不变；无 Docker、容器或镜像，不动共享缓存。

## 2026-12-10 20:00（北京时间）· 发货导出为空：排除名单与未知渠道

同步 main，查首页、场景、MySQL 分册、待办与近期提交。发货分页、估值和 Excel 导入不能解释数据库查询成功却返回零行。本轮新增[发货导出筛选](scenarios/shipment-export-filter.md)，借用既有发货实验的 MySQL 入口，提供[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7e04792bc6bde614dc3895ee5524704119efdb0d)。对照 MySQL 比较文档、外连接规则及 8.0.46 官方源码；MyBatis BoundSql 只用于说明另一类症状如何区分。

OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2；真实回环 TCP/TLS。运行 `sh labs/mysql-shipment-header-page/verify.sh --export-scope`，复用包和脚本独立下载均通过；首次独立下载遇连接超时，随后复试。基础 6 张，同租户名单带 NULL 时旧写法 0 张，NOT EXISTS 且排除未知会员后 4 张，严格渠道只出 101；经准许纳入未知渠道时出 101/103/106，仍排除主播、未知会员和禁止渠道。另验重复排除项、不同租户与类型、两侧剔除 NULL 的替代与移除内层 NULL 后的对照；原分页与估值模式回归通过。未复现生产报错、MyBatis 绑定及 Excel 导出，不做线上诊断。

按“发货导出为空 / 非主播筛选 / 排除名单NULL”手工查到方案、SQL 和运行证据；24 场景 / 66 问法、Skill 格式、Shell 和 Git 检查通过，无真实客户端生成。装包、参考源码、隔离库及运行目录已清；JAR 基线一致，无 Docker、镜像或共享缓存修改。

## 2026-12-10 21:00（北京时间）· 注册后迟到首访与老访客回流分开

同步 main，检查首页、MySQL 分册、留存/回流/首付、待办和近期提交。已有回流要求以前实际访问过，不适用于注册后一段时间从没来过的人。复用[回流场景](scenarios/dormant-user-return-payment.md#注册后很久才首次访问并付费)，新增延迟首访 SQL，明确注册日本身是否上报访问、滚动 30 个完整日与自然月的区别以及历史覆盖。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f80b987585e3f0d35f6f44a374f62588c7fd3b6f)。

真实 MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、CPython 3.12.16、OpenAI 托管 Linux x86_64 回环 TCP/TLS。新命令 `sh labs/mysql-dormant-return/verify.sh --first-visit` 单独运行，原命令回归通过。11 月 1 日注册的 1/2 号 12 月 2 日都访问后付款，迟到首访只计 1 号，回流只计 2 号；11 月 2 日注册仅有 29 个完整日期；提前 1ms 付款、无注册史、未关账各自不计或待统计。4 号注册后的旧缺口不在最近 30 天也必须待核；关闭缺口后暂归首访，后来真实补入访问时重新查询将其转入回流，不重复入两组。未验证生产埋点、实际支付、Quick BI、日历月、历史发布或规模。

按“注册后首次访问并付费 / 延迟首访 / 注册日覆盖缺口”人工确认方案及两条 SQL；24 场景 / 67 问法、Skill、Git 和 Shell 检查通过；未调用真实客户端。隔离实例、依赖临时目录与源码参考已清，JAR 基线不变；无 Docker 或镜像，不动共享缓存。

## 2026-12-10 22:00（北京时间）· 当天没新报价时的日末卡价

同步 main、查看首页、ClickHouse 分册、Skill、场景待办和近期提交。已有四位精度、区间前值和发货时点关联，未解释卡价估值在无新报价时如何沿用，以及历史补录从哪版可见。依据 ClickHouse argMax 文档、22.8 发行及实现，新增[卡价日末估值](scenarios/card-price-as-of-day.md)，区分事件日界、接收截止和真实零价。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/22f93bb6a996244a5e256bd15a7b8e92c5743c58)。

OpenAI 托管 Debian Linux x86_64 / CPython 3.12.16 / ClickHouse 22.8.5.29 单节点回环 HTTP / MergeTree。`sh labs/clickhouse-card-closing-price/verify.sh` 使用预取归档和独立下载各通过一次。12 月 9 日卡 1 沿用 12.3499，非昨日最高 19；同毫秒取较大源序号而非最后收到的旧序号。卡 2 的 23:59:59.999 报价是真零，卡 3 和直到次日才有报价的卡 4 当日为空；零点 99 只归次日。后来补入的 11.5000 在接收端点恰好等于截止时排除，截止推进 1ms 才纳入修订版，不回写次日 99。未验证生产数据、Quick BI、源冲突治理、多日快照及规模。

按“当天没有新报价 / 日末卡价 / 晚到历史报价”人工查到新场景、查询与断言，并与入库精度、区间前值区分；25 场景 / 68 问法、Skill 格式、Shell、Git 检查通过，未调用真实客户端。隔离进程、发行包、临时配置和运行目录已清，JAR 基线不变。无 Docker、容器或镜像，不动共享缓存。

## 2026-12-10 23:00（北京时间）· 改购物车数量后怎么处理旧报价

同步首页、Skill、下单和优惠券现有证据、待办及近期 main。现有下单验了同键冲突、锁重试和提交断线，优惠券另验改价；本轮补“未受理的旧页面”和“已受理后的网络重试”在数量变化时的差别。结合官方 InnoDB 锁定读、UPDATE 手册和 8.0.46 源码，复用[下单结算场景](scenarios/checkout-stock-reservation.md#购物车改数量旧结算报价不要悄悄变更)，以同根行锁与购物车版本作隔离验收。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4f6f97398c3ce7343f8a3dca029542f959575654)。

托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / 真 MySQL 8.0.46 InnoDB 回环 TCP/TLS。`sh labs/mysql-cart-quote-revision/verify.sh` 用预取 MySQL 包与独立下载各通过一次；从 performance_schema 看到两种顺序真实争同一购物车行。编辑先提交，1 件 ¥10 的旧报价不落单不扣货（仍 10 件），重新确认才扣 3 件 ¥30；下单先提交则保留原 1 件 ¥10，改成 3 件后同键仍得原单。换报价复用键被拒，换键复用当期已用报价被拒，不能接受跨买家的报价；最终 2 单 ¥40、剩 6 件。仅合成单 SKU，不含改商品价、多行、促销支付、真实页面或断线事故。

按“另一个窗口改购物车数量 / 旧结算报价 / 已受理同键回原单”人工命中场景、源码和证据；25 场景 / 69 问法、Skill 格式、Shell 和 Git 检查通过，未调用实际客户端。真实隔离实例、下载、测试源临时文件和配置已清；JAR 基线不变，无 Docker、镜像或缓存更动。

## 2026-12-11 00:00（北京时间）· 退款中断，接管只查原号

同步首页、Skill、MySQL 分册、部分退款与待办、近期 main。既有台账知道未知要占额，但没有验证已领取的发送任务如何恢复；参考 MySQL 锁定读、时间函数和 8.0.46 源码，补[同库任务恢复](scenarios/partial-refund-budget.md#退款任务跑一半接管先查原退款单)。领取时先提交“可能已发送”，后续只用原号查，终态入账和完成任务同事务。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dcf520dfe594acca7d291b7b976c53728fcc7f1c)。

托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / 真 MySQL 8.0.46 回环 TCP/TLS。用预取包与独立下载分别运行 `sh labs/mysql-partial-refund-budget/verify.sh --dispatch-recovery`，原默认预算例程也通过。回滚占额与任务均无；已领无记录结果，实测到期换代，只查相同退款号 p1-A，旧代数回写拒绝，金额不匹配和查单不明不能释放 6000 分，4000 分仍超一分。证据匹配后只入账 6000 一次，新申请可占 3999；独立的明确拒绝只释放一次。这个轮次验证 MySQL 台账和租约，未启动外部 Worker、HTTP、真实渠道和调度器，未验证到账、杀进程或获准安全重发。

以“退款任务中断 / 过期接管查原号 / 旧退款回执拒写”手工核对 Skill 入口和证据；25 场景 / 70 问法、Skill 格式、Shell 和 Git 检查通过，没有实际客户端调用。临时实例、发行包、源码参考和运行目录已清；JAR 不变，无 Docker、镜像或共享缓存操作。

## 2026-12-11 01:00（北京时间）· 退款已被接收但回包断开，查单先不可见

同步 main，核对首页、Skill、MySQL 分册、退款待办以及上一轮证据。上一轮只验证领取和台账，本轮在同一状态机上实跑 [MySQL＋回环 HTTP](scenarios/partial-refund-budget.md#退款任务跑一半接管先查原退款单)，验证请求已被合成端记录但首个结果丢失。参考 CPython 3.12 HTTP 文档、3.12.16 HTTP 客户端源码及 MySQL 锁定读。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/861e44bc24c6ac8b1f95e8d2f0ded4a2771703ee)。

托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / 真实 MySQL 8.0.46 InnoDB 回环 TLS；Python 回环 HTTP 合成渠道。两次成功运行 `sh labs/mysql-partial-refund-budget/verify.sh --dispatch-http`（预取及独立下载），上一轮 `--dispatch-recovery` 回归通过。服务已接收 6000 分，客户端收到 RemoteDisconnected；只一次 POST 和三次同号 p1-A GET，依次返回 404、HTTP 200 金额 5999、匹配 6000。前两种不解除 6000 分占用，4000 分仍被拒；旧代回写拒绝，匹配后记录一次成功并允许新申请使用 3999 分。没有请求真实网关或证实到账、验签、真实渠道 404 语义、幂等合同、进程强停或扫描退避。

按“退款 HTTP 回包丢失、查单 404 不释放”手工定位场景、真实传输实验和断言；25 场景 / 71 问法、Skill 格式、Shell 和 Git 均通过，无实际客户端调用。两次回环实例及下载、临时仓库参考文件已清，JAR 基线一致，无 Docker、容器、镜像或共享缓存改变。

## 2026-12-11 03:00（北京时间）· 发货列表拆查，总数和明细同一个快照

同步首页、Skill、MySQL 分册、场景及最近 main。原发货分页例程验证了单 SQL 先分页再展开，拆查只有建议未给证据。本轮依照 MySQL 非锁定读、START TRANSACTION 文档与 8.0.46 的 read-view 源码，在[原发货分页场景](scenarios/shipment-header-pagination.md#一次响应的总数单据和明细为什么对不上)比较两种隔离级别和单 SQL 替代。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b019358afc482545b8cc666499096c84908483cb)。

真实 MySQL 8.0.46/InnoDB 回环 TLS，托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2。预取和独立下载两次 `sh labs/mysql-shipment-header-page/verify.sh --snapshot` 通过，原分页回归通过。写连接在 count 后新增 103，分页后改 102 运费和运单。自动提交和同连接 READ COMMITTED 都读出总数 2、实际 3 张、旧费用与新运单 B-new；同连接 REPEATABLE READ 只读快照在同一请求保持两张、¥12、运单 B。事务结束后的单 SQL 看见三张、¥19、B-new。未测实际 Mapper、分页插件、权限、跨页、高并发或生产数据。

按“总数和列表不一致 / 发货批查快照 / READ COMMITTED 拆查”人工确认场景、运行命令和证据，25 场景 / 72 问法、Skill 格式、Shell 与 Git 通过，未调用真实客户端。临时实例、下载与源码参考已清，JAR 基线不变，无 Docker、容器、镜像或共享缓存调整。

## 2026-12-11 04:00（北京时间）· 首日消费总额与按注册人数的累计 LTV

同步首页、Skill、MySQL 分册和访问留存/首付方案；旧 pandas 小样有指标对账，未提供使用双支付来源完成标记的 MySQL 查询。查 MySQL 8.0 日期、聚合文档及 8.0.46 聚合实现后新增[新客首日消费与累计 LTV](scenarios/signup-payment-ltv.md)，区分绝对金额、人均、累计和覆盖分母。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/037205bb226346c91496c8aa2c2265396c1447f1)。

真实 MySQL 8.0.46(InnoDB) 回环 TCP/TLS、托管 Linux x86_64、CPython 3.12.16/PyMySQL 1.1.2；预取和独立下载都通过 `sh labs/mysql-cohort-payment-ltv/verify.sh`。7 个注册用户、1 人支付，首日 9 分与 LTV0 1.29 分/人分开，次日累计 207 分、LTV1 29.57 分/人。同额两笔保留，注册前 1ms 不计，北京午夜切换。第三日一来源待补（第四日已完成不覆盖历史断档）时汇总仅 207/7；补齐后无消费真为 0，汇总随覆盖变成 227/9=25.22 分/人。未测实际交易、退款、同笔跨来源归并、归因、真实数据管道、Quick BI 和规模。

人工核对“首日消费总额 / 人均 LTV / 注册人数分母”及与留存、首付的区分；26 场景 / 73 问法、Skill 格式、Shell、Git 均通过，未验证实际客户端。清理数据库进程、下载、临时配置和源码参考，JAR 基线一致；无 Docker、镜像及共享缓存修改。

## 2026-12-11 05:00（北京时间）· 坏单跨轮退避，人工修复后继续关

同步首页、Skill、既有关单方案、有界扫描及近期 main。原实现可推进游标但没有跨轮退避状态，小批第一条可能持续重复。依据 MySQL 锁定读、SAVEPOINT 文档与 8.0.46 保存点源码，为[超时关单场景](scenarios/order-unpaid-timeout.md#一张坏单反复失败按批扫描总卡在开头)补同库异常记录、次数上限和修复资格，不改变订单自动终态。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/200d85b10f6391ce9b57ee081a4f0f876d39bf7a)。

真实 MySQL 8.0.46 InnoDB 回环 TLS / 托管 x86_64 Linux / CPython 3.12.16 / PyMySQL 1.1.2。`sh labs/mysql-order-timeout/verify.sh --backoff` 预取和独立下载两次通过，原默认关单以及 `--bounded-scan` 回归通过。页大小 1，坏单 1 缺预留先做 30 秒退避，后续 2、3 正常关闭；受控时点 1000/1030/1090 第三次转人工，5000 仍不重跑且未归还，补齐有依据的预留后只还一次。另验旧候选复查退避、首条库存写入后未知异常完全回滚且不登记为预留不一致。仅为受控时钟、隔离 MySQL 与合成数据；未接真实支付、告警、多节点、生产修复、消息入口。

人工按“坏单退避 / 关单待人工 / 修复后重入”命中关单场景、证据和运行入口；26 场景 / 74 问法，Skill 格式、Shell、Git 检查均通过，没有实际客户端调用。数据库实例、发行包和参考源码已清，JAR 基线一致，无 Docker、镜像或共享缓存改变。

## 2026-12-11 06:00（北京时间）· 多仓库存的版本不能跨仓比较

同步首页、索引、Skill、Redis 分册、旧库存乱序与近期 main。已有单 SKU 下架与乱序证据，但多个独立仓各有版本时不能套用全 SKU 最大版本。对照 Redis Lua 官方说明和 7.4.12 Hash 源码，补[按仓版本合计库存](scenarios/stock-display-out-of-order.md#多仓库存为什么不能用一个最大版本挡旧消息)：数据库完整仓快照，Redis 热键在同一脚本中按仓比较并更新总数，缺失直接回主库，不让迟到事件恢复不全的键。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c9e90beed19a9057eac31dc8b44fda5a019c44fd)。

真实 MySQL 8.0.46/InnoDB TLS 与 Redis 7.4.12 回环，托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / redis-py 5.2.1。预取及独立下载编译运行 `sh labs/mysql-redis-stock-view/verify.sh --warehouse-vector` 通过；原单 SKU 基线回归通过。东仓新版先到总数 5，西仓版本 3 再到总数 8（MySQL 2+6）；拒仓内旧版、重放、同版异值和残缺 hash 更新，原 TTL 不续。西仓真零后总 2，删键后旧消息不建，主库仍为 2。不含 Broker、并发全量回填、调拨原子可见、实际路由或真实结算。

按“多仓库存合计 / 按仓比较版本 / 仓级库存乱序”手工确认场景、Lua、运行记录；26 场景 / 75 问法、Skill 格式、Shell 和 Git 通过，未调用客户端。下载、编译临时目录、两服务实例及参考资料已清，JAR 基线一致，无 Docker、镜像或共享缓存操作。

## 2026-12-11 07:00（北京时间）· 多仓回填拒绝一个仓仍过时的总量

同步首页、Skill、库存分册、场景及上轮提交。沿用已实测的热键按仓合并，补 Redis 冷键回填与在途仓事件交错。参考 Redis Lua/过期官方资料、7.4.12 过期实现与 InnoDB 一致性读；[库存场景](scenarios/stock-display-out-of-order.md#多仓库存为什么不能用一个最大版本挡旧消息)区分生命周期标识与每仓版本下限。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ed3a05781f647faee03f47f3586c594c8862de6)。

托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / redis-py 5.2.1，真实 MySQL 8.0.46 InnoDB TLS 与 Redis 7.4.12 回环，预取和独立构建运行 `sh labs/mysql-redis-stock-view/verify.sh --warehouse-refill` 均通过，热键模式回归通过。东仓已新但西仓仍旧的主库快照（合计 5）被拒，重读东 2、西 6 才发布 8；重置加载键后旧标识不能写入，旧快照仍需重读，西归零后发布 2。缺仓无总数，同版冲突拒绝，两仓各自的下限不会被旧消息降低，回填期间事件不延期。未验证真实 Broker、事件漏发、跨仓调拨原子可见、负载/故障切换或生产交易。

人工按“多仓冷键回填 / 西仓版本仍落后 / 旧加载标识拒绝”查到 MySQL＋Redis 代码和脚本；26 场景 / 76 问法、Skill 格式、Shell 和 Git 通过，未调用真实客户端。临时发行包、构建产物、已退出实例、源码参考已清，JAR 基线一致，无 Docker、镜像或共享缓存改变。

## 2026-12-11 08:00（北京时间）· 积分撤销返还应核对原扣账

同步首页、Skill、MySQL 分册、现金退款与佣金相关场景、待办和近期 main；这些已有场景不回答积分兑换现价多返或原流水缺失。参照 [MySQL 聚合](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)、[一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)及 [8.0.46 的 COUNT/SUM 实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_sum.cc)，补[积分兑换撤销返还对账](scenarios/wallet-redemption-reversal.md)，按钱包和原扣账识别金额差及多笔。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c28240f2408c3287338aa7808f6955df94c31b67)。

在托管 Debian 13 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 上，独立下载两次执行 `sh labs/mysql-wallet-reversal-audit/verify.sh` 均过，最终版本使用只读事务查询真实 MySQL 8.0.46/InnoDB 回环 TLS。11 笔合成目标逐行校验：实扣 8000 后返 10000 多 2000，返两次各 8000 多 8000；分两笔各 4000 虽总额相等仍标多笔。失败/未入账/无关流水不算；区分少返、无已入账返还、原扣账待核对和观察范围未齐。补原始流水及迟到返还后两条转为匹配。同编号不同钱包不串账。未接真实余额、覆盖数据源或支付；未验证自动写入、并发、合法分批、修复或性能。

按“魔鱼石撤销 / 按现价多返 / 返了两次”人工确认场景、对账 SQL 和运行证据，另核“退款 HTTP 回包丢失”仍归现金原号；27 场景 / 77 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。两次临时数据库与下载由脚本清理，运行目录与参考源码已移除；JAR 仍为零，无 Docker、镜像或共享依赖缓存操作。

## 2026-12-11 09:00（北京时间）· 一份发货 Excel 也可能导入隐藏页

同步 main、首页、Skill、场景索引、待办及 XLSX 表头/单文件导入例程；旧例没有覆盖页范围和文件留存。核对 [JEECG 导入文档](https://help.jeecg.com/autopoi/annotation/import/)、[AutoPOI 构件](https://central.sonatype.com/artifact/org.jeecgframework/autopoi)及 2.0.7 发布源码，沿用[发货 Excel 场景](scenarios/shipment-file-import.md)而不新增近义条目。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9498263b1d6eecca23cac32796b61958234a1e12)。

托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / AutoPOI 2.0.7 / POI 5.5.1 / Connector/J 8.4.0 ＋真实 MySQL 8.0.46/InnoDB 回环 TLS。预取联调及独立下载的 `sh labs/autopoi-shipment-sheet/verify.sh` 通过：隐藏「历史」排首位，默认读取 000099-1 和 000042-1；指定「待发货」只读 000042-1，真实主键冲突回滚后另连库读到 0 行，但读取落盘归档仍见两页及隐藏历史；原调用目标页缺失也归档。先校验目标可见且关自动保存，缺页、隐藏、深度隐藏均拒；失败 0 行/0 归档，成功只登记 000042-1/0 归档。未连接聚米、真实模板、外部发货、HTTP 中间件或备份；没验证 Servlet 临时件、图片、并发和大文件。Maven 插件解析时 Java DNS 失败，正式验证使用锁定版本和散列的发行 JAR，没有将 Maven 下载等同业务失败或通过。

人工按“隐藏页误导入 / 回滚后文件仍保存”命中场景及独立 AutoPOI 证据，保留既有 multipart 数量入口；27 场景 / 78 问法、Skill 格式、Shell、Git 通过，未调用客户端。临时 MySQL、JAR、Class、源码、Maven 临时目录、合成归档已清；仓库 JAR 基线一致，无 Docker 或共享缓存操作。

## 2026-12-11 10:00（北京时间）· 卡片同评级涨跌与最新价分档

同步 main、首页、场景、Skill 和 MySQL 分册；既有卡价精度、日末沿用及目录匹配各有测试，但不回答不同评级的成交怎样配对、按最新价筛时如何保留跨档前价。对照 [MySQL 窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html)、[GROUP BY](https://dev.mysql.com/doc/refman/8.0/en/group-by-handling.html)和 [8.0.46 的行号实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_sum.h)，新增[卡片涨跌排行场景](scenarios/card-grade-return.md)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4d743b2c1d76c1e60445431e306f130eac30abe6)。

托管 Debian Linux x86_64 / Python 3.12.16 / PyMySQL 1.1.2 / 真实 MySQL 8.0.46 InnoDB 回环 TCP/TLS，独立下载两次运行 `sh labs/mysql-card-grade-return/verify.sh` 通过。合成数据中按卡片混算 ¥900→¥500 显示 −44.44%，分评级后 ¥450→¥500、¥900→¥1000 同为 +11.11%；¥500 只在中档、¥1000 只在高档。提前筛成交行会丢掉 ¥499.99 前价，外层按最新价筛则保留。核对同毫秒按稳定成交 ID 决胜、开头计入/结束排除、其他市场币种和非有效成交不混入、评级未知不入榜、缺可比前价涨跌为 NULL。未验现网字段、跨市场估值、MyBatis、ClickHouse、BI、历史发布或性能。

针对“不同评级混算 / 最新价分档 / 跨档前价”手动核对场景和 SQL，另复核与日末估值、定点精度的区分；28 场景 / 79 问法、Skill 格式、Shell 与 Git 检查通过，未调用实际客户端。临时数据库、下载、参考源码及运行工作目录已清，JAR 基线不变，无 Docker、镜像或共享缓存操作。

## 2026-12-11 11:00（北京时间）· 积分撤销只按原扣账返一次

同步 main、首页、Skill、MySQL 分册与原[积分撤销场景](scenarios/wallet-redemption-reversal.md)。08 点只读对账有错额和多笔检测，本轮补不同请求不多返、流水不与余额分开提交的写入边界。基于 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[事务](https://dev.mysql.com/doc/refman/8.0/en/commit.html)与 [8.0.46 记录锁实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/lock/lock0lock.cc)，演示合成单资产、同库、全额一次模式。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c4b8adbc69256bfdf04874b661a012dbcbcc8790)。

托管 Debian Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB 回环 TLS。预取与独立下载运行 `sh labs/mysql-wallet-reversal-write/verify.sh` 通过，并回归只读例程。最终第二连接的旧 RR 快照看不到返还，锁等待表证实它等同一原扣账行；首笔提交后它返回首个请求的 8000 返还，余额 1000→9000，不按修改后的 12000 标价。插入后人工故障与实际余额越界 1690 都整笔回滚；授权重试只返一次，错误钱包和未审批不入账。未测真实 API、异步链路、提交回包丢失、部分撤销、跨库或规模。

人工核对“积分撤销只返一次 / 返还流水和余额回滚”命中写入证据，历史缺账仍走只读、现金未知仍走原退款号；28 场景 / 80 问法、Skill 格式、Shell、Git 检查通过，未调用实际客户端。临时实例、下载、参考源码已清，JAR 基线不变，无 Docker 或共享缓存操作。

## 2026-12-11 12:00（北京时间）· 回调迟到时佣金归属按实付时间

同步 main、首页、Skill、现有邀请排行和[佣金结算场景](scenarios/commission-settlement-replay.md)。旧例已验证已计提金额的结转与取整，但不确定实付时的绑定和费率。对照 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[时间精度](https://dev.mysql.com/doc/refman/8.0/en/fractional-seconds.html)和 [8.0.46 比较实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_cmpfunc.cc)，补按付款稳定身份冻结归属决定。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ec38a8a3903148f73bd3224a0b9ba97f511f8cf0)。

真实 MySQL 8.0.46/InnoDB 回环 TLS，托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2。预取重跑和独立下载 `sh labs/mysql-referral-payment-time/verify.sh` 均过，原佣金结转例程回归通过。合成 ¥199.99 在切换前 1ms 实付即使回调迟到仍归 A，计 ¥1.99；恰在切换点归 B，计 ¥3.99。锁等待表证实两连接争同一付款行，已提交决定只回放；同号变实付时刻拒绝、不同商户同号不碰撞。缺时间/覆盖不齐/重叠均待核对，完整范围无关系不计提。仅验证归属决策，未接真实支付、绑定版本发布、余额、月报、退款、提现或生产。

人工核对“推广关系切换后回调晚到 / 实付时点 / 原付款号”到该例程，区分已计提后的结转与月榜；28 场景 / 81 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。临时实例、下载和参考源码已清，JAR 基线一致，无 Docker 或共享缓存操作。

## 2026-12-11 13:00（北京时间）· 余额加背包价值严格大于 5000

同步 main、首页、Skill、钱包撤销及发货快照相关内容。撤销例程核对是否返错，发货快照例程处理多次读不一致，这轮另验证兑换业务两腿本身分开提交时，单条报表也能见到中间态。参考 [MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[隔离级别](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html)和 [8.0.46 读视图实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/read/read0read.cc)，新增[钱包和背包价值筛选](scenarios/wallet-bag-segment.md)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ce3bae34bf11d72b76da775e0a56e355960c8e64)。

托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2，真实 MySQL 8.0.46 InnoDB 回环 TLS。预取与独立下载两次 `sh labs/mysql-wallet-bag-segment/verify.sh` 通过。封闭数据集按 UNION ALL 保留两侧及同值多件；用户 A 4000＋1000 与 5000＋0 都不入选，用户 B 4001＋1000 与 5001＋0 都入选。两条独立读取混成 6000、4001；原子写时单 SELECT 或同 RR 保持同一版。另做真实分开提交，使同样 6000、4001 成为暂时已提交的状态，单 SELECT 或在此时建立的 RR 都会看见；两腿完成后新读恢复。另验只持一侧、两件同值及排除不可兑换。未验证跨库共同检查点、正式报表、来源状态语义、真实兑换 API、并发负载或业务异步发布。

手查“余额加背包 / 严格大于 5000 / 兑换分开提交”能到报告 SQL 与验证；与积分撤销区分。29 场景 / 82 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。临时 MySQL、下载、参考源码已清，JAR 基线一致，无 Docker、镜像或共享依赖缓存调整。

## 2026-12-11 14:00（北京时间）· 支付宝部分退款同步累计与单笔查询

同步 main、首页、组件目录、Skill、场景待办与最近提交。对比已覆盖的 MySQL 额度/任务接管回环 HTTP、EasySDK App Pay 支付串；前者未验证支付宝字段，后者没有执行退款查单。近期已多轮验证 MySQL，本轮给已有支付宝组件补具体用法。参照 [EasySDK Common 客户端源码](https://github.com/alipay/alipay-easysdk/blob/v2.2.3/java/src/main/java/com/alipay/easysdk/payment/common/Client.java)、[官方退款文档及示例](https://aipay.alipay.com/docs/subscribe/api-list/other-basic-interfaces/alipay-trade-refund.html)、[查单文档及示例](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/api-list/alipay-trade-fastpay-refund-query.html)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2e7c3a1fa15e36526aafa26726cb92de516fa710)。

在托管 Debian 13 Linux x86_64 / OpenJDK 21.0.13.1 / EasySDK 2.2.3 / Kernel 1.0.12，两次独立下载并校验散列后执行 `sh labs/alipay-easysdk-partial-refund/verify.sh`，均退出 0。真实 SDK 打到回环桩，合成场景为首笔 ¥60.00、次笔申请 ¥39.99，但同步累计字段为 ¥99.99。同号同额重试 `code=10000, fund_change=N` 不作为成功入账证据；查单缺状态、错退款号、错订单、差一分都不确认，坏签名由 SDK 拒绝；最后精确匹配返回单笔 ¥39.99/3999 分。每次实测 3 退款＋6 查单，共 9 个请求签名通过。未接真实支付宝、商家、TLS、证书模式、MySQL 联调、真实到账或生产退避。

人工核对“支付宝累计金额 / 指定原退款号”到 SDK 例程，“重启或回包丢失保留额度”仍走 MySQL 预算；29 场景 / 83 问法、Skill 格式、Shell、Git 检查通过，未调用实际客户端。两个临时下载目录、共 18 个校验通过的 JAR 及 3 份临时参考源码已清，仓库与运行目录 JAR 基线均无新增，无 Docker/镜像或共享缓存操作。

## 2026-12-11 15:00（北京时间）· 箱子换分类后历史订单口径

同步 main、首页、组件、Skill、待办、箱子访问和 ASOF 发货成本例程。已有访问例程对齐事实粒度，不涵盖目录变更；发货成本例程没有验证历史商品分类缺失与重叠。选较少覆盖的 ClickHouse 补同一箱子场景，保持原示例讨论的下单时点。对照 [ReplacingMergeTree 及 FINAL](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree)、[ASOF 官方说明和例子](https://clickhouse.com/docs/reference/statements/select/join#asof-join-usage)及 [ClickHouse 22.8.5.29 官方发布](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/080678246e6cf7582d08638416d4f16c538b4f0c)。

托管 Debian 13 Linux x86_64、Python 3.12.16，真实 ClickHouse 22.8.5.29 官方二进制、回环服务器。预取与独立下载运行 `sh labs/clickhouse-box-category-as-of/verify.sh` 通过；最终的带区间输入版本独立下载和复用发行包均测过，原 `sh labs/clickhouse-box-visit-sales/verify.sh` 回归通过。5 单 ¥21：当前类别 2 ¥6，按下单时区间已知类别 2 ¥9、其他 ¥9、待归类 ¥3；先筛 2 再仅按生效下界 ASOF 错报 ¥14（复活 A 刚失效的版本）。增加 B 区间空档与 A 历史重叠仍一单一行，¥22 = 已知 2 ¥9＋其他 ¥4＋待归类 ¥4＋冲突 ¥5。起止边界与其他店铺排除，缺历史不从当前类别回填。未连接真实 MySQL/BI/支付/维表，也未验证历史采集、跨节点、性能或生产故障。

人工核对“箱子改分类 / 当前目录与下单时分类 / 分类历史缺失或重叠”命中分类例程；原“有实付却零访问”继续看粒度与覆盖，不混为历史分类。29 场景 / 84 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。临时服务器、两份发行包、解压二进制、测试目录已清，未生成 JAR；无 Docker、镜像或共享缓存操作。

## 2026-12-11 16:00（北京时间）· 进度事件重投不能多解锁一轮

同步 main、README、组件、Skill、现有循环领奖教程及近期提交。领奖例程已经防止一次点击重试跨轮，但是不能阻止进度事件重投多解锁，故用 MySQL 补同一场景的进度入口，不改领奖。参照 [MySQL UNIQUE 与 NULL](https://dev.mysql.com/doc/refman/8.0/en/create-index.html)、[InnoDB 锁定读及示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与 [8.0.46 InnoDB 插入源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/99e51ee749d13854daa954966da48bbf5d58a5fb)。

托管 Debian 13 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、真 MySQL 8.0.46 InnoDB 回环 TLS。预取及独立下载运行 `sh labs/mysql-repeatable-reward-progress/verify.sh` 均通过；原 `sh labs/mysql-repeatable-reward-claim/verify.sh` 回归通过。合成商城 #42 加 6、抽赏 #42 加 5、各重投一次：裸编号反例得 6，可空 UNIQUE 反例得 22；任务作用域＋非空生产者＋原事件号得 11，只解锁首轮。真实第二连接旧 RR 快照下等待任务行锁，提交后命中旧回执而不再次累加。改量、缺来源或空号未变更；同事件给另一个任务仅独立加 6 一次；另测 21 一步跨两轮，回执、进度和解锁写完后故障全部回滚，以同号重试后各只解锁一次。不实际发奖，没接真实 MQ、商城、Java、退款、异常持久化或强停。

人工核对“进度事件重投 / 不同来源事件同号 / 错误解锁轮次”到进度验证，“领取后页面没回包”仍走原领奖例程。29 场景 / 85 问法、Skill 格式、Shell、Git 检查通过，不调用客户端。三次临时 MySQL 实例及两套本轮下载/解压依赖已清，无 JAR、镜像、Docker 或共享缓存操作。

## 2026-12-11 17:00（北京时间）· Redis 裁掉发货唤醒正文后按 MySQL 补扫

同步 main、README、组件目录、Skill、场景待办和近期提交。已有 Redis 8.4 多组 ACKED 例程验证如何避免删正文，Redis/PostgreSQL 例程保留正文来接管，MySQL 单库已验租约；本轮补 Redis 7.4 正文已经消失的恢复，避免把 pending 清零当业务完成。对照 [XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/)、[XREADGROUP 官方空正文例子](https://redis.io/docs/latest/commands/xreadgroup/#what-happens-when-a-pending-message-is-deleted)和 [Redis 7.4.12 实现](https://github.com/redis/redis/blob/7.4.12/src/t_stream.c)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5fda6a42ca4acec2a7e684622d6da7ec1323418d)。

托管 Debian 13 Linux x86_64 / Python 3.12.16 / PyMySQL 1.1.2，真实 Redis 7.4.12 与 MySQL 8.0.46 InnoDB 回环 TLS（Redis 回环临时密码，不使用 TLS）。最终版用预取和独立下载/编译两次 `sh labs/redis-mysql-shipment-trim-recovery/verify.sh` 均过。两条待确认提醒人工裁掉正文后 pending 仍 2，重读空，XAUTOCLAIM 返回 2 个被删 ID、0 条正文，pending 变 0，但 101 仍 READY。按数据库补扫发现 101、从未发 Redis 的 103，不重发已落库但未 ACK 的 102，也不提前动 RUNNING 104 或未来的 105。两次扫描 4 个新提醒，2 次新写和 2 次重放；最终 101/102/103 各一条本地结果，旧已提交数据未重复。未验证真实承运商、Redis 整流丢失/重启、自动恢复过期租约或生产配额。

人工核对“发货提醒被裁剪 / pending 归零 / 无正文”到补扫，“迟到回执”仍到租约证据；29 场景 / 86 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。云端不支持本地 Unix socket，首次改回环 TCP，随后 CLI INFO 文本改为服务器版本探测；两次早期启动/读版本失败不计实测。成功与失败的临时 Redis/MySQL、两套下载/编译/JAR 基线核对均已清；无 Docker、镜像、生成 JAR 或共享缓存操作。

## 2026-12-11 18:00（北京时间）· ClickHouse FINAL 的排序键与跨片旧库存

同步 main、README、组件目录、Skill、产品下架和箱子分类例程、近期提交。已有单节点先选最新再筛下架；箱子分类验证成交时点维度。两者都不验证当前库存的版本散片。对照 [ReplacingMergeTree 排序键及示例](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree)、[Distributed 写入](https://clickhouse.com/docs/reference/engines/table-engines/special/distributed#writing-data)、[argMax 并列限制](https://clickhouse.com/docs/reference/functions/aggregate-functions/argmax)和 [22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。不把合成写入路径当真实 DTS。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/68d84cd3ba38c85b018bbe9d050a3e639162d8ee)。

托管 Debian 13 Linux x86_64 / Python 3.12.16，两个真实 ClickHouse 22.8.5.29 回环实例组成两片单副本，原生 Distributed。最终版预取和独立下载两次 `sh labs/clickhouse-distributed-product-final/verify.sh` 均过。普通 MergeTree 拒绝 FINAL；同片 A 为 7→2，排序键含库存仍现两行合计 9，稳定键只留 2。真实分片散布 A/B 更新和删除：各片先选并过滤合计 17，跨片先滤删除再选错误得 10，全局先比分版再滤为 5。经过稳定入口写新 SKU 的两版同片，原散片未搬；完全相同的最高版重投只计一次，最高版载荷不同单列冲突。停掉第二片，完整对账报错；允许跳过缺片的错误对照得 21 且漏冲突。没有测试真实 DTS、线上业务、复制/故障恢复、已丢历史、在线迁移或性能。

人工核对“FINAL 旧库存 / 排序键含库存 / 跨片 / 下架”对照组件，区分先前的箱子历史分类、单节点下架和 Redis 回源。30 场景 / 87 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。临时实例、两套官方包及解压二进制、数据和日志均清，无 JAR、镜像、Docker 或共享缓存操作。

## 2026-12-11 19:00（北京时间）· 补录旧日期不改变已打开的佣金对账清单

同步 main、首页、组件、Skill、现有佣金结算和实时翻页。原例保留首页 50 条实发、可选待发卡不计总数，也明确旧日期补录可进入后页；本轮验证独立固定清单，不改滚动列表。对照 [MySQL 自增分配](https://dev.mysql.com/doc/refman/8.0/en/innodb-auto-increment-handling.html)、[快照](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)和[锁定读的计数器示例](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5e2c2b4216d64103b5cbbd75c4bb69ff20d7ad9e)。

托管 Debian 13 Linux x86_64 / Python 3.12.16 / PyMySQL 1.1.2 / 真实 MySQL 8.0.46 InnoDB 回环 TLS。预取与独立下载验证 `sh labs/mysql-commission-export-fence/verify.sh` 通过，最终版另核半开日期筛选；原分页 `sh labs/mysql-commission-settlement/verify.sh --page` 回归通过。坏对照：默认锁模式 2，101 先领号但 102 先提交，用最大 ID 102 仍使第二页 [100,102]→[101,100]、总数 4→5。按同账户计数行锁和只追加发布：首次序号 4。同账户另一个写入真实等锁、回滚不留下已发放记录或推进序号、原号重试后发序号 6；另一账户可独立提交。跨连接的旧清单维持 4 笔/1000 分、金额与两页一致，新清单 6 笔/2100 分；重放不多记，改内容与跨账户作用域拒绝。未接真实发放/提现、线上 API、长导出、读副本、令牌签名、行值编辑删除、迁移或性能。

人工核对“对账导出 / 旧日期补录 / 最大 ID”到固定清单，“50＋待发卡”仍见实时列表。30 场景 / 88 问法、Skill 格式、Shell、Git 检查通过，未调用客户端。三次临时 MySQL、两份下载/解压依赖和临时目录已清；无生成 JAR、Docker、镜像或共享缓存操作。

## 2026-12-11 20:00（北京时间）· 箱子详情点第二行却查询第一行

同步 main、首页、组件、Skill、箱子访问/分类场景和已有 Java 到 Node 订单号例程。旧例仅验证传输与索引，新例使用真实 JDBC/JSON 回传并再次查询 MySQL；区别于 Excel 导入和箱子访问归因。对照 [RFC 8259 数字范围](https://www.rfc-editor.org/rfc/rfc8259.html#section-6)、[ECMAScript JSON.parse](https://tc39.es/ecma262/multipage/structured-data.html#sec-json.parse)、[Jackson Databind 官方仓库](https://github.com/FasterXML/jackson-databind)与 [Quick BI 字段配置](https://www.alibabacloud.com/help/en/quick-bi/user-guide/detail-processing)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/134dbbdc5857b726204e584f1759debbafff785e)。

托管 Debian 13 Linux x86_64 / Java 21.0.13.1 / Connector/J 8.4.0 / Jackson 3.3.0 / Node.js 24.24.0，真实 MySQL 8.0.46 InnoDB 回环 TLS，JDBC 用本次 CA 验证。预取和独立下载两次运行 `sh labs/mysql-jackson-box-drilldown/verify.sh` 均通过，`node --test labs/node-json-java-order-id/verify.mjs` 原例两项通过。JDBC 取出确切相邻 BIGINT，Jackson 裸数字原文准确但 Node 后变同键；两次点击真查询都返回 110 分。只改变 ID 字段为文本后两次分别返回 110/220 分，同功能仍一组，原始汇总 330 分，未将数值指标全部变字符串。拒绝缺字段、null、裸数字、指数、非规范前导零与超界值，`setLong` 查询限定同一专用店铺。未接实际 Quick BI/浏览器/Spring HTTP、ClickHouse、XLSX、鉴权或生产。

核对“长箱子编号 / 点击错行”走 JSON 边界；“零访问 / 历史分类”仍走原证据。30 场景 / 89 问法、Skill 格式、Shell、Node 语法和 Git 检查通过，未调用客户端。本轮两次数据库与临时证书库已移除，8 个临时 JAR 和两份数据库依赖下载已清，仓库 JAR 基线无新增；无 Docker、镜像或共享缓存操作。

## 2026-12-11 21:00（北京时间）· Servlet 会话存储停库不误清 Cookie

同步 main、README、组件、Skill、待办及两个既有例程。Python 停库例没有 Spring 过滤器，而既有 Boot/Security 例是正常共享和退出。补较少覆盖的 Servlet 会话链，参照 [官方 Servlet/Redis 接入](https://docs.spring.io/spring-session/reference/http-session.html)、[Spring Session 4.2.0 过滤器顺序与保存源码](https://github.com/spring-projects/spring-session/blob/4.2.0/spring-session-core/src/main/java/org/springframework/session/web/http/SessionRepositoryFilter.java)和 [Spring Redis 配置](https://docs.spring.io/spring-session/reference/configuration/redis.html)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e5502bb4835e19ff530ae38724bcc1526fd75d8d)。

托管 Debian 13 Linux x86_64 / OpenJDK 21.0.13.1 / Tomcat 11.0.27 / Spring Session 和 Spring Data Redis 4.2.0 / Lettuce 7.8.0.RELEASE / Redis 7.4.12。预取和独立下载/编译运行 `sh labs/spring-session-redis-filter-outage/verify.sh` 均通过。两个真实 Servlet 进程共享合成会话，最初草稿 2 件；停掉测试 Redis，无保护返回 500；仅捕获已知 Redis 连接/命令超时的外层边界返回 503，草稿读写、退出都没有 Set-Cookie 或重定向，应用健康页仍活着。恢复本轮 RDB 后原 Cookie 和 2 件草稿恢复；正式执行本地会话退出后，旧 Cookie 为 401。早期跑到真实命令超时，补上 Lettuce 具体类型后复测。Boot/Security 的 Maven 直连 DNS 失败，官方依赖中继在时限内未完成打包，不计为测试通过；最终例为手动装配的真实 Spring Session/Tomcat，不声称 Boot/Security 实测。没有真实账户、长连接黑洞、已发送响应改码、Sentinel 或线上故障。

人工核对“Spring Session 过滤器 503 / Cookie 保留 / 恢复草稿”到该例，原 Python 应答丢失和 Boot 正常共享是独立证据。30 场景 / 90 问法、Skill 格式、Shell、Python 和 Git 检查通过，未调用实际客户端。两次最终验证及先前试验的临时进程、RDB、编译目录删除；独立验证的 33 个 JAR 与预取、工具包、未完成 Maven 下载合计另核对 90 个本轮 JAR 已清。仓库 JAR 基线不变，没有 Docker、镜像或共享缓存操作。

## 2026-12-11 22:00（北京时间）· 未付关单退原券，旧重试不影响下一单

**选题及入口**　从 main `91d30ed` 检查首页、场景索引、Skill、组件、待办和近期提交。原关单例程验证库存，限品券例程验证报价与下单核销，但没有覆盖「退回后被新订单占用」；保留[未付款关单](scenarios/order-unpaid-timeout.md#timeout-coupon-return)为主场景，从[限品券](scenarios/coupon-scoped-threshold.md)、MySQL 与首页交叉链接。以 MySQL 同库方案优先，尚未验证跨库或退已付券。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b5722fb6dba583d51fdbdd4852f5a1a88ad7cf53)。

**组件实测**　`sh labs/mysql-timeout-coupon-return/verify.sh` 用隔离 Debian 13 x86_64、Python 3.12.16、MySQL Community 8.0.46/InnoDB、PyMySQL 1.1.2，TLS 本机回环，完整独立下载校验与预置本轮包复测均退出 0。A 关单之前可售 9；B 的真实主键等待由 `performance_schema` 观察到，A 提交归还 1 后 B 才占原券代次 2、扣 3，最终可售 7；只按券状态会退掉 B 的占用（回滚对照），安全路径重试 A 保持 B。关单写完后的异常使 3 处回滚（仍待支付/占券/可售 5），重试到已关闭/已释放/可售 7；核对错代次、跨会员、同模板另一实例、已付款、结果未知、售罄、券到期瞬间和过期后。合成订单、时钟与支付状态，不是外部支付/消息联调；没有验证 Java Mapper、真实退款或跨库。参考 [官方锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)及 [8.0.46 锁测试源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/innodb-lock.test)。

**检索检查**　目录检查 30 个场景、91 个演练案例，Skill 格式校验、Shell/Python 语法和 Git diff 检查通过。按「未付款关单退券、旧关单误退新单券」能找到关单场景、例程和结果；抽查商品券门槛和已付后全退仍指向各自场景。没有安装或调用实际客户端。

**清理与发布**　发布前已终止并去除本轮测试实例、解包、下载和驱动临时目录；核对 JAR 基线无变化，Docker 不可用，无新镜像，无共享缓存改动。独立工作区在核对远端后清理，结果记录本任务 Activity。以非强推方式更新 main。

## 2026-12-11 23:00（北京时间）· 发货 Excel 已落库但上传断线，按原号找回回执

**选题及入口**　检查 main `935cba9` 的首页、组件目录、Skill 与近期提交。既有小表导入可以按发货行去重，却不会返回第一次操作的新增条数；既有承运商查单处理另一条链，不能套到上传 Excel。复用 POI 原导入例程，增加[同库原回执](scenarios/shipment-file-import.md#lost-upload-receipt)、数据管道和首页入口。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d48feea2e3ab009c44ad0c15e2579197c22c2fd)。

**组件实测**　`sh labs/poi-shipment-literal-id/verify.sh --receipt` 在 OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21.0.13.1、POI 6.0.0、Connector/J 8.4.0、MySQL Community 8.0.46 与 JDK 回环 HTTP 联调。提交后主动关闭连接，客户端收到 I/O 错误，库有 2 行、1 回执；同号换行序仍返回原始 2/0；同号改运单及附加行返回 409；新号内先插新行后遇冲突，整批和回执都回滚；重复行 422；修正冲突文件为 1/1；新号同内容 0/2；不同供应商可用同号并得到独立结果。全新下载执行通过；另跑 `--mysql` 与 `--upload` 回归通过（后者 Spring 6.1.21 + Tomcat 10.1.62，保持独立，没声称已接入新回执路径）。有原例的 Log4j 无日志提供者及弃用提示，不影响断言。未测真实上传鉴权、供应商文件、并发负载、COMMIT 丢包、归档或大文件外部发货。参考 [POI 官方指南](https://poi.apache.org/components/spreadsheet/quick-guide.html)、[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)和[JDK HttpExchange](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpExchange.html)。

**Skill 检索**　目录检查 30 场景、92 演练案例；格式、Shell/Python 语法和 Git diff 检查通过。按「上传断线原回执」能定位真实 XLSX、命令与证据；现有多文件上传、承运商下单超时及关单退券路径仍分开。未做实际客户端安装调用。

**清理与发布**　校验临时实例完全退出，删除本轮 XLSX、下载 JAR/DEB、编译目录、临时 CA 和测试环境；无 Docker 镜像、无共享 Maven 缓存操作。核对远端后删独立检出并在 Activity 记录。非强推更新 main。

## 2026-12-12 00:00（北京时间）· 商城和收银台的同一笔款只算一次

**选题及入口**　同步 main `3a67b1a` 并检查场景、组件与近期提交。现有日报、首付已说明实际支付时间和历史覆盖，但仅要求去重、未有跨来源证据。补[来源身份核对后分日](scenarios/daily-sales-day-boundary.md#payment-source-reconciliation)，从首页、MySQL、首付场景交叉链接；不把日报局部核实误当首付完整。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5f88b39f8720de2040a132238be51e5e73e7f235)。

**实测**　`sh labs/mysql-payment-source-reconciliation/verify.sh`（固定下载和本轮预置包复测）在 OpenAI 托管 Debian 13 x86_64、Python 3.12.16、MySQL Community 8.0.46 InnoDB TLS 回环、PyMySQL 1.1.2 成功。三笔各 ¥7（4 条源观测），全部相加 ¥28、按金额去重 ¥7、正确核实 ¥21 / 3 笔 / 2 人。本地引用与渠道引用均验证各自命名空间；冲突金额、会员、实付时间及缺失时间挂起，错误的先裁日会多出 ¥2 和 ¥6。前一日 ¥1.10 保持正确归日。¥3 身份确认恰在旧截止，旧查询仍 ¥21，截止增加 1ms 为 ¥24 / 4 笔 / 3 人，仍有 3 个冲突身份与 1 个缺时。真实 MySQL 执行两份 SQL；测试输入合成，固定人民币分，不验实际接入、BI、退款、回写或规模。参见 [MySQL 聚合](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html) 与 [官方分组测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/group_by.test)。

**Skill 检查**　30 场景、93 案例；格式、Shell/Python 语法、Git diff 通过。人工用重复来源问题循索引到查询与实测输出；抽查退款发生日与首付历史仍指向原证据。没有安装或调用真实客户端。

**清理及发布**　测试实例已退、临时数据、下载和解包目录均删除；没有 JAR、新镜像或共享缓存改动；核对非强推的远端更新后清理独立检出，结果见任务 Activity。

## 2026-12-12 01:00（北京时间）· 快递下单 Worker 强停后，新进程按原引用恢复

**选题及入口**　同步 main `80d9353`，对照首页、Skill、承运商查单和任务重领场景。已有回包丢失和双线程回执冲突，没有实际杀进程重开；本轮复用原查单逻辑，补[Worker 强停](scenarios/carrier-create-unknown.md#worker-killed)分支，从首页和 SQLite 组件进入。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/340924b88bbc4ab6cee9168370a12836c287c73d)。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1/WAL、本机 HTTP，`python3 -B labs/python-carrier-create-unknown/verify_restart.py` 连跑 3 次通过。承运夹具应用后阻塞回复，真实 SIGKILL 旧 Worker，新进程第一次得到空继续 UNKNOWN，第二次查到原主子单；1 次创建、2 次查询、已完成后零请求。另在 SQLite 提交 UNKNOWN 到第一次网络调用之间杀 Worker：0 次创建、1 次查询、仍未知。同一个空结果不能证明发没发。传统 `verify.py` 原断连/503、8016、按分类回执冲突及乱序重放回归通过；新增子程序拒非指定回环主机。未接真实渠道；没有验证进程间查询限流、跨主机、数据库故障、真实外部回写或 MySQL/租约联动。参考 [SQLite 事务与隔离](https://sqlite.org/isolation.html)和 [WAL 官方源码](https://github.com/sqlite/sqlite/blob/master/test/wal.test)。

**Skill 与清理**　30 场景、94 案例；按「快递下单进程被强停」可直达例程，Excel 上传、调度重领和回执冲突仍区分，实际客户端未安装调用；格式、Python 语法与 Git diff 均通过。测试 Worker 与回环套接字停止，复核临时 SQLite/WAL 和临时目录均清；无 JAR、无镜像、无共享依赖改动。非强推更新 main 后清理并记录 Activity。

## 2026-12-12 02:00（北京时间）· 等兑换两边齐，再更新余额与背包筛选

**选题及入口**　同步 main `5db36d4`，核对首页、MySQL、现有快照例程和待办。原例已经证明同一快照解决混读，却不能修复两笔独立提交的中间态。增加[同库成对发布](scenarios/wallet-bag-segment.md#paired-publication)；保留先考虑两边原子写的优先级，不把报表做扣款依据。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2b7dff9a103881070af21eaa6273d577d292a647)。

**实测**　OpenAI 隔离 Debian 13 x86_64、Python 3.12.16、MySQL Community 8.0.46、InnoDB RR/TLS、PyMySQL 1.1.2。`sh labs/mysql-wallet-bag-segment/verify.sh --publish` 用本轮预下载及独立下载两次通过；原无选项快照例程回归通过。先到齐的第 2 笔不跳过第 1 笔，钱包先加时源合计 5600、报表仍 5000 且不入选。用 `performance_schema` 实际观察第二个发布者等待会员主键行；按序提交 4600+400、5000+0，重送不会双加。核对已发布后冲突留下记录但不覆盖、首次金额不符及未发布冲突阻断、起点缺失、发布失败回滚，重试后 5100 仍入选。开始的两次执行发现简单 SQL 分割被行注释里的分号误导，去掉整行注释再分割，重新验证通过。真实数据库、同实例多连接，源事件与业务币值是合成输入，不等于两库、CDC/消息、真实报表、人工修订、实时钱包或生产联调。参考 [锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

**Skill 检查**　30 场景、95 案例。格式、Shell/Python 语法与 Git diff 均通过。用「同笔两边齐才发布」可到方案、命令与证据，普通同步快照和取消撤销仍区分。未安装或调用实际客户端。

**清理与推送**　两次启动失败与最终验证均已清理测试实例，下载解包、驱动与临时运行目录删除；无 JAR、新镜像或共享依赖更改。非强推、远端读回后删除独立检出，结果见 Activity。

## 2026-12-12 03:00（北京时间）· Maven Wrapper 冷启动与 Java CI 失败分层

**选题及入口**　同步 main `d1e1288`，查近期提交、首页、组件目录、已有 Maven 例程及 CI。历史 Java 任务曾在 Maven 包下载阶段停止，容易误判为业务测试失败。仓库固定了 3.9.11 URL 但没有固定包摘要：本轮补 SHA-256 和[冷启动诊断](scenarios/java-ci-maven-bootstrap.md)场景；没有改 CI YAML 或断言当前 Actions 失败。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8f9c0c889649f3b97821363a4a4905c3c4e8bde2)。

**实测**　OpenAI 托管 Debian 13 x86_64、Python 3.12.16、OpenJDK 21.0.13.1、真实 Maven Wrapper 3.3.4 / Maven 3.9.11。先从 Maven Central 下载，发行包 SHA-512 与 Central 及 Apache archive 发布值一致，再计算并固定 SHA-256。根目录 `MAVEN_USER_HOME=<独立空目录> sh mvnw -v` 直连官方 URL 冷启动通过。`python3 -B labs/maven-wrapper-bootstrap/verify.py` 新下载版和预置官方包版通过：夹具 HTTP 503 停在 Wrapper、冷启动错误预期摘要在解包前被拒、正确摘要启动 Maven、合法小 POM 离线 validate 成功而截断 POM 实际报 Non-readable POM；同一 URL 热目录没有重新校验。按官方 [Wrapper](https://maven.apache.org/tools/wrapper/) 与 [setup-java v4 缓存源代码](https://github.com/actions/setup-java/blob/v4/src/cache.ts#L21-L27) 区分依赖缓存和发行包。未跑根项目 Java 测试或验证 Actions 网络、Windows、企业代理；固定摘要不解决下载链路不可达。

**Skill 和清理**　31 个场景和 96 项演练，格式、Python/Shell 语法、Git diff 及人工检索通过；未调用实际客户端。仅清空本轮独立临时目录（最后检查有 52 个解包 JAR、官方 ZIP、校验和文件；失败/成功例程的临时目录已退出），无 Docker 镜像或共享 Maven 缓存改动。非强推核对远端后清理检出并记录 Activity。

## 2026-12-12 04:00（北京时间）· 退款查到上限转人工，原额度仍保留

**选题及入口**　同步 main `ce5629b`，核对首页、组件、Skill 与部分退款已有台账、接管及回环 HTTP 证据。已有例程按原号查，但没有在同一个库里记录查单退避与上限；补[有界查询和人工核对](scenarios/partial-refund-budget.md#dispatch-retry)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/711d3ceda4c4bb0335dd824d9d71b8592cec788f)。

**实测**　OpenAI 托管 Debian 13 x86_64、Python 3.12.16、真实 MySQL 8.0.46 InnoDB/TLS、PyMySQL 1.1.2，`sh labs/mysql-partial-refund-budget/verify.sh --dispatch-retry` 独立下载和本轮预置包都通过。只在 t31/t92/t213 发放原号查单资格，提前 1s 或有效租约不重复领取，第三次仍未知转人工而保持 ¥60 占额，¥40.00 拒绝；另一笔付款完成。全无回写的分支在 t30/t90/t210 发放，最后到 t220 租约过期时归人工，未第四次领取。人工校验拒旧代数和少 1 分，吻合证据才记 ¥60 一次、余 ¥39.99。单独的终态拒绝核对匹配后才释放。初测的测试包装函数没有传参转发，改为 partial 后重跑。独立 `--dispatch-http`、`--dispatch-recovery` 回归仍通过。新增路径只验证真实数据库、测试时钟和合成证据，非真实支付、到账、调度器、多进程强停、平台审批或限流联调。[锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [UTC 时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_utc-timestamp)。

**Skill 与清理**　31 场景、97 案例；格式、Shell/Python 语法、Git diff 及人工流程检查通过。转人工仍占额能查到代码和实测；支付宝字段、HTTP 断连与未付款关单保持独立。实际客户端未调用。清理成功与失败轮的临时实例、下载解包和驱动；无 JAR、新镜像或共享缓存操作。非强推核对远端再清理检出，结果见 Activity。

## 2026-12-12 05:00（北京时间）· Canal 误启空目录后恢复旧位点补发货

- **选题**：[上一条证据](../labs/canal-rocketmq-shipment-replay/README.md#source-empty-meta)能发现只同步新消息，却没有验证漏件发生后怎样就地补回。补上同一 MySQL 源、同一个 destination、同一 binlog 文件且已保留可信旧位点的恢复路径；不重置 RocketMQ 消费组，按事件 ID 独立对账。链接首页、[场景](scenarios/shipment-outbox-event.md#restore-canal-cursor)、[组件](components/data-pipelines.md#canal)与[运行教程](../labs/canal-rocketmq-shipment-replay/README.md#source-restore-meta)。
- **真实联调**：OpenAI 托管 Debian 13 x86_64 回环环境；OpenJDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 ROW/FULL、Canal Server 1.1.8、RocketMQ 5.3.4 Remoting、SQLite JDBC 3.51.2.0（引擎 3.51.2）。运行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-restore-meta`，同一 Broker、消费组和 SQLite 账本持续使用。启动基线 3 笔 12 件；停机插入 6 件，误用空目录从末尾 `2650` 开始，后来 8 件正常到达但目标仍只有 4 笔 20 件，源为 5 笔 26 件。不改原游标文件，用副本恢复到 `binlog.000001:2314`；漏掉的 6 件补齐，8 件重发的源坐标同为 `2868`，Broker 偏移 1/3、重试计数均为 0，第二次增加 0 件；9 件结束标记后两端按 ID 与件数完全匹配，共 6 笔 35 件，回滚的 99 件不出现。
- **回归和检索**：同一入口 `--source-retained-meta`、`--source-empty-meta`、`--source-unflushed` 回归通过。Shell 语法、Python AST、Git diff、Skill 格式和目录检查通过（31 场景、98 问法）；按“从备份 meta.dat 恢复、补回漏发事件”找到发货 CDC 旧位点恢复，对照队列重投与无可信旧日志的边界。未实际安装或调用客户端 Skill。
- **范围**：只覆盖非 GTID、本机同源同文件、固定表定义的 INSERT 型 Outbox；不含位点损坏、缺失文件补数、换源、Kubernetes/PVC、云版 ONS、线上发货和有状态更新重放。参考 [Canal 位点实现](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)、[MySQL 日志清单](https://dev.mysql.com/doc/refman/8.0/en/show-binary-logs.html)。
- **清理与发布**：该轮起点未发现仓库 JAR、云环境未安装 Docker，无镜像下载或删除。退出临时 MySQL、Canal、Broker、NameServer 和消费进程，清除本轮临时位点、消息文件、SQLite 库、发行包及预取副本中的 166 个 JAR（各次解包产物已随各自临时目录清除）；未动共享 Maven 缓存及存量资源。独立检出在 GitHub main 核验后移除，见任务 Activity。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/09149f6cf8e9dc2e3db0387e223af8621a6e9132)。

## 2026-12-12 06:00（北京时间）· 商品下架遇 Broker 停机，恢复补投不复活库存

- **选题**：原[库存展示场景](scenarios/stock-display-out-of-order.md#jetstream-delist-recovery)只有 MySQL + Redis 两段与人工跳过消息的固定 TTL 兜底。补上已有 JetStream 时，MySQL 事务保留待发、Broker 恢复补投、Redis 守住下架状态的端到端证据；主库直查与固定 TTL 分别用于不能接受异步陈旧、消息漏投时的读侧兜底。链接首页、场景、NATS/Redis 组件及[运行教程](../labs/mysql-redis-stock-view/README.md#jetstream-delist-recovery)。
- **三件组件实测**：OpenAI 托管 Debian 13 x86_64 / CPython 3.12.16，MySQL 8.0.46/PyMySQL 1.1.2、Redis 7.4.12/redis-py 5.2.1、NATS Server 2.15.3/nats-py 2.13.0。运行 `sh labs/mysql-redis-stock-view/verify.sh --jetstream`。旧库存 3 已入缓存；Broker 真停机、原端口拒绝连接，回滚尝试不产生待发，实际提交版本 9007199254740993 后主库下架/0、缓存在售/3、待发 1。使用原 Stream 文件目录启动，发布下架获序号 2，再标记已发。Redis 下架/0 后故意不 ACK，第二次实际重投是 DUPLICATE；旧库存又分别以序号 3 和 4 发布，热键判 STALE，不续原过期时间，删键后判 COLD、不创建；主库回填仍是下架/0，最终无待发或待 ACK。
- **已有路径回归 / Skill**：原命令、`--warehouse-vector`、`--warehouse-refill` 和三组件模式复跑；另从空目录下载安装、校验发行包与编译 Redis 后，完整三组件模式再次通过。Shell、Python AST、Git diff、Skill 格式与目录验证通过（31 场景、99 问法）。按“Broker 停机下架、JetStream 补投”演练至实际代码与结果，对照单独的冷缓存/固定 TTL 及下单事务；不是客户端安装或调用。
- **范围**：隔离单库、单发布 Worker、真实 Broker 有序停启（原文件存储）和 Redis 不停机。没有验证发布回执丢失、机器强杀/掉电、Redis 重启、多发布者租约、集群切换、线上页面或时延上限。参考 [JetStream PubAck](https://docs.nats.io/learn/jetstream/publishing)与 [Redis EXPIRE](https://redis.io/docs/latest/commands/expire/)。
- **清理与提交**：未安装 Docker，无镜像增删；本轮启动的进程、临时 Broker 文件、MySQL/Redis 数据、发行包和 Redis 编译产物均已移除（额外预取目录约 310 MiB）。仓库无本轮 JAR，未动共享 Maven；独立检出在远端核对后清理，见 Activity。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/92eca251f6004fec35bbcdfdcd07121123305890)。

## 2026-12-12 07:00（北京时间）· 发货导出绑定失败，不当成成功空表

- **选题**：原[发货导出筛选](scenarios/shipment-export-filter.md#mybatis-export-binding)已证明带 NULL 的 `NOT IN` 能返回真零，却没有实际跑过 Java Mapper 的参数绑定。加入真实 MyBatis、Connector/J 和 MySQL 对照，保留按租户的 `NOT EXISTS`、未知渠道按业务许可及空授权不放宽。入口收在首页、MyBatis 组件、既有场景和[运行教程](../labs/mysql-shipment-header-page/README.md#mybatis-export-binding)。
- **版本与命令**：OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、MyBatis 3.5.19、Connector/J 8.4.0、MySQL 8.0.46、CPython 3.12.16/PyMySQL 1.1.2，隔离 MySQL CA 下 JDBC `VERIFY_CA`。运行 `sh labs/mysql-shipment-header-page/verify.sh --export-mapper`。SQL 注释中的模板占位符让 BoundSql 生成 2 条映射、驱动只认 1 个参数；客户端报 `Parameter index out of range`，服务端报 `Parameter index out of bounds`（均 S1009）。这在参数设置阶段失败。正确 Mapper 两种模式均返回已知 [101]、允许未知 [101,103,106]；证据范围 [101,103,108] 到 [101,103]（不跨租户）；只有禁用渠道、空及缺失授权列表均成功返回 []。基础 6 条、非主播 4 条、已知渠道 1 条不变；带 NULL 的旧过滤仍能成功返回 0 行。
- **回归 / Skill**：`--export-scope` 和 `--snapshot` 均回归通过；新模式用预取 JAR、以及独立从空目录下载校验两条路径分别通过。XML、Shell、Python、Git diff、Skill 格式与目录检查通过（31 场景、100 问法）。按“MyBatis 注释占位符 / 空授权列表不放开”到发货导出，不误入 Excel 上传回执或单纯分页；未做真实客户端调用。官方 [MyBatis 动态 SQL](https://mybatis.org/mybatis-3/dynamic-sql.html)、[Connector/J 预处理](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-prepared-statements.html)。
- **边界与清理**：只测实验 Mapper 和授权范围 SQL。不证明线上 MyBatis-Plus 插件、鉴权、Controller、实际 Excel 输出或大范围性能。临时 MySQL、证书库、JAR（预取 2 个和全新下载 2 个）与临时目录退出清理；仓库 JAR 基线为 0，云环境无 Docker，未清镜像或共享 Maven。独立检出远端核验后移除。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/360a58d27a64c2212c5baf62e07ea0d0c1e08cf2)。

## 2026-12-12 08:00（北京时间）· 重新进页面，只查上传回执、不重传 Excel

- **选题**：原方案只能用原号和同内容重新提交，操作员刷新或离开页面后仍要重新找工作簿。增加[按已认证供应商和原请求号只读查已提交回执](scenarios/shipment-file-import.md#query-original-receipt)，不拿缺失回执推导失败，不自动换号，不把本地登记说成外部发货。原 POST 比较摘要与重放仍保留。
- **真实联调**：OpenAI 托管 Debian 13 x86_64 / OpenJDK 21.0.13.1 / POI 6.0.0 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB TLS。 `sh labs/poi-shipment-literal-id/verify.sh --receipt`。POST 已写两行与计数、未提交时，平行真实 GET 返回 404 且独立查询 0 行、0 回执；提交后故意丢 HTTP 回包，实际上传使用的临时文件已移除，新的客户端只带原号首查回 2/0。GET 不新增回执或业务行；结果与暂未可见均设 `no-store`。未认证 401；外供应商/不存在/回滚均看同样的 404，传供应商参数不能越权；B 用同号提交单独一行后读 1/0，A 不变。历史同号同内容重放、改内容 409、运单冲突整批回滚与重试回归仍通过。
- **其他回归和检索**：`--mysql` 和真实单表 multipart `--upload` 回归通过；预取 MySQL 运行与完全从零下载运行均通过 `--receipt`。接入首页、[POI 用法](../labs/poi-shipment-literal-id/README.md#query-original-receipt)、组件和已存在场景。目录检查 31 场景、101 问法、Skill 格式与 Git diff 通过；按“重新打开页面查导入结果 / 不重传 Excel 查回执”找到只读路径，区别承运商查单、原 POST 重试与导出零行，未调用客户端 Skill。
- **验证边界与清理**：合成认证、真实回环 HTTP，不含生产鉴权/实际界面、聚米或承运商、只读副本与跨库、查询端停库、并发上传压测。参考 [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) 与 [HTTP GET](https://www.rfc-editor.org/rfc/rfc9110.html#name-get)。本轮镜像基线为云环境无 Docker，仓库 JAR 基线为 0。暂存 JAR、测试 XLSX、证书库、编译产物、MySQL 与本地 HTTP 夹具均已清理，不动共享依赖缓存。独立检出在远端核验后移除。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c2b8dabe3b30bf659011e80977a35c42bf83be41)。

## 2026-12-12 09:00（北京时间）· 多次部分退款按同一付款冲回待结算佣金

- **选题**：原佣金场景覆盖计提归属、结转重投和固定对账清单，未覆盖待结算阶段的部分退款。补充一条明确有前提的[累计净实付方案](scenarios/commission-settlement-replay.md#refund-adjustment)：只适合合同约定按剩余实付与原费率截分、尚未结算；对已结算只返回待核对，不动余额或向渠道操作。补齐首页、MySQL 组件、场景和待办。
- **真实实测**：OpenAI 托管 Debian 13 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB TLS，`sh labs/mysql-commission-settlement/verify.sh --refund-adjustment`。合成原付款 ¥199.99、1%：两笔各退 ¥0.50，分别独立截分会少冲 1 分，净待结算 ¥1.99→¥1.99→¥1.98；真正观测两个事务等待同一原付款主键锁。插入流水后故障整个回滚，重试生效；未确认不写、同号重放返首次、不接受改额/换付款或超过实付。再退 ¥198.99 净额为 0，流水累计恰冲 ¥1.99。另造同一退款号指向两笔付款，确认被唯一键等待拦住，失败方用新事务识别冲突且余额不动。首笔零差额也有处理记录。
- **回归 / Skill**：原 MySQL 结转与 `--page` 回归；新模式在预取与独立下载验证后通过。Python、Shell、Git diff、Skill 格式和目录检查（31 场景、102 问法）。人工按“部分退款冲回待结算佣金 / 累计退款重算净佣金”找到方案，区别支付渠道退款额度与已结算追缴；未装客户端或调用。
- **边界与清理**：同库但独立投影，不联调既有账户结转、实际费率政策、账期、汇总报表、已结算账本、真实退款或提现。参考 [InnoDB 锁读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。云电脑无 Docker，JAR 基线为零；清理本轮 MySQL、依赖副本、临时数据库和失败轮留存的产物，不动共享缓存。远端核验后移除独立检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/993bc55ef587975f9c9a158334e633df697990fb)。

## 2026-12-12 10:00（北京时间）· 点击排行同名排序与口径合并

同步 main、查看首页、Skill、场景目录和待办、ClickHouse 分册及近期验证。已有日与区间访客去重，但缺少同名功能排在一起和合成一行的区别。对照 [JOIN](https://clickhouse.com/docs/sql-reference/statements/select/join)、[uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact) 与 [22.8 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)，在[场景](scenarios/visit-pv-uv.md#function-scope)内扩展[现有例程](../labs/clickhouse-visit-pv-uv/README.md#function-scope)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/122af5545657903ccd8f759e815317a255fe3723)。

OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、实际 ClickHouse 22.8.5.29，SHA-512 校验的官方发行包，回环 HTTP。`sh labs/clickhouse-visit-pv-uv/verify-server.sh --function-scope` 冷下载通过，使用同轮校验包及独立临时目录复跑通过，同时复跑原首页日行和区间行断言。仅按功能号关联把 3 次点击变 6 行；正确排序时背包两行 3/2/1 与 1/0/1（点击/匿名/登录人），确认等价再合并是 4/2/1，不是两个登录人。相同编号和名称的 701 不混，907/1 仍为订单；未知键独立，同键冲突 3 次单列，排序/合并/冲突总数都 9。覆盖重投、重复映射、不同入口同事件号和北京时间边界。未连 Quick BI 或真实采集、未确认真实动作等价；未验映射改版、生产负载及真实身份体系。

Skill 格式与 31 场景、103 条标注检索检查通过；同名排序/重算走访问统计，不与同名箱子明细标识混淆；未在客户端安装或调用。Shell 与差异检查通过。基线无 JAR，云端无 Docker，未创建 JAR/镜像；只结束本轮 Server，删本轮两个独立验证目录及约 677 MiB 同轮预取发行包和解包，核对无残留进程；不动共享缓存，远端核对后清独立检出。

## 2026-12-12 11:00（北京时间）· Redis 重建发货提醒不误确认

同步 main，核对首页、场景、Skill、组件、待办及最近提交。已有裁剪后 Redis＋MySQL 补扫与独立 owner/次数防误 ACK；缺少重启重建时身份复用与消费组起点的验证。对照 [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)、[建组起点](https://redis.io/docs/latest/commands/xgroup-create/)、[Redis 7.4.12 上游例程](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/stream-cgroups.tcl) 与 MySQL 锁定读。复用[发货任务方案](scenarios/shipment-task-lease-recovery.md#restart-generation)及[组合例程](../labs/redis-mysql-shipment-trim-recovery/README.md#restart-generation)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d914e55481a45277729df2a9bde7e392f878d6f5)。

OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2；真实 Redis 7.4.12、MySQL 8.0.46（回环 TLS）。`sh labs/redis-mysql-shipment-trim-recovery/verify.sh --restart` 同轮预取和冷下载各通过，原无参数裁剪例程回归通过。禁用 AOF/RDB 的隔离 Redis 正常停止后由新进程重开，同目录不见原 Stream，MySQL 已提交 102 保留。显式制造同消息 ID、消费者及次数，复用 key 时旧 ACK 返回 1，103 离开 pending 而 MySQL 仍 READY；数据库推进代数后新 key 不受旧 ACK 影响（0、新 PEL 仍 2）。当前新代先写的两条提醒，`$` 起点漏读，`0-0` 两条都取到。按 MySQL 补扫 101、103 各处理一次，101、102 重放未重复结果，104 正在执行、105 未到期不动。显式编号用于可重复对照；未验生产协调、多实例故障转移、持久化还原、过期 RUNNING 重领或真实发货。

Skill 格式和 31 场景、104 条检索样例检查通过，分别定位同名重建、裁剪丢正文与外部原单结果未知；未安装调用客户端。Shell、差异检查通过。Docker 不可用，未创建容器、镜像或 JAR；精确清理本轮 Redis/MySQL 进程、冷测临时目录、约 284 MiB 预取解包和临时文件，未动缓存；远端核对后清独立检出。

## 2026-12-12 12:00（北京时间）· 并发补录登记受影响的首付日期

同步 main，检查首页、Skill、场景目录、待办、MySQL 分册和近期提交。已有全历史重建证明旧日期也得刷新，缺同一会员多个补录如何原子保留正确最早日和刷新清单。对照 [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[事务](https://dev.mysql.com/doc/refman/8.0/en/commit.html)与 [MySQL 8.0.46 InnoDB 上游](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/mysql-test/suite/innodb)，复用[首付场景](scenarios/first-payment-cohort.md#incremental-impact)和[已有 MySQL lab](../labs/mysql-first-payment-backfill/README.md#incremental-impact)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/936ad0198232d7999e40188192f1034f945c44d9)。

托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB／回环 TLS。`sh labs/mysql-first-payment-backfill/verify.sh --impact` 冷下载和预取复跑通过；同脚本无参数的全历史规则回归通过。两连接实际争会员根行，观察者在提交前只见 12 月 3 日和无影响记录；12 月 1 日与 2 日同会员同品类补录后，最终首付是 1 日，只标记全站和商城的 1 日与 3 日，2 日付款入账但不改首付。月底不是依据，样本对照北京时间零点前 1 微秒与整点。按标记重读，3 日商城为 0、全站还有另一人仍为 1。抽赏补录注入故障无事实和影响记录，同键重试只改抽赏；同键冲突拒绝，独立全历史最小日一致。合成数据；未验报表作业、版本发布、真实渠道与生产、跨库或退款更正。

Skill 格式和 31 场景/105 个检索标注通过，区分补录影响、跨源同付款和日级付费统计，未安装调用客户端。Shell／差异检查通过。Docker 不可用，无本轮镜像或 JAR；结束三次本轮测试实例，删除独立测试目录、约 237 MiB 预取解包和依赖，未清共享缓存；远端核验后清检出。

## 2026-12-12 13:00（北京时间）· CI 将 Maven 下载和项目验证分开

同步 main、检查首页、Skill、相关组件、待办、近期提交及 [实际失败](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/48928736297/job/150485498404)。依赖缓存已恢复，但固定 Maven 3.9.11 ZIP 没下载成功，Java 测试未开始；旧 Docker Hub token 504 在后续运行已恢复，不改 Prometheus。既有 Wrapper 固定摘要能拒绝坏包，却不解决短时下载失败。参考 [Apache Maven Wrapper](https://maven.apache.org/wrapper/)、[curl 重试](https://curl.se/docs/manpage.html#--retry)和 [GITHUB_PATH](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-system-path)，补[场景](scenarios/java-ci-maven-bootstrap.md#ci-download-retry)和[实验](../labs/maven-wrapper-bootstrap/README.md#ci-download-retry)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/21101f0b3d9cc2f819caeb8eed8ea3f018ec53d7)。

发行包沿用 Wrapper 配置的 URL/摘要，curl 只对暂时性下载错误有限重试，单独校验解包后，独立 Verify 步骤只运行一次；保留依赖缓存，无改 Java/断言或共享解包缓存。托管 Debian 13 x86_64、curl 8.14.1、Maven 3.9.11、Temurin 17.0.21.1。回环测试：503、503、200 后出可执行路径；持续 503 三次失败、404 一次、SHA 不符一次、缺摘要不访问。坏 POM 切入 Maven 后仍非零，不重试下载。原 Wrapper 回归通过。使用真实官方包执行 workflow 两段命令；云端仅补自身已设的出网代理／系统信任库，以及在 surefire JVM 预加载既有 Byte Buddy 代理（本环境禁止 Mockito 自附加，未改仓库测试配置）。根 `verify` 完成打包：14 个发现、11 通过、3 个真实 Broker 用例按原条件跳过。未经云端自附加适配的对照确实失败，未被新的下载重试掩盖。GitHub hosted runner 的结果需看本提交 Actions，未在记录落笔时假定通过。

31 场景、106 项检索路径、Skill 格式、workflow YAML/步骤、Shell 与差异检查通过，未安装调用客户端。Docker 不可用，未创建镜像或容器；删除本轮两个根项目归档（JAR 和重包前原件）、518 个隔离下载/解包 JAR、临时 JDK、Maven、测试目录和构建产物；不动共享 Maven 缓存。远端核验后清独立检出。

## 2026-12-12 14:00（北京时间）· 商城拆包按原订单行，不靠 SKU 或发货头推断

同步 main、核对首页、MySQL 分册、场景、Skill、待办和近期提交。现有发货分页、入库和仓储恢复没有覆盖同 SKU 不同价的订单行如何分给多个包裹。对照 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html)、[复合外键](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html)与公开 Fulfillment 设计，新增[场景](scenarios/shipment-order-line-allocation.md)和[隔离例程](../labs/mysql-shipment-line-allocation/README.md)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/84dae25004340b9e9e9ee70a4708061b8e148d9b)。

托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB/TLS。`sh labs/mysql-shipment-line-allocation/verify.sh` 冷下载和独立预取复跑均通过；`sh labs/mysql-shipment-header-page/verify.sh` 回归通过。合成订单同 SKU 两件各 ¥10、一件 ¥8。A 分配 1 件还剩 2 件；B/C 争原行最后一件，实际观察到等待，只有 B 成功；按原行总分配 3 件 ¥28，同一订单按 SKU 误连为 6 行 ¥54（都不是实付）。同请求原内容重放零新增，变载荷或改包裹拒绝；异订单/异租户使先前增量、分配及请求同回滚，直接绕过服务插入异订单行被外键 1452 拒绝。未验证任何现网表、旧行映射、多订单合包、取消释放、真实支付和承运商。

32 场景、107 条标注、Skill 格式与 Shell/Git 检查通过；检索和分页、结算库存不混，未安装或调用客户端。Docker 不可用，无本轮镜像或 JAR。三次最终隔离回归目录与本轮早期测试目录均清，约 237 MiB 预取解包和回环实例已清、未改共享缓存；核验远端后移除独立检出。

## 2026-12-12 15:00（北京时间）· 领奖记录作废后仍占原轮身份

同步 main、检查首页、MySQL 分册、场景、Skill、相关待办和近期提交。原例覆盖轮次绑定和并发，未覆盖终态仍占同一唯一键。依据 [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)及 MySQL 8.0.46 实际执行，补[场景](scenarios/repeatable-reward-claim.md#voided-round)和[同库实验](../labs/mysql-repeatable-reward-claim/README.md#voided-round)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/19841175ad274932874c1534e4d81d31f125e980)。

托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB/TLS。`sh labs/mysql-repeatable-reward-claim/verify.sh --void` 冷下载和同轮预取均通过，原默认轮次实验复跑通过。旧法仅查 status=1 返空，作废的原键插入报 1062，另一连接独立已提交的合成 5 点在领奖回滚后仍在。查全状态时原键和新键都只返回 VOID，不多发、不跳轮；已正常推进且达标时明确请求第 2 轮，在注入故障后同键重试只新增 5 点一次，原作废状态和历史发放均保留。此处是两连接事务边界模拟，不是外部奖励联调；没验证真实撤销、补发、扣回政策、作废迁移与并发或生产库。

32 场景、108 条标注，区分轮次重放、进度去重和历史作废；Skill 格式、Shell 与差异检查通过，未真实调用客户端。Docker 不可用，无容器、镜像或 JAR；本轮四个隔离回环实例及目录、约 237 MiB 预取解包已清，未动共享缓存；远端验证后清检出。

## 2026-12-12 16:00（北京时间）· 默认地址与发货快照分离

同步 main、看首页、组件、场景、Skill、待办和近期提交。已有拆包、租约和原引用查单，没覆盖修改会员默认地址与修改已排队包裹的区别。参考 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) 与公开订单自有收件信息示例，补[场景](scenarios/shipment-address-snapshot.md)和[最小例程](../labs/mysql-shipment-address-snapshot/README.md)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bb7e5620f5e0a4704027e8cc634c67a66aec8c5b)。

OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、实际 MySQL 8.0.46 InnoDB／回环 TLS。`sh labs/mysql-shipment-address-snapshot/verify.sh` 冷下载和预取都通过。确认 A 的单改默认 B/C 后仍读 A；后确认的单读 B。改址先拿锁则旧版本排队者实际等锁后拒绝，只给版本 2 的 B 建意图；Worker 先拿锁则改址等锁后转待核对，A 和原操作 ID 保留，UNKNOWN 不允许换址或换号。相同操作读回、不新增；跨单、改版本、非原会员分别拒绝；最终 4 条本地意图。只用 A/B/C 合成代号，未执行真实手递、平台、消息补派和地址迁移。确认意图不是已发货证明。

33 场景、109 条标注、Skill 格式、Shell 与差异通过；与拆包、租约、承运结果未知分开；未真实调用客户端。Docker 不可用，无镜像/JAR；三个隔离实例、各自数据和约 237 MiB 预取解包已清，未改共享缓存，远端校验后清独立检出。

## 2026-12-12 17:00（北京时间）· 目标仓库镜像平台门禁

同步 main、审阅首页、Skill、Docker 分册、场景与近期提交。已有本地 OCI 层摘要复验，缺少部署仓库同 tag 是否仍有 amd64；按 [OCI 索引](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)、[镜像 config](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md)和 [Distribution](https://github.com/distribution/distribution/releases/tag/v3.0.0)补[场景](scenarios/registry-image-platform.md)及[回环实验](../labs/oci-registry-platform-gate/README.md)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8f2b0ece5c4ba7269fc144e22ec15731bed00703)。

托管 Debian 13 x86_64、CPython 3.12.16、Distribution 官方 3.0.0 Linux amd64 二进制（固定 SHA-256）。`sh labs/oci-registry-platform-gate/verify.sh` 冷下载和预取校验复跑通过。真实 HTTP 上传 OCI manifest、索引、config 和一个不可执行合成层；双平台时实取目标子摘要及 config，不把索引当子摘要。tag 重指 ARM-only 后 amd64 拒绝，原摘要在仓库仍保留时可读；单 ARM、宣称 AMD64 但 config ARM、同平台歧义均拒绝；HTTP 404 与停服是不同错误。CLI 0/非 0 的真实输出核对。未运行容器、CPU 变体、Docker mediaType 实例、签名、真实账号或 ACR/OSS/ACK，也未连接 OpenSearch 索引。

34 场景、110 条标注、Skill 格式、Shell、差异检查通过；区分目标 registry、OSS TAR 和索引快照，未调用客户端。Docker 不可用，无镜像/JAR；本轮三个隔离进程、临时库和约 61 MiB 预取包及二进制已清，未改缓存；远端核对后移除检出。

## 2026-12-12 18:00（北京时间）· Go 卡价数据入榜前校验

同步 main，核对首页、组件、待办、Skill、场景及近期提交。已有同评级涨跌、历史回填和小数存储，但未覆盖来源字符串、空金额、时间契约是否能先进入标准成交数据。依据 [Go JSON](https://pkg.go.dev/encoding/json#Unmarshal)、[时间解析](https://pkg.go.dev/time#ParseInLocation)、[HTTP](https://pkg.go.dev/net/http#Client.Do)，补[场景入口](scenarios/card-grade-return.md#intake-contract)与[回环例程](../labs/go-card-feed-intake/README.md)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48d531d21947146ebf1c0a52b7f54e6c0651f69a)。

OpenAI 托管 Debian 13 x86_64、官方 Go 1.27.5（固定归档摘要验证），实际标准库 net/http、encoding/json 和 httptest 回环。实验目录下 `GOTOOLCHAIN=local GOPROXY=off go test -v -count=1 ./...` 与 `go test -race -v -count=1 ./...` 均通过。4 条仅 1 条标准成交，1.2345 精确是 12345 万分单位，USD 缺字段、null 与真零三态保留；挂牌、未经确认的 -2 和坏日期不入，未知时区或成交时间含义不入。样本契约北京零点正确转前一日 16:00 UTC，不拿 LastOnTime 兜底。HTTP 503、短读取、截断及额外 JSON、超限全页无输出；第二行金额非法/溢出/四位约束或重复身份导致整页拒绝。状态/时区仅合成契约，未探测真实接口；不声称 Go 与 MySQL/BI 联调、也未验跨页和历史修订。

34 场景、111 条标注、gofmt、差异与 Skill 格式检查通过，未调用客户端。Docker 不可用，无 JAR/镜像；回环服务、344 MiB 同轮下载/解包、227 MiB 隔离 Go 构建缓存及临时目录已清，未动共享缓存，远端确认后移除独立检出。

## 2026-12-12 20:00（北京时间）· 邀请列表的实际消费与零佣金

从 `cf977ac` 同步并核对首页、MySQL 分册、场景、待办、Skill 和近期记录。原固定榜验证的是按实付金额翻页与确认付款标志，不回答把月消费筛选与佣金排名拆开；佣金结算例程关注发放，不适用。复用原表和验证器补[月消费筛选](scenarios/invite-contribution-ranking.md#monthly-spend-filter)。参照 [MySQL CTE](https://dev.mysql.com/doc/refman/8.0/en/with.html)、[聚合](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html)、[一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)和 [8.0.46 上游子查询测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/subselect.test)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/67fac1bfd4e211ad962445121a9161ec431bb556)。

OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-invite-ranking/verify.sh`，隔离预取包与冷下载路径均通过；原固定榜案例同时回归。实付 99 分、佣金 0 的被邀请人仍进已消费。同号不同渠道的独立支付不互斥；有两笔的人总实付 300 分、已存佣金 3 分，不产生乘积。双源未齐有 3 人待统计、0 人未消费；两源确认后 3 人转未消费。已消费总数 3，分两页和越尾空页一致；默认 6 人、同佣金稳定排序、边界时间和另一邀请人标记隔离。输入为合成确认事件，不含退款策略、真实支付、数据对账作业、上线鉴权、消费状态封版或性能测试。

34 场景、112 条标注、Skill 格式、Shell 与差异检查通过；检索演练区分月消费、固定贡献榜和佣金发放，未安装／调用客户端。Docker 不可用，无镜像、JAR；本轮隔离 MySQL 实例、冷验证临时目录、237 MiB 同轮下载/解包和 Python 依赖均已清，未动共享缓存，远端核对后移除独立检出。

## 2026-12-12 21:00（北京时间）· 固定版本的本月消费筛选与页码

同步 `3a367b1`，核对根入口、组件、Skill、场景、待办与最近提交。20:00 的实时列表保证单页状态和总数使用同一读视图；此前的固定榜按实付金额排序，不覆盖按佣金排序且状态分三类的列表。复用原消费 SQL，补[消费列表版头＋明细](scenarios/invite-contribution-ranking.md#pinned-monthly-spend)，比较实时与固定页码。[MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[COMMIT](https://dev.mysql.com/doc/refman/8.0/en/commit.html)和 [8.0.46 事务回归](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/commit.test)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/211c33b5ce325e74fe8052f41fa5897a6a7ec72f)。

托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-invite-ranking/verify.sh`，首次固定版断言及最终冷下载回归通过，原榜和实时筛选也通过。旧版首屏 22、26；24 补付 999 分且佣金 9 分后，实时下一页重复 26，旧版下一页只剩 21（实付 99 分、佣金 0），过滤总数仍 3。刷新新版见 24、22，总数 4，原待统计三人分别转为一人已消费／两人未消费。第二连接不能看见未提交版，回滚同样无可见版本；超过上限不产生半版，拒绝另一邀请人／月份，区别有效空版和未知版。未联调真实订单、对账作业、发布者争用、当期版本指针、过期、权限接口和大榜。

34 场景、113 条标注、Skill 格式、Shell、差异检查通过；路由分别检查实时状态、固定消费页码、实付榜和佣金发放，未装客户端。无 Docker、镜像或 JAR；实际 MySQL 与冷下载临时目录、237 MiB 本轮预取包和上游测试副本清理，未动共享缓存；远端核对后移除独立检出。

## 2026-12-13 00:00（北京时间）· 合成活动的候选空集不退化为浏览

同步 `eb1e14a`，核对首页、MyBatis-Plus 分册、场景待办、Skill 与近期记录。已有发货 Mapper 验证空授权名单和 JDBC 绑定失败，本轮补候选查询自身的业务语义，不重复权限示例。按 [Wrapper 官方指南](https://baomidou.com/guides/wrapper/)和 [3.5.16 上游 AbstractWrapper](https://github.com/baomidou/mybatis-plus/blob/v3.5.16/mybatis-plus-core/src/main/java/com/baomidou/mybatisplus/core/conditions/AbstractWrapper.java)整理[活动场景](scenarios/activity-candidate-filter.md)和最小 BaseMapper。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a7b42d75c67fc9ecd94decba911cc7a1e9c54ebb)。

托管 Debian 13 x86_64、OpenJDK 21.0.13.1、PyMySQL 1.1.2 / CPython 3.12.16；实际 MyBatis-Plus 3.5.16、MyBatis 3.5.19、Connector/J 8.4.0 与 MySQL 8.0.46/InnoDB 回环 TLS（VERIFY_CA、服务端预处理）。预取依赖和标准冷下载 `sh labs/mybatis-plus-activity-candidates/verify.sh` 通过。旧条件式 IN 空集合误给 [101,102,106]，明确浏览也是这三条；显式空候选在 Mapper 前返回空，缺失结果拒绝，非空重复和无效合并输入仅给 [102]。真实 SQL 验证无结束、起止相等均可入，过期 1ms、未来 1ms、停用与不存在不入。没有验证实际活动 API、候选上游、测试类型 0 规则、鉴权或分页插件。相邻 `sh labs/mysql-shipment-header-page/verify.sh --export-mapper` 回归通过：两个预处理模式均保留空授权和预期 S1009 对照；与活动例各自独立。

35 场景、114 条标注、Skill 格式、Shell、差异均通过；按问题匹配候选空集而非发货导出／权限，未调用客户端。Docker 不可用，无镜像或基线 JAR 改动；仅移除本轮 4 个预取 JAR、4 个冷下载 JAR、隔离实例和约 242 MiB 预取包及上游副本，未动共享缓存，远端核对后移除独立检出。

## 2026-12-13 01:00（北京时间）· 取消未交运包裹释放原订单行

同步 `257fccb` 并核对首页、组件、Skill、场景、待办和近期记录；既有 MySQL 拆包验证了原行余量和价格，未验包裹撤销。复用[原订单行与包裹](scenarios/shipment-order-line-allocation.md#cancel-unhanded-parcel)补同库取消门禁；承运商的未知结果独立对账，不把此例当外部撤销。对照 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[死锁处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-deadlocks-handling.html)与 [8.0.46 事务测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/commit.test)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1eaa0dcbfe0ab9b7e753a742e4cfdf6133f42b80)。

OpenAI 托管 Debian 13 x86_64／CPython 3.12.16／PyMySQL 1.1.2 和 MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-shipment-line-allocation/verify.sh`，预取预验和最终冷下载通过，包括原最后一件竞争、重放、FK、¥28 对 ¥54。首行释放后注入异常，两行和原状态都留住。两方向都以 performance_schema 确认真实包裹行等待：取消赢，包裹 102 释放两原行各 1 件，交运见取消；交运开始赢，101 保持占用，取消见 HANDOFF_PENDING。旧取消及分配重放不多退，审计明细不删；有效包裹对照 3 件 ¥28 → 1 件 ¥10 → 新号重分配后 3 件 ¥28。不是实发、库存回补或退款；未验证生产授权、实际承运商和 WMS、进程强停、跨库及大负载。

35 场景、115 条标注、Skill 格式、Shell 与差异通过；区分取消本地分配、实际交运或原引用对账，未调用客户端。Docker 不可用，无镜像及 JAR；237 MiB 同轮预取包、上游测试副本、冷下载临时文件和 MySQL 实例已清，未动共享缓存；远端确认后移除独立检出。

## 2026-12-13 02:00（北京时间）· 包裹回包丢失后仍占用原订单行

同步 `39ae9c0`，核对首页、分册、场景、待办、Skill 和近次提交。01:00 例验证同库交运门禁，已有 SQLite＋回环例验证进程强停与查原号；两者此前没有与同库原行分配共同核对。本轮补[包裹回包丢失](scenarios/shipment-order-line-allocation.md#handoff-original-reference)，用真实数据库和回环 HTTP，合成承运协议。依据 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[MySQL 8.0.46 事务测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/commit.test)及 [CPython HTTPConnection](https://docs.python.org/3/library/http.client.html)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d912a29d25e4b1e3cc5ceeb02313e1afd7d5e97f)。

OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB TLS＋本机 HTTP。预取与冷下载 `sh labs/mysql-shipment-line-allocation/verify.sh` 均通过。数据库先保存原号及 2 件，合成 POST 创建后断开，另开连接读原号且不得换号，另一租户不发查询。三次真实 GET：404、HTTP 200 件数错、完全匹配；前两次取消都不释放，最终只记运单已创建且继续占用两件。总计实际 1 创建／3 查询；相同回执重放不改，不同运单不覆盖，原分配／取消争锁案例回归。未验真正承运商、外部交运、权限协议、跨主机／强停或渠道保证未建与撤销；不能把暂时 404 当未建。

35 场景、116 条标注、Skill 格式、Shell、差异均通过；区分原行余量、渠道查单和旧 SQLite 强停，未调用客户端。Docker 不可用，无镜像/JAR；237 MiB 同轮预取依赖、冷验证临时文件、测试库、回环服务及上游副本已清，未动共享缓存；远端确认后移除检出。

## 2026-12-13 03:00（北京时间）· 回调验签通过仍要核对订单

同步 `f486b58`，核对首页、支付组件与现有例程、场景、待办、Skill 和近期记录。原 EasySDK App 例验证出站签名，MySQL 例假设证据已验签；两者不覆盖正确签名的外部通知能否直接入账。复用 [EasySDK 官方 verifyNotify](https://github.com/alipay/alipay-easysdk/blob/master/APIDoc.md) 与原 MySQL 事务补[联合路径](scenarios/payment-notify-idempotency.md#signed-notify-order-match)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fafd6a3d7ca2ed15b27d3d47e8f0f733c83f860e)。

OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、EasySDK 2.2.3／Kernel 1.0.12、CPython 3.12.16／PyMySQL 1.1.2 和真实 MySQL 8.0.46 InnoDB 回环 TLS。预取实测及标准冷下载 `sh labs/mysql-payment-notify-idempotency/verify.sh --signed` 通过，原无参事务、回滚和并发回归亦通过。使用独立测试密钥签 Map；签后异额、错签名者拒绝，签名合法但应用、收款方、状态或精确分币不合格均停在入口。正确签名的 19.91 和另一商户订单实际拒于 MySQL，三个表仍全空，原通知键随后正确证据可用。19.90、原通知重投、19.9000 新通知最终 2 条通知、1 笔交易、1 条待履约，另一商户仍待付款。未接实际平台、HTTP Controller／表单解析、证书部署、回调应答或外部真实扣款／发货。

35 场景、117 条标注、Skill 格式、Shell、差异通过，区分已验签仍需对账、App Pay 出站和退款查询；未调用客户端。Docker 不可用，无基线改动；本轮 9 个预取与 9 个冷下载 JAR、约 245 MiB 预取包、上游 API 副本及隔离进程和临时库均清，无共享缓存清理，远端确认后移除检出。

## 2026-12-13 04:00（北京时间）· 首付补录后报表发布不倒退

**选题**　同步 main `142fcc8`，核对首页、MySQL InnoDB 组件、首付场景、影响日期实验和待办。同会员补录已可登记新旧日期，但还没验证旧报表后台任务晚返回能否盖掉新值；优先补现有首付链条，非再建同义场景。对照 [MySQL 8.0 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与[官方仓库事务实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/transaction.cc)。

**实测**　04:02 起；OpenAI 托管 Debian 13 x86_64、真实 MySQL 8.0.46、Python 3.12.16、PyMySQL 1.1.2、回环 TLS 和合成支付。`sh labs/mysql-first-payment-backfill/verify.sh --publish` 冷依赖/预取依赖均通过，原 `--impact` 与默认重算回归也通过。12 月 3 日商城首付 1→0、全站 2→1，12 月 1 日商城和全站各为 1；旧快照在新版本尚未发布时也被拒绝。模拟写行和指针后回滚均不可见；用 Performance Schema 验证两个真实发布者争根行，后到者返回已发布；原版本仍可读。未验证生产、真实 BI/调度、移除旧版、跨库或负载。

**入口与清理**　[场景](scenarios/first-payment-cohort.md#publish-generation)与[可运行示例](../labs/mysql-first-payment-backfill/README.md#publish-generation)已互链；Skill 格式、35 场景/118 个标注检索、相邻首付登记与跨来源口径人工区分、Shell 语法、Git 差异检查通过；未安装或调用实际用户客户端。测试实例、冷启动临时依赖和本轮独立预取的 237 MiB 均实测移除；JAR 基线无变化，Docker 不可用，未涉及镜像或共享缓存。已验证后非强制发布，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/78413e4574b4404b0999ace80b51c684ea2d8d58)。

## 2026-12-13 05:00（北京时间）· 支付宝第二笔部分退款接 MySQL 台账

**选题**　同步 main `6ce36c8`，查看首页、支付宝组件入口、部分退款场景、待办、既有 EasySDK 回环和 MySQL 台账：原来已分别实测，两者还没有覆盖同一笔证据怎样进入额度短事务。复用现有桩和任务状态机补这一步，不开新场景。对照 [EasySDK 2.2.3 官方 Common 客户端](https://github.com/alipay/alipay-easysdk/blob/v2.2.3/java/src/main/java/com/alipay/easysdk/payment/common/Client.java)、[退款累计金额](https://aipay.alipay.com/docs/subscribe/api-list/other-basic-interfaces/alipay-trade-refund.html)与[按原号查询单笔金额](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/api-list/alipay-trade-fastpay-refund-query.html)。

**实测**　OpenAI 托管 Debian 13 x86_64 / OpenJDK 21.0.13.1 / EasySDK 2.2.3、Kernel 1.0.12 / MySQL 8.0.46 回环 TLS / CPython 3.12.16、PyMySQL 1.1.2。`sh labs/mysql-partial-refund-budget/verify.sh --dispatch-alipay` 冷依赖与预取 MySQL 依赖均通过；原独立 EasySDK 九次交换和 MySQL `--dispatch-http` 回归通过。先设已有 ¥60 的合成记录，SDK 一次发送第二笔 ¥39.99，累计 ¥99.99 不记单笔；四次沿原号查，坏签名、回成首笔或差一分时始终占 3999 分且再退一分被拒；精确证据通过才记 3999 分，旧代数和回执重放不增记，最终成功仅 6000＋3999，两笔、占额 0。五次 SDK 出网请求只到本机桩并分别核验签名；无真实商户、外网网关、到账、线上网络/调度、跨币种或最终失败映射。

**入口、验证与清理**　[部分退款场景](scenarios/partial-refund-budget.md#dispatch-alipay) · [联调命令与证据](../labs/mysql-partial-refund-budget/README.md#dispatch-alipay)。Skill 格式、35 场景/119 个标注检索、相邻 App Pay 与转人工语义划分、Shell 语法、Git 差异检查通过，不等于实际客户端安装调用。测试实例、三次各 9 个验证用 JAR 和 237 MiB 本轮预取资源已删除；JAR 基线无变化，未使用 Docker 或碰共享缓存。非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/35ec56bb2073099013822283f429e6bc1836c390)。

## 2026-12-13 06:00（北京时间）· 同号发货 XLSX 并发上传

**选题**　同步 main `b7514b2`，核对首页、POI 组件、发货导入场景、回执测试及待办。先前覆盖提交后掉回包和只读查询，但生产常见的重复点击、换表和首份在提交前回滚尚未在两个真实 HTTP 请求下验证。近期主要维护 MySQL 业务和支付，本轮复用 POI 场景补真实入口竞争。对照 [POI 6.0.0 XSSF 官方测试](https://github.com/apache/poi/blob/REL_6_0_0/poi-ooxml/src/test/java/org/apache/poi/xssf/usermodel/TestXSSFWorkbook.java)、[工作簿官方示例](https://poi.apache.org/components/spreadsheet/quick-guide.html)及 [MySQL 8.0 插入与唯一键锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html)。

**实测**　OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Apache POI 6.0.0、Connector/J 8.4.0、真实 MySQL 8.0.46 InnoDB 回环 TLS、临时 JDK HTTP 服务。`sh labs/poi-shipment-literal-id/verify.sh --receipt` 冷依赖/预取 MySQL 均通过；`--mysql` 回归通过。三次竞争均观察回执主键记录真实锁等待，独立 GET 在提交前均为未查到且库没有可见行。首份提交后同业务内容（两份 XLSX 字节不同）都返 2/0；不同运单和明细的同号请求 409。首份提交前回滚时不绑定原内容，等待的有效文件提交 2/0，仅该文件的两行可见。每次只留下 1 个回执。没有并发压测、真实鉴权、Spring multipart 并发、大表、承运商写入或聚米联调。

**入口和清理**　[场景](scenarios/shipment-file-import.md#concurrent-upload-receipt)与[示例](../labs/poi-shipment-literal-id/README.md#concurrent-upload-receipt)从首页/POI 组件互链。Skill 格式、35 场景/120 标注检索、与按原号只读查询和承运商创建无回包的人工对照、Shell 语法、Git 差异检查通过；没有在实际客户端安装或调用。三轮各 13 个临时 JAR、生成的类文件和 XLSX 随独立临时目录清掉，独立预取约 237 MiB 已移除，测试实例已退出；未使用 Docker 或共享 Maven 缓存。非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/203861fc06cd7a8ca2bac2645799d7f6d7289451)。

## 2026-12-13 07:00（北京时间）· 下架事件发布确认没到

**选题**　同步 main `83c16c0`，核对首页、缓存和消息组件、库存场景、待办和原停机补投用例。Broker 停机收不到发布与 Broker 已收到但发布 Worker 没有确认不同；补已有主线的确认失败路径。对照 [JetStream 官方发布说明](https://docs.nats.io/learn/jetstream/publishing)、[nats.py 官方去重用例](https://github.com/nats-io/nats.py/blob/main/examples/docs/learn_jetstream_publishing_dedup.py)与 [Redis EVAL](https://redis.io/docs/latest/commands/eval/)。

**实测**　OpenAI 托管 Debian 13 x86_64 / CPython 3.12.16，真实 MySQL 8.0.46 + PyMySQL 1.1.2、NATS 2.15.3 + nats-py 2.13.0、Redis 7.4.12 + redis-py 5.2.1。`sh labs/mysql-redis-stock-view/verify.sh --jetstream-puback` 冷依赖、复用本轮私有依赖两次通过；原 `--jetstream` 停机和默认读侧也通过。独立测试连接收到真实 PubAck 而发布 Worker 未见，Stream 读回证明已写而 SQL 仍待发；3 秒内原 ID 复投返回原序号 1，窗口过后第二次下架的同一 ID 获得 3/4，Redis 报重放；后来旧在售消息序号 5 仍判旧。SKU 下架且库存 0，固定 TTL 无变化；数据库只记三条源事件已发，消费无未确认。未测 TCP 断链、集群切换、多发布 Worker 并发、生产或交易扣减。

**入口与清理**　[库存场景](scenarios/stock-display-out-of-order.md#jetstream-lost-puback) · [联调例程与核对](../labs/mysql-redis-stock-view/README.md#jetstream-lost-puback)。Skill 格式、35 场景/121 标注案例、人工区别发布/消费确认与下单扣减、Shell 语法及 Git 差异检查通过；未安装或调用实际用户客户端。三个真实服务均退出，冷下载、Redis 构建物、临时库与约 265 MiB 私有复用依赖均移除，JAR 基线不变，无 Docker 镜像或共享缓存变更。非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/222332b8fbb0db3a935a37847abec36abfe994ab)。

## 2026-12-13 08:00（北京时间）· 退款与佣金结转抢同一原付款

**选题**　同步 main `905fea0`，核对首页、MySQL、佣金场景、近期记录与待办。先前付款级净佣金调整和账户结转各自验证；同库中两者真正并发时，还需验证结转不会搬走旧净额或另一笔的待结算。复用两套事务示例，用原付款行串行而不另建场景。对照 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[事务提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)和 [MySQL 8.0.46 事务实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/transaction.cc)。

**验证**　托管 Debian 13 x86_64 / CPython 3.12.16 / 真实 InnoDB MySQL 8.0.46 回环 TLS / PyMySQL 1.1.2。`sh labs/mysql-commission-settlement/verify.sh --refund-release` 最终代码冷依赖和复用依赖均通过，原 `--refund-adjustment` 和默认账户结转回归通过。两个顺序分别观察到原付款主键锁等待：退款先走只转 198 分且同账户另一笔 1 分待结算；结转先走转 199 分，晚退款返回待核对且不改可提现余额。事务模拟失败回滚净额/流水/账户；同内容重放不变，净额 0 留回执但不造转账。未联调渠道支付、真实合同、提现、结转后追缴/持久化人工任务、跨库或大批量结算。

**入口和收尾**　[场景](scenarios/commission-settlement-replay.md#refund-release-race) · [例程](../labs/mysql-commission-settlement/README.md#refund-release-race)。Skill 格式、35 场景/122 个标注检索案例、人工区分支付退款预算与佣金、Shell 语法和 Git 差异检查通过；未安装或调用真实客户端。数据库实例、冷临时依赖与本轮 237 MiB 私有预取已删除；JAR 基线不变，未改镜像与共享缓存。已验证后非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/18dfcc148de97a6978bcb791731a8e96ef25f1bf)。

## 2026-12-13 09:00（北京时间）· 仓区配额旧版回收

**选题**　同步 main `e804291`，核对首页、InnoDB 组件、仓区配额、待办和发布例程。旧请求已能固定版本，但此前没说明实际删旧版前如何保护跨连接读取。小配置优先取齐在内存持有；需跨连接再使用版本引用，复用原仓区文档。对照 [MySQL 8.0 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[外键约束](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html)及 [8.0.46 InnoDB 实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)。

**实测**　托管 Debian 13 x86_64 / CPython 3.12.16 / MySQL 8.0.46 回环 TLS / PyMySQL 1.1.2。`sh labs/mysql-warehouse-quota-revision/verify.sh --retention` 冷依赖及私有复用依赖通过，原默认发布回归通过。新请求拿 18/24，跨连接的旧请求仍拿 12/30；关闭任一引用或取消关闭都不能删仍在用的旧版。最后一次关闭未提交时实际观察 MySQL 清理等待活动根行锁，提交后才删 v1。活动版本维持 18/24，已结束的尝试不能重新打开，缺引用不回退 80。未验证真实派单、异常退出核查、结束标记清理、过期释放策略、多库、只读副本或吞吐。

**入口、检索和清理**　[场景](scenarios/warehouse-quota-reload.md#retention) · [例程](../labs/mysql-warehouse-quota-revision/README.md#retention)。Skill 格式、35 场景/123 标注检索、人工区分仓配额与仓库存、脚本语法与 Git 差异检查通过；未安装或运行实际用户客户端。MySQL 测试实例、冷依赖和独立约 237 MiB 复用资源已删除；JAR 基线无变化、Docker 不可用、无镜像或共享缓存清理。验证后非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bb4b88b0cb06e21c5ef6d4a4a17d2c3fc33f996f)。

## 2026-12-13 10:00（北京时间）· 晚到报价影响哪些日末估值

**选题**　同步 main `8386943`，核对根入口、ClickHouse 卡价组件、日末/涨跌/精度场景和近期提交。单日估值已经验过，未留有界周期的两个正式对照版本；补报表不能只看 8 日变动，也不能覆盖下一笔独立报价。复用单日 SQL 而不另建场景。参考 [ClickHouse argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax)、[MergeTree](https://clickhouse.com/docs/engines/table-engines/mergetree-family/mergetree)及 [22.8.5.29 官方版本](https://github.com/ClickHouse/ClickHouse/tree/v22.8.5.29-lts)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、真实 ClickHouse 22.8.5.29 单节点回环 HTTP。`sh labs/clickhouse-card-closing-price/verify.sh --snapshot` 冷下载、独立 SHA-512 缓存均通过；默认单日回归通过。五卡六天两版分别落 30 行，原版完整保留，同版号在单写者例程中拒绝再写。卡 1 补录使 8–10 日从 12.3499 到 11.5000；11 日北京零点的 99 不动。卡 4 同价、报价身份变了也列入差异；更旧的卡 5 不影响，真实 0 和未知明确分开。接收截止前后 1 毫秒的区分有断言。不是大批量增量定位、并发发布、分布式表、真实报表/行情或 BI 联调。

**入口与清理**　[场景](scenarios/card-price-as-of-day.md#late-quote-snapshot) · [版本表、差异与运行](../labs/clickhouse-card-closing-price/README.md#late-quote-snapshot)。Skill 格式、35 场景/124 标注、人工区分卡价日末、涨跌与扩列、Shell 语法与 Git 差异检查通过；未在用户客户端安装。ClickHouse 实例、冷依赖、单独约 238 MiB 缓存、临时解包与表数据已移除；未产生 JAR，无 Docker 镜像或共享缓存变更。已验证后非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/be1bede497a036f42b6226f9c28b9dc7cfe1d5e6)。

## 2026-12-13 11:00（北京时间）· 箱子发布、奖品查询和写入的事务边界

**选题**　同步 main `ba81d5d`，核对首页、Spring 事务工具、检索入口、受检异常和重试例程。已有示例没覆盖接口方法上的传播标注、自调用或另一个数据库事务为什么看不见本次编辑，且受检异常不等同这类失败。新增独立业务场景；用合成表验证，没读取生产。对照 [Spring 5.3.31 事务标注](https://docs.spring.io/spring-framework/docs/5.3.31/reference/html/data-access.html#transaction-declarative-annotations)、[同版本官方测试](https://github.com/spring-projects/spring-framework/blob/v5.3.31/spring-tx/src/test/java/org/springframework/transaction/annotation/AnnotationTransactionInterceptorTests.java)及 [MySQL 一致非锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

**实测**　OpenAI 托管 Debian 13 x86_64 / OpenJDK 21.0.13.1 / Spring Framework 5.3.31 / Connector/J 8.4.0 / MySQL 8.0.46 回环 TLS（READ COMMITTED 外层，普通读）。`sh labs/spring-mysql-box-gift-transaction/verify.sh` 最终代码冷依赖及 SHA-256 校验的私有预取依赖均通过；第一次运行发现 JDK 代理无法返回非公开测试类型，修正后重跑。真实 JDK 和类代理都解析接口上的事务注解；用 `CONNECTION_ID()` 验证 `REQUIRES_NEW` 走另一连接、见 v1，和外层同连接的 `REQUIRED`、`this` 自调用见 v2。发布失败后箱子回到 v1，独立写的记录分别留 1 条，参与或自调用的都回滚。没有 MyBatis-Plus、线上接口、Boot 默认、AspectJ、外层锁竞争、连接池或生产数据验证。

**入口、检索与清理**　[场景](scenarios/box-gift-transaction-boundary.md) · [例程与依赖](../labs/spring-mysql-box-gift-transaction/README.md)。Skill 格式、36 场景/125 标注检索、人工对照埋点箱子和受检异常、脚本语法与 Git 差异检查通过；未装实际用户客户端。测试 MySQL 和冷/暖/失败运行的临时 JAR、类文件及私有约 244 MiB 预取资源已清，未改镜像或共享 Maven 缓存。验证后非强制更新 main，[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83d1656c2da920f16ffa67dc00680e3ce9e404e5)。

## 2026-12-13 12:00（北京时间）· Canal 位点备份校验通过才恢复

**选题与接入**　同源用旧位点补漏已有实测，缺少备份缺失、截断或来源不符时的启动门槛。沿用[发货事件场景](scenarios/shipment-outbox-event.md#restore-canal-cursor)和[恢复前校验例程](../labs/canal-rocketmq-shipment-replay/README.md#source-guarded-meta)：离线留独立清单，恢复前核对摘要、JSON 坐标、源 UUID 与文件范围；只把已验证的原字节放入新目录。关联了组件目录、待办和 Skill 检索。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7c2c950954ecadddda7ff4da61e879976712de65)

**官方依据**　[Canal 1.1.8 文件位点读写](https://github.com/alibaba/canal/blob/canal-1.1.8/meta/src/main/java/com/alibaba/otter/canal/meta/FileMixedMetaManager.java)、[起点选择](https://github.com/alibaba/canal/blob/canal-1.1.8/parse/src/main/java/com/alibaba/otter/canal/parse/inbound/mysql/MysqlEventParser.java)和 [MySQL 日志列表](https://dev.mysql.com/doc/refman/8.0/en/show-binary-logs.html)。文件存在和偏移未超长都不替代事件范围核对。

**真实联调**　托管 Debian 13 x86_64 的仅回环环境，OpenJDK 21.0.13.1、CPython 3.12.16、MySQL 8.0.46 ROW/FULL、Canal Server 1.1.8、RocketMQ 5.3.4 Remoting、SQLite JDBC 3.51.2.0。运行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-guarded-meta` 和原 `--source-restore-meta`，两条通过。故意从空目录启动后，源 5 笔 26 件而目标 4 笔 20 件；缺失、摘要不符、摘要匹配但 JSON 无效的对照、UUID 不符均未写恢复文件、未建立新复制连接、目标不变。可信备份从 `binlog.000001:2312` 补入 6 件；已经入账的 8 件从同源坐标 2866 再次到达（队列偏移 1、3），只记一次；独立核对全部 ID 和 9 件结束标记，两端均 6 笔 35 件。拒绝是示例的检查逻辑，不是 Canal 原生损坏处理；未真换源、未删源日志、未触及 GTID、TSDB/PVC、云 ONS 或生产发货。

**Skill 与清理**　索引 36 场景、126 个检索样本以及 Skill 格式、Shell 语法和 Git 差异均通过。演练区分备份损坏、只收到新消息和 Broker 已有事件；隔离检出的 Codex 原生发现对照为未链接不发现、项目级链接后发现，未调用模型或用户客户端。开始前仓库无 JAR、云环境没有 Docker；额外创建的命名空间回环未启用，首个尝试在 MySQL 初始化阶段停止，改用云环境既有的仅回环隔离再实测。成功及失败的测试进程、解包文件和运行目录均清理；另清理本轮约 551 MiB 的预取发行包、依赖与 166 个 JAR，不清共享缓存或镜像。推送以实际远端核对为准，临时检出和锁在核对后释放。

## 2026-12-13 13:00（北京时间）· 积分到账但领奖没收到回包

**选题与接入**　[循环任务领奖](scenarios/repeatable-reward-claim.md#external-result-unknown)原有同库领奖及作废验证，没有覆盖独立积分服务已提交、领奖端却不确定的场景。新增[回环例程](../labs/mysql-repeatable-reward-claim/README.md#external-result-unknown)：服务端冻结轮次、应发积分和操作号；发放前提交待核对意图，不在数据库事务里等 HTTP；核对原号、会员、任务、轮次和积分正确才推进。参照 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[授权语句](https://dev.mysql.com/doc/refman/8.0/en/grant.html)和 [CPython HTTP 响应前断开](https://docs.python.org/3.12/library/http.client.html#http.client.RemoteDisconnected)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6a655fb0b8f533840f11ae4758bbd0de78574bdd)

**真实联调**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB 与回环 HTTP。领奖与积分使用一个隔离实例的两个 schema 和独立登录，双方跨 schema 读真实报 1142。执行 `sh labs/mysql-repeatable-reward-claim/verify.sh --external`，冷下载和预取运行均通过；原默认路径和 `--void` 回归通过。原 POST 提交 5 分后在响应前断开；查原号 404、回 6 分、或在本地落两处后回滚，仍停在 110/10 且独立积分保持 5。确认正确后只推进到 110/20，旧回执不再推进；确实发起下一轮独立操作后才增加 10 分至总计 15，显示 110/30。原操作只出现一次 POST。404 和错回执为合成服务对照；未验证实际积分服务、分实例数据库、强停、并行 Worker、补发或扣回。

**Skill 与清理**　目录 36 场景、127 个检索样本，格式／Shell／Git 检查通过；辨别外部发放回包、同库作废与进度重投。临时克隆原生 Codex 项目发现正反对照通过，无模型调用与用户客户端改动。启动前无 JAR、Docker 不可用；全部回环 HTTP/数据库和本轮初始化目录、预取与冷跑两套独立依赖和发行包（各约 237 MiB）已清理，不改共享缓存或镜像。以实际远端核对为准，核对后释放临时检出和锁。

## 2026-12-13 14:00（北京时间）· Maven Central 限流时从 Apache 归档取相同发行包

**选题与接入**　上轮 main 的 [Java CI](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/49069840351/job/150940590744) 在 Bootstrap pinned Maven 收到三次 HTTP 429，依赖缓存已恢复、Verify 尚未开始。优先修重复出现的手册验收阻塞，不重试项目代码或测试。限定标准 Central 的 Maven 3 发布包最终仍 429 才回退；Apache Archive 不换版本和 SHA-256。[场景](scenarios/java-ci-maven-bootstrap.md#central-429-archive) · [可运行教程](../labs/maven-wrapper-bootstrap/README.md#central-429-archive) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d68bb223e9e9568627ac76aefb07144c007a35ff)。依据 [Apache 归档目录](https://archive.apache.org/dist/maven/maven-3/3.9.11/binaries/)与 [curl 重试语义](https://curl.se/docs/manpage.html#--retry)。

**实际验证**　托管 Debian 13 x86_64、OpenJDK 21.0.13.1、CPython 3.12.16、curl 8.14.1、Maven 3.9.11、Wrapper 3.3.4。实际从 Central、Apache Archive 下载 ZIP，各自匹配 Wrapper 的同一 SHA-256；正式 CI bootstrap 命令在云端成功启动 Maven。用官方归档 ZIP 运行 `python3 -B labs/maven-wrapper-bootstrap/verify_ci.py PATH_TO_ZIP`：回环映射中真实 curl 按次得到 Central 429×3、归档 200，随后真正启动 Maven；归档错误摘要或再 429×2 无可执行路径，Central 404／坏摘要和自定义镜像 429 都不回退。503／缺摘要及坏 POM 回归通过；`verify.py PATH_TO_ZIP` 冷热 Wrapper 对照也通过。云端独立仓库的完整项目 `mvn -B verify` 已越过 bootstrap，但在拉 Spring Boot 父 POM 时 Java 解析 Central 域名失败，未运行 Java 测试。云端回环复现与下载验证不等于托管 runner 当次真的命中归档，推送后的状态另查 Actions。

**Skill 与清理**　36 场景、128 检索样本、格式、Shell 和 Git 校验通过；演练区分发行包 429、POM 及测试。临时克隆的原生发现正负对照通过，未开模型对话、未触及用户客户端。Docker 不可用，开始前无 JAR；已清理回环端点、临时解包和本轮依赖、下载及测试文件，另清理约 41 MiB 的预取 ZIP／临时目录（含 52 个 Maven 解包 JAR），不改共享缓存或镜像。远端核对后清临时检出并释放锁。

## 2026-12-13 15:00（北京时间）· 同时发布时 REQUIRES_NEW 等不到连接

**选题与接入**　早前箱子发布场景已验 Spring 代理、不同连接和读可见性，未验并发池耗尽。补 [场景分支](scenarios/box-gift-transaction-boundary.md#pool-acquisition)与[连接池对照](../labs/spring-mysql-box-gift-transaction/README.md#pool-acquisition)：先按业务区分原子关联与独立审计；同池有限量的并发外层可能把内层资源全占满，先分辨 Hikari 等待与数据库 SQL/行锁等待，不调大锁超时来处理取连接。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3e6f0de25e5c912331d90708ecdd14def92014a7) · [Spring 事务传播](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/tx-propagation.html) · [HikariCP 池容量](https://github.com/brettwooldridge/HikariCP/wiki/About-Pool-Sizing)。

**真实联调**　托管 Debian 13 x86_64，JDK 21.0.13.1、CPython 3.12.16、Spring 5.3.31、HikariCP 6.3.3、SLF4J API 2.0.17、Connector/J 8.4.0、MySQL 8.0.46 InnoDB 回环 TLS。执行 `sh labs/spring-mysql-box-gift-transaction/verify.sh --pool` 验证两个外层都拿到连接后才尝试内层：池 2＋`REQUIRES_NEW` 实见活跃 2／空闲 0／等待 2，两次取连接超时，内层代码进入 0；同池 2＋`REQUIRED` 复用各自连接，读 v2、审计随外层回滚；池 3＋`REQUIRES_NEW` 轮用同一条余量连接，都读 v1，只保留独立审计两条。独立 MySQL 查六个箱子都还是 v1，池借用归零；原无池两类代理命令也回归。仅固定单层并发，独立写不使用会依赖外层锁的外键；未验证生产容量、数据库锁冲突、Boot 默认行为、真实接口或多数据源。

**Skill 与清理**　36 场景、129 检索样本、Skill 格式、Shell 与 Git 检查通过；检索演练区分取连接超时、旧版读取／自调用与数据库锁。独立克隆 Codex 项目发现正负对照通过，未调用模型或用户客户端。开始前无 JAR、Docker 不可用；真实隔离实例、JVM、临时 JAR、编译产物、信任库和下载目录（额外预取约 245 MiB、11 个 JAR；三次实验分别暂存 11、11、9 个 JAR）均按作用域移除，未动共享缓存或镜像；检出和锁提交核对后释放。

## 2026-12-13 16:00（北京时间）· 旧 Redis RDB 恢复后库存不回到可售

**选题与接入**　已有库存版本守卫、TTL 与 Broker 恢复实测，但 Redis 自己从旧快照加载时，库存值与比较版本可能一起回退。新增 [库存场景分支](scenarios/stock-display-out-of-order.md#rdb-old-stock-recovery)和 [双组件复现](../labs/mysql-redis-stock-view/README.md#rdb-old-stock-recovery)：受控恢复不直接放旧读路径，用 Redis 外的权威代号切换前缀，冷键由 MySQL 回填。旧代保留自然到期。参照 [Redis RDB 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)、[SHUTDOWN](https://redis.io/docs/latest/commands/shutdown/)和 [PEXPIRETIME](https://redis.io/docs/latest/commands/pexpiretime/)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a6c5275eaa0f1122b8fbf1fa37e6dd8c9ff2e34d)

**真实联调**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、redis-py 5.2.1、MySQL 8.0.46 InnoDB TLS、Redis 7.4.12。跑 `sh labs/mysql-redis-stock-view/verify.sh --rdb-recovery`（预取及直接下载编译）并回归原默认流程。实际保存旧 RDB，随后两端都推进下架，Redis 不存盘退出；新进程从校验过的同一旧 RDB 加载，仍未过期的键回到可售 3、绝对到期时刻不变，MySQL 一直下架。MySQL 代号提交为 2 后拒绝旧读者；旧任务可以把旧命名空间写成 5 件，新命名空间冷键不由事件建立；从权威主库回填后显示下架、旧事件判旧。真正重新上架 2 件后新前缀正确变化；无全局删除。未验在线多进程放量屏障、自动故障转移、AOF、Broker 或生产交易，成立前提是 MySQL 事实及代号未回退。

**Skill 与清理**　36 场景、130 个检索样本，Skill 格式、Shell、Git 与相似场景（旧 RDB、漏下架、迟到库存）均核对；隔离克隆的原生发现检查正反通过，无模型调用或用户端访问。基线零 JAR、Docker 不可用；清理实际 Redis、MySQL 进程、RDB 快照、下载、编译与一次性运行目录（另有预取约 284 MiB），未触及共享 Maven 缓存或镜像。远端提交核对后移除一次性检出并释放锁。

## 2026-12-13 17:00（北京时间）· 游客零价、会员真零与盲盒列表排序

**选题与接入**　已有指定商品券的结算门槛和核销事务，未覆盖浏览列表把无券当零价，以及排序与显示各算一次。新增[访客价格视图](scenarios/box-list-price-view.md)、组件入口和[可运行例程](../labs/jdk-box-list-pricing/README.md)；产品若不要求个性排序，可以只公开价分页，否则先得到完整候选的有效价再全局排序。列表不能代替提交时的规则校验或核销。依据 [JDK 21 BigDecimal](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html) 与 [Comparator](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Comparator.html)。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/545af2789df29c44b211a61e75ce234fdf0db9f3)

**实测**　托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1。运行 `java labs/jdk-box-list-pricing/BoxListPricing.java`：对照游客字段 0 与排序 10.50 分裂；新路径输出游客 ¥10.50 排在两个 ¥10 后，会员 ¥9／真免费 ¥0.00 排在两个 ¥10 前；即将开放 ¥1 仍排在可售后，同价 ID 稳定。切换会员、无券和退出复用同一份目录，不复用私有结果；贵券或平价不覆盖，查券错误和非法金额不变成无券。故意改为按公开价排序的临时副本出现预期断言失败。目录和券输入均为合成数据；未验真实券规则、浏览器、HTTP、数据库分页、缓存、库存或支付。

**Skill 与清理**　37 场景、132 个检索样本及格式、Git 检查通过，演练分别命中列表展示与结算门槛；临时克隆原生 Codex 发现正负对照通过，无模型调用或用户客户端访问。启动前零 JAR、Docker 不可用；无新增 JAR、镜像或磁盘上的编译类，已删除负例副本、临时发现链接和运行目录；不改共享缓存。远端核对后移除一次性检出并释放锁。

## 2026-12-13 18:00（北京时间）· 同一地址的会员价与退出后重新请求

**选题**　17:00 的 Java 价格视图已验 DTO，尚未验证登录态切换后的响应头与实际响应体。沿同一场景推进一层，避免只有排序断言就宣称页面不会沿用会员价。推荐当前 URL 有个人价格时，游客和会员均明确 `private, no-store`，边缘服务不共享整份列表，退出端清除旧状态；若历史已缓存需单独处理，公开与个性报价拆端点是候选。[场景](scenarios/box-list-price-view.md#http-personalized-response) · [例程](../labs/jdk-box-list-pricing/README.md#http-personalized-response) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a511122f55c7999aca14f2978f264faf3ed302fb) · [RFC 9111](https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2)。

**实测**　托管 Debian 13.7 x86_64，OpenJDK 21.0.13.1。运行 `sh labs/jdk-box-list-pricing/verify-http.sh`，实际 JDK HttpServer/HttpClient 回环，两个客户端同 URL 共七次请求：游客 ¥10.50、会员 A ¥9、会员 B ¥0；A 带旧验证标记仍拿完整会员响应；撤销 A 后旧 Cookie 和旧标记得到新的游客响应，清 Cookie 同样，B 仍是免费。全部 200、JSON、`private, no-store`、无 ETag，价格、来源和顺序逐次断言。把服务端头换成 `public, max-age=60` 的临时副本实际失败。旧 Java DTO 回归通过；身份、券和目录为夹具，不含真实登录接口、缓存实现或旧缓存清除、数据库、支付及生产环境。

**Skill 与清理**　37 场景、133 个检索样本；核对响应泄漏、列表错价和结算门槛的不同入口。格式、Shell、Git、原生 Codex 项目发现正反对照通过，未调用模型或用户客户端。基线零 JAR、Docker 不可用；回环实例已结束，独立 class 目录、负例副本和发现链接已清，无镜像或共享缓存改动。远端核对后清理一次性检出并释放锁。

## 2026-12-13 19:00（北京时间）· 先按会员看到的价格排序，再分页

**选题**　17/18 点已分别验证 Java DTO 和 HTTP 响应，仍缺强相关的数据库分页。补 [MySQL 方案](scenarios/box-list-price-view.md#mysql-price-page) 和 [回环例程](../labs/mysql-box-price-page/README.md)：若可信有效报价同库，先排完整候选再截断，以状态、有效价和 ID 续页；公开价排序仍是用户间共享列表的简化取法。真实账号及游标签发规则不进夹具。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/45d2cc1d8ca0e0d34614beecbe60fc4f168175d4) · [MySQL LIMIT](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

**实测**　托管 Debian 13.7 x86_64，CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。预取和直接下载两次 `sh labs/mysql-box-price-page/verify.sh` 均通过。先按公开价截出 21/31，之后改价仍错；正确会员首屏 11（¥9）/21。另一个会员见真实免费、贵券不覆盖，隐藏免费箱不入列；同价用 ID 拆页、运营状态优先。固定短读事务得到 11/21、31/41、51。另一连接把已露出的 11 降级排序、把未露出的 41 提前：实时旧游标重复 11 且漏 41；重刷为 41/21。未验 HTTP 签名游标、账号鉴权、护栏、持久报价快照、大表、实际活动或把 SQL 接入先前 Java/HTTP 例程。

**Skill 与清理**　37 场景、134 问法；格式、Shell、Git、Java DTO／回环回归、原生发现正反均通过，分别检索显示、HTTP 退出价格、分页和结算。未调用模型/用户客户端。基线零 JAR、Docker 不可用；失败预跑、修正后及冷跑实例均退出，删除两套独立下载/解包（预取约 237 MiB）、运行目录和临时类，不动缓存/镜像。核对远端后删除一次性检出并释锁。

## 2026-12-13 20:00（北京时间）· 会员价更新后拒绝旧游标，不跨请求持事务

**选题**　上一轮已经实证改价后旧游标重复和漏行，本轮补可采用的处理：报价与列表代号同事务提交，Java JDBC 在短只读 RR 快照中读代号和有效价行，不匹配返回重刷且无数据；不是为旧报价保留固定视图。[场景](scenarios/box-list-price-view.md#versioned-price-cursor) · [例程](../labs/mysql-box-price-page/README.md#versioned-price-cursor) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6f6e24d1977a9b6ff499964a211cd18f90bd716a) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。

**实测**　托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、Connector/J 8.4.0 与真实 MySQL 8.0.46 InnoDB 回环 TLS；执行 `sh labs/mysql-box-price-page/verify.sh --versioned-jdbc`，预取与冷跑通过。独立写连接在读到 v1 后提交 v2：同请求仍读 v1 的 31/41（41 ¥15），下个请求返回 RESTART、零行，刷新 41/21。READ COMMITTED 对照在读 v2 后提交 v3，版本仍 v2、行已 v3，41 重复；新 RR 请求拒绝旧游标，刷新 11/21。写回滚不改代号及报价，非原会员/游客不能执行该内部游标。无 HTTP 游标签发、真实身份、缓存/报价服务或实际负载，活目录及券资格的所有写路径仍需按项目接入。

**Skill 与清理**　37 场景、135 问法；目录、格式、Shell、Git、原生发现正反和原分页回归均通过。未调用模型或用户客户端。临时 MySQL、下载/解包（预取约 237 MiB 另有冷跑）、两个独立 Connector/J JAR 与信任库、临时发现安装均清理；零 JAR 基线、Docker 不可用，未动共享缓存或镜像；远端核对后释放一轮检出与锁。

## 2026-12-13 21:00（北京时间）· 首页埋点重投不被旧快照误判冲突

**选题**　现有 MySQL 埋点例程在唯一键冲突后用普通 SELECT 对照。在独立 RR 重投事务已经建立旧快照时，唯一键检测到新提交的原事件，普通读取不到，原样重投被误报冲突；数据虽没有重复，但接口应答不成立。只在事件重复分支改成按原主键当前读，不改报表算法。[场景](scenarios/visit-pv-uv.md#retry-current-read) · [例程](../labs/mysql-visit-pv-uv/README.md#retry-current-read) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7e9c32efcecab7b3429611ad40397a4e5f216812) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

**实测**　托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-visit-pv-uv/verify.sh`：先在原代码复现同事件返回 CONFLICT；修正后获 REPLAY，切会员 777 返回 CONFLICT，普通读仍维持旧快照。库内保留一条匿名新增，HOME 总次数 8→9、游客 3→4、登录次数 5 和登录人数 3 不变。现有日界、空日、跨天人数和页面回归通过。未实测 BI、采集服务、ClickHouse、Broker 或生产保留窗口，不是把普通报表读改成锁读。

**Skill 与清理**　37 场景、136 检索样本，区分事件重投、点击名称合并和登录人数去重；格式、Git、原生发现正反对照通过，无模型调用。冷跑与预取均清理本轮专用实例、数据目录和下载（预取约 237 MiB），基线零 JAR、无 Docker，无共享依赖或镜像改动。远端核对后清一次性检出和锁。

## 2026-12-13 22:00（北京时间）· 注册消息带两行，首张已提交后重投补第二张

**选题**　已有 Canal→RocketMQ 路由和发货消费实测，未覆盖 Flat JSON 多行注册与券资产的防重。补 [业务场景](scenarios/signup-coupon-cdc.md) 和 [联调例程](../labs/canal-rocketmq-shipment-replay/README.md#signup-coupon-retry)：先校验整条记录、精确读字符串 ID，再逐行按活动＋会员提交；第一张已保存时整条重投能补齐，不能用 Broker 消息 ID 替代业务键。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f0ac4c944cb76169d85219db3de33bdcc95de60b) · [Canal Developer Guide](https://github.com/alibaba/canal/wiki/Developer-Guide-en) · [RocketMQ retry](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。

**实测**　托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、MySQL 8.0.46 InnoDB、Canal 1.1.8、RocketMQ 5.3.4、Connector/J 8.4.0。冷跑和预取均执行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-signup-coupons`；一条真实 Flat JSON 的 `data` 确认两个不同的大整数文本行，首张持久化后返回 RECONSUME_LATER，实际 Broker reconsumeTimes=1 重投原内容，补 1 张；新消息重送相同内容再增 0。独立 SQL 核对券表正好两张、原注册回滚不发券；原路由模式回归 PASS。非 Spring/Hutool 适配器、云 ONS、生产券/历史数据、坏消息治理、消费确认丢失或容灾联调。

**Skill 与清理**　38 场景、137 问法，区分注册发券、优惠门槛和关单退券；格式、Shell、Git 与原生发现正反对照通过，未调用模型或用户端。所有本轮 MySQL/Canal/Broker/客户端已停，移除测试信任库、下载和解包（预取约 553 MiB、167 个 JAR，另有各次独立运行解包），不清共享缓存，不动镜像；Docker 不可用、基线零 JAR。远端核对后移除一次性检出和锁。

## 2026-12-13 23:00（北京时间）· 注册消息第二行越界，不发半批券

**选题**　22 点已验合法多行、首张已提交时的暂时故障和重投；不同的是永久坏行必须在任何发券前拒绝，且可跟踪。补[坏消息分支](scenarios/signup-coupon-cdc.md#signup-coupon-invalid-row)和[真实死信核验](../labs/canal-rocketmq-shipment-replay/README.md#signup-coupon-invalid-row)，整条预校验、限次后的死信；业务隔离记录、告警和审阅后补发是待验证接法。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eb1f7edf9f6c686291d7d1d7762917003a6c2e05) · [RocketMQ 消费重试](https://rocketmq.apache.org/docs/featureBehavior/10consumerretrypolicy/)。

**实测**　托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、Canal 1.1.8、RocketMQ 5.3.4、Connector/J 8.4.0、MySQL 8.0.46 InnoDB 回环。两次使用校验过的预取发行包执行 `sh labs/canal-rocketmq-shipment-replay/verify.sh --source-signup-coupons`。真实 Canal 注册成功链路仍首发 1、重投补 1、新消息重送增 0。另直接向 Broker 发送合成坏包，第一行是未发过的合法会员，第二行超过有符号 Long；实际初投与重试计数 0/1 均拒绝，独立观察者读真实死信并比对字节一致，发券库仍两张。仅在独立 Broker 为观察开启可读死信；坏包不是 Canal/MySQL BIGINT 输出，不包括 Spring/ONS、坏包修复后人工重放、线上权限、持久期或告警。

**Skill 与清理**　38 场景、138 问法，区分合法消息暂错补发与坏包零写入；格式、Git、原生项目发现正反通过，无模型或用户端调用。所有本轮 DB、Canal、Broker 和客户端已停，清理信任库、运行目录、JAR 和解包（预取约 551 MiB、166 个 JAR，另有每次独立运行的解包），Docker 不可用、基线零 JAR；未动共享缓存或镜像。远端核对后移除一次性检出并释放锁。

## 2026-12-14 00:00（北京时间）· 首笔支付确认为无效后重算首付

**选题**　已有更早补录和报表发布，未处理无效原记录导致的首付后移或消失。补[撤销分支](scenarios/first-payment-cohort.md#void-first-fact)及[实测例程](../labs/mysql-first-payment-backfill/README.md#void-first-fact)，原始支付不改写，持同一会员锁登记撤销并重算全站和原品类首付、新旧受影响日。输入仅限已确认无效，不把正常退款默认当作从未支付。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/be429ffd4a4d4756b628399ecc8b15c42816599a) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

**实测**　托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-first-payment-backfill/verify.sh --void`（预取及冷跑）：同日两笔撤一笔不移位；撤第二笔，全站 1 日→2 日、商城 1 日→3 日，旧商城日归零，旧全站日因另一会员仍为 1。撤最后合格事实后对应首付消失并输出旧日零；另一连接检查事务未提交及回滚不可见。错会员/错付款/另号重复撤拒绝，原更正重试和原支付重放不复活，原支付五行保留。原补录/发布隔离例程回归通过；不等同真实退款、BI、跨库或历史时点重放。

**Skill 与清理**　38 场景、139 问法，区分补录、事实作废和退款；格式、Shell、Git 与原生发现正反对照通过，无模型或用户端调用。预取约 237 MiB 和独立冷跑下载、隔离数据和所有临时 MySQL 均已清理，零 JAR 基线、Docker 不可用，未触及镜像和共享缓存。远端核对后移除临时检出并释放锁。

## 2026-12-14 01:00（北京时间）· 补录和撤销同一个会员，不按最后提交覆盖

**选题**　0 点已验确认无效的支付作废后首付后移或归零，上一版只分开验补录和撤销。本轮补[两种竞争顺序](scenarios/first-payment-cohort.md#append-void-interleave)：同一会员先持一把锁，再算有效历史；影响日按实际范围求并集并重算，不能把日志行数当增量。[例程](../labs/mysql-first-payment-backfill/README.md#append-void-interleave) · [提交](https://github.com/mengxiangsama/middleware-component-lab/commit/24aee850754490489164baf10401fc4e205ad9ad) · [MySQL 锁等待](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)。

**实测**　托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。预取和冷跑 `sh labs/mysql-first-payment-backfill/verify.sh --void`：旧商城 1 日、抽赏 4 日，并发撤销 1 日并补录商城 2 日。第三连接实际看到两种顺序都在同一会员锁等待、未提交的状态和重算记录不可见。先撤销会经过全站 4 日并登记旧/新日；先补录时旧首付仍是 1 日，随后作废才登记 1/2 日；两种最后全站/商城 2 日、抽赏 4 日，独立全历史查询一致，重复请求不多登记。旧补录竞争回归也通过。不含 BI/跨库、事件历史完整性、正式退款规则或调度消费。

**Skill 与清理**　38 场景、140 问法；格式、Git 与原生项目发现正反通过，无模型或用户端。精确清理临时 MySQL、预取 237 MiB 及冷跑包和运行路径；基线零 JAR、Docker 不可用，没动共享缓存或已有镜像。远端核对后删除一次性检出并释放锁。

## 2026-12-14 02:00（北京时间）· 优惠券排队期间到期

**选题与接入**　02:03 开始。本轮从首付统计切回商城结算。已有限品券版本、改价、并发核销和关单退券，但没有验证同一张券锁等待跨过有效期。业务若以占券决定为准，在同库事务里先按买家及结算标识尝试回放原单，锁住购物车、规则及用户券后复算，再用下一条条件 UPDATE 按数据库时间占券并建单。[限品优惠券](scenarios/coupon-scoped-threshold.md) · [命令与接入](../labs/mysql-coupon-scope/README.md#coupon-expiry-lock) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/18b67941b633d91cf0d3bd8ad9fd0a8e34836c3c)。官方依据：[时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_now)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[8.0.46 时间函数测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/func_time.test)。

**实测**　OpenAI 托管 Debian 13.7 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community 8.0.46 InnoDB TCP/TLS。真实主键等待由第三连接观察，两组均确认开始等待时未到期，释放前已到期。直接带时间的 UPDATE 仍写出 ¥85 订单；先锁再启动 UPDATE 为零订单、零占用。提前通过、故障回滚、原单到期后 ¥85 回放、异参冲突均验证；另用隔离连接固定 SQL 时钟核对等值及早一微秒。独立发行包复用、冷下载的 `sh labs/mysql-coupon-scope/verify.sh --coupon-expiry` 均通过；`--redeem` 回归通过。不等于已验提交时/支付时有效、多个服务、真实业务或性能。

**Skill 与清理**　目录 38 场景 / 141 问法、Skill 格式、原生 Codex 临时项目有/无入口、差异与 shell 检查通过。人工沿结算问法到有效期例程，区分同库退券、运营改版本；未发起模型调用或安装到用户客户端。测试 MySQL 均退出，冷下载由脚本清除，本轮预取的约 237 MiB 解包、驱动及独立运行目录已删除。无新增 JAR、Docker 不可用无镜像，不动共享 Maven 缓存；待远端核对后删除一次性检出。

## 2026-12-14 03:00（北京时间）· 发货异步导出撤权后不交付旧文件

**选题与接入**　03:03 开始。原场景覆盖 SQL 空表、绑定及空授权参数，但未验证异步任务排队到生成期间权限可能变化。新增[同库授权代号与私有产物](scenarios/shipment-export-filter.md#export-grant-epoch)：登记存原代号，生成按同租户与店铺，发布持授权根行重验，下载在主库一条新语句核对申请人与同代。短同步和对象存储只列为条件选项。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/55f23be70a8225319afd04a545bd9857f085c93f) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 实现](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/storage/innobase) · [CPython HTTP](https://docs.python.org/3.12/library/http.server.html)。

**实测**　OpenAI 托管 Debian 13.7 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community 8.0.46 InnoDB / TCP/TLS，与回环 HTTP 组合。有效店铺 101、105；另租户同编号店铺 204、同租户他人无字节、有权空店为 200 表头。第三连接观察到发布实际等授权行锁；撤权提交后待发 BLOB 为空，之前文件仍存但新 HTTP 404 且无附件，重新授权不复活旧任务、同版重复发布不改产物，新任务可下载。复用独立包和冷下载的 `sh labs/mysql-shipment-header-page/verify.sh --export-grant` 均通过；旧 `--export-scope` 回归通过。用测试身份及合成数据，未接实际鉴权、Excel、外部存储、队列或已开始的下载传输。

**Skill 与清理**　38 场景 / 142 问法，人工区分权限撤销、筛选零行与上传回执，格式、索引、脚本及临时项目原生发现正反通过，无模型或用户客户端调用。临时 HTTP 及 MySQL 已停，预取约 237 MiB、冷跑解包、驱动和运行目录已删除，基线零 JAR、无 Docker 镜像，不动共享缓存；待远端核对后移除临时检出。

## 2026-12-14 04:00（北京时间）· Redis 接管空批仍有下一页

**选题**　从结算与导出回到已收录的发货恢复，复用 Redis/MySQL 补扫夹具。旧例有裁剪、重建和待确认归属，但没验证仍有正文且只能在后续页接管。保留每个组的返回游标及每次页预算，`0-0` 才结束本趟，稍后再从头扫；业务库不重复写结果。[场景](scenarios/shipment-task-lease-recovery.md#claim-cursor) · [运行与接入](../labs/redis-mysql-shipment-trim-recovery/README.md#claim-cursor) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2df2cce82d4285e70d6857f78f43daeeaba1f194) · [官方命令](https://redis.io/docs/latest/commands/xautoclaim/) · [7.4.12 源码](https://github.com/redis/redis/blob/7.4.12/src/t_stream.c)。

**组合实测**　04:00 起，托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、Redis 7.4.12 和 MySQL 8.0.46 InnoDB/TLS。新消息读取不接回旧提醒；12 条待确认中的前 10 条未达空闲阈值，重复从头一页均无正文但游标 `11-0`，库内 111 仍 READY、112 已提交。每次一页沿游标，111 首做、112 重放，各确认一次；再次从头扫，后来到期的 109 才补做，9 条正常处理的提醒不动、库内结果总计 3。空闲时间由真实命令设置，不代表进程强停、生产延迟、集群/真实发货或外部幂等。预取与冷下载 `sh labs/redis-mysql-shipment-trim-recovery/verify.sh --claim-cursor` 均通过，原版裁剪补扫回归通过。

**Skill 与清理**　38 场景、143 问法，按接管空批区分正文被裁剪、Redis 重建和承运商结果未知；格式、Git、Shell 与原生项目发现正反通过，无模型或用户客户端调用。所有本轮 Redis 和 MySQL 测试进程已停；精确清理预取约 284 MiB、冷运行下载/解包和临时实例文件。基线零 JAR、Docker 不可用无镜像，不动共享缓存；远端核对后删除一次性检出。

## 2026-12-14 05:00（北京时间）· 已确认埋点修正后重算 PV 和登录 UV

**选题**　05:00 开始，从 Redis 发货恢复切回看板。旧 ClickHouse 明细只去原样重投、不处理修正，从同一埋点跨日、移页或撤销容易错留旧聚合。按稳定事件键取同一最新事实，再筛北京时间、页面和有效状态；勿把后来登录当作修正。规模化按受影响桶重建与发布仅列候选。[方案](scenarios/visit-pv-uv.md#revision-rollup) · [实测与接入](../labs/clickhouse-visit-pv-uv/README.md#revision-rollup) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/104b5d65c1e53215e0bde38f6999ed7d54a96e6a)。依据：[ClickHouse 增量视图](https://clickhouse.com/docs/concepts/features/materialized-views/incremental-materialized-view) · [argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) · [22.8.5.29 的 tag](https://github.com/ClickHouse/ClickHouse/tree/v22.8.5.29-lts)。

**实测**　托管 Debian 13.7 x86_64 / CPython 3.12.16 / ClickHouse Server 22.8.5.29 回环 HTTP。真实 MergeTree 明细、增量物化视图与 AggregatingMergeTree：旧日/新日的 PV/登录 UV 从 3/2、2/2 到 1/0、2/1，选两日从 5/3 到 3/1；提前筛日期复活旧版本，提前筛页面或有效性也错。重发相同新版、晚到原版后固定正确结果；追加聚合即使合并仍两日各 4/2。预取与冷下载运行 `sh labs/clickhouse-visit-pv-uv/verify-server.sh --revision` 通过，原 22.8 报表回归通过。未实测线上采集、版本冲突接入、Quick BI、多分片、聚合发布与性能。

**Skill 与清理**　38 场景、144 问法，人工区分同名排行、原样重投与权威纠错；格式、目录、Shell、Git、原生项目发现正反通过，无模型或用户端调用。精确清理约 238 MiB 预取归档、各次冷跑解包、服务实例和临时目录，基线零 JAR、Docker 不可用，无镜像或共享缓存清理；远端核对后删除一次性检出。

## 2026-12-14 06:00（北京时间）· 拣货进程异常退出后只按终态释放旧配额

**选题**　06:00 开始。既有配额保留例程覆盖正常关闭、关闭回滚和并发回收，未判断实际工作进程退出时是否已完成。本轮复用固定版本和引用，登记时写原尝试；同库结果和终态原子提交，恢复按证据释放，未提交保持、原号继续使用原配额。[场景页](scenarios/warehouse-quota-reload.md#dispatch-recovery) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a3c2c2b76ce88e24875ca6d7b571ad534002e587) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [8.0.46 源码测试](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/mysql-test/suite/innodb) · [Python Process.kill](https://docs.python.org/3.12/library/multiprocessing.html#multiprocessing.Process.kill)。

**实测**　OpenAI 托管 Debian 13.7 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB 回环 TCP/TLS。两个隔离工作子进程确实遭 SIGKILL：提交前的判为 ACTIVE，独立连接无结果、保留 v1=12/30；提交后的有匹配结果和终态，关闭该引用。未完成原尝试仍按 v1 补做一次，重复重试只回结果；关闭最后引用才删除 v1 明细，旧号不重开，v2=18/24 不变。未发现尝试不默认为完成。暖与冷 `sh labs/mysql-warehouse-quota-revision/verify.sh --dispatch-recovery` 均通过，旧版 --retention 也通过。未杀 MySQL，非数据库断电、真实派单、外部 WMS、跨库、保留期或生产并发。

**Skill 与清理**　38 场景 / 145 问法，人工区分正常回收、库存预留、真实外部结果未知；目录/格式/Shell/Git 与原生发现有无均通过，无模型或用户端调用。所有本轮子进程、独立 MySQL、冷包、约 237 MiB 的预取与临时实例已清，零新增 JAR，Docker 不可用无镜像，不动共享缓存；远端核对后删除一次性检出。

## 2026-12-14 07:00（北京时间）· 箱子发布后的监听审计需要独立提交

**选题**　07:02 开始，从 DB 配额恢复切换到 Java/Spring 集成。已有奖品事务代理和 Hikari 池，仍缺少「业务已提交、监听 INSERT 返回 1、却没有审计」边界。须随发布一起保留的同库审计放同事务；确认发布后才写时，监听器调用另一代理 Bean 建新事务。不能把进程内事件当持久化交付。[场景](scenarios/box-gift-transaction-boundary.md#after-commit-audit) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b020525c6083fb07c32a832e230e47b143b7ff4b) · [Spring 5.3.31 TransactionPhase](https://docs.spring.io/spring-framework/docs/5.3.31/javadoc-api/org/springframework/transaction/event/TransactionPhase.html#AFTER_COMMIT) · [官方事务事件源码](https://github.com/spring-projects/spring-framework/tree/v5.3.31/spring-tx/src/main/java/org/springframework/transaction/event)。

**组合实测**　托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、Spring 5.3.31、Connector/J 8.4.0、MySQL 8.0.46 InnoDB TCP/TLS。驱动连接明确设 autoCommit=false；监听器仍用原绑定连接，直接 INSERT 返回 1，独立读与退出 JVM 后审计均无；另 Bean 的 REQUIRES_NEW 在另一连接提交一条审计，同版重复仍一条，回滚及无事务发布不触发。真实箱子表前后：1、2 已 v2，回滚的 3 仍 v1，仅 2 有审计。预取和冷下载 `sh labs/spring-mysql-box-gift-transaction/verify.sh --after-commit` 通过；默认代理和 --pool 回归通过。不推断所有驱动/池默认设置，不含生产 Boot、持久化队列和停机补写。

**Skill 与清理**　38 场景 / 146 问法，人工区分必须原子写、池耗尽、监听后审计三种情况；格式、目录、Shell、Git、原生发现正反均通过，无模型或用户端调用。临时 Java/MySQL 已退，按路径删除全部冷暖实例、JAR 副本、类和信任库，删约 244 MiB 预取含 11 个 JAR。基线零 JAR，Docker 不可用，无已有镜像或共享 Maven 清理；待远端核对再删除一次性检出。

## 2026-12-14 08:00（北京时间）· 支付交易号大小写撞索引时不应吞掉第二笔

**选题**　08:04 开始。已有同单多笔与通知重放，但字节键只写在建表，未用真实默认字符规则对照。同一渠道若规定原号按字节区分，采用 VARBINARY 和两层唯一键、先验签与核对原订单；不是规定任何具体平台 ID 规则。[场景](scenarios/payment-notify-idempotency.md#opaque-payment-keys) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/01513e479f3ca9c682bb02cd4875fd677bf10efc) · [MySQL 字节列](https://dev.mysql.com/doc/refman/8.0/en/binary-varbinary.html) · [排序规则](https://dev.mysql.com/doc/refman/8.0/en/charset-collation-names.html) · [8.0.46 源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/strings)。

**实测**　托管 Debian 13.7 x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB TCP/TLS。真实 0900_ai_ci 唯一键把合成 T-X9/T-x9 和 N-X9/N-x9 折叠，小写点查取到大写原行；尾空格的 PAD SPACE 与 NO PAD 对照不同。现有字节键方案实际入库，一笔进首次付款，另一同额进待对账，原订单只有一条履约待发；原样重放、同交易换通知、同通知改交易、跨订单绑定冲突、另一商户同原号分别核对。冷热 `sh labs/mysql-payment-notify-idempotency/verify.sh --opaque-keys` 以及默认并发/回滚回归均通过。未执行真实支付、迁移、真实出站或退款。

**Skill 与清理**　38 场景 / 147 问法，人工区分排序规则、真实回调验签、跨来源报表匹配；格式/目录/Git/Shell 与原生发现正反通过，无模型或用户客户端调用。临时 MySQL、约 237 MiB 预取和冷包实例均清，零新增 JAR，Docker 不可用，没改共享缓存；核对远端后删除一次性检出。

## 2026-12-14 09:00（北京时间）· JetStream 到达重投上限不等于订单已关闭

**选题**　09:00 开始。原关单组合已有漏发、临时重投、停机跨到期，未验证连续失败后 Broker 不再投递但库仍待处理。保留独立的权威库补扫，耗尽告警只定位，重复提醒复用幂等关单。[场景](scenarios/order-unpaid-timeout.md#max-deliver-scan) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b2ec8c861efd8aa5a8d3efebb858d4f1a5dbc46c) · [NATS 消费者](https://docs.nats.io/nats-concepts/jetstream/consumers) · [官方告警和事件](https://docs.nats.io/learn/monitoring/advisories-and-events) · [2.15.3 Consumer 源码](https://github.com/nats-io/nats-server/blob/v2.15.3/server/consumer.go)。

**组合实测**　托管 Debian 13.7 x86_64 / CPython 3.12.16 / NATS 2.15.3 + nats-py 2.13.0 / MySQL 8.0.46 InnoDB TCP/TLS + PyMySQL 1.1.2。实际一次排程到期送达 2 次，各在首 SKU 后故障回滚，订单仍 PENDING、库存 7/11；告警原 Stream 序号、投递次数 2，待确认归零但 Limits Stream 中仍有正文，无第 3 次交付。在合成失败恢复后，MySQL 独立补扫仅关 11、释库到 10/15；第二扫空，旧提醒再送不改结果；已付和未到期对照不动。暖、冷 `sh labs/nats-mysql-order-timeout/verify.sh --max-deliver` 和原一次排程与停机回归通过。非真实支付、真实告警留存、自动死信重驱、集群或生产延迟。

**Skill 与清理**　38 场景 / 148 问法，人工区分耗尽、没发、Redis 裁剪及渠道真实扣款；格式、索引、Git、Shell 与原生发现正反通过，无模型或用户客户端调用。本轮 Broker、MySQL 和独立测试路径关闭清除，预取约 263 MiB 及冷跑数据已删除，基线零 JAR、无 Docker 镜像，不改共享缓存；核对远端再删除一次性检出。

## 2026-12-14 10:00（北京时间）· 同库跨仓调拨，Redis 不应看到半笔

**选题**　10:00 开始。旧按仓版本与冷缓存回填适用于独立仓变动，但同一 SKU 调拨要求两端同一时刻记账，消息拆开仍会跳数量。在同库事务锁 SKU 根行，原号幂等、扣加同进退，写 outbox 完整两仓版；Redis 按版比较并一键原子发布，展示不代替结算。[场景](scenarios/stock-display-out-of-order.md#warehouse-transfer) · [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ade8e270af043960fd4de74567a33cde5cfeed3) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [Redis WATCH](https://redis.io/docs/latest/commands/watch/) · [Redis HSET](https://redis.io/docs/latest/commands/hset/)。

**组合实测**　托管 Debian 13.7 x86_64、CPython 3.12.16、MySQL 8.0.46 InnoDB TCP/TLS / PyMySQL 1.1.2、Redis 7.4.12 / redis-py 5.2.1。独立连接读到旧 7/3 直到提交；只扣后故障回滚，无 outbox 或收据。调拨 4 后 3/7，逐仓发布两个顺序分别见错误中间总量 6、14；整版为 10。第二次 4/6，真实 WATCH/EXEC 竞争后旧的相邻大整数版本不覆盖新版，TTL 不延长、冷键不由消息重建。原号重试、异参、不足和同版内容冲突验证。暖与冷 `sh labs/mysql-redis-stock-view/verify.sh --warehouse-transfer` 及逐仓版本回归通过；非实际调拨物流、跨库或 Broker，冷键完整初始化另有既有证据。

**Skill 与清理**　38 场景 / 149 问法；人工比对独立仓、调拨与下单；格式、Shell、Git、原生发现正反通过，无模型或用户端调用。测试 Redis/MySQL 全退出，预取约 284 MiB、冷跑构建与独立数据删除，零 JAR、Docker 不可用无镜像，不动共享缓存；远端核对后删除一次性检出。

## 2026-12-14 11:00（北京时间）· 退款发送进程强停后按原号恢复

**选题与入口**　同步 `452eb434` 后检查场景、组件、Skill、近期提交和待办。旧例分别覆盖手动到期接管、HTTP 断连和退避，尚未观察同一流程下真强停前后两个不可区分的本地状态。本轮复用 MySQL 原付款锁和台账，将 [部分退款](scenarios/partial-refund-budget.md#dispatch-crash) 接到 [发前/收后强停实测](../labs/mysql-partial-refund-budget/README.md#dispatch-crash)，不扩大为真实支付结论。另核对现有 main 托管 CI 仍是同一轮 Maven 下载 404，无新增复发证据，不改变构建路径。

**实测**　OpenAI 托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 与回环 TLS，以及独立发送进程、标准库真实回环 HTTP。运行 `sh labs/mysql-partial-refund-budget/verify.sh --dispatch-crash`，冷、暖均退出 0。网关已收后强停：1 POST + 1 GET 原号，停时预占 6000 分，匹配证据仅入账一次，随后 3999 分可占；发前强停：0 POST + 1 GET 原号，404 后仍预占 6000 分、4000 分请求拒绝。两次子进程退出码均为 `-SIGKILL`。临时对照故意把接管改成再次发送，断言在发请求前检出错误。旁路复跑 `--dispatch-recovery`、`--dispatch-http`、`--dispatch-retry`，均通过。未联调支付渠道、自动调度、网关/数据库崩溃、真实到账。

**Skill 与清理**　按“进程被杀、退款不明”区分同类的 HTTP 断连、查单退避与支付通知；按场景反查命令、源码和边界。目录 38 场景 / 150 用例，Skill 格式、Shell 语法、差异检查通过。Codex 临时项目安装前后识别通过，未调用模型，未安装到用户本地。基线与收尾均无 JAR 差异，云机无 Docker。运行数据库和 HTTP 已退出，独立包、实例数据和对照副本已删；不碰 Maven 共享缓存，确认远端后再清一次性检出。 [例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bb00f4868f4b6ee05b328b2e7bdf92f05492a273)。

## 2026-12-14 12:00（北京时间）· 同钱包两笔返还不能覆盖余额

**选题**　同步 `e17ea9f0` 并查看首页、场景、组件目录、待办及近期提交。原例已验证同一扣账的重复返还，本轮验证不同扣账共写一个余额。[场景](scenarios/wallet-redemption-reversal.md#shared-balance) · [例程](../labs/mysql-wallet-reversal-write/README.md#shared-balance) · [MySQL 当前值更新](https://dev.mysql.com/doc/refman/8.0/en/ansi-diff-update.html)。最新托管 CI 49202704917 已全绿，前一轮 Maven 下载异常没有延续，不修改构建。

**实测**　OpenAI 托管 Debian 13 x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB、回环 TLS。命令 `sh labs/mysql-wallet-reversal-write/verify.sh --shared-balance` 冷、暖均通过。READ COMMITTED 对照从性能表查见第二事务等待同一钱包行：初值 1000、两笔流水 8000 与 6000 都提交；应用旧值覆盖得到 7000，数据库按当前行累加得到 15000，重试两笔仍 15000；第三钱包保持 77。默认命令回归通过，同一扣账争锁仍只返一次、异常仍回滚。无真实钱包 API、其他写路径并发、跨库或生产迁移证明。

**检索与清理**　区分同扣账重复、历史只读对账、不同扣账共写余额；场景链到代码及命令。目录 38 场景、151 用例，格式、语法、差异及云端 Codex 安装前后识别通过，无模型调用。Docker 不可用，无 JAR 差异，测试数据库退出、下载件和临时数据已清；不动共享 Maven 缓存。核对远端后再清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/72ea818a27a5807d2cd57f696b837e265301ffe4)。

## 2026-12-14 13:00（北京时间）· 邀请榜旧版回收拒绝跨版续页

**选题**　从 `d3ffa992` 核对首页、组件与场景入口、近次提交和待办。已有固定月榜和消费筛选，缺少旧版删除时的续页反馈。[场景](scenarios/invite-contribution-ranking.md#snapshot-retirement) · [例程](../labs/mysql-invite-ranking/README.md#snapshot-retirement) · [MySQL 一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。前一轮 CI 已绿，不改构建。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 回环 TLS。冷、暖执行 `sh labs/mysql-invite-ranking/verify.sh` 通过。按指定版本同事务删除明细和版头，独立连接在未提交与回滚都仍读到旧第 2 页（21、总数 3）；删除提交后拒绝旧版，不回退新版或伪造空成功；明确刷新才返 24、22 和总数 4。合法空筛选仍返 0；错邀请人和月份也统一不可用。原榜单、实时筛选、金额与覆盖回归通过。不包含 HTTP、现行版指针保护、自动 GC、保留期策略或生产数据。

**检索与清理**　区分实时排名漂移、合法空页和固定版本失效；索引 38 场景、152 例，格式与差异检查通过，云端 Codex 原生发现启用前后通过，未调用模型。无 Docker、无 JAR 差异，MySQL 和临时依赖、实例数据已退出或清理；共享 Maven 缓存未动，远端核对后再清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e7ed4b9c6f22f47e7200c5113d96a6b8820c68c3)。

## 2026-12-14 14:00（北京时间）· 活动提示模板先验后换

**选题**　同步 `28eaba905`，检查首页、场景、组件、待办与近期记录。已有 Nacos 配置按组监听和仓区规则整版发布；缺 Java 活动提示的参数完整性与金额 locale 验证。本轮只完成应用侧校验 [场景](scenarios/localized-promotion-template.md) · [例程](../labs/jdk-localized-template-reload/README.md) · [JDK API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/MessageFormat.html) · [OpenJDK 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/text/MessageFormat.java)。

**实测**　托管 Debian 13 x86_64，OpenJDK 21.0.13.1，运行 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`，常规及显式默认 US 设置均通过。实际 JDK 格式化对照 US `1,234.50`、id-ID `1.234,50`；六类坏配置均保持两条旧文案；合法重排生效，同一个新版可按新请求显示 `2.000,00` 和 `0,00`。不接 Nacos，未验实际回调、乱序、多实例、金额资格规则或前端。

**检索与清理**　活动缺参和格式按语言切换，不误入 Maven 占位符或仓配配置。索引 39 场景、153 例，格式、差异和临时项目识别通过，未调用 Skill 模型。无 Docker、无新增 JAR 或 class，未下载依赖或动 Maven 缓存；临时发现链接已删，远端核对后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1c82ecbecec1238dc36bbb1d61d5cb29c5d81f60)。

## 2026-12-14 15:00（北京时间）· 按前后 N 次记录给每人一条资格

**选题**　同步 `f6a3e269`，检查首页、场景、分册与近期历史。现有领奖重试和活动筛选不回答事件窗口和参与人去重的顺序。本轮只做可核验的候选清单，不执行发奖。[场景](scenarios/draw-window-candidates.md) · [可运行例程](../labs/mysql-draw-window-candidates/README.md) · [MySQL LIMIT](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB/回环 TLS。默认下载数次连接超时，随后用同一正式包、原 SHA-256 和隔离目录预取，才运行 `sh labs/mysql-draw-window-candidates/verify.sh` 两次通过。D、A、A、A、B 的后四条候选 A/B、前四条 A/D，成员各一条；原样重投稳定、冲突拒绝、缺序不封版、封版后新事件不改写；区别真空轮和未封版，其他轮次不串。未测实际活动规则、抽取、发放、真实 Broker 或并发压测。

**检索与清理**　索引 40 场景、154 例，按参与事件窗定位，不混到领奖重试或按人数截取；格式、语法、差异、临时项目识别已验，未调用模型。无新增 JAR，无 Docker；临时实例退出、独立下载解包已删、共享 Maven 缓存未触碰，远端核对后清一次性检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f9b07a1f3a8bf98336c2e9cf1294c1a032787abe)。

## 2026-12-14 16:00（北京时间）· 调度错过后核对真实关单和释库

**选题**　同步 `eaf5179`、检查已有调度组件与订单场景。PowerJob 需另行准备真实 Server + Worker，云端无 Docker，未联调；选已有 Quartz 与未付关单的组合缺口。此前 Quartz JDBC 重启例和 MySQL 订单例独立，这轮核对应用可见的真实库存，而不是单凭调度器状态。[场景](scenarios/order-unpaid-timeout.md#quartz-misfire-close) · [运行说明](../labs/quartz-mysql-order-timeout/README.md) · [Quartz Cron 与 misfire](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/crontrigger.html)。

**实测**　托管 Debian 13 x86_64、JDK 21.0.13.1、Quartz 2.5.0 RAMJobStore、SLF4J 2.0.16、Connector/J 8.4.0，MySQL 8.0.46/InnoDB 回环 TLS、PyMySQL 1.1.2。因下载端短时超时，经正式来源隔离预取并校验固定 SHA；`sh labs/quartz-mysql-order-timeout/verify.sh` 两次退出 0。FireAndProceed 关 1 单，DoNothing 时间推进但旧单 PENDING；实际触发独立扫描再关 1 单，扫描重跑和关单重放均为 0，库存最终 8/9，已付、未来到期未动。未验 PowerJob、周期补扫调度、持久化触发器、重启、集群或真实付款。

**检索与清理**　按“错过触发仍占库”定位 Quartz 联调，不当作纯 SQL 或 Broker 保证。目录 40 场景、155 例，格式、Shell、差异及临时项目发现前后通过；未调用模型。临时 MySQL 和 Java 进程已退出，预取与校验目录共 10 份 JAR 文件及脚本运行复制品、编译结果和数据均已清除；仓库 JAR 无差异，无 Docker、不动共享缓存，远端核验后再清检出。[例程提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e5cb2003d592a817bbb7f999dae7616c75240602)。

## 2026-12-14 16:00（北京时间，Mac）· Redis 鉴权超时后要清登录态吗？

**选题和入口**　近期变更多集中于 MySQL 业务处理。原[登录会话场景](scenarios/login-session-availability.md#read-timeout)已验证停机与主动断连，缺少连接保持时的读取超时证据。补充[可运行示例与输出](../labs/redis-session-outage/README.md#read-timeout)、[中继](../labs/redis-session-outage/fault_relay.py)和[业务断言](../labs/redis-session-outage/verify.py)，更新[组件入口](components/search-cache.md#redis)、索引与三条检索问法。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2a9d86e1c6827b51313ff104d098979ced6482f7)。

**验证**　macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2。在仓库根两次运行最终版 `sh labs/redis-session-outage/verify.sh` 通过。中继先收到真实回复，随后应用捕获 [TimeoutError](https://github.com/redis/redis-py/blob/v5.2.1/redis/_parsers/socket.py#L76-L78)。读取现存和已删会话超时均为 503，重查分别为 200 和 401。SET 超时不签发令牌，孤立会话缩短 TTL 后实际过期。DEL 超时后直连确认键已删除，同一令牌重试两次均为 204。每次超时只转发一次目标命令。临时副本改为断连后，异常类型断言按预期失败。未覆盖网络黑洞、故障转移或 Spring 读取超时。

**回归和检索**　JDK 17.0.16、Maven 3.9.11 的 `./mvnw -B verify` 采用隔离仓库，14 项中 11 项通过，3 项 Broker 测试跳过。基线 `eaf5179`，合入远端 `7c752b8` 后重验 Skill 文件头、链接与目录，40 个场景、158 条标注用例通过。按 Skill 流程演练鉴权读超时、登录写入和退出重试，能追到例程与证据。另查 Redis Streams 发货重领和 Quartz 漏触发关单，均命中各自场景。未安装或调用客户端 Skill。

**清理**　Redis 进程、HTTP 和转发线程已退出，暂扣 PONG 时中断也能回收连接。已移除隔离数据、源码构建目录、虚拟环境、对照副本、Maven 下载和项目构建产物。未创建 Docker 资源，未清理共享缓存。临时检出待远端核实后移除。

## 2026-12-14 16:30（北京时间，Mac）· 同一票快递查回不同运单，重启后仍待核查

**选题**　从 `c25216d` 同步。检查近期开单、订单、会话和退款方案后，优先修复[快递查单](scenarios/carrier-create-unknown.md#conflict-review)的恢复误判。旧版接受 A、拒绝 B 后，新进程只看到已创建，实测返回 `FOUND`。新版保留两份分类快照，按引用和规范化新回执去重。恢复时一并读取已提交的冲突，返回 `REVIEW_REQUIRED`。见 [SQLite 组件入口](components/database-connectivity.md)、[运行命令与证据](../labs/python-carrier-create-unknown/README.md#conflict-review)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d64b91abf8a2abf7dd5619c3ac7a2f5ce27e3b53)。

**实测**　macOS 26.5 ARM64、CPython 3.13.7、SQLite 3.50.4。从仓库根运行 `python3 -B labs/python-carrier-create-unknown/verify.py` 和 `python3 -B labs/python-carrier-create-unknown/verify_restart.py`，最终版各三次通过。重复 B 和重放 A 后仍有一条冲突。注入写入中止后异常上抛，保留原回执重试两次只新增一条。WAL 模式下两次 HTTP 查询得到不同主单，冲突提交后强停子进程，接手者仍待核查，零额外查询或创建，其他票正常。回归了发送前强停和承运端已创建后强停。回环承运端为合成夹具，未验证真实渠道、提交前丢失的回执恢复或人工解锁。[SQLite 冲突处理](https://sqlite.org/lang_upsert.html) · [隔离](https://sqlite.org/isolation.html)。

**回归与检索**　JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，14 项中 11 项通过，3 项 Broker 测试跳过。Skill 文件头、链接、索引和 Git 差异检查通过，40 个场景、161 条标注问法。按 Skill 检索冲突重启、重复入库和写入失败，均定位到查单例程。另查供应商 Excel 冲突和任务重领，边界清晰。未安装或调用客户端 Skill。

**清理**　核对测试进程组均已退出，监听端口关闭，临时库、对照数据、Maven 独立下载和构建产物已清理。未创建 Docker 资源，未清理共享缓存。临时检出待远端确认后清理。

## 2026-12-14 17:00（北京时间）· Quartz 强停后重放原关单

**选题与入口**　从最新 main（含 Redis 登录超时和运单冲突）同步索引、Skill、待办与近期记录；接续 16 点的关单主线。RAMJobStore 的错过触发不覆盖执行中退出，原 H2 持久化示例不覆盖真实关单事务。参照 [Quartz 恢复语义](https://www.quartz-scheduler.org/documentation/quartz-2.4.x/tutorials/tutorial-lesson-03.html)及 [2.5.0 InnoDB DDL](https://github.com/quartz-scheduler/quartz/blob/v2.5.0/quartz/src/main/resources/org/quartz/impl/jdbcjobstore/tables_mysql_innodb.sql)，在原场景和组件入口补上 JDBCJobStore 路径。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83f2a67b7a9b10c6fd1609954441b1a2e053d8a4)。

**实测**　托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Quartz 2.5.0、Connector/J 8.4.0、SLF4J 2.0.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB / 回环 TLS。运行 `sh labs/quartz-mysql-order-timeout/verify.sh --jdbc-crash`。业务写入未提交时 SIGKILL 后原单 PENDING、库存 5/5；已提交未返回 Job 时 SIGKILL 后原单 CLOSED、库存 8/9。两个新 JVM 都恢复了原执行，分别更新一次和零次，库存最终都为 8/9，已付和未来单无变化，Quartz 在途执行已清。无参脚本的原错过点和补扫回归通过。未验集群、数据库进程故障或真实支付。

**Skill 与清理**　40 场景、162 案例，新增「Quartz 关单进程被杀/重启重复还库存」命中场景、例程、证据；格式和原生有无安装发现检查通过，未做客户端模型调用。记录开跑前 JAR 基线；移除各轮夹具、四份下载 JAR 及脚本复制件、类文件、临时 MySQL 与测试环境。未发现 Docker，因此无本轮镜像；不动共享缓存。不强推，核对远端后移除一次性检出。

## 2026-12-14 17:00（北京时间，Mac）· 分次退款写入一半，如何避免误提交

**选题与入口**　从 `f46ffe4` 开始，优先修复[单行退款](scenarios/partial-refund-budget.md#h2-transaction)的事务缺陷。修复前，冻结后触发断言，独立连接仍读到 A 的 333 分和未决标识。把含未提交写入的连接交给示例，还会连带提交调用方的数据。按 [JDBC 自动提交约定](https://docs.oracle.com/en/java/javase/21/docs/api/java.sql/java/sql/Connection.html#setAutoCommit%28boolean%29)调整两个入口，拒绝接管外部事务，提交或回滚正常返回后才恢复模式。见[组件入口](components/database-connectivity.md)、[运行命令与证据](../labs/h2-refund-pending-line/README.md#transaction-recovery)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fd0041498dd611e21e6e371317781da1497958f6)。

**实测**　macOS 26.5 arm64、JDK 21.0.5、H2 2.3.232。运行 `sh labs/h2-refund-pending-line/verify.sh` 和追加 `--restart` 的命令，最终代码各三次通过。冻结写完后抛错，独立连接查不到申请或未决标识。结算写入状态后抛错，或订单行违反 CHECK 约束报 23513，均保留 A 的 PENDING/333，累计 0 分。重放同一已核实的合成成功结果只入账一次，B 再退 667 分，累计 3 件 1000 分。调用方私有写入保持未提交，可自行回滚。原并发和四个 JVM 正常重开回归通过。故障注入仅在内存库，未测提交失联、回滚失败、强杀、框架事务或真实渠道。

**回归与检索**　JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，3 项 Broker 测试跳过。整合远端 `005ff16` 的 Quartz 更新，保留双方索引、待办和问法，复跑 H2 两条命令及目录检查。Skill 文件头、链接、40 个场景和 165 条标注问法通过。按 Skill 检索冻结报错仍占额、H2 23513 和误提交调用方事务，均找到示例及证据。多行共用额度仍指向 MySQL 付款级方案，H2 掉电恢复无已验命中。另查登录会话和未付关单。未安装或调用客户端 Skill。

**清理**　测试进程组已退出，临时 H2 文件库、JAR、编译产物、对照程序和独立 Maven 下载已清理。未创建 Docker 资源，未清理共享缓存。一次性检出待核实远端后移除。

## 2026-12-14 17:30（北京时间，Mac）· 发货表首条正常，末行却没导入

**选题与入口**　从 `59fdfe6` 同步。已有范围示例覆盖 `A1:A1`，但[文本运单导入](scenarios/shipment-file-import.md#short-sheet-range)仍会按看似正常的 `A1:B2` 截断。旧入口原有 4 项通过，增加末行对照后，1 条有效记录漏读，数字、公式编号和小数件数也漏检。按 [openpyxl 只读模式说明](https://openpyxl.readthedocs.io/en/3.1/optimized.html)重置读取范围并固定两列，再按独立清单核对每个编号、件数和出现次数。见[组件入口](components/data-pipelines.md#openpyxl)、[命令与证据](../labs/openpyxl-shipment-text-ids/README.md#batch-integrity)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/942ba7148752fd1ebc2cbf2d30dbe1fc5cc951ae)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0。运行 `python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v` 和 `python3 -B labs/openpyxl-shipment-dimension/verify.py`，最终版各三次通过。10 项测试覆盖旧用例和真实 XLSX 尾行。重扫从 1 行 2 件恢复为 2 行 7 件，文件字节不变。错误尾行拒绝并定位 A3 或 B3。源表真缺单时缺 1 多 0，3 行 6 件等量换单时缺 1 多 1。独立范围对照仍恢复 3 行 8 件并拒绝真缺行。仅测合成小表和清单，未接真实供应商、上传服务或数据库。

**回归与检索**　JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，3 项 Broker 测试跳过。Skill 文件头、链接、40 个场景及 168 条标注问法通过。按 Skill 检索首行正常漏末行和总数相同换单，均找到代码、用例和证据。没有独立清单时无法证明源端齐全。另查整份文件漏传、关单和退款结算，未安装或调用客户端 Skill。

**清理**　测试进程均已退出，已移除临时 XLSX、隔离 Python 环境、独立 Maven 下载、JAR 和构建目录。未创建 Docker 资源，未清理共享缓存。一次性检出待远端确认后移除。

## 2026-12-14 18:00（北京时间）· 补发资格与余额更新不一致

**选题与入口**　对照最新 main 的首页、场景、组件、待办、维护记录及近期提交：循环领奖处理重复领取和轮次，积分撤销处理原扣账，二者都不覆盖补发时两个过滤条件不同。新增普通积分补发场景与实测，比较同库预览后逐条入账、旧写法及独立钱包边界。查阅 [MySQL INSERT SELECT](https://dev.mysql.com/doc/refman/8.0/en/insert-select.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[事务错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)及 [8.0.46 上游 INSERT 实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/sql_insert.cc)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/779fa3c2f4d489630a300233ef6045cfb38f9ed6)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。两次运行 `sh labs/mysql-loyalty-grant-batch/verify.sh`。旧事务插入 0 行仍加 500；手工偏移编号重复得到 1062。统一资格后，未达成不发、缺钱包不留孤儿；同键真实行锁等待后只记一次、换金额冲突，两项合法规则各入一行，余额 1,000→1,700。注入异常后另一会员仍为 1,000、无流水，原键重试后为 1,300。核对了预览状态与独立连接可见性；没有生产审批、公开活动、批次冻结写路径、跨库或异常旧账修复。

**Skill 与清理**　41 场景、169 证据案例，新增问题准确匹配登记页、运行方式和实测代码；校验格式与原生发现开启前后，无模型调用。记录生成物与镜像基线；两个临时实例、解包、下载和测试目录已移除，无 JAR 或 Docker 镜像，不动共享缓存。非强推并核对远端后移除一次性检出。

## 2026-12-14 18:00（北京时间，Mac）· 重复行情字段把挂牌改成成交

**选题与入口**　从 `d8ce561` 同步。根据上轮检查点复核[同评级涨跌](scenarios/card-grade-return.md#duplicate-fields)。旧版原有测试通过，但 12 个含重复字段的回环响应也全被接受，挂牌被识别为成交，500.00 被改成 1.00，第二个空数组覆盖了真实记录。现在读取原始键，顶层 Items 和每行六个已知字段各自判重。保留单次大小写兼容，跳过无关扩展。见 [Go 组件入口](components/search-cache.md#go-card-feed)、[运行命令与对照](../labs/go-card-feed-intake/README.md#duplicate-fields)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/54734070731f3c4958e6d7dfea3581b8bd58848a)。

**实测**　macOS 26.5 arm64、Go 1.24.2、标准库 net/http 和 encoding/json。在 `labs/go-card-feed-intake` 运行 `GOTOOLCHAIN=local GOPROXY=off go test -v -count=1 ./...` 以及加 `-race` 的命令，最终版各三次通过。12 组含冲突的 HTTP 200 回包全部拒绝，第二行出错也不返回第一行。合法空页仍成功。相同冲突页连续两次无输出，更正后两次均为成交 1.2345、挂牌 500.00。保留金额精度、空值、时区、响应截断和重复 ID 回归。仅验合成行情的回环读取，未接真实市场、持久化游标、跨页去重、MySQL 或 BI。

**回归与检索**　整合远端 `beffedc` 的积分补发场景并保留双方记录。合入后复跑 Go 示例，`go vet ./...`、gofmt 和 `go test -count=10 -shuffle=on ./...` 通过。根项目 JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，3 项 Broker 测试跳过。Skill 文件头、链接、41 个场景和 172 条标注问法通过。按 Skill 检索状态覆盖、同一成交两个价格和重复 Items，均找到代码、用例和证据。另查四位精度、日末沿用、登录超时和补发对账。未安装或调用客户端 Skill。

**清理**　测试进程均已退出，回环服务关闭，已清理隔离的 Go 缓存、Maven 下载、JAR 和构建目录。未创建 Docker 资源，未动共享缓存。一次性检出待远端确认后移除。

## 2026-12-14 18:30（北京时间，Mac）· 外层索引没写 amd64 时怎样判断

**选题与入口**　从 `42e70ba` 同步。根据上轮线索复核[目标镜像仓库](scenarios/registry-image-platform.md#unresolved-platform)。旧例程在内层能查到 amd64 时仍报缺失，有直接匹配且夹杂嵌套分支时还会放行。按 [OCI 索引规范](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)区分明确的扁平声明与无法判定的分支。新增 Apple 芯片 Mac 的本机运行方式，见[组件入口](components/docker-build.md)、[命令及证据](../labs/oci-registry-platform-gate/README.md#unresolved-platform)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/85b606b5f0d19f649a8280f82425cb724d5080fe)。

**实测**　macOS 26.5 arm64、Python 3.13.7、Go 1.24.2。从官方提交 `9ed95e7` 的固定归档编译 Distribution 3.0.0。运行 `sh labs/oci-registry-platform-gate/verify.sh`，另传入预取归档复跑。真实回环仓库中，12 组嵌套、平台信息不完整、未分类子类型及混合索引均暂停。3 组 CLI 退出 1 且无部署输出。独立指定内层和叶子摘要可核实相同的 amd64 manifest 与 config。回归双平台、改指 ARM、声明与配置冲突、歧义、404 和停服。错误归档和关闭断言均被拒绝。未自动遍历全树，未执行镜像或连接云平台，未复跑 Linux 分支。

**回归与检索**　JDK 17.0.16 与 Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，3 项 Broker 测试跳过。Skill 文件头、链接、41 个场景与 175 条标注问法通过。按 Skill 检索外层缺 amd64 和直接匹配旁仍有无标签分支，均找到例程和证据。ACK 实际启动仍缺证据。另查卡价、Maven 启动和快递下单。未安装或调用客户端 Skill。

**清理**　核对运行进程已退出，已登记端口无监听。清理本轮临时仓库数据、源码归档、编译二进制、隔离 Go 缓存、独立 Maven 下载和构建产物。未创建 Docker 资源，未动共享缓存。一次性检出待远端确认后移除。

## 2026-12-14 19:00（北京时间）· 商城扩列的占位零价不应参与最低价

**选题与入口**　从当前 main 查看首页、Skill、组件和场景；访客报价和库存缓存并不解决历史 SKU 扩列默认值被当真价的问题。新增商城价格发布与回填场景。对照 [InnoDB 在线 DDL](https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-operations.html)、[MIN](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html#function_min)、[8.0.46 上游即时 DDL 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/instant_ddl.test)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1bb144fcdceb0625b5aa8979979aeb55f9fd796e)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。两次 `sh labs/mysql-sku-price-publication/verify.sh`：真实扩列后旧 MIN 是 0 / 0 / 0，过滤所有零会把明确发布零价变成 25.99；发布门禁读到 19.99 / 0 / NULL，并排除下架 3.50。旧回填真实等待，提交后更新 0 行，留新价 17.49；另一待定价填 29.90 一次，原礼品价 80 不动。无生产 DDL、真实缓存、Mapper、Java 或结算验证。

**Skill 与清理**　42 场景、176 案例，新增问题可找到场景、可运行示例及证据；检查格式、原生发现开启前后，未发起模型调用。记录生成物基线，两个临时实例和下载、解包目录已清；没有 JAR 或镜像，不动共享缓存。非强推，核对远端后移除一次性检出。

## 2026-12-14 19:00（北京时间，Mac）· 发货回执等锁跨过租期

**选题与入口**　从 `2302076` 同步，后续快进合入 `1e8e3d5` 的商城 SKU 价格场景。原 PostgreSQL 示例用预设时间核对代数，无法回答[发货回执在等锁时过期](scenarios/shipment-task-lease-recovery.md#pg-lease-wait)还能否完成。按官方[行锁](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS)和[时钟语义](https://www.postgresql.org/docs/17/functions-datetime.html#FUNCTIONS-DATETIME-CURRENT)补充同事务先锁行再重验的接入路径。见[组件](components/database-connectivity.md)、[命令及输出](../labs/postgres-shipment-lease-claim/README.md#pg-lease-wait)、[回写函数](../labs/postgres-shipment-lease-claim/lock_wait.py)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d23b10ab70646403bf13bc42ea02a9e07a3c5a2)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、PostgreSQL 17.8 READ COMMITTED。两次从头运行 `sh labs/postgres-shipment-lease-claim/verify.sh`，合入远端后在新集群复跑 Python 用例。用 `pg_blocking_pids` 确认到期前后都在等锁。预取时间和单条 UPDATE 内取实时时钟均误中 1 行，主动回滚。锁后重验更新 0 行，新代完成一次。另验 55P03 回滚、原票据重试、拒绝接管调用方事务。仅核对单库任务状态，未联调 Redis、主从切换或真实交运，未复跑 Linux。

**回归与检索**　重新核对固定时间边界、跳锁、回滚和重领。JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 通过、3 项 Broker 用例跳过。Skill 格式与链接、42 个场景和 179 条标注问法通过。按等锁过期、锁超时重试找到单库证据，Redis 接管叠加锁超时仍缺联调。抽查商城零价、快递查单、镜像架构。未安装或调用客户端 Skill。

**清理**　7 个隔离 PostgreSQL 实例已退出，端口无监听。清理本轮数据、二进制包、JAR、驱动、隔离 Maven 和构建目录。未创建 Docker 资源，未动共享缓存。远端确认后再移除一次性检出及本轮临时保留的补丁。

## 2026-12-14 20:00（北京时间）· amd64 平台通过后再核对入口与 helper

**选题与入口**　从当前 main 查场景、组件、Skill、待办和维护记录。已有回环 Registry 能核对平台与 config，但原层不能运行。接续该场景，用同样的制品摘要关口定位「镜像看起来是 amd64，但入口或单独拷入的程序启动失败」。参考 [Distribution v3.0.0](https://github.com/distribution/distribution/releases/tag/v3.0.0)、[execve](https://man7.org/linux/man-pages/man2/execve.2.html)、[Linux 脚本加载](https://github.com/torvalds/linux/blob/v6.12/fs/binfmt_script.c) 及 [Docker 多平台构建](https://docs.docker.com/build/building/multi-platform/)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0082d89dff968cd163f2bae5cbd35e95b47288cd)。

**实测**　托管 Debian 13 x86_64、Linux 6.18.64、CPython 3.12.16、GNU readelf 2.44、Distribution 3.0.0。两次运行 `sh labs/oci-registry-platform-gate/verify-runtime.sh`，并独立跑原 `verify.sh`，使用校验过的预取归档。本轮五组 amd64 元数据均通过。按摘要取回合成层，正常入口和 amd64 helper 退出 0；arm64 helper 路径先见入口标记、后见 ENOEXEC，shell 退出 126；CRLF/缺 shebang/缺执行权限的直接入口分别为 ENOENT/ENOEXEC/EACCES。显式 shell 可以绕过仅首行为 CRLF 的夹具问题，不能据此放行直接入口。没有容器、镜像内依赖、Canal、ACR 或 ACK 联调。

**Skill 与清理**　42 场景、180 案例，新增问题连接场景/代码/实测；格式和原生安装发现检查通过，无模型调用。记录生成物和镜像基线。包括初次输出断言修正前的运行在内，测试进程和临时层、归档、解包与存储目录均已清；无新增 JAR 或 Docker 镜像。不动共享缓存，核对远端后移除一次性检出。

## 2026-12-14 20:00（北京时间，Mac）· 发货回写失败后谁能确认消息

**选题与入口**　从 `f5387fd` 同步，后续快进合入镜像入口验证 `b79d0e9`。上轮只在 PostgreSQL 单库验证锁后验期，原有 Redis 组合使用固定时间。[发货任务接管](scenarios/shipment-task-lease-recovery.md#stream-db-lock)现在能回答等锁、回滚和漏确认时如何处理。复用[锁后判定](../labs/postgres-shipment-lease-claim/lock_wait.py)与[当前投递校验](../labs/redis-stream-owner-ack-guard/ack.lua)。见[运行命令与证据](../labs/redis-postgres-shipment-lease/README.md#stream-db-lock)、[联调代码](../labs/redis-postgres-shipment-lease/run_lab.py)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7114b06e57d7f68203372e570f756c7a13b5ea8c)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、Redis 7.4.12、PostgreSQL 17.8。运行 `sh labs/redis-postgres-shipment-lease/verify.sh`，从头构建、复用隔离二进制及合入后复跑结果相同。A 等锁过期未写入，B 只领目标任务。锁超时 55P03 和插入失败 23514 都回滚，待确认项留给 B。第 2 代重试成功，省略 ACK 后 C 接管，旧 B、当前 C、重复 C 确认依次为 0、1、0，仅一条 12 件回执。未测实际掉电、主从切换、线上交运或 Linux 运行。

**回归和检索**　原 SHIP-42、`sh labs/postgres-shipment-lease-claim/verify.sh` 单库回归均通过。JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，3 项 Broker 用例跳过。Skill 格式与链接、42 个场景及 182 条标注问法通过。按 Redis 接管后回写超时、插入失败能否 ACK 找到组合证据。双主从切换掉电仍缺，另查单库、快递下单及镜像入口。未安装或调用客户端 Skill。

**清理**　6 个 Redis、7 个 PostgreSQL 隔离实例均已退出，登记端口无监听。已清理本轮源码、二进制、服务数据、驱动、隔离 Maven 和 JAR。未创建 Docker 资源，未动共享缓存。确认远端后清理一次性检出及本轮临时补丁。

## 2026-12-14 20:30（北京时间，Mac）· 首页埋点同版本冲突时保留旧看板

**选题与入口**　从 `905fb27` 同步。原有访问纠错要求同一事件同一版本内容一致。若先筛首页和时间再检查，页面或日期不同的记录会被漏掉。[访问看板](scenarios/visit-pv-uv.md#revision-conflict)现在先对封存的完整输入执行[冲突检查](../labs/clickhouse-visit-pv-uv/revision-conflicts.sql)，有冲突就保留旧表。见[发布例程](../labs/clickhouse-visit-pv-uv/verify_publication.py)、[运行命令与证据](../labs/clickhouse-visit-pv-uv/README.md#revision-conflict)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/26d75ce168111170d87bb575dc40dbcc67d8aae0)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、Docker Desktop 27.3.1、ClickHouse Server 22.8.21.38。两次运行 `python3 -B labs/clickhouse-visit-pv-uv/verify_docker.py --publication`。先过滤只发现 2 组，完整检查发现 5 组。重复拒发、追加新版、生成候选表后中断切换，区间仍为 3 次访问、1 名登录访客。用核实后的完整批次重试切换，更新到 4 次、2 人。同批重试和旧批重放均未回退。仅测单节点、单发布者、小表全量刷新，未测掉电、并发发布、跨分片和 Quick BI。

**回归与检索**　原访问统计、功能口径和版本纠错均在同版服务端通过。JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，跳过 3 项 Broker 用例。Skill 格式与链接、42 个场景和 185 条标注问法通过。按同版页面或身份冲突、拒发后重试找到对应命令和证据，并核对多发布者问题仍缺实测。另抽查 MySQL 重投、SKU 价格、Redis 回执和 OCI 镜像。未安装或调用客户端 Skill。

**清理**　9 个隔离容器均已移除。未下载或删除镜像，未创建卷和网络。测试进程已退出，本轮独立 Maven、JAR 和临时构建目录已清理。确认远端后清理校验依赖和一次性检出。

## 2026-12-14 21:00（北京时间）· MySQL 发货续租等锁跨期不能复活

**选题与入口**　同步新 main 核对索引和记录；已有 MySQL/PG 完成回写、Redis/Pg 保留待确认，但长任务的续租没有证据。本轮复用 MySQL 租约任务、代次和回执表，仅增续租与真实锁等待，区别提交回执和延长截止。对照 [MySQL 时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与 [8.0.46 时间函数源](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_timefunc.cc)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/16f00e1aa08ac4d90171d4985872a4d211ffa1de)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB READ COMMITTED 回环 TLS。两次 `sh labs/mysql-shipment-lease-claim/verify.sh --renew` 与无参回归均通过。有效续租保持代数、不被较短请求缩短，越过旧截止仍不可被 B 重领；实际等待跨期则拒绝续租，尚未有 B 也不复活；B 以代次 2 领并完成只落一条，其旧代次不能改期限或写回执。单语句反例到期后仍改一行，测试整体回滚。无周期心跳、真实承运商、Redis、跨库或故障转移。

**Skill 与清理**　42 场景、186 案例，问题定位原场景、续租代码与证据；格式、原生项目发现开启前后通过，未发模型调用。三个独立 MySQL、下载和解包已清。记录基线，无 Docker 镜像或 JAR，不动共享缓存；核对远端后清一次性检出。

## 2026-12-14 21:00（北京时间，Mac）· 运单冲突写入前强停，重启先读收件箱

**选题与入口**　从 `806a6e7` 同步，快进合入 MySQL 续租记录 `5d52ec7`。旧版已登记 A，另一张运单 B 写冲突失败后强停，实测重开只看到 `FOUND`。为[快递查单](scenarios/carrier-create-unknown.md#receipt-inbox)补齐[持久化收件和按票重放](../labs/python-carrier-create-unknown/verify.py)。见[中断测试](../labs/python-carrier-create-unknown/verify_restart.py)、[命令与结果](../labs/python-carrier-create-unknown/README.md#receipt-inbox)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ee3e187d4fc6847de16c415ebea0cdac54eaeb6b)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、回环 HTTP 合成承运端。两条例程各连跑三次，合入后各复跑一次。WAL 下 B 收件后、冲突和处理结果提交前、恢复提交后分别强停。另验写入中止。新进程保留 A、只记一份 B 并返回待核查，整票仅两次查询、零次创建。B 首次收件失败时仍可能读到 A 的成功状态，须暂停并要求重投或人工核实。未接真实渠道，未测掉电、跨机接管、人工裁决或交运竞争。

**回归与检索**　原查空、503、8016、回执去重、旧版快照及发送前后中断均通过。JDK 17.0.16、Maven 3.9.11 运行 `./mvnw -B verify`，11 项通过，3 项 Broker 用例跳过。Skill 格式、481 处本地引用、42 个场景和 189 条标注问法通过。按冲突提交前强停、首次收件失败找到对应代码与证据。顺丰生产回调与解锁仍缺实测。另查导入回执、任务接管、续租、Outbox 和 SKU 价格。未安装或调用客户端 Skill。

**清理**　子进程已回收，监听套接字关闭。临时 SQLite、WAL、隔离 Maven、JAR 和构建目录已清。Docker 仅核对清单。远端确认后清理本轮检出、校验依赖和整合时的临时补丁。

## 2026-12-14 21:30（北京时间，Mac）· Nacos 活动文案漏掉剩余金额时保留整版

**选题与入口**　从 `133ff33` 同步。原有[语言包校验](../labs/jdk-localized-template-reload/Verify.java)和接单上限监听分别实测。本轮接通[活动提示热更新](scenarios/localized-promotion-template.md#nacos-listener)，分别核对服务端内容、监听器决策和请求金额。见[监听代码](../labs/nacos-order-config/src/test/java/PromotionTemplateTest.java)、[复跑命令与结果](../labs/nacos-order-config/README.md#promotion-listener)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/98b2d7123b024bc10db08b6c20ab18780dd0299a)。

**实测**　macOS 26.5 arm64、Docker Desktop 27.3.1、JDK 17.0.16、Maven 3.9.11、Nacos Server 和 Java SDK 3.3.1。使用校验过的官方发行包，补齐插件路径后最终版在三个独立单节点实例通过。v2 漏掉详情剩余金额，已有对象两处保留 v1，新订阅暂停展示。v3 修复后两边显示新金额。再发旧版、同版改稿、重复键或原文都不替换 v3。无历史的新对象却接受了重发的 v1。仅同 JVM 两个监听器，未验重启、网络乱序、多实例、前端或本轮默认 Slim 镜像路径。

**回归与检索**　原订单与仓库上限按组隔离，错误摘要在建容器前拒绝。JDK 17.0.16 和 21.0.5 分别拒绝八类坏模板。根项目 `./mvnw -B verify` 通过 11 项，跳过 3 项 Broker 用例。Skill 格式、302 处本地引用、42 个场景及 192 条标注问法通过。按混版和旧版重发找到联调证据，跨机房重启仍缺实测。另查仓区配额、发货租约、承运回执和访问看板。未安装或调用客户端 Skill。

**清理**　含启动排查在内的 7 个容器已按 ID 核实移除，无残留端口监听。未拉取或删除镜像。已清理发行包、隔离 Maven、JAR、SDK 测试数据和构建目录。远端确认后清理一次性检出与校验依赖。

## 2026-12-14 22:00（北京时间）· 商城真实零价与未定价的续页

**选题与入口**　先同步 main 检查首页、组件、Skill、场景、待办及近期记录。接续价格发布验证：上一轮用 NULL 区分未定价，未验跨进 NULL 分组的续页。既有会员报价版本是相邻方案，不代替本轮边界。[MySQL NULL](https://dev.mysql.com/doc/refman/8.0/en/working-with-null.html)、[LIMIT 排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html)及 [8.0.46 ORDER BY 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/order_by.test)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ffb579a1f0a730de172df716ad52f6c2c5011e38)。

**实测**　托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。两次 `sh labs/mysql-sku-price-publication/verify.sh --page`、原无参扩列及回填回归通过。默认升序把无价排前，COALESCE 把真零与无价合并，普通二元游标到不了 NULL；明确分支后每页两项 2/1 → 4/3 → 5/6。同价并排、真正零价保留、NULL 不变。发布两项后独立读取的实时游标重复 2、漏新增低价 5，同一 REPEATABLE READ 只读事务保持原三页。只验证库内数据与固定快照语义，无真实 Web/Java、快照版本服务、性能或线上价格变更。

**Skill 与清理**　42 场景、193 案例，按「真实零价和空价翻页」找到新段落、代码与实测；格式、原生发现的缺失与启用均通过，无客户端模型调用。记录镜像和生成物基线；三个临时实例、下载和解包目录已清，无 JAR 或 Docker 镜像，不动共享缓存。非强推，核对远端再移除检出。

## 2026-12-14 22:00（北京时间，Mac）· Nacos 重发旧文案时恢复已提交版本

**选题与入口**　从 `5840b52` 同步，快进合入 SKU 空价分页及记录 `6ee6ae1`。上轮新订阅会接受旧版，本轮接续[活动文案重启恢复](scenarios/localized-promotion-template.md#nacos-restart)。见[本地快照](../labs/nacos-order-config/src/test/java/PromotionCheckpoint.java)、[跨进程验证](../labs/nacos-order-config/src/test/java/PromotionRestartTest.java)、[运行命令与证据](../labs/nacos-order-config/README.md#promotion-restart)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ce73fafa5627c895b586a5726d232394cf36174f)。

**实测**　macOS 26.5 arm64、Docker Desktop 27.3.1、JDK 17.0.16、Maven 3.9.11、Nacos Server 和 Java SDK 3.3.1。用校验过的官方发行包在三个独立单节点实例复跑，每次 4 项通过。强停订阅进程时，若 v4 尚未替换正式文件则重启恢复 v3，已替换但内存尚未切换则恢复 v4。两处金额均核对。重发 v1、同版改稿和无效 v5 均未覆盖 v4，有效 v6 生效。同一快照拒绝第二个写者，原进程退出后可接管。完整旧备份覆盖仍可回退，需要独立版本记录。未测掉电、跨机恢复或本轮默认 Slim 镜像路径。

**回归与检索**　订单与仓库上限隔离、原文案监听均通过。根项目 `./mvnw -B verify` 通过 11 项，跳过 3 项 Broker 用例。Skill 格式、318 处本地引用、42 个场景和 196 条标注问法通过。按重启、双写、旧备份找回证据，跨机房恢复仍标缺口。另查 SKU 分页、仓区配额、发货租约、承运回执和访问看板。未安装或调用客户端 Skill。

**清理**　4 个本轮容器均按 ID 确认移除，测试进程退出，回环端口已释放。未拉取或删除镜像。已清理发行包、隔离 Maven、JAR、SDK 测试数据和构建目录。远端确认后清理一次性检出与校验依赖。

## 2026-12-14 22:30（北京时间，Mac）· 退款提交后进程被强停，重开还能查到吗？

**选题与入口**　从 `dd46369` 同步。原有异常回滚和正常关闭都无法解释提交返回后申请消失的情况。接续[单行退款强停核账](scenarios/partial-refund-budget.md#h2-crash)，复用原冻结和结算事务。见[提交边界测试](../labs/h2-refund-pending-line/CrashRecovery.java)、[命令与逐项证据](../labs/h2-refund-pending-line/README.md#crash-recovery)、[组件入口](components/database-connectivity.md)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6a2611f5917852b33bba9bac778a3054124d018b)。

**实测**　macOS 26.5 arm64、JDK 21.0.5、H2 2.3.232。运行 `sh labs/h2-refund-pending-line/verify.sh --crash`，最终版四次各强停六个写进程，退出码均为 137。默认延迟的两个独立文件库分别出现冻结消失、成功退回未决。时序改变可能保留写入。第三个库设置 `WRITE_DELAY=0`，冻结与结算在提交前强停保留前态，提交返回后强停读到后态。未知挡住 B，同号成功重复确认只记一次，A 333 分、B 667 分合计 3 件 1000 分。仅合成渠道结果，未测提交内部故障、掉电或支付渠道。

**回归与检索**　无参数与 `--restart` 通过。根项目 Maven 3.9.11 执行 `./mvnw -B verify`，11 项通过、3 项 Broker 用例跳过。Skill 格式、1092 处本地引用、42 个场景和 200 条标注问法通过。区分本地记账、首发回包和整机掉电，抽查运单、佣金、关单、活动文案与发货租约。未安装或调用客户端 Skill。

**清理**　测试进程均退出，文件库、临时 JAR、编译目录和隔离 Maven 已移除。Docker 仅核查基线。远端确认后清理一次性检出与校验依赖。

## 2026-12-14 23:00（北京时间）· 较小自增号晚提交，发货事件不该漏

**选题与入口**　先同步 main 查场景、组件、Skill、待办及近期证据。原 MySQL＋JetStream 已验证发送标记和消费者重放，但尚未覆盖错误扫描进度让事件永不投递。接续现有同库待发事件教程，复用原任务身份、领取代数和下游代码，增加两事务反序提交对照。[MySQL 自增](https://dev.mysql.com/doc/refman/8.0/en/innodb-auto-increment-handling.html) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [JetStream](https://docs.nats.io/nats-concepts/jetstream) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8b0a9123338fd777a2f819bb613df09eac8a01d0)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS、nats-py 2.13.0、JetStream 2.15.3。两次 `sh labs/nats-mysql-shipment-outbox/verify.sh --late-commit` 和无参回归通过。1 先分配、2 先提交；下游先见 202/12，1 提交后用进度 2 查仍为空。现有按待发与租约扫描、发布并标记，补得 201/7；JetStream 序号 1、2，两个业务投影各一条，无待 ACK。无严格按业务顺序、真实发货、集群或吞吐保证。

**Skill 与清理**　42 场景、201 案例，能按晚提交定位原场景与可运行联调；格式和原生发现开关通过，无客户端模型调用。记录生成物/镜像基线，三组 SQL 与 JetStream、独立下载和解包已清，无 Docker 或 JAR，不动共享缓存。非强推，核对远端后移除一次性检出。

## 2026-12-14 23:00（北京时间，Mac）· 退出后恢复旧 RDB，怎样保留其他设备的登录

**选题与入口**　从 `2ce3d7c` 同步，快进合入发货 Outbox 晚提交和记录 `97a2a2d`。原有保留数据与空库对照没有覆盖恢复早于退出的快照。接续[登录恢复](scenarios/login-session-availability.md#stale-rdb)，新增可选的[同机活跃会话表](../labs/redis-session-outage/active_sessions.py)。见[接入位置](../labs/redis-session-outage/app.py)、[恢复断言](../labs/redis-session-outage/verify.py)、[运行命令与证据](../labs/redis-session-outage/README.md#stale-rdb)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5e0783db00accb284ba3c8721a6811b456cde22f)。

**实测**　macOS 26.5 arm64、Python 3.13.7、redis-py 5.2.1、Redis 7.4.2、SQLite 3.50.4。最终版两次运行 `sh labs/redis-session-outage/verify.sh`。退出已返回 204，恢复旧快照后单库从 401 回到 200。保留当前 SQLite 时，已退出的 A 为 401，仍有效的 B 为 200，快照后新登录缺 Redis 键为 401。同时恢复两份旧备份则 A 为 200。另验退出部分完成后重试、表被锁、缺文件、用户不匹配及过期。只用回环合成账号，未验多主机撤销、Sentinel 或真实身份源。

**回归与检索**　原有停库、空库、过期、断连、读取超时及清理通过。根 Maven 3.9.11 验证通过 11 项，跳过 3 项 Broker 用例。Skill 格式、1220 处本地引用、42 个场景和 207 条标注问法通过。区分旧会话、旧库存与页面缓存，回查发货晚提交、退款和文案恢复。未安装或调用客户端 Skill。

**清理**　已核对测试进程退出，临时 RDB、SQLite、Redis 源码与编译目录、虚拟环境、隔离 Maven 和 JAR 已清理。Docker 只读清点。远端确认后移除一次性检出与校验依赖。

## 2026-12-15 00:00（北京时间）· 已签收后晚到的发货快照不能覆盖

**选题与入口**　同步 main 核对场景、组件、Skill、待办及原验证。上一轮验证异单晚提交补发，并不保证同单不同版本的送达顺序；本轮明确快照可跳旧版，但增量和逐步副作用不可以。复用场景、隔离 Broker 与 MySQL 事务脚手架。[JetStream 消费者](https://docs.nats.io/nats-concepts/jetstream/consumers) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bfea05b9b5bb3cbf41272227df1ab6167b2088a5)。

**实测**　托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TLS、JetStream 2.15.3。两次 `sh labs/nats-mysql-shipment-outbox/verify.sh --status-snapshot` 与一次 `--late-commit` 回归通过。201 的 v2 签收先到，提交后漏 ACK 产生真实同流序号重投，保持原值；晚到 v1 序号更高却被忽略。重复 v2 异内容留一条冲突、202 的 v1 独立生效。无待 ACK。未验真实权威生产者、跨库、严格连续增量或真实发货。

**Skill 与清理**　42 场景、208 案例，能从签收倒退命中原场景及可运行证据；格式和原生发现开关通过，无客户端模型调用。记录生成物与镜像基线，三组 MySQL/NATS、下载与解包已清；无 JAR、无 Docker、不动缓存。非强推，核对远端后移除检出。

## 2026-12-15 00:00（北京时间，Mac）· 同批发货表同名、错仓与末行回滚

**选题与入口**　从 `3af5917` 同步，快进合入发货状态快照及记录 `6fd279c`。已有 Java 接口只允许单工作簿。针对必须收齐多份文件的批次，复用两列运单模板，新增[按仓验单和整批登记](scenarios/shipment-file-import.md#multi-file-batch)。见[事务入口](../labs/openpyxl-shipment-text-ids/register_batch.py)、[测试](../labs/openpyxl-shipment-text-ids/test_register_batch.py)、[最小调用与证据](../labs/openpyxl-shipment-text-ids/README.md#multi-file-batch)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4858b65e87f969818d4d8b099bf38ce3ae2a0e8b)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、et-xmlfile 2.0.0、SQLite 3.50.4。两张同名表互换后全批总数与明细不变，逐片核对拒绝。末行触发数据库错误时，前三行明细和回执全部回滚。原批重试得到一张回执、四行八件。并发同内容仅登记一次，分仓不同则一方冲突。旧入口接受的隐藏目标页已拒绝。仅实测单机暂存小表，未联调多文件 HTTP、真实清单来源或交运。

**回归与检索**　运行 `python3 -B -m unittest discover -s labs/openpyxl-shipment-text-ids -v`，18 项三次通过，整合后复跑仍通过。另跑工作表范围示例和最小调用。根 Maven 3.9.11 通过 11 项，跳过 3 项 Broker 用例。Skill 格式、1212 处本地引用、42 个场景和 213 条标注问法通过。区分单文件上传、分仓整批登记和发货通知，抽查库存、登录及退款。未安装或调用客户端 Skill。

**清理**　测试进程退出，合成 XLSX、SQLite、构建目录、隔离 Maven 和 JAR 已清理。Docker 只读清点。远端确认后移除一次性检出与隔离 Python 依赖。

## 2026-12-15 00:30（北京时间，Mac）· 同名发货表一次上传，拒绝重复字段并按原批次恢复

前一轮从已暂存文件开始。若 HTTP 接收时就折叠了重复字段，后续验单看不到多传的那一份。本轮补齐[同一请求接收多份工作簿](scenarios/shipment-file-import.md#multipart-batch)，保留原有 Spring 单表限制。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bc22a33dc124c487716a1949d84e9872f9392698) · [运行命令及核对结果](../labs/openpyxl-shipment-text-ids/README.md#multipart-batch)

macOS 26.5 arm64、CPython 3.13.7、Werkzeug 3.1.9、openpyxl 3.1.5 与 SQLite 3.50.4 通过本机回环 HTTP 联调。对照副本使用普通 `items()` 时重复东仓误获 201，保留全部值后返回 400 且零写入。分片超限返回 413，逐流关闭使资源警告从 8 条降至 0 条。第四行失败后两表为空，原号重交成功。客户端未读响应即断开，查询后逆序重交仍为一份回执、四行八件。仅验证同次请求与合成小表，未验证跨请求续传、生产鉴权、HTTP 并发或 MySQL 多文件整批导入。

全新虚拟环境按教程通过 18 项回归及 5 项 HTTP 测试。根项目 Maven 11 项通过，3 项 Broker 测试跳过。Skill 格式与链接检查通过，42 个场景、217 条标注案例通过。同名上传、重复字段和断线重交均可找到[回环实测](../labs/openpyxl-shipment-text-ids/verify_http.py)，跨请求续传保留缺口。另抽查单表、已暂存文件、发货通知、库存、登录和退款。未安装或调用客户端 Skill。

已核实测试进程退出，清理本轮工作簿、SQLite 文件、暂存目录、临时虚拟环境、对照副本、JAR 和独立 Maven 目录。Docker 只做基线清点。发布核实、CI 与检出清理结果另记在本轮本机活动记录。

## 2026-12-15 01:00（北京时间）· 装箱增量先收件，补齐缺口再加件数

**选题与入口**　同步 main 检查首页、组件、场景、Skill、待办、近期提交。上一轮完整状态快照允许忽略早版，但装箱增量若同样忽略就丢件数；本轮复用 MySQL＋JetStream 例程，验证先持久收件、再推进连续位置。[JetStream Pull 消费](https://docs.nats.io/learn/jetstream/pull-consumers) · [NATS 2.15.3](https://github.com/nats-io/nats-server/releases/tag/v2.15.3) · [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0bbe69e932119ab0d93bd6d87e64dd154fcf398a)。

**实测**　托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、nats-py 2.13.0、MySQL 8.0.46 InnoDB 回环 TLS、JetStream 2.15.3。两次 `sh labs/nats-mysql-shipment-outbox/verify.sh --ordered-delta` 和一次快照回归通过。201 第 3 条入库且换连接仍在，累计 0；第 1 条到累计 4，第 2 条注入异常则回滚、NAK 触发真重投，顺序应用 2 和 3 后累计 12；重放或异量冲突不多加，另一发货单累计 2，无待 ACK。未验证实际补查、生产装箱、集群、多消费者负载或进程故障。

**Skill 与清理**　42 场景、218 案例，缺第 2 条的新问法能命中场景、例程及证据；格式和原生发现开关通过，无客户端模型调用。镜像与生成物已记录基线，三组 MySQL/NATS、下载与解包已清；无 JAR、无 Docker、不动缓存。非强推，核对远端后移除检出。

## 2026-12-15 01:30（北京时间，Mac）· 领奖有流水却没加分，先查余额变动再推进

[循环领奖](scenarios/repeatable-reward-claim.md#missing-points-account)的外部积分例程没有检查余额行是否存在。旧版对照中，第三轮应加 15 分，删除测试账户后发放和查询都返回 200，余额表仍为空，页面却从 110/30 跳到 110/40。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6cb0bf58b9a131a792a03662012e08038fc05215) · [运行命令与证据](../labs/mysql-repeatable-reward-claim/README.md#missing-points-account)

macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 与回环 HTTP 实测。修复后缺账户返回 409。触发器使实际增量变成 0 分或 1 分，均回滚流水和余额。核清后恢复测试账户，重新读取原意图并按原号重交，重放后仍只有 30 分和三条流水。旧流水无入账证据时查询和重交均不推进。只验证合成服务和隔离测试账户，未连接真实积分供应商，未做历史自动修账或审批。

[外部积分测试](../labs/mysql-repeatable-reward-claim/verify_external.py)预解包两次和冷下载一次均通过。同库领奖、作废拦截、共享启动器的佣金结算回归通过。根项目 Maven 11 项通过，3 项 Broker 测试跳过。Skill 格式与链接检查通过，42 个场景、222 条标注案例通过。另抽查到账丢回包、进度重复、发货、库存、登录和退款。未安装或调用客户端 Skill。

已核对本轮进程退出，清理临时数据库、MySQL 发行包、对照副本、JAR、独立 Maven 目录和临时配置。未使用 Docker 启动实例。远端提交、CI 和检出清理结果另记在本轮本机活动记录。

## 2026-12-15 02:00（北京时间）· 独立权威版本挡住旧活动文案回退

**选题与入口**　同步最新 main 后查看场景、组件、Skill、待办和已有 Nacos 订阅证据。现有本机原子文件不能识别完整、格式正确却已经过时的备份。本轮验证独立 MySQL 发布记录与 Java 模板验收，不写 Nacos。[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [Connector/J TLS](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-security.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/399a4520701052d8a547e9f91936a4ece83be0e5)。

**实测**　托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Connector/J 8.4.0、MySQL 8.0.46 InnoDB 回环 TLS、CPython 3.12.16、PyMySQL 1.1.2。两次 `sh labs/mysql-promotion-release-authority/verify.sh` 及原 JDK 独立回归。两个实际分离 JVM：发布端批准 v4 并拒绝晚 v3、同版异文和坏 v5；新 JVM 读取完整旧文件 v3 或同版不同摘要，只用权威 v4 渲染两条印尼语提示。缺批准记录不展示；非 Nacos 回调、外部审批、真实节点切换或数据库恢复。

**Skill 与清理**　42 场景、223 案例，按旧备份回退命中场景、命令和证据；格式及原生发现开关均通过，无模型调用。记录基线，移除两个临时实例、JAR 下载及复制、编译产物、测试目录；无 Docker 镜像，不动共享缓存。验证远端后删除一次性检出。

## 2026-12-15 02:00（北京时间，Mac）· 两仓 YAML 分开更新，一次拣货始终用同一版

[仓区配额热更新](scenarios/warehouse-quota-reload.md#yaml-file-release)已有单文件解析和 MySQL 事务方案，分仓文件交付与线程切换缺实测。东、西仓从 12/30 调到 18/24，各有 40 件待拣。逐文件读取实得 18/30，多拣 6 件。请求重读活动值又可能读成 12/24，少拣 6 件。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/616ba5c972c2adbf03ccf22853dbbe1777dc7a29) · [接入、命令与证据](../labs/pyyaml-warehouse-quota/README.md#yaml-file-release)

macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3 [实测](../labs/pyyaml-warehouse-quota/test_release.py)摘要清单和请求快照。西仓替换失败保留旧版，重发原版恢复。并发重载时迟到的第 2 版无法覆盖第 3 版。在途请求仍按 12/30，新请求按 18/24。单文件和多文件均拒绝会被误读成 80 的 `1:20`。只覆盖可信串行发布者和本机线程。完整旧目录绕过发布器还原后，新进程会接受旧版。未验证真实设备、外部版本授权或挂载切换。

独立虚拟环境按教程运行 11 项测试和最小调用，均通过。INI 必填层回归通过，根项目 Maven 11 项通过、3 项 Broker 测试跳过。保留并核对同期活动文案变更。Skill 格式和链接检查通过，42 个场景、228 条标注案例通过。部分交付、迟到重载和整数误读均能找到证据，跨重启防回退保留缺口。未安装或调用客户端 Skill。

已核对测试进程退出，清理临时 YAML、清单、虚拟环境、对照副本、JAR、独立 Maven 目录和临时配置。Docker 只核查基线。远端、CI 和检出清理结果另记在本轮本机活动记录。

## 2026-12-15 02:30（北京时间，Mac）· 配额收紧后，阻止旧备份和迟到的拣货计划

上轮已证实整套旧 YAML 恢复后，新进程无法凭本地摘要识别回退。本轮补齐[拣货计划按批准版登记](scenarios/warehouse-quota-reload.md#etcd-picking-admission)。在一笔 etcd 事务中核对批准键的修改修订和尝试号是否空闲，再写计划。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/17dba98881b026a9ee52559cb7fab65e0432a8a3) · [接入、运行和核对](../labs/pyyaml-warehouse-quota/README.md#etcd-picking-admission)

macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3 和 etcd 3.6.8 [单节点回环实测](../labs/pyyaml-warehouse-quota/verify_etcd.py)。批准额度从 12/30 降到 9/21，校验后才切版和新进程重读旧目录均未写入旧计划。未提交的原号重算为 9/21。两个 Worker 同号只创建一次，已提交但主动关闭连接不读回包时仅返回原回执。失联用未监听端口验证暂停。未验真实设备、跨库库存、集群分区或 etcd 与文件一起回退。

新例程两次直接运行和一次全新虚拟环境冷下载通过。原有 11 项 YAML 测试及打包路由条件写回归通过。根项目 Maven 11 项通过，3 项 Broker 测试跳过。Skill 格式和链接检查通过，42 个场景、232 条标注案例通过。重启、审批切换、同号竞争和失联可查到证据。另抽查本地文件、引用回收、文案、积分、库存和登录，未安装或调用客户端 Skill。

已核实本轮进程退出，清理临时 etcd 节点数据和发行包、YAML、虚拟环境、JAR、隔离 Maven 目录和配置。Docker 仅核查基线。推送、CI 和检出清理结果另记本机活动记录。

## 2026-12-15 03:00（北京时间）· 清理邀请榜旧版不删现行版

[邀请贡献榜](scenarios/invite-contribution-ranking.md#active-snapshot-retention)已有分页和删除后刷新，缺少发布与回收同时运行时的保护。本轮补齐同范围指针锁、退役留存、首页单语句取版本及空榜外键保护。小榜适用；仅需要实时榜首可不保留历史。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7c6de527502c3f46066bf9f05a3892470e64fcd1) · [运行命令与范围](../labs/mysql-invite-ranking/README.md#active-snapshot-retention)

OpenAI 托管云 Linux x86_64，Python 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB/TLS。运行 `sh labs/mysql-invite-ranking/verify.sh`。同范围撞发布锁返回 3572，不同范围可查；切版回滚不退役。旧第 2 页总数 5、2 条，在十分钟逻辑到期前 1 微秒不删、删除回滚后可读；提交后提示刷新，现行版保留，空版直接删头返回 1451。未等真实十分钟，未联调清理调度、API 或线上大榜。既有榜单分页、消费筛选和旧版回归通过。

Skill 格式、链接和 42 场景/233 用例通过；临时项目发现开启/关闭均核对，未执行客户端模型调用。测试实例和数据目录退出并删除，清理本轮 MySQL 包、驱动和解包目录；JAR 基线无变化，云电脑没有 Docker。远端核对及临时检出清理由 Activity 记录。

## 2026-12-15 03:00（北京时间，Mac）· 同一个镜像有几条 amd64 路径，清理后还能复查吗

**选题与入口**　从 `e56c975` 同步，快进保留邀请榜快照回收改动至 `7ac27a8`。目标仓库的直接检查遇到未决分支会暂停，单查一个叶子仍可能漏掉另一份构建。新增[按根摘要逐层核对](scenarios/registry-image-platform.md#tree-audit)，区分重复路径、多份制品与缺失分支。见[组件入口](components/docker-build.md)、[检查器](../labs/oci-registry-platform-gate/platform_gate.py)、[夹具及断言](../labs/oci-registry-platform-gate/verify.py)、[命令与证据](../labs/oci-registry-platform-gate/README.md#tree-audit)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/28e770edda048f36073a35f53c38900ead1f586c)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、Go 1.24.2、Distribution 3.0.0。执行 `sh labs/oci-registry-platform-gate/verify.sh`，另传固定源码归档，整合后再次通过。真实回环仓库中 5 个节点、2 个叶子，命中一条含 4 个摘要的路径。重复路径与两个同配置不同摘要的候选均暂停。已有直接命中时删除另一个子索引，命令行退出 1，标准输出为空，报 404 并给出根与子摘要。恢复原始内容后按原根重查，结果相同。仅核对元数据，未测 Linux 入口、签名、节点拉取和启动或云仓库。

**回归与检索**　7 种异常交换顺序、深度 8/9 和节点数 64/65 边界通过，原有 12 组未决、改 tag、单镜像和停服检查通过。JDK 21.0.5、Maven 3.9.11 根项目通过 11 项，跳过 3 项 Broker 用例。Skill 文件头、925 处本地引用、42 个场景和 237 条标注问法通过。演练唯一命中、重复路径和分支丢失，均找到示例与证据。containerd 选取启动未命中实测。抽查邀请榜、仓区配额、库存与登录。未安装或调用客户端 Skill。

**清理**　6 个临时 Registry 和构建进程均已退出，测试存储、源码包、Go 构建、JAR 和隔离 Maven 已清理。Docker 仅清点。远端核实后移除一次性检出和校验依赖。

## 2026-12-15 04:00（北京时间）· 并行关单遇到支付锁，先处理后面的单

[订单到期关单](scenarios/order-unpaid-timeout.md#mysql-parallel-close)已有单轮分页和坏单退避，缺多个补扫 Worker 被支付锁挡住时的业务证据。同库小事务按到期索引跳锁、领单及释库；后续重扫不跨轮保存水位。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a9629beb9d54c5ed89dc4e47a1c94c25624ff7d4) · [运行与范围](../labs/mysql-order-timeout/README.md#parallel-close)

OpenAI 托管云 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB/TLS。执行 `sh labs/mysql-order-timeout/verify.sh --parallel`：支付持有 1、2 时不同连接关闭 3、4；订单 6 的第二个 SKU 返回锁超时 1205，整笔回滚至待支付/7、11，解除后只还一次至 10、15。空结果之后再扫补关 1，已付 2 与未到期 5 不变。另跑原脚本默认、`--bounded-scan` 和 `--backoff`，均通过。未验真实支付、生产调度、热点负载或坏单退避联调。

Skill 格式、链接及 42 场景/238 用例通过，问法能找到领取 SQL、事务和证据；本机临时发现开关均核对，未调用客户端模型。隔离 MySQL 和私有目录已退出删除，清理包、驱动和解包目录；JAR 基线无变化，云电脑无 Docker。远端核对及检出清理见 Activity。

## 2026-12-15 04:00（北京时间，Mac）· 发货提醒从旧 RDB 恢复，已确认的重现、新投递的丢失

**选题与入口**　从 `4f3ee47` 同步，快进至 `09a3cfe`，保留并行关单更新。已有裁剪、空库重建及接管游标实验，缺少恢复出旧消费组时的业务核对。新增[发货恢复选型](scenarios/shipment-task-lease-recovery.md#rdb-rollback)、[运行与证据](../labs/redis-mysql-shipment-trim-recovery/README.md#rdb-rollback)、[快照例程](../labs/redis-mysql-shipment-trim-recovery/verify_rdb.py)与[回执保护](../labs/redis-mysql-shipment-trim-recovery/verify_trim.py)。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c7614b9d3f21cd89f6f7929e28f6e2226fa7540a)。

**联调**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、Redis 7.4.12、MySQL 8.0.46 InnoDB/TLS。运行 `sh labs/redis-mysql-shipment-trim-recovery/verify.sh --rdb`，预取、直接下载与整合后复跑均通过。恢复旧 RDB 后，已确认的 101 重现，回执不符时保留待确认，修复后重放。待确认归零时 102 仍是 READY，补扫两次后只新增一件。再次恢复后独立连接确认两任务各一件。另用 `python3 -O` 对照，旧代码在结果缺失和件数不符时都返回 REPLAY，显式校验均拒绝。仅实测 Redis 单独回退和同库效果，未测 AOF、双库回退、故障转移或承运商。

**回归与检索**　复跑裁剪、重建与游标。复用 Mac 临时 MySQL 启动逻辑，循环领奖、作废与外部积分例程均通过。JDK 21.0.5 与 Maven 3.9.11 通过 11 项，跳过 3 项 Broker 测试。Skill 文件头、1274 处本地引用、42 个场景及 242 条标注问法通过。演练旧提醒复现、新任务漏投和已完成回执不符，均找到示例与证据。双库回退后承运商恰好一次无证据。抽查并行关单、查单、登录及领奖。未安装或调用客户端 Skill。

**清理**　临时实例和构建进程已退出，RDB、数据库、归档、解包目录、隔离 Maven 和 JAR 已移除，Docker 仅清点。远端核实后移除一次性检出和校验依赖。

## 2026-12-15 04:30（北京时间，Mac）· 两页行情重复成交，页尾冲突不留下半页价格

**选题与入口**　从 `193978c` 同步。原有 Go 校验与 MySQL 排行分别通过，仍缺跨页重放及整页回滚证据。新增[同评级入榜流程](scenarios/card-grade-return.md#page-replay)，用 [Go 回环读取命令](../labs/go-card-feed-intake/cmd/grade-page/main.go)接入[事件、成交与进度事务](../labs/mysql-card-grade-return/feed_import.py)，复用原窗口查询。见[断言](../labs/mysql-card-grade-return/verify_feed.py)、[步骤和输出](../labs/mysql-card-grade-return/README.md#page-replay)与[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1ea7e378c577756e9faab37d06c15ed0ff573e42)。

**联调**　macOS 26.5 arm64、Go 1.24.2、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。运行 `sh labs/mysql-card-grade-return/verify.sh --feed`，预取、直接下载与文档复跑均通过。页尾改价、改时刻或改变分类，前两笔一起回滚。无关主键冲突 1062 也未推进进度。两个连接提交同一更正页，一次应用、一次重放。独立连接查到 5 份回执、4 笔成交，PSA 9 保留 499.9999 前价，最新 500 在中档，PSA 10 为 900 到 1000。回执存在但成交被改动时拒绝重放。仅合成不可变事件、稳定分页和固定映射，未接真实行情、BI 或历史修订发布。

**回归与检索**　原 MySQL 排行两次通过，Go 输入测试与竞态检查、vet、gofmt 通过。JDK 21.0.5、Maven 3.9.11 通过 11 项，跳过 3 项 Broker 测试。Skill 文件头、1258 处本地引用、42 个场景和 246 条标注问法通过。跨页重号、页尾冲突与落库异常均找到实现和证据。真实市场挂牌转成交自动改榜无实测。另查单页字段冲突、四位精度、日末估值、商城分页与发货恢复。未安装或调用客户端 Skill。

**清理**　临时 MySQL 与回环 HTTP 均已停止，测试目录、数据库包和解包、Go 读取程序、独立 Go 和 Maven 缓存及 JAR 已清理。Docker 仅清点。远端核实后移除一次性检出和校验依赖。

## 2026-12-15 05:00（北京时间）· Java 推荐接口区分免费和未定价

[商城 SKU 价格发布](scenarios/catalog-sku-price-publication.md#nullable-price-dto)此前只测了库内价和分页，本轮补齐数据库到 Java JSON 的边界。已发布且上架才聚合，以 BigDecimal 保留 SQL NULL，在展示 DTO 显式带出未定价状态和空值；新契约可用十进制串，既有数字字段不直接换型。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9b0f02704c9d8a3b88ddc6106dece3cc3f452111) · [运行与范围](../labs/mysql-sku-price-publication/README.md#nullable-price-dto)

OpenAI 托管云 Linux x86_64，JDK 21.0.13.1、Python 3.12.16、MySQL 8.0.46/InnoDB/TLS、Connector/J 8.4.0、Jackson 3.3.0。执行 `sh labs/mysql-sku-price-publication/verify.sh --dto`，真零与无价在基础类型读法都得到 0；实测 JSON 区分 19.99、0.00 和显式 null（即使全局省略 null）。定价未提交仍 null，提交为 17.49，下架又 null，另一免费品不变。默认扩列与 `--page` 回归通过。未验 HTTP、MyBatis、旧客户端兼容或缓存。

Skill 格式、链接及 42 场景/247 用例通过，临时项目发现开关核对，未调用客户端模型。三次隔离 MySQL 实例退出并清理，一次性 MySQL 与驱动目录、临时信任库、5 份此次下载的 JAR 已删除，仓库 JAR 基线无变化，云电脑无 Docker。远端核对及检出清理见 Activity。

## 2026-12-15 05:00（北京时间，Mac）· 首页看板缺日时核对来源再补零

**选题与入口**　从 `eb223e9` 同步，快进保留并发的 SKU 空价接口和记录 `7991de4`。首页看板只查同版冲突时，缺了一天的批次仍会发布。补上[零访问与采集断档的选择依据](scenarios/visit-pv-uv.md#coverage-gate)、[双向对账](../labs/clickhouse-visit-pv-uv/coverage-check.sql)、[发布例程](../labs/clickhouse-visit-pv-uv/verify_coverage.py)和[执行证据](../labs/clickhouse-visit-pv-uv/README.md#coverage-gate)。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a3c9d254763b37ae4aa0b0e7e641c251697a3b2c)。

**业务实测**　macOS 26.5 arm64、CPython 3.13.7、Docker Desktop 27.3.1、ClickHouse Server 22.8.21.38。执行 `python3 -B labs/clickhouse-visit-pv-uv/verify_docker.py --coverage`，最终版本在两个独立容器复验。少一天、等量替换撤销、改内容或同版冲突均保留第 2 批。收齐后从 3 PV 变为 2，登录 UV 仍为 1。六个版本全部丢失与三次访问全部撤销时，单查区间都为 0。前者保留第 7 批，后者在完整对账后发布两天及区间全零。上游凭据为合成输入。未联调真实采集，无法由此证明上游无漏报，未验并发发布、跨分片及 BI。

**回归与检索**　默认访问、同名功能、修正重算和冲突发布均通过。根项目 Maven 3.9.11 通过 11 项，缺少 RocketMQ 主题跳过 3 项。Skill 格式、1083 处本地引用、42 个场景和 250 条标注问法通过。缺日和等量漏撤销可查到完整证据，两端同时漏数保留缺口。另抽查日末卡价、SKU 空价与发货旧快照。未安装或调用客户端 Skill。

**清理**　复用本机已有镜像。12 个隔离容器已按身份移除，所有测试进程退出，构建产物、JAR、临时配置与隔离 Maven 已清理。远端确认后再移除本轮检出及临时校验依赖。

## 2026-12-15 05:30（北京时间，Mac）· 第二份运单还没入库，重启后怎样防止误放行

**选题与入口**　从 `1ebfb2b` 同步。原有收件箱可恢复已提交的回执，首次写失败时单读旧记录仍会得到 `FOUND`。为[快递复查](scenarios/carrier-create-unknown.md#receipt-redelivery)增加[预登记、持久重投及关联后确认](../labs/python-carrier-create-unknown/verify_delivery.py)，复用[原有分类和冲突处理](../labs/python-carrier-create-unknown/verify.py)。见[运行命令与输出](../labs/python-carrier-create-unknown/README.md#receipt-redelivery)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4c9625820b63d8a27908f2154a36af1346dc0c1b)。

**业务实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL、NATS Server 2.15.3、nats-py 2.13.0。原消息在首次收件前、关联前、确认前三次强停消费者，另正常重启一次消息服务。第 4 次投递确认后，原主单 A 未改，B 仅一条冲突，整票仍待核查。另一票先于绑定到达，随后注入收件写入失败，第 3 次复用原行。正文错票时未确认且两边数据不变。限单机、每票一份额外复查、合成回执。未验真实承运商、发布前丢失、发布确认丢失后补绑、跨机或实际交运。

**回归与检索**　最终版本四次通过，含独立安装和已有依赖两条运行路径。原回环 HTTP、SQLite 进程强停两例分别回归。根项目 Maven 3.9.11 通过 11 项，跳过 3 项 RocketMQ 主题用例。Skill 格式、1282 处本地引用、42 个场景和 254 条标注问法通过。首次收件前中断、绑定迟到和待确认归零均可检索，未发布且无副本的渠道回包保留缺口。另查发货 Outbox、首页补零和租约恢复。未安装或调用客户端 Skill。

**清理**　本轮服务与测试进程已退出，临时 JetStream 存储、SQLite 文件、归档、独立安装目录、构建产物、隔离 Maven 和 JAR 已移除。Docker 仅清点。远端确认后移除临时检出和校验依赖。

## 2026-12-15 06:00（北京时间）· 累计 LTV 曲线固定同一批注册用户

[新客首日消费与累计 LTV](scenarios/signup-payment-ltv.md#same-cohort-curve)已有按列过滤未覆盖队列；各点人群不同会制造假下跌。本轮在同条 MySQL 查询按最远天数双源完成情况选共同队列，汇总同时限制分子和分母，保留逐列覆盖和队列明细。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/595a2899cdea97bd0f592b3f6f3ac4ebe5992290) · [运行与范围](../labs/mysql-cohort-payment-ltv/README.md#same-cohort-curve)

OpenAI 托管云 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB/TLS。运行 `sh labs/mysql-cohort-payment-ltv/verify.sh`：按列 9 人 D0 114.33 → 8 人 D1 28.38；固定 8 人则 3.63 → 28.38 分/人。未成熟队列 D0 1000 仍有明细，D1 未知；无共同队列时汇总为空。旧 9 分首日合计、时点与双源标记不变。未接 Quick BI、退款、生产数据或规模压测。

Skill 格式、链接、42 场景/255 案例通过，临时发现开关均核对，无模型调用。测试进程退出、隔离数据库、下载和依赖目录已清理；JAR 基线不变，云电脑无 Docker。远端核对及检出回收见 Activity。

## 2026-12-15 06:30（北京时间，Mac）· 部分退款提交报断线，到底有没有入账

**选题与入口**　从 `b4e03f0` 同步。已有强停例程只覆盖提交前和返回后，补上[退款 JDBC 提交中断](scenarios/partial-refund-budget.md#h2-commit-cut)的两种结果。复用[冻结与结算逻辑](../labs/h2-refund-pending-line/Verify.java)，见[回环断连与新连接核账](../labs/h2-refund-pending-line/CommitDisconnect.java)、[命令与实测输出](../labs/h2-refund-pending-line/README.md#commit-cut)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d144a71924f34793f883e557c34ef6ee4bc27bbb)。

**业务实测**　macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库，`WRITE_DELAY=0`。执行 `sh labs/h2-refund-pending-line/verify.sh --commit-cut`。冻结和结算分别截断上行、下行，四次真实 JDBC 提交均报 90067。截断上行时冻结未生效，结算保留未决。扣住下行时独立连接先读到提交后状态，原连接随后报错。缺申请且没有未发送凭据时拒绝重试。按原号连续两次补记已核实的合成结果，前一组只记一次，后一组无新增。两行分别重开核对 A 333 分、B 667 分，共 3 件 1000 分，未决槽空。未验证掉电、数据库写盘中断、真实渠道或跨行总额。

**回归与检索**　最终版本四次输出一致。基线回滚、正常重启和进程强停用例均回归通过。Maven 3.9.11 通过 11 项，跳过 3 项 RocketMQ 主题用例。Skill 格式、1164 处本地引用、42 个场景和 259 条标注问法通过。区分数据库断连、进程强停、外部退款回包丢失，保留掉电缺口。另抽查运单回执、访问补零和发货租约。未安装或调用客户端 Skill。

**清理**　服务与测试进程已退出，临时文件库、编译类、JAR、根构建与隔离 Maven 均已清理。Docker 仅清点。远端确认后再移除本轮检出与临时校验依赖。

## 2026-12-15 07:00（北京时间）· 兑换返还与新扣分争钱包行

[积分兑换撤销](scenarios/wallet-redemption-reversal.md#spend-vs-reversal)原已验证同向相加，本轮补齐余额有条件的反向写操作。新兑换先锁钱包查原成功记录，再条件减余额并同事务落扣分；现有按原扣账返还不变。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/048189649138159219a057a6ad9a588664c12184) · [接入和运行](../labs/mysql-wallet-reversal-write/README.md#spend-vs-reversal)

OpenAI 托管 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB/TLS。跑 `sh labs/mysql-wallet-reversal-write/verify.sh --spend`，在 MySQL 实际观测钱包锁等待。提交后 1000+8000−7000=2000；回滚后 1000 且无返还或扣分记录，重新返还后原扣分号重试成功；重放不增减、换额拒绝、其他钱包不变。默认和 `--shared-balance` 回归通过。未验真实商城授权、跨库、生产故障或负载。

Skill 格式、链接、42 场景/260 案例通过，临时项目发现开关核对，未调用模型。三个 MySQL 测试实例、私用下载及解包依赖已清理；JAR 基线不变，云电脑无 Docker。远端确认和临时检出清理见 Activity。

## 2026-12-15 07:00（北京时间，Mac）· 合成活动第二页为空，核对分页插件和下架时点

**选题与入口**　已有活动列表验证了候选交集，未解释分页总数异常。基于 `b9f4bad` 同步，快进合入钱包兑换与维护记录至 `a696093`。在[活动候选分页](scenarios/activity-candidate-filter.md#consistent-page)补充[短事务入口与双连接测试](../labs/mybatis-plus-activity-candidates/Paging.java)、[运行与证据](../labs/mybatis-plus-activity-candidates/README.md#consistent-page)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eccf47953b7bb674e2b1de153af49fb3be52a958)。

**实测**　macOS 26.5 arm64、OpenJDK 21.0.5、MyBatis-Plus 3.5.16、Connector/J 8.4.0、MySQL 8.0.46 InnoDB。缺少分页插件时第二页每页一条却得到两条、总数 0。启用后，计数 2 和取第二页之间由另一连接提交下架 102。读已提交事务和可重复读自动提交均读到空页，可重复读短事务仍读到 102。新请求总数 1，第二页为空。参与时仍需复核有效性。未接真实活动服务，未验证跨请求固定版本。

**回归与检索**　运行 `sh labs/mybatis-plus-activity-candidates/verify.sh --pages`，含全新下载和整合后复跑共三次通过。无参数原列表输出与基线一致。根 Maven 通过 11 项，跳过 3 项 RocketMQ 用例。Skill 格式、1132 处本地引用、9 处分页锚点、42 个场景与 264 条标注问法通过。新增三条分页问题命中现有场景，跨请求固定快照判为缺口。抽查原活动列表、钱包等六条问法。未安装或调用客户端 Skill。

**清理**　已核对 11 个进程组退出和 8 个测试目录清除。临时 MySQL、数据、证书、JAR、编译产物、独立驱动与隔离 Maven 已清理。Docker 仅清点。远端核实后清理一次性检出及校验依赖。

## 2026-12-15 08:00（北京时间）· 明确拒绝的旧兑换不会在返还后扣分

[积分兑换终态回执](scenarios/wallet-redemption-reversal.md#terminal-spend-receipt)补齐交互式场景：余额不足也留最终回执，同原号不翻案；与此前显式可重试模式区分。断线结果未知时查原号，不自动新开单。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7df196204402c245dea041de8412ef7971f4b2ad) · [接入和运行](../labs/mysql-wallet-reversal-write/README.md#terminal-spend-receipt)

OpenAI 托管 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB/TLS 与回环 HTTP。`sh labs/mysql-wallet-reversal-write/verify.sh --receipt` 通过：A 拒绝后余额返到 9000，重发仍拒；显式新确认 B 写前断线没有回执，原 B 再试提交后没回包，查原号得成功且余额 2000，重投不变；同号改额拒绝。默认、`--spend` 回归通过。未验生产授权、真实网关、数据库提交断线或线上策略。

Skill 格式、链接、42 场景/265 例通过；临时发现开关核对，未调用模型。三个隔离 MySQL、回环 HTTP、数据、依赖和下载已清理；JAR 基线不变，云电脑无 Docker。远端确认及临时检出回收见 Activity。

## 2026-12-15 08:00（北京时间，Mac）· 关单告警处理器离线，补扫和事后追查分别怎样恢复

**选题与入口**　从 `9f8b5e0` 同步。原上限用例只验证在线订阅，处理器离线时缺少追查证据。新增[关单耗尽告警留存](scenarios/order-unpaid-timeout.md#advisory-store)，区分告警留存和业务补偿。见[离线复核](../labs/nats-mysql-order-timeout/verify_advisory_store.py)、[运行与结果](../labs/nats-mysql-order-timeout/README.md#advisory-store)及[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9716f43b60fcc6ecc9f6a1161d96250988589958)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、JetStream 2.15.3 文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB TLS、PyMySQL 1.1.2。14 号订单的在线告警未补录到后来新建的流。处理器离线时，11、13 各回滚两次，流里有两条告警。主动删除 13 的原正文，停 Broker 后独立扫描关单 14、11、13，每单库存 7/11 恢复到 10/15，二扫为空。复用原存储正常重启读回两条告警，只能定位 11。已付款和未到期对照未改变。未验集群掉电、持久工单、自动死信重投或真实支付。

**回归与检索**　`sh labs/nats-mysql-order-timeout/verify.sh --advisory-store` 预取和全新下载均通过。`--max-deliver` 输出与原用例一致，无参数回归也通过。根 Maven 通过 11 项，跳过 3 项 RocketMQ 用例。Skill 格式、1040 处本地引用和 8 处相关锚点通过。42 个场景、269 条标注问法通过，三条新增问题命中关单，集群掉电自动重投判为缺口。另抽查已付款、运单回执等六条。未安装或调用客户端 Skill。

**清理**　核对 12 个进程组退出、24 个测试目录清除。临时库、文件流、归档、驱动、隔离 Maven、JAR 与根测试产物均已清理。Docker 仅清点。远端核实后移除一次性检出和校验依赖。

## 2026-12-15 08:30（北京时间，Mac）· 两名发布者提交同版配额，批准前后中断如何恢复

**选题与入口**　从 `9921809` 同步。原文件清单要求发布者串行，单个批准键能挡住旧拣货计划，但无法隔离两人写入同一路径的内容。补充[仓区配额同机并发发布](scenarios/warehouse-quota-reload.md#concurrent-publishers)，按版本和具名摘要分别交付候选目录，只有批准键决定生效版本。[发布入口](../labs/pyyaml-warehouse-quota/publishers.py) · [进程与状态断言](../labs/pyyaml-warehouse-quota/verify_publishers.py) · [接入与证据](../labs/pyyaml-warehouse-quota/README.md#concurrent-publishers) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9f1e26e585bea7df881d90c694be0a3159f2ebe7)

**实测**　macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8 单节点。两个发布进程按指定顺序竞争，准备期间仍登记 12/30，9/21 先获批，迟到的 18/24 被拒。分别在请求批准前、etcd 已应答但发布者尚未返回时强停，验证候选不提前生效以及重交不重复写。另验批准键同值重建、损坏西仓文件后暂停新增、原回执重放和重发新版后按 6/15 恢复。仅验同机受信目录与计划登记，未验共享盘、自动回收、掉电或外部派单。

**回归与检索**　`python3 -B labs/pyyaml-warehouse-quota/verify_publishers.py` 两次直接运行及全新下载通过。最小接入、旧登记用例、11 项 YAML 测试和打包路由条件写通过。根 Maven 通过 11 项，跳过 3 项 RocketMQ 用例。Skill 格式、1115 处本地引用和 12 处新锚点引用通过。42 个场景和 274 条标注问法通过，新增四条命中，NFS 跨机回收判为缺口，另抽查八条。未安装或调用客户端 Skill。

**清理**　核对 13 个进程组退出、9 个 etcd 临时数据目录清除。发布候选、下载包、隔离 Maven、JAR 和根测试产物已清理，Docker 只读清点。远端核实后回收检出与校验依赖。

## 2026-12-15 09:00（北京时间）· 子母单部分签收按内部包裹计件

[商城拆包与签收](scenarios/shipment-order-line-allocation.md#child-waybill-signoff)已有原订单行分配、取消和建单，缺运输分组与实物件的区分。补入带承运账号的标签映射与按物理包裹唯一的签收凭证，旧资料缺原行不猜。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f96025d950bf5f06304642de716915d3e82f25f4) · [接入与运行](../labs/mysql-shipment-line-allocation/README.md#child-waybill-signoff)

OpenAI 托管 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB/TLS。`sh labs/mysql-shipment-line-allocation/verify.sh --waybill`：C2、重投、合成组号、C1、别名的已签累计 2/2/2/3/3；原行最终 2+1，错账号、另一租户及老件无分配不推进。默认分配、取消和回环建单恢复回归均通过。未验真实承运回调、分组语义、B站/WMS 或旧表迁移。

Skill 格式、链接及 42 场景/275 案例通过，临时发现开关已核对，未调用模型。两个隔离实例、临时数据及私用下载和解包已清理；JAR 基线不变，云电脑无 Docker。远端确认及临时检出清理见 Activity。

## 2026-12-15 09:00（北京时间，Mac）· 发货表换批次号重传怎样防止运单重复入账

**选题与入口**　从 `5c117cf` 同步，快进合入子母单签收及记录 `6a13da4`。原回执按批次幂等，同表换批实测会把 8 件记成 16 件。针对待办中的跨批冲突，新增[按供应商启用的运单归属检查](scenarios/shipment-file-import.md#waybill-ownership)，保留同批多行与其他供应商的原规则。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/000ed18874b5385ced8613b6f242267fc2de2c74) · [运行与证据](../labs/openpyxl-shipment-text-ids/README.md#waybill-ownership)。

**实测与边界**　macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5、Werkzeug 3.1.9、SQLite 3.50.4。旧账冲突阻止启用。末行撞旧运单返回 409，显式回滚后原账仍为 1 张回执、4 行、8 件，修正后重放合计 15 件。两个连接竞争同一票仅一批成功。新增 7 项及原 18 项、5 项 HTTP 回归通过。根项目 11 项通过，3 项 RocketMQ 跳过。仅验只追加小表与串行回环 HTTP，未验 HTTP 并发、跨账户回收单号或实际交运。

**Skill**　格式和本地链接通过。42 个场景、280 条标注通过索引检查。按换批重传、末行冲突、旧账启用和两批竞争找到示例与证据，回收单号重发保留为空缺。另查同批上传、子母单签收、发货事件、关单和仓区配额。未安装或调用客户端 Skill。

**清理**　测试进程已退出，已清理本轮合成表、临时数据库、两套实验依赖、构建目录、隔离 Maven 和 JAR。Docker 只读清点。远端确认后移除一次性检出及索引校验依赖。

## 2026-12-15 09:30（北京时间，Mac）· 邀请月榜发布后已消费退回待统计

**选题与入口**　从 `d83d53c` 接续待办中的发布者竞争。原示例已检查定时清理与切版争锁，复用旧读视图发布却能让已消费的 99 分在新首页变回 0 分。为[邀请月消费榜](scenarios/invite-contribution-ranking.md#concurrent-spend-publication)补上独立发布事务、锁后核对派发时版本和 Mac ARM64 运行入口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2e670592217d650c40dedf6295fab85aebffbf1b) · [命令、对照和输出](../labs/mysql-invite-ranking/README.md#concurrent-spend-publication)。

**实测与边界**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。多连接交错实测同一范围争锁报 3572，另一邀请人可发布。持锁方提交后拒绝旧任务，回滚后原期望可重试。新首页已消费 99 分、佣金 0 分，旧页仍待统计。原分页、筛选和退役留存回归通过。根项目初次构建在准备依赖时超时，重试 11 项通过、3 项 RocketMQ 跳过。未验实付排名并发发布、跨库对账、真实调度或 新版 Linux 运行结果。

**Skill**　格式与本地链接通过。目录检查 42 个场景、285 条标注。回退、争锁、回滚重试及迟到的首次发布均指向月消费榜。提交断线后凭任务回执认领版本仍是缺口。另查佣金发放、活动分页、仓区配额与发货运单。未安装或调用客户端 Skill。

**清理**　8 个隔离实例及数据目录已清理，进程组均已退出。本轮 MySQL 包、驱动、隔离 Maven 和构建产物已清理。Docker 仅清点。远端确认后移除一次性检出和校验依赖。

## 2026-12-15 10:00（北京时间）· SKU 长编号加 10，目标冲突不留半批

[批量复制 SKU](scenarios/catalog-sku-copy-identity.md)是独立目录写入场景，不混成展示定价。用显式租户和原 ID、Node 精确字符串计划、MySQL 目标唯一键及批次回执。不按同条码进行猜测，也不覆盖目的表。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/635136162aec849ef1e549716d81c1d94d91a501) · [运行与范围](../labs/mysql-sku-copy/README.md)

OpenAI 托管 Linux x86_64、Node.js 24.24.0、Python 3.12.16/PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB/TLS。`sh labs/mysql-sku-copy/verify.sh` 两次隔离运行；最终版直接验证两个合成 ID 的 JS Number 加10无变化，BigInt +10 下发后原样回读。双候选不合并；末条目标被占则新增与回执整体回滚，成功重放不再写，同号改列表拒绝，另一租户不动。另验数值输入、溢出和目标撞源拒绝。未验生产流程、并行发布、真实平台或旧表迁移。

Skill 格式、链接、43 场景/286 案例通过，临时发现开关核对，无模型调用。两个测试实例、数据与独立依赖和下载清理；JAR 基线不变，云电脑无 Docker。远端确认及检出回收见 Activity。

## 2026-12-15 10:30（北京时间，Mac）· 库存同版冲突在物理合并后消失

**选题与入口**　从 `cf88bf9` 同步。原例暂停合并并在两片制造冲突。同片同版在售与删除并存时，替换表合并后却会漏报冲突，非法删除标记 2 还会被旧 SQL 归为在售。补充[库存原始事件留存与报表核对](scenarios/clickhouse-product-current-version.md#retained-stock-evidence)，用普通表、物化视图、替换表和分布式查询联调。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/18f226b9027b4e6a896cd62b6626ac1b948015a0) · [命令与证据](../labs/clickhouse-distributed-product-final/README.md#retained-stock-evidence)。

**实测与边界**　macOS 26.5 arm64、Docker Desktop 27.3.1、CPython 3.13.7、ClickHouse 22.8.21.38 两个单副本分片。核对活跃数据片段和实际行数，左片替换表 8 → 4 行，原始表保留 8 行与两处冲突。删除标记 2 返回 INVALID。已知 7 件时总数为空，更正批次重试和旧版迟到后两片合计 10 件。回归原例可变键、跨片旧版、路由与重投。根项目首次打包超时，重试 11 项通过、3 项 RocketMQ 跳过。未重跑原生 Linux 停片实验，未接真实 DTS、补写或生产水位。

**Skill**　格式与本地链接通过，目录检查 43 个场景、291 条标注。同版冲突、物理合并、非法标记和更正重投可查到 SQL 与断言，原始证据全失无法还原。另查库存展示、历史分类、SKU 复制、日末估值、访问修正和邀请月榜。未安装或调用客户端 Skill。

**清理**　已核查 7 个隔离容器及临时数据移除。保留既有镜像，未新增镜像、卷或网络。进程均已退出，隔离 Maven、临时目录与 JAR 已清理。远端确认后移除一次性检出和校验依赖。

## 2026-12-15 11:00（北京时间）· 改址漏提醒时从待发单补扫

[改址快照](scenarios/shipment-address-snapshot.md#destination-sweep)已有旧版本拦截，但如果新版提醒没到会停住。本轮以 MySQL 当前待发状态做独立有界补扫，复用原意图事务核对版本，接手不改动结果未知的外部调用。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/37402d5ef858925d46c073aa31bcd6e134a0a7ca) · [运行与范围](../labs/mysql-shipment-address-snapshot/README.md#destination-sweep)

OpenAI 托管云 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB/TLS。跑 `sh labs/mysql-shipment-address-snapshot/verify.sh --sweep`：未提交改址对另一连接不可见、回滚无草稿；正式 B 漏提醒，旧 A 无法建意图，补扫仅建版本 2/B，另两单仍 A。再次扫为空，同号重放只读，默认争锁与未知不换号回归通过。未验真实调度、Broker、Outbox 或寄件。

Skill 格式、链接及 43 场景/292 例通过，临时发现开关核对，无模型调用。隔离实例、数据、下载和私用依赖已清理；JAR 基线不变，云电脑无 Docker。远端确认及检出清理见 Activity。

## 2026-12-15 11:00（北京时间，Mac）· 发货对账任务没跑，看板仍显示零差异

**选题与入口**　从 `1d24242` 同步，快进合入发货地址补扫及记录 `9e23d5b`。原实验只看分组写入和删除，任务退出后留存的 0 可能已经过期。新增[发货对账结果时效与缺报](scenarios/shipment-reconciliation-freshness.md)，按业务完成时间和预期仓库名单筛选看板结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/99001ba8df7b78527c43d869c9542c6b64ef66cd) · [运行命令与证据](../labs/prometheus-pushgateway-warehouse-batch/README.md#result-freshness)

**实测与边界**　macOS 26.5 arm64、Python 3.13.7、Pushgateway 1.11.4 与 Prometheus 3.16.0 本机联调。重推旧 0 仍告警，缺报、未来时间、部分写入和重复分组均隐藏无效结果。停机时仅网关告警，空库重启后逐仓补报，恢复上海 0、北京 3。使用合成对账结果，未验实际对账、逐班次执行凭证、并发覆盖或通知送达。

**回归与检索**　合入后重跑联调，6 组通过。原分组实验通过，Maven verify 通过 11 项、跳过 3 项。Skill 文件格式、本地链接、44 个场景和 298 条标注用例检查通过。5 个新问题指向示例与证据，逐班次证明保留为缺口，另抽查 7 个已有场景。未安装或调用客户端 Skill。

**清理**　测试进程已退出，临时数据、发行包、隔离 Maven 和构建产物已清理。Docker 只读清点。远端确认后移除一次性检出和隔离校验依赖。

## 2026-12-15 11:30（北京时间，Mac）· 商品批量改名后，搜旧词仍返回新标题

**选题与入口**　从 `ba0426a` 同步。原例覆盖普通改名，缺少替换导入后的旧词残留和修复证据。新增[商品标题搜索](scenarios/product-title-search.md)，比较按词、按子串和另行验证的 Meilisearch 筛选。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f05178210a58838306eb5a4d444d9d17bcddd457) · [运行命令、断言与结果](../labs/sqlite-fts5-product-index/README.md#fts-import-repair)

**实测与边界**　macOS 26.5 ARM64、Python 3.13.7、SQLite 3.50.4。主表替换写且递归触发器关闭时，旧词命中 101、102，普通检查通过，外部内容核对失败。只改 UPSERT 仍残留旧词。重建遇到写者或读者时分别在开始、提交处繁忙，回滚后重试，旧词只命中 102，新词命中 101。另验批次回滚和重放、递归开启对照及中文子串。仅合成文件库与回滚日志模式，未验乱序批次、大表在线重建或 WAL 竞争。

**回归与检索**　新旧脚本分别三次通过，教程内 Python 和 SQL 已执行。Maven verify 通过 11 项、跳过 3 项。Skill 文件格式、链接、45 个场景和 306 条标注用例通过。7 个新增问法找到对应证据，标题跨批次版本仲裁保留为缺口。抽查库存、活动、对账等 8 个既有场景。未安装或调用客户端 Skill。

**清理**　临时数据库、隔离 Maven、测试目录与构建 JAR 已清理，测试进程均退出，Docker 只读清点。远端核对后移除一次性检出与校验依赖。

## 2026-12-15 12:00（北京时间）· 发货 XLSX 的大单明细分批

**选题与接入**　从实际常见的 Java 主表/明细分开查询出发：主表分页、线程池或 POI 行窗口都不能代替明细查询上限。复用发货单分页场景，加上 MySQL 明细游标、POI 写入窗口和完整后发布，补上两种组件结合的边界。对照 MySQL 一致性读及 LIMIT 官方文档、Apache POI SXSSF 文档和现有样例。

**实测**　OpenAI 云端 Debian 13.7 x86_64，JDK 21.0.13.1、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB、Connector/J 8.4.0、POI 6.0.0。运行 `sh labs/mysql-poi-shipment-detail-export/verify.sh`。最大 Java 明细列表 25,000→1,024；读回 25,003 条实明细、1 条空父单、125,023 分，文本 ID 和相同 SKU 的不同明细按顺序保留；只取首批漏 23,976 条。独立连接分页中提交的 999 分新行不进入本份一致性快照；注入第二批前读取异常，无已发布或遗留临时文件。未验证 JVM 堆峰值、压测、生产、HTTP、实际权限或对象存储。

**检索与清理**　按发货 XLSX 明细分块和 subFetcher 等问题复核同一场景及直接证据链接；45 场景、307 检索案例、Skill 格式及项目发现检查通过，未调用实际模型。关闭隔离 MySQL、删除本轮 JAR、测试工作簿、POI 暂存、依赖下载和解包；Docker 未安装、无镜像或容器，不清理共享缓存。检出在发布核对后移除。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d0a4397d83bc123b0050eac1fe8342e4a5fd4508)。

## 2026-12-15 13:00（北京时间）· 券包到期不在两页之间消失

**选题与边界**　已有优惠券下单争锁、期限及购物车列表教程，并不覆盖券包页签。复现历史过滤的空档，把展示分类放在一个 SQL 片段，列表与总数共用；用明细 ID 给并列时间分页定序。官方资料核对 MySQL CASE、当前时间和一致性读。合成枚举，真实产品的作废、状态 2 和 NULL 含义需单独确认，展示不代替核销。

**实测**　OpenAI 托管云 Debian 13.7 x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。运行 `sh labs/mysql-coupon-wallet-expiry/verify.sh`。合成 #11 到期前可用，等于或超过截止时展示为历史过期，存储仍是 0；旧 SQL 则从两页消失。无期限和已用正确分组，未定义状态另行核对，另一账户不泄漏。对照并列时间 ID 翻页、固定时间不冻结写入、同一只读快照保留相同列表；旧预览可见但真实数据库当前时点的资格查询拒绝。未执行核销，未验生产状态、MyBatis、HTTP 或容量。

**检索与清理**　46 场景、308 检索案例，格式与项目发现通过，未调用模型。隔离实例、下载、解包和临时目录已清理，Docker 不存在且无新增镜像、容器或 JAR，不动共享缓存；核对远端后删除独立检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/521119c1f03bfb24af07e6d26402a165be2c0ee8)。

## 2026-12-15 14:00（北京时间）· 发货对账逐班次核对回执

**选题与接入**　接续发货对账待办：已有 Prometheus 与 Pushgateway 示范最近结果时效，不能证明较早班次都执行。以独立排班为左表，通过仓、原班次和预定输入版本匹配 MySQL 回执，用同一查询区分待完成、到期缺回执和有业务结果。缺回执不等于差异为零，也不等于调度未启动。参考 MySQL InnoDB 外键与一致性读。

**实测**　OpenAI 托管云 Debian 13.7 x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 / InnoDB。运行 `sh labs/mysql-shipment-shift-coverage/verify.sh`。东仓后一班为真零，旧班仍缺；西仓两班都已报，未来班次待完成。错输入版本与无计划回执拒绝；另连看不到未提交记录，回滚后仍缺；补原班次真实 0 后缺报清空，相同结果回放不增加行，改为 9 的重试不覆盖原结果。未验证实际调度、真实对账、并发重试、改排班、截止时已提交的审计或与监控组合。

**检索与清理**　46 场景、309 检索案例，格式与项目发现通过，未调用模型。移除临时 MySQL、下载和解包，不动共享缓存；没有 Docker 镜像、容器或新增 JAR。远端核对成功后移除独立检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b60bd6e243777114c50966817e3b964e3c88dab6)。

## 2026-12-15 15:00（北京时间）· 日 UV 相同也要重建受影响的精确集合

**选题与接入**　现有首页访问用例已验证明细重算、同版冲突和完整性核对。补足预计算状态遇到更正的缺口：用变更事件的旧新作用域确定受影响桶，以权威事实替换；复制完整未受影响状态，新版一次切换，单查询读取日趋势和区间。对照 ClickHouse 官方增量物化视图、精确去重及聚合状态文档。没有改动 Quick BI。

**实测**　OpenAI 托管云 Debian 13.7 x86_64、Python 3.12.16、真实 ClickHouse Server 22.8.5.29。运行 `sh labs/clickhouse-visit-pv-uv/verify-server.sh --uv-state`，另跑 `--revision` 旧用例。两日趋势和区间由原版 [2,1,2] 变为 [2,1,3]，仅追加得到错误的 [3,1,3]。B 尚有一个有效事件所以保留；移出购物车的旧桶不残留、详情新桶建立；未变的第二日沿用；切换前旧版可见、切换后新版与明细直算一致。单发布者、单节点、合成输入；权威明细仍全扫描，不是性能、PV、真实采集、跨报表请求或 Quick BI 联调。

**检索与清理**　46 场景、310 检索案例，Skill 格式与项目发现通过，未调用模型。已停隔离 Server、删除本轮官方包、解包和数据；无 Docker 或 JAR、不清共享缓存。远端核对后移除临时检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3204cf8b2c24bea7ccbf8a95d2871c6b1d4e5df3)。

## 2026-12-15 15:00（北京时间，Mac）· 两台设备同时修改限时购物车数量

**选题与入口**　从 `801c994` 同步，快进合入访问报表修订 `efcbffa`。仅比较预留 ID 时，重发旧操作仍会把 3 件改回 2 件。新增[限时购物车改数量](scenarios/cart-hold-quantity.md)，比较保留字段期限、校验预留身份、按版本编辑及独立的结算报价场景。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/05d6c6d1774f0da3fe27712466feda9f9e8ce22d) · [运行方式和证据](../labs/redis-cart-hold-identity/README.md#edit-revision)

**实测与边界**　macOS 26.5 ARM64、Python 3.13.7、Redis 7.4.2 服务端及 CLI。两客户端持同版并发改量，只有一个成功。数量改回 1 件后旧版仍被拒绝。主动不读回复并独立确认写入后，重试未覆盖后续的 6 件。绝对期限未变，过期不重建，新预留拒绝旧 ID。仅单机合成购物车，未验持久回执、库存冻结归还或集群切换。

**回归与检索**　最终版从源码运行两次，另用已编译二进制运行两次，核对原有用例与教程命令。Maven verify 通过 11 项、跳过 3 项。Skill 格式、链接、47 个场景和 317 条标注用例通过。6 个新问题找到方案，持久操作回执保留为缺口。另查旧报价、下单、库存展示等 9 个检索词，未安装或调用客户端 Skill。

**清理**　测试进程已退出，Redis 临时数据、下载包、两套编译目录、隔离 Maven 和构建 JAR 已清理。Docker 只读清点。远端确认后移除一次性检出与校验依赖。

## 2026-12-15 15:30（北京时间，Mac）· 补录又撤销，如何重算当时的首付日报

**选题与入口**　从 `dce33ea` 同步。已有同库撤销和发布实测，仍缺撤销前后输入的复核。为[首次付费统计与补录](scenarios/first-payment-cohort.md#void-as-of)增加离线方案，让付款与撤销共用一个封存批号，再复用全历史指标 SQL。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c1010962f9c63dcf78e7cfc75984c78701588f32)

**业务实测**　macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。两次运行 `sh labs/duckdb-first-payment-scopes/verify.sh`，原口径一致。[三批证据](../labs/duckdb-first-payment-scopes/README.md#void-as-of)中 11 月 30 日全站首付 0 → 1 → 0，第三批后重开文件读取第二批仍为 1。若撤销不限定批次，旧版丢掉这 1 人。另验截止前后、同日保留、归零、回滚、重试冲突、双连接快照及教程查询。合成数据、固定维表、单写入者，未验上游完整性、MySQL 联调和 BI 展示。

**检索与回归**　Skill 格式、本地链接、47 个场景与 322 条标注用例通过。按流程从撤销前复算、跨月补录、截止与失败重试找到批次示例。未保留发布记录时将还原看板显示值列为缺口。另抽查 9 个已有场景线索，未安装或调用客户端。JDK 21.0.5、Maven 3.9.11 根项目 verify 通过 11 项、跳过 3 项。

**清理**　测试进程已退出，临时库、隔离依赖、工作目录和本轮构建 JAR 已清理。Docker 仅清点。一次性检出和校验依赖待远端核实后清理，结果记入本机活动记录。

## 2026-12-15 16:00（北京时间）· 拆包后订单头的首次交运、全部发齐与结单

**选题与接入**　已有原行分配、取消包裹、确认标签及子母单签收；补足聚合到订单头的展示合同。只从实际交运凭据按原行汇总，正式的订单行取消另算，首发和全发采用权威发生时间。参考 MySQL 聚合与一致性读。没改现有订单字段或真实系统。

**实测**　OpenAI 托管云 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。运行 `sh labs/mysql-shipment-line-allocation/verify.sh --order-fulfillment`。仅建标签时 0 发货；确认两件、重放和异包引用冲突后仍 2/0/1（已发/已取消/待发）。另一连接看不到未提交事实，回滚不推进；真正尾件回执迟到，把首发修正为 03:00 UTC，原件全发为 04:00 UTC。只撤包不改变待发；正式取消尾件为 2/1/0、可结单但全发时间空。原行超量不被另一行抵消，待核对；不同租户无串单。未验真实承运商、同库取消交运争锁、退款、SLA 或历史迁移。

**检索与清理**　47 场景、323 检索案例，Skill 格式和项目发现通过，未调用模型。隔离实例、下载、解包已清理，无 Docker 镜像、容器或新增 JAR，不动共享缓存；核对推送后移除独立检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e4478ef471bf04fbd9566a118c8eab781a90b713)。

## 2026-12-15 16:00（北京时间，Mac）· 关单告警写工单时进程退出

**选题与入口**　从 `76ab6d4` 同步，快进合入拆包交运里程碑 `c827650`。原离线复查只在内存中核对告警，源流同名重建还可能查到别的订单。新增[关单告警工单](scenarios/order-unpaid-timeout.md#incident-ticket)，按可信来源与事件 ID 落库再确认，保留人工处理状态。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/47822e7f4fa785b6129db453a71ab102771b611d)

**组合实测**　macOS 26.5 arm64、Python 3.13.7、JetStream 2.15.3 文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB TLS、PyMySQL 1.1.2。运行 `sh labs/nats-mysql-order-timeout/verify.sh --incident`，[断言与结果](../labs/nats-mysql-order-timeout/README.md#incident-ticket)在隔离包、全新下载、合并后均通过。提交前退出后重投补建，提交后退出再投保留 REVIEWING。旧序号从 11 号串到 13 号，两工单均不绑单。停 Broker 后补扫两单，库存各从 7/11 回到 10/15，二扫为空。异文为本地构造，未测真实渠道、外部工单、应答丢失或集群。

**回归与检索**　无参数、`--max-deliver` 和 `--advisory-store` 均通过。JDK 21.0.5、Maven 3.9.11 根项目 verify 通过 11 项、跳过 3 项。Skill 格式、链接、47 个场景与 329 条标注用例通过。按流程找到建单、重投、异文、重建与独立补扫证据，仅凭旧告警自动还原原单列为缺口。另抽查 10 个场景线索，未安装或调用客户端。

**清理**　测试进程均已退出，临时实例与数据、发行包、驱动、隔离 Maven 和构建 JAR 已清理。Docker 仅清点。远端核实后清理一次性检出与校验依赖，结果记入本机活动记录。

## 2026-12-15 16:30（北京时间，Mac）· 关单告警冲突时如何让下一张工单继续受理

**选题与入口**　从 `e40b956` 同步。接续上轮工单，单条在途时同号异文反复重投会挡住后面的告警。增加[冲突隔离](scenarios/order-unpaid-timeout.md#ticket-conflict)，允许独立告警在两份原文可靠保存后继续消费。默认仍暂停。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d9a3f0f84b6dda46790d273782460692cbc7b7b9)

**组合实测**　macOS 26.5 arm64、Python 3.13.7、JetStream 2.15.3 文件存储、nats-py 2.13.0、MySQL 8.0.46 InnoDB TLS、PyMySQL 1.1.2。运行 `sh labs/nats-mysql-order-timeout/verify.sh --quarantine`，预取包两次和全新下载一次[结果一致](../labs/nats-mysql-order-timeout/README.md#ticket-conflict)。两条真实耗尽告警，第一张工单预置异文。隔离写失败回滚不确认，提交后断开，副本损坏拒绝确认，修复后重投保留 REVIEWING。第二条首次投递成功，积压归零。停 Broker 后独立扫回两单库存，二扫为空。仅临时实例，未测真实支付、人工裁决、集群和提交应答丢失。

**回归与检索**　无参数、`--max-deliver`、`--advisory-store` 和 `--incident` 均通过。JDK 21.0.5、Maven 3.9.11 根项目 verify 通过 11 项、跳过 3 项。Skill 格式、链接、47 个场景和 335 条标注用例通过。按流程从告警阻塞、写失败、断线、副本不符和订单补扫找到证据，无事件 ID 报文自动隔离列为缺口。另查 10 个已有场景线索，未安装或调用客户端。

**清理**　测试进程已退出，临时库、消息存储、发行包、驱动、隔离 Maven 与构建 JAR 已清理。Docker 仅清点。一次性检出和校验依赖在核实远端后清理，结果记入本机活动记录。

## 2026-12-15 17:00（北京时间）· 选一半规格不能推断加购 SKU

**选题与接入**　现有 SKU ID 复制和价格实验不解决规格子集。复现按选中值过滤再计数只证明包含关系；用同一商品允许轴和值严格校验，浏览允许部分选择、加购必须选齐。同时设置明确的报价身份与版本校验。查阅 MySQL JSON_TABLE、复合索引和 InnoDB 锁定读资料。

**实测**　OpenAI 托管云 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。运行 `sh labs/mysql-sku-spec-resolution/verify.sh`。只选白色时浏览有 45、46，旧方法过滤后只剩有货的 45，精确路径仍不选；白色加 45 换序结果不变。错轴、跨商品、重复、缺参数及非法长 ID 拒绝；单轴、显式空的零轴默认、租户隔离通过。两条同组合报价须明确标识，缺货、下架与旧规格版本拒绝。合成真实 MySQL 校验，不写购物车、不扣库存、不测实际争锁、前端或迁移。

**检索与清理**　48 场景、336 检索案例，Skill 格式与项目发现检查通过、未调用模型。隔离实例、下载、解包及前一次失败留下的本轮资源已清理，无 Docker 镜像、容器或新增 JAR，不动共享缓存。远端核对后移除独立检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d3927e6244609453b4e168bf9d3dd24b2756612d)。

## 2026-12-15 17:30（北京时间，Mac）· 商品旧批次迟到，改名回退与删除后复活

**选题与入口**　从 `0578b04` 同步。原检索把按来源版本仲裁列为缺口。旧文件可以使商品和索引一起退回旧标题，外部内容检查仍通过，重建也无效。新增[按来源版本导入](scenarios/product-title-search.md#source-revision)，用完整快照核对起点，保留已删商品的最后版本。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/90aaa2497b64f34b506fb780fd98bcaf499b54b6)

**实测**　macOS 26.5 arm64、Python 3.13.7、合成文件库。[运行命令与输出](../labs/sqlite-fts5-product-index/README.md#source-revision)涵盖迟到、同标题推进、同版冲突、整批回滚、删除后重开与更高版本恢复。最终脚本 SQLite 3.50.4 两次通过 7 项并跳过 WAL。核对官方 WAL 重置问题后，校验并临时编译 3.51.3，两次通过全部 8 项，另见[并发断言](../labs/sqlite-fts5-product-index/verify_versions.py)。旧写者遇忙后重试跳过，读事务结束后才看到新版。未验多源裁决、掉电、在线迁移或 WAL 检查点压力。

**回归与检索**　原两组 FTS5 用例前后输出一致，教程代码实跑。JDK 21.0.5、Maven 3.9.11 根项目 verify 通过 11 项、跳过 3 项。Skill 格式、链接、48 个场景和 342 条标注用例通过。按流程区分来源回退、索引残留和子串查询。六个版本问题找到证据，不可比较的多源版本保留为缺口。另查 11 个已有场景线索。未安装或调用客户端。

**清理**　测试进程已退出，临时文件库、源码包、动态库、隔离 Maven 与构建 JAR 已清理。未改变系统 SQLite。Docker 仅清点。核实远端后清理一次性检出和校验依赖，结果记入本机活动记录。

## 2026-12-15 18:00（北京时间）· 发券的每人限额、总量与原请求回执

**选题与接入**　注册 CDC 重投、券包查询和下单核销已有入口；补足可配置成员额度与活动余量的发行事务。发券端同库从原请求回执到两级额度逐项校验，成功时同事务写三项事实；拒绝不消费另一额度。对照 MySQL 锁定读、行锁等待观测资料。

**实测**　OpenAI 托管云 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。运行 `sh labs/mysql-coupon-claim-quota/verify.sh`。同一会员两不同请求、两个会员抢最后一张两组均观测到真实行锁等待。第一次的回执能在售罄后重放，另一会员复用请求号被拒；配额失败不耗供应，发完最后一张无超发。回滚失败留下零券、零活动计数、零成员计数，限额 2 的活动重跑后可正常领取两张，租户隔离。未验生产活动、跨入口共享、实际提交断线及吞吐。

**检索与清理**　49 场景、343 检索案例，Skill 格式与项目发现通过，未调用模型。隔离实例、归属本轮的下载和解包已清理，Docker 不存在，无新 JAR 或镜像，不动共享缓存。远端核对后移除临时检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9ff31cd7a7505b512bc24899216bbb2ff9c8ca20)。

## 2026-12-15 19:00（北京时间）· 结算限送重验与原单回执

**选题与接入**　从 `7b3d95a` 同步；已有库存预留、购物车报价和发货地址快照，但没有处理「预览允许、提交前收货省份或可配送规则变化」。补到[结算场景](scenarios/checkout-stock-reservation.md#限送商品预览通过提交时规则或地址已变)与数据库组件目录，普通行不查专项规则，新订单以服务端地址及当前规则裁决，已受理原请求保留旧快照。对照 MySQL 锁定读和等待观测文档及官方 8.0.46 标签。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB，执行 `sh labs/mysql-checkout-region-rule/verify.sh`。两个受限行合并一次省码查询；越权地址拒绝。三组实际行锁等待分别覆盖规则先写、地址先写、下单先写。前两组四张表均无写入；下单先写时原请求沿用地址版本 3、省码 33、规则版本 1，改地址同键冲突；新规则允许的省份可以入单，主动回滚后四表仍各 1 条。库存、券和事件是本地占位表，不是实际扣减、核销或投递；未验证生产流程、外部配送和吞吐。

**检索与清理**　49 场景、344 条案例；格式、链接、索引线索及 Codex 项目发现检查通过，未运行模型调用或安装到用户客户端。隔离实例及本轮下载解包已移除，Docker 不存在，JAR 基线不变，未动共享缓存；远端核对后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/055469577700fe7797df0996c5286c5a41c31422)。

## 2026-12-15 19:00（北京时间，Mac）· 购物车改数量后没收到回复，怎样核对库存和回执

**选题与入口**　从 `7b3d95a` 同步，快进合入限送规则 `ac37eed`。单 Redis 能拒绝旧编辑，无法证明某次改量成功。新增[限时购物车占库存与查回执](scenarios/cart-hold-quantity.md#stock-receipt)，在 MySQL 同事务调整占用和写入成功结果。Redis 只展示当前预留。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b521e920e927684fe72ff032a9b8e59496bf425f)

**实测**　macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 与 Redis 7.4.12。[联调命令和输出](../labs/mysql-redis-cart-hold/README.md)最终版三次一致，含一次完整下载构建。首次下载遇 TLS 错误，重试已通过摘要校验。[逐项断言](../labs/mysql-redis-cart-hold/verify_cart.py)核对回执写失败回滚、只读查询和同号冲突。原回执 3 件第 2 版，展示重建为 2 件第 3 版。两位会员争抢最后一件只成功一次。等锁跨过截止后编辑被拒，补扫只归还一次 4 件。仅模拟提交后丢弃结果、漏刷新，未验提交断线、跨库交接和生产调度。

**回归与检索**　复跑原 Redis 改量和共享启动脚本的四组发货恢复用例。JDK 21.0.5、Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式、链接、49 个场景和 351 条标注用例通过。按流程核对七个改量问题和一个跨库缺口，另查 12 条线索，含旧报价与限送规则。未安装或调用客户端。

**清理**　测试进程已退出，临时实例、数据、发行包、驱动、编译产物、隔离 Maven 和构建 JAR 已清理。Docker 只清点。推送核实后移除本轮检出和校验依赖，结果记入本机活动记录。

## 2026-12-15 19:30（北京时间，Mac）· 发货对账最新为零，早一班缺回执怎么告警

**选题与入口**　从 `f4cbff7` 同步。原检索把最近成功与逐班核对的问题标为缺口，已有时效规则与回执查询分别验证过。新增[两路监控](scenarios/shipment-reconciliation-freshness.md#shift-monitor)，用 Pushgateway 展示最近一次成功结果，Prometheus 另抓 MySQL 账本，分开判读早班缺报与采集故障。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3b719b5633ca5165e7049d9299326bb672a14624)

**实测与边界**　macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、Pushgateway 1.11.4、Prometheus 与 promtool 3.16.0。[联调命令和结果](../labs/prometheus-pushgateway-warehouse-batch/README.md#shift-monitor)最终版两次一致，含一次从头下载。上海最新为 0，早班缺回执仍告警。补录 7 单未提交和回滚均不解除，提交后解除，最新仍为 0。[断言](../labs/prometheus-pushgateway-warehouse-batch/verify_shifts.py)另验排班漏行、错时、错版本、多余仓、账本读权限撤销与恢复、网关停止。合成结果与固定窗口，不证明实际调度启动、截止时可见、动态改班或通知送达。

**回归与检索**　原 MySQL 班次查询及网关时效联调前后结果一致，另验两组 promtool 规则。JDK 21.0.5 和 Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式、链接、49 个场景、359 条标注用例通过。按检索流程核对八个业务问题，截止时可见性审计保留缺口。抽查 12 条其他线索，未安装或调用客户端。

**清理**　测试进程及采集线程均已退出，隔离数据、发行包、驱动、临时 Maven 和构建 JAR 已清理。Docker 只清点。推送核实后移除一次性检出及校验依赖，结果记入本机活动记录。

## 2026-12-15 20:00（北京时间）· 发券时保存固定或滚动有效期

**选题与入口**　从 `ef5f077` 同步。券包及关单已有截止时间消费，领券限额已有原回执，但尚无「按领取时点起算」的落库和改模板后重试证据。补到[领券场景](scenarios/coupon-claim-quota.md)及数据库组件目录。复用原配额事务，活动根锁内读规则，新发券同时保存受理时点、规则版本和 UTC 截止，重试读原回执。对照 MySQL 时间函数、锁定读和官方 8.0.46 版本。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。执行 `sh labs/mysql-coupon-claim-quota/verify.sh --validity`：滚动券次日 00:00／06:00，固定券都在次日 12:00（UTC）；改 48 小时不续旧券，回滚后的原键作为新发券接受新版，缺规则不留券或配额。券包在截止点判过期，结算不能占，解除原占用不续期；另验证真实数据库 UTC 取时路径。无参数原实验真实行锁争用及售罄重放、回滚回归通过。首次回归下载超时，按原校验值重新下载后通过。简化消费 SQL 不等于真实商场、钱包或关单服务联调；历史迁移、追溯修改、跨库与时间锁竞争回归未覆盖。

**检索与清理**　49 场景、360 标注用例，Skill 格式、项目发现及线索检查通过，未安装客户端或发起模型调用。隔离实例、本轮下载与解包清理完成，无新增 JAR，Docker 不存在，不动共享缓存。远端核对后移除临时检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f768f031db0d329c817f781c39620c032cb932df)。

## 2026-12-15 21:00（北京时间，Mac）· 两仓分次交发货表，重启后只补缺仓

**选题与入口**　从 `c73bd95` 同步。原上传入口要一次交齐，两次请求凑齐再登记在待办和检索用例里都缺证据。[分次交表](scenarios/shipment-file-import.md#resume-workbooks)复用原验单与登记事务，按供应商和批次保留收件进度，原入口也不能绕过在途批次。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3747982d1573f4c4ebd30f103ca79167e8f418d4)

**实测与边界**　macOS 26.5 arm64、CPython 3.13.7、Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4（DELETE）。[回环 HTTP 联调](../labs/openpyxl-shipment-text-ids/README.md#resume-workbooks)的 9 项测试三次通过，含全新虚拟环境。东仓收到 202 后终止服务，重启查缺西仓。并发补交西仓得到 201 和 200，只登记一张回执、四行八件。第四行报错或读锁阻塞提交后，正式表为空、东仓仍在，只补西仓即可恢复。[断言](../labs/openpyxl-shipment-text-ids/verify_resume.py)另验清单变更、损坏的暂存行、未读响应与跨批冲突。每次一份可信小表，未验字节断点、掉电、生产鉴权、实际交运或 MySQL 多文件提交。

**回归与检索**　原单表与批次 18 项、HTTP 5 项、运单归属 7 项通过，改造前后输出一致。JDK 21.0.5 与 Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式、链接、49 个场景及 366 条标注用例通过。按流程演练 6 个正例，单文件按字节续传仍为缺口，另抽查 12 条检索线索。未安装或调用客户端。

**清理**　回环服务与测试进程已退出，临时工作簿、文件库、Python 环境、隔离 Maven 和构建 JAR 已清理。Docker 只清点。推送核实后清理一次性检出及校验依赖，结果记入本机活动记录。

## 2026-12-15 21:00（北京时间）· 卡片榜的全量快照发布门禁

**选题与入口**　从 `c73bd95` 同步。原逐页登记可验证重叠和重试，动态分页覆盖仍是缺口。给[同评级涨跌场景](scenarios/card-grade-return.md#snapshot-publication)加入全量门禁、组件反查和 Skill 线索。核对官方 MySQL 8.0.46 版本及锁定读、官方资料的偏移分页局限。不假设真实供应商支持快照。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、实际回环 HTTP、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB，运行 `sh labs/mysql-card-grade-return/verify.sh --snapshot`。实时三页 AB/DE/FX 总数与去重均为 6 仍漏 C，错把 D（+1%）排首。无令牌、第二页 HTTP 410、令牌改动均保留旧版；合成快照 BC/DE/FX 齐后原子切换，独立连接读到 C（+5%）为首，旧任务不能覆盖。无参数同评级回归通过。预置收益仅用于发布断言，未接真实市场、Go 抓取、BI、持续恢复或批量性能。

**检索与清理**　推送前无冲突整合新的 `0789d95`，对未变动的实验保留实测证据，重跑受影响的检索与发现检查：49 场景、367 用例、格式和项目发现通过，未调用模型。数据库、回环 HTTP 与下载解包已清理，Docker 不存在，无新增 JAR，未动共享缓存；远端核对后删除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b1c4ac08c7f87f325822c8e070019e6d725005b4)。

## 2026-12-15 21:30（北京时间，Mac）· 合成活动分三次翻页，候选变了怎样保留首屏顺序

**选题与入口**　从 `f6639ad` 同步。原分页短事务只覆盖单次响应，待办与检索均缺跨请求证据。新增[活动列表按版读取](scenarios/activity-candidate-filter.md#activity-snapshot)。首次查询把总数与有序 ID 写入 MySQL，后续翻页独立读取，刷新另建版本。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/176d3712749c02a58a44d9c3900aaae96bbac07b)

**实测与边界**　macOS 26.5 arm64、OpenJDK 21.0.5、MyBatis-Plus 3.5.16、MyBatis 3.5.19、Connector/J 8.4.0、MySQL 8.0.46。[回环 HTTP 与 SQL 结果](../labs/mybatis-plus-activity-candidates/README.md#activity-snapshot)最终版三次一致，含一次全新下载。固定时刻与候选单独下架 102，实时结果排除它。替换候选后旧版三页仍为 101、102、106，刷新只见 104。[断言](../labs/mybatis-plus-activity-candidates/SnapshotHttp.java)另验两个客户端同时刷新、越界和范围变化、第三行失败回滚、截止时刻拒读及双连接交错清理。仅固定 ID、顺序和总数。未验证真实上游与鉴权、实际参与、跨主机或首屏丢回包后的请求号重放。

**回归与检索**　原列表与 `--pages` 输出改造前后一致。Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式、链接、49 个场景与 374 条标注用例通过。按流程核对 7 个命中问题和 1 个缺口，另抽查 13 条其他线索。未安装或调用客户端。

**清理**　回环监听器、临时数据库与测试进程均已退出，数据、证书库、发行包、驱动、编译产物、隔离 Maven 和构建 JAR 已清理。Docker 仅清点。推送核实后清理一次性检出与校验依赖，结果记入本机活动记录。

## 2026-12-15 22:00（北京时间）· 首页滑屏深度与逐屏人数

**选题与入口**　从 `b61077a` 同步，现有访问手册缺少深度与事件身份、实际有记录和达到阈值的区别。补到[访问看板](scenarios/visit-pv-uv.md#screen-depth)、组件目录、Skill 线索。首页 1009 只是合成契约，未把历史字段名当成当前 SDK 的证明。核对官方 ClickHouse 精确聚合和 22.8.5.29 标签。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、ClickHouse Server 22.8.5.29 回环 HTTP。运行 `sh labs/clickhouse-visit-pv-uv/verify-server.sh --screen-depth`，有记录第 6 屏 1、第 7 屏 2；最高上报达到两个阈值均 2，匿名第 7 屏 2 次且不计人。按深度当回执的对照错得 1 人。1013、其它页面、异常深度、时间右端及空窗口均覆盖。22.8 初稿要求连接的表函数别名，修正后通过；无参数日与区间 PV/UV 回归通过。未接 Quick BI、生产 SDK 或曝露日志，不把达到阈值写成早前曝光。

**检索与清理**　49 场景、375 标注用例，格式、链接、索引和项目发现通过；未安装客户端或调用模型。测试实例、下载包、解包目录均清理，无新增 JAR，Docker 不存在，不动共享缓存；核实远端后清理一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9d718fef514dcaa60117aaac20dcf38cdebe0184)。

## 2026-12-15 22:00（北京时间，Mac）· 发货进程强停后怎样判断回执是否已提交

**选题与入口**　从 `b61077a` 同步，快进保留滑屏统计和维护记录至 `d632b1b`。原联调主动回滚或省略 ACK，待办仍缺实际进程退出的证据。[发货任务恢复](scenarios/shipment-task-lease-recovery.md#worker-exit)按稳定任务号查 PostgreSQL，再用当前 Redis 投递身份确认。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c2f56289aeae3a4d6dd1f20a2d45db28f138b373)

**实测与边界**　macOS 26.5 arm64、CPython 3.13.7、psycopg 3.3.2、Redis 7.4.12、PostgreSQL 17.8。[联调命令与输出](../labs/redis-postgres-shipment-lease/README.md#worker-exit)最终版四次一致，含一次全新构建和快进后复跑。[断点与恢复](../labs/redis-postgres-shipment-lease/worker_exit.py)每次只强停三个独立 Worker。未提交的任务等租期到期后由第 2 代完成。已提交未读结果、已返回未 ACK 均复用第 1 代，件数冲突保留待确认项。含正常对照，重复消息后仍为 4 张回执、48 件，待确认 0。未读结果组由独立连接确认提交生效，未验证网络丢包、数据库执行提交时中断、掉电、主从切换或实际交运。

**回归与检索**　原固定时点和争锁等 8 条输出前后一致。JDK 21.0.5 和 Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式、链接、49 个场景与 381 条标注用例通过。按流程演练 5 个命中问题，真实链路丢包保留缺口。另抽查 16 条线索，含新合入的滑屏统计。未安装或调用客户端。

**清理**　测试 Worker 和 7 对回环实例均已退出，临时数据、发行包、驱动、编译产物、隔离 Maven 与 JAR 已清理。Docker 只清点。推送核实后清理检出与校验依赖，结果写入本机活动记录。

## 2026-12-15 22:30（北京时间，Mac）· 关单告警缺少 ID 或损坏时怎样保留原文并继续建单

**选题与入口**　从 `7b5f789` 同步。此前同号异文隔离依赖事件 ID，无法处理第一条就解析失败的积压。[按归档位置隔离](scenarios/order-unpaid-timeout.md#unidentified-alert)用可信来源、每次新建都换名的归档流和流序号定位坏告警。同一位置重投核对证据，不同位置同文分别保留。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/380d6d0e4945ac4596bbed502bae12f7bed9ef51)。

**业务实测**　macOS 26.5 arm64 上联调 JetStream 2.15.3 和 MySQL 8.0.46，四次通过，含一次重新下载校验发行包。见[命令、配置与输出](../labs/nats-mysql-order-timeout/README.md#unidentified-alert)。四条人工坏消息在前，订单 11 两次回滚产生的真实耗尽告警在后。写入失败未 ACK，提交后断开再投时，主题、原因或原文不符均未确认。恢复后保留复核进度，真实告警首次投递建单，积压清零。停 Broker 后独立补扫仅归还一次库存。归档换名后同序号分开留证。原名复用无法区分同文同序号，未测人工裁决、并发隔离和提交回包丢失。

**回归与检索**　默认关单、耗尽补扫、离线归档、工单和同号异文均通过。Maven 通过 11 项，跳过 3 项。Skill 格式、链接和索引通过，共 49 个场景、387 条标注用例。按检索流程核对 6 个正例和 1 个同名重建反例，另抽查原工单、库存、发货等入口。未安装或调用客户端 Skill。

**清理**　已核实本轮测试进程退出，回环实例、测试数据、临时发行包、隔离依赖及构建 JAR 已移除。Docker 只做清点。保留独立检出和链接校验环境至推送核实，后续清理与 CI 状态记入本机活动记录。

## 2026-12-15 23:00（北京时间）· 钱包同名流水按业务码分开

**选题与入口**　从 `3ee4610` 同步。原钱包场景关注余额、返还和对账，欠缺同名但不同业务来源、改文案不改旧账的证据。新增[钱包流水业务码场景](scenarios/wallet-event-codes.md)、组件反查和 Skill 线索。查阅官方 Java Enum、Connector/J 及 MySQL 8.0.46 参考资料；示例不认定现有生产枚举和表一一对应。

**实测**　OpenAI 托管 Debian 13 x86_64、JDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2、Connector/J 8.4.0、MySQL 8.0.46。执行 `sh labs/mysql-wallet-event-codes/verify.sh`，只读 JDBC 账号经隔离 CA 校验的回环 TLS 实查。CNY 代码 4=500、11=100、99=30；USD 20 独立。按旧标签错误合并得 600，显式自助充值口径得 500。重排枚举、改当前文案后原备注及编号不变，未知码与金额保留，过滤其它租户和账户。未运行真实命令写入、历史迁移、导出或 BI。

**检索与清理**　50 场景、388 用例、Skill 格式和项目发现通过，未安装客户端或调用模型。隔离 MySQL、临时 JDBC JAR、证书存储和解包已清理，仓库基线无新增 JAR；Docker 不存在，未触碰共享缓存。远端核对后删除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/53eb5cbbc3016c56872587a44aff325ad001996d)。

## 2026-12-15 23:30（北京时间，Mac）· 邀请月消费榜发布断线后，如何确认是哪次任务发的

**选题与入口**　从 `8dd2e02` 同步。原有期望版检查可以防止旧任务覆盖首页，无法证明刚发布的版本属于哪次任务。新增[发布回执](scenarios/invite-contribution-ranking.md#publication-receipt)，把任务号、邀请人、月份、原期望版和结果版号与切版一起提交。旧榜回收后仍可核实归属。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1c2c519d3994b878b5a5e556ddd922ebde755717)。

**业务实测**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。[命令、隔离级别对照与输出](../labs/mysql-invite-ranking/README.md#publication-receipt)。原普通查询在允许脏读时曾读到随后回滚的回执，改用只读 READ COMMITTED。最终四次通过。验证提交前断开、争锁 3572、回执写入失败 1644、跨邀请人同号等待超时 1205。发出 COMMIT 后未读应答，独立连接看到 99 分榜和回执，原任务重试未多建版，竞争者不能冒领。逻辑截止时间回收两版后仍有三张回执，首页为 299 分。未测真实网络丢包、写盘中断、灾备或分布式调度。

**回归与检索**　原分页、消费筛选、退役回收与发布竞争输出不变。Maven 通过 11 项、跳过 3 项。Skill 格式、链接与索引检查通过，50 个场景、395 条标注用例。检索演练核对 7 个正例，榜单与回执同时回退保持为缺口，另查 16 条既有线索。未安装或调用客户端 Skill。

**清理**　已核实测试进程退出，按本轮清单移除回环实例、临时数据、发行包、驱动、构建 JAR 和隔离 Maven 目录。Docker 仅清点。保留检出与校验模块至推送核实，后续清理及 CI 记入本机活动记录。

## 2026-12-16 00:00（北京时间）· 购物车冻结移交订单的同库步骤

**选题与入口**　从 `12e6a31` 同步，接续限时购物车计划中「交接期间的归还竞争」，复用原购物车建表、改量与超时函数。同库新订单只改变占用归属，不重复扣可售；普通未冻结结算仍用条件扣库存。补到[限时购物车](scenarios/cart-hold-quantity.md#order-handoff)、结算和组件索引；对照 MySQL 官方锁定读、锁等待和时间函数。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB，执行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh`。实际观测两组行锁等待：下单先接管为可售/购物车/订单 2/0/3，超时归还 0；结算等锁跨过期限则不写订单，归还一次恢复 5；旧请求不改新预留。旧版拒绝、原键同请求返回原单、同键改量冲突、移交回滚后重试都通过。本步骤只验 MySQL 单 SKU 和订单预留凭证，不含 Redis 刷新、跨库、实际支付、多行完整订单或下单后关单。待办保留多 SKU 与跨库步骤。

**检索与清理**　50 场景、396 标注用例，格式、项目发现和链接检查通过；未安装客户端或运行模型。隔离实例及下载解包已清理，Docker 不存在，JAR 基线不变，不动共享缓存。核对远端后清理一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f558856e4f6a983c80a777d49b78b34ebb63f2e0)。

## 2026-12-16 00:00（北京时间，Mac）· 多个供应商各自编号，切换后商品搜索应展示谁的标题

**选题与入口**　从 `12e6a31` 同步，快进到 `57bc28b` 保留两笔购物车转订单提交。原单源方案直接比较版本，误用时甲第 900 版会挡住已选定的乙第 1 版，索引一致性检查仍通过。新增[按商品指定供稿方](scenarios/product-title-search.md#supplier-authority)，按各家版本留存完整状态，交接重验双方版本、标题和归属代次。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a641b3780885e581ecd7efddb89712002c79f260)。

**业务实测**　macOS 26.5 arm64、CPython 3.13.7，SQLite FTS5 3.50.4 和临时校验编译的 3.51.3 各两次通过[多源脚本与搜索核对](../labs/sqlite-fts5-product-index/README.md#supplier-authority)。切换后 adapter 仅命中 101，charger 仅命中 102。旧供稿更新不覆盖，当前供稿删除后重建仍无命中。同名升版、切走又切回均拒绝旧审批，提交繁忙时归属与索引一起回滚。多源用本地回滚日志模式，合成商品和审核记录。未测真实鉴权、审批系统、多源 WAL 或自动推断全局顺序。

**回归与检索**　原有索引、替换修复及单源版本回归结果不变，原单源 WAL 在 3.50.4 跳过，在 3.51.3 通过。三段教程 Python 与多源核对 SQL 通过。Maven 通过 11 项，跳过 3 项。Skill 格式、链接和索引检查通过，50 个场景、403 条标注用例。7 个正例指向供稿归属，缺少规则的自动排序保留为缺口。另核对 19 条线索，含新合入的购物车交接。未安装或调用客户端 Skill。

**清理**　测试进程已退出，临时文件库、源码包、动态库、隔离 Maven 和构建 JAR 已清理。未改变系统 SQLite。Docker 仅清点。一次性检出与校验模块留至核实推送，最终清理和 CI 记入本机活动记录。

## 2026-12-16 01:00（北京时间）· 多 SKU 已冻结库存整单移交

**选题与入口**　从 `4997b59` 同步，接续 00:00 单 SKU 验证，不另建场景。[限时购物车多行](scenarios/cart-hold-quantity.md#multi-order-handoff)增加买家原键、稳定 SKU 锁顺序与整单回滚。对照 MySQL 8.0 官方锁定读及减少死锁建议；规则不外推到跨库存库。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB。执行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --multi` 及无参数单 SKU 回归。第二行版次不同、第二个明细实际触发 SQL 错误均无半单，两个冻结原样。成功每 SKU 可售/购物车/订单为 3/0/2，换行顺序返回原订单。Performance Schema 看到实际等锁跨截止，无新增订单，过期预留仅归还一次。未验 Redis、跨库、支付、取消订单、已提交回包断线或吞吐；待办保留跨库权威与恢复。

**检索与清理**　50 场景、404 标注用例，格式、链接、发现通过，未运行客户端模型。两个隔离实例退出，下载与解包已移除；Docker 不存在，无新 JAR，未触碰共享缓存。远端核对后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1f596227f0385e71072fa0ab16100da42e66683f)。

## 2026-12-16 01:00（北京时间，Mac）· 下架发布断线后，重复确认可能指向另一份库存

**选题与入口**　从 `4997b59` 同步，快进到 `3e029b3` 保留购物车批量交接更新。旧发布器仅检查流名和序号，实测同号的在售 7 件会让 MySQL 下架误记已发。现对重复确认读回原消息，核对序号、主题、消息 ID 和正文。[场景与取舍](scenarios/stock-display-out-of-order.md#stock-publish-tcp) · [命令与证据](../labs/mysql-redis-stock-view/README.md#stock-publish-tcp) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8ff7b248eb84dc691b14ab89bedc9f5ac424efda)。

**真实联调**　macOS 26.5 arm64、CPython 3.13.7，MySQL 8.0.46、NATS Server 2.15.3 文件流和 Redis 7.4.12。三次通过，含一次全新下载与编译。存入前断开 TCP 后补发，存入后断开则重复确认匹配原文并补记成功。同号异内容保留冲突，锁内重验后升版修复，旧消息被拒且原过期点不变。普通发布器已暂停，恢复调度前仍需人工裁决原行。未测多发布者、自动隔离、掉电或集群切换。

**回归与检索**　库存基础、旧 RDB 恢复、多仓版本、回填、跨仓调拨、Broker 停启、丢弃发布确认七组通过。根项目 Maven 通过 11 项、跳过 3 项。Skill 格式与本地链接检查通过，索引覆盖 50 个场景、410 条标注用例。按流程验证 5 个问题命中代码和证据，集群自动隔离保留缺口，另抽查 16 条已有线索。未安装或调用客户端。

**清理**　测试进程均已退出，临时数据库、回环代理、消息文件、发行包、驱动、构建产物与独立 Maven 缓存已清理。Docker 仅清点。一次性检出与校验依赖在远端核实后清理，结果记入本机活动记录。

## 2026-12-16 01:30（北京时间，Mac）· 发货表没交齐就撤回，怎样防止迟到请求重开

**选题和入口**　从 `6a3cea9` 同步。分仓进度已有恢复证据，取消仍在待办。实测直接删暂存会让迟到的整批请求写入 4 行、8 件。新增[按已阅进度取消](scenarios/shipment-file-import.md#cancel-workbooks)，同一事务保留原号、清理暂存。分仓和整批入口都拒绝重开。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/774267056679991df97beed7c697c4b889e00acc) · [接入、SQL 与证据](../labs/openpyxl-shipment-text-ids/README.md#cancel-workbooks)。

**真实联调**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、Werkzeug 3.1.9、openpyxl 3.1.5。回环 HTTP、真实 XLSX 及文件库新增 9 项连续通过三次。取消先完成只留一条取消记录，末份先完成保留完整回执与明细。另验旧页面、供应商隔离、清理失败回滚和强停。提交前强停保留原进度，提交后回包前强停可查已取消，原版本重试回放。取消永久占用原号，未验证自动超期、生产鉴权、掉电或承运商撤单。

**回归和检索**　修改前后 18 项表格及登记、5 项 HTTP、7 项归属及 9 项续传均通过。另跑教程绑定代码和 SQL，核对 1/0/0/0 变为 0/1/0/0。根项目 Maven 通过 11 项、跳过 3 项。Skill 格式、链接、50 场景及 417 条标注用例通过。按流程核对 6 个问题命中示例和证据，自动超期并复用原号保留缺口，另抽查 16 条旧线索。未安装或调用客户端。

**清理**　回环服务与子进程均已退出。临时工作簿、数据库及回滚日志、依赖、独立 Maven 和构建 JAR 已清理。Docker 只清点。核实推送后再移除一次性检出和校验库，结果写入本机活动记录。

## 2026-12-16 02:00（北京时间）· 跨库库存移交的待决冻结与订单裁决

**选题与入口**　从 `ba9e4bc` 同步。继单库多行移交，验证单预留跨实例时谁能确认归还。[限时购物车](scenarios/cart-hold-quantity.md#cross-db-verdict)加入待决冻结、同号裁决与恢复，更新数据库目录、Skill 和待办。查阅 MySQL 官方事务提交及锁定读；不将跨实例裁决称为 XA 或现网集成。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、两个独立回环 MySQL 8.0.46/InnoDB（不同端口和 UUID）。运行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge`：正常到期先释放未准备 1 件，待决 5 件保留；查无裁决继续等待。省略即时应用、重新连接读两库后，3 件已建单占用、2 件确认撤销归还；总量为 3 件订单占用、3 件释放。晚撤销不能翻已提交，晚建单不能穿过撤销记录，载荷冲突拒绝，重放不变。同库多 SKU 回归通过（依赖初次下载超时后按原校验值重试）。未测真实服务消息、网络异常、重启、Redis、支付或生产库存再扣，保留后续验证。

**检索与清理**　50 场景、418 标注用例，格式、链接与项目发现通过，无客户端模型运行。隔离实例、下载和解包清理，Docker 不存在、JAR 基线不变，不动共享缓存；核对远端后清理一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/10c1a86a2e28de9eebd9e286f16750f0cf3f4aa5)。

## 2026-12-16 02:30（北京时间，Mac）· 分次退件算出零分，怎样确认件数并保留最后一分钱

**选题和入口**　从 `be33696` 同步。原 JDK 金额示例可算出零分，MySQL 另要求明确退件规则，旧 H2 却允许普通合成成功结果直接把零分申请计入已退件数。新增[单行零分退件验收](scenarios/partial-refund-budget.md#zero-cash-return)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1fe3fcff63a4f75bb19030fa4c257e5c08658530) · [操作、SQL 与输出](../labs/h2-refund-pending-line/README.md#zero-cash-return)。

**真实验证**　macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232。新命令连续通过三次。3 件实付 1 分，首笔收 2 件只加件数，末件退 1 分。拒收不消耗件数。另验中间零分、旧回执不清新申请、跨行复用凭据被拒、约束失败回滚、两个实际锁等待者的重复与冲突，以及同 JVM 关闭全部连接后重开核账。验收和渠道证据为合成输入，未测外部仓储、实际打款、零分强停及多行付款预算联调。

**回归和检索**　原正额基线、正常重启、强停、JDBC 提交断连及 JDK 整数分摊均通过。独立运行教程片段及 SQL，另在旧表结构验证零分待付记录拒绝重放和普通结算，未迁移历史数据。根项目 Maven 通过 11 项、跳过 3 项。Skill 格式与本地链接通过，50 个场景、425 条标注用例。检索演练 6 个问题命中证据，真实仓储验签与 MySQL 多行联调仍为缺口，抽查 16 条原有线索。未安装或调用客户端。

**清理**　测试进程全部退出。已清理 H2 文件库、测试 JAR、临时编译类、独立 Maven 和构建产物，Docker 只清点。远端核实后移除本轮检出和校验依赖，结果写入本机活动记录。

## 2026-12-16 03:00（北京时间）· 钱包已发布的兑换出现迟到冲突

**选题与入口**　从 `7d910d1` 同步。已有成对发布能保护未发布转换，但已发布后出现冲突，旧筛选仍可能把可疑会员视为可信入选。[钱包和背包价值筛选](scenarios/wallet-bag-segment.md#historical-conflict)增加会员级隔离及处置边界，更新数据库目录、待办与 Skill；参照 MySQL 官方锁定读、一致性读和 8.0.46 锁测试。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB 回环 TLS 与 PyMySQL 1.1.2。`sh labs/mysql-wallet-bag-segment/verify.sh --publish` 观察到迟到冲突等待同一会员的真实主键锁；发布后独立读保留已发布的 4700+400，资格改为待核查，已齐的第 2 笔停止，重送原值不解除，另一个 5100 会员仍入选。`sh labs/mysql-wallet-bag-segment/verify.sh` 原合计和严格门槛回归通过。未验另行结案、已导出名单撤回、真实跨库/CDC、BI 或生产。

**检索与清理**　50 场景、426 标注用例和项目发现检查通过，未运行客户端模型。临时实例、下载及解包已清理，Docker 不存在、JAR 基线不变，不动共享缓存；远端核实后清理一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1383ee62b7b2c88ff09a303e95f7343cb7ec3edd)。

## 2026-12-16 03:30（北京时间，Mac）· 发货对账早班重推覆盖晚班

**选题与入口**　从 `b5e254ef` 同步。原例让补录只写回执，同组重推仍可能把晚班的 3 单改成 0，时效规则看不出班次乱序。新增[按到期班次查数](scenarios/shipment-reconciliation-freshness.md#latest-due)，同仓按开班时间选已到期计划，缺回执留空。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/23532f6c9efc65b537896aaaef095a138ab11dd3)

**实测与限制**　macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、Pushgateway 1.11.4 与 Prometheus 3.16.0。两次[隔离联调](../labs/prometheus-pushgateway-warehouse-batch/README.md#latest-due)通过。迟报使上海、北京的推送值变为 7、0，到期结果仍为 0、3。北京缺报、未提交和回滚均未沿用上一班的零。另验宽限顺序颠倒、提前交、撤权恢复和停网关。无到期与大整数仅验 MySQL 加 HTTP 采集。未验证网关并发写入裁决、动态切窗、历史时点审计或生产看板。

**回归与检索**　[原回执](../labs/mysql-shipment-shift-coverage/README.md)与网关时效前后输出一致，两组 promtool 规则通过。JDK 21.0.5、Maven 3.9.11 根工程通过 11 项，跳过 3 项。Skill 格式、本地链接、50 场景和 432 条[标注用例](../skills/middleware-solutions/references/catalog-cases.json)通过。沿检索流程核对 5 个新增问法，网关按班次原子拒绝旧写仍为缺口，另抽查 16 条既有线索。未安装或调用客户端 Skill。

**清理**　本轮测试进程已退出，临时实例、测试数据、下载包、独立依赖和构建产物已移除。Docker 仅清点。保留独立检出和校验模块至远端核实，后续清理写本机活动记录。

## 2026-12-16 04:00（北京时间）· 从独立 MySQL 封账核对 ClickHouse 看板

**选题与入口**　从 `f30f002` 同步。旧覆盖门禁的独立清单是同一 ClickHouse 测试输入；本轮接真实 MySQL 上游事务，沿用 ClickHouse 全版本差集和单发布者切换。[场景](scenarios/visit-pv-uv.md#mysql-source-seal)与两侧组件目录、待办、Skill 补入口。参考 MySQL COMMIT、ClickHouse JSONEachRow 和 EXCHANGE 官方资料。

**实测**　`sh labs/clickhouse-visit-pv-uv/verify-upstream.sh`，OpenAI 托管 Debian 13 x86_64，CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS 与 ClickHouse 22.8.5.29 回环 HTTP。独立连接看不到未提交封账；清单与接收均 4 条，缺撤销、多收订单页时页首保持 3 PV/2 UV。完整新版（含同内容重投）发布后第二天确认为零，区间 2 PV/1 UV，旧批和同批重放不切回。无真实采集、线上关闭日期凭据、CDC、生产 BI、多分片或并发发布结论。

**检索与清理**　50 场景、433 标注用例，格式和项目发现通过，未调用客户端模型。两库退出，发行包、解包、驱动、数据目录已清理；Docker 不存在，JAR 基线不变，不动共享缓存；核实远端后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d25a9fec29d44098a085ee436a187d3ac41b0f95)。

## 2026-12-16 05:00（北京时间）· 结转后退款持久待核对

**选题与入口**　从 `bf11a51` 同步。之前晚退款只返回待核对；[佣金结算重放](scenarios/commission-settlement-replay.md#late-refund-review)增加可独立查询的凭证，统一退款身份，更新数据库组件、待办和 Skill。参照 MySQL InnoDB 锁定读、提交回滚和官方锁用例。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB 回环 TLS、PyMySQL 1.1.2。`sh labs/mysql-commission-settlement/verify.sh --refund-release`：结转先提交，晚退款等待真实主键锁后留凭证；同号同内容在新连接重放不新增，改额及换付款或分支被拒；待核对写入回滚后原号重试。两条不同退款各一条凭证，结转 199 分、提现余额不变，没有新增账户冲回。退款先完成仍结转 198 分。`--refund-adjustment` 回归通过，含真实跨付款同唯一键等待；没有生产数据、渠道、提现、财务结案或历史迁移。

**检索与清理**　50 场景、434 标注用例、Skill 格式和项目发现通过，未运行客户端模型。两次独立 MySQL 测试的实例、下载、数据目录和解包已清理。Docker 不存在、JAR 基线不变，不动共享缓存。远端确认后清理一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4e93d2276fdb68fca66946655efd98167571db0b)。

## 2026-12-16 05:30（北京时间，Mac）· 推荐页清缓存后又出现旧价

**选题与入口**　从 `27821405` 同步。商城最低价已能区分免费和无价，原先没有验证慢查询在改价后回填。新增[按列表版本缓存](scenarios/catalog-sku-price-publication.md#price-cache)，MySQL 同事务发布，Caffeine 复用同一快照的结果。每次读仍查主库版本。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f35060785e20b1e90b5b8ac2d64b0d73a24f4844)

**实测与边界**　macOS 26.5 arm64、JDK 21.0.5、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、Connector/J 8.4.0、Jackson 3.3.0、Caffeine 3.3.1。[三次隔离联调](../labs/mysql-sku-price-publication/README.md#price-cache)通过。单键清除后 17.49 被迟到的 null 覆盖，按版本读仍为 17.49。另验回滚、下架后保留免费商品、缺版本时拒绝读取并回滚写入、人工修复。观察到第二个发布者争用版本行，从 v5 到 v7 保留两次改价。只测单 JVM 固定列表，未验多实例、回档、批量关联改写、线上前端或结算。

**回归与检索**　原价格、分页、DTO 用例前后输出相同，单独运行教程片段得到 19.99、0.00 和显式 null。Maven 3.9.11 通过 11 项，跳过 3 项。Skill 格式和链接、50 个场景及 441 条[标注用例](../skills/middleware-solutions/references/catalog-cases.json)通过。按流程查到 6 个新增问题的证据，跨 JVM 回档恢复保留为缺口，另抽查 18 条既有线索。未安装或调用客户端 Skill。

**清理**　测试进程、临时 MySQL、下载包、独立依赖、JAR、编译输出和临时数据均已清理。Docker 仅清点。独立检出与校验模块留到远端核实，后续清理记录在本机。

## 2026-12-16 06:00（北京时间）· 分库库存移交的建单回包和裁决断线

**选题与入口**　从 `7bab141` 同步。双库裁决前轮跳过即时应用但不含网络断线；本轮增加真实回环 HTTP 的不确定结果与按原号查权威裁决。[限时购物车](scenarios/cart-hold-quantity.md#cross-db-http-recovery)更新场景、数据库目录、待办和 Skill。参考 MySQL 提交与 Python HTTP 客户端文档。

**实测**　`sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-http`，OpenAI 托管 Debian 13 x86_64，CPython 3.12.16、PyMySQL 1.1.2、两个独立 MySQL 8.0.46/InnoDB（回环 TLS）与回环 HTTP。裁决前断线无订单、同号重试提交后断线已有一单；另一操作撤销后同样断线。原始查询缺失、到期、200 但正文截断均不释放，核对载荷不符不动账。依完整原裁决重复恢复，3 件转订单、3 件释放（含普通到期 1 件）；原双库无 HTTP 回归通过。未验证真实服务认证、网关、主从、Redis、付款、可售再次分配或长期调度。

**检索与清理**　50 场景、442 标注用例、Skill 格式和项目发现通过，未调用真实客户端模型。两次双库验证的临时实例、HTTP 进程内服务、发行包、解包及数据清理。Docker 不存在、JAR 基线不变、不动共享缓存；远端核实后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/962773fe2739419615642985dfa4b61ff0235cb1)。

## 2026-12-16 06:30（北京时间，Mac）· 查单结果同时出现提交与撤销，库存能否归还

**选题与入口**　从 `36089a4c` 同步。原查单客户端按最后一个同名字段改账，且检索指引仍把单份跨库移交列为缺口。修正[场景选择](scenarios/cart-hold-quantity.md#ambiguous-verdict)和[检索指引](../skills/middleware-solutions/references/routing.md)，区分重发、重名和参数冲突。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5d3de0106d6b6af8b56d60f002cecba7e030247b) · [命令、两库状态与证据](../labs/mysql-redis-cart-hold/README.md#ambiguous-verdict)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、两个 MySQL 8.0.46 实例与回环 HTTP。完整回包追加相反决定，旧客户端误放已建单的 3 件，却把已撤销的 2 件转给订单。修复后单份建单请求字段重复返回 400 且不写入，九种重名回包均保留冻结，正常重发和两次补查后订单占用 3 件、释放 3 件。最终三次通过，含一次从零下载。回归同库单件、整单、双库、断线与截断。未测网关鉴权、多 SKU 跨库、Redis、支付、再次销售或自动扫尾。

**检查**　根项目 Maven 通过 11 项、跳过 3 项。Skill 元数据、链接和索引检查覆盖 50 个场景、447 条标注用例。按检索流程演练新增四问均指向单份预留的双库证据，生产网关多 SKU 跨库验签与自动扫尾一问保留为缺口。另抽查 18 条既有线索。未安装或调用客户端 Skill。

**清理**　测试进程已退出，临时数据库、下载包、工作目录、隔离依赖与构建 JAR 已清理。Docker 仅清点。独立检出和校验模块保留至远端核实，后续处理记入本机活动记录。

## 2026-12-16 07:00（北京时间）· 发货对账改班只改变未来班次

**选题与入口**　从 `4b63b0c` 同步。既有逐班覆盖采用静态排班，改班不能藏旧欠报或把旧零单数套给新版。[发货对账](scenarios/shipment-reconciliation-freshness.md#schedule-cutover)增加 MySQL 版本路由与按仓行锁，更新数据库入口、待办和 Skill。参考 InnoDB 官方锁定读；Prometheus 和 Pushgateway 仍只复用既有方案证据，没有本轮联调结论。

**实测**　`sh labs/mysql-shipment-shift-coverage/verify.sh --cutover`，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 回环 TLS。新版先暂不可见，回滚保留旧版；旧 Worker 真实等待仓主键后拒绝切换点旧回执。切换前仍欠的旧班可补 7；切换点被换走的旧 0 留审计，不进新班；新班从待完成到缺报，提交后才是真零，另一仓仍为 3。原固定排班脚本回归通过。未验证动态监控清单、生产审批与时点审计。

**检索与清理**　50 场景、448 标注用例与项目发现通过；未调用客户端模型。临时实例、驱动、发行包和数据已清除，Docker 不存在、JAR 基线不变，不动共享缓存。远端确认后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/486efa812e1956974c9301ed5206a8e0e4ab49fa)。

## 2026-12-16 07:30（北京时间，Mac）· 复查甲票却收到乙票引用，怎样让其他运单继续收件

**选题与入口**　从 `b366c4b5` 同步。原错票留作未确认，单一待确认名额下三次投递都是错票，后面的正常回执仍在等待。为[快递复查](scenarios/carrier-create-unknown.md#wrong-ticket)增加可选的[错票留证和处置](../labs/python-carrier-create-unknown/verify_delivery.py)。沿用预登记和发布绑定，区别同引用运单冲突。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/55e8aae43493f3ba0a3a9c1773e92aa249a5c742) · [命令与结果](../labs/python-carrier-create-unknown/README.md#wrong-ticket)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL、NATS Server 2.15.3、nats-py 2.13.0。未绑定及隔离回滚不确认，提交后确认前强停消费者。第五次投递仅保留一份证据，甲票仍隔离，乙票凭自己的消息恢复，待投递和待确认均为 0。同引用换主单另记冲突。缺主单、字段重名、原票状态不符或已有不同证据都不确认。最终三次通过，含一次从零安装。固定流，每票一次额外复查，使用合成回执，未验真实承运商、丢失发布确认后的补绑、同名流重建或实际交运。

**回归与检索**　原回环 HTTP、强停恢复、JetStream 重投三组修改前后输出一致。根项目 Maven 通过 11 项、跳过 3 项。Skill 元数据和链接检查通过，50 个场景、454 条标注用例。新增五问能定位示例和证据，同名流重建后自动解锁一问标为缺口。另抽查 18 条既有线索。未安装或调用客户端 Skill。

**清理**　测试进程已退出，临时流、SQLite、安装包、隔离依赖及构建 JAR 已清理。Docker 仅清点。独立检出和校验模块留到远端核实，后续清理记录在本机。

## 2026-12-16 08:00（北京时间）· 商品已删，不让旧改名信号复活搜索结果

**选题与入口**　从 `6fab25a` 同步。已有商品版本纠错与 Meilisearch 搜索筛选各自成立，缺异步索引任务失败或进度漏写后怎样复读权威源。[商品标题搜索](scenarios/product-title-search.md#mysql-title-projection)增加 MySQL 最新版本扫描与真实 Meilisearch 任务终态，更新组件目录、待办和 Skill；参考 Meilisearch 官方发行与异步任务说明。

**实测**　`sh labs/meilisearch-storefront/verify-mysql-projection.sh`，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2，MySQL 8.0.46 InnoDB 回环 TLS＋Meilisearch 1.58.0 回环 HTTP。真实任务缺主键失败，进度保持不动；改名任务成功但进度写入前注入失败且源已删除，新连接补扫后 adapter 无结果，另一个 charger 保留，旧改名不复活，较高版本显式恢复才查到 lamp。原筛选、排序和缺货更新回归通过。未验网络断线、进程崩溃、多发布者、CDC 或生产。

**检索与清理**　50 场景、455 标注用例、格式和项目发现通过，未调用客户端模型。MySQL、Meilisearch、驱动、下载及解包已清理，Docker 不存在、JAR 基线不变，不动共享缓存。远端核查后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/94b77b249a63a254adeb8e459cbbca7bf2f17a9a)。

## 2026-12-16 09:00（北京时间）· 原 AOF 恢复也不能只看待确认数

**选题与入口**　从 `5dc5ce0` 同步。既有无持久化与旧 RDB 恢复不同，原 AOF 可保留 PEL，却不能证明每条已做或业务全收到。[发货任务超时重领](scenarios/shipment-task-lease-recovery.md#aof-pel-restart)加入相应分支，更新组件、待办与 Skill。参考 Redis 持久化官方文档。首次并行双目标编译出现对象被清理，改为依次构建两个目标并重新从官方包全量通过。

**实测**　`sh labs/redis-mysql-shipment-trim-recovery/verify.sh --aof`，OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、Redis 7.4.12 `appendfsync always` 与 MySQL 8.0.46 回环 TLS。只强停隔离 Redis；重用原 AOF 后 101 已 ACK 未回到待确认、102 已落库只重放、103 才新做，旧 ACK 被拒。即使待确认归零，MySQL 补扫找出从未入队的 104，最终四条原任务各一条结果。原 `--rdb` 回归通过。未验停电、损坏 AOF、AOF 重写、主从、双库回退或生产发货。

**检索与清理**　50 场景、456 标注用例，格式与项目发现通过，未运行客户端模型。两套测试的 Redis/MySQL、下载、编译、解包、AOF 和数据都清理。Docker 不存在，JAR 基线不变，不动共享缓存；远端确认后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5081ff53c49b8c995d18c5a5ddf966069baa8d73)。

## 2026-12-16 09:30（北京时间，Mac）· 仓区配额换版后如何查原发布是否获批

**选题与入口**　从 `76aef1fd` 同步。原方案能判断当前内容相同，无法确认是哪次请求获批，换版后重交曾获批的内容也会冲突。为[仓区配额](scenarios/warehouse-quota-reload.md#publication-receipt)增加[批准键和原发布回执同事务写入](../labs/pyyaml-warehouse-quota/receipts.py)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/aa56ca6a1153dcb2530c1241844efd89df64a555) · [命令与证据](../labs/pyyaml-warehouse-quota/README.md#publication-receipt)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8 单节点。第 2 版提交后发送端不读回复，切换第 3 版并压缩旧历史，原发布回执仍可查，重交不回退。旧批次重放 9/21，新批次登记 6/15。同号同内容仅提交一次，不同号同内容或同号改内容均仅一方获批。最终四次通过，含一次从零安装。未测回执回收、整库回档、集群或实际派单。

**回归与检索**　两段教程、11 项 YAML 测试、原计划登记、并发发布与强停、打包路由条件写通过。根项目 Maven 通过 11 项、跳过 3 项。Skill 元数据、链接及索引检查覆盖 50 个场景和 461 条标注用例。按流程新增四问命中，整库和文件同时回档后自动证明审批一问保留缺口。另查 18 条既有线索。未安装或调用客户端 Skill。

**清理**　测试进程已退出，etcd 数据、YAML 候选、下载包、隔离依赖和构建 JAR 已清理。Docker 仅清点。检出和校验模块保留至远端核实，后续清理记入本机活动记录。

## 2026-12-16 10:00（北京时间）· AutoPOI 上传流只获取和关闭同一条

**选题与入口**　从 `ea2a763` 同步。既有发货表验证了页签与归档，但再次读取上传流关闭可能关闭另一条。[发货 Excel](scenarios/shipment-file-import.md#multipart-stream-owner)增加单次获取、资源关闭与登记分界，更新组件入口、待办和 Skill。查阅 AutoPOI 2.0.7 源码、Spring MultipartFile 和 Java 资源异常规则。

**实测**　`labs/autopoi-shipment-sheet/verify.sh` 下载阶段有间歇性超时；按同一官方发行、固定 SHA-256 逐项重试后运行同一个 `run_mysql.py`。OpenAI 托管 Debian 13 x86_64，JDK 21.0.13.1、Spring Web 6.1.21、AutoPOI 2.0.7/POI 5.5.1、Commons IO 2.21.0、Connector/J 8.4.0 与 MySQL 8.0.46/InnoDB 回环 TLS。独立跟踪流旧对照取得两条，读过的关闭 0、未用的关闭 1；正确路径取一次关一次，`000042-1` 写一行，坏表或关闭异常零行，双异常保留解析为主。原隐藏页、归档与回滚回归通过。上传对象为合成替身，未验 Servlet 临时件或生产资源泄漏。

**检索与清理**　50 场景、462 用例、格式与项目发现通过，未运行模型。验证用进程、数据库、依赖、归档、JAR、编译类与信任库已清理；Docker 不存在、不动共享缓存。核对远端后移除一次性检出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/77f6a8fc4929724daa0babd3493b3b4a08684a64)。

## 2026-12-16 11:00（北京时间）MySQL：同款不同规格共享每日限购

- 选题：main 原实验按 SKU 限购且覆盖跨日取消；若业务定义同一 SPU 按日累计，按 SKU 限量或仅校验本单均不够。新增独立场景段、组件入口和 Skill 命中用例。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5820d29b157ab0de4812fa0dcf92698cffa7de7c)。对照 [MySQL InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[8.0.46 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)和现有每日用量示例。不是实际商城规则认定。
- OpenAI 托管 Linux x86_64，CPython 3.12.16；真实 MySQL Community 8.0.46/InnoDB 回环 TLS、PyMySQL 1.1.2。运行 `sh labs/mysql-spu-daily-limit/verify.sh`：首跑修正 SQL 保留字后重新启动，终版通过。单车红 1＋蓝 2 拒绝且零写入；不同请求 A 红 2、B 蓝 1 在同一 SPU 行产生经连接 ID 核对的真实等待，最终只落 A，库存 3/6；跨天同键不占新桶，改单冲突；第二 SKU 缺货使先扣库存、两个 SPU 用量和订单全部回滚，新请求随后成功。旧 `sh labs/mysql-daily-purchase-limit/verify.sh` 回归通过。
- `git diff --check`、脚本语法、Skill 校验、50 个场景/463 个检索用例及项目发现有无入口对照通过，未调用用户客户端或模型。未验真实政策、规则换版、该方案取消、支付、压测及跨库。
- 清理：失败和通过的临时 MySQL 进程均已退出，临时数据/依赖目录为空；JAR 前后清单相同。云端无 Docker，未下载或删除镜像，未动共享缓存或用户设备。

## 2026-12-16 11:30（北京时间，Mac）· 订单确认付款后让未付核查失效

**选题与入口**　从 `07bfc412` 同步。[支付对账](scenarios/payment-notify-idempotency.md#order-review-change)旧例只在收到通知时更新分类。本机复现订单已付或改绑交易后，按当前交易号重放只有状态的通知，仍返回未付核查。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/36a7c0ca03f34629d39bad93ebfab67b9037d6b3)将[旧分类转人工](../labs/sqlite-closed-payment-reconciliation/verify.py)与本地订单变更放在同一事务。见[命令与证据](../labs/sqlite-closed-payment-reconciliation/README.md#order-review-change)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。[新脚本](../labs/sqlite-closed-payment-reconciliation/verify_changes.py)终版直接运行三次结果一致。独立连接确认旧快照仍见待付，新事务读到已付、冲突、预留 3。另验交易改绑再改回、金额币种变化、回滚、核查更新失败与写锁释放后重试。旧库升级中断无残留，重试转人工 3 条，重复升级 0 条。教程查询另在两库运行，完整性和外键检查通过。仅合成证据和同库普通更新，未验真实渠道、退款、释放库存、人工结案或跨库撤回任务。

**回归与检索**　原支付分类、库存审计触发器、写发货事件前重读件数的前后输出一致。Maven 通过 11 项，跳过 3 项依赖 RocketMQ 的测试。Skill 元数据、链接及索引检查覆盖 50 个场景和 468 条标注用例。按检索流程新增 4 问命中支付对账，跨库撤回已领任务列为缺口，另抽查 22 条原有线索。未安装或调用客户端 Skill。

**清理**　20 个登记进程组已退出。临时 SQLite 数据、构建 JAR、独立 Maven 目录及测试工作目录已清理。Docker 只清点，检出与校验依赖留至远端核实，后续清理记入本机活动记录。

## 2026-12-16 12:00（北京时间）MySQL：活动快照首次 POST 丢回包查原版

- 选题：main 已覆盖活动快照多次翻页和清理，但首次 POST 未拿到版本时无法续原版。新增独立回环实验、组件入口和 Skill 路由，对照 [MySQL COMMIT](https://dev.mysql.com/doc/refman/8.0/en/commit.html)、[InnoDB 加锁源码 8.0.46](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)及仓库原快照实现。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/76e0543b515b1a8a3628cebb5a7f8a32a5c9a51e)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL Community 8.0.46 回环 TLS、PyMySQL 1.1.2。执行 `sh labs/mysql-activity-snapshot-receipt/verify.sh`。首次测试修复 Python 名称遮蔽后终版通过：快照与回执一起回滚；提交后主动关 HTTP socket，真实客户端没取得首版。候选换成 104 后重发返回原版首页 101、总数 3，库内仍只有 1 版；同键改筛选或页大小 409，显式刷新读 104、另一查看者相同键独立；到期和删列表后旧键均 410，不造新版。未验真实活动和鉴权、同键并发、回执清退、跨机时钟或故障切换。
- 旧 `sh labs/mybatis-plus-activity-candidates/verify.sh --snapshot` 回归通过：系统无 javac 可执行入口，临时使用 JDK 21.0.13.1 编译模块适配，MyBatis-Plus 3.5.16 / Connector/J 8.4.0。原版三页 101、102、106 与刷新 104、范围、空集、截止清理及缺明细检查均通过。目录检查 50 个场景/469 个用例、Skill 结构及有无项目发现对照通过，未运行用户客户端或模型。
- 清理：本轮各次临时 MySQL 和 HTTP 均退出，下载和编译文件随本轮目录清除（包括临时 JAR、class、编译命令适配），JAR 基线一致；无 Docker，未拉取或清理镜像，共享缓存未动。

## 2026-12-16 13:00（北京时间）MyBatis 与 MySQL：零现金和未完成分别筛

- 选题：main 已有回调与积分撤销方案，缺少列表把默认 0、NULL、完成和冲正分开核对的 MyBatis 实测。新增合成订单的 Mapper、组件入口及 Skill 用例。参照 [MyBatis 动态 SQL](https://mybatis.org/mybatis-3/dynamic-sql.html#trim-where-set)、[WhereSqlNode 3.5.19 官方源码](https://github.com/mybatis/mybatis-3/blob/mybatis-3.5.19/src/main/java/org/apache/ibatis/scripting/xmltags/WhereSqlNode.java)及 [MySQL NULL](https://dev.mysql.com/doc/refman/8.0/en/null-values.html)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a43993c89681d073c7f2cd6175de5e47651de088)。
- OpenAI 托管 Linux x86_64，JDK 21.0.13.1 / CPython 3.12.16、MyBatis 3.5.19、Connector/J 8.4.0、MySQL Community 8.0.46/InnoDB 回环 TLS。运行 `sh labs/mybatis-mysql-order-settlement-filter/verify.sh`。缺 AND 的 Mapper 在真库报 1064；旧正额/NULL 查询漏三个零值，合并 NULL 和 0 又混入完成和未知。按权威结算证据的结果为待处理 [1,2]、完成 [3,4,9]、冲正 [5]、未知 [6,8]。会员 42 已完成且现金为记零/正数/未知分别 [3]/[4]/[9]；会员 99 只返回 [7]。未验证真实积分钱包、渠道、净额、历史迁移或生产性能。
- `git diff --check`、脚本语法、50 个场景/470 个用例及 Skill 结构与项目发现对照通过，未启动真实用户客户端或模型。验证退出时只清本轮临时 JAR、信任库、MySQL 数据和下载目录；JAR 基线相同、MySQL 进程退出。云端无 Docker，没有镜像变化，未动共享缓存。

## 2026-12-16 13:00（北京时间，Mac）· App 和网页分批交付时怎样核算注册留存

**选题与入口**　从 `97fc38b1` 同步，推送前合入至 `ced211de` 的 MyBatis 结算筛选更新。原 [MySQL 方案](../labs/mysql-cohort-retention/README.md)依赖已完成的单日标记。为[注册留存](scenarios/signup-cohort-retention.md#two-source-retention)增加两端分交 Parquet 的离线选项。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fb41be55446c51895e026c6bb51a8d83e0e98a73) · [运行与证据](../labs/duckdb-cohort-retention/README.md#evidence)。

**实测**　macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。运行 `sh labs/duckdb-cohort-retention/verify.sh`。网页缺交时不计该队列，跨端三次只算一人，双空批为真零。补齐前后 D30 汇总为 1/3 和 2/4。另验同版冲突、错版、过早封空、校验失败回滚、旧读快照及重新开库。[独立复算](../labs/duckdb-cohort-retention/verify_windows.py)用 48 份文件核对五个窗口的 180 个队列单元和 60 个汇总。合成数据、可信清单、单进程单写，未验真实采集、身份合并、BI 或 MySQL 联调。

**回归与检索**　教程片段与 DuckDB 分区、买家去重和首付口径回归通过。Maven 通过 11 项，跳过 3 项依赖 RocketMQ 的测试。整合后重跑完整入口、Skill 格式与链接检查及 50 场景、476 条标注用例。沿检索流程新增五问命中，缺少统一会员键时自动识别自然人仍为缺口。另查 27 条既有线索，含远端新用例。未安装或调用客户端 Skill。

**清理**　23 个登记进程组均已退出。临时数据库、Parquet、DuckDB 依赖、构建 JAR 和本轮 Maven 目录已清理。Docker 仅清点。一次性检出、整合补丁和校验依赖保留至远端核实，后续清理记入本机活动记录。

## 2026-12-16 14:00（北京时间）MySQL：相同运单号的迟到签收按原签发归属

- 选题：main 已验子母单和供应商范围内的运单批次，但号码复用后按「最近一条」会签错包。新增 MySQL 签发作用域、待核对回执及 Skill 用法；对照 [MySQL 二进制字符串](https://dev.mysql.com/doc/refman/8.0/en/binary-varbinary.html)、[8.0.46 InnoDB 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)和原子母单例。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b25675da00c3e656e8ba170a6f834cfc93662972)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL Community 8.0.46/InnoDB 回环 TLS、PyMySQL 1.1.2。执行 `sh labs/mysql-carrier-label-identity/verify.sh`，只看同账号号码的对照选到 P2；缺引用、错账号、号码不符仅持久化待核对，零签收。旧原引用只签 P1，重送回原结果，同事件改引用冲突，P2 仍未签；不同承运账号分开签 P3/P4，`123` 的引用只签 P5，六条原行分配未变。复用是合成假设，未验证实际承运商、鉴权、签发改绑、撤签、同键并发或迁移。
- `sh labs/mysql-shipment-line-allocation/verify.sh --waybill` 回归，签收件数 2/2/2/3/3；50 场景/477 检索用例、Skill 结构、发现对照、脚本语法及差异检查通过，未调用真实客户端或模型。进程与本轮下载依赖和临时库退出清理，JAR 基线无变化；没装 Docker、没动镜像和共享缓存。

## 2026-12-16 14:30（北京时间）活动还差不到一分，印尼语提示却显示零

- 选题来自[活动提示](scenarios/localized-promotion-template.md#request-amount)。原模板的试渲染通过，实际请求的 `0.004` 却与真零同显 `0,00`。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b032c3b6b169974fee8e9cbe32cd6e27f479da09)在组装响应时检查门槛和剩余金额。两位小数无法精确展示或金额缺失时只隐藏本次两条提示，保留生效版本。
- macOS 26.5 arm64，OpenJDK 17.0.16、21.0.5 分别运行 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`。[对照](../labs/jdk-localized-template-reload/README.md#request-amount)覆盖 `0.004`、`0.006`、空值、门槛多位小数、尾零、真零、八种坏包和重排。按[发行包命令](../labs/nacos-order-config/README.md#promotion-run)用本机 Docker、JDK 17、Nacos Server 和 Java SDK 3.3.1 单节点联调，连续两次隐藏后[无需重发即可恢复 v3 两条提示](../labs/nacos-order-config/README.md#request-amount)，含分组与跨 JVM 恢复共四项通过。
- Maven 3.9.11 根项目 `verify` 通过，14 项中三项跳过。MySQL 权威记录示例仅用 JDK 21 编译，未做组合联调。未验线上页面及发奖。Skill 格式、链接和索引通过，50 场景、480 个标注用例。检索演练从“还差不到一分显示零”找到两组证据，自动发奖明确无覆盖，另查卡价、留存、支付、关单和配额。未安装或调用客户端 Skill。
- 测试进程已退出，按 ID 核实移除本轮容器，清理临时发行包、独立依赖目录和构建产物。复用本机镜像，未删镜像、卷或网络。

## 2026-12-16 15:00（北京时间）MySQL：LTV 展示前 N 天不含 DN

- 选题：原例按零基 D 序返回累计数据；看板「含注册日的前 N 天」应读 D(N−1)，不是累计至 DN，也不是精确日留存。新增边界用例、展示映射及 Skill 入口，不改原累计 SQL。查 [MySQL 日期函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)和现有留存例。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e2a38f72eb64727dfea528d14a2544ee0f9efde6)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB 回环 TLS，PyMySQL 1.1.2。首取依赖连接超时，用固定依赖和校验值有界重取。执行 `sh labs/mysql-cohort-payment-ltv/verify.sh --dashboard`：跨月 D13 末一毫秒计入，D14 零点不计入前 14 天。分别得到 129/2=64.50 分/人（前 14 天）与 329/2=164.50（含 D14）；1–7、14/30/60/90/120 各列成对核对。D13 缺一来源或未封账仍待统计，不提前填零；前一日注册和注册前支付均排除。原命令不带参数回归通过，7 人首日 9 分、完整次日 207 分，固定队列比较仍正确。未连 Quick BI、真实订单、退款和夏令时区。
- `git diff --check`、Shell 语法、Skill 结构、50 场景/481 检索样例和项目发现对照通过，无真实模型调用。初次失败与重取后的临时目录、下载和 MySQL 进程均清理，JAR 基线相同，未动 Docker 镜像或共享缓存。

## 2026-12-16 15:00（北京时间，Mac）快递复查回执入流后丢了发布确认

- [快递下单结果未知](scenarios/carrier-create-unknown.md#lost-puback)已有收件重投，发布位置没能保存时仍缺绑定依据。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2000cab2d88771445f1b78e71b49fed818de144b)在 SQLite 固定原票、发布编号、完整字节和预期流末序号。丢确认只核对原位置，补绑后仍等收件才判断是否有冲突。
- macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL、NATS Server 2.15.3 单节点文件流、nats-py 2.13.0。按[安装命令](../labs/python-carrier-create-unknown/README.md#receipt-tools)和[实测对照](../labs/python-carrier-create-unknown/README.md#lost-puback)运行。故意不接收 PubAck，重启后旧条件重发被拒绝。写库回滚后两次并发核对只绑定一次。序号 1 重投后甲票仅一条冲突，乙票正常，错引用单独隔离。编号或原文不符、原件被删均暂停。合成输入，未验真实渠道、真实丢包、同名流重建或交运。
- 原回环 HTTP、强停恢复、重投、隔离回归通过。快进保留远端 LTV 改动后重跑本例与根项目 Maven 3.9.11 验证，根项目 11 项通过、3 项跳过。Skill 元数据、链接及 50 场景 485 个标注用例通过。演练区分发布确认和消费确认，缺发布计划不自动认领，另查库存、出站事件和 LTV。未安装或调用客户端 Skill。
- 本轮测试进程退出，临时流、数据库、发行包、独立依赖与构建目录已移除。Docker 仅清点。远端核实后清理本轮检出及合并时保留的副本。

## 2026-12-16 16:00（北京时间）Nacos：启动时验证远端配置和最终来源

- 选题：main 已覆盖配置监听和最后可用版本恢复，尚缺错误 Data ID、本地默认与覆盖时的启动门禁。参照 [Nacos 3.3.1](https://github.com/alibaba/nacos/releases/tag/3.3.1)、[配置客户端 API](https://nacos.io/en/docs/latest/manual/user/open-api/)和 [Spring Boot 外部配置](https://docs.spring.io/spring-boot/reference/features/external-config.html)。新增场景及 Skill 入口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f9772f2c55ce8ee61bd70760003925463bbd6866)。
- OpenAI 托管 Linux x86_64、JDK 21.0.13.1，官方 Nacos Server 3.3.1 回环 HTTP，复用同发行包 Spring Boot 4.0.9 Binder / Spring 7.0.10 上下文。下载档案并校验后，以 `NACOS_LAB_ARCHIVE` 传给 `sh labs/nacos-startup-config-gate/verify.sh`。首次失败后对照 API 修正嵌套 content 解析。终版六个独立 JVM：正确配置与经批准的备用目标各 READY；错 Data ID、意外来源、允许来源但错误目标、同值但实际被未批准来源覆盖均退出 2。没有真实数据源/Redis、SCA 自动导入、生产鉴权、探针或注册联调。
- 组件/场景入口、脚本语法、差异、Skill 结构、51 场景/486 检索样例和项目发现对照通过，无模型调用。两次实验服务均退出，发行包、展开目录、临时 JAR、用户目录和日志均清理；仓库 JAR 基线一致。无 Docker，不动共享 Maven 缓存。

## 2026-12-16 16:00（北京时间，Mac）仓区配额回执清理后防止旧发布号复用

- [仓区配额](scenarios/warehouse-quota-reload.md#receipt-retirement)待办中，直接删除第 2 版成功回执会让旧号基于第 3 版发布第 4 版。已在独立 etcd 节点复现。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e70ee040acd7f9e138bdfe05b4e702ec01de6b72)增加逐笔许可、撤销与按修订回收。保留原键并替换明细，原号查询和重发都明确返回 `Retired`。
- macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3、etcd 3.6.8 回环单节点。运行 `python3 -B labs/pyyaml-warehouse-quota/verify_retention.py` 三次及[临时安装脚本](../labs/pyyaml-warehouse-quota/README.md#etcd-picking-admission)一次。[对照和输出](../labs/pyyaml-warehouse-quota/README.md#receipt-retirement)覆盖撤销重签、两个回收者、未读回复、压缩和迟到读回。回执当前值 249 变为 31 字节，未测磁盘空间。旧计划保留 9/21，新计划 6/15。未验生产审批、外部归档、集群切换或设备派单。
- 11 项配置测试及原计划登记、并发发布、回执联调通过，根项目 Maven 3.9.11 验证通过 11 项、跳过 3 项。Skill 元数据、链接与 50 场景 489 个标注用例通过。保留远端新增的 Nacos 启动配置场景后，复跑回收用例与目录检查，51 场景 490 个标注用例通过。检索演练区分回执明细、历史压缩及 MySQL 在途引用，不能从标记还原原始摘要。另查快递、活动和订单等场景，未安装或调用客户端 Skill。
- 本轮进程已退出，临时节点数据、候选目录、下载包、独立依赖与构建产物已清理。Docker 仅清点。一次性检出留到远端核对后清理。

## 2026-12-16 17:00（北京时间）MySQL：运营撤券与结算同时发生

- 选题：已有领券、到期、用券和关单释放实测，但「仅可撤销未占用的已发券」需要单独裁决撤券和结算的竞争。对照 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[InnoDB 8.0.46 读行源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0sel.cc)与原关单实验，补组件入口与 Skill 路由。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7b1240d9d11173f20982e0b418a057f531e97c90)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB TLS、PyMySQL 1.1.2。执行 `sh labs/mysql-coupon-revocation-race/verify.sh`，核对两方向不同连接 ID 的实际等待。撤券先持锁则不建单，下单先持锁则订单 1001 和占用保留；同号回执、改券冲突、写完前注入失败回滚和跨租户独立通过。真实业务授权、规则、当日退款或券包未联调。
- `sh labs/mysql-timeout-coupon-return/verify.sh` 回归通过（旧代重投不解下一单，恢复后库存 7）；脚本、差异、Skill 结构、51 场景/491 用例和发现对照通过，无模型调用。临时发行包、依赖、实例和数据清理，JAR 基线一致，云端无 Docker，不动镜像或共享缓存。

## 2026-12-16 17:30（北京时间）购物车冻结还没提交，分库订单已收到建单请求

- 接续[单份预留跨库交接](scenarios/cart-hold-quantity.md#prepare-receipt)。从 `b7774ac5` 复现旧入口误建 1 单。库存事务回滚后，订单库仍有决定。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/756e3a4a1904807fc1a7ea92a2f44219f64ea4e4)让首次建单和撤销都核对库存主库已提交的冻结，重试优先读原裁决。[命令、对照和限制](../labs/mysql-redis-cart-hold/README.md#prepare-receipt)。
- macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、两套 MySQL 8.0.46/InnoDB。运行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-http`，未提交、回滚、查无、读失败或载荷不符均为 0 裁决、0 订单。正常重试与断线恢复后 1 单 3 件，另释放 3 件。`--bridge` 两次按事务 ID 核实同号建单等锁，撤销先提交，2 件未建单。未验服务鉴权、多库存库整车交接、生产网关或支付。
- 无参数和 `--multi` 同库回归通过，Maven 3.9.11、JDK 21 根项目 `verify` 共 14 项，跳过 3 项，失败 0 项。Skill 文件格式、链接及 51 个场景、494 个标注用例通过。按流程从“冻结未提交就建单”和“错量撤销”找到两库及 HTTP 证据，跨库整车标为缺口，另抽查关单、结算、撤券和快递。未安装或调用客户端 Skill。
- 临时 MySQL、数据、发行包、独立依赖与构建产物已清理。Docker 仅清点。一次性检出待远端核实后清理。

## 2026-12-16 18:00（北京时间）商品类目建议在人工确认前变旧

- 已有 scikit-learn 中文标题基线，缺从预览到核对当前商品与类目并安全提交的步骤。参考 [scikit-learn 1.8 官方示例](https://scikit-learn.org/1.8/auto_examples/text/plot_document_classification_20newsgroups.html)、[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)和 [InnoDB 8.0.46 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0sel.cc)。补 [场景](scenarios/catalog-category-approval.md)、组件入口和案例；[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/56cfdbfc40a4e7cfd8e55b79167ecf9762e25fd8)。
- OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、scikit-learn 1.8.0、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2 回环 TLS。两次运行 `sh labs/mysql-catalog-category-approval/verify.sh`；旧商品修订 4、类目仍有效但换父级、类目停用均未写。按两个连接 ID 核对类目主键记录等待，改版提交后仍拒绝旧确认。无关类目和显示名编辑不挡正常确认；故障注入为 0 回执，重试只保存 cards/rev 6 一笔；同号返回原回执、另一份旧预览失效，陌生标题转人工。不代表生产目录、权限、真实发布或 LLM 已联调。
- 原 TF-IDF 三例回归，代码差异、脚本语法、Skill 格式、52 场景/497 标注案例、项目发现正反对照通过；未调用用户客户端或模型。清理本轮临时 MySQL、发行包、展开目录和驱动；无容器、无镜像，JAR 基线不变，不动共享依赖。独立检出保留到远端核对后再清理。

## 2026-12-16 19:00（北京时间）下单不能直读库存库，怎样核实购物车冻结

- 接续[购物车建单前核验](scenarios/cart-hold-quantity.md#inventory-service)。原方案需要订单服务读取库存主库。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e8ba48ce95b537f3a8eeaa6329bbb2d9688f8736)增加双向 TLS 库存查询接口，直读和服务查询共用同一套订单裁决。[命令与核对结果](../labs/mysql-redis-cart-hold/README.md#inventory-service)。
- macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、两套 MySQL 8.0.46/InnoDB、OpenSSL CLI 4.1.0、Python ssl 使用 OpenSSL 3.5.2。连续三次运行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-mtls`。无客户端证书握手被拒，报表服务收到 403，均未读取库存。订单服务查未提交冻结得到 404，库存表暂不可读得到 503，200 但内容不符也不落账。停服扫描保留 5 件，恢复后 2 条裁决、1 笔订单占 3 件、释放 2 件。再次停服并重放结果不变。
- 同一 Python 进程通过真实回环 HTTPS 查询库存。反向恢复仍直读订单库，未测生产隔离、业务用户授权、证书轮换或跨库多 SKU。回归双库直读争锁、回环 HTTP 断线、同库单份和整单。JDK 21、Maven 3.9.11 根工程 `verify` 通过，14 项中 3 项跳过。
- Skill 格式、链接、52 场景和 500 个标注用例通过。从禁止直读、同一签发机构仍被拒和停机重试找到本例，反向查单的双向 TLS 与证书轮换保留为缺口。另抽查关单、结算、撤券、快递。未安装或调用客户端 Skill。
- 测试进程退出，临时证书、实例、数据、发行包、独立依赖和构建产物已清理。Docker 仅清点。一次性检出等待远端确认。

## 2026-12-16 19:00（北京时间）Go 查价合并区分游客和会员

- [访客有效价](scenarios/box-list-price-view.md#scoped-price-flight)已有 Java 展示和无共享整页缓存模式；现有 Go 加载器只合并同 SKU，未给两种报价同时回源的做法。参考 [x/sync v0.19.0 DoChan 实现](https://github.com/golang/sync/blob/v0.19.0/singleflight/singleflight.go)及[官方包示例](https://pkg.go.dev/golang.org/x/sync/singleflight)。建议在已通过身份及报价资格核验后按 SKU 和可信报价范围合并，个人券另算；[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cb3b36674e3fd75b1f91cf663d6413075868d8eb)。
- OpenAI 托管 Linux x86_64，校验官方 Go 1.24.12 发行包，真实 x/sync v0.19.0 与 Go 回环 HTTP 服务。在 `labs/go-singleflight-price` 执行 `go test -mod=readonly -race -count=10 -timeout=65s ./...` 和 `go vet -mod=readonly ./...`。游客先发或会员先发，两种顺序均为 3 个调用、2 次上游 GET，游客 1050 分、会员真零；错档和缺档响应被拒。原等待方取消及下一次重新回源实测仍通过。远端购物车联调更新先快进保留，再重跑 Go 和 Skill 检查。不含账户资格、租户、个性券、持久缓存或现网接入。
- Skill 格式、52 场景/501 标注样例、项目发现正反检查通过，演练区分在途合并与整页缓存、访客视图与账户券，无模型调用。临时官方包、Go 模块和编译缓存已移除，仅给本轮临时只读缓存目录补写权限后删除，未动共享缓存；无容器或镜像，JAR 基线不变。一次性检出在远端核对后清理。

## 2026-12-16 20:00（北京时间）ClickHouse：给每笔实付核对最近一次箱子详情

- 已有[箱子访问与实付口径](scenarios/box-visit-sales-scope.md#paid-view-attribution)并列展示，不能据此推算转化；补双方身份和范围可信时每单归因的可运行方案。参考 [ASOF JOIN 文档](https://clickhouse.com/docs/sql-reference/statements/select/join#asof-join-usage)、[上游示例](https://clickhouse.com/blog/clickhouse-fully-supports-joins-part1)和 [22.8.5.29 HashJoin](https://github.com/ClickHouse/ClickHouse/blob/v22.8.5.29-lts/src/Interpreters/HashJoin.cpp)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca2b8fe274fd07f1a73f3154909609803f32929f)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16，校验官方 ClickHouse 22.8.5.29 Server，回环 HTTP 两次运行 `sh labs/clickhouse-box-visit-attribution/verify.sh`。一笔 100 分普通 JOIN 计成 300 分，按店铺、箱子、登录身份选最近详情后总 8 单 3,600 分不变，3 单 1,600 分可归因。跨午夜倒查，未来、同毫秒先后不明、同毫秒不同入口和匿名各按业务规则处理；30 分钟正好支持，超出 1 ms 不计。补报较近入口移动一笔归因，订单额不变，同入口重复无变化。不是因果转化或真实 BI；未验数据源、退款、发布水位和集群。
- 原箱子看板未知与真实 0 回归通过；脚本语法、差异、Skill 格式、52 场景/502 检索用例、项目发现正反对照通过；未调用用户客户端或模型。已清理下载包、两类测试临时 ClickHouse 实例和数据，JAR 基线不变，无 Docker 或共享缓存变动。一次性检出待远端核对后清理。

## 2026-12-16 20:00（北京时间，Mac）购物车待决补扫翻页漏退与库存反向查单

- 接续[双方不能直读对方数据库](scenarios/cart-hold-quantity.md#service-recovery)的交接。原单向示例仍需直读订单库。本轮[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7a719a7f5260285bc6082222e5861f018deb7009)由订单服务按原操作号提供授权查单，库存端按预留号补扫。[命令、两库断言与范围](../labs/mysql-redis-cart-hold/README.md#service-recovery)。
- macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 两实例、OpenSSL CLI 4.1.0、Python ssl 使用 OpenSSL 3.5.2。执行 `sh labs/mysql-redis-cart-hold/verify-handoff.sh --bridge-recovery`。报表服务 403 未读订单，SQL 503 和停机保留 6 件。首条待决，第二条转订单后 `OFFSET 2` 为空，按最后扫描编号继续却能释放第三条 2 件。首笔明确撤销后再退 1 件，重放仍只有 1 单 3 件。两向均为同一 Python 进程内的回环 HTTPS，未测生产隔离、轮换或跨库整车原子交接。
- 最终用例连续三次通过。保留并发新增的箱子访问归因记录和检索用例，基于 `1fca2df8` 再验一次并抽查双方检索。回归单向接口、HTTP 断线、直读争锁、同库单份及多 SKU。JDK 21、Maven 3.9.11 根工程 `verify` 通过，14 项中 3 项跳过。
- Skill 格式、链接、52 场景及 504 个标注用例通过。按“库存不能直读订单库”和“补扫第二页为空”找到命令与证据，证书在线轮换仍为缺口。另查关单、结算、撤券和快递，未安装或调用客户端 Skill。
- 本轮临时服务和实例退出，证书、数据、发行包、独立依赖及构建产物已清理。Docker 仅清点，检出与整合备份待远端确认后清理。

## 2026-12-16 20:30（北京时间，Mac）分仓发货表到期后，补扫之前也能拒收末份

- [人工撤回](scenarios/shipment-file-import.md#cancel-workbooks)需要操作员，单靠扫描会留下迟交窗口。本轮为[未齐发货批次](scenarios/shipment-file-import.md#expire-workbooks)补首份验单入库计时、写入复核和无人补交时的分页清理。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/158c970180278250dc249439af949cf537e3da61) · [配置、命令、核账与输出](../labs/openpyxl-shipment-text-ids/README.md#expire-workbooks)。
- macOS 26.5 arm64、CPython 3.13.7、Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4。运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_expiry.py`。末份在 1 秒窗口内已落到暂存目录，释放写锁时已超期，未补扫即返回 409，整批重试同样被拒。仅留 1 条取消记录。按时交齐则 1 张回执、4 行 8 件。另验删除异常回滚和恢复重扫。人为设置相同的过期时刻，前两家清单异常不影响第三家关闭。未验生产调度、时钟回拨和批次号复用。
- 新增 7 项连续三次通过，原有验单、登记、HTTP、跨批归属、续传和人工取消共 48 项回归通过。JDK 21、Maven 3.9.11 根工程 `verify` 通过，14 项中 3 项跳过。
- Skill 格式和链接、52 个场景与 508 个标注用例通过。按“末份等锁超期”和“坏清单挡住后页”检索到方案、代码和证据，区分续传提交超时和人工撤回，另查购物车、撤券、快递、关单和结算。未安装或调用客户端 Skill。
- 本轮测试进程均已退出，临时数据库、XLSX、独立测试依赖和构建产物已清理。Docker 仅清点，检出待核实远端后清理。

## 2026-12-16 21:00（北京时间）快递回执：同名流重建后不绑定旧票

- [快递下单结果未知](scenarios/carrier-create-unknown.md#stream-generation)已有固定流 PubAck 恢复，但流名和序号可在新建后复用。参考 [JetStream 管理 API](https://docs.nats.io/reference/reference-protocols/nats_api_reference)、[流信息响应架构](https://github.com/nats-io/jsm.go/blob/main/schemas/jetstream/api/v1/stream_info_response.json)和 [v2.15.3 服务端源码](https://github.com/nats-io/nats-server/blob/v2.15.3/server/stream.go)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7af4157ae89f47ff0db83b29f5d072959851be86)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、SQLite 3.55.0、NATS Server 2.15.3 文件流与 nats-py 2.13.0。运行 `python3 -B labs/python-carrier-create-unknown/verify_generation.py "$nats_server"`。真实发送但不接收 PubAck，原流补绑和重复查询通过；同名新流的序号、正文和发布标记一致仍保持未绑定。误复制业务代号时创建时间不同也拒绝；在查流和读消息之间重建、或缺原始代号均不产生绑定。nats-py 包装未暴露创建时间后，使用服务端原始管理 API 并重测。仅验证恢复绑定，不是已绑定消费保护；未验真实承运、灾备克隆或集群。
- 原 `verify_publication.py` 回归通过。Skill 格式、52 场景/509 标注样例、项目发现正反对照通过，无模型或客户端调用。已清理本轮临时实例、SQLite、文件流、独立驱动、校验过的发行包和展开件，JAR 基线不变，无容器/镜像，也不改共享依赖。一次性检出待推送后清理。

## 2026-12-16 21:00（北京时间，Mac）Quartz 在线节点接管未付款订单关单

- [单节点恢复](scenarios/order-unpaid-timeout.md#quartz-jdbc-close-recovery)需要原服务重启。这轮补[存活节点接管](scenarios/order-unpaid-timeout.md#quartz-peer-recovery)，验证在途记录清空后仍要查业务库存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fc40a694d64a84594dd6672e58e805b15436b3a6) · [配置、四组输出和核账 SQL](../labs/quartz-mysql-order-timeout/README.md#jdbc-cluster-takeover)。
- macOS 26.5 arm64、OpenJDK 21.0.5、Quartz 2.5.0、Connector/J 8.4.0、MySQL 8.0.46 InnoDB 回环 TLS、CPython 3.13.7、PyMySQL 1.1.2。运行 `sh labs/quartz-mysql-order-timeout/verify.sh --cluster`，确认两个 JVM 都已登记才强停执行者。提交前中断由同伴恢复原订单，可售 5/5 → 8/9。提交后中断重放不再归还。接管前本地更新为已付则保持 5/5。未请求恢复时，执行记录清零仍占库，独立补扫分别关 1 单、0 单。未测跨机分区、数据库停机、PowerJob、真实渠道或生产周期调度。
- 最终四组用例三轮一致，含一次默认下载。无参错过触发及 `--jdbc-crash` 单节点重启回归通过。根工程 Maven 3.9.11 `verify` 通过，14 项中 3 项跳过。
- 保留并发新增的快递回执同名流重建方案。Skill 格式、链接、52 场景与 514 个标注用例通过。按“关单在途记录清零仍占库存”找到接管与补扫对照，跨机切库无已验命中。另查快递流重建、分仓、购物车、撤券与结算。未安装或调用客户端 Skill。
- 所有本轮测试进程已退出，临时实例、测试证书、发行包、独立依赖和构建产物已清理。Docker 仅清点，检出待远端核实后清理。

## 2026-12-16 21:30（北京时间，Mac）同一付款的零分退件与跨行现金额度

- [单行零分验收](scenarios/partial-refund-budget.md#zero-cash-return)能记件数，却无法判断别行是否已占满原付款。这轮补[多行逐笔退款](scenarios/partial-refund-budget.md#h2-shared-payment)，先锁当前行，正额再锁原付款并重查未决与成功金额。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4438ca5cac0f94f7e09025d75d0d4e31f14d717b) · [命令、SQL 和实测输出](../labs/h2-refund-pending-line/README.md#shared-payment)。
- macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库。运行 `sh labs/h2-refund-pending-line/verify.sh --shared-payment`。实付 1000 分，已退 1 分，乙行 999 分未知时甲行仍可验收两件零分退件，最后 1 分被拒。观察到付款锁等待和 50200 超时，超时未留申请。乙行冻结回滚或明确失败提交后可退末件。关库重开后未决和成功均占额，不重复结算。
- 新命令三轮一致。旧五种模式、README 初始化与调用片段及两套独立核账查询通过。强停和提交断线仅验单行。根工程 Maven 3.9.11 `verify` 通过，14 项中 3 项跳过。未验多行合为一笔申请、真实仓储与支付、历史迁移或掉电。
- Skill 格式、链接、52 场景和 519 个标注用例通过。按“别行退款未知还能退尾差吗”和“未决号清空仍占额”找到示例与核账证据。合并申请、真实仓储验签保持未覆盖。另查发货、快递、购物车、撤券、关单与结算。未安装或调用客户端 Skill。
- 本轮测试进程已退出，临时数据库、JAR、独立依赖和构建产物已清理。Docker 仅清点，检出待远端核实后清理。

## 2026-12-16 22:00（北京时间）快递回执：已绑定后只从原流入箱

- 接续[同名流恢复绑定](scenarios/carrier-create-unknown.md#stream-generation)。消费端以不复用的物理流名和主题区分各代，原绑定入本地收件箱再确认。参照 [JetStream consumer](https://docs.nats.io/nats-concepts/jetstream/consumers)、[ACK 模型](https://docs.nats.io/using-nats/developer/develop_jetstream/model_deep_dive)与 [nats-py 投递元数据](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/aio/msg.py)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bd9d7f6509e5f7cde60fed21e6b8e1dd5938b79a)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、SQLite 3.55.0、NATS Server 2.15.3 文件流、nats-py 2.13.0。两次运行 `python3 -B labs/python-carrier-create-unknown/verify_intake_generation.py "$nats_server"`：新流序号 1 与原流编号、原文相同，仍 0 条收件、ACK 进度 0；原流提交前注入失败无收件，真实重投后写 1 条；提交后不 ACK 又重投时只读原收件，原流 ACK 进度变 1。未实测承运商、运单状态写回、同名灾备、权限和自动人工分流。
- 原 `verify_generation.py` 与 `verify_publication.py` 回归；Skill 格式、52 场景/520 标注用例、项目发现正反通过，无模型/用户客户端调用。临时流、SQLite、发行包及驱动已清理；JAR 基线一致，无容器或镜像，不动共享依赖。一次性检出在核对远端后移除。

## 2026-12-16 22:00（北京时间，Mac）发货对账改班后，旧零单不能冲掉两班欠报

- [改班与监控交接](scenarios/shipment-reconciliation-freshness.md#schedule-handover)接续此前只查 MySQL 的[排班切换](scenarios/shipment-reconciliation-freshness.md#schedule-cutover)。开班与截止都相同，仍需按排班版本比对独立清单。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e767e378f7f42acc6beda741ee0831517f0d4287)复用按仓发布事务和逐班规则，补充采集、组件入口与检索用例。起点 `57947d7a`，快进保留同期快递回执更新至 `bbd90670`。
- macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、Pushgateway 1.11.4、Prometheus 与 promtool 3.16.0。[运行命令和输出](../labs/prometheus-pushgateway-warehouse-batch/README.md#schedule-handover)最终版联调两次一致，含一次从头下载。清单先到或数据库先提交都只隐藏上海，查询等待时换清单返回 503，稳定后恢复。上海欠报从 2 降到 1 再清零，到期差异仍为 5，网关仍为 0。单窗口、合成审批时间与回执，未验证真实审批、双端回退、截止时可见性或通知送达。
- 原网关、静态班次、MySQL 两组断言及配置检查通过。JDK 21.0.5、Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式、链接、52 个场景、525 条标注用例通过。沿检索流程核对同刻改版、两侧先后到、读中换版、补交后仍欠报，双端一起回退保留为缺口。另查导入、快递、购物车、关单、退款与库存。未安装或调用客户端 Skill。
- 已核对进程组退出，清理临时实例、下载与解包、清单、证书、独立依赖和构建产物。Docker 仅清点，未创建或删除资源。

## 2026-12-16 23:00（北京时间）Redis/MySQL：缺资料的发货任务退避，不堵后单

- 已有消息裁剪恢复和租约接管，但最老单未到重试时间不应该卡住全批。补[任务退避](scenarios/shipment-task-lease-recovery.md#due-retry)：MySQL 提交尝试及下一次时间，Redis 仅唤醒，独立按到期补扫。对照 [Redis 7.4.12 stream 源码](https://github.com/redis/redis/blob/7.4.12/src/t_stream.c)、[XACK](https://redis.io/docs/latest/commands/xack/)和 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/11990df8489f7378d489e47d890917955c7f0306)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、Redis 7.4.12、MySQL 8.0.46/InnoDB 回环 TLS 和 PyMySQL 1.1.2。两次运行 `sh labs/redis-mysql-shipment-trim-recovery/verify.sh --retry-due`：101 回滚时无尝试记录、未 ACK；提交退避后重领及重复提醒均不加次数；旧 Worker 不能确认已转移交付。逻辑 0 秒 102 完成，60 秒 101 二试转人工，103 未有消息也由 120 秒补扫完成。最终两条本地发货结果，101 保留失败证据，PEL 空。未验实际定时、地址或承运 API、跨库和生产负载。
- 原裁剪补扫回归通过。脚本、差异、Skill 格式、52 场景/526 用例、项目发现正反通过，无客户端/模型调用。发行包、源码编译件、独立驱动、两类实例和数据已清理；JAR 基线一致，无 Docker、不动镜像或共享依赖。独立检出待远端核对后清理。

## 2026-12-16 23:00（北京时间，Mac）镜像与批次报告共用配置，部署前核实交付用途

- [目标仓库镜像架构](scenarios/registry-image-platform.md#artifact-review)原默认检查能把合成批次报告的摘要交给部署步骤。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2e596fe0e4a682698f1b3d9670095aec0e0ef9be)在读取根、子描述符和选中 manifest 时核对显式制品类型与关联声明，未决时暂停。起点 `2469db2b`，快进保留同期发货退避更新至 `afc2abd2`。
- macOS 26.5 arm64、CPython 3.13.7、Go 1.24.2、Distribution 3.0.0。[回环实测与命令](../labs/oci-registry-platform-gate/README.md#artifact-review)覆盖 13 个引用。修复前默认检查 10 次返回摘要、1 次报缺平台、2 次报多匹配。修复后两种模式共 26 次均暂停且标准输出为空。另验只在 ARM 叶子正文标注时要用全树检查，以及改回标签后旧报告摘要仍被拦截。只验元数据，未测无标记内容分类、验签、云仓库或真实容器启动。
- 从头下载和复用归档两次构建结果一致。[原回归](../labs/oci-registry-platform-gate/README.md#tree-audit)含嵌套、多路径、超限、404 恢复与停机。JDK 21.0.5、Maven 3.9.11 根项目 11 项通过、3 项跳过。Skill 格式、链接、52 场景和 532 条标注用例通过。演练 5 个新问法并保留无标记识别缺口，另查发货退避、对账、快递、退款、导入和关单。未安装或调用客户端 Skill。
- 七个回环 Registry 已退出，临时仓库、合成制品、源码归档、独立 Go 与 Maven 依赖及构建产物已清理。Docker 仅清点，未增删资源。

## 2026-12-16 23:30（北京时间，Mac）配额文件与 etcd 同时恢复后阻止多拣与重复登记

- [仓区配额](scenarios/warehouse-quota-reload.md#snapshot-recovery)原方案只覆盖配置文件回退。两边一同恢复，旧额度仍能通过核对，快照后的拣货尝试号也会消失。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7fca5b522dbb577bca5da90594c1290684d556e9)在备份之外保留 SQLite 批准记录与拟登记计划，etcd 同时核对修改修订、值及原号是否存在。
- macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、PyYAML 6.0.3、etcd 3.6.8。[运行和输出](../labs/pyyaml-warehouse-quota/README.md#snapshot-recovery)最终版三次一致。一次快照分三次还原，验证修订复用、旧 12/30 被拦、纠正后新批 9/21、原号缺回执仍暂停、发送前退出和提交后未读响应。三份同退会重复登记，未测实际派单、独立介质和多机切换。
- 官方归档整组 38 项断言输出、11 项单元测试及共享启动器回归通过。JDK 21.0.5、Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式、链接、52 场景和 537 条标注用例通过。双回档由缺口改为有条件命中，核对 5 个问法及发货、退款、关单等旧场景。旧备份证明后来审批和真实设备核对仍缺证据。未安装或调用客户端 Skill。
- 测试进程已退出，临时 etcd、快照、SQLite、两仓目录、下载与独立依赖及构建产物已清理。Docker 仅清点。

## 2026-12-17 00:00（北京时间）MySQL：限品券和整单满减分到原订单行

- [限品券报价](scenarios/coupon-scoped-threshold.md#discount-line-snapshot)已有整单应付，补充允许叠加且约定先券后整单分配的情况下，如何冻结退款需要的原行实付。参照 [窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html)、[整数除法](https://dev.mysql.com/doc/refman/8.0/en/arithmetic-functions.html)和 [MySQL 8.0.46 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_sum.cc)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e325a109ef282776ebfa0bfe486c9e66423160bd)。
- OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46/InnoDB 和 PyMySQL 1.1.2 回环 TLS。两次执行 `sh labs/mysql-order-discount-allocation/verify.sh`：按余数、原行 ID 分尾差；原 200 分分掉券 1、促销 2，三行 50/50/97 共 197 分。限品券不分给不适用行；原报价资料更正后已定稿仍 50/50/97；写后提交前故障注入回滚 0 行。全免、无券只有整单优惠、无券基数却有券额的拒绝均验。只实测分摊和同库快照，不含真实规则、发券、创建订单的其他部分或退款渠道。
- 原 `mysql-coupon-scope/verify.sh --promotion` 报价回归通过；脚本语法、差异、Skill 格式、52 场景/538 标注用例和项目发现正反通过，无模型/用户客户端调用。隔离实例、数据、发行包、驱动均清理，JAR 基线一致，无容器、镜像和共享缓存变化。远端确认后回收一次性检出。

## 2026-12-17 00:00（北京时间，Mac）同日补交后按发布号复核注册留存早报

- [注册队列留存](scenarios/signup-cohort-retention.md#published-retention)原查询按日限制收件，同版、同日重算会改变早报。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d50ebb9cc491c546abe0b71f032a197d10955e91)在 DuckDB 一个事务内保存参数、矩阵和可见文件回执。当前收件进度仍可直接查询，核对已发布报表需要提前保存发布号和结果。
- macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。[命令与证据](../labs/duckdb-cohort-retention/README.md#published-retention)覆盖同日网页补交前后 D30 为 1/3 和 2/4，早报仍保留 5 张回执，晚报为 6 张。实测写入中补交、提交前后进程退出、原号重试、空报表、改参拒绝及同进程两连接抢号。未验多进程同时写、恢复旧库或 BI 送达，不能还原未保存的时点。
- 两次完整入口通过。最终版按两版、六个业务日、五个窗口核对 60 份报表、180 个单元、60 个汇总及各自清单，两段教程均实跑。JDK 21.0.5、Maven 3.9.11 根项目 11 项通过，3 项跳过。同步远端优惠分摊提交后核对 Skill 格式和链接、52 场景与 544 条标注用例。检索演练含五问命中、一问无匹配及 15 条旧线索。未安装或调用客户端 Skill。
- 本轮测试进程均已退出，临时文件库、Parquet、隔离依赖及构建产物已清理。Docker 仅清点。

## 2026-12-17 00:30（北京时间，Mac）进程退出后按发布版本补记箱子奖品审计

- [箱子发布](scenarios/box-gift-transaction-boundary.md#recover-audit)原例解决了监听器如何独立提交，未覆盖回调尚未写审计时进程退出。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b88183356ab133de1798adbe95c6ababbef69cb8)随发布保存原奖品待办，补扫在同库事务内写审计并标记。另接通 Mac 验证入口。
- macOS 26.5 arm64、JDK 21.0.5、Spring 5.3.31、MySQL 8.0.46 InnoDB 回环 TLS、Connector/J 8.4.0、CPython 3.13.7、PyMySQL 1.1.2。[命令和逐版核账](../labs/spring-mysql-box-gift-transaction/README.md#recover-audit)最终版完整下载一次、预取两次。每次四个 JVM 验证提交回调中断、v3 跳锁先完成、v2 插入回滚再补、提交后退出重扫和同键异内容隔离。仅按当前箱号联查会取错奖品。未测严格顺序、连续调度、多机、外部投递或生产。
- 原两类代理、HikariCP 6.3.3 连接池和提交监听器回归通过。Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式与链接、52 场景和 550 条标注用例通过。五问定位补扫，单凭当前奖品还原历史仍无匹配，另抽查 17 条原线索。未安装或调用客户端 Skill。
- 本轮 MySQL 和 Java 进程均已退出。临时数据、测试证书、编译目录、发行包、独立依赖与构建产物已清理。Docker 仅清点。

## 2026-12-17 01:00（北京时间）· MySQL 批量迁移 SKU 与整版最低价

- 选题：已有单 SKU 改价与缓存版本方案，但未验证同一批次互换 SPU 归属和价格。补齐商城报价场景、MySQL 组件入口、待办与问题检索；整批回滚优先于发布中间态。
- 实测：OpenAI 托管 Linux x86_64、隔离 MySQL 8.0.46/InnoDB 和 PyMySQL 1.1.2。`sh labs/mysql-sku-price-publication/verify-batch.sh` 两次通过：逐件提交出现 20.00/7.00；第二行版本过期则旧归属与第 1 版 5.00/7.00 保持不变；提交后第 2 版为 8.00/9.00，旧只读快照不变，旧版本重放拒绝。未验真实 API、缓存、多个写者、大批量及结算。
- Skill：52 场景和 551 条问题通过，格式通过；云端 Codex 发现有/无对照通过，无模型调用或用户客户端安装测试。
- 清理：测试进程和临时实例已退出；本轮下载的发行件、驱动目录和发现对照已移除，JAR 基线不变；无 Docker 镜像或容器，不清共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c9d4c8aa8b4e432de1c6c8e4452ffd86b859b0da)。

## 2026-12-17 01:30（北京时间，Mac）中文商品搜索切换分词，回退规则保留最新目录

- [商品标题搜索](scenarios/product-title-search.md#analyzer-cutover)原有 SmartCN 内存示例缺少场景入口和换版验收。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/41484652e562ea7abe47f77ce3d18b18fb360cd3)复现同名新老商品混写后各漏一组，增加磁盘重建、按 SKU 和短语核对、读者与查询分析器一起切换。
- macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。[命令与实测](../labs/lucene-smartcn-catalog-title/README.md#analyzer-cutover)最终版从头下载一次、预取两次。14 件中「苹果手机」命中 12 件，改名后「三星手机」只命中 000123-3。核对无提交、同数重复 SKU、标错规则、源变化后暂停新读、旧请求完成、重开与回退。旧目录会带回已删的 000123-2，回退到最新数据上的旧规则则不会。只在单 JVM 用已知目录重开，未验自动选版、多机同步或生产召回。
- 原内存示例和教程片段通过，错误摘要被拒。CPython 3.13.7 与 SQLite 3.50.4 独立复跑子串、改名和修复，未与 Lucene 联调。Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式和链接、52 个场景与 558 条标注用例通过。六问定位新方案，一问保留集群缺口，另查 19 条原线索。未安装或调用客户端 Skill。
- 本轮测试进程均已退出，索引、临时库、编译目录、独立依赖及构建产物已清理。Docker 仅清点。

## 2026-12-17 02:00（北京时间）· SQLite FTS5 固定搜索导出

- 选题：既有商品搜索说明了索引一致性，但查询跨页时可能遇到导入。补齐小份运营导出固定 ID 和标题、拒绝超限、占用读事务的对照；更新场景、搜索组件入口、待办及 Skill 问例。
- 实测：OpenAI 托管 Linux x86_64、Python 3.12.16、真实 SQLite 3.55.0/FTS5/WAL。`python3 -B labs/sqlite-fts5-product-index/verify_export.py` 两次通过，原 `verify.py` 通过。实时续查拼出 101/103/104，固定导出保留 101/102/103 与原标题；新请求 100/101/103/104，102 转为 lamp；上限 2 不发部分结果。旧读事务阻碍检查点，释放后 WAL 实测 0 字节。未验证 HTTP/文件传输、真实后台、性能或续传。
- Skill：52 场景与 559 个问例，格式和云端本地发现有/无对照通过；无模型调用或用户客户端安装试验。
- 清理：临时 DB/WAL、测试目录和发现入口全部已清；未安装依赖，无镜像及 JAR 变化，未触碰共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/590b1373a944d23ecd63873c9a7c106bed040e64)。

## 2026-12-17 02:00（北京时间，Mac）发货 Excel 只导出前十张主单，翻页改价后金额不一致

- [发货单分页](scenarios/shipment-header-pagination.md#xlsx-parent-pages)的原例只取一页主单，三张单测不出截断。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6825ce4c2198a1ba9c64ce925026ce39b5bad9a2)补主单和明细两层续查、Mac 运行入口，并从 MySQL、POI 组件页和 Skill 引到读回证据。
- [命令与实测](../labs/mysql-poi-shipment-detail-export/README.md#parent-pages)在 macOS 26.5 arm64、OpenJDK 21.0.5、MySQL 8.0.46 InnoDB 回环 TLS、Connector/J 8.4.0、POI 6.0.0、CPython 3.13.7、PyMySQL 1.1.2 上跑了四次。只取首批得 10 张、55 分。另一连接在两页间提交改价换单，读回 20 张、1,042 条明细和 1 张空单。READ COMMITTED 拼成 12,325 分，同一可重复读快照为 11,443 分。第二页注入异常未发布，整份重跑为 12,425 分，旧文件不变。未验跨机续跑、真实权限、对象存储或超大表拆分。
- 原三张单的 25,003 条明细与 125,023 分不变。另跑主单分页、拆查快照脚本和 JDK 17.0.16 的 POI 刷盘测试，根项目 Maven 3.9.11 通过 11 项、跳过 3 项。合入并发更新后复跑发货导出，并独立复核 SQLite 商品搜索导出。Skill 格式与链接、52 场景及 565 个标注用例通过。五问定位，一问保留跨机缺口，另抽查 22 条线索。未安装或调用客户端 Skill。
- 本轮测试进程已退出，临时库、工作簿、POI 暂存、独立依赖、JAR 和构建目录已清理。Docker 仅清点。

## 2026-12-17 03:00（北京时间）· ClickHouse 日末报价同号冲突

- 选题：日末估值的旧查询按时间和序号取最大，同一标识的不同价格却无法仲裁；完善日末诊断、串行发布门禁、场景与组件入口。
- 实测：OpenAI 托管 Linux x86_64，ClickHouse 22.8.5.29 真实单节点。`sh labs/clickhouse-card-closing-price/verify.sh` 与 `--snapshot` 通过，快照复验两次。相同重投仍为 11.5000；19.2500 同号晚到后候选报冲突、金额为空、没有写入第 3 版；权威序号 3 修正为 10.2500 后发布 30 行，原版与之后新报价覆盖日不变。未覆盖真实采集、多源裁决、并发发布或 BI。
- Skill：52 场景和 566 条问例、格式及云端本地发现有无对照通过，未运行模型或用户侧客户端。
- 清理：本轮测试单节点已退出，临时实例、固定校验发行包、二进制和发现入口已清；无镜像、无 JAR 改变，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/82c593986ca712f6c5b4f532c08bd3a1f9fbf661)。

## 2026-12-17 04:00（北京时间）· 已结转佣金，晚退款不追缴结案

- 选题：此前能登记晚退款待核对，却没有结案边界；补齐同库不可变决议、待办读法、场景与 MySQL 入口，并保留实际追缴待办。
- 实测：托管 Linux x86_64，MySQL 8.0.46/InnoDB、PyMySQL 1.1.2，`sh labs/mysql-commission-settlement/verify.sh --review-close` 及 `--refund-release` 通过。实际主键等待决定唯一决议；回滚保留两条待办，结案后只剩 R2，回调重送不重开 R，同证据重放、不同证据不覆盖；可提现 199 分与流水保持不变。未验真实财务权限、审批、追缴、渠道或提款。
- Skill：52 个场景、567 条问例和格式通过，云端本地发现有无对照通过，不含模型调用。
- 清理：隔离实例、发行件、驱动、临时目录和发现入口已清；无 Docker 镜像，无新 JAR，未清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ebb444f9ee342dd242c65011bfe12ea30c9af50)。

## 2026-12-17 04:30（北京时间，Mac）西仓数量过期后，东仓更新不能误报成功

- [商品页多仓展示](scenarios/stock-display-out-of-order.md#warehouse-repair)旧版只检查事件所属仓，西仓字段过期时仍接受东仓更新。另一次合计损坏时缓存写成 14，主库为 5，旧读入口已能拒绝。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5042cde8cf0ebf59415c7f77739652bd235ffa4d)统一两仓校验，并让读者重新核查后再回源。已补 MySQL、Redis 组件入口与场景索引。
- [命令和读回结果](../labs/mysql-redis-stock-view/README.md#warehouse-repair)在 macOS 26.5 arm64、CPython 3.13.7、MySQL 8.0.46 InnoDB 回环 TLS、Redis 7.4.12、PyMySQL 1.1.2、redis-py 5.2.1 上验证。最终版全新构建一次、预取三次。字段真实到期后拒绝更新且到期点不变。两个读者共用标识，西仓归零后拒绝 7，重读为 4。连续两次落后返回不可确认，后续请求读到 6。缺仓与全零分开核对。限固定两仓，手工投递已提交的 Outbox 行，未验 Broker、集群或生产页面。
- 教程片段、热键乱序、冷键回填、跨仓调拨、单仓和旧 RDB 恢复通过。OpenJDK 21.0.5 与 Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式与链接、52 场景及 574 条标注用例通过。六问定位，一问保留动态仓缺口，另查 22 条原线索。未安装或调用客户端 Skill。
- 本轮进程已退出，临时库、TLS、RDB、独立依赖、JAR 和编译目录已清理。Docker 仅清点。

## 2026-12-17 05:00（北京时间）· Redis 登录滑动续期与退出

- 选题：会话场景已有固定 TTL 与恢复测试，但缺乏和退出兼容的滑动续期、最长登录上限。增加 Redis 脚本、组件和场景入口，保留故障与在途请求边界。
- 实测：托管 Linux x86_64、Redis 7.4.12、redis-py 5.2.1，`sh labs/redis-session-outage/verify.sh --touch --redis-server <本轮编译的发行件>` 及直接断言多次通过；原 HTTP 故障/恢复例程另行回归。两个连接验证退出/续期两种顺序、空闲真实过期、绝对截止、撤销一台设备不影响另一台，不能重建已删会话。新脚本没有接入 HTTP，未验故障转移或生产。
- Skill：52 场景、575 条问例、格式及云端本地发现两种对照通过，未运行模型或用户客户端。
- 清理：测试进程、会话数据、发行包、编译输出、驱动和临时入口已清；无 Docker/JAR 变化，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/82dd1b51863fe2af1b915274ae3e96d0fa4770e8)。

## 2026-12-17 06:00（北京时间）· 首日实收与按原付款归属的净 LTV0

- 选题：既有 LTV 验证注册分母和支付截止，但没有实际退款归属。保留原实收列，并增加 D0 按原付款归属、带退款截止、双源封账的净额例程；补场景与 MySQL 入口。
- 实测：OpenAI 托管 Linux x86_64、真实 MySQL 8.0.46/InnoDB、PyMySQL 1.1.2。`sh labs/mysql-cohort-payment-ltv/verify.sh --net` 与 `--dashboard` 通过。三人首日实收 200 分，次日三笔退款 35 分归回 D0，净 165 分、人均 55 分；同号跨源、次日零点、接收截止、单源待统计与超退核查均核对。未验实际渠道、账务、BI 或多日净额。
- Skill：52 场景、576 问例、格式和云端本地发现有无对照通过，无模型调用或用户客户端测试。
- 清理：隔离 MySQL、发行件、驱动、临时目录与发现入口已清；无镜像、无 JAR 变化，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f07c366d8c014174e4eb48b8a9c06acddd82951d)。

## 2026-12-17 06:30（北京时间）· 订单服务从发现名单消失

- 两台订单服务只剩一台有指标，仍可能查不到任何抓取失败。[选型与接入](scenarios/order-service-monitoring.md#orders-coverage)按独立预期名单核对抓取，区分接口就绪与通知分组。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eb5fff12d8a5052d09f736cbcbe59eeff8a3a555)。
- macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。[真实抓取与关键输出](../labs/prometheus-rules/README.md#orders-coverage)覆盖移除 A、B 持续可抓、A 等待后触发、以 503 重新加入时告警起点不变、双成功后解除。模拟两个 HTTP 指标端，未接订单应用、动态集群或通知端。
- 五组规则样本通过。错误比较、提前报警、混入其他任务三份副本均被测试拦截。OpenJDK 21.0.5、Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式、链接和目录通过，53 个场景、583 条标注问法。六问找到证据，弹性名单保留缺口，另查 13 条原有线索。未安装或调用客户端 Skill。
- 测试进程已退出，发现文件、临时库、发行包、反例、独立依赖、JAR 和编译目录已清理。Docker 仅清点。

## 2026-12-17 07:00（北京时间）· 同库撤回归档后继续拒收旧批次

- 选题：撤回阻止迟交已验，原记录移到历史区后两个写入口仍需拒收，并保留原撤回回执。补齐同库移动、迁移顺序、场景和组件入口。
- 实测：OpenAI 托管 Linux x86_64，SQLite 3.55.0、Werkzeug 3.1.9、openpyxl 3.1.5。`python3 -B labs/openpyxl-shipment-text-ids/verify_archive_cancel.py` 复跑通过，原 `verify_cancel.py` 九例通过。归档失败回滚，正常移动只留历史一条；同号重复归档与撤回稳定，真实两路 XLSX 迟交和两种 SQL 写入均被拒，正式回执/发货行=0。不含跨库、删除历史、真实供应商或空间回收。
- Skill：53 场景、584 问例、格式与云端发现两组对照通过；无模型调用或用户客户端验证。
- 清理：HTTP 进程内服务与临时 SQLite/工作簿结束并清除，私有依赖和发现目录已清；无镜像/JAR 变化，不清共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/86f577ba4581598b018a70d3e67784ca392ea1db)。

## 2026-12-17 07:00（北京时间）· 装箱增量在补缺前报了两份件数

- 原版在第 3 条已有 3、30 两份数量时补齐第 2 条，仍按先到的 3 件累计到 12。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0b9ad20eca61276db49bf2fd319eafd872560058)在[发货事件场景](scenarios/shipment-outbox-event.md#delta-review)补上暂停、查询、核定与重试，并复用 macOS 启动器。
- macOS 26.5 arm64，Python 3.13.7、PyMySQL 1.1.2、nats-py 2.13.0，MySQL 8.0.46 与 JetStream 2.15.3 [真实联调](../labs/nats-mysql-shipment-outbox/README.md#delta-review)。丢 ACK 后重投只留一条冲突。补缺停在 9，旧候选被拒，事务失败回滚，核定 30 后累计 45。两次并发审核各有一个选择生效，最终 60 或 123，迟到异量另列。未验真实仓单、审批、冲正或集群。
- 回归原 Outbox、晚提交、状态快照和正常增量均通过。OpenJDK 21.0.5 与 Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式和链接通过，53 场景、590 条标注问法。五问找到依据，自动查底单并冲正运费保留缺口，另查 17 条原有线索。未安装或调用客户端 Skill。
- 保留远端发货表归档更新，合入后复跑联调和索引。测试进程均退出，临时库、证书、消息存储、发行包、独立依赖、JAR 和编译目录已清理。Docker 仅清点。

## 2026-12-17 07:30（北京时间）· 卸货月台争抢与改约

- 原有区间实验只覆盖顺序写入。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a0f007f93c09f91c0866f3f778e7a529bdbfc542)新增[月台预约场景](scenarios/dock-slot-booking.md#booking-changes)，比较固定整点唯一索引和任意时段的排他约束，给出改约、取消和重试入口。
- macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、psycopg 3.3.2、btree_gist 1.7，运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`。[实测与反例](../labs/postgres-dock-slot-exclusion/README.md#dock-evidence)覆盖整点限制、七组真实等待、改约失败保位、提交与回滚、迟到取消、同号重放。重跑教程代码和查询，五条历史中三条有效。未验共享容量、门禁、跨库派车或集群。
- 另用同版独立实例复跑最后一座月台的 Serializable 示例，未接预约服务。三种改错对照均被发现。OpenJDK 21.0.5 和 Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式和链接通过，54 场景、598 条标注问法。七问匹配，多车容量排队留缺口，另查 12 条旧线索。未安装或调用客户端 Skill。
- PostgreSQL 与测试进程已退出。本轮临时库、解包、反例、独立依赖、JAR 和编译目录已清理。Docker 仅清点。

## 2026-12-17 08:00（北京时间）· 下游收件后才归档发货 Outbox

- 选题：发送确认不等于业务交付。增加保留上限丢失已确认事件的复现、按原文补发与同库凭证门槛；补场景、消息组件入口和待办边界。
- 实测：OpenAI 托管 Linux x86_64，真实 MySQL 8.0.46、JetStream 2.15.3、PyMySQL 1.1.2、nats-py 2.13.0。`sh labs/nats-mysql-shipment-outbox/verify.sh --retire` 两次通过，基础回归通过。容量 1 淘汰有 PubAck 的 A；无凭证保留 A，B 入账 5 件；补发 A 两次只记 6 件。错量凭证挡归档，故障回滚，随后只留两条历史、两条 Inbox。未覆盖跨库、多必达下游、自动修复、集群或生产。
- Skill：54 场景、599 问例，格式及云电脑本地发现有/无对照通过；无模型调用或用户客户端测试。
- 清理：隔离 MySQL/NATS 进程、数据、锁定发行件、临时依赖和发现目录均清理；无 Docker/JAR 变化，不清共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d640bd800c07d07db76157948fe424be94843859)。

## 2026-12-17 08:30（北京时间，Mac）· 补录注册日后复核旧版首付日报

- 原流程要求注册快照固定，覆盖快照后旧批当日注册付费人数从 0 变为 2。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1e121bc156b817f68fe61b7b1a20ac5908b6981b)让[首付日报](scenarios/first-payment-cohort.md#signup-history)按同一批号选取付款、撤销和注册日更正，补充组件反查、选型及检索问法。
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。两次运行 `sh labs/duckdb-first-payment-scopes/verify.sh`，并单独复跑两段教程。[文件库证据](../labs/duckdb-first-payment-scopes/README.md#signup-history)中前三版重开后注册日付费人数为 0、2、1，全站首付均为 2。另验同批冲突回滚、独立读快照、重送缺行拒绝和第四批混合提交。单写入者、合成数据，未验账号合并、生产 BI 或 MySQL 联调。
- 原首付口径与撤销回放通过，四种改错对照均触发断言。OpenJDK 21.0.5、Maven 3.9.11 根项目通过 11 项、跳过 3 项。Skill 格式、链接及 54 场景、604 条标注问法通过。检索演练四问命中，账号合并后拆分留缺口，另抽查 16 条旧线索。未安装或调用客户端 Skill。
- 测试进程已退出，临时库、反例副本、独立测试依赖、构建目录与 JAR 已清理。Docker 仅清点。

## 2026-12-17 09:00（北京时间）· 商品类目校准与留出门禁

- 选题：已有类目建议和 MySQL 确认，但缺少用独立样本核对阈值和复核量的步骤；补齐按商品族隔离、独立留出判断与关联入口。
- 实测：OpenAI 托管 Linux x86_64，Python 3.12.16、scikit-learn 1.8.0，`python3 -B labs/sklearn-catalog-category-review/verify_eval.py` 复跑通过，原 3 项单测通过。同族/同名泄漏拒绝；校准默认 3 正确/1 错推/1 复核，校准后 2/0/3，独立留出 1/1/2，拒绝放行。配件与套装相似度很高不代表同类。未验真实准召、生产阈值、客户端或数据库联调。
- Skill：54 场景、605 问例、格式及云电脑发现有/无对照通过；无模型调用。
- 清理：仅复用云端预装 Python 依赖，发现目录已清；无镜像、JAR、常驻进程或依赖缓存改动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c16c311afefde60d8ab21edc977e5203e682b9c1)。

## 2026-12-17 09:30（北京时间，Mac）· 平台匹配后核对镜像缺层与恢复

- 目标仓库第二层已报 404，原有两种元数据检查仍返回相同的 manifest。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7d73567be75a6bd3081361491e354a1cd3186d03)为[镜像交接](scenarios/registry-image-platform.md#selected-layers)增加可选的 `--check-layers`，并补充 Docker 分册反查和 Skill 检索问法。
- macOS 26.5 arm64、Python 3.13.7、Go 1.24.2、Distribution 3.0.0。运行 `sh labs/oci-registry-platform-gate/verify.sh`，另传固定归档复跑。[回环仓库实测](../labs/oci-registry-platform-gate/README.md#selected-layers)中，扁平与嵌套路径均定位到第二层缺失，退出 1 且无标准输出。重新压缩后新标签通过，旧摘要仍失败。补回原字节后两份旧报告均恢复。另验六种层不一致、两种超限和教程命令。仅查选中平台的合成小层，未验云仓库、签名、容器拉取或启动。
- 原有平台、嵌套路径和制品声明回归通过。OpenJDK 21.0.5、Maven 3.9.11 根项目通过 11 项，跳过 3 项。Skill 格式、链接和 54 场景、611 条标注问法通过。检索演练五问命中，云端大层与 ACK 启动留缺口，另抽查 20 条原有线索。未安装或调用客户端 Skill。
- 本轮 Registry 和测试进程已退出，临时仓库、合成层、源码、独立构建缓存、测试依赖与 JAR 已清理。Docker 仅清点。

## 2026-12-17 10:00（北京时间）· 可售仓集合换版与库存缓存隔离

- 选题：固定两仓已核对字段过期和修复，但仓增加、撤下时还需清单与库存整版切换。补齐 MySQL 版本化发布与 Redis 按版缓存、组件入口和场景检索。
- 实测：OpenAI 托管 Linux x86_64，真实 MySQL 8.0.46、Redis 7.4.12、PyMySQL 1.1.2、redis-py 5.2.1。`sh labs/mysql-redis-stock-view/verify.sh --warehouse-roster` 两次通过，原 `--warehouse-repair` 回归。东/西仓 10 切成西/北仓 5，延迟补缓存不改新版；故障回滚、旧版提交拒绝、缺北仓不缓存、完整零库存返回 0。未验真实页面、多个范围、版本归档或性能。
- Skill：54 场景、612 条问例、格式和云端本地发现有/无对照通过，无模型或用户客户端测试。
- 清理：测试实例、发行包、编译件、临时驱动和发现目录已清；未拉镜像、未生成 JAR，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/811f8c9c21beb80bb319b369fbe4f053032ba5e5)。

## 2026-12-17 10:00（北京时间，Mac）· 一张售后单合并多行正额退款

- 原逐行调用在可用 999 分时留下甲行 600 分未决，乙行 400 分被拒。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c2bce96131b303b53bd843aafd3435a7c636c8b0)补齐[同一付款整单冻结和结算](scenarios/partial-refund-budget.md#h2-batch)，保留独立逐行入口，更新组件反查与原缺口问法。
- macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库，三次运行 `sh labs/h2-refund-pending-line/verify.sh --batch`。[业务实测与核账](../labs/h2-refund-pending-line/README.md#batch-refund)中，差一分两行都不冻结。第二行约束失败整批回滚，同号换序并发仅新建一次，单行与整单竞争时按付款锁后的余额决定。重开后 600 加 400 分只入账一次。只验证本地事务，使用合成终态，未接支付渠道或跨库补偿。
- 原六种模式、教程调用与独立核账 SQL 通过，强停与提交断线仅覆盖原单行。Maven 3.9.11 根工程通过 11 项、跳过 3 项。已快进保留 `6afe6233` 的可售仓更新。Skill 格式、链接和 54 场景、617 条标注问法通过。五问命中，渠道部分成功后的自动补偿留缺口，另核对 20 条已有线索。未安装或调用客户端 Skill。
- 测试进程已退出，本轮 H2 文件库、临时依赖、JAR 与编译目录已清理。Docker 仅清点，出现一份非本轮下载的镜像，未改动。

## 2026-12-17 11:00（北京时间）· Prometheus 订单实例动态名单
- **选题**：固定规则不能解释伸缩与发现错开。补充[独立预期名单及失联告警](scenarios/order-service-monitoring.md#dynamic-roster)，更新场景、组件、待办与 Skill 检索。
- **实测**：11:02:28 起在 OpenAI 托管 Debian 13 x86_64，官方发行包 SHA256 核对，Prometheus/promtool 3.16.0、Python 3.12.16。三份 promtool 回归与真实动态/固定回环抓取都通过：扩容只报缺失 C，撤 A 后不误报，C 抓取 503 延续同一告警，200 恢复；名单 503 独立 pending，空名单 200 不误报。名单故障持续 firing 和名单目标消失用固定时钟样本验证。[命令与输出](../labs/prometheus-rules/README.md#dynamic-roster)。未接真实控制面、名单新鲜度、多集群或通知。
- **Skill 与清理**：54 个场景、618 个检索用例；格式与临时项目发现正反检查通过，未调用实际客户端模型。Docker 不可用，无新增镜像和 JAR；停止回环进程，清除本轮下载、解包、测试数据及临时发现，未动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/90f998ea87980f92067d1206207e8bb70c96d66f) 与本记录非强制更新 main 后核对。

## 2026-12-17 12:00（北京时间）· 多日累计净 LTV
- **选题与方案**：现有净额示例只到 D0，[扩到固定注册队列的多日累计](scenarios/signup-payment-ltv.md#cumulative-net)。按原付款日扣跨日退款，支付从 D0 到目标日连续封账，退款按同一截止双源封账。
- **实测**：12:04:29 起在 OpenAI 托管 Debian 13 x86_64；MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。D1 支付缺源则 D1/D2 都待统计；补齐后实收 100/300/800 分，退款后净额 60/210/710 分，人均 30/105/355 分。超退只阻断相关日期的累计净额；退款截止等点、未结束日、原首日与实收累计回归通过。[命令与业务核对](../labs/mysql-cohort-payment-ltv/README.md#cumulative-net)。不含真实 BI、生产封账或历史支付快照。
- **Skill 与清理**：格式、54 个场景及 619 个检索用例通过，临时发现正反检查通过，未运行客户端调用。实际 MySQL 临时实例和本轮下载、解包、驱动、发现已清理；未生成 JAR，无 Docker 或镜像，未动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/407528be312f1ba1bdd49b6e6aeb25cb23870064) 与本记录非强制更新 main 后核对。

## 2026-12-17 12:00（北京时间，Mac）· 商品搜索切换中断后的重启选版

- 过去只验证了用已知计划重开目录，进程退出后无法据此区分候选与已发布索引。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7bf67e23d3258eba6c23e670ae6f4aa70944d384)补齐[按已发布记录重启](scenarios/product-title-search.md#restart-selection)，从场景和 Lucene 组件入口都可找到。
- macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。运行 `sh labs/lucene-smartcn-catalog-title/verify.sh --restart`，见[九进程实测和业务断言](../labs/lucene-smartcn-catalog-title/README.md#restart-selection)。替换前后强停分别重开第 2、3 版，重复请求不切换，旧请求和同号异目录被拒。指针缺失、截断、目录丢失或分词错误均拒绝提供结果。重建后「三星手机」只命中改名的 000123-3，已删 000123-2 未重现。限单机、串行和合成小目录，未测掉电、多节点、全量回档或并发发布。
- 原内存、切换例程和两段教程代码通过。Maven 3.9.11 根工程通过 11 项、跳过 3 项。快进保留 `0996dc96` 的累计净 LTV 更新，复跑重启实验和 Skill 检查。文件格式、链接及 54 场景、625 条标注用例通过。五问定位本方案，掉电持久性保留缺口，另查 25 条已有线索。未安装或调用客户端 Skill。
- 测试进程组已退出，本轮索引目录、测试数据、临时依赖、JAR、编译产物和整合备份已清理。Docker 仅清点，未修改已有资源。

## 2026-12-17 13:00（北京时间）· 补发积分审批换版
- **选题**：已有逐条资格和防重，未解释旧工单遇到新审批。补充[未发按版本拦截、已发按原流水核对](scenarios/loyalty-grant-reconciliation.md#approved-revision)，同批会员业务键不拼版本。
- **实测**：13:00 起在 OpenAI 托管 Debian 13 x86_64；MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。两次新例、一次既有回归通过。使用真实连接 ID 核对两种顺序都发生批次主键等待：换版先提交，旧 500 不发，新 450 注入故障回滚后原号一笔；记账先提交，旧 200 保留，后续 700 不加不改。[命令及范围](../labs/mysql-loyalty-grant-batch/README.md#approved-revision)，未测生产审批、跨库钱包、冲正或吞吐。
- **Skill 和清理**：格式、54 个场景与 626 个用例、临时项目发现正反通过；未调用模型。清掉三个临时实例、本轮下载、解包、驱动及发现目录；无新增 JAR、无 Docker 镜像，未动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0f831d9af0770c1fa6c6d72868c8adc1446bb207) 与本记录非强制更新 main 后核对。

## 2026-12-17 14:00（北京时间）· 发货小批 XLSX 原样重下
- **选题**：原导出例重跑会读新版本。补充[持久冻结行、同库发布一次和原字节重下](scenarios/shipment-header-pagination.md#frozen-xlsx-retry)，独立于分页读取和权限方案。
- **实测**：14:03:29 起在 OpenAI 托管 Debian 13 x86_64；MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2、openpyxl 3.1.5。两张旧单（含空单）350 分，改价加单后新任务三张 1,250 分，旧任务由新进程原字节下载。按真实连接 ID 看双 Worker 争同一主键，后者不覆盖；写入后失败不发布；5,001 行不留部分任务；换过滤条件拒绝。旧拆查读快照回归通过。[运行与边界](../labs/mysql-shipment-header-page/README.md#frozen-xlsx-retry)。未测真实 HTTP、权限、对象存储、大任务或存档期限。
- **Skill 和清理**：格式、54 个场景与 627 个用例、临时项目发现正反通过；无模型调用。已清隔离 MySQL、临时包、解包、驱动、检查文件；无镜像及新 JAR、不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/49d8fc5a0a74069943a4b15f163ff017ffa9442d) 与本记录非强制更新 main 后核对。

## 2026-12-17 14:00（北京时间，Mac）· 到期订单整页等锁后继续关单

- 原 PostgreSQL 查询连读两次仍是同一百笔待付款订单。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/95185afabb764e09cc1c424d8702fe805ae0ff21)补齐[按最后候选翻页和下一轮补漏](scenarios/order-unpaid-timeout.md#pg-shared-stock)，沿用原条件关单 SQL，增加 Mac arm64 验证入口。
- macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。运行 `sh labs/postgres-order-timeout-close/verify.sh --paging`，见[实测输出与接入片段](../labs/postgres-order-timeout-close/README.md#shared-stock-page)。首百单锁超时后仍能关闭同刻到期的第 101 单。P001 先付款，重扫补回迟到订单，热门库存只加 99 件。另验付款在扫描后抢先、截止点推进 1 微秒、两单竞争同一库存行从 20 增至 25，重试不再增加。每单一个 SKU，限同库本地事务，未接调度平台、支付渠道或跨库补偿。
- 原例、默认入口和扩展入口通过，教程用 201 单核对分页数 100、100、1，重扫为 0。Maven 3.9.11 根工程通过 11 项、跳过 3 项。快进保留发货冻结导出更新 `3370e135`，复跑扩展例及目录检查。Skill 格式、链接、54 个场景与 633 条标注用例通过，五问命中、跨库原子提交留缺口，另查 20 条原线索。未安装或调用客户端 Skill。
- 测试进程已退出，独立数据库、临时下载、JAR、驱动、Maven 与构建产物已清理。Docker 仅清点，未改动其资源。

## 2026-12-17 14:30（北京时间，Mac）· 活动最后一笔参与撤销，谁能递补？

- [原场景](scenarios/draw-window-candidates.md#cancelled-window)已有前后 N 次参与去重，缺少撤销后怎样取窗口的对照。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/507937ec1de8e2faa90523e1804388169defca47)保留全部原始流水，要求闭轮时明确传入完整撤销清单，补齐组件反查和检索入口。
- macOS 26.5 arm64、MySQL 8.0.46 / InnoDB、Python 3.13.7、PyMySQL 1.1.2。直接下载在 180 秒超时，按[预取、校验与实测步骤](../labs/mysql-draw-window-candidates/README.md#cancelled-window)用同版官方包运行 `sh labs/mysql-draw-window-candidates/verify.sh --cancelled`。D、E、A、A、B 撤销 B，固定最后三位只留 A，最后三次有效参与为 E、A、A，候选 A 和 E。教程片段执行两次并用 SQL 复核。
- 缺原始流水不封版，全撤销得到已封版空名单。观察到真实行锁等待，先写者提交时只保留第 1、5 笔撤销并拒绝冲突清单，回滚时另一事务仅撤第 1、2 笔。未接真实活动，未验证上游清单完整性、封版后更正或发奖追回。
- 默认示例与修改前结果一致。根项目 Maven 验证通过 11 项、跳过 3 项。Skill 格式、743 处链接、8 个相关锚点、54 个场景和 639 条标注用例通过。检索演练五问命中，发奖后自动追回与补发仍属缺口，另复查 25 条既有线索。未安装或调用客户端 Skill。
- 临时实例和测试进程已退出，本轮数据、独立依赖、发行包和构建产物已清理。Docker 仅清点。

## 2026-12-17 15:00（北京时间）· Nacos 启动门禁与真实 HTTP 就绪
- **选题**：现有门禁只演示退出，不说明端口已监听时怎么拒接订单。补充[独立存活、就绪与业务入口](scenarios/nacos-startup-config-gate.md#orders-readiness)。
- **实测**：15:00:47 起在 OpenAI 托管 Debian 13 x86_64，JDK 21.0.13.1、官方校验 Nacos 3.3.1、Spring Boot 4.0.9 Binder 和 Availability、Spring Framework 7.0.10。真实读取 Nacos 与回环 HTTP：启动前活着 200，但就绪/订单 503；错 Data ID 或本地同值覆盖仍 503；正确远端和获准备用覆盖，在 Spring context 刷新后就绪/订单 200。原退出式回归六项通过。[命令与验证范围](../labs/nacos-startup-config-gate/README.md#orders-readiness)。未联调 SCA、Actuator、真实集群、注册或数据库/Redis。
- **Skill 和清理**：格式、54 场景与 640 个用例、临时项目发现正反通过；未调用客户端。已停本轮 Java/Nacos 进程并删除下载、JAR、解包、编译类与本轮临时检查文件；基线无变化，无镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fd619540f3f12a939930cb171b448fa5d88798f4) 与本记录非强制更新 main 后核对。

## 2026-12-17 16:00（北京时间）· 核准原兑换后恢复名单
- **选题**：旧例验证隔离，欠缺确认原账后的恢复。补充[按冲突值裁决、再继续发布](scenarios/wallet-bag-segment.md#confirmed-original-review)，不重写钱包，不改已发布金额，不把新争议继承为已结。
- **实测**：16:02:38 起，OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。两次新例、一次旧发布回归通过。错证据或裁决回滚仍待核查；599 裁决和 598 到达真实争同一主键，仍暂停发布。第二份凭证确认后恢复 5100 入选，第 2 笔只发布一次，原事实、冲突和凭证保留。[命令与边界](../labs/mysql-wallet-bag-segment/README.md#confirmed-original-review)。无实际审批、改账、跨库、BI 或已导出名单撤回。
- **Skill 和清理**：格式、54 场景与 641 个用例和临时项目发现正反通过，无模型调用。三个隔离 MySQL、下载、解包、驱动与临时检查文件清除；无镜像、新 JAR 或共享缓存变更。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/87d0e91c39cfa490f648497a8ae8f0eb9147017b) 与本记录非强制更新 main 后核对。

## 2026-12-17 17:00（北京时间）· 日末卡价主备来源
- **选题**：单源胜出报价已有冲突检查，补充[主备价龄、封账与回退](scenarios/card-price-as-of-day.md#preferred-quote-source)，隔离各来源序号，不能靠报价更贵或到得更晚裁决。
- **实测**：17:01:55 起在 OpenAI 托管 Debian 13 x86_64，Python 3.12.16、SHA-512 核对的 ClickHouse 22.8.5.29。主源没封不能回退；合格主价 10.25 优先于备价 99，主价超龄才取备价 30；主或备的胜出同号冲突留空，零价保留，次日零点排除。新截止经较高源内序号见 12.5，旧截止不变；原单源快照回归通过。[运行命令](../labs/clickhouse-card-closing-price/README.md#preferred-quote-source)。未接真实来源、采集封账、生产或多源发布。
- **Skill 与清理**：格式、54 场景、642 用例及临时发现正反通过，未实际调用模型。ClickHouse 实例及本轮下载、解包、检查文件已删，无镜像和新增 JAR，不碰共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/453acab4f65086908207603070e7e3f7d9583cb5) 与本记录非强制更新 main 后核对。

## 2026-12-17 17:00（北京时间，Mac）· 快递查单缺主单时继续收下一票

- [查单场景](scenarios/carrier-create-unknown.md#malformed-receipt)已有完整错票隔离，但残缺原件会占住唯一待确认名额。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/167144c17f0494644b790da8f4e227983c718587)增加可选的隔离路径。核对原流、发布计划和唯一归属后，正常收件和待核查记录互斥，提交后逐条确认。
- macOS 26.5 arm64、Python 3.13.7、NATS Server 2.15.3 单节点文件流、nats-py 2.13.0、SQLite 3.50.4。[安装、命令及实测](../labs/python-carrier-create-unknown/README.md#malformed-receipt)覆盖缺列表、空列表、仅含子单、JSON 截断与重复字段。写入回滚不确认，子进程提交后退出，第五次投递只留一份原件。积压归零，甲票待核查，乙票独立入箱。
- 两个线程处理同一投递只存一次。复现仅查已绑定计划会提前确认，修复后第二份相同计划补绑前后均暂停。同位置不同发布编号则只收命中的一票。另核对包括主单号空白在内的八种暂停条件。合成承运输入，未接真实渠道，未测旧表迁移、人工解锁或交运。
- 从头运行临时安装片段，并回归原 HTTP、重启、重投、错票、发布确认丢失与流身份例程。根项目 Maven 通过 11 项、跳过 3 项。合入同期卡价更新后复跑快递联调和检索。Skill 格式、871 处本地链接、9 个相关锚点、54 个场景及 649 条标注用例通过。六问命中，真实顺丰自动裁决与交运仍属缺口，另复查 31 条既有线索。未安装或调用客户端 Skill。
- 已清理本轮回环实例、临时数据、发行包、独立依赖和构建产物。Docker 仅清点。

## 2026-12-17 17:30（北京时间，Mac）· 小程序上线和网页停采后的注册留存

- [原留存场景](scenarios/signup-cohort-retention.md#source-calendar)固定要求 App 和网页，无法判断新增来源是否漏交。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6ed23bf85f9e2fa5506f7c60b98bf0d841b3874b)在新库初始化各端有效期，按注册日加 N 确定应交端。收件、回访去重与发布清单共用同一排期。未到期和排期断档都不进分母。
- macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 文件库和真实 Parquet。[接入、命令与输出](../labs/duckdb-cohort-retention/README.md#source-calendar)实测 D1、D3、D7、D14、D30。停采网页残留若不筛选会得到 2/2，按排期为 1/2。小程序补交后，三端去重为 2/3，早报仍是 2/5、7 张回执，晚报为 4/8、8 张回执。
- 另验重叠区间回滚、非当日来源空批拒收、迟交、冲突重试和重开读回。两次运行 `sh labs/duckdb-cohort-retention/verify.sh` 和三个教程片段通过。旧例输出与改前相同，含 60 份双端报告的独立复算。根项目 Maven 通过 11 项、跳过 3 项。合成会员，未接实际采集或 BI，未验旧库迁移、盘中切换或跨端身份映射。
- Skill 格式、931 处本地链接、10 个相关锚点、54 个场景及 656 条标注用例通过。六个问题命中，匿名访客自动合并会员身份仍为缺口，另抽查 35 条旧线索。未安装或调用客户端 Skill。
- 测试进程已退出，临时库、Parquet、独立依赖、JAR 及构建产物已清理。Docker 仅清点。

## 2026-12-17 18:00（北京时间）· 可售仓旧版回收
- **选题**：整版发布已隔离新旧键，但迟到写会复建旧键。补充[回收时先立最低缓存版号](scenarios/stock-display-out-of-order.md#warehouse-version-retention)，旧请求完成不等于允许回填。
- **实测**：18:00 起在 OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46/InnoDB、真实 Redis 7.4.12、Python 3.12.16。两次回收例和原换仓回归通过。SQL 注入回滚、重试、真实 RR 仍可读旧 10、迟到写不能复建已退休版；新版本保持正确 0，门禁缺失退回主库并从主库恢复。[命令与范围](../labs/mysql-redis-stock-view/README.md#warehouse-version-retention)；不含 Redis RDB 回档、跨区、线上回收调度或扣减。
- **Skill 与清理**：格式、54 场景、657 用例和临时项目发现正反通过，无实际模型调用。停三个隔离环境，按本轮归属清掉包、Redis 构建、解包、依赖与临时验证文件，无新 JAR 或镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/13e29cdc8fd76e804a5c4881d0dad24ef0600d67) 与本记录非强制更新 main 后核对。

## 2026-12-17 19:00（北京时间）· 看板与计费两个下游的发货事件回收
- **选题**：单下游凭证归档已经验证，但第一个正常下游不能替另一个盖章。发货原事务冻结必达名单，两个 JetStream durable 独立消费，MySQL 同库核对每个业务回执再移档。见[场景与接入](scenarios/shipment-outbox-event.md#retire-all-projections)。
- **实测**：北京时间 19:05 起用 OpenAI 托管 Debian 13.7 x86_64、MySQL 8.0.46、JetStream 2.15.3、Python 3.12.16。新例 `--retire-all` 两次、旧例 `--retire` 一次通过。看板先得 6、消息被挤掉、计费仍空，保留 A；新单 B 只要求看板可归档。假消息 60 拒入账；原件补发，计费回滚后真实重投，两端各 6 件且补发不加数。错回执及缺名单挡住移档，归档回滚后重试成功。见[命令与证据](../labs/nats-mysql-shipment-outbox/README.md#retire-all-projections)，未验真实计费、跨库或持续调度。
- **Skill 与清理**：格式、54 场景、658 条用例及临时项目发现正反测试通过，未调用模型或客户端。实例退出；本轮发行包、独立依赖、临时数据及发现目录已清，无新 JAR 或镜像，未使用 Docker 或共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2af9c428543498bc17728305a63fc5e07f7eb7aa)与本记录非强制更新 main 后核对。

## 2026-12-17 19:30（北京时间，Mac）· 订单伸缩名单一直返回旧空表

- [订单服务监控](scenarios/order-service-monitoring.md#roster-snapshot)原先只核对名单抓取成功，旧空表六分钟仍无告警。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/34f136de5de4b400074a297dcfd48f66285e5328)用核验时间、声明条数和成员检查区分真实缩容、覆盖未知和实例缺失。
- macOS 26.5 arm64、CPython 3.13.7、Prometheus 与 promtool 3.16.0。[命令与关键输出](../labs/prometheus-rules/README.md#roster-snapshot)两次回环运行一致。HTTP 200 空表过期报未知，缺时间、未来时间、少一条和 503 保持同一起点。刷新后单独报 B，重回发现时 503 延续，200 解除。名单与订单指标为合成数据，未接伸缩平台和通知端，不能核实同数错人。
- 四套规则及固定时钟用例通过，另验原固定和动态抓取。临时改错有效期、条数校验或等待时长，测试均能发现。根项目 Maven 通过 11 项、跳过 3 项。
- Skill 格式、1275 处本地链接、10 个相关锚点、54 个场景和 664 条标注用例通过。五问命中，一问确认缺口，另抽查 36 条旧线索。未安装或调用客户端 Skill。
- 测试进程均已退出，临时数据、发行包、独立 Maven、JAR 及构建目录已清理。Docker 仅清点。

## 2026-12-17 20:00（北京时间）· 已付款订单全退后返原券
- **选题**：已有未付的退占用和实付的退款金额台账；在约定全件验收且实付全退才返原券时，仅看退款金额会早返。补[双凭证与原券代次](scenarios/partial-refund-budget.md#paid-coupon-return)，不改变实际退券条款。
- **实测**：北京时间 20:01 起，OpenAI 托管 Debian 13.7 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。两次 `verify-coupon-return.sh` 与原 `verify.sh --line-allocation` 通过。60＋40 分实退但无整单凭证仍占券；补齐后返一次，归还写入失败回滚后原号可重试；过期不续、永不返券政策保留、新订单占券不受旧回放影响。末笔两连接真实争锁只入账一次。[命令与边界](../labs/mysql-partial-refund-budget/README.md#paid-coupon-return)，未连支付、仓库或生产系统。
- **Skill 与清理**：格式、54 场景、665 标注用例及临时项目发现正反通过，无客户端调用。隔离实例退出，下载包、独立依赖和临时数据已清，无新 JAR 或镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d79816302d6fc939ecf234e3e1f512019739ccdd)与本记录非强制更新 main 后核对。

## 2026-12-17 20:00（北京时间，Mac）· 共享卸货月台怎样防超约

- [单车位排他和多车共享的选型](scenarios/dock-slot-booking.md#shared-capacity)。交接时两张预约先后占位，按重叠行数会误拒，单查起点又会漏掉中段满载。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9b9244258897f215ae784e3ed10784309ca18114)在单独的 schema 锁月台行，再查区间内的同时占用峰值，沿用请求回执和改约保存点。
- macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[运行命令与核对方法](../labs/postgres-dock-slot-exclusion/README.md#shared-capacity)两次从头运行一致。无保护时容量 2 订入 3 辆。独立核对 78 个时段，20 个通过、58 个拒绝。另验两车抢最后一位、跨台改约保位、直接写超限和 55P03 后同号重试。教程片段实跑得到 3 份预约、峰值 2、第 4 份被拒。仅合成车辆，未接门禁或跨库派车，未验在线调容、自动选位或候补。
- 整点与单车位原例回归通过，四种临时改错均被测试发现。根项目 Maven 通过 11 项、跳过 3 项。接续远端已付款退券改动后复跑月台示例和索引检查，保留双方记录。
- Skill 格式、1475 处本地链接、9 个相关锚点、54 个场景和 672 条标注用例通过。六问命中，宽车自动分配相邻双位仍是缺口，另抽查 39 条线索。未安装或调用客户端 Skill。
- 受测实例和测试进程已退出，临时数据库、发行包、驱动、JAR 和独立构建目录已清理。Docker 仅清点。

## 2026-12-17 21:00（北京时间）· 月台在线降容与新预约争锁
- **选题**：共享容量的上一轮方案只能固定容量。补[立即调低一座月台](scenarios/dock-slot-booking.md#capacity-resize)，保留已确认预约，不拿旧预览作为降容依据。
- **实测**：21:00 起，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。最终 `sh labs/postgres-dock-slot-exclusion/verify.sh` 两遍通过（含原整点、单车位和共享容量回归）。三次真实争锁：预约先提交降容拒绝、降容先提交第二辆拒绝、降容回滚仍可订。已结束不拦，仍在用时段拦；直写保护、旧修订、原号重放及 55P03 回滚重试均核验。[命令与范围](../labs/postgres-dock-slot-exclusion/README.md#capacity-resize)，仅同库合成预约，无实际门禁或分时、跨台调容。
- **Skill 与清理**：54 场景、673 标注用例、格式与临时项目发现正反通过，无模型客户端调用。隔离实例退出，每轮解包、独立驱动、临时数据及 PostgreSQL 发行 JAR 已清；无 Docker 或共享缓存改动。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/11a9238c4d113cc37206c0778860d2bd80b6e34f)与本记录非强制更新 main 后核对。

## 2026-12-17 21:30（北京时间，Mac）· 多个进程发布商品搜索目录

- [商品搜索的重启方案](scenarios/product-title-search.md#local-publishers)原先要求外部串行。两个任务都读到第 1 版后，单次原子移动仍会让同号目录互相覆盖。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b6dd60e33177d7c7e587eaab68f6db46565768ed)让初始化、发布和重试共用一把本地锁，持锁重读指针及权威快照，验收后再切换。
- macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。按[命令与业务结果](../labs/lucene-smartcn-catalog-title/README.md#local-publishers)运行 `sh labs/lucene-smartcn-catalog-title/verify.sh --publishers`，在线下载一次、复用预取依赖两次通过。无锁时第 2 版 SmartCN 被同号标准分词覆盖。加锁时同号异目录不能覆盖。强停持锁 JVM 后保留锁文件，原请求只切换一次。新 JVM 用第 3 版查到改名后的 000123-3，已删除的 000123-2 仍无命中。
- 原有分词、热切换与九进程重启回归通过。教程片段实跑，四组故意引入的错误均被测试发现。根项目 Maven 通过 11 项、跳过 3 项。使用合成商品，发布期间须保持权威快照稳定，未验网络盘、跨机互斥、掉电或外部审批。
- Skill 格式、1361 处本地链接、8 个相关锚点、54 场景及 680 条标注用例通过。六问命中，跨机自动选主与追平保留缺口，另抽查 39 条线索。未安装或调用客户端 Skill。
- 测试进程已退出，索引、测试副本、临时 JAR、独立依赖和构建目录已清理。Docker 仅清点。

## 2026-12-17 22:00（北京时间）· SKU 草稿分块构建与整版切换
- **选题**：原表整批事务仍适合小批；本轮补[全量草稿分批构建后切指针](scenarios/catalog-sku-price-publication.md#staged-listing-release)，分批提交不得混入公开价，内容不齐或基线已变都拦。
- **实测**：北京时间 22:03 起，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。新例 `verify.sh --staged-release` 两次和原 `verify-batch.sh` 通过。284 行跨封版查询页，缺失及等量错 SKU 拦截，异值分块回滚；指针真正争锁，先提交切到 800/900 分、NULL、0，旧事务保持 500/700，候选败者拒绝。切换前注入回滚保留旧版。[接入与运行](../labs/mysql-sku-price-publication/README.md#staged-listing-release)，未验生产源、接口、多实例、规模或历史回收。
- **Skill 与清理**：54 场景、681 标注用例、格式和临时项目发现正反通过，未调用客户端。隔离实例及本轮下载、解包、独立依赖和临时文件已清，无新镜像或 JAR，不清共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2cb08341f828e71cfce8cf67aeb921b56fc05db2)与本记录非强制更新 main 后核对。

## 2026-12-17 22:00（北京时间，Mac）· 单份发货 Excel 在第 50 MB 断线

- 原用例标为无匹配，已有分仓续传以整份工作簿为单位。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e386d802f9d910a3cec6ac1ccbbc278076249144)补上[单份原件按整块接续](scenarios/shipment-file-import.md#byte-resume)。用服务端已落库偏移决定补传起点，文件收齐后独立验单与登记，写库失败无需重新送文件。
- macOS 26.5 arm64、CPython 3.13.7、Werkzeug 3.1.9、openpyxl 3.1.5、SQLite 3.50.4。运行 `python3 -B labs/openpyxl-shipment-text-ids/verify_bytes.py --large`，见[接入、输出与核账 SQL](../labs/openpyxl-shipment-text-ids/README.md#byte-resume)。短块被拒，完整第 51 块写入期间强停服务，重启后从 50,000,000 补交 5,124,306 字节。逐行核对 420,000 条、840,000 件，1 张回执、0 个暂存块。
- 两轮联调后从 `054dd32c` 快进保留 SKU 发布更新 `757655e4`，第三轮 7 项再验通过。另跑 18 项单元和 44 项联调检查（含上述 6 项小表检查），覆盖末行失败回滚、并发登记、换原件与响应丢失。教程示例、五个阶段的核账 SQL 通过，五组故意改错均被发现。Maven 根项目通过 11 项、跳过 3 项。
- 文件是无压缩合成 XLSX。单机专库、可信原件及独立清单，全表仍需内存和单事务。未验生产网关、跨机乱序、任意字节截点或分批入账。
- Skill 格式、1726 处本地链接、15 个相关锚点、54 个场景、687 条标注用例通过。六问命中，跨机乱序保留缺口，另抽查 44 条既有线索并复核缺仓与断块的区别。未安装或调用客户端 Skill。
- 测试进程均已退出，临时工作簿、数据库、改错副本、合并临时文件、独立依赖、构建目录和 JAR 已清理。Docker 仅清点。

## 2026-12-17 23:00（北京时间）· 发货班次补报与截止审计分离
- **选题**：现有在线覆盖会在补报后从缺失变成有值，不能凭当前结果证明按时。[同主库截止审计](scenarios/shipment-reconciliation-freshness.md#deadline-observation)记录已提交回执观察的时间上下界和事实，保留不确定。
- **实测**：23:02 起，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。新 `verify.sh --cutoff-observation` 两遍和原逐班回归通过。东仓截止前 INSERT 但未提交，截止后仍缺，补交后当前 7、原观察保持缺报。西仓截止前真零可见；只在截止后看到、观察跨界或没观察均不确定；失败无审计行、旧快照拒绝、同号原样回放。[运行和限制](../labs/mysql-shipment-shift-coverage/README.md#deadline-observation)，没有真实计划、多库复制、通知或精确提交时间验证。
- **Skill 与清理**：54 场景、688 标注用例、格式、临时项目发现正反通过，未调用客户端。隔离实例退出，发行包、解包、独立依赖、临时数据已清，无镜像或 JAR，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d2c2b238d42ef45fb1cc93948356ba8c90ac81fd)与本记录非强制更新 main 后核对。

## 2026-12-17 23:00（北京时间，Mac）· 合成活动首屏回包丢失与等锁过期

- [首屏重试](scenarios/activity-candidate-filter.md#activity-first-page-receipt)在目录里既被标为缺口，又有带键回执证据。原例按请求到达时刻判定，等锁期间可能过期。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/977105b92156c6a6454de36cf2d92803083359ac)区分普通 POST 和原键重放，改为锁住回执与快照后单独取数据库时间。
- macOS 26.5 arm64、CPython 3.13.7、MySQL Community 8.0.46、PyMySQL 1.1.2。运行 `sh labs/mysql-activity-snapshot-receipt/verify.sh`，见[联调、命令及核账 SQL](../labs/mysql-activity-snapshot-receipt/README.md#receipt-waits)。五组竞争均查到实际主键锁等待，每组只新增一版一条回执。首笔提交后断线仍回 101，首笔回滚由排队者创建 104。改页大小 409，1205 整笔回滚后沿用原键。跨期对照错误返回 200，分别阻塞回执或快照时修复后均返回 410。
- 终版三次一致，包含一次全新下载和快进保留发货对账更新 `82757464` 后的复验。接入片段实跑，四组改错被检出。普通 MyBatis-Plus 3.5.16 翻页回归两次通过，根项目 Maven 通过 11 项、跳过 3 项。合成身份和候选，两例版本不互通，未验生产权限、死锁重试、回执清退或主从切换。
- Skill 格式、1506 处本地链接、24 个相关锚点、54 个场景及 695 条标注用例通过。七问命中，回执清退后拒绝旧键仍无证据，另查 53 条既有线索。未安装或调用客户端 Skill。
- 临时实例和回环服务已退出。原生发行包、隔离数据、改错副本、JAR、独立依赖和构建目录已清理。Docker 仅清点。

## 2026-12-17 23:30（北京时间，Mac）· 发货 COMMIT 超时后按原任务查回执

- 旧例只在提交前后强停 Worker。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5bb5221b96bc16579ce40893a4455570c9392cdf)补上[请求与回包分别断流](scenarios/shipment-task-lease-recovery.md#commit-link)，说明为什么相同的客户端超时可能对应不同的业务结果。
- macOS 26.5 arm64、Python 3.13.7、psycopg 3.3.2、PostgreSQL 17.8、Redis 7.4.12、Toxiproxy 2.13.0。两次运行最终版 `sh labs/redis-postgres-shipment-lease/verify.sh --commit-link`，见[断流步骤及输出](../labs/redis-postgres-shipment-lease/README.md#commit-link)。上行受阻时等租约到期重领，下行受阻时复用原行，件数冲突不确认。新增两单共 2 张回执、24 件，待确认 0。限本机回环，未验随机丢包、数据库崩溃、双库切主或实际交运。
- 默认、Worker 强停回归通过。Skill 格式和链接、54 个场景及 699 条标注通过。四问定位到示例，双库切主保留缺口，另查六条已有线索。未安装或调用客户端。额外的根工程 Maven verify 重试到 Surefire 时限时停止，未确认通过。
- 本轮测试进程已退出，原生实例、临时下载、独立依赖、JAR 和构建目录已清理。Docker 只读清点，未操作外部网络或实例。

## 2026-12-18 00:00（北京时间，Mac）· 防止预发同名订单实例掩盖生产缺失

- 单环境规则只按实例名匹配，共用监控时预发正常可能抵消生产缺失。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3905a103bec30616a9956a142946153f978f58d2)增加[按环境核对名单和抓取结果](scenarios/order-service-monitoring.md#roster-environment)，分别保留两个环境的告警计时。
- macOS 26.5 arm64、CPython 3.13.7、官方 Prometheus 和 promtool 3.16.0。运行 `python3 -B labs/prometheus-rules/verify_environment.py`，见[配置、命令和输出](../labs/prometheus-rules/README.md#roster-environment)。最终版两次回环实测一致。仅按名查不到生产缺失。新规则下生产缺 A、预发名单 503 转过期 200 各等两分钟触发。预发恢复后生产 503 仍延续原告警，200 解除。生产缩到零，预发仍要求 A。合成端点，未接真实控制面或通知，环境内跨集群重名仍属缺口。
- 固定、动态和单环境快照的原抓取脚本均通过。文档示意配置通过 promtool 检查。`PROMTOOL=promtool sh labs/prometheus-rules/verify.sh` 五套规则和样本通过。临时改错匹配键、来源关联、等待时长、过期边界、缺源兜底或成员核对，六组均触发断言。
- Skill 格式、链接、54 个场景和 705 条标注通过。五问命中，一问保留缺口，另查十条已有线索及真实 Pod 名单边界。未安装或调用客户端 Skill。
- 测试进程已退出，临时数据、改错副本、下载分段和发行包均已清理。Docker 仅清点。

## 2026-12-18 00:30（北京时间，Mac）· 净 LTV 不再漏掉时间异常的退款

- 首日和累计查询曾在关联时过滤早于付款的退款。原例实付 100 分、1 分退款早 1 毫秒，两处都误报 READY、净额 100 分。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b3438e6f0fedb84867a30b2007cdc2be9dd88528)改为按原单核查可见退款，保留实收，[异常原付款日及之后的净额留空](scenarios/signup-payment-ltv.md#refund-time)。
- macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL Community 8.0.46/InnoDB。执行 `sh labs/mysql-cohort-payment-ltv/verify.sh --refund-time`，见[配置、明细 SQL 与实测输出](../labs/mysql-cohort-payment-ltv/README.md#refund-time)。复用校验包和全新下载的结果一致。未提交或回滚的更正不放行。另一连接提交更正后，原快照的汇总与明细仍一致。新快照净累计 99、269、769 分，重查不重复扣减。另核对同号跨来源、封账缺失、同毫秒、截止等点与三笔合计 201 分超过 200 分。合成数据，未接生产渠道、审批或真实 BI，未冻结历史版。
- 原四个入口回归通过。原版 SQL 和五组改错副本均触发预期断言。Skill 格式、链接、54 个场景、711 条标注通过。五问定位，自动裁决与恢复历史发布保留缺口，另抽查 14 条已有线索。未安装或调用客户端 Skill。
- 本轮 MySQL 与测试进程已退出，临时数据、发行包、驱动、反例副本和下载中断的检出目录已清理。Docker 只读清点。

## 2026-12-18 01:00（北京时间）· 箱子归因跨日闭窗与补报换版
- **选题与接续**：00 点验证完成但 GitHub 未移动 main，保留未发布提交；01 点轮次在新 main 整合并重新实测。原 ASOF 是实时归因，缺前日尾段不能宣告无访问。[定稿范围和原报告保留](scenarios/box-visit-sales-scope.md#closed-attribution-report)核对三个独立输入。
- **实测**：00 点首次通过，01:01 起在 OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、ClickHouse 22.8.5.29 再运行 `verify.sh --closed-report` 两遍和原实时归因回归。缺尾段、等量错人、超限和付款单号重复拒发；明确空片段允许。迟到使 101 搜索→首页，两版均 2 单/300 分，原报不改。[命令和验证范围](../labs/clickhouse-box-visit-attribution/README.md#closed-attribution-report)，仅单节点和合成冻结清单，无实际源、并发发布、退款、BI 或规模测试。
- **Skill 与清理**：格式、54 场景、712 标注用例及项目发现正反通过，无客户端调用。测试实例退出，下载、解包、临时数据和临时发现目录已清，无镜像或 JAR，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/de1011e8c5d3c360e01d3530eb5d90f7a365ce2a)与本记录一并核对 main。

## 2026-12-18 01:00（北京时间，Mac）· 商品类目评估中的跨组同名

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/aec1a6ba9be1b9306537a15e90abc642d62947de)。检查新品类目建议时，原版允许换族号的全角大写标题和半角小写标题跨组。真实 TF-IDF 生成相同向量，合成留出被计作 1 次正确、0 错推。现在[三组样本共用排序器的标题处理](scenarios/catalog-category-approval.md#title-leakage)，拟合前拒绝冲突并报告涉及的两组。
- macOS 26.5 arm64、CPython 3.13.7、scikit-learn 1.8.0。[复跑命令与对照结果](../labs/sklearn-catalog-category-review/README.md#title-leakage)覆盖三对分组、大小写、全半角、原始标题和分数，10 项测试通过。原留出仍为 1 正确、1 错推、2 复核，保持人工流程。加“礼装”仍可满分，未验证自动判同款或生产准确率。
- [预览确认回归](../labs/mysql-catalog-category-approval/README.md#mac-approval)用 PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 回环 TLS，复用发行包及重新下载均通过。观察到真实行锁等待，过期预览未写入，回滚后无回执，重试只确认一次。仅测合成目录，未重跑 Linux 或连接生产。
- 保留远端同期的箱子归因改动，整合后复跑。Skill 格式、链接、54 个场景和 717 条标注通过。4 问命中，1 问保留缺口，另抽查 11 条已有线索。未安装或调用客户端 Skill。
- 测试进程均退出。临时数据库、驱动、虚拟环境、发行包及整合临时文件已清理。Docker 只读清点，未改动网络。

## 2026-12-18 01:30（北京时间，Mac）· 迟到首访与回流付费跨查询补录

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9d1bbf6c8f49477dee758f13c9fd1d97c8b94199)。同一批 3 名付费会员，原有两条 SQL 单独查询时，另一连接若在中途补入旧访问，先查首访把 4 号算两次，先查回流则漏掉他。新增[同一快照核对与可选归档](scenarios/dormant-user-return-payment.md#paired-release)，区分当前合报和已发版本复核。
- macOS 26.5 arm64、CPython 3.13.7、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2 回环 TLS。[命令与业务断言](../labs/mysql-dormant-return/README.md#paired-release)覆盖两条原查询、单用 MySQL 和联调 DuckDB 1.4.4。5 名访客中，补录前首访 2、回流 1，之后首访 1、回流 2。两版各 3 人，只有 4 号改列。另验等量异人拒绝、反向更正、旧日缺口、缺注册及空日未齐不报零。
- 归档第二条明细触发约束失败后，表头和明细均为 0。重开文件按原号查回两版，跨日复用被拒。同一联调复用发行包及全新下载均通过。三份反例分别降低隔离级别、移除归档事务、重试重读源库，都触发预期失败。仅用合成数据，未重跑 Linux 或接真实埋点、支付、BI、跨库批次或多机写入。
- Skill 格式、链接、54 场景与 724 条标注通过。6 问找到方案和证据，跨库对齐与多机发布保留缺口，另抽查 13 条已有线索。未安装或调用客户端 Skill。
- 本轮测试进程已退出，临时实例、归档文件、发行包、驱动、依赖和反例副本已清理。Docker 只读清点，未改动网络。

## 2026-12-18 02:00（北京时间）· Nacos 候选文案不能提前生效
- **选题**：已有 Nacos 订阅和独立 MySQL 冷启防回退，但未联调。补[真实 Nacos HTTP＋MySQL 批准记录](scenarios/localized-promotion-template.md#nacos-mysql-authority)，同一份横幅和详情只能从符合批准的正文渲染。
- **实测**：02:01 起，OpenAI 托管 Debian 13.7 x86_64、OpenJDK 21.0.13.1、Nacos 3.3.1、MySQL 8.0.46、Connector/J 8.4.0 TLS。新 `verify.sh --promotion-authority` 两遍（含原 MySQL 冷启回归）和原 Nacos 启动门禁均通过。远端 v3、同版异文、未批 v5 均展示 v4；批准后展示 v5，远端再退回 v4 不复旧；无记录或已闭 JDBC 连接均隐藏。核对实际印尼语金额 1.234,50 与 12,34。[命令和范围](../labs/mysql-promotion-release-authority/README.md#nacos-mysql-authority)，未验 SDK 监听、真实页面、权限、实际网络失联或主库回档。
- **Skill 与清理**：54 场景、725 标注用例、格式与临时项目发现正反通过，无客户端调用。隔离进程、包、独立 JAR、类文件、依赖、信任库和测试数据均清，无镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/94fb4a8bf040af235e8ee550249b398cbbc19575)与本记录非强制更新 main，核对远端。

## 2026-12-18 02:00（北京时间，Mac）· 库存预留提交前后强停与接管

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1cea61333d62f4fdf8b2933add99e49a6a4d2eb6)。原单条预留只测库存充足和模拟中断。扩大输入后，同号改量被当作重复，余量 5 扣 6 得到 −1。将[异步库存预留](scenarios/checkout-stock-reservation.md#worker-recovery)接入结算场景，按原号核对 SKU 与数量，条件扣减和回执同事务提交，冲突持久化后才确认。
- macOS 26.5 arm64、CPython 3.13.7、Valkey 8.1.12 回环单节点、SQLite 3.50.4 临时文件。[命令与证据](../labs/valkey-stream-stock-reclaim/README.md#worker-recovery)覆盖原模拟接管和 SIGKILL 真实子进程。提交前强停后 7 → 7 → 5，提交后确认前强停为 7 → 5 → 5，各一份回执。另用同进程两个连接验证接管时旧写未提交，新持有者遇锁忙不确认，旧确认返回 0，重试只扣一次。
- 原号换消息 ID、改量或换 SKU、冲突写失败接管、最后一件竞争、补货后重试和目录修复通过。负数与重复字段两条坏消息留待核查，随隔离实例退出清除。已有测试二进制与全新源码构建结果一致，五份改错副本均触发预期失败。未接生产订单、集群、流裁剪或外部副作用。
- 已保留远端同期文案变更。Skill 格式、链接、54 个场景和 732 条标注通过。6 问定位、1 问保留缺口，另抽查 12 条线索。未安装或调用客户端 Skill。
- 测试进程均已退出。临时实例、数据库、下载及构建目录和反例副本已清理。Docker 只读清点。

## 2026-12-18 02:30（北京时间，Mac）· 卸货宽车如何全程占相邻两位

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e0c4363191847cf6193c30d7a0a78abd1bd054cc)。原[月台预约](scenarios/dock-slot-booking.md#fixed-bays)能核对共享容量，无法保证整段同位或避开过道。新增按核准布局选取首个可用单车位或相邻双位，区分没有合法组合和当前满位。
- macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[命令、接入与证据](../labs/postgres-dock-slot-exclusion/README.md#fixed-bays)用隔离回环库实测 512 组，单车 175/256、宽车 31/256 可约。最后一对竞争只成功一辆，先占回滚后车可用。另验改约失败保位、同号并发改宽、迟到取消、锁超时重试和历史回执。未接真实门禁、动态布局、候补或跨台迁移。
- 复用发行包和重新下载结果一致。单独运行文档示例，取消后原拒绝仍为拒绝，新号获 1、2 号位。原预约路径回归通过，七份故意改错的副本均触发预期失败。OpenJDK 21.0.5 与 Maven 3.9.11 根项目通过 11 项、跳过 3 项。
- Skill 格式与链接、54 个场景及 739 条标注通过。宽车自动分配从缺口改为命中，七问定位、一问保留跨台迁移和候补缺口，另查 14 条旧线索。未安装或调用客户端 Skill。
- 本轮测试进程均已退出，临时实例、数据、发行包、驱动、独立 Maven 依赖、构建产物、文档及反例副本已清，无遗留 JAR。Docker 只读清点。

## 2026-12-18 03:00（北京时间）· 发货改址后的 JetStream 提醒
- **选题**：原 MySQL 补扫不提供即时提醒。补[改址与提醒一笔提交、消息只唤醒](scenarios/shipment-address-snapshot.md#destination-jetstream-wakeup)，不给旧 A 或同版重送产生发货意图的机会。
- **实测**：03:00 起在 OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、MySQL 8.0.46、NATS/JetStream 2.15.3、PyMySQL 1.1.2、nats-py 2.13.0。最终 `verify.sh --wakeup` 两次，原默认地址争锁和补扫回归通过。改址及提醒同回滚；PubAck 后未标记可再发；A 拒绝，B 消费先回滚后真重投，唯一 B 意图，重复只读原 UNKNOWN，改 C 无提醒。[命令与范围](../labs/mysql-shipment-address-snapshot/README.md#destination-jetstream-wakeup)。未验真实寄件、多发送者或消息淘汰。
- **Skill 与清理**：54 场景、740 标注用例、格式与临时项目发现正反通过，无客户端调用。隔离实例、下载、解包、独立依赖、临时数据均清，无镜像或新 JAR，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f289a58eee81e8c4964ff618b482e7c8d851e704) 与本记录非强制更新 main 后核对。

## 2026-12-18 03:00（北京时间，Mac）· 搜充电宝怎样找齐移动电源又排除保护套

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/482fe3ffa4617566f2a4ebaaed47c5147596c147)。原英文同义短语和中文分词切换分别验证，缺少中文别名、精确 SKU 和类目范围的对照。新增[商品标题查询别名](scenarios/product-title-search.md#category-aliases)，使用同一份 SmartCN 索引，按类目展开不同长度的等价短语。
- macOS 26.5 arm64、OpenJDK 21.0.5、Maven 3.9.11、Lucene 10.6.0。[接入、复跑和证据](../labs/lucene-query-synonyms/README.md#category-aliases)覆盖 11 件合成商品。三种别名单搜各 7 件，加上「快充」和「套装」各 3 件，撤回后「快充移动电源套装」恢复为单件。直接展开带逗号的输入误中 3 件，去掉类目过滤又多出 2 件保护套。示例先拒绝词项间隔。
- 同号发布竞争、坏规则保留上一版、撤回和旧查询通过。限同实例固定读者，未验多机、重启恢复或真实召回率。含原英文实验共 5 项通过，文档代码另跑通过，7 份改错副本均失败。单独复跑 SmartCN 分词切换。根项目通过 11 项、跳过 3 项。
- 已快进整合同期发货改址提交并复跑。Skill 格式、链接、54 场景与 749 条标注通过，8 问命中，1 问保留跨机恢复缺口，另查 14 条旧线索。未安装或调用客户端 Skill。
- 本轮测试进程均退出，临时索引、下载、文档和反例副本、独立 Maven 依赖与构建产物已清，无遗留 JAR。Docker 仅清点。

## 2026-12-18 03:30（北京时间，Mac）· 回流名单导出后有人撤回，旧任务还能发券吗？

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6beeecb856b2c58fc46f34b23c2a055a9d823616)。原人群筛选与配额事务分别可跑，缺少名单变化后的发放判断。[定向发券场景](scenarios/coupon-claim-quota.md#targeted-audience)串起两者。简单同库条件可直接用 SQL 筛选，已有集合运算再考虑位图，两条路径都要在发券时复核。
- macOS 26.5 arm64、JDK 21.0.5、Python 3.13.7、PyMySQL 1.1.2、RoaringBitmap 1.6.29 与 MySQL 8.0.46 InnoDB 回环 TLS。[联调命令和输出](../labs/mysql-coupon-claim-quota/README.md#targeted-audience)在复用依赖与全新下载时一致。初筛四人，12 撤回提交后旧快照仍读到同意，但锁读拒发。最大号撤回回滚后领到一张，另一大号提交前断连后重试成功，退出后原请求查回原券。99 遇售罄。最终两人各一张，总量与回执均为 2。
- 初版定向任务误传普通活动号仍发一张，修正后券和两项计数均为零。[位图测试](../labs/roaring-bitmap-coupon-audience/README.md#targeted-audience) 3 项通过，原配额、有效期回归通过，6 份改错副本均被断言拦截。根工程通过 11 项，跳过 3 项。仅合成数据，未验跨库撤回、再次同意后旧批次、提交响应丢失、生产吞吐或 Linux。
- Skill 格式和链接检查通过，54 个场景、757 条标注通过。7 问找到示例和证据，跨系统撤销已核销券退差额保留缺口，另抽查 10 条已有线索。未安装或调用客户端 Skill。
- 测试进程已退出，临时实例、发行包、驱动、反例、独立 Maven 库及构建产物已清理。Docker 仅清点，网络清单与基线有差异，未操作其他资源。

## 2026-12-18 04:00（北京时间）· 佣金批量结转跳锁与补回
- **选题**：单笔退款和结转锁已有实测。补[有界待结转扫描](scenarios/commission-settlement-replay.md#batch-release-queue)，真实锁住第一笔时仍能做后续，并避免空批或游标把旧付款漏掉。
- **实测**：04:04 起，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。新 `verify.sh --queue-release` 两遍和原 `--refund-release` 通过。A 持锁时 B 结转 10 分、C 0 分结案，空批时普通读仍见到期 A。退款后 A 为 198，结转回滚重扫只入账一次；截止后 1 微秒的 D 后续处理，NULL 日期 E 保留。[实测及命令](../labs/mysql-commission-settlement/README.md#batch-release-queue)，仅合成账本，无真实打款、调度或批次封账。
- **Skill 与清理**：54 场景、758 条标注、格式和临时项目发现正反通过，未调用客户端。隔离实例、下载包、独立依赖与临时数据已清，无 JAR 或镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b8e5deb08a81291f0801f683eb34cde0c2a5715f) 与本记录非强制更新 main 后核对。

## 2026-12-18 04:30（北京时间，Mac）· 支付日报改了买家，为什么每天人数没变？

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/09024f52df22c22f9acfa50aa0437a4ad961cd74)。原增量视图只处理不重复的追加事实。重投一笔 1900 分，app 从 3 笔 5500 分变成 4 笔 7400 分，买家仍是 2 人。[可更正的支付日报](scenarios/daily-sales-day-boundary.md#payment-rebuild)适合有权威版本、可整批重建并需要反复查询的场合。
- macOS 26.5 arm64、CPython 3.13.7、chDB 4.0.2 内嵌 ClickHouse 25.8.2.1。[实测与命令](../labs/clickhouse-payment-rollup/README.md#rebuild)覆盖两商户同流水号、同版重投、跨日换渠道和误记撤销。两笔 3100 分，更正买家后两天仍各一人，区间 1 人变 2 人。另造逐日与全期汇总均相同的错误买家，按集合核对拦截。误记全撤销可归零，空历史、同版冲突和总额溢出拒发。
- 发布进程分别在记录计划后和交换完成后直接退出，重开同一目录，旧版可读，换过表的批次重放没有换回去。早期反例出现异步加载失败，未当作断言通过。只在测试会话限制加载后，两套独立安装共 5 遍输出一致，8 组反例命中预期检查，原增量例程输出保持一致。根工程 11 项通过、3 项跳过。仅单发布者与合成数据，未测集群、断电、实际支付和来源封账。
- Skill 格式和链接、54 个场景及 767 条标注通过。8 问命中方案和证据，跨地域断电换表保留缺口，另抽查 13 条已有线索。未安装或调用客户端 Skill。
- 已核对测试进程退出，临时库、虚拟环境、依赖、反例和 Maven 构建产物已清理。Docker 只读清点。

## 2026-12-18 05:00（北京时间）· 订单名单等量错人和版号回退
- **选题**：原规则验证名单时间及数量，不能排除同样两人但错了一人。补[独立批准名单的版号及成员双向核对](scenarios/order-service-monitoring.md#roster-authority)，避免把空、错或回退的输入当覆盖有效。
- **实测**：05:00 起，OpenAI 托管 Debian 13.7 x86_64、Python 3.12.16、上游 Prometheus/promtool 3.16.0。真实回环两次、老规则及新 promtool 用例通过。同为 v8、同数的 A/C 与 A/B 错配，差集 2、覆盖未知；名单一致却回到 v7 仍为同次未知告警。对齐后仅 B 缺失，发现恢复解除；双方真空有效，批准端 503 则未知。[命令、边界](../labs/prometheus-rules/README.md#roster-authority)：真实规则及抓取，名单为合成，不含实际控制面或通知。两分钟时序由 promtool 验证。
- **Skill 与清理**：54 场景、768 条标注、格式和临时项目发现正反通过，无客户端调用。首次下载超时后重试哈希一致，测试结束清理上游包、备用未安装的 Debian 包、独立二进制和时序数据；无镜像/JAR，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e7aab96c986be5186f8d431a4c83429e06e4797)与本记录非强制更新 main 后核对。

## 2026-12-18 05:00（北京时间，Mac）· 活动第五名同分，确认名单后重试会多出一批资格吗？

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4aac22d590d1c8d4f3eaacc3f986ba1fec91f12d)。Redis 和 Valkey 已有排行查询，缺少按业务问题检索、预算判断和确认回执。[排行榜末位并列与入围资格确认](scenarios/leaderboard-award-cutoff.md)区分固定席位和并列入围，另与邀请榜翻页、前后 N 次参与候选区分。
- macOS 26.5 arm64、Apple clang 21、CPython 3.13.7、SQLite 3.50.4。[运行和证据](../labs/valkey-warehouse-leaderboard-ties/README.md#award-confirmation)覆盖 Redis 7.4.12 或 Valkey 8.1.12 分别配合 SQLite。两次读取间加分，旧分界会取 4 人，只读脚本取 2 人。第五席按数值 ID 降序选 10，并列时 10 和 9 都是第五。只有 5 个名额却要入围 6 人时整批拒绝。
- 首行写入后直接退出，表头与资格均为 0。提交后退出并删榜，按原请求恢复 1 份表头与 6 条资格。另验缺员、同人数换人、并发冲突、写锁繁忙、100 与 101 人边界。每种引擎均含重新下载编译、复用二进制与整合远端后复跑，共 5 次输出一致，8 组反例分别命中预期检查。文档查询在两个独立租户共返回 11 条。只测本机合成榜，未接实际封榜、审批、外部发奖或多机。
- 快进保留同期订单监控更新。两套原例回归通过，根工程通过 11 项、跳过 3 项。Skill 格式和链接、55 场景及 779 条标注通过，10 问找到代码与证据，跨机房恢复和第三方到账保留缺口，另查 12 条已有线索。未安装或调用客户端 Skill。
- 本轮进程已退出，临时实例、文件库、源码与构建目录、反例和独立依赖均已清理。Docker 仅清点，网络清单与基线有差异，未操作其他资源。

## 2026-12-18 06:00（北京时间）· 外部积分的撤回与发送争锁
- **选题**：原同库例只读已作废，外部例只做结果未知恢复。本轮补[撤回与发送的同一意图边界](scenarios/repeatable-reward-claim.md#external-authorization-void)，拒绝把尚查不到结果当撤回成功。
- **实测**：06:00 起，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46＋真实回环 HTTP，新 `--external-void` 两遍及原 `--external` 通过。实际锁等待：发送资格先提交，原号 404 仍拒撤，原请求后续入 5 分；第二轮撤回先占锁，Worker 得不到资格、零 POST，轮次停 2。撤回事务回滚无凭证、同号重放及换号拦截。[命令与证据](../labs/mysql-repeatable-reward-claim/README.md#external-authorization-void)，合成批准及钱包，未验真实撤回、扣回、调度或审批。
- **Skill 与清理**：55 场景、780 标注、格式和临时项目发现正反通过，无实际客户端调用。实例退出、下载、解包、独立依赖、临时数据已清，无 JAR 或镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/60d580ce9b8263993b28d1c1b4b5e6babdd65542)与本记录非强制更新 main 后核对。

## 2026-12-18 06:00（北京时间，Mac）· 发货运单超过 Excel 单表容量

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/30101c234f4c66c03a351fb6a3316cef7ee121fe) · [场景和接入位置](scenarios/shipment-header-pagination.md#xlsx-rollover) · [完整命令与读回结果](../labs/apache-poi-shipment-export/README.md#xlsx-rollover)。原实验验证了主单与明细续查和 SXSSF 刷盘，仍缺导出超出工作表容量时的数据核对。本轮复用原写入端，补上按需换表、跨表检查和本机同名发布。
- macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、POI 6.0.0。三次完整测试各 5 项通过。1,048,575 条装满单表，1,048,577 条分成满表和 2 条，每张表重复表头，逐格核对 20 位文本运单号、仓库与包裹数。小样本另验中断后目标和临时名均不存在、重试读回 4 条、并发只有一个成品且再写不覆盖。另跑三次竞争测试。五份隔离反例分别提前换表、将运单号写成数值、等量替换首条、保留临时名和覆盖原件，均触发预期断言。只测合成输入和支持硬链接的本机目录，未接百万行数据库查询、桌面 Excel、对象存储或断电恢复。
- 保留同期积分撤回更新。原 250 行回归、文档 Java 示例通过，根工程通过 11 项、跳过 3 项。Skill 格式与链接、55 场景和 788 条标注检查通过。按流程演练新增 7 问找到示例与证据，跨区断电续写仍为缺口，另查 12 条原有线索。未安装或调用客户端 Skill。
- 测试进程已退出，工作簿、反例、两个构建目录、临时依赖与独立 Maven 仓库已清理。Docker 仅清点，网络清单相对基线有变化，本轮未操作任何 Docker 资源。

## 2026-12-18 06:30（北京时间，Mac）· 百万运单导出期间等量换单

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/232a42f6b62821d8e331a46d9eb34b119be8b587) · [场景和取舍](scenarios/shipment-header-pagination.md#waybill-snapshot) · [复现命令与摘要](../labs/mysql-poi-shipment-detail-export/README.md#waybill-snapshot)。上一轮只测了 POI 分表。此次将写入和流式读回复用于 MySQL 实际导出，独立扫描源数据，阻止总数相同但内容跨版本的文件交付。适合一行一票的对账。
- macOS 26.5 arm64、JDK 21.0.5、MySQL 8.0.46、Connector/J 8.4.0、POI 6.0.0。全新下载和复用校验依赖各跑通一次。另一连接更正首票仓库并替换尾部一票。1,048,577 票和 2,621,442 件保持不变，READ COMMITTED 的有序摘要不符，未发布。同一 REPEATABLE READ 快照分成 1,048,575 + 2 票，三种摘要另用 Python 复算一致。更正后第 1,048,576 行对应 ID 1,048,577，按这个实际末键触发取数失败，未留新文件。重跑读到新版本，旧件仍完整。
- 原分页回归、共享读回器的 POI 五项测试通过。只核对合计、放宽账户条件和降低隔离级别的三份反例均触发断言。根工程通过 11 项、跳过 3 项。Skill 格式、链接和 55 个场景的 795 条标注通过。六问能查到示例与证据，一问保留跨库整组换表缺口，另查 14 条已有线索。未安装或调用客户端 Skill。未测生产权限、对象存储或桌面 Excel。
- 测试进程已退出，临时 MySQL 实例与安装包、工作簿、反例、构建目录和独立依赖已清理。Docker 只读清点，网络列表与基线有变化，未操作 Docker 资源。

## 2026-12-18 07:00（北京时间）· 镜像 zstd 层的摘要与 DiffID
- **选题**：原发布门禁只验 tar/gzip。补回环仓库[核对小型 zstd 层](scenarios/registry-image-platform.md#selected-zstd-layers)，区分目标仓库存储内容与解压原 tar。
- **实测**：07:00 起，OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、Distribution 3.0.0、zstd CLI 1.5.7。最终 `LAB_VERIFY_ZSTD=1 sh labs/oci-registry-platform-gate/verify.sh` 两遍（复用同一已核验发行包）：同 tar 重新压缩后 blob/manifest 变、config/DiffID 不变；截断、错摘要口径、解压超 4 MiB 拒绝。原扁平、嵌套、制品、gzip、缺层及恢复回归通过。[运行与限制](../labs/oci-registry-platform-gate/README.md#selected-zstd-layers)，仅合成小层，不启容器、不接 ACR/ACK 或 OSS。
- **Skill 与清理**：55 场景、796 条标注、格式及临时项目发现正反通过，无客户端调用。隔离 registry 及解码子进程退出，本轮包、解包、仓库数据及临时数据已清，无新镜像或 JAR，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c26475c0b9ab45f64ebefbb45acb61d23079b156)与本记录非强制更新 main 后核对。

## 2026-12-18 08:00（北京时间）· 跨承运账户的运单原号
- **选题**：已有按供应商限制跨批，无法安全处理独立承运账户同号。补[只有确知编号作用域才隔离](scenarios/shipment-file-import.md#mysql-carrier-account-ownership)，账户须由可信清单提供；同账户由两供应商上传也不得重复。
- **实测**：08:00 起在 OpenAI 托管 Debian 13.7 x86_64、Python 3.12.16、openpyxl 3.1.5、PyMySQL 1.1.2、MySQL 8.0.46。联调 `verify-mysql-scoped-waybill.sh` 两次，原解析与 SQLite 登记 18 项回归通过。三个作用域允许 000123，各保留两行共 6 行15件。同号换账户拒绝，跨供应商同账户冲突回滚前一行；123 独立；两个连接真实主键争锁，仅一批提交。[命令和边界](../labs/openpyxl-shipment-text-ids/README.md#mysql-carrier-account-ownership)，未接线上承运商、上传、历史迁移或账户编号回收。
- **Skill 与清理**：55 场景、797 标注、格式和临时项目发现正反通过，无客户端调用。隔离实例、包、解包、独立依赖、XLSX、数据库和临时数据已清，无 JAR/镜像，不动共享缓存。
- **发布**：[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/29f87e6211b2c180d85bc651a580e692fdeb14b0) 与本记录非强制更新 main 后核对。

## 2026-12-18 09:00（北京时间）· PostgreSQL 两车原子交换月台时段

**选题**　同步 main 后核对根 README、组件目录、Skill 和近期提交。近期已有 MySQL 运单导入与 OCI 镜像校验；PostgreSQL 月台实验已有整点、共享容量、动态降容和自动选位，但尚未覆盖两辆已分配车辆互换时段。保留原有单车改约，另用[命名排他约束](https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT)和 [SET CONSTRAINTS](https://www.postgresql.org/docs/17/sql-set-constraints.html)验证成对改约；对照 [PostgreSQL 官方回归](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/constraints.sql)。

**实测**　OpenAI 管理的 Linux x86_64 云电脑，PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。两次执行 `sh labs/postgres-dock-slot-exclusion/verify.sh` 均通过（含现有回归）。直接更新第一辆触发 `23P01`；延后检查后若最终撞上 C，提交失败且 A/B/C/D 状态不变；真实锁等待期间另一连接只见旧状态，并发反向交换仅一笔成功，A 11 点/B 10 点各升至版本 2，旧版重放、跨台与取消后的交换都不改记录。Skill 目录通过 55 个场景、798 个案例、格式检查及项目发现正反对照，未发起客户端模型轮次。

**范围与清理**　隔离单库，两张同月台单车位预约；未验证实际派车、通知、在线迁移或提交回执。启动前记录 JAR 基线；临时下载 JAR、解压服务端、Python 依赖和数据库进程已清理，仓库 JAR 无新增；无 Docker、没有镜像或容器，不清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/009dd27af4a025e31bc756bd52a3b46292a9c153)。

## 2026-12-18 09:00（北京时间，Mac）· 支付日报非空却少了一天

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0b1c5470491bab3b0d920eea11b2ebbf92d8844f) · [场景和取舍](scenarios/daily-sales-day-boundary.md#payment-coverage) · [运行、查账与输出](../labs/clickhouse-payment-rollup/README.md#payment-coverage)。原核对和汇总读同一批数据，缺少 12 月 18 日时仍把 3100 分改为 1200 分。增加独立日历和逐日封账清单，核对全部修订后再选最高版。
- macOS 26.5 arm64、Python 3.13.7、chDB 4.0.2 内嵌 ClickHouse 25.8.2.1。两套独立依赖，最终脚本三次输出一致。非空缺日、漏旧版或撤销、等额换单换人时保持 2 笔 3100 分，显式零笔日和重投通过，完整撤销后可归零。写计划后与换表后分别退出，检测原 UUID 内容被改或清单被换，恢复后只交换一次。文档 SQL 查到第 7 批已上线。只测固定范围、独立合成账本和单一发布者，未验证实际支付方封账、签名或集群。
- 原增量和重建回归输出保持一致，九份错误副本触发预期失败。根工程通过 11 项，跳过 3 项。保留同期月台预约更新。Skill 格式与链接、55 个场景和 806 条标注通过，新增七问找到方案和证据，账本与交付同时漏记保留缺口，另查 18 条已有线索。未安装或调用客户端 Skill。
- 临时库、虚拟环境、反例、独立 Maven 仓库和构建目录已清理，进程已退出。Docker 仅清点，网络清单相对基线有变化，未改动 Docker 资源。

## 2026-12-18 09:30（北京时间，Mac）· 订单告警已经开单，重投和复发怎样区分

- 原有双实例分组只验正常通知。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca7c201efe578b8934be59e71bdff8a508adc05a)把[固定名单覆盖告警](scenarios/order-service-monitoring.md#ticket-retry)接到本地工单，补齐[接收端与运行证据](../labs/alertmanager-webhook/README.md#ticket-retry)，更新场景索引、组件反查、待办和检索用例。
- macOS 26.5 arm64、Python 3.13.7、Prometheus 3.16.0、Alertmanager 0.35.0、SQLite 3.50.4。两次独立联调都使用原规则的两分钟等待。提交后返回 500，重投 204 未新增。恢复后同标签再次告警新增一单，重放旧通知未影响新单，最终两单均关闭。最终版还核对了服务端第二次尝试成功的日志。指标和本地工单端由 Python 提供，未验证真实值班平台、短信、动态名单通知和长期故障。
- 原分组、两份配置、六套规则和四项构造消息的 SQLite 测试通过，包含八路并发、混合状态和整批回滚。七个错误副本均触发预期失败。根工程 11 通过、3 跳过。Skill 格式与链接、55 个场景和 813 条标注检查通过。六问可定位示例，短信送达与人工确认保留缺口，另抽查 12 条旧线索。未安装或调用客户端 Skill。
- 测试进程已退出，临时库、原生程序、反例、独立 Maven 依赖与构建目录已清理。Docker 仅清点，未操作已有资源。

## 2026-12-18 10:00（北京时间）· 发货金额同版冲突不出账

**选题**　同步 main 后核对根 README、组件目录、场景、Skill 和近期提交。近期已有 PostgreSQL 月台互换、MySQL 运单与 Prometheus 工单联调。旧 ClickHouse 发货金额教程依赖同版内容一致，本轮补足假设不成立时的业务门禁。对照 [ClickHouse 官方仓库](https://github.com/ClickHouse/ClickHouse)、[ReplacingMergeTree 示例与语义](https://clickhouse.com/docs/reference/engines/table-engines/mergetree-family/replacingmergetree)及 [uniqExact](https://clickhouse.com/docs/reference/functions/aggregate-functions/uniqExact)。

**实测**　OpenAI 管理的 Linux x86_64 云电脑，ClickHouse Server 22.8.5.29，Python 3，回环 HTTP。两次运行 `sh labs/clickhouse-versioned-shipments/verify-amount.sh`。无输入不报 0，明确有效零元报 0；同值重投后 2,300 分；同版两个金额和真实零元对取消两类冲突均让金额为 NULL。实际 `OPTIMIZE ... FINAL` 后，替换引擎丢掉同版差异，追加引擎仍能识别两键。核准更高版本后当前总额 2,400 分，保留历史冲突。目录 55 个场景、814 个案例，Skill 格式与发现正反对照通过，未触发模型。

**范围与清理**　单机场景，合成数据，无 CDC、生产输入完整性、分布式性能或正式发布。临时压缩包、静态程序与实例数据已清，进程退出，JAR 基线无变化，无 Docker 镜像或容器，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1dc33e0a5e0f694f7b66c0b056ad58a4cb235357)。

## 2026-12-18 11:00（北京时间）· 发货导入分片进度不多算

**选题**　同步 main，核对根 README、组件目录、场景、Skill 和近期提交。近期有 PostgreSQL 月台和 ClickHouse 金额对账；旧 JetStream KV 教程只验旧 revision 被拒绝、重读后合计，没有验证重放已提交分片。本轮补足同一 key 内的条件更新与回执。参考 [NATS KV](https://docs.nats.io/learn/key-value/)、[Python 官方示例](https://examples.nats.io/examples/kv/intro/python)和 [nats.py](https://github.com/nats-io/nats.py)。

**实测**　OpenAI 管理的 Linux x86_64 云电脑，真实 NATS Server 2.15.3 / nats-py 2.13.0。两次运行 `sh labs/nats-kv-cas/verify-progress.sh`：实际写入后在调用方模拟隐藏成功结果，重试 10 仍为 10；两个连接同读 10 产生一次真实 CAS 失败，重读加 2 和 3 后为 15。改摘要、外批和原回执重放不改变版本；文件存储正常停机再启动仍保留 3 份回执和 15。目录检查 55 个场景、815 个案例，Skill 格式和项目发现正反对照通过，未发起模型轮次。

**范围与清理**　单机、固定小批、合成回执；未运行实际 Excel 导入或 MySQL 联调，未验证真实丢包、强杀或集群。已清本轮 Broker、下载、依赖、数据与临时目录；JAR 基线不变，无 Docker 镜像，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/35797e817475adbe508d4a27ce1b8493506e61a1)。

## 2026-12-18 11:30（北京时间，Mac）· 会员重新同意后，旧名单能否发券

- 接续 10:30 的未发布草稿，保留同期 JetStream 分片进度更新。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/66db877cb1fe7a2354411322507b34e6358c1d0c)对照[按当前资格发券和冻结同意版本](scenarios/coupon-claim-quota.md#consent-generation)，补齐[运行命令、查账 SQL 与原始结果](../labs/mysql-coupon-claim-quota/README.md#consent-generation)。退出即终止原报名时用新批次，允许按当前状态发放时可沿用原路径。
- macOS 26.5 arm64、JDK 21.0.5、Python 3.13.7、PyMySQL 1.1.2、RoaringBitmap 1.6.29、MySQL 8.0.46 InnoDB 回环 TLS。最终版两次联调一致。冻结版本 1 对当前 3、旧读视图 3 等锁后对当前 5 均拒发。回滚、提交前断连、重投和跨批争锁符合预期。旧批 10 查回的券实际由 13 发出。查账确认两名会员各一张，候选改写、删除及策略降级被拒。只有同意切换推进版本，清除退款标志后旧批可重新符合资格。仅同库合成数据，需限制批次写权限，未验外部同步、旧库迁移、灾备回退或真实发券服务。
- 原配额、有效期、当前资格和三项位图回归通过，八个错误副本均触发预期断言。根工程首次下载依赖超时，复用已校验的本地依赖副本后 11 通过、3 跳过。Skill 格式与链接、55 个场景和 822 条标注通过，六问命中，外部授权尚未同步保留缺口，另查 11 条旧线索。未安装或调用客户端 Skill。
- 本轮测试进程已退出，隔离实例、发行包、JAR、构建目录、反例和独立依赖已清理。Docker 仅清点，原草稿和检查点保留。

## 2026-12-18 12:00（北京时间）· 报价等库存锁跨截止

**选题**　同步 main，核对根 README、组件目录、场景、Skill 和近期提交。最近有定向发券、JetStream 和 ClickHouse，购物车报价教程验证了数量版本，但未覆盖报价仍有效时点下单、等锁过程中到期。按 MySQL 主栈补足接入。对照 [UTC_TIMESTAMP 与语句时间](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)、[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)和[官方 InnoDB 用例](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/suite/innodb/t/innodb.test)。

**实测**　OpenAI 管理的 Linux x86_64 云端，MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、回环 TCP/TLS。两次运行 `sh labs/mysql-cart-quote-revision/verify.sh`（独立下载及复用本轮已校验包），原购物车版本回归通过。用系统表观察购物车与库存真实锁等待：报价有效时阻塞，数据库越过期限才解锁，两单都拒绝，库存仍 5、累计 3 单。旧同键在报价到期且 SKU 锁占用时还能复用原单；新报价确认后才扣至 4。Skill 核对 55 个场景、823 个案例，格式与发现正反对照通过，不含模型调用。

**范围与清理**　单 SKU、扣减前受理时间，不宣称 COMMIT 一定早于截止或已验多 SKU、调价、支付、真实断线。两组临时依赖与实例已清理；JAR 基线无变化，无 Docker 镜像或容器，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6770bd330614b70e6af1fab7a955ae3c4aaddfa5)。

## 2026-12-18 12:00（北京时间，Mac）· 排行榜审批后中断与删榜恢复

- 旧示例依赖上游冻结榜和内存中的批准内容。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/caf7b44cc89824e808647fbf05c2328f11a0c2b4)补齐[按流水封榜及审批后恢复](scenarios/leaderboard-award-cutoff.md#durable-closure)，从[运行命令与查账结果](../labs/valkey-warehouse-leaderboard-ties/README.md#durable-closure)反查资格。保留同期结算报价等待锁时过期的修复。
- macOS 26.5 arm64、Apple clang 21、Python 3.13.7。Redis 7.4.12、Valkey 8.1.12 分别联调 SQLite 3.50.4。重编译和复用二进制结果一致。缺第 6 条却多第 9 条、总分相同也拒绝封榜，迟到加分、无审批、同人数换人均被拦截。封榜、建缓存、审批、首行和提交后分别退出进程。恢复后第一期并列六人、第二期固定五席，两期 11 条资格。单机合成数据，每期限 100 名参与者和 1000 条流水，未验外部鉴权、真实发奖、上游同时漏报或集群。
- 修复缺号异常留下未读游标导致补录提交阻塞的问题，补等量替换验证。两引擎原例、确认回归、文档 Python 与 SQL 通过，十份错误副本触发预期失败。根工程 11 通过 3 跳过。Skill 格式、链接、55 场景及 831 条标注通过，七问命中，一问保留缺口，另查 15 条旧线索。未安装或调用客户端 Skill。
- 测试进程已退出，本轮临时库、引擎源码和二进制、反例、Maven 独立依赖和构建目录已清理。Docker 只清点，未操作已有资源。

## 2026-12-18 12:30（北京时间，Mac）· 排行榜积分部分到账后续发

- 上轮能重建入围名单，仍缺逐人到账凭证。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a619ca39ba12d279dae4f69aec756f38e5c199ec)将[已发布的排行榜资格](scenarios/leaderboard-award-cutoff.md#points-wallet)接入独立 PostgreSQL 积分库。[命令、核账 SQL 和输出](../labs/valkey-warehouse-leaderboard-ties/README.md#points-wallet)覆盖发放前后及失败恢复。
- macOS 26.5 arm64、Python 3.13.7。Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8 与 psycopg 3.3.2 两次真实联调结果一致。写流水和改余额后分别退出均未提交。第三人提交后退出保留 300 分，两条连接争第四席，观察到数据库锁等待，合计只补 300 分。第二期固定五席，最后一笔提交后退出，重跑新增 0 笔。两期 11 笔共 1100 分。
- 同人数同总分换人、错分、缺流水及方案变化均拦截。另复现对账后异人抢先占位的唯一约束异常，修正为同时处理两种唯一冲突并核对原记录。实测范围限合成名单与零初始余额的奖励专户，未验消费、第三方发奖、提交回包丢失或两库同时回档。
- Redis 与 Valkey 8.1.12 原有资格流程回归通过，Valkey 未联调积分库。根工程 11 通过、3 跳过。Skill 格式、链接、55 场景和 839 条标注检查通过。七问命中，一问明确缺口，抽查 19 条旧线索。未安装或调用客户端 Skill。
- 测试进程已退出，临时库、程序、异常副本、独立依赖和构建目录已清理。Docker 仅清点，未改动其他资源。

## 2026-12-18 13:00（北京时间）· 公开商品缓存锁超时回源不填充

**选题**　同步 main，核对根 README、组件目录、场景与近期提交。近期是 MySQL、排行榜和 JetStream，NGINX 旧缓存锁示例只验正常等待。补足热门商品等待预算用尽后的真实回源、填充与价格边界。参考 [官方模块文档](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_cache_lock_timeout)、[官方实现](https://github.com/nginx/nginx/blob/release-1.28.0/src/http/ngx_http_file_cache.c)及[上游回归](https://github.com/nginx/nginx-tests/blob/master/proxy_cache_lock.t)。

**实测**　OpenAI 管理的 Debian 13 Linux x86_64，NGINX 1.28.0 官方源码 481d28c 构建，Python 3 回环源站。两次运行 `python3 -B labs/nginx-product-cache-lock/verify_timeout.py --nginx /path/to/nginx` 和原开关回归。首请求读 ¥199 后暂停，后两次等锁超时都读 ¥219 MISS、不填缓存。原请求完成后下次 HIT ¥199，总计 3 次回源；原回归关锁 8 次回源、开锁 1 次。Skill 的 55 场景、840 案例、格式和原生发现正反对照通过，未发起模型轮次。

**范围与清理**　合成公开商品、单网关；未验证锁年龄到期、真实业务发布、多实例负载或会员价。临时代理/源站、缓存、源码和构建均清理；JAR 基线不变，无 Docker 镜像，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bbf35c9f1ce1de55eaba6c71d9e5aafc7fa9a318)。

## 2026-12-18 13:00（北京时间，Mac）· 订单名单失效与工单误关

- 原固定名单接收端记录告警结束，动态名单失效却可能让仍离线的实例先收到恢复通知。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/71dd3d2abb0600c03508da425e5fea9faf894e4a)为[动态名单工单](scenarios/order-service-monitoring.md#roster-ticket)增加独立复核，提供[查询、接入和结果](../labs/alertmanager-webhook/README.md#roster-ticket)。保留同期 NGINX 缓存锁更新。
- macOS 26.5 arm64、Python 3.13.7、Prometheus 3.16.0、Alertmanager 0.35.0、SQLite 3.50.4。三次联调保留两个原始两分钟等待。B 仍消失时收到恢复，名单未知还在等待，工单保留。最终用例另核对批准端改报 C、批准移除 B 和恢复名单后 B 报 503 均不结单。B 重新抓取成功才关一次，凭据与原始 up 样本时间一致。
- 固定样本复现先比较再提取时间会把 180 秒改成 240 秒，修正后六组规则与原双源抓取通过。固定名单 500 重发和复发通过。构造消息、查询及时间的 7 项新测试、4 项原测试通过，9 个错误副本按预期失败。名单与指标来源为合成数据，未验证真实控制面、跨集群身份、外部工单、短信或订单交易。
- 根工程 11 通过、3 跳过。Skill 格式、链接、55 场景和 848 条标注检查通过。七问命中，一问保留缺口，另查 18 条已有线索。未安装或调用客户端 Skill。进程已退出，本轮临时库、程序、反例、独立依赖与构建目录已清理。Docker 仅清点。

## 2026-12-18 13:30（北京时间，Mac）· 更正注册日后复核 D30

- **选题**　近期已覆盖商品缓存和订单监控。原留存例程可复查访问补交，注册名单却只有一版，解释不了每日新增和回访文件都没变、留存却改变的情况。补入[注册快照换版](scenarios/signup-cohort-retention.md#signup-version)，见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b8470073c0bcceb5e4583d4783b4e87aa7ac961c)与[命令、SQL 和输出](../labs/duckdb-cohort-retention/README.md#signup-version)。
- **业务实测**　macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4，运行 `sh labs/duckdb-cohort-retention/verify.sh`。两人互换注册日，五份相同访问文件下 D30 从 2/2 变为 0/2。少一端时从 1/1 变为 0/1。撤人、补人后只取新观察日，得到 1/3。验证同号竞争、事务中另交新版、提交前后进程退出重开、源表少行阻止新发布且原号仍可读。
- **回归与边界**　原四组脚本通过。另用旧代码建库并用新版读、重试和发布固定名单报表，未做迁移。十份分别削弱校验或选版逻辑的临时副本均触发断言。JDK 21 Maven 14 项中 11 通过、3 跳过。数据为合成全量，未接真实上游或 BI，未验跨进程并发写。
- **Skill**　格式、链接及目录检查通过（55 场景、854 用例）。按检索流程核对五种注册变更问法，均可定位脚本和证据。无映射自动识别跨端会员无匹配。抽查既有留存、首付日报、订单超时和订单监控，未安装或调用客户端。
- **清理**　测试进程已退出，临时库、Parquet、对照副本、构建产物和隔离依赖已清理。未创建 Docker 资源。独立检出待远端确认后清理。

## 2026-12-18 14:00（北京时间）· 发货库备份与交接清单用同一快照

**选题**　同步 main，核对根 README、组件目录、场景与近期提交。近期已有 DuckDB 留存、Prometheus 与 NGINX；旧 SQLite 备份只验证 WAL 的已提交可见性，未覆盖逐页备份时用户更换同金额运单导致清单错版。对照 [SQLite Backup C 示例](https://www.sqlite.org/backup.html)、[备份步进](https://www.sqlite.org/c3ref/backup_finish.html)、[WAL 快照隔离](https://www.sqlite.org/isolation.html)和[官方源码测试](https://github.com/sqlite/sqlite/blob/master/test/backup.test)。

**实测**　OpenAI 管理的 Debian 13 x86_64 云端，CPython 3.12.16、SQLite 3.55.0。最终两次执行 `python3 -B -m unittest discover -s labs/sqlite-online-shipment-backup -v` 各 6 例通过。独立连接在备份进行中将 000042 改为 000088；两版均为 2 张、200 分且可打开。未固定备份拿了第 8 版，固定读快照保留第 7 版，逐行摘要能检出差异。旧版新请求拒绝，新版允许；模拟中断不留候选且旧文件不覆盖。Skill 核对 55 场景、855 案例，格式及项目发现正反对照通过，未发起模型轮次。

**范围与清理**　单机 SQLite 与合成数据，未验证 MySQL、对象存储、整机掉电、长读压力或正式发布。临时 SQLite 主文件、WAL 与候选备份已退出并移除；JAR 基线不变，无 Docker 镜像或容器，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dffe21864ccc08a8f522ad708a9025cead6e9133)。

## 2026-12-18 14:30（北京时间，Mac）· 零分退件验收和最后一分钱

- **选题与入口**　近期已覆盖发货备份和留存复核。已有 H2 验收方案，MySQL 按件入口此前只拒绝零分。[本次示例](https://github.com/mengxiangsama/middleware-component-lab/commit/61cb70a2790a4b1d86dc63609dc25389d336be2a)补齐[同库退件验收与末件结算](scenarios/partial-refund-budget.md#mysql-zero-return)。默认仍拒绝零分，允许时走独立退件表，原付款锁下核对现金与件数。见[命令、审计 SQL 及输出](../labs/mysql-partial-refund-budget/README.md#mysql-zero-return)。
- **修复**　在 `python -O` 子进程重现原结算 SQL 被断言优化掉，返回 `applied` 后另一连接仍见 `HELD`，占用/已退为 1000/0 分。将 SQL 移出断言并显式检查更新行数后，读到 `SUCCEEDED` 和 999/1 分。重复确认没有多记。
- **实测与回归**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13 InnoDB 回环 TLS。两次运行 `sh labs/mysql-partial-refund-budget/verify-zero.sh` 均通过。覆盖拒收重申、旧回执、验收回滚、两连接争锁、跨付款凭证冲突、现金同号派发拦截、余额不足后重试。三件一分先收两件，现金申请与派发任务均为零，末件结算一分。原付款预算、按件分摊和派发恢复通过。独立重跑文档片段，重试取回同号。三份分别漏计已收件数、放宽凭证唯一性和取消现金拦截的副本均触发断言。JDK 21 Maven 回归 11 通过、3 跳过。
- **检索与边界**　Skill 格式、链接与目录检查通过（55 场景、862 用例）。六种问法找到示例和证据，真实仓储验签及跨申请拆收均无匹配。抽查 H2、退款回包丢失、订单、注册留存。未安装或调用客户端。仓储与渠道回执为合成输入，未验真实到账、旧库迁移、跨库交付或旧版 Linux 8.0.46 运行包。
- **清理**　九个一次性容器及其网络、临时数据、构建产物、测试副本与隔离依赖均已清理。Docker 清单恢复到基线。独立检出待远端核实后清理。

## 2026-12-18 15:00（北京时间）· 购物车不同 SKU 的 WATCH 冲突

**选题**　同步 main，核对根 README、组件目录、场景和近期提交。近期有 MySQL 零分退件、SQLite 备份、DuckDB 留存；旧 Redis 预留例聚焦身份与版本。补足不同商品修改也互相中断的取舍，保留同 Hash 的 Lua 方案。参考 [Redis 事务/WATCH](https://redis.io/docs/latest/develop/using-commands/transactions/)、[SET](https://redis.io/docs/latest/commands/set/)和[官方事务测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/multi.t)。

**实测**　OpenAI 管理的 Debian 13 Linux x86_64 云端，官方 Redis 7.4.12、redis-py 5.2.1。两次 `python3 -B labs/redis-cart-hold-identity/verify_watch.py /path/to/redis-server` 通过，并复跑原 Lua 身份/版本回归。同 Hash 改 B 时 A 被拒、数量仍 1；按 SKU 分键后 A=2、B=3，原期限不变。同一商品竞争仍拒绝旧更新；强制旧预留期满并建新预留，原事务和迟到重放不改新值、期限。Skill 55 场景、863 案例及格式、正反发现通过，未发起模型调用。

**验证与清理**　同机两独立连接，合成购物车，不验库存扣减、多键事务、主从、集群或真实断网。两轮专用实例已退出，删除临时构建、驱动和目录；无 Docker 镜像，JAR 基线无变化，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b2fa8fe615110c212ed983d748a3d9be9aa00dc1)。

## 2026-12-18 15:00（北京时间，Mac）· 查充电宝套装时也找齐移动电源组合装

- **选题**　近期覆盖退款、备份和留存。原商品搜索能展开名称，包装也换了叫法时仍会漏搜。若把包装扩展到整个类目，又会误中充电器 Kit。本轮补入[限定商品的包装别名](scenarios/product-title-search.md#product-package-aliases)，见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/69b0b65a97775e350deed421e15d80eb4e5117ab)及[接入和输出](../labs/lucene-query-synonyms/README.md#product-package-aliases)。
- **实测**　macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Lucene 10.6.0。运行 `./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test`，10 项通过。20 件合成商品，九种问法各自命中数从原词 1 件、仅换名称 3 件增至同样 9 件。对照中「快充充电器套装」误中两件，限定后只有 `charger`。核对词项间隔、连续英文、夹词、跨类目、精确 SKU 和同号争用。在独立副本中运行文档片段，撤回包装、再撤回商品后新查询为 3、1 件，旧查询仍为 9 件。
- **回归与边界**　原单组和英文共 5 项，新组合 5 项，完整套件连续两次通过。7 份分别改错的副本均触发测试失败。SmartCN 分词切换另跑通过，未做联合切换。根项目 Maven 回归 11 通过、3 跳过。仅单进程、固定内存索引，要求所有组合等价。未验跨机恢复、真实召回率、排序或品牌词典消歧。
- **检索与并发整合**　快进保留同期购物车 WATCH 改动，重新运行 Lucene 套件和目录检查。Skill 格式、链接及 55 场景、872 条标注通过。七种问法和独立只读检索演练定位商品方案与证据。多机恢复、三组消歧和转化率无匹配。复查购物车、既有别名、订单、退款及留存。未安装或调用客户端。
- **清理**　测试进程退出，两处构建目录、私有依赖、临时索引、分词探查和测试副本已清理。未创建或清除 Docker 资源。独立检出和整合补丁待远端核实后清理。

## 2026-12-18 16:00（北京时间）· Java 报表锁只由一个通道管理

**选题**　同步 main 后核对根文档、组件目录、场景、Skill 和近期提交。近期 Redis、Lucene 与 SQLite 已有更新；JDK 发货对账只验正常线程/进程互斥，未验诊断误开锁文件后对本机互斥的影响。对照 [JDK FileLock](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/channels/FileLock.html)、[OpenJDK Unix 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/unix/native/libnio/ch/FileDispatcherImpl.c)与 [OpenJDK FileChannel 测试目录](https://github.com/openjdk/jdk21u/tree/master/test/jdk/java/nio/channels/FileChannel)。

**实测**　OpenAI 管理的 Debian 13 x86_64、OpenJDK 21.0.13.1、tmpfs 临时目录。两次运行 `java -Djava.io.tmpdir=<临时目录> labs/jdk-filelock-shipment-report/Verify.java`。唯一通道时，第二 JVM 忙、报表未创建，释放后才写出两张单共 7 件。关闭同 JVM 另开的只读通道后，原通道仍开、isValid=true，但第二 JVM 提前锁定并写出 7 件。原回归通过；目录 55 场景、873 案例，Skill 格式及发现正反对照通过，未发起模型调用。

**范围与清理**　两真实 JVM，合成发货数据；未验证 NFS、跨主机、掉电或正式报表发布。测试文件及临时目录已清，子进程退出；JAR 基线不变，无镜像、容器和共享缓存变更。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48765ef8d512d164fe25cdded4573515904589fe)。

## 2026-12-18 16:30 北京时间 · PostgreSQL 多商品超时关单

- 原 PostgreSQL 例只覆盖每单一个 SKU。两单商品顺序相反、同品拆行时，逐行照单归还可能交叉等待，直接连接更新可能少还。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7b2362d08d5b7017ff50ba00f7ff5bd3c9c0d555)把[多商品关单](scenarios/order-unpaid-timeout.md#pg-multi-sku)接到原分页器，先条件关单，按本单 SKU 求和并统一顺序更新，明细数不符整单回滚。
- macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。运行 `sh labs/postgres-order-timeout-close/verify.sh --multi`，默认下载和预取依赖结果一致。[输出与恢复步骤](../labs/postgres-order-timeout-close/README.md#multi-sku)记录两单并发加一次重复触发，库存从 10/20 到 18/25，另一单第二件锁超时仍为 18/25，补扫后 20/28。付款先提交没有释放，缺行修复后才到 24/33。仅同库合成预留，未测真实扣款、跨库、自动死锁重试和吞吐。
- 回归通过单 SKU、`--paging` 和接入片段。临时副本改为逆序取锁、按最大值归还或跳过缺行检查，三次均被断言拦住。根项目 Maven verify 共 14 项，通过 11、跳过 3。
- Skill 格式、链接及目录通过，55 个场景、877 个标注案例。按业务问题检索到事务、命令和证据，前百单锁超时指向单 SKU 续扫，已付款退一件指向部分退款。未安装或调用客户端。
- 测试进程已退出，临时实例、数据、发行包、构建产物和对照副本已清理。未用 Docker 启动测试或修改其资源。

## 2026-12-18 17:00（北京时间）· 物流费用先验分位再出账

**选题**　同步 main，核对根 README、组件目录、场景、Skill 及近期提交。近期是 PostgreSQL 关单、文件锁与 Lucene；旧 JSON_TABLE 教程演示对象类型转换报错，尚未核对小数过精度仅警告而继续汇总。补足 MySQL 8.0 运费核对。依据 [JSON_TABLE](https://dev.mysql.com/doc/refman/8.0/en/json-table-functions.html)、[JSON 类型函数](https://dev.mysql.com/doc/refman/8.0/en/json-attribute-functions.html)及 [MySQL 8.0.46 官方源码与测试](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/mysql-test/suite/json)。

**实测**　OpenAI 管理的 Linux x86_64 云电脑，MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、回环 TLS。两次执行 `sh labs/mysql-json-table-shipment-fees/verify-exact.sh`。即使 SQL 严格模式加 ERROR ON ERROR，直接转 12.345 与 −0.25 仍给总数 12.10 和 1265 警告。门禁改为先判断保存后的类型、分位及范围：次分坏单总额 NULL，正常 12.30−0.25 得 12.05，临近金额上限的差额 0.01。在 10 批数据中区分有效 0、显式空数组、坏形状、缺失、null、错类型及超范围。Skill 55 场景、878 案例，格式与原生项目发现正反对照通过，未发起模型轮次。

**范围与清理**　单币种、合成批次，未验证原始报文的规范化前格式、供应商接口、跨币种或通知去重。临时 MySQL 实例和下载依赖已移除，JAR 基线不变，无 Docker 镜像或容器，未触碰共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/03672233e16fc696deacac0d8782b4b73cb61751)。

## 2026-12-18 17:00 北京时间 · 商品库存物化视图漏写后如何恢复

- 原例保留了库存事件，但没有验证目标写失败后的处理。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/34312e61ab61dd08e70a2f1c8555c06aa4937827)新增[逐片核对与补写](scenarios/clickhouse-product-current-version.md#projection-repair)，只在原片补缺失或落后的当前行。覆盖下架、重复事件、跨片同版争议和部分成功后的重试。
- macOS 26.5 arm64、CPython 3.13.7、Docker Desktop 27.3.1、ClickHouse 22.8.21.38 两个单副本分片。运行 `python3 -B labs/clickhouse-distributed-product-final/verify_container.py --repair`，见[故障与核对输出](../labs/clickhouse-distributed-product-final/README.md#projection-repair)。目标表约束报 469 后，原始事件算出 16 件，目标表仍为 24 件。先修左片后合计都是 16，右片却多算 6 件又漏报 6 件。重试只补右片两行，再跑零行。新事件合计 17，物理合并后两片各从 5 行变为 3 行，下架未失效。
- 停写、输入完整、单修复者为前提。七组异常在写入前被拦住。未验证在线并发修复、实际 DTS、跨片原子提交或副本切换。原容器示例、独立导入及文档片段通过，未复跑 Linux 原生停片实验。根项目 Maven verify 共 14 项，11 通过、3 跳过。
- 保留并发提交的 MySQL 运费精度改动，重新运行两片实验和目录检查。Skill 格式及链接通过，55 场景、885 个标注案例。检索演练能区分报表漏写、页面旧缓存与原始事件丢失，在线跨片原子修复标为缺口。未安装或调用客户端。
- 已核对并移除 8 个隔离容器及临时数据，Docker 镜像、容器、网络和卷清单与原基线一致。私有构建目录、JAR 和临时副本已清理。

## 2026-12-18 17:30 北京时间 · 快递复查回执发送前中断

- 原例能补绑已发布的回执，计划已提交但消息还没发出时缺少接手流程。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b20f8edabbab3021b08e0e1a691985121a8c08ce)补上[按原票、原始字节和原流位置恢复](scenarios/carrier-create-unknown.md#saved-before-send)。同一位置被其他票占用、原件被清理或流重建时暂停核查。
- 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、NATS Server 2.15.3、nats-py 2.13.0 运行 `python3 -B labs/python-carrier-create-unknown/verify_resume.py "$(command -v nats-server)"`。三次直接运行和临时安装复跑均通过，见[命令与关键输出](../labs/python-carrier-create-unknown/README.md#saved-before-send)。强停发送进程并正常重启单节点文件流，两个进程都读到末序号 0，一个发布成功，一个收到 10071。最终一条消息、一份收件，确认位置从 0 到 1。第二条绑定回滚后只补绑。另用 NoAck 流触发真实发布超时，回查原位后绑定。
- 适用前提是原文和计划已保存、物理流和主题不复用。承运响应为合成数据。未接真实承运商，未验证网络丢包、掉电、跨机或旧库迁移。回归覆盖创建请求中断、发布确认丢失、流换代、收件重投和坏回执隔离。文档调用片段通过，根项目 Maven verify 通过 11 项、跳过 3 项。
- Skill 格式、链接与目录检查通过，55 个场景、892 个标注问题。独立检索演练区分回执发送前退出、创建运单中断和原件未保存。未安装或调用客户端 Skill。
- 本轮测试进程已退出。临时文件流、SQLite 库、专用发行包、依赖副本和构建产物已移除，Docker 资源清单与基线一致。

## 2026-12-18 18:00（北京时间）· etcd 打包台在线租约与换班

- 选题：同步 main 后检查首页、组件目录、Skill、近期提交与配额场景。MySQL 管的是持久配额，现有 etcd 实验覆盖修订、Watch 和审批；近期较少覆盖在线键的租约归属。补打包台更新参数后脱离租约和换班误删，不重复 ClickHouse 库存或物流回执教程。核对 [官方 API](https://etcd.io/docs/v3.6/learning/api/)、[v3.6.8 RPC](https://github.com/etcd-io/etcd/blob/v3.6.8/api/etcdserverpb/rpc.proto)与[官方 KV 示例](https://github.com/etcd-io/etcd/blob/v3.6.8/client/v3/example_kv_test.go)。
- 实测：OpenAI 云电脑 Debian 13.7 x86_64 / CPython 3.12.16 / etcd 3.6.8 官方 Linux amd64，SHA-256 `cf9cfe91a4856cb90eed9c99e6aee4b708db2c7888b88a6f116281f04b0ea693`。运行 `ETCD_BIN=/path/to/etcd python3 -B labs/etcd-packing-station-lease/verify.py` 两次均通过。裸 PUT 让 A 脱离租约；正确换班后撤销 A 和落选 C 均保留 B，A 即使重读 B 的修订也写删失败；撤销 B 和自然到期 D 均清掉在线键，持久配额保留 12。既有 ModRevision 示例通过。仅验单节点回环，无真实派单、续约线程或跨库联调。
- 检索和清理：catalog 55 场景、893 用例；Skill 元数据和项目有／无发现对照均通过，未调用模型。退出独立进程，移除本轮临时数据、官方压缩包、二进制和发现目录。JAR 基线无差异，Docker 不可用、无容器镜像下载，不碰共享缓存、不做 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5d0e677515cba700e71899ebd7aaf81063b00762)。

## 2026-12-18 18:00 北京时间 · 公开商品新价命中后又回旧价

- 已有实验覆盖等锁超时，未解释新价已经 HIT 后为何又命中旧价。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2734067083477d313593286b716308dcdaeb5760)补上[锁龄到期、同键重载与按版隔离](scenarios/box-list-price-view.md#public-cache-lock-age)。同一 URL 下，网关把可信版本同时用于缓存键和回源请求，源站须能按版本读取报价。
- macOS 26.5 arm64、Apple clang 21.0.0、官方 NGINX 1.28.0、Python 3.13.7 回环源站。运行 `python3 -B labs/nginx-product-cache-lock/verify_age.py --nginx /path/to/nginx`。三组均先 HIT ¥219，再放行 ¥199 的慢请求。实时共键、重载共键最终均 HIT ¥199，按版分键仍 HIT ¥219，每组回源两次。另将[文档配置](../labs/nginx-product-cache-lock/README.md#lock-age)放入模板实跑，访客传 999 和 123，源站只读一次第 18 版。
- 修复旧超时脚本在 Python 优化模式下只发一次请求仍显示通过的问题。复测 `-O` 发 4 次，3 次回源。开关锁、内部 URI 选版和文档命令回归通过，根项目 Maven verify 通过 11 项、跳过 3 项。只测单网关受控重载，旧请求仍拿到旧价，未测多网关、真实发布、会员价与 CDN。
- Skill 格式、链接及目录检查通过，55 个场景、898 个标注问题。独立检索演练区分等锁超时与新价回退，跨网关全局单次回源仍为缺口。抽查并发合入的打包台租约场景通过。未安装或调用客户端 Skill。
- 本轮进程已退出，临时缓存、源码副本、二进制、依赖副本与构建产物已移除。Docker 仅查清单，网络 ID 有变化，未操作任何 Docker 资源。

## 2026-12-18 18:30 北京时间 · 售后单一起受理，子退款结果各不相同

- 原合并流程只有一个整单终态，逐行申请又可能只占到部分额度。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5711ea220b1132f0c3c8a7b14c28ff42f1c6d84a)补上[同一付款整单冻结、按子退款号分笔核账](scenarios/partial-refund-budget.md#h2-split)。每行正额，能独立确认终态才适用。
- macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库运行 `sh labs/h2-refund-pending-line/verify.sh --split`，见[调用、SQL 和输出](../labs/h2-refund-pending-line/README.md#split-refund)。甲成功 600 分，乙未知保留 200 分，丙明确失败释放 200 分。重开后乙按原号确认，丙另批 C2，旧失败回执没清掉新申请。历史 1 分加原单 800 分与 C2 的 200 分，正好等于实付 1001 分，再退 1 分被拒。
- 子号重复触发 23505 后两行都回滚。甲写入失败 23513 后，两条补账连接实际等锁，仅一笔生效。另验同额错号、混用整单和分笔入口、迟到冲突及逆序重放。回执与审批为合成输入，未接真实支付或跨库补偿。原有七种模式回归通过，强停与提交断线只覆盖原单行流程。根项目 Maven verify 通过 11 项、跳过 3 项。
- 另从文档提取建数 SQL、Java 片段和查询实跑，重开读回三种状态。Skill 格式和链接检查通过，目录覆盖 55 个场景、904 个标注问题。独立检索找到分笔方案，累计额推断成功行及跨库自动补偿仍是缺口。未安装或调用客户端 Skill。
- 测试进程已退出，临时库、JAR、依赖副本及编译产物已清理。Docker 只读盘点，网络 ID 有变化，未改动任何 Docker 资源。

## 2026-12-18 19:00（北京时间）· Restic 月结备份缺回执不封账

- 选题：同步 main 后查首页、组件目录、场景与近期提交，MySQL/H2 已有核账与回执，Restic 较少覆盖部分成功，现有教程侧重历史恢复和保留预览。补备份退出码与业务清单门禁。参考 [备份文档](https://restic.readthedocs.io/en/stable/040_backup.html)、[恢复示例](https://restic.readthedocs.io/en/stable/050_restore.html)及 [v0.20.0 实现](https://github.com/restic/restic/blob/v0.20.0/cmd/restic/cmd_backup.go)。
- 实测：OpenAI 云电脑 Debian 13.7 x86_64、CPython 3.12.16 普通用户，Restic 0.20.0 官方 amd64（发布 SHA-256 `0ccd9fa7885074a24603b051e01bf9bd8b5e45d6a1791e9d9887e9e9372107f7`）。两次运行 `python3 -B labs/restic-freight-close-gate/verify.py /path/to/restic` 通过。权限错误退出 3 仍产生 ID，latest 读到 ¥13.45 无回执，仓库 check 通过；直接缺文件退出 0，恢复后清单仍拒绝，旧 ¥11.20 不变；补齐后按 ID 核对两文件并转为通过。历史恢复用例通过。仅真实本地仓库，无远端、并发发布、实际供应商或删除试验。
- 检索和清理：catalog 55 场景、905 用例；Skill 元数据和项目发现有／无对照通过，未调用模型。已清本轮临时本地仓库、恢复文件、Restic 下载包、校验清单和二进制；JAR 基线无差异，Docker 不可用、无镜像，无共享缓存删除或 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a4ddf1bca189d079454b4e2a41fc688b0484078a)。

## 2026-12-18 19:00 北京时间 · 发货 CSV 总数对了，运单与仓库却对不上

- 原实验能识别解析错误与总量不足，仍会接受 4 票 11 件中的换单、错仓和件数互换。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/30ee4ceb46c2bca09fd160856e0b0824fbc1c421)把[逐票核对与失败恢复](scenarios/shipment-file-import.md#csv-manifest)接入发货文件场景。用独立出库清单对照文本运单号、件数、仓库和出现次数。
- macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0 文件库。运行 `python3 -B labs/duckdb-shipment-csv-rejects/verify_manifest.py`，见[安装、最小调用和关键输出](../labs/duckdb-shipment-csv-rejects/README.md#csv-manifest)。换号缺 1 多 1，等件数调仓或两票对调数量均缺 2 多 2。写入后另一连接仍读旧版，回滚重开保留 1 票 1 件。修正后新版 4 票 11 件，同版换序不增行，同版改清单与旧版迟交被拒。
- 普通模式、Python 优化模式和独立虚拟环境复跑新旧脚本，另实际执行文档调用，保留 000042 与 42 两个文本编号。根项目 Maven verify 通过 11 项，跳过 3 项。仅测合成 CSV、单账户、单发布者、非空全量快照。未验证真实供应商、并发发布或实际交运。
- Skill 格式、链接及目录检查通过，55 个场景、910 个标注问题。独立检索按 CSV 与 XLSX 分流，只有汇总不能证明逐票正确。未安装或调用客户端 Skill。
- 本轮测试进程已退出，临时 CSV、文件库、虚拟环境、依赖副本与构建产物均已清理。Docker 只读盘点，网络 ID 有变化，未操作任何 Docker 资源。

## 2026-12-18 19:30 北京时间 · 库存预留消息被裁剪，待处理为零仍有漏扣

- [原接管实验](scenarios/checkout-stock-reservation.md#worker-recovery)需要流里还有消息正文。未读即裁剪或根本没发出的申请无法靠接管找回。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a651a4d6888fee7b6791f435aac1b7a2f6d21abb)在[库存预留场景](scenarios/checkout-stock-reservation.md#trim-reconciliation)增加库存端先受理、流仅传预留号、按申请与回执差异补扫的路径。没有可信原单时无法仅凭流 ID 补扣。
- 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、Valkey 8.1.12 单节点运行 `sh labs/valkey-stream-stock-reclaim/verify.sh`，见[命令与实测证据](../labs/valkey-stream-stock-reclaim/README.md#trim-reconciliation)。一笔受理后发消息前强停，另外三条精确裁剪。接管仅报告两条删除 ID，待处理清零时库存库仍有三笔无回执。补扫第二笔写回执失败，该笔回滚，第一笔保留。解除故障后补两笔再扫为空，四笔全部重投后四个 SKU 仍各余 5 件，各一份回执。
- 补扫与迟到消费竞争只扣一次，补扫不代替消费者确认。回归覆盖提交前后强停、旧消费者迟到确认、缺货重试与冲突。文档 Python 和 SQL 片段实跑余量为 4。修复默认构建并行递归时出现的 `release.h` 编译失败后，两次全新源码构建和三次自备二进制运行均通过。根项目 Maven verify 通过 11 项、跳过 3 项。未验证真实订单交付、跨库原子性、多商品、取消、持续调度或集群切换。
- Skill 格式、链接和目录检查通过，55 个场景、916 个标注问题。独立检索演练命中裁剪后补扫的方案、示例与证据，区分原消息接管和只剩删除 ID 的情况。未安装或调用客户端 Skill。
- 测试进程已退出，临时实例、文件库、源码、构建产物与本轮依赖副本已清理。Docker 仅读取清单，镜像、容器和卷与基线一致，观察到一条网络 ID 变化，未干预。

## 2026-12-18 20:00（北京时间）· Spring 触发跨夏令时，MySQL 按仓日封账

- 选题：同步 main，读首页、类别、场景、Skill 和近期提交。cron-utils 现有教程偏方言与预览，Quartz 有停业日、补触发教程，近期较少覆盖 Spring 触发点与仓库业务日整合；继续优先用 MySQL 做封账。读 [Spring CronExpression](https://docs.spring.io/spring-framework/docs/5.3.31/javadoc-api/org/springframework/scheduling/support/CronExpression.html)、[官方测试](https://github.com/spring-projects/spring-framework/blob/v5.3.31/spring-context/src/test/java/org/springframework/scheduling/support/CronExpressionTests.java) 和 [InnoDB 文档](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html)。
- 实测：OpenAI 云电脑 Debian 13.7 x86_64，CPython 3.12.16/PyMySQL 1.1.2、JDK 21.0.13.1、Spring 5.3.31、Connector/J 8.4.0、MySQL 8.0.46 InnoDB。独立夹具两次复跑及 `sh labs/spring-mysql-daily-close-dst/verify.sh`（复用本轮已下载的 MySQL 包）均通过。秋季两个触发点对照 ¥26.90，正确仅 ¥13.45；春季 cron 漏日，补查 03:00 记 ¥11.20，提前不记，迟到重放不加，缺已确认输入无结果。未启动注解调度、多实例或联调实单。
- 检索及清理：catalog 55 场景、917 用例，Skill 元数据、发现开关和 shell 语法通过，未调用模型。临时 MySQL 实例、数据、四个独立 JAR 和下载、驱动目录均已清；工作树 JAR 基线无差异，无容器或镜像，不清共享缓存、不 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e7505be45a5f9de879759da9c0d8fa9bdc13b0d0)。

## 2026-12-18 20:00 北京时间 · 订单实例跨集群重名与滚动换址

- [原分环境方案](scenarios/order-service-monitoring.md#roster-environment)假定环境内名称唯一。生产东区的 `orders-a` 消失，西区同名实例却能抵消只按环境与实例名计算的缺口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/76866d7bdbcea679c67deb095c3540877907bcdb)增加[分集群核对](scenarios/order-service-monitoring.md#roster-cluster)，按环境和集群验证名单，按逻辑实例确认唯一的成功抓取地址。
- macOS 26.5 arm64、CPython 3.13.7、Prometheus 与 promtool 3.16.0，运行 `python3 -B labs/prometheus-rules/verify_cluster.py`，见[配置、排查查询与输出](../labs/prometheus-rules/README.md#roster-cluster)。真实回环抓取中，生产东区缺员与西区名单 503 分别满 120 秒触发，预发东区不告警。东区单地址 503、两地址一好一坏、两者都成功期间告警起点不变。仅剩一个成功地址才恢复。批准缩零后旧地址仍可见，已从确认名单移除。
- `PROMTOOL=promtool sh labs/prometheus-rules/verify.sh` 的 7 组规则测试通过。临时对照中，漏匹配集群、只统计成功地址和接受缺失地址标签均触发预期失败。原分环境回环实验通过。根项目 Maven verify 通过 11 项、跳过 3 项。业务端与名单均为合成输入，未验实际 Pod 身份、伸缩平台、接单或外部工单。允许同号多地址的场景需另设标准。
- 合入同期仓库日报夏令时方案后复查规则、Skill 格式、链接与目录，55 个场景、924 个标注问题通过。独立检索演练从两机房重名、换址和缩零定位到命令与证据。未安装或调用客户端 Skill。
- 回环进程退出，临时抓取数据、发行包、对照文件、构建产物和私有依赖已清理。Docker 仅读取清单，镜像、容器和卷与基线一致，一条网络 ID 发生变化，未干预。

## 2026-12-18 20:30 北京时间 · 午间检修占两位，跨时段的车还能约吗？

- 原[即时调容](scenarios/dock-slot-booking.md#capacity-resize)会检查所有未结束时段，无法单独表达一小时检修。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fa8460fa0cd70f13650edd2b454e871010edee67)补上[分时检修](scenarios/dock-slot-booking.md#maintenance-window)。车辆和检修共用月台行锁，按同一时刻的车辆数与停用数合计检查。检修固定占几个可互换的名额，未覆盖指定物理位置、真实门禁或存量迁移。
- macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`，见[接入与实测](../labs/postgres-dock-slot-exclusion/README.md#maintenance-window)。3 位月台已有一辆，午间停两位，跨段第二辆被拒，边界交接成功。文档片段在独立临时库运行，另一连接查到 11:30、12:00、13:00 余量为 2、0、1。
- 36 个时段共 108 次试写后回滚。观察 5 次预约、检修和降容争锁，另验超时后同号重试、改量冲突、迟到取消、拒改保留原计划和撤销后重放。旧版触发器仅计车辆，直接叠加检修表会接受 4 份占用。最终脚本对旧版、混版及停用的必要触发器均拒绝安装。原有回归关键输出一致，根项目 Maven verify 通过 11 项、跳过 3 项。
- Skill 文件格式、链接和目录检查通过，55 个场景、931 个标注问题。独立检索演练从午间检修和旧单重放定位到脚本与核账结果，区分共享名额和真实坞门调度。未安装或调用客户端 Skill。
- 本轮临时 PostgreSQL、测试进程、数据目录、驱动、JAR 与隔离构建产物均已清理。Docker 仅读取清单，镜像、容器和卷与基线一致，观察到一条网络 ID 变化，未干预。

## 2026-12-18 21:00（北京时间）· MySQL 报表命名锁与 HikariCP 归还

- 选题：同步 main，检查首页、组件、场景、Skill 和近期提交。已有 FileLock、ShedLock 和 HikariCP 未提交数据清理；命名锁属于数据库会话而非事务，现有示例未覆盖。参考 [MySQL 命名锁](https://dev.mysql.com/doc/refman/8.0/en/locking-functions.html)与 [HikariCP 7.1.0 连接归还源码](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/pool/ProxyConnection.java#L241-L269)。
- 实测：OpenAI 云 Debian 13.7 x86_64，JDK 21.0.13.1、CPython 3.12.16/PyMySQL 1.1.2、HikariCP 7.1.0、Connector/J 8.4.0、MySQL 8.0.46 InnoDB。夹具两次及 `sh labs/mysql-hikari-report-named-lock/verify.sh`（复用本轮 MySQL 下载）通过。回滚、提交、归还后持有会话号不变，独立连接拿锁返回 0；同会话重入且释放一次仍不足。正确失败路径同时回滚报表和释放锁，独立会话补跑仅产一行 1,250 分。未验证切主、代理、真实网络中断或外部报表交付。
- 检索和清理：55 场景、932 用例，Skill 元数据和发现有／无、shell 语法通过，未调模型。移除本轮服务、数据、四个下载的 JAR 和程序包；仓库 JAR 基线无差异，无 Docker 镜像、共享缓存更改或 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bd51a0f2d121742bcaa2a476fd4dd1df0e4e5955)。

## 2026-12-18 21:00 北京时间 · 商品和包装九种搭配里只批准三种互认

- [商品与包装组合](scenarios/product-title-search.md#product-package-aliases)要求所有搭配等价。实际只认可部分问法时，单换商品名也可能件数正确、货号错误。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9991f751de9159d58c4071caaa1c8d348eda2521)在[商品搜索](scenarios/product-title-search.md#selected-aliases)加入按类目和完整输入展开的清单，核对每句原始货号、合并结果及对照。
- macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Lucene 10.6.0，运行 `./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test`。见[接入、命令和实测](../labs/lucene-query-synonyms/README.md#selected-aliases)。20 件合成商品里搜「快充充电宝套装」，原词命中 0007，只替换商品名命中 0007、B1、C1，两组搭配展开命中九件，清单命中 0007、B2、C3。第 21 件保护套错分类时，旧查询直接查新目录多出 sleeve，重验拒绝切换。改正类目后保留 v2 和三件目标商品。
- 旧版 10 项、新增专项 5 项、完整 15 项均通过。覆盖同号竞争、输入复制、撤一条、停用和在途查询。独立副本实跑教程片段，五种故意破坏校验的改动均被测试发现。合入并发的发货报表更新后重跑 15 项和目录检查。根项目 Maven verify 通过 11 项、跳过 3 项。仅覆盖单 JVM 内存索引显式切换，未验自动刷新、重启恢复、跨机同步或线上排序。
- Skill 格式与链接通过，55 个场景、939 个标注问题。独立按业务问法找到清单、对照、切换示例及证据，区分跨机同步与单机选版。未安装或调用客户端 Skill。
- 测试进程已退出，临时副本、构建产物和本轮 Maven 依赖已清理。Docker 仅读取清单，镜像、容器和卷与基线一致，一条网络 ID 变化，未干预。

## 2026-12-18 21:30 北京时间 · 告警归档同名重建，新消息为什么已被确认？

- [按位置隔离坏告警](scenarios/order-unpaid-timeout.md#unidentified-alert)要求归档流名永不复用。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/62d79944e2fdf00d21a3c9dd700f8a1e485212fa)为[必须沿用原名的关单告警](scenarios/order-unpaid-timeout.md#archive-generation)补充预登记身份、分代存证及独立消费者。能换名仍优先换名。新入口要求消费者名不被重新分配，无法区分连创建时间与标签也相同的克隆。
- macOS 26.5 arm64、CPython 3.13.7、JetStream 2.15.3、nats-py 2.13.0、MySQL 8.0.46 InnoDB、PyMySQL 1.1.2，单节点回环联调。运行 `sh labs/nats-mysql-order-timeout/verify.sh --archive-generation`，见[断言、接入和核对 SQL](../labs/nats-mysql-order-timeout/README.md#archive-generation)。两代复用消费者名时，旧确认把新消费位置从 0 推到 1。分开后仍有一条待确认，直到新消费者完成。
- 两笔测试订单分别回滚两次，采集实际耗尽告警，和合成坏报文一起回放。旧键误用一条 RESOLVED，分代后相同位置分别保留 REVIEWING、OPEN。实测提交后同名重建、客户端中断、重投与损坏证据阻断。两张有效工单均未绑定订单。Broker 停机后独立补扫只关 11、13 号，各自两项库存从 7/11 回到 10/15 一次。未验集群、旧表迁移、真实支付、权限或数据库提交回包真实丢失。
- 两次验证包含一次重新下载并校验发行包。独立副本实跑接入片段和 SQL，五种故意改坏的实现均被拦截。原有六种模式回归通过，根项目 Maven verify 通过 11 项、跳过 3 项。Skill 格式与链接通过，55 个场景、946 个标注问题。独立检索区分告警归档、原到期流和快递回执，明确了未登记身份的反例条件。未安装或调用客户端 Skill。
- 实例和测试进程已退出，临时库、消息文件、下载副本、依赖和构建产物已清理。Docker 仅读取清单，镜像、容器和卷与基线一致，观察到一条网络 ID 变化，未干预。

## 2026-12-18 22:00（北京时间）· Redis 奖励交集不加分

- 选题：同步 main，读首页、组件、场景、Skill 和近期提交。奖励已有排名分界、同分与资格落库；近期 Redis/Valkey 示例更偏缓存和流，未验独立资格 Set 参与排名计分。参考 [ZINTER](https://redis.io/docs/latest/commands/zinter/)、[EVAL_RO](https://redis.io/docs/latest/commands/eval_ro/)和 [7.4.12 官方测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/type/zset.tcl)。
- 实测：OpenAI 云 Debian 13.7 x86_64、CPython 3.12.16、Redis 7.4.12 官方源码（SHA-256 `56588ee1648539556f2b6cf4e873e3734afbbe40fa952fec2fcd6b6d7dae2924`）。首次从顶层并行编译两个目标遇到链接缺对象，清理本轮源码树后改在 src 中一次构建成功。按教程命令真实回环复跑两次。默认 SUM 使 B 99→100 错入围；权重 1/0 后仅 A 100 入围，C 105 无资格仍排除。已封空名单可用，未封、错版、漏键拒绝；既有同分例通过。未验上游、集群、多写者或发奖。
- 检索及清理：55 场景、947 用例，Skill 元数据和项目发现有／无对照通过，未调用模型。临时 Redis 实例、源码、构建物、压缩包及临时日志均删除；JAR 基线无差异，无容器、镜像、共享缓存清理或 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8d563e2fa8e68ff491022551411b786fcf4d5b8f)。

## 2026-12-18 22:00 北京时间 · 批量复制 SKU，预览后有人改价怎么办？

- 原流程只确认编号映射，第二件商品从 9200 改成 8900 分时会按 8900 分复制。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3fe77a728b5823ed9cc4bf4202267c7620337a9c)为[必须核对预览内容的批量复制](scenarios/catalog-sku-copy-identity.md#reviewed-copy)增加服务端预览、修订记录和锁后确认，保留按最新值复制的入口。原启动脚本只接受 Linux，本次复用仓库已有 macOS arm64 发行包配置。
- macOS 26.5 arm64、Node.js 22.16.0、CPython 3.13.7、MySQL 8.0.46 InnoDB 回环 TCP/TLS、PyMySQL 1.1.2，运行 `sh labs/mysql-sku-copy/verify.sh --preview`。见[运行、SQL 与业务证据](../labs/mysql-sku-copy/README.md#reviewed-copy)。改价先提交则旧预览失效，目标 0 件。重新预览后确认先取得锁，双击一次 COPIED、一次 REPLAY，两个目标保留 7500、8900 分，源价随后到 9700 分。核对双方事务和连接，观察到五次锁等待。
- 价格改回、同号同值重建、条码改变和删除均拒绝。末项冲突与 1205 超时未留首件，解除阻塞后用原预览成功。提交后主动中断，删除源行仍能换连接查原回执。未测生产授权、在线升级、历史回档、真实链路断开、跨库或 Linux 上的新流程。
- 重新下载校验发行包及使用隔离副本均通过，原模式回归输出一致，独立复跑接入代码和核账 SQL。六种故意改坏的实现均未通过。合入并发排行榜更新后重跑两种模式。根项目 Maven verify 通过 11 项、跳过 3 项。Skill 文件格式与链接通过，55 个场景、955 个标注问题。独立检索区分复制、类目审批与列表定价，未安装或调用客户端 Skill。
- 测试进程已退出，临时库、发行包、隔离副本、依赖和构建产物已清理。Docker 仅读取清单，镜像、容器和卷与基线一致，观察到一条网络 ID 变化，未干预。

## 2026-12-18 22:30 北京时间 · 订单整行同步后仍显示未付，另一单消失

- [支付回调与对账场景](scenarios/payment-notify-idempotency.md#order-sync-replace)原来只处理普通更新。旧库用 REPLACE 写入已付订单后，新连接仍看到未付核查。新单占用另一张无核查记录的订单的交易号，原单消失，外键检查没有报错。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/17ed42f9d0ff1d0927cf2cff88047d3668e5028f)区分新单插入与付款更正，拦截覆盖和抢占交易号，为仅装更新触发器的旧库补充清查。
- macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4，在仓库根运行 `python3 -B labs/sqlite-closed-payment-reconciliation/verify_replace.py`，见[命令、SQL 和实测](../labs/sqlite-closed-payment-reconciliation/README.md#order-sync-replace)。新脚本连续三次结果一致。递归触发器开和关时均拒绝同号与跨单覆盖。批次第二行冲突后整笔回滚。正常同步后该单已付、旧分类转人工、预留仍为 3。另一连接持锁时得到 SQLITE_BUSY，提交后重试识别为同笔付款。
- 旧库升级清查失败时保留原触发器和数据。重试将两条旧结论转人工，重复安装保留新核查，有孤立记录则停止升级。已丢订单仍缺失，须另查上游原单。示例只操作本地测试表的业务列和合成数据，未接真实渠道、库存、跨库处理或线上迁移。
- 原分类与订单变更脚本回归通过。独立副本逐项移除七处校验，均触发断言，恢复后通过。文档命令和 SQL 实查三张订单，根项目 Maven verify 通过 11 项、跳过 3 项。Skill 格式和链接检查通过，55 个场景、962 个标注问题。独立检索从重开页面仍误判未付和另一单消失找到覆盖防护及其限制。另抽查关单、库存展示、发货导入和月台预约。未安装或调用客户端 Skill。
- 本轮测试进程均退出，临时数据库、对照副本、构建产物和隔离依赖已清理。Docker 仅读取清单，镜像、容器、卷与基线一致，一条网络的 ID 有变化，未干预。

## 2026-12-18 23:00（北京时间）· MySQL 渠道 LTV 保留零新增日期

- 选题：同步 main 后读首页、组件、场景、Skill 和近期提交。原 LTV 覆盖天数与付款完整性，但缺按 APP 筛选后日期标签丢失的验证，区别于近期 SKU 复制与支付分类。参考 [MySQL JOIN](https://dev.mysql.com/doc/refman/8.0/en/join.html)、[GROUP BY](https://dev.mysql.com/doc/refman/8.0/en/group-by-handling.html)和 [MySQL 8.0.46 官方测试](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/mysql-test/t)。
- 实测：OpenAI 云 Debian 13.7 x86_64、CPython 3.12.16/PyMySQL 1.1.2、MySQL 8.0.46 开启 ONLY_FULL_GROUP_BY。初稿同名 day 列歧义后改为带别名的连接；`sh labs/mysql-cohort-payment-ltv/verify.sh --channels` 两次及原 `verify.sh` 回归通过。APP 无新增保留日期，真实未归因独立；APP 首日 ¥9.00 人均 ¥4.50、两天 ¥10.00 人均 ¥5.00，分母 2 不变；WEB 零消费是真零，注册或付款来源未齐显示待统计。输出全部约定窗口的长表，未验证 Quick BI 参数、图表渲染、真实数据或大样本。
- 检索与清理：55 场景、963 用例、Skill 元数据、项目发现有／无、shell 语法均通过，未调用模型。停止本轮 MySQL，删除临时数据、下载包及驱动；JAR 基线无差异，无 Docker 镜像、不清共享缓存、不做 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c7801fd9b593883739e60f280b632a23a05373da)。

## 2026-12-18 23:00 北京时间 · 会员合并后全站新增少一人，商城首付为什么没变

- [首付日报](scenarios/first-payment-cohort.md#identity-history)原先要求统一会员键。遇到老号上月抽赏、新号本月首购，直接按原号会多计一名全站新增。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0940e4daea412acbabe62912aecf8488fb6971d4)保留原账号，按所查批次的核准归属重算全部有效历史，支持后批拆回。注册日按组内资料齐全后的最早日计算。
- macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4，首次在线安装连接中断，重试下载 PyPI wheel 并核对 SHA-256 后从临时目录安装。仓库根运行 `sh labs/duckdb-first-payment-scopes/verify.sh`，见[示例、SQL 与读回证据](../labs/duckdb-first-payment-scopes/README.md#identity-history)。文件库只读重开逐日核对六批。前三版 12 月 1 日付费人数 2 → 1 → 2，全站首付 1 → 0 → 1，商城首付始终 1。后续同批撤销、补齐注册日、未付账号注册日改早，注册日付费人数 0 → 1 → 0。
- 未知账号、链、环、重复归属整批回滚，已有四笔付款未变。验证读快照、拆回、换序重送与漏传冲突。修正初稿把字符串误拆成两个账号的情况。八组隔离反例均触发断言，恢复后通过。原首付、撤销与注册日脚本回归，文档短例和 SQL 单独实跑。根项目 Maven verify 通过 11 项，跳过 3 项。只测本机单写者合成输入，不含身份判定、逐笔拆人、真实看板或 MySQL 联调。
- 同步保留渠道 LTV 的两笔并发提交，逐行比对后重跑完整示例与检索。Skill 格式、链接、55 个场景和 970 个标注问题检查通过。独立检索从两号误合并找到中间版、示例和实测，原号和归属历史已丢时不建议自动还原。另抽查渠道 LTV、支付对账、留存、发货、库存与关单。未安装或调用客户端 Skill。
- 本轮测试进程已退出，临时文件库、对照副本、依赖包与构建产物已清理。Docker 只读核对，镜像、容器和卷与基线一致，一条网络 ID 变化，未干预。

## 2026-12-19 00:00（北京时间）· Caffeine 报价缺失与故障分流

- 选题：同步 main，检查首页、组件、场景、Skill 和近期提交。已有 Caffeine 批量查询、有效期和异步等待隔离，未验报价故障被当成可缓存缺价；用真实 HTTP 复现而非单测模拟状态。参考 [Caffeine 加载](https://github.com/ben-manes/caffeine/wiki/Population)、[过期策略](https://github.com/ben-manes/caffeine/wiki/Eviction)及 [3.3.1 Expiry 官方代码](https://github.com/ben-manes/caffeine/blob/v3.3.1/caffeine/src/main/java/com/github/benmanes/caffeine/cache/Expiry.java)。
- 实测：OpenAI 云 Debian 13.7 x86_64、JDK 21.0.13.1、Caffeine 3.3.1（SHA-256 `1f916d052a3f8c0c10951f343f043f176ff2d3c2f9e380e15f0be673c5e67c48`）。`java --class-path /path/to/caffeine.jar labs/caffeine-public-price-negative-cache/Verify.java` 两次通过。错误缓存 503 后服务恢复为 0 分仍不回源；正确路径 503 无缓存，下次得到真零；明确 404 缓存 30 秒，读取不续期，到期回源 1749 分，按正常价期限读取。仅单 JVM、回环 HTTP 和可控时钟，未验证多节点或真实报价发布。
- 检索与清理：55 场景、971 用例，Skill 元数据与项目发现有／无通过，无模型调用。停止回环 HTTP，删除本轮独立下载 JAR、运行目录；仓库 JAR 基线无差异，无容器或镜像，不动共享缓存、不做 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ab40d873904203aa94b35c4bd4bba696fb477b70)。

## 2026-12-19 00:30 北京时间 · 前两列验单通过，右侧却还有一组运单

- [发货文件导入](scenarios/shipment-file-import.md#strict-columns)原来重扫末行时仍把列上限固定为 B。本机复现西仓隐藏第二列件数 99 仍获 201，右侧另贴一票 7 件又获 200 重放。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f9adcbca992579c739de9bebaec86051285daa8a)在清单比对前检查指定页实际列，拒绝额外表头、公式、零值及右侧运单，允许仅有格式的空列。只适用于已约定的两列模板。
- macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5、Werkzeug 3.1.9、SQLite 3.50.4，[命令、SQL 和输出](../labs/openpyxl-shipment-text-ids/README.md#strict-columns)。A1:B2 声明外的 G5 仍被发现。回环 HTTP 两仓一次提交错误返回 400，读库零行。纠正后 201，再传坏表 400，正确重放 200，仍为 1 份回执、4 行 8 件。分次提交保留已验仓。按字节收齐的错误表两次提交均未登记。
- 本地与回环 68 项两次通过。另跑 42 万行，写第 51 块时强停，从 50,000,000 字节续传后逐行核对共 84 万件。PyMySQL 1.1.2 与本机 MySQL 8.4.13 Linux arm64 容器另验承运账户归属、竞争与重传，C4 异常未改变 5 份回执、8 行、23 件。未跑原 Linux 下载脚本。六组隔离反例均检出，恢复后通过。根项目 Maven 3.9.11 校验本机分发包后重试，11 项通过、3 项跳过。未验证真实供应商、旧表追溯或废弃文件清理。
- Skill 格式与链接通过，55 个场景、979 个标注问题。独立检索从西仓多列定位整批重交和仅补西仓的差别，另抽查首付、库存展示与关单。未安装或调用客户端 Skill。
- 测试进程退出，本轮临时容器、网络、工作簿、数据库、对照副本、构建和隔离依赖已清理。沿用原有镜像。镜像、容器及卷与基线一致，一条非本轮网络的 ID 变化，未干预。

## 2026-12-19 01:00（北京时间）· Connector/J 会话错配导致销售串日

- 选题：同步 main，检查首页、场景、组件、Skill 和近期提交。日报有北京时间 SQL 边界但缺 JDBC 与会话时区独立对照，区别于最近跨夏令时调度及 LTV。参考 [时区配置](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-datetime-types-processing.html)、[保留时间瞬间](https://dev.mysql.com/doc/connector-j/en/connector-j-time-instants.html)和 [Connector/J 8.4.0 官方测试](https://github.com/mysql/mysql-connector-j/blob/8.4.0/src/test/java/testsuite/simple/DateTimeTest.java)。
- 实测：OpenAI 云 Debian 13.7 x86_64、JDK 21.0.13.1、CPython 3.12.16/PyMySQL 1.1.2、MySQL 8.0.46、Connector/J 8.4.0。真实夹具两次，`sh labs/mysql-jdbc-sales-timezone/verify.sh`（复用本轮 MySQL 下载）一次。驱动 UTC、会话 +08:00：同连接回读匹配，但独立 UTC 连接发现早 8 小时，1250 分进前一天。当两端 UTC、按北京时间半开区间，前／当／次日为 70／1250／90 分。未验生产连接池、MyBatis、历史回填或真实账单。
- 检索和清理：55 场景、980 用例，Skill 元数据、项目发现有／无、shell 语法通过，未调用模型。删除本轮数据库数据、独立驱动 JAR 和下载；JAR 基线无差异，未用镜像或共享缓存，不做 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5def1e82111b0fc11ddb4438b6c2335eb8d9fab6)。

## 2026-12-19 01:00 北京时间 · 预留库存重试提示忙，原请求还会扣货吗？

- 近期已验库存消息接管和补扫。原 JDK HTTP 示例只对照串行丢响应，缺少[同步预留重试](scenarios/checkout-stock-reservation.md#http-reservation)的检索入口和并发证据。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ce6008b41fa6feb2b8689a850e556ce87c7fcd31) · [命令、回执与读回 SQL](../labs/jdk-http-h2-reservation-replay/README.md#http-reservation)。
- macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库。回环 HTTP 两个请求同时等锁，同号同量均 201 只扣一次，同号异量只有一笔成功，异号抢最后一件得到 201 和 412。两次 503 都读到七件且没有回执，一次需原号重试，另一次原请求仍能提交。另起 JVM 读五个库，确认 A 余五件的回执可与 B 扣后余三件并存。未验强停、清退回执、真实订单与跨库补偿。
- 下载与 SHA-256 校验单独跑通，最终版在线下载超时，使用同一摘要的本地副本。本地 JAR 跑脚本三次，原串行两组、文档 SQL 和七组隔离反例通过。Maven 3.9.11 根工程 11 项通过、3 项跳过。Skill 格式、链接、55 场景和 987 个标注问题通过。独立检索区分换号风险、旧回执与当前余量，识别仅凭版本无法恢复历史请求号。未安装或调用客户端 Skill。
- 测试进程、临时库、对照副本、隔离 JAR 和构建已清理。Docker 只读，镜像、容器、卷与基线一致。三条网络中一条 ID 变化，未干预。

## 2026-12-19 02:00（北京时间）· Python gRPC 运费预览取消下游

- 选题：同步 main，检查首页、组件、Skill、场景与近期提交。已有 Java gRPC 自动 deadline 传播，近期较少覆盖 Python 显式传递剩余预算和提前取消；这是运费预览只读流程，不是创建运单补偿。参考 [deadline](https://grpc.io/docs/guides/deadlines/)、[取消](https://grpc.io/docs/guides/cancellation/)和 [Python 生成示例](https://github.com/grpc/grpc/tree/v1.76.0/examples/python/helloworld)。
- 实测：OpenAI 云 Debian 13.7 x86_64、CPython 3.12.16、grpcio/grpcio-tools 1.76.0、protobuf 6.33.5。按教程生成临时 Stub，`python3 -B labs/grpc-python-freight-cancel/verify.py` 三次通过。错误控制在上游超时后仍计算 1749 分；剩余预算和终止回调接好后，deadline 与提前主动取消均停下游，正常结果仍是 1749 分。只验证双跳回环和可取消的示例工作，不含真实计费、TLS、数据库或跨机。
- 检索及清理：55 场景、988 用例，Skill 元数据、项目发现有／无通过，未调用模型。关闭临时服务并删除本轮 wheel 解包、生成 Stub、运行目录；JAR 基线无差异，无 Docker 镜像、共享缓存清理或 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/31bdc6b47da27709d41ab372e3e76d183b725ba2)。

## 2026-12-19 02:00 北京时间 · 2 号卸货位检修，宽车还能约哪一对？

- 原[分时停用](scenarios/dock-slot-booking.md#maintenance-window)只扣共享名额，无法保证 2 号位空出来。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c784d31c71e4a44cf427eeb2c2d079b510427a74)让[指定位置检修](scenarios/dock-slot-booking.md#bay-maintenance)与车辆共用排他约束。[调用、核账与实测](../labs/postgres-dock-slot-exclusion/README.md#bay-maintenance)。
- macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。运行 `sh labs/postgres-dock-slot-exclusion/verify.sh`，另在独立临时库执行文档片段。读回 M2 仍为版本 1，跨段 T1 得 3+4，11 点的 T2 得 1+2。检修延长一分钟被拒，缩短后尾段可用。五次真实争锁、超时重试、同号改位与迟到取消均符合预期。旧取消 SQL 可误撤检修，反例已回滚，须停用旧写入端。未验在线迁移、整排停用、跨台调度或真实门禁。
- 原用例输出一致，含 512 次固定布局试分配。七组隔离反例均检出，恢复后通过。根项目 Maven 3.9.11 验证 11 项通过、3 项跳过。Skill 格式和链接、55 个场景与 996 个标注问题通过。独立检索区分指定位置、共享名额及跨仓门禁缺口，未安装或调用客户端 Skill。
- 临时服务器退出，数据目录、发行包、测试副本、JAR、驱动与隔离构建已清理。Docker 仅读取清单，镜像、容器和卷与基线相同，一条网络 ID 有变化，未干预。

## 2026-12-19 03:00（北京时间）· SQLite 发货导入保存点不等于回执提交

- 选题：同步 main，读首页、组件、场景、Skill 与最近提交。SQLite 已有先子后父、普通保存点，缺内层 RELEASE 成功却不能确认回执的对照。区别于近期 PostgreSQL 卸货位排程。参考 [延迟外键](https://www.sqlite.org/foreignkeys.html#fk_deferred)、[SAVEPOINT](https://www.sqlite.org/lang_savepoint.html)和 [SQLite 官方外键测试](https://github.com/sqlite/sqlite/blob/master/test/fkey1.test)。
- 实测：OpenAI 云 Debian 13.7 x86_64、CPython 3.12.16、SQLite 3.55.0，`python3 -B -m unittest discover -s labs/sqlite-shipment-foreign-keys -v` 两次各 5 项通过。内层 RELEASE 后仅写连接有回执，缺父运单时外层 COMMIT 失败且事务未结束；回滚后观察端 0。补齐原批才出现运单 101、包裹 501 与一个回执；最外层 SAVEPOINT RELEASE 立即校验。只验本机文件库和独立连接，无外部发货或消息投递。
- 检索和清理：55 场景、997 用例，Skill 元数据和项目发现有／无通过，无模型调用。本轮 SQLite 临时库和发现目录已删除；没有下载 JAR、生成镜像或共享缓存清理。JAR 基线无差异，无 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cfbe76fe22c541a33c992c8a91b87132e5b92323)。

## 2026-12-19 05:00（北京时间）· PostgreSQL 发货唤醒合并与补扫

- 选题：同步 main，检查首页、相关场景、组件、Skill 及近期提交。原 LISTEN/NOTIFY 例按待办 ID，已有断线补扫，缺同事务通知合并及因锁暂时查空后的业务对照。核对 [NOTIFY](https://www.postgresql.org/docs/17/sql-notify.html)、[锁子句](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE)与 [17.8 官方通知测试](https://github.com/postgres/postgres/blob/REL_17_8/src/test/regress/sql/async.sql)。
- 实测：OpenAI 云 Debian 13.7 x86_64、CPython 3.12.16、PostgreSQL 17.8、psycopg 3.3.2，`sh labs/postgres-shipment-notify-batch/verify.sh` 两次通过。三票只唤醒一次，错误只处理 101；补扫 102、103。104 被锁则先登记 105，无新通知后补扫 104；五个 ID 各有一份、件数 2/3/1/4/5，扫重不重复。只验本库，不含实际承运商、外部消息或规模压测。
- 检索与清理：55 场景、998 用例，Skill 元数据、项目发现有／无和 shell 语法通过，无模型调用。PostgreSQL 子进程、临时数据、发行 JAR 及依赖均已清理，工作树 JAR 基线无差异；无镜像、不动共享缓存、不做 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/172cca1d2df2a0177c00000b75677c8461246186)。

## 2026-12-19 05:00 北京时间 · 下单后收到价格修订，原订单卖错了吗？

- [订单逐行核价](scenarios/order-price-reconciliation.md)补齐原示例只有生效时间、无法判别下单时是否已收到修订的缺口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0719011ed3ba91531b7f0bb9e6a961e78bb9db80)保留成交快照，复核时同时展示两种差额，缺少接收历史时限定结论。
- [命令与证据](../labs/pandas-effective-price-at-order/README.md#receipt-cut)来自 macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。两行原差额分别为 0、+10 分，迟到修订后复核为 −100、−90 分。原例、两个截止时点回放和 1056 次独立比对通过，九项故障注入均被检出，恢复后通过。只验离线合成数据，未接支付、退款和在线定价。
- Skill 元数据、相对链接及目录检查通过（56 个场景、1006 个用例）。从业务问题独立检索到回放和证据，日末估值另行分流，未安装或调用客户端。Maven 验证通过 11 项，跳过 3 项。本轮测试进程已退出，独立依赖、虚拟环境、临时文件和构建产物已清理，未启动容器。

## 2026-12-19 06:00（北京时间）· ClickHouse 当前运单号显式清空

- 选题：同步 main，查首页、Skill、相关场景与组件、待办和近期提交。已有金额冲突与价格按时点回放，缺独立列聚合跳过 NULL 后把旧运单号带回的用例。参考 [argMax](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax)、[uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)和 [22.8.5.29 源码](https://github.com/ClickHouse/ClickHouse/blob/v22.8.5.29-lts/src/AggregateFunctions/AggregateFunctionArgMinMax.h)。
- 实测：OpenAI 云 Debian 13.7 x86_64、CPython 3.12.16、ClickHouse 22.8.5.29 官方包。初稿修正 22.8 revision 别名覆盖，真实单节点直跑两次和 `sh labs/clickhouse-versioned-shipments/verify-tracking.sh` 一次通过。标量把 000042 留在 CLEARED 行；Tuple 方案保留显式 NULL、另一门店仍为 000099；冲突只标状态，更高经核准修订返回 000088，历史冲突仍可查。只验全量修订，无 CDC、实际导出、跨机或在线承运商。
- 检索和清理：56 场景、1007 用例；Skill 元数据、项目发现有／无与 shell 语法通过，不调用模型。停临时 ClickHouse，删除本轮当前与失败试验的实例、日志、发行包和解包；JAR 基线无差异，无镜像和共享缓存清理，不做 prune。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/33aa2ab5b8f5b6d7597b80fb3c9283005b79cf6f)。

## 2026-12-19 06:00 北京时间 · 支付后换号重发，积分只能送一次

- 原实验只按事件号去重。同单先后发 A 和 B 会把 100 分加成 200 分，同号换会员又查不到差异。[订单奖励场景](scenarios/paid-order-reward.md)补上独立消费与同应用登记的选择依据。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/31c7571f1be9c67ed7c39c5c9e6c24ec1fdbd18f)附[核查 SQL](../labs/nats-jetstream-sqlite/review.sql)，可对照事件首次绑定和订单实际入账的会员。
- [JetStream 与 SQLite 联调](../labs/nats-jetstream-sqlite/README.md#order-reward)在 macOS 26.5 arm64、Go 1.24.2、NATS 2.12.2、SQLite 3.51.1 运行。换号后仍为 100 分，换人与改分留证。另一单余额写入失败、提交失败后第 3 次投递才入账。双连接并发后共 3 笔奖励、150 分、4 条核查记录、待确认 0。三次竞态检测通过，链接器报告 LC_DYSYMTAB 警告。
- [Spring Modulith 1.4.14 与 H2 2.3.232](../labs/spring-modulith/README.md#paid-order-check) 的 5 项测试通过。原登记重投后另发同单，仍为 10 分、1 条流水。仅同会员、同步执行器。两种方案均为合成数据，未验证真实支付、退款追缴或多机切换。
- 保留同期 ClickHouse 运单撤销改动，合并后复核 Skill 元数据、链接、57 个场景和 1017 个标注用例。独立检索能区分换号换人与支付回调商户不符。未安装或调用客户端。根项目 Maven 回归通过 11 项，跳过 3 项。测试进程已退出，独立依赖、临时库与构建产物已清理，无本轮容器。

## 2026-12-19 06:30 北京时间 · 门店查价超限，如何保住其他门店的可用次数

- [报价限流选型](scenarios/quote-request-quota.md)区分按店保护、供应商总量和固定窗口双层计数。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/57e83dfd92af6d389200c3554d51c7d01fa075c1)验证先后获取两个许可时，任一顺序都会在第二步失败时浪费第一个许可。改为 Valkey 一次判断，两项都满足才一起计数。
- [联调命令与证据](../labs/redisson-shared-rate/README.md#account-and-shop)来自 macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12。两轮各 8 项通过。双入口并发 16 次，供应商收到 5 次，每店最多 2 次，另 11 次返回 429。先复现旧配置抢先和计数整键丢失意外放行，再验证 503 拦截与下窗恢复。双层实验用同 JVM 两个客户端和回环 HTTP，单总量另验跨 JVM。未接真实供应商或测试跨机切换。
- [Bucket4j 8.23.0](../labs/bucket4j-http-quota/README.md) 三项通过，HAProxy 仅引用原日期。根项目 11 项通过，3 项跳过。Skill 元数据与链接检查通过，58 个场景、1027 个标注用例。独立检索区分报价次数与买家同款每日限购，未安装或调用客户端。测试进程均已退出，独立依赖、构建产物与临时 Valkey 已清理，无本轮容器。

## 2026-12-19 07:00（北京时间）· openpyxl 发货表同票合并行

- **选题：** 已有文本 ID、尾行重扫与额外列检查，没有区分真实合并区域与裸空白的逐票证据。openpyxl 近期覆盖较少。本轮保留三列小表范围。对照[官方源仓库](https://foss.heptapod.net/openpyxl/openpyxl)、[合并示例](https://openpyxl.pages.heptapod.net/openpyxl/editing_worksheets.html#merge-unmerge-cells)与[合并范围源码](https://openpyxl.pages.heptapod.net/openpyxl/_modules/openpyxl/worksheet/merge.html)。
- **实测：** OpenAI 托管 Debian 13 x86_64 / CPython 3.12.16 / openpyxl 3.1.5，连续两轮运行 `python3 -B labs/openpyxl-shipment-merged-waybill/test_import_rows.py`，每轮 6 条通过。真实 XLSX 读回 A3 = None，范围 A2:A3；正确 2 票 3 行 4 件。移动合并区后同为 4 件但 L-102 错票，被独立清单拒绝。裸空白、违规合并、数值格式/公式号、重复明细和缺件数均拒收。仅导入前校验，未测大文件、数据库或承运接口。
- **发现与清理：** Skill 58 个场景、1028 个目录样例及启用/未安装发现对照通过，不代表实际模型调用。XLSX 仅在内存；临时发现目录和链接已清理，JAR 前后基线相同，云端无 Docker，未下载镜像；未动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b9eee5fb433d38a795a2d22925673fe8141d4ab1)。

## 2026-12-19 07:00 北京时间 · 发货抓取正常却突然显示 100%

- [发货成功率](scenarios/shipment-success-ratio.md)原先只要有一种结果能算速率，就把实例算入覆盖。新增漏报样本后复现第 3 分钟正式比例误报 100%。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/243f07e2e4d65c4cd2d93a10fcfb1a0165462406)改为逐实例核对名单、抓取次数和成功、失败两种计数。另列[只需按流量加权的方案](../labs/prometheus-shipment-success-recording/README.md)，标明两套示例的失败标签差异。
- [本地实测与命令](../labs/prometheus-shipment-ratio-coverage/README.md)使用 macOS 26.5 arm64、Prometheus 和 promtool 3.16.0、Python 3.13.7。每秒抓取回环合成端点，保留两分钟窗口。东仓失败计数缺失时原始比例 1，正式比例留空。从开始轮询算起，第 129 秒确认补报恢复到 0.9，再次漏报又留空，西仓保持 0.8。未接承运商、生产名单、看板或通知，无法推断去重后的最终签收率。
- 两套发货规则共 10 条通过校验及合成序列测试。复用的[订单抓取脚本](../labs/prometheus-rules/verify_coverage.py)实测离线、持续告警、503 和恢复，另跑 7 组规则回归。根项目 11 项通过，3 项跳过。保留远端新增的 Excel 合并单元格用例，再次核对 Skill 元数据、链接和检索目录，59 个场景、1035 个标注用例。独立检索区分失败计数漏报、按流量加权、最终妥投率缺口和班次缺报。未安装或调用客户端。
- 本轮测试进程均退出，临时采集数据、发行包、独立依赖和构建产物已清理，未创建 Docker 资源。

## 2026-12-19 07:30 北京时间 · 结算页已超时，积压的运费查询还会发出吗？

- 旧实验已验排队、放行和满载拒绝，缺少队中超时的证据。新增[结算页多家承运商询价](scenarios/carrier-quote-deadline.md)，比较立即拒绝、短队列、连接等待和重试总预算。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c14a406b1bcecf37d2a21e9af39139a9ae90f0e2)把截止时间带到出队和读取完整正文这两步。
- [回环 HTTP 验证](../labs/resilience4j-thread-pool-shipments/README.md)使用 macOS 26.5 arm64、Maven 3.9.11 和 Resilience4j 2.4.0。只等 future 时，A 在超时后仍收到 S102。改后 A 仅收到 S101、S104，B 给 S102 报价 2200 分。另验 A 先拒绝时 B 仍可用、提前取消、503 和恢复。OpenJDK 17.0.16 先复现响应头和一个字节到达后同步调用占住工作线程，再验证服务端仍未放行时下一笔已成功。最终在 17.0.16 和 21.0.5 各通过 8 项。未接真实承运商或验证免计费。
- 单独复跑[信号量](../labs/resilience4j-shipping-bulkheads/README.md)与[HttpClient 5.6.5 路由隔离](../labs/httpclient5-carrier-route-pool/README.md)，各 1 项回环测试通过。[Failsafe 3.3.2](../labs/failsafe-carrier-time-budget/README.md)两项使用可中断夹具。根项目 11 项通过、3 项跳过。
- Skill 元数据和链接检查通过，60 个场景、1044 个标注用例。独立检索能区分排队过期、正文停顿、账号限额和快递写入超时，未安装或调用客户端。测试进程均已退出，临时依赖、片段和构建产物已清理，未创建 Docker 资源。

## 2026-12-19 08:00（北京时间）· Spring 结算捕获 1205 仍可能提交草稿

- **选题：** 既有 Java/JDBC 锁重试证明了 MySQL 1205 的边界，没有覆盖 Spring 编程式事务内部把异常映射为正常返回后是否提交。沿用结算场景，新增优惠券、库存与回执三项对照。查阅[官方 Spring 事务示例](https://docs.spring.io/spring-framework/reference/data-access/transaction/programmatic.html)、[Spring 6.2.19 源码](https://github.com/spring-projects/spring-framework/blob/v6.2.19/spring-tx/src/main/java/org/springframework/transaction/support/TransactionTemplate.java)及[官方 MySQL 错误回滚规则](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)。
- **实测：** OpenAI 托管 Debian 13 x86_64、JDK 21.0.13.1、Spring 6.2.19、Connector/J 8.4.0、MySQL 8.0.46/InnoDB，回环 TLS。执行 `sh labs/spring-mysql-checkout-lock-return/verify.sh` 两次，最终版校验 6 个 JAR。三分支都由真实行锁引发 1205。仅捕获正常返回会提交已用券和 BUILDING，库存仍 5；标记回滚或异常出模板后再转换，都保持未用/5/无回执。两种修法原号重试再重放都是已用/4/单份 RESERVED。仅编程式事务，未验代理、连接池、实际支付和提交断线。
- **发现与清理：** 60 场景、1045 目录案例、Skill 有无项目发现检查通过，不代表模型调用。两个隔离实例和依赖临时目录均已移除；未留本轮 JAR、MySQL 进程或镜像，Docker 不存在，未动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/be8660a0dc63167b378bbe3783d456710af6d25b)。

## 2026-12-19 08:00 北京时间 · 选了 45 码，同一 SKU 换成 46 后能重发加购吗？

- [规格与普通加购](scenarios/catalog-sku-spec-resolution.md#cart-add)原来只验证选规格和可售性。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8b3a24db985b3da74da14cf2420f8814b590d9c4)把规格版本、所选轴值和购买意向保存在同一行，成功回执随行提交。复现了复用旧事务时锁定读看到新版、普通读仍读到旧映射的误判。
- [命令与结果](../labs/mysql-sku-spec-resolution/README.md#cart-add)来自 macOS 26.5 arm64、MySQL 8.4.13/InnoDB、Python 3.13.7、PyMySQL 1.1.2。最终两次全新实例均通过[并发与恢复测试](../labs/mysql-sku-spec-resolution/check_cart.py)。实际观察到商品、购物车和 SKU 行的锁等待。发布先完成时旧请求零写入。加购先完成时同号三次分别新增、回放、冲突。换版后 45 需重选，46 单列。库存等锁后为零则拒绝。
- 回执写失败时明细回滚。提交后丢弃结果再重试，原回执 2 件，当前 3 件，库存仍为 4。没有预留库存，未测真实提交断线、前端、跨库或支付。原规格回归通过，根项目 11 项通过、3 项跳过。
- 保留并发新增的 Spring 结算测试与检索记录。Skill 元数据和链接检查通过，60 个场景、1054 个标注用例。只读检索区分普通加购、限时改量、结算抢库存和跨库原子扣款缺口。未安装或调用客户端。5 个临时容器均已删除，Docker 资源与基线相同，原镜像保留。测试进程已退出，临时依赖和构建产物已清理。

## 2026-12-19 08:30 北京时间 · 版本表已记删除，旧程序为什么还能把商品导回来？

- [单源商品标题](scenarios/product-title-search.md#version-guards)的原测试显示旧入口实际写入，下一次版本重放才发现。复现后确认重建仍能搜到旧标题 101 和已删 103，外部索引检查通过。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0054e00fc0d64eed95fc2bde6091b9d7fb7f0b02)让普通入口在写锁内检查导入方式，旧连接直接写商品时由三个触发器核对当前版本记录。
- [命令和证据](../labs/sqlite-fts5-product-index/README.md#version-guards)来自本机 macOS 26.5 arm64、Python 3.13.7、SQLite FTS5 3.50.4 与校验源码后临时编译的 3.51.3。[切换脚本](../labs/sqlite-fts5-product-index/verify_cutover.py)在两版各跑两次。提交忙时新增触发器全部回滚，重试两次共三个。旧工具先写则拒绝过期快照。升级后八次旧 SQL 写入均被拒绝，删除 v6 可重放，明确恢复 v7 才搜到 101。
- 3.50.4 另用旧模块独立进程保持连接跨过切换。旧改名和插回删除商品均报 `SQLITE_CONSTRAINT_TRIGGER`。重开后 `lamp=[101]`、`camera=[]`。教程接入代码与差异查询通过。两版回归单源和多源，3.50.4 跳过 WAL，3.51.3 另验 WAL 竞争与固定导出。仅限本地小目录离线升级。直接改版本表仍可成功，后续重放发现偏差。
- Skill 元数据、链接与新增锚点通过，60 个场景、1061 个标注用例。只读演练区分旧程序写回、索引残词、多源编号和跨机在线迁移缺口，抽查漏关订单与限时购物车。未安装或调用客户端。
- 测试进程退出，临时库、旧模块副本、源码包及动态库已清理。Docker 仅清点，未操作期间发生变化的网络。推送后的清理与 CI 记录在本轮本机日志。

## 2026-12-19 09:00（北京时间）· 卡价行情与实付运费分别对账

- **选题：** 已有 Go 卡价导入可辨挂牌、成交和空美元价，但两个候选运费字段没有独立实付证据，不能拼到同评级成交价里。扩展既有入口和场景，不改变商品价排行语义。查阅[Go 标准库 RawMessage 示例](https://pkg.go.dev/encoding/json#RawMessage)及[Go 1.27.5 解码源码](https://github.com/golang/go/blob/go1.27.5/src/encoding/json/stream.go)。
- **实测：** OpenAI 托管 Debian 13 x86_64，官方 Go 1.27.5 校验发行包；`go test -v -count=2 ./...` 和 `go test -race -count=1 ./...` 通过，含真实回环 HTTP 与既有回归。商品价 125.00，原始运费 0 与 9.90 均不生成总价；独立且同币种账单 8.50 得 133.50、实付零得 125.00，挂牌仍无成交到手价。重复邮费字段拒收整页，错单、错币、负费和溢出不算。未验真实市场、账单来源或数据库写入。
- **检索与清理：** 60 场景、1062 案例、Skill 静态与项目发现两态通过，无模型调用。临时工具链、隔离 Go 缓存与测试输出清理；无新增 JAR，云端无 Docker，未拉镜像或动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/85680f68ca418215baf92153f00f8765988d595e)。

## 2026-12-19 09:30 北京时间 · 作废 007 却撤了 7，首付人数为何看似正常？

- [按封存批次核对首付](scenarios/first-payment-cohort.md#void-keys)此前能拒绝不存在的付款，却可能误撤另一笔真实存在的付款。实跑旧模块，字典键 `V7` 被拆成 `V` 与 `7`，只改字典值仍返回 `REPLAY`。数字目标首次落成文本，原样重试反报冲突。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/30ddd23822007b17867b84a8f80f8ca24f24c0af)在首送和重放前检查行结构和文本编号，并支持传入同批独立审批清单逐对核对。
- [文件库断言](../labs/duckdb-first-payment-scopes/verify_void_keys.py)和[接入与查单 SQL](../labs/duckdb-first-payment-scopes/README.md#void-keys)在 macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4 实测。两版 12 月 1 日全站首付均为 1。按清单另库重建后，1 日保留 B 的商城付款，A 的首笔有效付款移至 2 日。另用旧模块产生的文件只读查出错配，保留原库并核对新库。
- 两次完整入口通过。覆盖清单漏行、重复、目标互换、未知付款整批回滚、旧读快照、重开后换序重放。旧口径、补录撤销、注册日与账号归属回归通过。未提供独立清单时无法识别上游已改成合法文本的错号。未验真实审批、退款、跨库或 BI 切换。
- Skill 元数据、链接和新增锚点通过，60 个场景、1069 个标注用例。另按流程区分错撤、会员合并与实际退款，抽查订单漏关和发货单分页。未安装或调用客户端。
- 本轮进程已退出，临时文件库、旧代码副本、下载包和测试依赖已清理。Docker 仅清点，未操作已有或并发资源。推送后的检查与清理记入本机活动日志。

## 2026-12-19 10:00（北京时间）· MySQL 运费补录只允许精确重放

- **选题：** 库内运费补写比较 REPLACE 与定向 UPDATE，但未实测把 INSERT IGNORE 当作导入去重会吞掉金额错误。以账单文本键和整数分拆开原样重放与更正。查阅 [MySQL INSERT](https://dev.mysql.com/doc/refman/8.0/en/insert.html)、[严格模式](https://dev.mysql.com/doc/refman/8.0/en/sql-mode.html)及 [8.0.46 上游回归](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/strict.test)。
- **实测：** OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS，`sh labs/mysql-freight-replay-strict/verify.sh` 两次通过。严格会话下 IGNORE 仍把冲突 1062、非法金额 1366 降为警告，坏行写 0。普通 INSERT 拒绝坏值。校验版先拒绝坏批，同号改金额连已插首行一起回滚；修正后独立连接读到三票共 2,050 分（含真实零），换序重放新增 0。只测合成增量，未验写并发、账单源、真实结转或提交结果不明。
- **检索与清理：** 60 场景、1070 个目录案例、Skill 静态和发现有无通过，不代表模型调用。两个临时 MySQL 进程、数据和下载均清理；JAR 基线不变，无 Docker 或镜像下载；共享缓存不动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ed74857a7a2508e9ada1362e30fddfac21f46fac)。

## 2026-12-19 10:00 北京时间 · 券包显示三张却只列两张，翻页又漏掉新券

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f27df39a3ecfa04b3ade5ada7c2a8b53b251bebf) · [场景选型](scenarios/coupon-wallet-expiry.md#live-pages) · [命令和实测结果](../labs/mysql-coupon-wallet-expiry/README.md#live-pages)。旧示例即使固定时点，计数和明细之间仍能插入一次已提交的状态变更。现将两角标和本页放进一条查询，跨请求需要识别变更时再加账户版本和全账户最近到期检查。
- macOS arm64、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13 InnoDB。两个独立实例复现分查 3 对 2，核对空页保留总数、同时间排序、账户隔离、回滚、转移与删除。用掉一张又发一张，总数仍为 3，直接续查为空，刷新得到 [44,43,42]。#65 自然到期没有写入，两个旧游标均失效，角标 2/2 变为 1/3。
- 复跑原分类微秒边界和快照、教程命令与 22 张券接入示例。抽取本机 Docker 启动脚本后复跑 [SKU 与加购](../labs/mysql-sku-spec-resolution/README.md)，含锁等待、失败回滚及重放。未验 HTTP、真实核销、客户端送达、生产迁移、更新后的 Linux 启动路径。
- Skill 元数据、相对链接和新增锚点检查通过。目录校验覆盖 60 场景、1074 个标注用例。另按流程独立检索角标、换券和自然到期，能区分下单复核与离线提醒缺口，抽查未付款关单和运费补录。未安装或调用客户端。
- 9 个隔离容器已按归属清理，临时驱动与下载包已移除。镜像、容器、卷、网络与基线一致。推送核验和最后清理见本机活动日志。

## 2026-12-19 10:30 北京时间 · 支付积分消息出现两个会员号，待确认归零也没到账

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4cf2ffb7f18dd8376bda6b5221b7b093294d47b6) · [场景和选型](scenarios/paid-order-reward.md#reward-quarantine) · [联调命令及证据](../labs/nats-jetstream-sqlite/README.md#reward-quarantine)。原消费者把 42、43 重复写入的会员号解成 43，错发 100 分并确认，更正后只留下冲突。现从消息原文校验，坏报文落入独立隔离表，提交后确认，不占用业务事件号。
- macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、SQLite 3.51.1。15 份坏输入核对原文，余额无变化。隔离提交后未发 ACK，重开库并重投只留一份。更正复用旧发布号被去重，改用新发布号并保持原业务身份，重放后 42 得 100 分，43 无余额行。
- 隔离写入被跳过、提交失败均未确认。另一组持续拉取下两次写失败后收到上限告警，待确认与隔离都为零，下一单仍入账 20 分。按告警序号从原流补读两次只留一份，首次补读前原文已删则报告缺失。未验告警漏收、跨代复用、真实支付及冲正。
- 原事件号示例、整模块测试、模块校验、go vet 与两次竞态检测通过，macOS 链接器有 LC_DYSYMTAB 警告。Skill 元数据、链接与锚点通过，60 场景、1078 个标注用例。独立检索区分单条重复字段、两条合法消息冲突和发布去重，抽查未付关单告警、支付回调与券包翻页。未安装或调用客户端。
- 已关闭回环实例、清理临时库及独立 Go 目录和下载包。Docker 只做清点，网络 ID 清单变化未干预。远端核验和后续清理记入本机活动日志。

## 2026-12-19 11:00（北京时间）· DuckDB 按版本统一 Parquet 运费单位

- **选题：** 既有 DuckDB 例程支持列换序和增列；金额列同名但换单位时，不能延用按名合并。离线对账里保留真实零和未确认运费。查阅 [DuckDB 源仓库](https://github.com/duckdb/duckdb/tree/v1.5.0)、[Parquet 官方说明](https://duckdb.org/docs/1.5/data/parquet/tips)与[按名合并示例](https://duckdb.org/2025/01/10/union-by-name)。
- **实测：** OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、DuckDB 1.5.0。两次运行 `python3 -B labs/duckdb-parquet-schema/test_fee_units.py`，另复跑原 `verify.py`。真实 Parquet 直接按名加得 2525.00（单位混用）；按可信版次和类型归一，2500/2500/0/NULL，共 4 行、已知 3 行 5,000 分，换序一致。拒绝缺文件、错版本、重复文件及运单。未验对象存储、实际账单和发布；没有可信版本不能从类型推断业务单位。
- **检索与清理：** Skill 60 场景、1079 案例和项目发现两态通过，未执行模型调用。临时文件、DuckDB 依赖和测试目录已删除；无新增 JAR 或镜像，无 Docker，不动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dc0a6a99a077fcda2a6cf7093886a7ee2d8b53e7)。

## 2026-12-19 11:30 北京时间 · 门店查价用满，计数少一个字段又能多查

- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c55d2d2245f6a863f705210f355898f92b5efaae) · [场景与换版](scenarios/quote-request-quota.md#counter-integrity) · [实测命令和核对方法](../labs/redisson-shared-rate/README.md#counter-integrity)。旧脚本能拦截整键丢失，单独删除或调低 A 的次数时仍发出第 3 次查询，调低总量后账号发出第 4 次。新版在同一脚本内核对总数、活跃门店数、字段数和本店两份计数，增加每个活跃门店一个字段。
- macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12。两次模块验证和一次 Wrapper 命令各 13 项通过，无跳过。两个回环 HTTP 入口使用同 JVM 独立客户端。删 A 字段后 A 与 B 均返回 503，供应商仍只收到两次。原到期点不变，下窗 B 恢复。调低总数时仍只有三次转发。另验少一整对字段、单店数值不符、账号用满 429 和 16 个并发请求只发 5 次。
- 新规则需 `v2:` 前缀，已有账号只改 `rule`，保留 `through`。另用旧 Lua 与新脚本在同一实例验证换版，切换后旧窗暂停发放，旧脚本抢先也不能开启下一窗。未验证多机切换、整份状态同步回退、连续窗口保底或真实供应商。
- Skill 元数据、链接和新增锚点通过，60 个场景、1083 个标注用例。独立检索能区分入口拒绝与供应商 503，抽查买家限购、仓区配额和结算询价，纠正仓区每批件数的说明。未安装或调用客户端。
- 已清理回环实例、构建产物、临时 JAR、独立依赖及下载包。Docker 仅清点，未干预网络清单变化。推送核实和后续清理写入本机活动日志。

## 2026-12-19 12:00（北京时间）· JDK NIO 报表下载换版不串行

- **选题：** 已有首次发布者与 Go Range 续传，缺少 Java 接收时在同一路径分两次打开、换版时混用响应头和正文的对照。不修改已有发布互斥。参考 [Java 21 Files.move](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html)、[FileChannel](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/channels/FileChannel.html)和 [OpenJDK Unix 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/unix/classes/sun/nio/fs/UnixCopyFile.java)。
- **实测：** OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、tmpfs。`java -Djava.io.tmpdir="$TMPDIR" labs/jdk-nio-report-snapshot/Verify.java` 两次通过，真实回环 HTTP。等长切换后负例 HTTP 200、长度对、v1 头，却发 v2 的 8,500 分。固定同一文件句柄后，换版中旧请求仍得 v1 的 1,200 分，新请求完整得到 v2 的 8,500 和 0 分。未测试异地挂载、范围下载、网络代理或断电持久化。
- **检索与清理：** Skill 60 场景、1084 案例，静态及项目发现两态通过，无模型调用。两个试验目录、CSV、临时发布件及发现链接均清。JAR 基线不变，云端无 Docker 或镜像下载；未动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eb3040e7027500349379c27310a9e9cd482f8efa)。

## 2026-12-19 13:00（北京时间）· 限品券范围截断与逐行匹配

- **选题：** 已有同库关系范围报价与核销，欠缺 GROUP_CONCAT 截成另一合法 SPU 导致错报的实测。保持原报价 SQL，仅扩案例与目录，区分空限品和全场。查阅 [MySQL 聚合说明与示例](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html#function_group-concat)及 [MySQL 8.0.46 官方源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/item_sum.cc)。
- **实测：** OpenAI 托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 回环 TLS。`sh labs/mysql-coupon-scope/verify.sh --scope-concat` 两次通过，原报价验收一次。隔离会话限制 5 字节，实际触发 1260，范围 7/12345 截成 7/123；错误接受 123、拒绝 12345。关系匹配只接受 7 与 12345，各减 ¥15，空限品全拒，显式全场全收，在会话上限恢复后结果一致。未验真实券数据、核销、并发或旧数据恢复。
- **检索与清理：** 60 场景、1085 个目录案例与项目发现两态通过，不代表模型调用。三次隔离进程、库和临时依赖都已清；JAR 基线不变，无 Docker 或镜像下载，未动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/68e360e910593fde8514823dea8bfb9ecb57abba)。

## 2026-12-19 14:00（北京时间）· zstd 解压与报表发布边界

- **选题：** 已有 Python 多帧 API 和 Go 流式核对，尚未验证 Bash 统计管道掩盖解压失败及其发布边界。Zstandard 近期覆盖较少。查 [zstd 1.5.7 CLI 官方手册](https://github.com/meta/zstd/blob/v1.5.7/programs/zstd.1.md)、[官方帧示例](https://github.com/meta/zstd/blob/v1.5.7/doc/zstd_compression_format.md)及 [Bash 管道规则](https://www.gnu.org/software/bash/manual/bash.html#Pipelines)。
- **实测：** OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、zstd 1.5.7、Bash 5.2.37。最终版两次 `python3 -B labs/zstd-warehouse-frame-boundaries/test_publish_csv.py` 通过。坏尾普通管道退出 0、pipefail 退出 1，但都输出 7。另一份完整错票可通过 zstd -t，仍不符合逐票清单。两种失败保留旧表 1 件，正确档案才替换为两票 7 件。未验外部存储、并发发布或断电持久化。
- **检索与清理：** 60 场景、1086 案例、Skill 静态和项目发现两态通过，无模型调用。测试压缩件、暂存 CSV 和运行目录清理；未生成 JAR，未下载镜像，云端无 Docker，未动共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/76b83621bbcf9a9aba04ebdd0b4d7b6869b8b501)。

## 2026-12-19 15:00（北京时间）· jq 发货 JSON 保留长运单号

**选题**　已有 Java/Node 长订单号接口示例和 XLSX 文本导入，但缺少在 jq 脚本登记前核对 JSON 运单身份的例子。总件数不能发现等量换票，运单号也不应参与浮点算术。

**实测**　OpenAI 托管 Debian 13 x86_64、jq 1.7，运行 `sh labs/jq-shipment-manifest-keys/verify.sh` 两次、原 `sh labs/jq-warehouse-rollout-gate/verify.sh` 回归通过。两个 19 位数字直读区分，经 `+ 0` 后唯一数从 2 变 1；文本合同、单账户独立清单按「仓、票、件」核对，乱序原件通过（3 票、7 件）；12 项坏输入退出非零且无通过回执，包括等量换票、同总数件数互换、错仓、丢零、重复与数字编号。Skill 结构、临时项目发现正反及目录检查通过（60 场景、1087 用例，无模型调用）；未连接真实供应商、数据库或验证原始重复属性、大批量、签名及上游来源。

**清理**　退出时删除本轮临时 JSON，运行目录已清空；JAR 清单与基线一致，环境无 Docker，未生成镜像、容器或额外依赖，未碰共享缓存。[运行教程](../labs/jq-shipment-manifest-keys/README.md) · [jq 官方手册](https://jqlang.org/manual/v1.7/) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/68c2fc3f4815a7a764d95188adf7b1904c7ef132)。

## 2026-12-19 15:00（北京时间）· 换包装规格后重传出库单

**选题与接入**　[发货登记](scenarios/shipment-outbox-event.md#producer-replay)原来只演示触发器写完后如何取件数。终端没收到回包时，唯一键错误无法还原原单结果，按最新包装资料重算又会改掉历史件数。[SQLite 登记接口](../labs/sqlite-returning-trigger-outbox/register.py)在同一事务核对运单、SKU、包数和待发事件。按首次提交计件的仓库可返回旧回执，按贴标计件的仓库还需另存快照。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e6a116e349f5b07ce82eee6ff046fcc7367f2921)。

**本机实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。[命令和数据](../labs/sqlite-returning-trigger-outbox/README.md#producer-replay)与[8 项用例](../labs/sqlite-returning-trigger-outbox/verify_replay.py)普通和优化模式均通过。3 包的换算由 4 改为 6 件，写进程在提交前退出，两表为空，重试记 18 件。提交后退出，原票仍是 12 件，改包数或 SKU 即使总数相同也拒绝。另验写锁竞争、读者阻塞提交、事件失败回滚、缺失或错量不补写及超范围输入。原 12/0 与 12/12 对照复跑通过。改夹具为 15 件且仍期望 12 时，旧版优化模式误报通过，改后退出 1。未测掉电、消息投递与承运商接口。参阅 [SQLite 事务](https://www.sqlite.org/lang_transaction.html)和[锁竞争测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/lock3.test)。

**检索与清理**　保留并发提交的 jq 运单导入和索引，合并后 Skill 格式、链接、60 场景及 1088 条标注用例通过。独立检索演练命中原票重传的代码和证据，承运商下单失联转查原引用。未安装或调用客户端。测试进程退出，临时库和目录已清理，未构建 JAR 或创建 Docker 资源。镜像、容器和卷与基线一致，网络列表有变化，未干预。

## 2026-12-19 15:30（北京时间）· 失败计数仍在上报，发货成功率却虚高

**选题与接入**　[发货成功率](scenarios/shipment-success-ratio.md#counter-freeze)已有名单和分类漏采检查。待办中的计数冻结仍能通过这些检查。新增[按实例核对完成数与结果分类](../labs/prometheus-shipment-ratio-coverage/README.md#counter-freeze)，保留原查询供无法独立计数时排查。差额不一致时仅隐藏受影响仓的比例。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f2ca759428ceb82c7369d1e0abae0d1c068ebfd6)。

**本机实测**　macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0。[回环抓取](../labs/prometheus-shipment-ratio-coverage/verify_frozen.py)用合成名单和两个业务端点。东仓每十次失败一次，失败值停在零时，原查询为 100%，新增查询留空。从轮询开始算，第 12 秒确认已补记，差额归零但比例仍留空。第 131 秒恢复 90%，第 134 秒再次冻结后又留空。西仓在四个核对点均保持真实的 100%。另复跑原漏报、补报和再漏报路径。未验证真实承运商、动态名单或看板，完成数和分类一起冻结仍可能漏过。

**规则与检索**　[10 条记录规则](../labs/prometheus-shipment-ratio-coverage/rules.yml)和[合成序列](../labs/prometheus-shipment-ratio-coverage/rules.test.yml)通过。另验没有过期标记时，窗口外的旧标签可让覆盖误为 1，要求窗口内两类都出现后降为 0。参见 [Prometheus 回看语义](https://github.com/prometheus/prometheus/blob/v3.16.0/docs/querying/basics.md#staleness)。加权和订单监控规则回归通过。Skill 文件格式、链接及 60 场景 1089 条标注用例通过。只读检索找到冻结的接入与恢复证据，另抽查发货对账旧值与订单实例缺失。未安装或调用客户端。

**清理**　测试进程均已退出。临时 TSDB、日志、校验过的发行包和二进制已移除。无 JAR 或新增 Docker 资源。镜像、容器和卷与基线一致，网络列表有变化，未干预。

## 2026-12-19 16:00（北京时间）· MySQL 首付日报重算失败保留旧版

**选题**　已有按代次发布；补足单发布者按日期替换时误用 TRUNCATE 导致旧报表丢失的边界，明确它与多发布者版本方案的选择。

**实测**　OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46、Python 3.12.16 / PyMySQL 1.1.2。三次 `sh labs/mysql-first-payment-truncate-boundary/verify.sh`（含最终脚本独立下载）及 `sh labs/mysql-first-payment-backfill/verify.sh --publish` 回归通过。TRUNCATE 后读者已见空表及 STARTED，重复键 1062 后回滚仍空两天；按日事务替换失败恢复商城 1/抽赏 2，回执不留，提交正确批次后商城 0/抽赏 3、次日仍 9、只有 COMPLETE 回执。Skill 结构、发现正反和目录 60/1090 校验通过，无模型调用。只测单发布者及独立读连接，未接生产支付、Quick BI 或验证重试和并发发布。

**清理**　测试 MySQL 实例已关停，临时数据目录、下载的 MySQL/libaio 包和本轮驱动目录已删除，无残留 mysqld。JAR 与基线相同；托管环境无 Docker，未生成镜像、容器或修改共享依赖缓存。[运行教程](../labs/mysql-first-payment-truncate-boundary/README.md) · [MySQL 隐式提交](https://dev.mysql.com/doc/refman/8.0/en/implicit-commit.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d06c559e3929e4272a69964eb9062f26f9100be8)。

## 2026-12-19 16:00（北京时间）· 订单关了，两个 SKU 仍被占用

**选题**　检查[未付款订单到期关单](scenarios/order-unpaid-timeout.md#mysql-closed-holds)时发现，旧示例用 `assert` 执行库存更新、标记释放和调用退避中的关单函数。[Python 优化运行](https://docs.python.org/3.13/reference/simple_stmts.html#the-assert-statement)会跳过整条语句。旧版在独立 MySQL 上复现关单后可售量仍是 7/11，重复关单返回假。另一笔退避结果为 `closed`，独立连接仍读到 `PENDING`。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0ee419451850930d85aac35e149d0d6b05d13c0e)改为显式执行并核对写入，另提供[只读历史清单](../labs/mysql-order-timeout/closed-holds.sql)。

**实测**　macOS 26.5 arm64、Docker Desktop 本地 Linux arm64 容器、MySQL 8.4.13 InnoDB/TLS、CPython 3.13.7、PyMySQL 1.1.2。运行 `python3 -B labs/mysql-order-timeout/verify_docker.py`，见[双模式结果与限制](../labs/mysql-order-timeout/README.md#release-integrity)。普通和 `-O` 模式均验证付款胜出不归还、重复关单只归还一次、第二项锁超时及两种更新零变更后整笔回滚。重试后为 10/15。另验有界补扫、退避、人工修复前置条件、并发跳锁和异常单分页。仅核查历史单，未自动补账、连接支付渠道或复跑 MQ 组合与 Linux 8.0.46 启动流程。

**检索与清理**　保留并发提交的首付报表方案。Skill 格式、链接、60 场景和 1091 条标注用例通过。独立检索区分已关闭库存未还、扣款后关闭和出库登记重传。未安装或调用客户端。6 个临时实例均已移除，含旧版对照和排错实例。独立依赖、证书目录及测试进程已清理。镜像、容器、卷和网络清单与基线一致，无新增 JAR。

## 2026-12-19 16:30（北京时间）· 到期提醒指向两笔订单，拒收后怎样补关

**选题**　接续[关单库存核查](scenarios/order-unpaid-timeout.md#mysql-closed-holds)。旧联调函数先把正文转整数，`011` 也会匹配目标 11。原 shell 已拒绝优化模式，但直接用 `-O` 复用旧函数会跳过付款准备及漏发补扫，实测函数报告通过，独立连接却查到 12 已关、13 待付。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f6a72edc1bfca2beeee701b44ddf7668386f1f81)在事务前校验规范编号和目标，显式执行付款、补扫和核验。对照 [nats-py 2.13.0 配置](https://github.com/nats-io/nats.py/blob/v2.13.0/nats/src/nats/js/api.py)，纠正旧教程对排程参数的描述，改用 SDK 建流并核对服务端配置。

**联调**　macOS 26.5 arm64、CPython 3.13.7、JetStream 2.15.3、nats-py 2.13.0、Docker Desktop Linux arm64 的 MySQL 8.4.13 InnoDB/TLS、PyMySQL 1.1.2。按[命令与结果](../labs/nats-mysql-order-timeout/README.md#wakeup-identity)运行 [verify_docker.py](../labs/nats-mysql-order-timeout/verify_docker.py)。正常和优化模式均验证[目标 11 正文 13 的排程及 011 直投](../labs/nats-mysql-order-timeout/verify_wakeup.py)各被拒两次，均产生耗尽告警。待确认已清零，11、13 仍待付。后续 14 正常关单，独立补扫结果为 `[11,13]`、`[]`，迟到合法消息未重复释放库存，库存保持 10/15。同步回归付款、重复排程、漏发、回滚、提交后未确认、停机补扫和同存储重启。另在普通模式为告警留存和工单示例的 `seed` 传入实际 8.4.13 版本，验过同名流重建及提交前后退出。未复跑 8.0.46 启动脚本，未验证发布鉴权、集群、真实支付或工单优化模式。

**检索与清理**　Skill 格式、链接、60 个场景和 1092 条标注用例通过。独立检索区分[提醒目标与正文不符](scenarios/order-unpaid-timeout.md#wakeup-identity)、[告警工单同号异文](scenarios/order-unpaid-timeout.md#ticket-conflict)及[快递下单结果未知](scenarios/carrier-create-unknown.md)，未安装或调用客户端。含旧版对照和单独中断控制器的测试，9 个临时容器全部移除。测试进程、文件存储、证书、下载包和独立依赖已清理，镜像、容器、卷和网络清单与基线一致。

## 2026-12-19 17:00（北京时间）· JDK 并行询价首个有效结果

**选题**　已有询价隔离、排队截止和共享 Future 超时，但缺少首个失败与首个业务有效报价的对照；仅适用于有一条可用即可的结算，不代替比价。

**实测**　OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1，以 `java --add-modules jdk.httpserver labs/jdk-first-valid-carrier-quote/Verify.java` 实跑两次；`java labs/jdk-shared-quote-deadline/Verify.java` 回归通过。真实回环 HTTP 503 让 anyOf 先异常，错购物车的 HTTP 200 拒绝，聚合等到 B 的 1749 分。全失败立即失败；到期后底层 0 分晚包不能改写旧结果，重新询价时合法 0 分通过。Skill 结构、项目发现正反及目录 60/1093 通过，无模型调用。未接真实供应商、未比价、未验证向下游传播取消。

**清理**　回环服务与执行器已关闭；临时发现目录已清，未新增 JAR、class 或外部依赖，环境无 Docker，未生成镜像或改共享缓存。[教程](../labs/jdk-first-valid-carrier-quote/README.md) · [Java 21 CompletableFuture API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b8468c5460658b3c31c25d8a0740f6f1942c63bb)。

## 2026-12-19 17:30（北京时间）· 撤号与旧运单出现在同一条增量里

**选题**　[发货列表](scenarios/shipment-header-pagination.md#tracking-patches)原有 ClickHouse 整行修订方案，缺少通往 DuckDB 增量和完整快照的入口。旧增量表允许同一条消息同时带号码和清空指令。DuckDB 1.4.4 取第一项，交换键顺序就改变结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/745860ccca2056b1ad7195e2f22123c0156530ce)改为接收原文时核对字段，整批拒收歧义数据。旧表查询遇到重复顶层键返回 `DUPLICATE_KEYS`，隐藏号码和字段修订，保留订单修订。查询移除了两个错误示范列，旧调用方需核对五列输出。

**验证**　macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。运行 `sh labs/duckdb-shipment-patch-presence/verify.sh`，[核对命令与结果](../labs/duckdb-shipment-patch-presence/README.md#duplicate-tracking)覆盖旧表、转义同名键、缺键和清空。重开临时库后，A 的第 4 版备注仍保留第 3 版撤号，原文重传新增 0 行。第 6 版两连接争写，先提交的撤号生效，失败方同批 B 回滚，纠正后才从 000082 变为 000083。另跑增量程序的优化模式和文档代码。运行 `sh labs/duckdb-shipment-cleared-label/verify.sh` 复核[完整快照](../labs/duckdb-shipment-cleared-label/README.md)中当前无号和没有历史的区别。只测合成数据与同进程双连接。未联调真实承运、跨进程写入或 Excel 交付，ClickHouse 沿用此前记录。

**检索与清理**　Skill 格式、链接、60 个场景和 1095 条标注用例通过。独立只读检索区分增量重复键、全量空号与快递创建超时，未安装或调用客户端。测试进程已退出，临时数据库、安装目录及下载文件已清理。本轮未创建 Docker 资源，清点发现一项网络 ID 变化，未干预。

## 2026-12-19 18:00（北京时间）· 月台预约当地时间有效性

**选题**　日报已覆盖 UTC 分桶和回拨两小时，而输入预约时必须反过来判定墙钟值能否定位。补足提交前跳时拒绝、重复时刻选择和偏移校验，不改已有容量方案。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、IANA 2026c。以 UTC 和 Asia/Tokyo 分别运行 `python3 -B labs/zoneinfo-dock-local-time/test_booking_time.py`（各 3 项），旧 `python3 -B labs/zoneinfo-shipment-repeated-hour/verify.py` 回归通过。洛杉矶 02:30 跳时不静默挪至 03:30；回拨 01:30 可选 08:30–09:00 或 09:30–10:00 UTC，错偏移拒绝；上海 09:00 正常转 01:00 UTC，相邻时段边界吻合。Skill 结构、发现正反、目录 60 场景/1096 用例通过，无模型调用。未写预约数据库、未验证容量争抢或未来区划变化。

**清理**　无残留解释器生成物或测试文件，临时发现目录和检出按轮清理；无 JAR 变化、无 Docker/镜像、无共享依赖变更。[运行教程](../labs/zoneinfo-dock-local-time/README.md) · [zoneinfo 官方文档](https://docs.python.org/3.12/library/zoneinfo.html#using-zoneinfo) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/16990edbf92a92539d8a5c3a81d9f2a22ac897f8)。

## 2026-12-19 19:00（北京时间）· MySQL 缺失佣金费率不串上一笔

**选题**　已有按付款规则版本、取整及结算回放；补齐同连接查无费率保留旧变量的计提故障，区分未配置和确认为零。

**实测**　OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46、Python 3.12.16 / PyMySQL 1.1.2，经回环 TLS。两次 `sh labs/mysql-commission-missing-rate/verify.sh`、一次优化模式及 `sh labs/mysql-commission-settlement/verify.sh` 回归通过。同一连接 SELECT INTO 查无行报 1329 仍留 200 基点，导致 B 对照误计 200 分；标量赋值变 NULL。普通结果集严格区分缺失与显式零：B 无回执，C 有零决定无待结算，A 只有 200 分，旧号返回原值、改金额重投拒绝。Skill 结构、发现正反、目录 60/1097 通过，无模型调用。没有接生产、连接池、历史费率区间和多写者。

**清理**　测试实例已分别退出，临时数据、MySQL/libaio 包及本轮驱动已删，JAR 基线相同；无 Docker/镜像、不改共享缓存。[教程](../labs/mysql-commission-missing-rate/README.md) · [MySQL SELECT INTO](https://dev.mysql.com/doc/refman/8.0/en/select-into.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eef6ac8daf2bf7e961da73925ae40ce6eb5f7b1d)。

## 2026-12-19 19:00（北京时间）· 多个报价入口跨整分钟还能再查一轮吗？

**选题**　[报价限额](scenarios/quote-request-quota.md#rolling-quota)的固定窗口会在整分钟恢复全部额度。供应商要求本方在任意连续 60 秒内同时限制账号和每家店时，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5767f747220130aa4da08d4e56ce2bf787e4332c)增加按许可时间逐笔恢复的方案。两个入口共用一份小额账号历史，只有两级都有余量才授权。拒绝不扣额，两级都满时等到较晚的一笔到期，再重新申请。

**验证**　macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12。[运行命令与核对](../labs/redisson-shared-rate/README.md#rolling-quota)包含单独运行的真实 60 秒边界。固定窗对照已放行，滑动窗 A 和 C 仍收到 429，分别等待 44 秒、19 秒。B 的请求到达合成供应商后返回 503，仍占用一次。B 到期后 C 先通过，A 仍受限。另测 16 次并发转发 5 次，每店至多 2 次，损坏历史、混版和停服均停止转发。最终模块 19 项通过，无跳过。双入口同 JVM，单节点 Valkey，未覆盖供应商收包间隔、真实计费、门店保底、集群切换与整库回退。

**检索与清理**　独立检索区分连续限次、保底缺口与每日限购。合入同期佣金改动后复核 Skill 格式、链接、60 个场景及 1099 条标注用例，未安装或调用客户端。56 个临时实例已退出，测试数据、JAR、源码包及编译目录已清理。本轮未创建 Docker 资源，复检时网络集合有变化，未干预。

## 2026-12-19 20:00（北京时间）· 同 SKU 多行扣库与原明细保留

**选题**　先前结算示例建议按 SKU 合计，补足直接 UPDATE JOIN 漏扣的真实反例、不同单价原行以及缺货后整批回滚。

**实测**　OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46、Python 3.12.16 / PyMySQL 1.1.2。正常及 PYTHONOPTIMIZE=1 运行 `sh labs/mysql-grouped-checkout-lines/verify.sh` 均通过。原始 JOIN 对照实际 A 剩 3 而非应剩 2，不依赖来源行选择；合计事务后 A=2/B=2，原号重试不再扣，B 不足及 X 缺失时整单回滚且不改 NEW。两行 A 的价格和行号保持。Skill 结构、发现正反、60 场景/1100 用例通过，无模型调用。未联调订单 API、跨仓库存和生产并发。

**清理**　已退出 MySQL，临时数据、下载的 MySQL/libaio 与驱动均删，JAR 和镜像基线未变化，环境无 Docker，未改共享缓存。[教程](../labs/mysql-grouped-checkout-lines/README.md) · [MySQL UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48f490ba5acbb49e0d505dd1d4eedfab30c51644)。

## 2026-12-19 20:00（北京时间）· 失败进程刚下线，为什么发货成功率变成 100%？

**选题**　[发货成功率](scenarios/shipment-success-ratio.md#roster-window)原查询按当前名单汇总。名单漏登或缩容时，刚才发生的失败也可能被排除，单独核对完成数仍会显示满分。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/60515b64a4041bb33dde2aa8f24d15fd0b309fb1)增加可选查询，校验名单确认时间、成员数和抓取时刻，并反查两分钟窗口内的名单外实例。保留原查询供排障。

**实测**　macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。[命令与结果](../labs/prometheus-shipment-ratio-coverage/README.md#roster-window)包括 14 条规则检查、原加权与覆盖回归、[名单样本](../labs/prometheus-shipment-ratio-coverage/roster.test.yml)和[回环实抓](../labs/prometheus-shipment-ratio-coverage/verify_roster.py)。移除同次抓取检查时，第 2、3、4 分钟分别错误复用旧成员、人数和确认时间。普通和优化模式实抓均通过。东仓漏登和缩容过渡期，旧查询均为 100%，新查询留空。补登恢复约 90%，名单过期或少传再次留空，离场记录移出窗口后恢复 100%。西仓各核对点均为 80%。另实抓漏报与冻结两条恢复路径。单机合成输入，未接真实伸缩控制面和承运商。名单和发现共同遗漏且没有观测记录的进程仍需独立证据。

**检索与清理**　合入同期 MySQL 订单行扣库改动后，Skill 格式和内部链接、60 个场景和 1102 条标注用例通过。独立检索区分缩容、计数冻结和按班次缺报。未安装或调用客户端。7 个临时 Prometheus 实例及端点已退出，临时数据和下载文件已清理。Docker 仅清点，网络集合有变化，未干预。

## 2026-12-19 21:00（北京时间）· 本地化运费格式校验

**选题**　已有运费补录与 Parquet 单位校验，补足 Java 读本地化金额时前缀解析和宽松分组。明确币种与模板版本优先，不能猜点或逗号。

**实测**　OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1，两种进程默认地区 US/CN 运行 `java -Duser.language=... -Duser.country=... labs/jdk-localized-freight-decimal/Verify.java`；旧 `java labs/jdk-localized-template-reload/Verify.java` 回归通过。宽松解析 17.49→1749、错分组 12.34,56→1234.56 且整串消费、带后缀只读 17.49。严格模板路由拒绝 10 种坏批保旧 1200 欧分，正确 3 票 125199 欧分含 1 票 0。Skill 结构、发现正反、目录 60/1103 通过，无模型调用。未接承运商文件、数据库、汇兑或并发。

**清理**　未产生 class、JAR、镜像或新依赖，临时项目发现目录及轮次检出已按轮清理；无 Docker，未改共享缓存。[教程](../labs/jdk-localized-freight-decimal/README.md) · [Java DecimalFormat](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/text/DecimalFormat.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bee8fc1ca8c0b811d00a103bf81782573af85bda)。

## 2026-12-19 21:00（北京时间）· 下单后收到追溯撤价，还能拿旧报价算差额吗？

**选题**　[订单行历史核价](scenarios/order-price-reconciliation.md#withdrawal)缺少撤价处理。原回放丢掉动作列，撤价携原价会误判相符，携零会误报差额 1190 分。直接过滤空金额又会选中旧报价。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/48630a74fbba3ab4b720622d765ff8929c6f09de)让撤价和定价一起参与两个时点的选择。含撤价的来源启用 `require_action=True`，旧纯定价表仍可用原入口。

**验证**　macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。[命令与结果](../labs/pandas-effective-price-at-order/README.md#withdrawal)及[独立回放](../labs/pandas-effective-price-at-order/verify_withdrawal.py)使用合成订单和内存 CSV。第 7 秒追溯撤价后，下单差额仍为 0、10 分，复核差额留空。第 20 秒的更正使这两行复核差额变为 40、50 分，后续零元和西仓未变。六组错误输入到达截止点时均拒绝整批。新回放逐行核对 832 次，普通与优化模式一致。原生效时间和 1056 次逐行回归通过。另验证含空值的报价列指定类型后保留大整数和 SKU 前导零。只验按仓和 SKU 暂停报价，未验证作废单条修订后回退、线上接收日志、并发发布或实际退差。

**检索与清理**　保留同期运费格式校验改动后，Skill 格式、内部链接、60 个场景和 1105 条标注用例通过。独立检索区分追溯撤价、指定修订回退缺口和结算核券。未安装或调用客户端。进程已退出，临时虚拟环境已清理。Docker 仅清点，网络集合变化未干预。

## 2026-12-19 22:00（北京时间）· Go 发货 CSV 按记录断点续读

**选题**　已有 CSV 行复用和 XLSX 文件续传，缺少多行备注的 CSV 在业务逐票登记后能重开续读的证据；较少覆盖的 Go 标准库可直接复现。

**实测**　OpenAI 托管 Debian 13 x86_64、Go 1.27.5，以 `GO111MODULE=off go test -count=2 -v ./labs/go-csv-shipment-offset` 两轮各两项通过；已有 `GO111MODULE=off go test -count=1 ./labs/go-csv-shipment-row-reuse` 回归通过。CRLF/中文多行首票结束于 48 字节，而底层指针已到末尾 83；按解析器相对位置换算绝对字节并逐票重开，保持 000042/000043/000044 共 7 件；等长替换文件、坏件数和坏引号拒绝推进。Skill 结构、发现正反、目录 60/1106 通过，无模型调用。未验数据库提交窗口、断电或远端 Range。

**清理**　Go 包、仅本轮编译/运行缓存、测试文件已删；无 JAR/镜像，环境无 Docker，不改共享缓存。[教程](../labs/go-csv-shipment-offset/README.md) · [Go 官方 InputOffset](https://pkg.go.dev/encoding/csv#Reader.InputOffset) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca65e3f9aed8fa4ca86182f64a30811200eea138)。

## 2026-12-19 22:30（北京时间）· 券包刷新后，已用券又回到可用列表

**选题与接入**　[券包翻页](scenarios/coupon-wallet-expiry.md#http-cursor)原有查询能拒绝版本变化，却无法撤回已经读出的尾页。待办还缺游标丢失后的处理。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2c34ec54d43e2616bf0232dcdf65a2f685848b6e)把首页和续页分开，服务端要求失效续页重取首页，页面按请求实例丢弃旧成功和旧错误。单屏列表只需原查询。

**联调与回归**　[本机命令与输出](../labs/mysql-coupon-wallet-expiry/README.md#http-cursor) · [请求顺序断言](../labs/mysql-coupon-wallet-expiry/verify_http.py)。macOS 26.5 arm64、Python 3.13.7、PyMySQL 1.1.2，最终版本在两个独立 MySQL 8.4.13 实例上各通过一次回环 HTTP 联调和原五项查询回归。丢失游标时重取首页，晚到的 409 没有清屏。换券后旧尾页若直接追加会得到 `[44,43,41]`，实测相同游标重试只补一次 #42。切换账户后未串页，无写入到期后历史页以 #85 开头，可用/历史为 1/4。仅用合成身份、进程内游标和单活动页签，未测生产认证、移动端、多节点或持续换券下的刷新上限。

**检索与清理**　Skill 格式、相关链接、60 个场景和 1108 条标注用例通过。独立按业务问题检索，游标丢失和响应乱序均找到 HTTP 证据，到期归类和下单限品门槛分别找到对应方案。未安装或调用客户端。本轮基线、开发及最终验证共五个临时容器均已按归属移除，进程和临时环境已清理，原有镜像、容器、卷和网络清单不变。

## 2026-12-19 23:00（北京时间）· 多店首页登录 UV 组合身份

**选题**　已有精确跨日 UV 和游客 PV，补足同名会员号跨店碰撞及已登录却缺身份，避免以单字段去重或把缺身份计为游客。

**实测**　OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46 / CPython 3.12.16 / PyMySQL 1.1.2；`sh labs/mysql-visit-tenant-member-key/verify.sh` 正常、优化各一次，原 `sh labs/mysql-visit-pv-uv/verify.sh` 回归通过。两天首页 8 次：未登录 2、登录 6，登录中 2 次身份不全。完整店铺和会员键精确 3，裸号/直接拼接 2，日 UV 加总 4。结束边界与其他页未混入。Skill 结构、发现正反、60 场景/1109 用例通过，无模型调用；未联调 Quick BI、真实身份映射与采集覆盖。

**清理**　测试进程退出，临时数据、下载包、驱动及临时目录已清；未新增 JAR/镜像或改共享缓存，托管环境无 Docker。[运行教程](../labs/mysql-visit-tenant-member-key/README.md) · [MySQL 官方聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html#function_count-distinct) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f52bd5229a9e33ec2acdc4ba5cd2b08ef07eab4e)。

## 2026-12-19 23:30（北京时间）· 旧档覆盖快递主单后还能自动交运吗？

**选题**　[承运方结果未知](scenarios/carrier-create-unknown.md#intent-recovery)已有冲突核查，但旧版恢复只看已创建状态。单独回退业务表后，实测主单 B 与收件记录 A 不符仍被放行。退回待创建后第二次发送，退回未知后还可把 A、B 都记成匹配。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e16d1db7c6b12df4eb0408fc63fc82d91cd42c64)让恢复读取、首次发送和回执处理复用同一核对逻辑。

**实测**　[命令和输出](../labs/python-carrier-create-unknown/README.md#intent-recovery) · [局部覆盖](../labs/python-carrier-create-unknown/verify_evidence.py) · [消息已确认后改号](../labs/python-carrier-create-unknown/verify_delivery.py)。macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4/WAL，回环 HTTP 两票各创建一次，旧快照矛盾时不再发请求。恢复 A 后若有 B，按冲突保留。另用 JetStream 2.15.3 和 nats-py 2.13.0 联调，消息已确认、无待投递仍暂停错号票。原查询和强停回归、七组消息例程均通过。未验真实承运商、整库共同回退、人工解锁或 HTTP 到消息流的完整交付。

**检索与清理**　Skill 格式、相关链接、60 个场景及 1111 条标注用例通过。独立按业务问题检索区分退回待创建、已确认却错号、真正下单超时和商城未付关单，未安装或调用客户端。已清理本轮进程、数据库、临时消息存储和依赖。未使用 Docker 实例，未处理其他网络变化。

## 2026-12-20 00:00（北京时间）· SQLite 回执复合外键与半空引用

**选题**　既有快递结果未知与外键启用教程；补足账号＋运单任一缺失时，普通复合外键仍放过的存储边界，以及 UNKNOWN 到 CREATED 的状态护栏。

**实测**　OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0。正常和优化各跑 `python3 -B labs/sqlite-carrier-composite-reference/check.py`（优化使用 `-OB`）；旧 `python3 -B -m unittest discover -s labs/sqlite-shipment-foreign-keys -v` 五项通过。旧表半空引用 FK 核对无告警；新表拒绝 5 种非法更新，独立读仍 UNKNOWN。正确 A/000042 提交后才见 CREATED。Skill 结构、原生发现正反和目录 60/1112 均过，无模型调用。未接承运商、消息、迁移或多写者。

**清理**　SQLite 临时库及发现目录已清；JAR 与基线相同，环境无 Docker、镜像未变，未改共享缓存。[教程](../labs/sqlite-carrier-composite-reference/README.md) · [SQLite 复合外键](https://www.sqlite.org/foreignkeys.html#fk_composite) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/084305ac1af394a99dabaf9fd4e1c524b9787709)。

## 2026-12-20 00:00（北京时间）· 箱子归因清单核过了，为什么入口变了？

**选题与取舍**　[按版本封账](scenarios/box-visit-sales-scope.md#closed-attribution-report)要求冻结后只读。用另一客户端在核对后向同一版本补写一次访问，101 号订单依旧 320 分，入口却从搜索变为首页。对有可信清单、不能保证物理表只读的小批次，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9bc273c41c6f1fcb18dc86741f1f5e711e9da9f5)改为可选地把已核对的行传给当次查询。版本只读时仍可用原方式，省去额外传输。原例运行时输出改读真实服务端版本。

**实测**　[命令与结果](../labs/clickhouse-box-visit-attribution/README.md#checked-attribution) · [补写、截断和回放](../labs/clickhouse-box-visit-attribution/verify_checked.py)。macOS 26.5 arm64、Python 3.13.7、ClickHouse 22.8.21.38 单节点。两次完整运行均保留原入口搜索，补报另发才归首页。核对后多付一单不混入本版，破损 JSON 和整行缺失均未归档，完整重试成功。另验 1200 个大编号与特殊字符、原实时归因及原封账回归。仅合成清单与单发布者，未验上游封账、多写者、跨节点、退款与 BI。

**检索与清理**　快进保留同期 SQLite 快递复合引用提交。Skill 格式、相关链接、60 个场景和 1114 条标注用例通过。独立检索区分归因补写、缺跨日清单、分类变化与首页 UV，未安装或调用客户端。11 个隔离容器均核对移除，测试进程和临时目录已清理，原有镜像、容器、卷与网络清单不变。

## 2026-12-20 01:00（北京时间）· 销售日报跨年文件归档

**选题**　原 DateTimeFormatter 教程证明周所属年误标日期，补真实文件被覆盖、正文拒绝错账期与两档原值并存，正值年末。

**实测**　OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1；运行 `java labs/jdk-strict-settlement-date/VerifyArchive.java`（JVM 默认 US/CN 各一次，英国周规则明确设定），原 `java labs/jdk-strict-settlement-date/Verify.java` 回归通过。北京时间两个元旦旧键同为 2026-01-01.csv，后写可覆盖；核对正文日期拒绝错档。按日历键留 2026/2027 两个文件、1200/2400 分，CREATE_NEW 阻止同键覆盖。Skill 结构、发现正反、目录 60/1115 均过，无模型调用。仅验证单机文件，不接生产、数据库/对象存储，也不验证原子发布。

**清理**　临时 CSV、项目发现目录和检出按轮清理，无 class、JAR 变化；无镜像或共享缓存更改。[教程](../labs/jdk-strict-settlement-date/README.md#archive-date) · [Java DateTimeFormatter](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/DateTimeFormatter.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1797968bcd9a6427d1b31dd41eedea61daf4d895)。

## 2026-12-20 01:30（北京时间）· 拆单运费缺一笔，能当免运费吗？

**选题**　[结算页询价](scenarios/carrier-quote-deadline.md#required-quotes)已有任选一家时等待首个有效报价的方案。两仓都要发货时，原 Go 示例却会把西仓 HTTP 200 的空对象解为零分。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/58f9f0ce2eb18cd0416162836472f37a02ab046c)要求收到两份完整且有效的金额才合计，并把结算请求的取消传到两仓。

**实测**　macOS 26.5 arm64、Go 1.26.11、x/sync v0.25.0，使用本机 HTTP/1.1 回环服务。[运行命令和结果](../labs/go-errgroup-warehouse-cancel/README.md#required-quotes)覆盖 15 种无效正文、合计溢出和合法零元。缺价返回 502，完整 JSON 后正文迟迟不结束返回 504。直连调用方断开，两仓都观察到取消，并发和后续报价各得 10100 分。原 503 与两仓成功用例一并回归，6 项各跑三次，vet 和全套竞态检测通过。另在竞态检测下重复两项取消测试各 25 次。按教程注册路由后，GET 合计 10100 分，POST 返回 405。未连接真实承运商，未验证浏览器经代理取消、跨机时限或计费。

**检索和清理**　Skill 格式和链接检查通过，60 个场景、1117 条标注用例通过。独立检索区分两仓合计、任选一家和快递创建结果未知，未安装或调用客户端。测试进程已退出，专用 Go 工具链、下载和缓存已清理。本轮未创建 Docker 资源，清点时网络 ID 有变动，未操作。

## 2026-12-20 02:00（北京时间）· 支付双唯一键交叉冲突

**选题**　已有幂等明细和金钱校验；补齐订单、渠道交易分别匹配不同记录时 upsert 错误推进的数据库边界。

**实测**　OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46、Python 3.12.16/PyMySQL 1.1.2。正常/优化运行 `sh labs/mysql-payment-dual-unique/verify.sh`，现有 `sh labs/mysql-payment-notify-idempotency/verify.sh` 回归通过。O1/T2 在弱 upsert 实际推进 O1；普通 INSERT 后锁读双键，交叉与单边冲突都保留原两条 AUTHORIZED 且无待办。O3/T3 新增一次履约，原样重投不增加，改金额拒绝。Skill 结构、发现正反、60/1118 均过，无模型调用。未联调真实支付、外部队列或对新示例做并发负载。

**清理**　临时 MySQL 进程与库、下载包和驱动已删，未新增 JAR/容器/镜像或改共享缓存。[教程](../labs/mysql-payment-dual-unique/README.md) · [MySQL 多唯一键 upsert](https://dev.mysql.com/doc/refman/8.0/en/insert-on-duplicate.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d47fa41eea4ad1520be047742f38ca45ca1a142c)。

## 2026-12-20 02:00（北京时间）· 两仓运费询价经代理取消与两种 504

**选题**　[拆单询价](scenarios/carrier-quote-deadline.md#proxy-abort)已验证直连断开，仍缺少实际代理转达的证据。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/df7905844986d374a7cbaddbe2555dbd37401834)复用原结算服务和两仓夹具，用 Node.js 发起请求，经真实 NGINX 对照客户端主动取消与保持连接的结果。

**联调**　macOS 26.5 arm64、Node.js 22.16.0、NGINX 1.28.0、Go 1.26.11、x/sync v0.25.0。[运行命令和四组核对方法](../labs/go-errgroup-warehouse-cancel/README.md#proxy-abort)覆盖两仓都在途时的取消。两组主动取消时调用端均看到 AbortError，代理转达时结算入站取消，忽略时仍等满 2 秒。调用端保持连接时，代理先读超时与结算先到期都记 `504 504`，仅后者由结算写出 504。四组均核对两仓取消及重查 10100 分。代理用例重复三次并复跑，另验六个直连用例、vet 和带代理的全套竞态检测。仅测 HTTP/1.1 回环与合成数据，未验证真实浏览器关页、HTTP/2、多级代理或收费。

**检索与清理**　快进保留并发的 MySQL 支付校验改动。Skill 格式、链接、60 个场景和 1120 条标注用例通过。独立检索区分代理取消、两种超时、直连断开和运单创建结果未知。未安装或调用客户端。测试进程已退出，清理了临时前缀、源码构建目录、独立工具链及缓存。未创建 Docker 资源，清点发现网络 ID 有变化，未操作。

## 2026-12-20 02:30（北京时间）· 排行榜资格人数不变却换了人

**选题**　[奖励名单](scenarios/leaderboard-award-cutoff.md#filtered-release)原有资格交集只核对数量，全榜确认又会按未过滤的成绩排序。把会员 10 换为 55 时，原计数检查通过，150 分的 55 意外入围。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7c79ae4dee2313346e7860c781c62e736053f7f1)增加一次只读脚本核对两份封存明细，先筛资格和分数门槛再定分界，按原批准内容确认席位。

**验证**　macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12 与 SQLite 3.50.4。运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis`，见[接入、命令与输出](../labs/redis-award-eligibility-intersection/README.md#filtered-release)。同人数换人、落选者互挪分、缺键和错版均拒绝。写首席后异常回滚，两名确认者并发只保存一份名单，删缓存后可查原回执。并列、固定和空名册三期分别有 2、1、0 席。另验 100 人边界、优化模式和教程调用。Redis 源码构建、复用二进制与 Valkey 8.1.12 原全榜回归通过。未验证 Valkey 过滤、外部审批或发放积分，原全榜积分流程不能直接接过滤回执。

**检索与清理**　Skill 格式和链接、60 个场景与 1122 条标注用例通过。独立检索区分资格加分、明细变化、原名单重放与逐人发分。未安装或调用客户端。回环实例退出，临时库、源码包和编译目录已清理。未建 Docker 资源，清点发现网络 ID 变化，未操作。

## 2026-12-20 03:00（北京时间）· 退款同毫秒累计与翻页

**选题**　已有部分退款写侧额度保护，补读侧同毫秒默认 RANGE 连算和分页丢期初；不把确认累计当写侧可用额度。

**实测**　OpenAI 托管 Debian 13 x86_64、MySQL 8.0.46、Python 3.12.16/PyMySQL 1.1.2，正常与优化分别 `sh labs/mysql-refund-running-window/verify.sh`。默认按时间 1000/9999/9999 分；稳定顺序＋显式 ROWS 得 1000/6000/9999 分。早分页错成 3999，先累计后续页保住此前 6000、尾余额 0，隔离另笔付款与 UNKNOWN。Skill 结构、原生发现正反、目录 60/1123 均过，无模型调用。无真实支付、写侧预算验证或并发稳定翻页。

**清理**　MySQL 实例、数据、包和本轮驱动已清；无新增 JAR、容器、镜像或共享缓存变化。[教程](../labs/mysql-refund-running-window/README.md) · [MySQL 窗口帧](https://dev.mysql.com/doc/refman/8.0/en/window-functions-frames.html) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/31a7222dab3ce61fe9b25b786598cfaba00f76cf)。

## 2026-12-20 03:00（北京时间）· 榜首没有资格，积分发到一半怎么续？

**选题**　[按名册发积分](scenarios/leaderboard-award-cutoff.md#filtered-wallet)接续上一轮的资格筛选。只有席位回执无法核对封榜和审批依据。[本轮示例](https://github.com/mengxiangsama/middleware-component-lab/commit/d72dad82c419574d870bad7abc8b1a840419d036)将门槛、名册和计分截止一并封存，发布后从原审批恢复，积分库核对整份发放计划。即使换门槛后仍是同一批人，也不能接着发。

**验证**　macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2。运行 `sh labs/valkey-warehouse-leaderboard-ties/verify.sh redis --wallet`，见[接入、查账与输出](../labs/valkey-warehouse-leaderboard-ties/README.md#filtered-wallet)。缓存缺件或换人时拦截，全部丢失重建为 10、9。发布并停掉 Redis 后，10 号入账即退出。错回执和改门槛都被拒绝，两路并发只补 9 号一次，重放零笔。两人各 100 分，无资格的 55 号与未达线的 11 号均为 0。空名册零笔。全榜发分与 Valkey 8.1.12 原榜单回归通过。使用合成名册和专用账户，未验外部审批、历史迁移、第三方冲正或 Valkey 按名册发分。

**检索与清理**　快进保留同期 MySQL 退款窗口改动。Skill 格式、链接、60 个场景与 1125 条标注用例通过。独立检索区分按名册续发、全榜续发与手工补发对账，未安装或调用客户端。测试进程已退出，临时数据库、源码构建、JAR 和驱动已清。未创建 Docker 资源，清点发现一项网络 ID 变化，未干预。

## 2026-12-20 03:30（北京时间）· 供应商只作废第二版报价，成交时就算多收了吗？

**选题**　[订单行核价](scenarios/order-price-reconciliation.md#cancel-revision)已能处理整段暂停。只作废一版时，实测把作废时间直接附在旧报价上会漏掉复核差额，删掉该版则会误改下单时的差额。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8379c8e3e5019c00555c3de82a1bf5f37ccba233)单独接收带版本键的作废日志，保留原成交快照和作废接收时间。

**验证**　macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。在独立环境运行 `python3 -B labs/pandas-effective-price-at-order/verify_cancellation.py`，见[命令、输入和逐行核账](../labs/pandas-effective-price-at-order/README.md#cancel-revision)。C1/a 成交 1290 分，当时差 0，第 7 秒复核回到 1190 分，差 +100。回退到暂停、报价过期或没有剩余版本都不算差额。三次截止共 1368 次逐行核对，十组错误输入拒绝，八处独立错误对照均被检测，三个历史示例回归输出一致。仅实测合成订单离线复核，未接供应商、并发发布或实际退差。

**检索与清理**　Skill 格式和链接、60 个场景与 1127 条标注用例通过。独立检索区分单版作废、整段暂停与当前列表价，核账示例另用 C1，避免与历史补录样例 O1 混淆。未安装或调用客户端。临时测试进程已退出，专用虚拟环境与对照副本已清理。未创建 Docker 资源，观察到一项网络 ID 变化，未干预。

## 2026-12-20 04:00（北京时间）· SQLite 同毫秒运单更正与作废导出

同步 main、根 README、组件目录、Skill、近期变更和发货导出场景。既有导出覆盖 MySQL 渠道排除与权限，未覆盖本地 SQLite 缓存的同毫秒版本裁决。参考 SQLite 官方 SELECT 裸列、窗口函数及官方 window1.test。

OpenAI 云电脑 Debian 13 x86_64，CPython 3.12.16、SQLite 3.55.0。运行 `python3 -B labs/sqlite-shipment-export-revision/verify.py -v` 及 `PYTHONOPTIMIZE=1 python3 -B labs/sqlite-shipment-export-revision/verify.py -v`，各 3 项通过。MAX 时间不变，两条扫描路径选出不同裸列。用业务时间＋来源修订先选状态，1000ms 仅 P2／000022；先筛 READY 会复活 P1。999ms 无记录，2000ms 两单均不导出，西仓互不影响，冲突同修订拒绝写入。仅合成本地读侧，不是历史可见性、生产承运商或 MySQL 验证。

`git diff --check`、Skill 元数据、空目录缺失及项目发现校验通过；目录 60 场景、1128 条用例，仅静态检查，未调用模型。内存数据库关闭；空白目录和临时 Skill 链接已移除。Docker 不存在，无镜像/容器增量，JAR 与基线一致，无依赖缓存改动；仅在云端运行。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e914dbe8105e502fc709ee3ee197b14c20724982)。

## 2026-12-20 04:00（北京时间）· 多架构镜像多了 unknown/unknown，能跳过吗？

**选题**　[目标仓库镜像核对](scenarios/registry-image-platform.md#buildkit-pairs)原先会放行误标为 amd64 的 Docker 引用和复用镜像配置的 in-toto 报告。直接和全树模式均已复现。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4b4371423b99b84a72daf0f0277a7a88f90e5139)让普通检查暂停交接。已约定扁平索引且每个平台各一份证明清单时，用 `--buildkit-pairs` 按原根摘要逐条核对声明。

**验证**　macOS 26.5 arm64、Go 1.24.2、Python 3.13.7、Distribution 3.0.0，运行 `sh labs/oci-registry-platform-gate/verify.sh`，另用 Zstandard CLI 1.5.7 回归小层。见[复现与核对](../labs/oci-registry-platform-gate/README.md#buildkit-pairs)。回环仓库两镜像、两报告、三声明按摘要对应，换序后仍选中正确平台。20 组异常未返回部署摘要。删除 ARM 声明阻断整批交接，改标签后旧根仍失败，补回原字节恢复。合成数据按 BuildKit v0.20.2 文档构造，仅验结构关联，未实跑 BuildKit 构建、验签、云仓库或容器启动。

**检索与清理**　快进保留同期 SQLite 发货导出改动。Skill 格式、链接、60 个场景与 1131 条标注用例通过。独立检索区分随附证明、嵌套索引和 zstd 小层，修正小层已验却仍标待验的路由。未安装或调用客户端。Registry 与测试进程已退出，临时数据、探针、源码及隔离构建目录已清理。未创建 Docker 资源，一项网络 ID 变化未干预。

## 2026-12-20 05:00（北京时间）· Java 月台改约地区时区与偏移核对

同步 main 并读根 README、Skill、组件入口、近期变更和月台预约。已有 Python zoneinfo 及 PostgreSQL 占位方案，未覆盖 Java 入口能解析却隐式改当地时间。参考 JDK 21 ofStrict、Formatter 解析规则、OpenJDK JDK 21u 官方测试。

OpenAI 云电脑 Debian 13 x86_64、OpenJDK 21.0.13.1、tzdb 2026f。运行 `java -Duser.timezone=UTC labs/jdk-zoned-dock-booking/Verify.java` 和 `java -Duser.timezone=Asia/Shanghai labs/jdk-zoned-dock-booking/Verify.java`，均通过。直接解析冬季 10:00→09:00、跳时 02:30→03:30；严格校验错偏移、错地区、缺字段、无效日期和无效区间均保留原预约；秋季两个 01:30 转为 08:30Z 和 09:30Z。真实 JDK 与合成内存写路径，不含 HTTP、数据库、并发或生产预约。

`git diff --check`、Skill 元数据、空目录与项目发现通过，目录核对 60 场景、1132 条用例，未调用模型。Java 源文件模式无保留 CLASS 或 JAR，JAR 与基线相同。Docker 不存在，无镜像、容器或依赖缓存增量；临时发现链接与空白目录已删，仅在云端执行。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/339e867915a289e68c6fcd2d58b9cf0d47306786)。

## 2026-12-20 05:00（北京时间）· 先收到第 3 条同意，再补第 2 条撤回，回流券还能发吗？

**选题**　[定向发券](scenarios/coupon-claim-quota.md#consent-events)的本地授权版本要求按序更新。对照试验按到达顺序覆盖授权，漏掉中间撤回和重投旧同意各误发一张。[本轮示例](https://github.com/mengxiangsama/middleware-component-lab/commit/7f4fb819ab0f6b511cabda8311169d618e2fd4c9)要求同一来源按活动内会员连续编号。缺号或同号异值时暂停新发，补齐后核对批次是否仍属本次报名。

**验证**　macOS 26.5 arm64、OpenJDK 25（目标 17）、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46、RoaringBitmap 1.6.29。运行 `sh labs/mysql-coupon-claim-quota/verify.sh --events`，见[命令、输入与查账](../labs/mysql-coupon-claim-quota/README.md#consent-events)。会员 12 缺号期间被批次 22 排除。补交撤回时断连再重试，批次 21 失效，批次 23 并发只发一张。冲突值均留存，重放已成功请求可查原券。三名会员各得一张，活动计数与券记录一致。普通、有效期、人群和本地授权版本四种模式回归通过。仅使用合成授权事件和小规模历史，未联调授权中心或消息队列，序号齐全也不能证明尾部撤回已到。

**检索与清理**　快进保留同期 JDK 月台预约改动。Skill 格式、链接、60 个场景和 1135 条标注用例通过。独立检索区分授权乱序、本地授权版本、当前资格和普通抢券，未安装或调用客户端。测试进程已退出，临时数据库、发行包、JAR 和驱动已清理。未创建 Docker 资源，一项网络 ID 变化未干预。

## 2026-12-20 05:30（北京时间）· 发货 P95 相差悬殊，发布后还能判断 250 毫秒达标率吗？

**选题**　原例需要统一桶边界，按发货问题检索时也缺少耗时入口。新增[发货调用耗时](scenarios/shipment-latency-slo.md)，对比同边界 P95、共同阈值和 Java 分布合并。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/24e30670672ffb332c05012eade49334441f7613)在两个固定实例上逐个核对阈值桶与总桶，避免只剩快仓时误判达标。

**验证**　macOS 26.5 arm64，Python 3.13.7，Prometheus 与 promtool 3.16.0。[命令和观测](../labs/prometheus-shipment-p95-bucket-merge/README.md#threshold)覆盖七组规则用例及真实回环抓取。合成调用中有一笔恰好 250 毫秒，全队 100/110 达标，约 90.91%。两端抓取均正常，东仓隐藏阈值桶后全队比例消失。补回后等缺样离开一分钟窗口，比例恢复。未接真实发货、动态伸缩或看板。原经典桶规则回归为全队 96 毫秒、错误平均 998 毫秒。另用 OpenJDK 25 独立复跑 [HdrHistogram 2.2.1](../labs/hdrhistogram-replica-percentile/README.md)，1010 笔合成报价合并后 P95 为 10 毫秒，未与 Prometheus 联调。

**检索与清理**　Skill 格式、链接、61 个场景及 1139 条标注用例通过。独立检索区分耗时、成功率和询价截止时间，核对了只有实例 P95 时无法合并的限制。未安装或调用客户端。进程已退出，临时数据库、发行包、JAR 与对照文件已清理。未创建 Docker 资源，未干预其他网络变化。

## 2026-12-20 06:00（北京时间）· Java 合并询价的在途登记归属

同步 main，查根 README、组件入口、Skill、询价已有教程和近期变更。现有 CompletableFuture/Caffeine 已验调用方超时隔离，尚未验证上游退休后旧回包删除同键新任务。参考 Java ConcurrentHashMap、CompletableFuture API 与 OpenJDK 官方实现。

OpenAI 云电脑 Debian 13 x86_64 / OpenJDK 21.0.13.1；`timeout 12s java labs/jdk-quote-flight-ownership/Verify.java` 三次通过。实际单线程回调执行器在第 2 次已登记后交付旧回包。按键删除触发第 3 次；按登记对象原子删除只发起 2 次，并拦住旧定时通知。原等待者超时，正常两名等待者收到修订 2、1200 分。仅本地合成报价、逻辑发起分支，不含 HTTP、实际计费、压测、多实例与缓存发布。

`git diff --check`、Skill 元数据、空目录和项目发现及目录核对通过（61 场景、1140 条用例），未调用模型。执行器关闭，临时发现链接及空白目录已移除，无保留 CLASS、JAR 增量或共享缓存改动；无 Docker、镜像及容器增量，仅使用云电脑。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b7518313f2dffce9fae60b09d41eb1be1863fc6c)。

## 2026-12-20 06:30（北京时间）· 错过上限告警，支付积分待确认数为零，哪些订单需要核查？

**选题**　[订单送积分](scenarios/paid-order-reward.md#reward-audit)原先按在线通知找回坏消息。值班端离线时，已发未确认和写入失败都可能耗尽重试。[本轮示例](https://github.com/mengxiangsama/middleware-component-lab/commit/ac17b902d993e04cf5477b9fe99dac06577b71ec)按预先记录的流创建时间和发布区间，核对同一份账本快照。核查不推进消费，也不自动发分。

**联调与回归**　macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。见[命令、结果和限制](../labs/nats-jetstream-sqlite/README.md#reward-audit)。未订阅通知时，四条发布分别缺隔离、未见入账、首笔匹配、换号匹配，只有一笔 20 分。补存隔离并另行重发核准订单后两笔共 120 分。还验证了在途别名、批内矛盾、缺首笔绑定、并发写入时的只读快照、原文缺号和同名重建。删除奖励流水的反例中，新号最初被误判为未见，补查旧回执后新旧号均提示查账。五个新增测试连续两遍和竞态检测通过，全包 14 个顶层测试及 go vet 通过。合成支付、回环单节点，未验证生产清单、告警归档或保留原创建时间的克隆。

**检索与清理**　Skill 格式、链接、61 个场景和 1144 条标注用例通过。独立检索核对了换号未绑定、漏收告警和同单换人，未安装或调用客户端。测试进程已退出，文件流、SQLite 文件和本轮独立 Go 缓存均已清理。未创建 Docker 资源，未干预其他网络变化。

## 2026-12-20 07:00（北京时间）· MySQL 发货单有序明细数组

同步 main、根 README、组件入口、Skill、发货分页及 jOOQ/H2 相关例程、近期提交。补真实 MySQL 数据库内聚合完整明细与空单语义，避免把 H2 语法当 MySQL 保证。参考 MySQL 8.0 聚合与默认帧、8.0.46 官方窗口 JSON 测试。

OpenAI 云电脑 Debian 13 x86_64 / CPython 3.12.16 / MySQL 8.0.46 / PyMySQL 1.1.2，真实回环 TLS 实例。隔离下载固定包后，复用本轮 LAB_MYSQL_ROOT、LAB_LIBAIO_DIR、LAB_PYMYSQL_DIR，运行 `sh labs/mysql-shipment-json-details/verify.sh` 及 `PYTHONOPTIMIZE=1` 复跑。101 三行 10/20/30、1000 分，两条相同 SKU 未合并，前导零与十九位运单保留；102 空数组，103 下一页，另一租户不混入。错误默认帧首行只有 10，LEFT JOIN 补位聚合为 [null]。只验单查询及合成数据，无生产、驱动映射、跨页快照或性能验证。

`git diff --check`、Skill 元数据、空目录与项目发现、61 场景 1145 用例通过，未调用模型。MySQL 实例、数据库及本轮下载包和驱动已清理，无残留 mysqld；临时发现链接和空目录已清，JAR 和基线一致；无 Docker/镜像/容器、未改共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b637929d9e9213943d560ef8b2162501f7a37ad4)。

## 2026-12-20 07:00（北京时间）· 四位卡价回填成功，总额相同就能切报表吗？

**选题**　[卡价精度](scenarios/card-price-precision.md#checked-backfill)原例能复现扩列无法恢复旧值，但缺少可执行的回填校验。原转换路径把 12.34019 存成 12.3401，还接受了超出目标声明位数的金额。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/517ee1e720f6cac3fbf66f2cd79e50e110c713ba)在写入前按列检查冻结批次，写入后按事件核对前价、后价和独立变动额。

**联调与回归**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13 TLS 和 ClickHouse 22.8.21.38 MergeTree。三次运行 `python3 -B -u labs/mysql-clickhouse-card-price/check_docker.py`，[核对命令和证据](../labs/mysql-clickhouse-card-price/README.md#checked-backfill)覆盖第五位非零整批拒绝、末尾零和正负边界。第二行触发约束后首行仍在，拒绝原表追加，新表重跑四行一致。变动额保留来源的 0.0098，未用端点相减得到的 0.0100 替代。行数相同的重复漏行和合计相同的金额互换均被识别。复跑原例扩列、混合精度和八位整数用例。仅验证独占表与合成小批，未测在线迁移、分片、并发切换和真实报表。原 Linux 启动脚本只查语法。

**检索与清理**　快进保留并发的发货单 JSON 聚合改动后复验。Skill 格式、链接、61 个场景及 1149 条标注用例通过。独立检索可区分回填核账、旧值丢失和日末估值，未安装或调用客户端。测试进程已退出，本轮 12 个容器已移除，私有驱动、探针和合并临时文件已清理，保留已有镜像。

## 2026-12-20 07:30（北京时间）· 活动停领删了缓存，旧入口为什么又回来了？

**选题与修复**　原例只验证 Memcached 的 30 天过期边界，缺少[停领、改版与原请求重试](scenarios/coupon-claim-quota.md#campaign-cache)的接入证据。在这台 Mac 上，原构建命令用 `sha256sum -c` 读标准输入失败。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0dba7ad77afceb5636a340986c1c0acdbe617d6d)改用 Python 核对相同的三个固定摘要。展示按活动版本查文案，领取在 SQLite 写事务中先找原券，再判断新发资格。

**联调与回归**　macOS 26.5 arm64、CPython 3.13.7、Memcached 1.6.46、SQLite 3.50.4。运行 `bash labs/memcached-coupon-expiry/verify.sh` 及两次独立执行最终验证程序，见[命令、结果与核账](../labs/memcached-coupon-expiry/README.md#campaign-cache)。45 天相对秒写成功立即未命中，绝对截止可读回。运营持锁停领时新领遇忙，停领提交后无版本键被慢查询写回，重试仍拒发。原请求查回券 1。重开后第 1 版旧页被拒，改用第 3 版取得券 2。另验漏升版、停领回滚、命中时缩短截止、自然到期、重开文件核账，以及错误摘要和优化模式拒绝。仅单文件、双连接合成时序与每人一张，未覆盖 MySQL 总量、多发布者、真实网络丢包或终端。

**检索与清理**　Skill 文件格式、链接、61 个场景与 1154 条标注用例通过。独立检索区分活动停领与已领券到期，未安装或调用客户端。五次临时 Memcached 确认退出，数据库、构建产物与下载归档已移除。本轮未创建 Docker 资源，基线对比发现网络 ID 一增一减，未干预。

## 2026-12-20 08:00（北京时间）· DuckDB 运费文件换序与逐票挂账

同步 main，查根 README、Skill、组件入口、发货 CSV 逐票与费用核对例程和近期提交。既有同结构出库清单核对不示范将不同字段的两份文件关联；补 POSITIONAL JOIN 在独立排序下金额不变却错归仓。参考 DuckDB 官方连接说明、v1.5.0 positional join 实现与用法。

OpenAI 云电脑 Debian 13 x86_64，CPython 3.12.16、DuckDB 1.5.0，用本轮独立 pip 目标。运行 `python3 -B labs/duckdb-freight-positional-join/verify.py -v`，另 `PYTHONOPTIMIZE=1` 复跑，均 2 个测试通过。真实临时 CSV：按位置东 2100、西 300，按账户和文本运单键核对得东 1500、西 900，总额均 2400 分。同票跨账户、前导零保留；等量换成重复票或未知票、空金额均拒绝。仅合成账单与读侧，无真实来源、并发发布或落账。

`git diff --check`、Skill 元数据、空目录与项目发现、61 场景 1155 用例通过，无模型调用。DuckDB 连接和临时 CSV 已关闭清理，本轮安装目录已删，临时发现链接和空目录已删；JAR 与基线一致，无 Docker/镜像/容器及共享缓存改动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b876684b485d11cae5c2e616a3ce071afc37fe0d)。

## 2026-12-20 08:00（北京时间）· Maven 发行包下载 403，预置 ZIP 能让商品导入测试跑起来吗？

**选题**　上次推送[首轮下载返回 403](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/50554766764/job/155991594751)，Verify 跳过，重跑成功。现有安装器只支持在线取包。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/88c48f8f8b9409e4ad85019aee2025da3b7f5a9c)提供[显式指定已批准原包](scenarios/java-ci-maven-bootstrap.md#approved-zip)的入口，仍按 Wrapper 固定摘要验证私有副本。默认下载方式和 Actions 工作流保留，403 不会自动转归档。

**联调与回归**　macOS 26.5 arm64、OpenJDK 17.0.16、Python 3.13.7、curl 8.7.1、Wrapper 3.3.4、Maven 3.9.11。按[复现命令与报告](../labs/maven-wrapper-bootstrap/README.md#approved-zip)运行 verify.py、verify_ci.py 和 verify_preloaded.py。回环 403 一次即停，429、503、冷热缓存和坏 POM 回归通过。预置包无 curl 调用，改摘要和五种错误输入均拒绝，修复后新目录安装。空依赖库离线缺 clean 插件，未执行测试。联网准备后换独立安装、用户目录与工程，离线重跑 jsoup 1.24.1 供应商目录用例，Surefire 报告两项通过、零跳过。核对 CRATE-42 价格 29.90、PAD-08 价格 8.05、侧栏排除与描述清洗。仅同机 Maven 离线模式和合成 HTML，未测物理断网、跨机恢复或全仓离线构建。

**检索与清理**　快进保留并发的 DuckDB 运费核账与索引后复测。Skill 格式、链接、61 个场景和 1159 条标注用例通过，独立检索区分 403、持续 429 和插件缺失。未安装或调用客户端。临时服务已退出，原包副本、解包目录、工程和私有依赖已清理。未创建 Docker 资源，观察到其他网络 ID 一增一减，未干预。

## 2026-12-20 08:30（北京时间）· 到期关单死锁回滚后付款，还能归还库存吗？

**选题**　[多商品关单](scenarios/order-unpaid-timeout.md#pg-deadlock)已经按 SKU 排序，待办仍缺另一条写入路径逆序取锁时的恢复。原分页器会把死锁抛给调用方。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3a29471d0f937f83cf20085974bfd9f604d9bc2e)保留默认行为，允许显式启用有限重试。只在整单回滚后退避，再按原截止点检查是否仍然待付。次数耗尽先处理其余候选，下轮从头补扫。

**验证**　macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。运行 `sh labs/postgres-order-timeout-close/verify.sh --deadlock`，完整下载与两次预取复验一致。见[接入和核对结果](../labs/postgres-order-timeout-close/README.md#deadlock-retry)。观察到双向等待和关单方收到 40P01。D1 整单重试只还一次，D2 在两次尝试间付款，库存保持 12/23。D3 连续两次死锁，D4、D5 仍能关单，重扫 D3 后库存 16/28/33。D6 锁超时直接延后，缺行仍抛错。另验文档调用、原单 SKU、分页和多 SKU 回归。只在隔离实例控制检测时机，未测真实扣款、跨库、调度和高并发吞吐。

**检索与清理**　Skill 文件格式、链接、61 个场景和 1163 条标注用例通过。独立检索区分扣库存、关单死锁、锁超时和关单后扣款，未安装或调用客户端。首次下载测试的本机进程记录中断，该次未计入结果，核对退出后重新下载实测。回环实例均退出，数据、发行包、解包目录、驱动和临时副本已清理。未创建 Docker 资源，其他网络 ID 一增一减，未干预。

## 2026-12-20 09:00（北京时间）· MySQL 首页未知渠道和总计

同步 main，读 README、Skill、组件入口、MySQL 首页访问和多店口径、ClickHouse 旧版聚合及近期提交。补 MySQL 的真 NULL 维度与 ROLLUP 汇总 NULL 区分，避免给 ClickHouse 版本直接套 MySQL 写法。参考 MySQL 8.0 GROUP BY 修饰及 8.0.46 官方 olap.test。

OpenAI 云电脑 Debian 13 x86_64 / Python 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46。运行 `sh labs/mysql-visit-channel-rollup/verify.sh` 及 `PYTHONOPTIMIZE=1` 复跑，均通过；使用本轮隔离下载的固定 MySQL、libaio 与驱动。GROUPING=0 的真未知 2 次/1 人/1 次未登录，GROUPING=1 的总计 7 次/2 人/2 次未登录。直接加渠道 UV 错为 4；只筛未知时总计覆盖筛选范围，另一店隔离、半开窗右端排除、无数据无行。不含采集端、Quick BI、跨店身份或生产压测。

`git diff --check`、Skill 格式、空目录与项目发现、61 场景 1164 用例通过，无模型调用。临时 mysqld、数据目录、下载包和驱动、发现链接和空目录清理，无残留进程；JAR 与基线相同，无 Docker/镜像/容器或共享缓存改动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c8bf327a7ac097efd9c06cabafd459202c4c5035)。

## 2026-12-20 09:00（北京时间）· 为晚来的签约店留下两次询价机会

**选题**　[多入口报价](scenarios/quote-request-quota.md#reserved-shop)原有单店上限，仍可能被几家店合用完账号总量。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6c3661fc0401cc98ce6cee14f068639770f7a4e5)在同一固定窗口核对指定门店尚未使用的保底，允许它竞争公共部分。若不愿留空额度，继续用普通双层计数。

**验证**　macOS 26.5 arm64、JDK 17.0.16、Maven 3.9.11、Redisson 4.8.0 与 Valkey 8.1.12。[命令与断言](../labs/redisson-shared-rate/README.md#reserved-shop)覆盖保底 5 项和模块共 24 项，均通过。60 秒窗内三个普通店经两入口并发 12 次，3 次到达合成供应商，晚来的 A 再获 2 次。A 先来最多用 3 次，供应商返回 503 也算一次。5 秒换版场景中，调高 A 的单份计数后，D 从 429 变为 503，换窗后恢复到 200。只测单节点、同一 JVM 两个 HTTP 入口的出站许可，未测真实计费、成功率保证、多店或滑动窗保底。

**检索与清理**　Skill 格式、链接和 61 个场景的 1168 条标注用例通过。独立检索区分供应商失败、保底拒绝和滚动限流，另查仓区拣货配额与结算询价超时。未安装或调用客户端。本轮测试进程均已退出，已清理临时 Valkey、源码包、编译目录与 JAR。未创建 Docker 资源，复核时发现一项网络 ID 更替，未操作。

## 2026-12-20 09:30（北京时间）· 按发货单整组交付工作表

**选题**　[发货明细导出](scenarios/shipment-header-pagination.md#xlsx-whole-shipment)按行换表时可能把一张单拆给两个仓管。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3bde28cb016b51024a51a0f2bf405d4d00d0280d)在门店 SQLite 同一快照内计数、读取和写出，余量不足时整单换表，无运单的主单留一行。允许拆单时可以继续逐行写出。

**验证**　macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、POI 6.0.0、SQLite 3.53.4、Xerial 3.53.4.0。[命令与读回结果](../labs/apache-poi-shipment-export/README.md#xlsx-whole-shipment)覆盖分组 6 项，全模块 11 项通过，无跳过。第一表 1,048,574 条，第二表两票均属下一单，逐行核对五列。单组 1,048,576 条拒发。另验并发换号、旧任务迟到、空单、孤立票和第二表错误后重试。独立 Worker 排除误混的插件依赖后，另用 ZIP 和 XML 核对成品。读回是测试步骤，仅验本机单库和合成数据，未验跨库冻结、MySQL 整组交付、生产授权或对象存储。

**检索与清理**　Skill 格式、链接和 61 场景的 1173 条标注用例通过。独立检索区分按票换表、整单交付和原件重下，保留跨库恢复缺口，另查上传漏尾行与授权筛选。未安装或调用客户端。进程均已退出，临时库、工作簿、POI 临时文件、专用 Maven 目录及构建产物已清理。未创建 Docker 资源，清点发现一项网络 ID 更替，未操作。

## 2026-12-20 10:00（北京时间）· SQLite 发货整批登记的定向判重

同步 main，查根 README、Skill、组件入口、发货导入（MySQL、SQLite 保存点及已有 UPSERT）和近期提交。补齐要求整批提交时通用 IGNORE 把坏件数吞掉的对照。参考 SQLite ON CONFLICT、UPSERT 与官方 UPSERT 测试。

OpenAI 云电脑 Debian 13 x86_64、Python 3.12.16、SQLite 3.55.0。运行 `python3 -B labs/sqlite-shipment-targeted-replay/verify.py -v` 和 `PYTHONOPTIMIZE=1` 复跑，各 2 项通过。通用 IGNORE 无异常提交 1/2；目标唯一键及内容核对让坏件数批 0、修好 2、原样新增 0。同号改件数和第二唯一键冲突回滚本次合法新增，另一账户独立。合成文件库两连接独立读验证，不含竞争、HTTP、承运商或 MySQL。

`git diff --check`、Skill 元数据、空目录与项目发现、61 场景 1174 用例通过，无模型调用。连接关闭，SQLite 文件及临时目录、发现链接清理；JAR 与基线相同，无 Docker/镜像/容器、未改共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/55751f99dc94dbf4b4c86ad28e3ff4efcc132253)。

## 2026-12-20 10:00（北京时间）· 蓝集群漏采时不能借用绿集群的成功

**选题**　[发货成功率](scenarios/shipment-success-ratio.md#cluster-ratio)原规则面向单集群。在多集群下，名单只有蓝侧、抓取只有绿侧同名进程，原查询实抓复现 100%。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0f69ca3b9925656ef6fdff8dc11a4e8672dc86d6)把集群保留到每一仓的结果，身份不清时拒绝显示。无集群标签的单集群仍可沿用旧查询。已有集群标签的看板应复核选择器和图例。

**验证**　macOS 26.5 arm64、Python 3.13.7、Prometheus 和 promtool 3.16.0。[规则样本、回环抓取和命令](../labs/prometheus-shipment-ratio-coverage/README.md#cluster-ratio)验证 16 条规则。身份错配时两侧均无值，补齐后蓝侧全失败为 0%，绿侧 100%。蓝侧名单过期只隐藏蓝侧。未标集群时同仓两侧暂停，普通和优化模式分别在第 154、151 秒观察到恢复，西仓各阶段 80%。另验原分类漏报、计数冻结和缩容三条抓取路径。仅测一份共享名单、本机合成端点和请求尝试，未接生产集群或验证最终妥投率。

**检索与清理**　Skill 格式、链接、61 场景和 1178 条标注用例通过。独立检索区分同名订单实例告警、发货成功率和 P95。未安装或调用客户端。6 个测试实例和回环端点已退出，已清理临时 TSDB、配置、发行包及对照文件。未创建 Docker 资源，发现一项网络 ID 更替，未操作。

## 2026-12-20 10:30（北京时间）· 领奖进程首发前退出，两个 Worker 能否同号恢复

**选题**　[循环领奖](scenarios/repeatable-reward-claim.md#before-send-crash)已验证到账丢回包。进程提交发送资格后、发请求前被终止，也可能查到 404。两者的账务状态不同。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ed4fa810b74b73d38ede5570bb18613edfe55ec)补齐这个待办，要求核清未入账、已批准同号重提且服务端能在整个窗口内幂等处理。只有 404 就保留原轮继续核对。

**验证**　macOS 26.5 arm64、CPython 3.13.7、MySQL 8.0.46 InnoDB、PyMySQL 1.1.2。运行 `sh labs/mysql-repeatable-reward-claim/verify.sh --before-send`，预解包两次和全新下载一次均通过。[实测与核对方法](../labs/mysql-repeatable-reward-claim/README.md#before-send-crash)记录发送子进程被 SIGKILL 后零 POST、零流水、仍为 110/10，撤回、换号和错误审批均未放行。两个恢复线程同号 POST 两次，余额和进度各观察到两个会话等待，最终一条流水、余额 5、进度 110/20。默认模式、`--void`、`--external`、`--external-void` 回归通过。仅验同一实例分库分账号、合成积分回环 HTTP 和测试审批。未接真实钱包、审批及跨主机调度。

**检索与清理**　Skill 格式和链接、61 个场景及 1182 条标注用例通过。独立检索区分首发前退出和到账丢回包，另抽查报价拒绝不扣额度。未安装或调用客户端。本轮测试进程已退出，临时实例、数据、下载包和驱动已清理。未创建 Docker 资源，复核时一项网络 ID 变化，未干预。

## 2026-12-20 11:00（北京时间）· CSV 运单增量区分不改和清空

同步 main、根 README、Skill、组件入口、已有 CSV 字段校验与 JSON/ClickHouse 运单全量增量方案、近期提交。补供应商 CSV 的空值歧义及 Python 读端版本行为，参考 CPython 官方 csv 3.12、3.13 文档及 GitHub 上的标准库测试。

OpenAI 云端 Debian 13 x86_64。运行 `python3 -B labs/python-csv-tracking-actions/verify.py -v`（CPython 3.12.16）、同版本 `PYTHONOPTIMIZE=1`，再 `python3.13 -B`（3.13.5）；各 2 项。QUOTE_NOTNULL 在 3.12.16 读取两种空为同一空串；3.13.5 配相同模式恢复 None 与空串，默认方式两版无差别。显式动作保留 000042、清掉旧号、换 000007，两版一致；坏动作、重复、缺列或未知包裹保留旧状态。仅真实 CSV 与内存候选，无 DB、Excel、生产承运商或并发交付。

`git diff --check`、Skill 元数据、空目录与项目发现、61 场景 1183 用例通过，无模型调用。临时 CSV、发现链接和空目录已清，无保留 PYC、JAR 增量或共享缓存改动；无 Docker/镜像/容器。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/387e09964a22e9b753e66b5a1c915ecc851b4da5)。

## 2026-12-20 12:00（北京时间）· Bash 清单进程替换与失败退出

同步 main、根 README、组件入口、Skill、近期提交及已有 findutils/zstd 管道、清单核对教程。补不是管道成员的进程替换：完整字节一致也会掩盖生成命令非零退出。参考 Debian 收录的 GNU Bash 手册及 GNU cmp 退出状态说明。

OpenAI 云端 Debian 13 x86_64，Bash 5.2.37、GNU diffutils 3.10、coreutils 9.7。运行 `timeout 12 bash labs/bash-shipment-process-substitution/verify.sh` 连续 3 次。开 pipefail 的反例中 cmp 为 0、生成方为 17；显式等待并暂存后，17、内容错配 1、输入读取错 2 均保留旧一票。生成成功且比对一致时才发布恰好两票。真实本机进程和文件，合成来源，无实际封账、并发发布或断电验证。

`git diff --check`、Skill 元数据、空目录与项目发现、61 场景 1184 用例通过，无模型调用。候选目录、夹具与项目发现链接均清理；无 JAR 增量、Docker/镜像/容器或共享缓存改动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fa8efa276b50edc324823fa3275417458261eec2)。

## 2026-12-20 12:00（北京时间）· 打包台换班时，旧进程手里的包裹还能登记吗？

**选题**　[打包台在线注册](scenarios/warehouse-quota-reload.md#etcd-packing-station-lease)能保护新班次的在线键，旧任务仍可能拿着先前的查询结果写入包裹库。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ecfc855dc284afad550b52cf4d25aa83b6d558fd)在[计划换班](scenarios/warehouse-quota-reload.md#station-handover)时先暂停登记，再切换在线键。登记事务核对派单时的代次、进程和租约。

**验证**　macOS 26.5 arm64、CPython 3.13.7、etcd 3.6.8 单节点、SQLite 3.50.4。指定 `ETCD_BIN` 后运行 `python3 -B labs/etcd-packing-station-lease/verify.py --handover` 三次。[命令与断言](../labs/etcd-packing-station-lease/README.md#station-handover)核对 P1 先占写锁，换班遇忙重试后暂停两班。真实 etcd 条件事务成功后注入超时，重开库确认 B。无保护表接受 A 的 P2，受保护表只留 B 的一条，提交前回滚、同号重扫与改订单冲突均符合预期。迟到的确认未启用下一代，P3 只接受新 A。原修订变化、租约不符和键缺失都保持暂停，未写 P4。回归租约自然到期与路由删除重建。仅验同机共享库与合成包裹，未验真实掉线、失联自动停写或物理出库。

**检索与清理**　合入并发的 Bash 发货清单对账提交后，复核 Skill 格式、链接、61 个场景和 1188 条标注用例均通过。独立检索区分旧地址仍在线、旧班次迟到登记与发货任务心跳过期，未安装或调用客户端。临时节点、SQLite 文件、下载包和解出的可执行文件已清理。本轮未创建 Docker 资源，复核发现一项网络 ID 变化，未干预。

## 2026-12-20 12:30（北京时间）· 旅行装的搜索别名如何与普通装同时生效？

**选题**　[商品标题搜索](scenarios/product-title-search.md#grouped-aliases)缺少多组独立问法。用原接口连续发两组，普通装从三件退到一件。把五句合成一组，普通装和旅行装又都命中五件。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c5d9146fdb0629ecd38c78f2c3c706d46c0a9215)按组构造短语查询，逐句验原始货号、分组结果和对照，整版切换。

**验证**　macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Lucene 10.6.0 SmartCN。执行 `./mvnw -B -ntp -f labs/lucene-query-synonyms/pom.xml clean test`，分组 6 项、全套 21 项通过，备好依赖后离线复跑全套也通过。[接入与证据](../labs/lucene-query-synonyms/README.md#grouped-aliases)中普通装、旅行装、充电器命中 3、2、2 件。撤旅行组后为 3、1、2 件，原查询仍命中两件。候选索引只删旅行装一件仍被拒，确认撤组后才通过重验。独立副本运行接入片段，另三个副本分别去掉跨组货号核对、同版内容比较和换索引重验，对应断言均失败。仅验单 JVM 内存索引和合成目录，未验重启、多机同步、跨组共用货号或线上相关性。

**检索与清理**　Skill 格式、链接、61 个场景及 1193 条标注用例通过。独立检索区分多组清单与九种搭配只批三种，另抽查门店报价被拒时的计次边界。未安装或调用客户端。本轮测试进程已退出，临时副本、独立 Maven 目录与构建产物均已清理。未创建 Docker 资源，复核时一项网络 ID 变化，未干预。

## 2026-12-20 13:00（北京时间）· MySQL 未付款关单毫秒截止

同步 main，读根 README、组件入口、Skill、近期提交与同库库存、定时扫描和 Broker 唤醒方案。选取整数秒差把未来 1ms 误作到期的未覆盖条件。参考 MySQL 8.0 日期时间函数及 8.0.46 官方实现。

OpenAI 云端 Debian 13 x86_64、Python 3.12.16、MySQL 8.0.46、PyMySQL 1.1.2；本轮固定依赖下载到隔离目录。运行 `sh labs/mysql-order-timeout-millisecond/verify.sh` 及 `PYTHONOPTIMIZE=1` 复跑。未到期 1ms 与 500ms 秒差均为零，错误能更新并回滚；直接比较前者提前 0 行、恰到期 1 行，重试不再变化，已付与跨店同号保持原状。仅真实数据库内合成条件，未测试并发、库存、支付渠道或调度。

`git diff --check`、Skill 元数据、空目录与项目发现、61 场景 1194 用例通过，未调用模型。停止并清理临时 MySQL、数据及本轮下载包与驱动；无残留进程、JAR 增量、Docker/镜像/容器或共享依赖缓存改动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5ea7eb02c1ff2f025e3b399fa873633ae65b7b5a)。

## 2026-12-20 13:00（北京时间）· 用券后总额对得上，怎样查出一行少记、另一行多记？

**选题**　[历史订单核价](scenarios/order-price-reconciliation.md#discount-audit)能解释晚到报价，但只看单价无法判断折后商品行入账是否正确。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a5de4f2331ecaee9426af82a6eb7e43c5d8c135f)复用限品券和整单满减的原行定稿，用订单号与行号连接独立行账，分别计算每件的报价差和每行的入账差。只有整单回执时，行间差异未知。

**验证**　macOS 26.5 arm64、CPython 3.13.7、MySQL 8.0.46 InnoDB TLS、PyMySQL 1.1.2、pandas 2.2.3、NumPy 2.2.6。[联调命令和输出](../labs/mysql-order-discount-allocation/README.md#discount-audit)在预解包环境两次、全新下载一次通过。两件各 49 分减 1 分，整行应付 97 分。入账从 50/50/97 改为 49/51/97，总额仍为 197 分，逐行差额为 −1、+1、0 分。晚到改价只改变复核单价差。另验撤价、缺行重行、表头不平和修正后乱序重放。原分摊、按生效时间取价、双时点回放、撤价及单版作废均回归。合成订单和账表，未接支付或退款，三份输入同时漏行仍需独立清单。

**检索与清理**　Skill 格式、相关本地链接、61 个场景与 1198 条标注用例通过。按问题查到[逐行核对](../labs/pandas-effective-price-at-order/discount_audit.py)及[联调断言](../labs/mysql-order-discount-allocation/verify_discount_audit.py)。另抽查限品券门槛和提前一毫秒关单，分别命中结算与超时场景。未安装或调用客户端。保留并发提交的毫秒关单示例和记录。四个本机临时 MySQL 实例已退出，数据、下载包和隔离依赖已清理。未创建 Docker 资源，清点发现网络 ID 有变化，未操作。

## 2026-12-20 14:00（北京时间）· Java 满减同价门槛冲突
**选题理由**　已有 MySQL 适用范围、满减叠加和下单版本案例；Java 配置加载到报价之间，尚无同一活动版本的数值同门槛按导入顺序覆盖的实测。新增[可运行示例](../labs/jdk-promotion-tier-conflict/README.md)。

**环境与结果**　OpenAI 管理的 Linux x86_64 云电脑、OpenJDK 21.0.13.1，运行 `java labs/jdk-promotion-tier-conflict/Verify.java` 与 `java -ea labs/jdk-promotion-tier-conflict/Verify.java`。输入先后互换，错误实现对 ¥100 报 ¥82 或 ¥88；统一分位并拒绝同门槛后，两种冲突顺序、同减额重复和超分位候选均不能替换现行版，¥100 仍应付 ¥90，修正发布后才变 ¥85。实测门槛上下界及旧版本拒绝。仅单进程合成样本，未联调 MySQL、优惠券核销或生产运行。

**检查与清理**　Skill 格式校验、项目发现正反例、61 个场景和 1199 条目录检查通过，未调用模型。无 Docker，未下载镜像或依赖，无新增 JAR，与基线一致；发现检查临时入口和空运行目录已移除。未接触用户设备、共享缓存或旧镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d438d427d28bf1323512e6520b7e226be3807ee)。

## 2026-12-20 14:00（北京时间）· 宽车要换月台，目标台检修一分钟怎么办？

**选题**　[卸货月台](scenarios/dock-slot-booking.md#bay-transfer)的共享名额可跨台改约，但无法保证相邻两位。固定车位原先只支持同台改期。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83a344feed72df9e9b6223deda269d8a7b4201dd)新增按原时段、原宽度改到指定月台的入口。调度服务按统一顺序锁两台，检查整段可用的核准组合，更新原预约和回执。司机看当前有效预约，重试回执保留原决策。

**实测**　macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[接入、查询与输出](../labs/postgres-dock-slot-exclusion/README.md#bay-transfer)及[并发断言](../labs/postgres-dock-slot-exclusion/verify_transfer.py)两次完整运行结果一致，原回归通过。目标台中途检修一分钟时仍保 A 台 1+2。解除后原号重试仍拒绝，新号成功转 B 台 3+4。实测六次阻塞，覆盖原位复用、回滚、检修竞争、两人改派、同号重试和反向等锁。锁超时无回执，返回原台后拒绝过期取消。另在隔离库核对教程片段和两条 SQL，六种错误改法均被检测。仅同库合成预约，未接门禁或自动择台。

**检索与清理**　Skill 格式、相关链接、61 个场景和 1203 条标注用例通过。按问题定位跨台改派，另查同台互换、共享容量、满减同价门槛。未安装或调用客户端。快进保留并发的 Java 满减门槛提交。五个隔离实例均已退出，已清理临时数据库、JAR、驱动及对照副本。未创建 Docker 资源，清点发现网络 ID 有变化，未操作。

## 2026-12-20 14:30（北京时间）· App 和网页都有 007，D30 究竟留住了谁？

**选题**　[注册留存](scenarios/signup-cohort-retention.md#account-map)已有统一会员号下的分端收件，端内重号与同人多号仍会让直接去重算错。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fd2286850134c926bd00f85bde04807366dcf330)把访问版本绑定到一份已核准的账号表。先按来源和本地号查会员，再按观察日和会员去重。网页缺一条映射时整件回滚，不把覆盖不足的队列计入分母。

**实测**　macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4、真实 Parquet 与本地文件库。两次完整运行[收件与发布用例](../labs/duckdb-cohort-retention/verify_accounts.py)，并在独立库执行[调用片段和查询](../labs/duckdb-cohort-retention/README.md#account-map)。五条访问直接拿端内号对注册表只能匹配 2/3，核准后为 3/3。更正一条网页归属并换版后为 2/3，重开库仍能复核旧报的 3/3。另验同号冲突、漏映射、封空、少行拒发。原五个观察窗口、来源排期、注册换版、发布竞争与恢复均回归。映射用例只覆盖合成账号的 App 和网页 D30，未接真实身份服务、盘中换绑或 BI。

**检索与清理**　Skill 格式、相关链接、61 个场景与 1207 条标注用例通过。按业务问题定位[账号映射](../labs/duckdb-cohort-retention/accounts.py)，另查注册日更正、缺网页和账号合并后的首付统计。未安装或调用客户端。临时库、Parquet、驱动与对照脚本均已清理。未创建 Docker 资源，清点发现网络 ID 有变化，未操作。

## 2026-12-20 15:00（北京时间）· SQLite 发货日期拒绝串月
**选题理由**　发货导入已有 Excel 文本编号、跨时区和整批回滚；补 SQLite 暂存中本地日历日的空值与非法日滚动。[可运行示例](../labs/sqlite-shipment-calendar-date/README.md)。

**运行结果**　OpenAI 管理的 Linux x86_64，CPython 3.12.16、SQLite 3.55.0。运行 `python3 -B labs/sqlite-shipment-calendar-date/verify.py` 和 `PYTHONOPTIMIZE=1 python3 -B labs/sqlite-shipment-calendar-date/verify.py`。宽松检查将 2026-02-30 记为 2026-03-02，普通等式 CHECK 放过函数返回 NULL 的坏月份。固定格式、NOT NULL、日期往返检查阻止 10 种坏输入并整批回滚，旧票不受影响。修正后闰日 1 票、平年二月底 2 票，重复提交不增加数据。不含实际承运商文件、MySQL、并发和生产日报。

**检查与清理**　Skill 格式校验、项目发现正反例、61 场景及 1208 条目录检查通过，无模型调用。内存库已关闭，临时项目入口和运行目录已清理；无 Docker、无下载镜像或依赖、无新增 JAR，和基线一致，未接触用户设备或共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83e246ea9a559e78216d5ed4a26e74698c91c2c9)。

## 2026-12-20 15:00（北京时间）· 同一商品两个缓存都命中，刷新后价格却回退

**选题**　[公开价切换](scenarios/box-list-price-view.md#public-cache-pool)已有单网关慢回源晚写的对照，仍缺两台网关各选一版的证据。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2dfbf4d9831994bbe3ebe83d2b560952a3f710bf)复现 A 命中 ¥219 后 B 命中 ¥199，再由一个入口统一选版。发布前逐台绕过缓存核对报价，探测结果不写入缓存。

**验证**　macOS 26.5 arm64、NGINX 1.28.0 三实例与 Python 3.13.7 回环 HTTP 报价源。[命令和输出](../labs/nginx-product-cache-lock/README.md#price-pool)记录普通模式两遍及优化模式一遍。B 仍能命中新价，回源却先缺版、再返回同版错价，两次均保留 17。修复后切到 18，再以 19 恢复旧价，每次跨两台读四次全部命中，未新增回源。分别移除禁止写入、绕过读取和键中版本的对照均暴露对应错误。复测原缓存锁开关、等待超时、锁龄晚写和推荐页版本键。只测同机单入口、一个合成商品和旧 worker 退出后的新读，未验证真实报价库发布、多入口或在途撤回。

**检索与清理**　Skill 格式和链接、61 个场景和 1212 条标注用例通过。独立检索区分跨节点混价、同节点晚写、等锁超时和会员排序，未安装或调用客户端。实验进程已退出，临时配置、缓存、反例副本、源码包和编译目录已清理。未创建 Docker 资源，清点时网络 ID 一增一减，未操作。

## 2026-12-20 15:30（北京时间）· 结算只提交一次询价，承运商为何收到两次

**选题**　[多家承运商询价](scenarios/carrier-quote-deadline.md#pooled-quote)原有路由连接池和工作队列的独立证据，不能据此判断重复抵达和排队迟发的原因。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3d97913a089e79c1699bde609a38e4405b2ce97b)保留 JDK 客户端用法，另接 Apache HttpClient 5，按上游到达数、工作队列和连接租用情况复核。

**验证**　macOS 26.5 arm64、Maven 3.9.11、Resilience4j 2.4.0、HttpClient 5.6.5。OpenJDK 17.0.16 与 21.0.5 各通过 12 项，另复测[原路由连接池](../labs/httpclient5-carrier-route-pool/README.md)。[命令与关键输出](../labs/resilience4j-thread-pool-shipments/README.md#apache-transport)记录对照组只给调用方副本 200 毫秒，A 返回 503 后同号再到。显式关重试和跳转，A 只到一次，B 仍报 2200 分。两笔等待过期均未送达 A，响应持续分段写出时按原截止取消，下一笔仍取到 1850 分。临时副本恢复默认重试或推迟取消分别触发预期失败。仅合成报价和回环 HTTP，未验真实承运商、外部计费、业务补发或在途撤销。

**检索与清理**　Skill 格式与链接、61 个场景和 1216 条标注用例通过。独立检索区分自动重试、合并询价、跨店额度和创建运单超时，未安装或调用客户端。测试进程均已退出，构建产物、临时依赖与对照副本已清理。未创建 Docker 资源，复核网络 ID 一增一减，未操作。

## 2026-12-20 16:00（北京时间）· MySQL 下单重试查回原单
**选题理由**　已有同库扣库存与提交断线按原键确认；补复用连接下零行写入仍可读到上一次自增号的情形。[运行与接入](../labs/mysql-order-receipt-session-id/README.md)。

**实测**　OpenAI 管理 Linux x86_64，MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2，运行 `sh labs/mysql-order-receipt-session-id/verify.sh` 与 `PYTHONOPTIMIZE=1 sh labs/mysql-order-receipt-session-id/verify.sh`。连接先替 A 写入编号 1，另一连接为 B 写入编号 2。用第一条连接重试 B，错误实现插入 0 行却返回 1；正确实现以真实会员和请求键读取 2。B 改为 2401 分被拒绝；跨会员同键是第三笔，另一连接核对 3 笔归属及原金额。未测试 Hikari/JDBC 实际连接池、并发、支付或扣库存。

**检查与清理**　格式、项目发现正反例、61 个场景及 1217 条目录检查通过，无模型调用。临时 MySQL 实例、数据目录及本轮下载的服务端、libaio、PyMySQL 已移除；无 Docker/镜像、无新增 JAR，与基线一致，未改共享缓存或用户设备。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a2e4a244eebbc8afd70a922def739314659997e5)。

## 2026-12-20 17:00（北京时间）· Java 类目预览隔离未发布草稿
**选题理由**　现有方案处理排序、可信版本和 MySQL 审批；本轮补同一 JVM 已发布规则仍引用运营可变草稿的边界，避免同一版本提示变化。[例程与接入](../labs/jdk-category-preview-snapshot/README.md)。

**实测**　OpenAI 管理 Linux x86_64、OpenJDK 21.0.13.1，运行 `java labs/jdk-category-preview-snapshot/Verify.java` 和 `java -ea labs/jdk-category-preview-snapshot/Verify.java`。只复制 Map 的版本 1 在未发布时从缺「评级」变成缺「语言」；逐层冻结后旧版始终要求「评级」，坏候选和旧版本不能切换，发布版本 2 才要求「语言」。已发布结构内层、外层不可改，后续修改草稿无影响。仅单进程合成测试，未联调 Nacos、MySQL、并发发布或生产商品。

**检查与清理**　Skill 格式、项目发现正反例、61 场景及 1218 条目录检查通过，未调用模型。无 Docker、无下载镜像和依赖、无新增 JAR，临时入口与运行目录已移除，未触碰用户设备或共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f8bd449463baed58d6dc1c5fa85268f364752d22)。

## 2026-12-20 17:00（北京时间）· 支付应奖和实发都是三笔 300 分，仍有两单没到账

**选题**　[支付送积分](scenarios/paid-order-reward.md#reward-manifest)原有核账只能看到已经进入流的记录。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/64312b95d8aa93dc9943af83690fbd137448f508)从独立的应奖明细出发，比对原流和同一份积分账本快照，分别列出发布状态、账本状态和清单外的发布。

**验证**　macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。[命令、断言和证据](../labs/nats-jetstream-sqlite/README.md#reward-manifest)中，B 误用 A 的发布号，C 未发送，X 和 Y 额外入账。流内三条全部匹配且待确认归零，清单仍查出这四单。单独修复 B 并重投，只加 100 分，旧区间没有 B 但当前账本已有。未补 C 或扣回 X、Y。另验别名、换人、改分、借用他单事件号和输入缺失。三项新测试复跑、八项竞态检测、全包 17 项和 `go vet` 通过。仅合成清单、单节点和非空区间，未验生产封账、混批识别、真实支付或自动冲正。

**检索与清理**　Skill 格式与链接、61 个场景和 1222 条标注用例通过。独立检索区分应奖清单、已发布区间、坏消息和人工补发，未安装或调用客户端。测试进程已退出，临时文件流、SQLite、独立 Go 缓存和对照副本已清理。没有创建 Docker 资源，网络 ID 一增一减，未操作。

## 2026-12-20 18:00（北京时间）· Python 订单对账保住一分钱
**选题理由**　已有 MySQL、pandas 的价格修订及按行分摊对账；补 Python 复核已定稿行账时精确文本在加法环节受上下文舍入的情形。[例程](../labs/python-order-audit-integer-cents/README.md)。

**实测**　OpenAI 管理 Linux x86_64 / CPython 3.12.16，运行 `python3 -B labs/python-order-audit-integer-cents/verify.py` 及 `PYTHONOPTIMIZE=1 python3 -B labs/python-order-audit-integer-cents/verify.py`。精度 6 的 Decimal 合计误将 ¥10,000.01 算为与 ¥10,000.00 回执相符；预校验文本、转换整数分后发现 +1 分，回执修正才归零。有符号大额抵消不受输入顺序影响；坏金额和缺资料拒绝。仅算术合成夹具，不证明真实订单、行身份、数据库或支付接入。

**检查与清理**　Skill 格式、项目发现正反例、61 个场景与 1223 条目录检查通过，未调用模型。无 Docker/镜像、无额外依赖、无新增 JAR；清除临时项目入口与运行目录，未改本地设备或共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ec6aeca0c02b1068d27937a1e5e4b04cd7e6335b)。

## 2026-12-20 18:30（北京时间）· 券包一翻页就回到开头

**选题**　[券包翻页](scenarios/coupon-wallet-expiry.md#bounded-refresh)已能识别失效的游标，但连续领券、用券会让页面反复重读首页。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cdb7b57641465e48180f44ec6ecf57d549693c05)将自动重读限制为每次主动打开、切换或手动刷新后一次。中途成功翻页不恢复次数。再次失效时清除旧结果，提示稍后手动刷新。

**验证**　macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13/InnoDB。两次运行 `python3 -B labs/mysql-coupon-wallet-expiry/verify_docker.py` 验证最终代码。[回环 HTTP 证据](../labs/mysql-coupon-wallet-expiry/README.md#bounded-refresh)显示，第二次换券后页面暂停，迟到的 #52 未恢复。手动刷新三页得到 `[57,56,55,54,53]`，与主库逐项一致。切换历史后旧首页未覆盖 `[53,52,51]`。原到期、游标丢失和乱序回归通过。隔离副本误用手动刷新入口后，第二次冲突仍会自动刷新，断言捕获了这个错误。未验证手机界面、真实核销、跨节点或持续写入下的冻结快照。

**检索与清理**　Skill 格式、链接与锚点检查通过，61 个场景、1227 条标注用例。按业务问题独立检索到暂停与恢复示例，另区分活动余量、结算过期与未付漏关。未安装或调用客户端。含原例、开发验证和对照在内的五个临时容器均已移除，镜像、容器、卷和网络与基线一致。测试进程已退出，临时依赖与副本已删除。

## 2026-12-20 19:00（北京时间）· MySQL 验价格不混读快照
**选题理由**　已有商品价整版发布与只读分页；补下单确认同时使用锁读与旧快照，拼出从未发布的版本与价格组合。[接入与例程](../labs/mysql-sku-price-read-view/README.md)。

**实测**　OpenAI 管理 Linux x86_64，MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2。运行 `sh labs/mysql-sku-price-read-view/verify.sh` 与 `PYTHONOPTIMIZE=1 sh labs/mysql-sku-price-read-view/verify.sh`。两真实连接中，显式 RR 的旧事务先读 v1/1200；另一连接原子发布 v2/1500。旧事务锁读根行并普通查价得到错误 v2/1200；同一确认中锁读根及明细后，旧版和拼版均拒绝，最终只有 v2/1500 写回执。未测锁超时、真实连接池、库存或线上订单。

**检查与清理**　Skill 格式、项目发现正反例、61 场景和 1228 条目录检查通过，未调用模型。临时数据库实例和数据、该轮下载的服务端/libaio/PyMySQL 已移除；无 Docker/镜像、无新 JAR，与基线一致，未触碰用户电脑或共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/508dab2063c89f54b5dc7653b4ae52ae849dc26d)。

## 2026-12-20 19:00（北京时间）· 发货换机后两台都在线，250 毫秒目标仍然达标吗？

**选题**　[发货调用耗时](scenarios/shipment-latency-slo.md#roster-handoff)原先只验固定两台。东仓换机后，发现配置可能仍指向旧进程，在线数和共同桶均正常。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e942d510f84081680e7cb13525ff8fcc3011b8f)为动态看板增加独立接单名单，按仓和实例核对，保留原有固定名单查询。

**验证**　macOS 26.5 arm64、CPython 3.13.7、Prometheus 与 promtool 3.16.0。两次运行 `python3 -B -u labs/prometheus-shipment-p95-bucket-merge/verify_handoff.py`。[六阶段实测](../labs/prometheus-shipment-p95-bucket-merge/README.md#roster-handoff)中，名单接口返回 200 但停止确认、应采 c 却仍采 b 时，固定结果约 99.09%，动态比例留空。文件发现改为 c 后，等旧样本离开一分钟窗口，两次都在第 161 秒恢复到约 90.91%，低于 95%。十二组动态规则用例、固定目标缺桶与恢复、原 P95 通过。四项临时放宽校验的对照均误报达标。名单与耗时为合成输入，未接真实伸缩系统、发货服务或看板。

**检索与清理**　快进保留并发的 SKU 价格读视图改动。Skill 格式、链接与锚点检查通过，61 个场景、1232 条标注用例。独立检索能区分耗时达标、发货成功率、全队 P95 与订单实例消失。未安装或调用客户端。含调试在内的四个 Prometheus 实例及回环端点均已退出，临时库、配置、工具与对照副本已移除。未创建 Docker 资源，复核发现一项网络 ID 变化，未操作。

## 2026-12-20 19:30（北京时间）· 查价只扣两次，供应商为何收到三次

**选题**　[多入口报价限流](scenarios/quote-request-quota.md#outbound-attempt)把申请许可和发送请求分开处理。用旧网关查价两次，第二次供应商收到后断开。入口与 Valkey 均记两次，供应商却实收三次，应用仍拿到 200。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a2bd88938b281448c12922e4cccbd17d477d6ffc)将申请和出站收在同一方法里，关闭 HTTP 自动重试与跳转。断连保留计数，应用显式重试需要重新申请。

**验证**　macOS 26.5 arm64、Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12、Apache HttpClient 5.6.5。[命令和三处计数](../labs/redisson-shared-rate/README.md#outbound-attempt)覆盖 JDK 17.0.16 和 21.0.5 各四项。修复后第二次返回 502，供应商共收到两次。额度用完跨入口返回 429，三次额度则可显式重试一次。307 未跟随，超长正文及供应商 503 均占用额度。JDK 17 上旧出站与恢复默认重试均复现多发，恢复跳转也触发断言。完整模块 28 项通过。另跑真实 60 秒滑动窗，A 和 C 等待 44 秒与 19 秒，按许可逐笔恢复。仅同机直连合成服务，未验代理、真实账单或跨机切换。

**检索与清理**　Skill 格式、链接和锚点通过，61 个场景、1236 条标注用例。独立检索能区分许可后重发、等连接超时、签约店保底与未付款关单。未安装或调用客户端。41 个回环 Valkey 实例和本轮进程均已退出，临时编译树、对照副本、测试目录和 JAR 已清理。未创建 Docker 资源，核对发现一项网络 ID 变化，未操作。

## 2026-12-20 20:00（北京时间）· Redis 恢复展示缓存保留原截止
**选题理由**　活动缓存已有自然到期与重开控制；补复制单键时 DUMP 不含过期信息，恢复后旧活动展示还存留。[接入与例程](../labs/redis-promotion-cache-absttl/README.md)。

**实测**　OpenAI 管理 Linux x86_64，两 Redis 7.4.12 实例从校验发行包编译、redis-py 5.2.1，使用回环 TCP。按例程运行 `python3 -B labs/redis-promotion-cache-absttl/verify.py <本轮 redis-server>`，另以 `PYTHONOPTIMIZE=1` 重跑。坏恢复 RESTORE 0 返回无截止 -1；正常恢复保留和源完全相同的绝对毫秒截止，到期后两边都返回 -2。在同机实际时钟下迟到快照拒绝，存在新值不覆盖，缺截止不回填。未验证真实活动、领券、集群或跨机时钟。

**检查与清理**　Skill 格式、项目发现正反例、61 场景 / 1237 条目录通过，不调用模型。两个进程及本轮实例目录、Redis 源码与编译产物、单独下载的 redis-py 均移除；无 Docker、无新镜像或 JAR，与基线一致，不触碰用户电脑或共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a5257bf81b19fa76a818e101ba96b8712b33cab8)。

## 2026-12-20 20:00（北京时间）· 预留行数和总件数都对，超时关单也会退错库存

**选题**　[多商品关单](scenarios/order-unpaid-timeout.md#pg-multi-sku)原来要求明细冻结。历史单可能缺行，也可能两行五件不变却把 A、B 的数量记错。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/41aa4e0fd8bd02dc985312365e39d97e3813b877)在 PostgreSQL 的[到期关单](scenarios/order-unpaid-timeout.md#pg-hold-receipt)中增加可选的逐行核对。冲突进入复核名单，核准仍完整占用且只缺行时才补回并复用原关单事务。

**验证**　macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。两次运行 `sh labs/postgres-order-timeout-close/verify.sh --receipt`。[对照和输出](../labs/postgres-order-timeout-close/README.md#hold-receipt)显示基础例会把 A/B 还到 14/21，正确应为 12/23。对照回滚后，扩展拦下七单并续扫正常单，六次冲突修复均回滚。纯缺行单遇锁超时后重试，与扫描竞争仅归还一次。另一单超时重试时付款先提交，库存保持 15/24。等锁期间换错 SKU 的单仍待付，同页好单已关。另跑 `--paging`、`--multi`、`--deadlock` 及基础回归。凭据为合成数据，未验真实扣库、权限审批、支付渠道和跨库库存。

**检索与清理**　Skill 格式、链接、锚点、61 个场景及 1241 条标注用例通过。独立检索能区分到期归还、下单争库存、已付款关闭和购物车改量。未安装或调用客户端。11 个回环数据库实例与测试进程均已退出，临时数据、驱动、解包目录和发行包 JAR 已清理。未创建 Docker 资源，复核发现一个网络 ID 变化，未操作。

## 2026-12-20 20:30（北京时间）· 只有一笔付款挂错会员，首付日报怎样重算

**选题**　[会员合并](scenarios/first-payment-cohort.md#identity-history)会带走老客的全部历史。待办中还有同一账号逐笔拆分的缺口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/68e365218f3cb5285a51deee57c24ad057ea72be)给[首付日报](scenarios/first-payment-cohort.md#payment-owner)增加按原付款号更正账号的入口。按批保留原事实和归属修订，再映射到人并重新计算首付。

**验证**　macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。在线安装及本地 wheel 各完整运行一次 `sh labs/duckdb-first-payment-scopes/verify.sh`，另跑[最小接入片段](../labs/duckdb-first-payment-scopes/README.md#payment-owner)。只改商城付款 007 后，当天付费人数从 1 变 2，全站首付从 0 变 1，商城首付仍是 1。两连接核对旧快照，八批只读重开可复算。改回原号后迟到指令整批回滚，原号作废不复活。临时副本分别去掉修订号和同批作废检查，对应断言均失败。上游把 007 写成同账号同修订的 7 仍可能通过，须独立审批核对。仅单写合成输入，未验真实审批、MySQL 联调或 BI。

**检索与清理**　Skill 格式、链接、锚点、61 个场景和 1245 条标注用例通过。独立检索区分单笔改号、整号合并、作废、实际退款和两端账号回访。未安装或调用客户端。测试进程均已退出，临时数据库、依赖、wheel 与对照副本均已清理。未创建 Docker 资源，核对时发现一个网络 ID 变化，未操作。

## 2026-12-20 21:00（北京时间）· 续传返回 206，发货对账仍多出 800 分

**选题**　Go 例原先只检查响应头，默认本机前缀完好。把首票的 120 分改成等长的 920 分，206 的版本、偏移和总长依然匹配。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9b2b4941efea34445ca226cebe7629f502825fe5)为[指定原件下载](scenarios/shipment-export-filter.md#pinned-download)补上整份内容核验、失败保留前缀和同名发布冲突处理。

**验证**　macOS 26.5 arm64、APFS、Go 1.24.2。运行 `go -C labs/go-http-range-report-download test -count=1 -v`，另跑竞态检测十轮和 vet。[回环 HTTP 和文件核对](../labs/go-http-range-report-download/README.md#pinned-download)复现 55 字节错成 1,010 分，完好前缀 39 字节加尾段 16 字节恢复 210 分。另验短读、旧头新正文、换版 200、416 和重复下载。同进程两协程同版复用，异版一胜一冲突。临时副本只比长度会放行坏前缀，改用覆盖式改名会让成功者读到另一版。独立复跑 [Java NIO 单句柄](../labs/jdk-nio-report-snapshot/README.md)，Corretto 21.0.5 旧请求 1,200 分，新请求 8,500 分与 0 分。两例分开运行，未联调鉴权、对象存储、跨机发布或掉电恢复。

**检索与清理**　Skill 格式、链接与锚点、61 个场景和 1249 条标注用例通过。独立检索能区分客户端续传、服务端换版、撤权、上传和原 Excel 重下。未安装或调用客户端。回环服务与测试进程均已退出，临时文件、对照副本和专用 Go 编译缓存已清理。未创建 Docker 资源，复核发现一个网络 ID 变化，未操作。

## 2026-12-20 21:00（北京时间）· Go 发货对账轮询可关停
**选题理由**　已有发货清单匹配和发布校验，也有 JDK 调度；补 Go 本地轮询停止 ticker 却没给 Worker 退出通知的边界。[接入与例程](../labs/go-shipment-ticker-stop/README.md)。

**实测**　OpenAI 管理 Linux x86_64，Go 1.27.5。样例目录中 `go test -count=3 -timeout 12s -v` 与 `go test -race -count=1 -timeout 12s -v` 均通过。真实 Ticker.Stop 不向通道发停止通知；改用 context 后，检查中取消会退出 Worker 并保留已发布 v1，未验候选 v2 不发布；首次 tick 前取消不执行检查。未联调真实数据库、容器关停、持久发布或多 Worker。

**检查与清理**　Skill 格式、项目发现正反例、同步并发更新后，实验文件校验值不变，复跑 61 场景 / 1250 条目录通过，不调用模型。校验后的 Go 工具链和本轮独立缓存、运行目录、临时入口已移除；无 Docker、镜像或新 JAR，与基线一致，不触碰用户设备和共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/14e18c00f5b26d811898fed8ff90bba7b9b28559)。

## 2026-12-20 21:30（北京时间）· 同名上级换挂后，哪些商品预览还能确认？

**选题**　[类目确认](scenarios/catalog-category-approval.md#ancestor-release)已有版本校验，仍缺目录发布时的联动。只比直属父级的临时对照会错误确认球星卡。另复现 SQLite 给缺编号根分配 1，使子节点误连。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e97e10fbe11ad86bfb49f00a03edf096c856fc6)改为[拒绝缺失编号](../labs/sqlite-category-path-audit/README.md#staging-id)，沿用递归查询并在原四列后返回有效 ID 链。首次发布建立版本基线，之后仅推进路径变化的叶子。

**验证**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、scikit-learn 1.8.0、PyMySQL 1.1.2 和 MySQL 8.4.13。按[复现步骤](../labs/mysql-catalog-category-approval/README.md#ancestor-release)两次运行 `python3 -B labs/mysql-catalog-category-approval/verify_tree.py`。球星卡规则 8→9→10，确认等锁后被拒，移回仍需重做，玩具旧预览可用。新预览重送只写一次。另验整版回滚、同版冲突、两个叶子同步变更及迟到发布等锁后拒绝。SQLite 原审计与 MySQL 原确认回归通过。范围限固定小目录和合成商品，未验增删、规则继承、生产授权及分类质量。

**检索与清理**　Skill 格式、链接、61 个场景和 1254 条标注用例通过。独立按流程检索，区分目录换挂、空号误连、Java 草稿和标题搜索。未安装或调用客户端。进程均退出，五个隔离 MySQL 容器、临时依赖与对照副本已清理，已有镜像保留。

## 2026-12-20 22:00（北京时间）· SQLite 逐票费率匹配

- 选题：已同步主分支并检查目录、场景和近期提交。库存触发器错列已有覆盖；发货对账已有按运单关联账单的示例，本轮补 SQLite 分别吞掉多匹配与缺价的本地费率封账问题。参考 [SQLite 表达式文档](https://sqlite.org/lang_expr.html#subquery_expressions)和[官方测试](https://github.com/sqlite/sqlite/blob/master/test/subquery.test)。
- 实测：OpenAI 云端 Debian 13 x86_64，CPython 3.12.16、SQLite 3.55.0。运行 `python3 -B labs/sqlite-freight-rate-cardinality/verify.py` 和 `PYTHONOPTIMIZE=1 python3 -B labs/sqlite-freight-rate-cardinality/verify.py`。旧查询得 600/0/0 分，显式匹配核对拦截两价与缺价，原报表 1200/0/300 分保留；修正后模拟第三票写失败整批回滚，最终 900/0/400 分，真实零价与重复执行通过。
- 验证范围：内存 SQLite 单连接发布事务，不含真实承运商、费率导入、多连接或生产封账。Skill 结构、发现正反例与目录回归通过（61 个索引场景，1255 条检查），未调用模型。
- 清理：开跑记录 JAR 基线，未生成 JAR；云端无 Docker，未下载镜像。运行验证只用内存库，临时发现入口已移除；未动全局或共享缓存。详见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/eeed25877fcde8a4c530e9b17ede37c49ef02592)。

## 2026-12-20 22:30（北京时间）· 承运商让一秒后再问，原单还有时间和额度吗？

**选题**　[结算询价](scenarios/carrier-quote-deadline.md#budgeted-retry)已有关闭隐式重发和限制总耗时的证据，缺少在真实 HTTP 路径按剩余时间和配额补查的结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b6453e81db3864c6f424448d258c2c063410efb3)保留默认单次发送。允许对只读询价再计一次费时，按首次 503 给出的正整秒等待一次。退避释放线程和连接，再入队共用原截止时间。取得连接后复核取消和时间，每次发送都单独扣额。

**验证**　macOS 26.5 arm64、Maven 3.9.11、Resilience4j 2.4.0、HttpClient 5.6.5、Bucket4j 8.23.0。[运行命令和回环记录](../labs/resilience4j-thread-pool-shipments/README.md#budgeted-retry)涵盖 OpenJDK 17.0.16 与 21.0.5 各 22 项，17 另复跑，原门店限流 3 项通过。退避中新单先得 1750 分，有额度时原单补查得 1850 分。另验令牌耗尽与补足、队满、取消、等待后时间不足、第二次 503 停止。临时副本忽略扣额失败时 2 个令牌发出 3 次，去掉租连接后的取消检查会让已取消的请求挤掉新单。只测单 JVM 和合成报价，未接真实供应商、账单、浏览器或跨实例配额，不能撤回已发送的请求。

**检索与清理**　Skill 格式、链接、61 个场景和 1259 条标注用例通过。独立检索区分主动补查、默认重发、共享额度和创建运单结果未知。未安装或调用客户端。进程已退出，本轮构建目录、JAR、私有 Maven 依赖、Wrapper、对照副本及临时源码已清理。未创建 Docker 资源，清点发现网络 ID 一增一减，均未触碰。

## 2026-12-20 23:00（北京时间）· JDK 结算询价的超时回调

- 选题：同步 main，核对项目入口、组件、相关教程与近期提交。已有共享报价副本、首个有效报价及回环取消；本轮补独立 Future 也可能由共享超时线程完成，阻塞回调拖住另一张结算单。查阅 [JDK 21 API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html) 和 [OpenJDK Delayer 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/concurrent/CompletableFuture.java)。
- 实测：OpenAI 云端 Debian 13 x86_64 / OpenJDK 21.0.13.1。运行 `timeout 20 java labs/jdk-quote-timeout-callback/Verify.java` 两次、`timeout 20 java -ea labs/jdk-quote-timeout-callback/Verify.java` 一次。同步回调进入后，独立 B 的 25 ms 超时在额外观察 350 ms 后仍等待；放开后报超时。专用执行器对照中，B 在 A 的审计停住期间已报超时。真实定时器、锁存器模拟慢审计，无 HTTP、池满或生产负载。
- Skill 结构、原生发现正反例和目录回归通过（61 个索引场景，1260 条检查），未调用模型。基线 JAR 不变，云端没有 Docker，未下载镜像；Java 源文件运行无落盘产物，临时发现入口已移除，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d49174a2a13ea21689eed61037cc994e8aa01f8b)。

## 2026-12-21 00:00（北京时间）· JDK 发货 ZIP 文件尾部验收

- 选题：同步 main，核对首页、组件、场景、待办与近期提交。已有 Go 按成品校验续传、Python ZIP 同名成员，补 Java 导出交付中 2 张表都能流式读取、归档尾部仍缺失的验证。参考 [JDK ZipInputStream](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/zip/ZipInputStream.html) 和 [OpenJDK ZipFile](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/zip/ZipFile.java)。
- 实测：OpenAI 云端 Debian 13 x86_64 / OpenJDK 21.0.13.1，`java labs/jdk-shipment-zip-directory/Verify.java <独立空目录>` 与 `java -ea` 同样通过。截断时两表能流读但 ZipFile 拒绝；多出第三表和东仓金额不符同样保留旧件；合格归档替换后东仓 900/西仓 400 分。只覆盖本机合成 ZIP，不含真实网络、签收来源或并发、掉电。用 Python 3.12.16 重跑已有成员核对，仍只接受两条运单 7 件，不能代替本轮 Java 对照。
- Skill 结构与原生发现正反例通过；61 个索引场景、1261 条目录检查，未调用模型。JAR 基线不变，无 Docker 或下载镜像；测试写的 ZIP、暂存目录和临时发现入口已删除，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0e168db1509f4463b720a5a612429461903fdca5)。

## 2026-12-21 00:00（北京时间）· 日末卡价总额一致，怎么仍少了一张卡？

**选题**　[日末估值](scenarios/card-price-as-of-day.md#checked-publication)已有胜出报价冲突检查，旧发布入口仍能写入缺末日的 25 行，或重复零元卡挤掉无报价卡的 30 行。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/044fd1e4ff5d65247636431c7278a18987c275ad)把版号、首末日、UTC 接收截止和卡号清单独立传入。写前以封存输入核对审核稿，写后逐行读回。应答不明只读复核，残版不得按原号追加。

**验证**　2026-12-21，macOS 26.5 arm64、CPython 3.13.7、ClickHouse Server 22.8.21.38。按[命令及结果](../labs/clickhouse-card-closing-price/README.md#checked-publication)两次运行 `python3 -B labs/clickhouse-card-closing-price/verify_container.py --snapshot`。第 4、6 版均有 30 行、合计 275.3996，日期和卡号组合却为 30 和 29，无报价为 9 和 8 条。第 4 版真实写入后由适配器丢弃回执，复核两次没有追加。第 5、6 版拒绝使用，另号重建通过。还验证同额换价、卡表与候选同时漏卡、日界前 1 毫秒拒绝，复跑单日、迟到更正和主备取价。仅单节点、固定范围和串行写入，未验真实断网、并发发布、审批或 BI 切换。

**检索与清理**　Skill 格式、链接、61 个场景与 1265 条标注用例通过。保留并发的 Java 发货 ZIP 验收改动后重验共享索引与标注。独立检索区分估值快照、精度回填和同评级涨跌。未安装或调用客户端。8 个无网络的临时 ClickHouse 容器均已移除，测试进程已退出，临时脚本已清理，原镜像保留。

## 2026-12-21 01:00（北京时间）· 改价时区分首次下单和已受理重试

- 选题：同步 main 并检查价格、购物车、库存、回执案例及近期提交。既有实验分别核对新旧价格拼版、购物车变更、锁等待过期和原订单号，补充 Java/MySQL 在真实 SKU 调价之后的同库扣库存与同键回原单，增加结算与价发布双向入口。采用 [InnoDB 锁读及固定顺序](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
- 实测：OpenAI 云端 Debian 13 x86_64 / Java 21.0.13.1 / Connector/J 8.4.0 / MySQL 8.0.46，运行 `sh labs/mysql-checkout-price-replay/verify.sh` 和 `LAB_JAVA_ASSERT=1 sh labs/mysql-checkout-price-replay/verify.sh`。¥12 旧请求不扣库存；¥15 受理一次；价变 ¥17 后在新 JDBC 连接拿原 ID 和 ¥15，库存 2 不变。换数量或报价拒绝；另一会员同键得独立 ¥17 订单，最终库存 1、两张回执。
- 范围：真实 MySQL 和 JDBC、受控不交付响应；非断网实测，不含并发、生产登录、Spring/MyBatis、促销或支付。Skill 结构和原生发现正反例通过，目录检索回归通过（61 个索引场景、1266 条检查），未调用模型。
- 清理：两个隔离 MySQL 正常退出，临时实例与 Connector/J JAR、发行包及依赖已删除，JAR 基线不变。无 Docker、无镜像；未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7effc53976a805072eaa9bc7a5764e63a00b163e)。

## 2026-12-21 01:00（北京时间）· 订单实例换址后，告警消失却关不了工单

**选题**　[独立批准名单](scenarios/order-service-monitoring.md#approved-handover)要求 B 在场，旧规则见任一目标成功便清警，工单却要唯一目标。回环复现旧址失败、新址成功以及两址均成功时告警和凭据同时为空。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4acb5a38f30be36c17716620fad61226bc4b3054)让告警复用当次的唯一抓取凭据。升级时[先保留地址标签](../labs/prometheus-rules/README.md#approved-handover)，否则单址成功也会保持未确认。

**验证**　macOS 26.5 arm64、Python 3.13.7、Prometheus 3.16.0、Alertmanager 0.35.0、SQLite 3.50.4。运行 `python3 -B labs/alertmanager-webhook/verify_roster_tickets.py` 完成[回环联调](../labs/alertmanager-webhook/README.md#approved-handover)。最终用例先等旧址的 503 实际可见，再加入新址。两地址一好一坏或两个都好时，各阶段告警起点不变，工单分别保持打开、待复核。批准源失效时收到恢复仍留单，最后仅余新址才用原始成功样本结单一次。七组规则、双源抓取、缺地址对照及 11 项接收和复核测试通过。合成名单和指标，未验真实伸缩、首次抓取错峰、合法多副本或外部值班系统。

**检索与清理**　保留同期 JDBC 改价回执变更后复查 Skill 格式、链接、61 个场景和 1269 条标注。按流程区分换址工单、跨集群同名及发货计数冻结。未安装或调用客户端。测试进程已退出，专用发行包、工单库和临时目录已清理，未创建 Docker 资源或 JAR。

## 2026-12-21 02:00（北京时间）· 首页 Unix 秒日报与连接时区

- 选题：检查首页、组件、用户场景、近期提交与待办；访问教程主路径用 UTC DATETIME，销售日报另验金额。本轮补已有首页埋点以 Unix 秒存储时的迁移入口，直接对照原 FROM_UNIXTIME 会话依赖和名字时区缺失，保留登录去重及游客次数口径。[MySQL 日期时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [时区配置](https://dev.mysql.com/doc/refman/8.0/en/time-zone-support.html)。
- 实测：OpenAI 云端 Debian 13 x86_64 / CPython 3.12.16 / MySQL 8.0.46；`sh labs/mysql-home-visit-day/verify.sh` 与 `PYTHONOPTIMIZE=1 sh labs/mysql-home-visit-day/verify.sh`。UTC 会话旧报表为 2/2/0，+09 为 5/3/1；固定北京时间整数范围后均为 4 次 / 2 位登录用户 / 1 次游客。零点含、次日零点排除，默认实例名字时区缺规则得 NULL。
- 范围：本地合成埋点和真实 MySQL，不包含采集完成度、Quick BI、ClickHouse 或历史时区规则。Skill 结构、原生发现正反例和检索回归通过（61 个索引场景、1270 条检查），未调用模型。
- 清理：两次回环实例均退出，数据目录及本次发行包与依赖已删除。JAR 基线不变，无 Docker 和镜像，没有动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3386ec6d6bf9e920c424b5a445fea246c7d29945)。

## 2026-12-21 02:30（北京时间）· 原流已清空，两笔支付积分没到账该从哪查？

**选题**　[支付积分核对](scenarios/paid-order-reward.md#reward-archive)的在线版本在原流缺号时必须停止。本轮接续待办的独立留档。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4678ed928ed5fa2f42b8011b1d436818b5c09639)在过期前封存连续区间，在独立 SQLite 库登记回执。原文过期后比对当时的支付清单与当前账本，保留争议和清单外订单。

**联调**　macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33、SQLite 3.51.1。按[命令与输出](../labs/nats-jetstream-sqlite/README.md#reward-archive)运行。测试流把保留期和去重窗口同时缩短到一秒。实际等到两条原文均查不到，待处理归零，在线核查和迟到封存都失败。重开独立回执库，查到 B 在原区间缺席，C 已发布但未入账。C 单独修复重发两次只加 100 分，账本共 200 分。当前匹配无法证明原序号 2 被消费。仅用合成订单和同机单节点，未验真实审批、混批、异地灾备或断电。

**回归与检索**　归档三项各跑三次，全包及竞态检测各 20 项顶层测试通过，`go vet` 和模块校验通过。分别移除文件回执核对、清单绑定、序号核对或改为覆盖旧件的四份错误副本均被测试拦截。Skill 格式、链接、61 个场景及 1273 条标注通过。按流程区分已付积分、未付到期提醒和人工补发，未安装或调用客户端。服务已退出，临时流、账本、归档副本和专用 Go 目录已清理，未创建 Docker 资源或 JAR。

## 2026-12-21 03:00（北京时间）· SQLite 运单复查先定批再写

- 选题：同步 main 并检查首页、SQLite 组件、快递查单、待办与近期提交。已有按原单查回执和防止换号重下；本轮核对离线待复查列表生成时，在同连接边扫边更新排序导致同票重复，属于实际查单之前的计划步骤。参考 [SQLite 隔离](https://sqlite.org/isolation.html)、[事务](https://sqlite.org/lang_transaction.html)和[官方 UPDATE 测试](https://github.com/sqlite/sqlite/blob/master/test/update.test)。
- 实测：OpenAI 云端 Debian 13 x86_64 / CPython 3.12.16 / SQLite 3.55.0，`python3 -B labs/sqlite-carrier-plan-scan/verify.py` 与 `PYTHONOPTIMIZE=1 python3 -B labs/sqlite-carrier-plan-scan/verify.py`。反例见 7、8、7；先固定列表与同库提交后只见 7、8；注入写入失败后优先级及回执皆未变。新连接重放原列表，新票 6 只进入次批。
- 范围：真实 SQLite 临时文件，单写者、重连读取及事务回滚；没有真实承运商、HTTP、多写者或断电实测。Skill 结构、原生发现正反例和检索回归通过（61 个索引场景、1274 条检查），未调用模型。
- 清理：两次运行的私有 SQLite 文件及目录均清理；JAR 基线不变，云端无 Docker，无镜像或共享缓存变动。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dd8d380c92fc1f08cefbdf6f1874da86ecfbba10)。

## 2026-12-21 04:00（北京时间）· 并行关单跳锁加坏单退避

- 选题：检查首页、组件、近期提交、关单场景与待办。跳锁和持久化退避已有各自例程，不重做。补缺口：将两种失败在同一关单任务区分，真实验证临时跳过的支付锁不误计坏单，预留异常不会拖住正常单。参考 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。
- 实测：OpenAI 云端 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46。运行 `sh labs/mysql-order-timeout/verify.sh --parallel-retry` 正常及 `PYTHONOPTIMIZE=1`，并回归原 `--parallel` 和 `--backoff`。源连接实际锁住 1，第一轮跳过 1、坏单 2 退避到 1030、正常 3 还库存。解锁后补 1，不写失败记录；2 三次失败进人工，明确修复后同事务只归还一次。
- 范围：真实 MySQL 行锁、保存点和事务，单机合成订单，无生产调度、支付渠道或高吞吐压测。Skill 结构、原生发现正反例及检索回归通过（61 个索引场景、1275 条检查），未调用模型。
- 清理：所有隔离回环实例停止并删除，发行包和依赖删除，JAR 基线不变；云端无 Docker、无下载镜像，未清全局缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dab58256c9588b8acb5801832c1cf953ab3020f2)。

## 2026-12-21 05:00（北京时间）· DuckDB 分仓运费缺必填列

- 选题：同步 main 并核对实用场景、入口及近期提交。现有按名合并保留可选优惠、另有费率版次换单位；补每份运费必填列校验及空分片漏检，避免部分汇总替代已封账结果。[DuckDB 按名称合并](https://duckdb.org/2025/01/10/union-by-name) · [Parquet](https://duckdb.org/docs/1.5/data/parquet/tips) · [源仓库](https://github.com/duckdb/duckdb/tree/v1.5.0)。
- 实测：OpenAI 云端 Debian 13 x86_64 / CPython 3.12.16 / DuckDB 1.5.0；`python3 -B labs/duckdb-parquet-schema/test_required_fee.py` 及 `PYTHONOPTIMIZE=1`。按名合并错例 2 行但仅合计 1200 分，空坏分片也无法靠数据 NULL 检出；逐份检查拒绝缺列、空分片缺列和实值 NULL，旧报表保持 1400 分，修复后 2100 分。已有 `test_fee_units.py` 回归通过。
- 范围：真实本地 Parquet 和文件 DuckDB，未验证单位来源、对象存储、竞争发布或真实账单。Skill 结构、发现正反例和检索回归通过（61 个索引场景、1276 条检查），未调用模型。
- 清理：测试 Parquet/数据库目录和私有依赖已移除；JAR 基线不变，云端无 Docker、无下载镜像、未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c83600a9ddb035831bf0813423356787084594f2)。

## 2026-12-21 06:00（北京时间）· 价格部分编辑的缺字段、撤价和零价

- 选题：同步主分支，检查价格场景、组件、待办、最近提交。已有 JDBC/Jackson 输出空价和零价的对照，不重复。本轮从运营写入补缺少字段不会误清价格、撤价及零价显式区分，且旧版本不能清掉新版价。参考 [JSON 路径](https://dev.mysql.com/doc/refman/8.0/en/json-search-functions.html) · [JSON_TYPE](https://dev.mysql.com/doc/refman/8.0/en/json-attribute-functions.html)。
- 实测：托管 Debian 13 x86_64、Python 3.12.16、MySQL 8.0.46，`sh labs/mysql-sku-price-edit/verify.sh` 两种模式（普通及 `PYTHONOPTIMIZE=1`）。简单 JSON_VALUE 把缺字段和 JSON null 都读为 SQL NULL；正确路径只改备注保 1299 分，撤回成为 NULL，正式零价成为 0；旧版本、字符串、小数、负数及重名键均保留第 4 版。
- 范围：真实 MySQL JSON、单 SKU 事务与独立读连接，没接 HTTP、权限、缓存或并发写。Skill 结构、原生发现正反例及检索回归通过（61 个索引场景、1277 条检查），未调用模型。
- 清理：两次临时 MySQL 实例停止并移除，发行包及依赖删除，JAR 基线不变；无 Docker、无镜像，不动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4aae2e835d42346167f574050e9b6504a57bfe48)。

## 2026-12-21 07:00（北京时间）· 运单恢复后核对历史孤儿

- 选题：同步 main，查看首页、组件、发货导入、待办和近期提交。已有同号跨账户验证和 SQLite 延迟外键；本轮补 MySQL 恢复后重新开启外键并不回扫旧行，逐票按复合键核查再发布。参考 [MySQL 外键说明](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html)。
- 实测：OpenAI 云端 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46，运行 `sh labs/mysql-shipment-restore-foreign-key/verify.sh` 和 `PYTHONOPTIMIZE=1 sh labs/mysql-shipment-restore-foreign-key/verify.sh`。隔离反例旧孤儿仍存在，新写错票报 1452；仅运单号误判无异常，复合键读到账户 2。失败保留正式原 1 条，补正确父行后正式共 3 条，保留前导零。
- 范围：真实 MySQL 隔离数据库、读连接核验，不含真实恢复工具、外部承运商、并发或生产。Skill 结构、原生发现正反例、检索回归通过（61 个索引场景、1278 条检查），未调用模型。
- 清理：两个临时实例停止并移除，发行包与依赖清除，未生成 JAR 或镜像；无 Docker，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2e505b15ac53381fd92b2e180a51b2e92b39985e)。

## 2026-12-21 08:00（北京时间）· Redis 临时限额与回执的部分执行

- 选题：同步 main，核对场景、组件和近期提交。已有 WATCH 竞争、Hash 字段 TTL 和 MySQL 持久库存，不重做；补 Redis 的 EXEC 执行期错误不会撤销已扣限额，以及如何单写保存临时配额和回执。参考 [Redis 事务](https://redis.io/docs/latest/develop/using-commands/transactions/)及[官方源码](https://github.com/redis/redis/blob/7.4/src/multi.c)。
- 实测：OpenAI 云端 Debian 13 x86_64、CPython 3.12.16、Redis 7.4.12 和 redis-py 7.4.0。校验官方 7.4.12 源包后用 `make -C redis-7.4.12/src -j6 MALLOC=libc BUILD_TLS=no OPTIMIZATION=-O1 redis-server redis-cli`，再按例程 README 运行 `test_exec.py`，普通和 `PYTHONOPTIMIZE=1` 均通过。EXEC 返回余量 3 加回执类型错误；Lua 先验再单写后限额 5→3→0，重试不再变化，换量冲突，限额不足不写。
- 范围：真实 Redis 私有回环实例、合成单 SKU 未验持久性、跨库库存、集群或生产。Skill 结构、发现正反例和检索回归通过（61 个索引场景、1279 条检查），未调用模型。
- 清理：本轮 Redis 测试进程、临时库、源码、编译产物和依赖均删除，JAR 基线不变。无 Docker、无镜像，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e6112f096429e0319f6a497c9d0bed28acd740d8)。

## 2026-12-21 09:00（北京时间）· 卡价迁移期间分批追平

**选题与新增价值**　复用[定点卡价回填](../labs/mysql-clickhouse-card-price/README.md#online-catchup)，补上原方案冻结小批、不处理同时补录和撤回的缺口。按事务内连续修订号补增量、候选逐修订核对、短事务切指针；普通事件号不作游标。入口已从场景、组件目录及待办串联。

**实际验证**　OpenAI 托管 Linux x86_64、Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 与 ClickHouse 22.8.5.29。运行 `sh labs/mysql-clickhouse-card-price/verify-catchup.sh`（普通与 `PYTHONOPTIMIZE=1`）及旧入口 `sh labs/mysql-clickhouse-card-price/verify.sh` 回归。固定上界 3 的候选在源推进到 5 后拒发；补入小号 7（0.0001），更正 90（0.0100），终止展示撤回的 91；回滚 99 不进入修订，旧版保持原值，旧基线不得再次切换。验证两连接交错提交与小批真实单节点双库，不含实际 CDC、持续高写入、分片和生产切换。

**Skill 与清理**　格式、临时项目发现正反检查和 61 个场景 / 1280 条检索案例通过；没有客户端模型调用。两类临时进程已退出，本轮下载和解包、数据库文件、依赖均已删除。无 Docker、无新增 JAR，未动共享缓存。为已验证内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6548f02487ca73cd2f05a83eab23264402c0120f)。

## 2026-12-21 09:30（北京时间，Mac）· 从第一个 01:30 到第二个 01:30，月台空着吗？

**选题与入口**　[月台预约](scenarios/dock-slot-booking.md#local-booking)原先分别验证了当地时间解析和数据库防重。司机独立选择起止时刻时，还要确认两端选对了小时、改约失败能保位。接续上轮草稿，在最新 main 上复核并重测。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/499c625bec3a6b53622d44da5cc11f7c9e1b3bb4)复用 Python zoneinfo 和 PostgreSQL 单车位事务，增加[历史请求与当前时段查询](../labs/postgres-dock-slot-exclusion/local_receipt.sql)。

**真实联调**　macOS 26.5 arm64、Python 3.13.7、系统时区数据 2026f、psycopg 3.3.2、PostgreSQL 17.8、btree_gist 1.7。在 UTC、Asia/Tokyo 两个进程时区运行[联调脚本和断言](../labs/postgres-dock-slot-exclusion/README.md#local-booking)。洛杉矶两次 01:30 相隔 60 分钟，中间抢位失败，到点交接成功。七种无效改约均未写回执。改约回滚后另一辆车仍订不到原位，提交后才可接手。同号换偏移返回 `KEY_CONFLICT`。新约误用他车预约号返回 `ID_USED`，查询未带出他车时段。该组最终 6 张有效预约共 200 分钟。仅用合成数据，未联调多车容量下的当地时间写入、Java 入库或实际派车。

**回归与检索**　原默认入口、两次纯 Python 时间回归和启动参数反例通过。首次摘录教程时临时脚本的局部导入遮蔽了 `Path`，修正脚本作用域后，原样运行两段教程得到 `BOOKED` 版本 1 和 08:30–09:30 UTC。Skill 格式、链接及 61 个场景、1283 条标注检查通过。按流程复核 8 个问题，包括固定时长、共享名额、Java 转换、发货封账和未付款关单。没有安装或调用客户端 Skill。

**清理**　测试进程均已退出，临时 PostgreSQL 实例、下载的 JAR、依赖和摘录副本已清理。未使用 Docker 跑测试，未改动已有资源。

## 2026-12-21 10:00（北京时间）· 独立计费库原回执与发货归档

**选题与方案**　同库等待多个下游已有证据；补分库时计费先入账、源落回执失败且原消息被淘汰的恢复路径。计费账和原事件回执同事务，源按冻结名单只读查询可信库，匹配原正文再镜像；源未核对之前不归档。场景、组件和待办均已串联。

**实测**　托管 Linux x86_64，Python 3.12.16、MySQL 8.0.46、JetStream 2.15.3、SQLite 3.55.0（驱动 PyMySQL 1.1.2、nats-py 2.13.0）。运行 `sh labs/nats-mysql-shipment-outbox/verify.sh --retire-split`，并以 `--retire-all` 回归。计费回滚 0；真实重投后计 6；略过 ACK 和镜像后 Broker 淘汰原消息，源不归档；错库与 60 件错回执拒绝。正确计费库重开后补镜像并归档，迟到重投仍是 6；归档后计费缺原回执则不自动重计。未接真实跨机认证、强停、备份回滚、保留期及生产计费调度。

**Skill、清理和推送**　格式、正反发现、61 场景 / 1284 检索案例通过，未调用客户端模型。临时 MySQL 与 NATS 已退出，独立 SQLite、解包、依赖等本轮资源已清；无 Docker、无新增 JAR，未动共享缓存。为已验证内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c8e36591c1fa08e3c9233bed262424d1f1c36dc1)。

## 2026-12-21 10:00（北京时间，Mac）· 发货导出分段上传完成，回包丢了该不该重传？

**选题与入口**　[发货导出](scenarios/shipment-header-pagination.md#multipart-completion)已有小批同库原件。大文件走对象存储时，旧例只验证正常完成和主动取消。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bf4b9504b4647c476590cad8afb65108deac3057)补充[按任务与尝试核对原件](../labs/seaweedfs-s3-multipart/verify_export.go)。核对通过后直接读已校验的临时句柄，避免再次按同名对象取到另一版。

**真实联调**　macOS 26.5 arm64、Go 1.24.2、SeaweedFS 4.56、AWS SDK for Go v2 核心 1.41.0 和 S3 1.95.0。[命令与结果](../labs/seaweedfs-s3-multipart/README.md#multipart-completion)覆盖真实单节点分段上传、完成、读取与替换。测试客户端丢弃完成回包后，原上传 ID 返回 `NoSuchUpload`，两个读者仍可核验原件。另在客户端截断 GET 或隐藏长度，均未交付。50 万票共 5,500,015 字节，交换两票费用后仍为 500,208 分。新读拒绝错件，已验句柄仍返回原文。未联调真实网络中断、业务库发布、鉴权、跨区容灾或 XLSX 续写。

**回归与检索**　[恢复用例](../labs/seaweedfs-s3-multipart/verify_export_test.go)、正常完成和取消回归、全包竞态检测、`go vet` 和模块验证通过。分别去掉摘要、尝试号和短读判断的三份副本均触发预期失败。整合并发更新后，Skill 格式、链接、61 个场景和 1287 条标注通过。按流程复核 8 个问题，区分导入续传、成品上传、客户续传和撤权，跨区断电续写保留未命中。未安装或调用客户端 Skill。

**清理**　测试实例和进程已退出，临时数据、改错副本、专用 Go 缓存和 SeaweedFS 下载包、二进制均已清理。未创建 Docker 资源或 JAR。

## 2026-12-21 11:00（北京时间）· 净 LTV 发布版与原核查

**选题与方案**　已有同快照汇总和退款核查，但业务截止相同也可能因为更正而改变，不能通过当前表还原当时看到的数。保存带参数和口径的成对结果，短事务发布并允许按版回查，不是原始事实归档。场景、组件和待办已更新。

**实际验证**　托管 Linux x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。运行 `sh labs/mysql-cohort-payment-ltv/verify.sh --published`（普通及 Python 优化模式）和 `--refund-time` 回归。更正在汇总和明细之间提交，版 1 保留原 `CHECK_REFUND` 和一条异常；同截止版 2 的净累计 99 / 299 / 799 分、旧版不变。写版本后失败的事务整体回滚，同号异内容和旧基线拒绝。未验真实渠道、审批、BI 或归档容量及访问权限。

**Skill、清理与发布**　格式、项目正反发现和 61 场景 / 1288 检索案例通过，未调用客户端模型。MySQL 进程退出，临时库、解包、依赖和本轮下载已清理；无 Docker 或新增 JAR，未动共享缓存。为已验证内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0e6ea4c8c28e00f3ae909a18b2c6e02f1f5e802a)。

## 2026-12-21 11:00（北京时间，Mac）· 读取私有报表期间撤权又重授，能否发布或交付旧文件？

**选题与新增价值**　[同库小报表](scenarios/shipment-export-filter.md#export-grant-epoch)已验证授权变化，[分段上传](scenarios/shipment-header-pagination.md#multipart-completion)已验证原件。两者之间缺少对象读取时权限或上传尝试改变的验证。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8a53ccea15f3e6f5d9dd60f74271bf9407a432f3)加入[单机条件发布与交付复核](scenarios/shipment-export-filter.md#private-export)，复用服务端原件检查，避免长时间读对象占住授权事务。

**真实联调**　macOS 26.5 arm64、Go 1.24.2、SeaweedFS 4.56、AWS SDK S3 1.95.0、go-sqlite3 1.14.33 和 SQLite 3.51.1。按[运行命令](../labs/seaweedfs-s3-multipart/README.md#private-export)启用 `exportgate`。两个发布者同时复核第二次上传，只有一次改变状态。[测试](../labs/seaweedfs-s3-multipart/delivery_test.go)在真实 GET 读取中让另一连接撤权并重授，代号从 1 变为 3。旧任务不能发布或重新下载，新任务能交付 50 万票、5,500,015 字节。匿名读取返回 403，错范围、授权库关闭、等长换件均未交付。先前已交出的句柄仍能读。仅用本机合成账号与 CSV，未验证真实身份源、下载网关或跨机回档。

**回归、检索与清理**　单项和连续两次运行、默认入口、带标签全包竞态检测、模块验证及 `go vet` 通过。分别去掉授权代号、发布授权条件、尝试号和交付前复核的四份副本均触发预期失败。整合并发的净 LTV 更新后，Skill 格式、链接、61 个场景与 1291 条标注通过。按流程复核 8 个问题，覆盖小文件、对象核对、下载续传和历史净 LTV。未安装或调用客户端 Skill。实例已退出，临时数据库、对象、下载包、改错副本和专用 Go 缓存已清理。未创建 Docker 资源或 JAR。

## 2026-12-21 12:00（北京时间）· 活动停领重开与总发券量

**选题与方案**　现有展示版本和 MySQL 末券竞争各有证据，但同一活动重开可能误重置已发总量。本例复用同库发券事务，把启停与版本也放在活动根行，成功请求优先查回执；新请求才校验版本、启停及额度。相关场景、组件和待办已串联。

**实际验证**　托管 Linux x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。运行 `sh labs/mysql-coupon-claim-quota/verify.sh --lifecycle` 及原入口回归。独立观察连接确认真实 InnoDB 等锁。停领提交拦新发，回滚后等待请求可领；旧页面和后台旧版拒绝，重开后两名会员争最后一张，最终三张，原券重放不再扣配额。另拒绝缩总量到低于已发数。仅测试普通活动、单库合成数据，未接 Redis/Memcached、真实管理权限或实际调度。

**Skill、清理与发布**　格式、项目发现正反检查、61 场景与 1292 条检索案例通过，无客户端模型调用。临时 MySQL 已退出，数据库、解包、依赖与本轮下载删除；无 Docker、无新增 JAR，未动共享缓存。为验证通过内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/efe65d5a8e7355d3567c217935db2ceef480d289)。

## 2026-12-21 12:00（北京时间，Mac）· 发货成功率能否跨集群合计？

**选题与新增价值**　已有[逐集群读数](scenarios/shipment-success-ratio.md#cluster-ratio)能排查同名进程，却无法区分整侧漏登和空闲。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ab2f0b573f8ac8d96be1e4545803b964a22cf0e2)按独立路由配置核对[同仓汇总范围](scenarios/shipment-success-ratio.md#rollup)，保留各集群读数。每条计数先取速率，再按仓汇总尝试量。没有独立范围时只建议看分集群结果。

**实测**　macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0。[固定序列](../labs/prometheus-shipment-ratio-coverage/rollup.test.yml)核对 98/98 和 1/2 合计 99%、全空闲无比例、全失败 0。只检查成员会漏掉额外集群单独留下的名单时间，修复后第 17、18 分钟停显，第 19 分钟恢复。[回环实抓](../labs/prometheus-shipment-ratio-coverage/README.md#rollup)最后东仓约 99%，西仓一侧空闲仍为 80%。整侧漏登、同数错配或范围过期时该仓留空，范围源返回 503 时所有合计消失，修复后恢复。仅一台 Prometheus 抓取合成端点，未测真实控制面、三个来源共同漏登或按单去重。

**回归、检索与清理**　20 条规则检查、5 份发货规则样例、7 份订单规则样例通过。复跑分类漏报、计数冻结、名单和跨集群隔离实抓。保留并发领券活动更新，合并后核对 Skill 格式、链接、61 个场景和 1296 条标注。按检索流程演练 9 个问题，另核对跨监控实例按单去重仍为缺口。未安装或调用客户端 Skill。本轮实例已退出，临时 TSDB、下载包和二进制已清理，未创建 Docker 资源或 JAR。

## 2026-12-21 12:30（北京时间，Mac）· 登录退出返回成功，切主后旧令牌为什么又能访问？

**选题与新增价值**　既有[旧快照对照](scenarios/login-session-availability.md#stale-rdb)没有覆盖异步复制丢写。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b23b4550b0e519d841da46d965b0ca4eb93fefa5)在[登录会话场景](scenarios/login-session-availability.md#sentinel-failover)复用同机独立活跃表。用原 HTTP 服务和 Redis 客户端核对新主上的创建、撤销和另一设备的会话，区分 503、401 与错误放行。

**真实联调**　macOS 26.5 arm64、Python 3.13.7、redis-py 5.2.1、Redis 7.4.12、SQLite 3.50.4。[运行与证据](../labs/redis-session-outage/README.md#sentinel-failover)及[断言](../labs/redis-session-outage/verify_sentinel.py)。同机一主一副本，三个哨兵停一，余下两个确认副本自动晋升。已复制删除保持 401。未复制删除虽已返回 204，切主后仅查 Redis 从 401 变成 200，核对当前表仍为 401，另一设备为 200。新登录未复制为 401。表缺失时返回 503，恢复后区分状态。切主期间退出 503，按原令牌重试两次为 204。未测多主机撤销同步、失去多数或真实身份系统。

**回归与检索**　完整编译入口、指定二进制和 Python 优化模式通过。去掉表检查的隔离副本因已退出会话返回 200 而失败。另核实客户端的 `CKQUORUM` 布尔转换未识别含可用数量的成功回复，改为检查原回复。回归 7.4.2 单实例停机、旧 RDB、断连与超时，以及 7.4.12 滑动续期。Skill 格式、链接、61 个场景和 1300 条标注通过，演练 10 个问题并保留多主机同步缺口。未安装或调用客户端 Skill。实例已退出，专用数据、编译目录、虚拟环境、下载与对照副本已清理。未创建 Docker 资源或 JAR。

## 2026-12-21 13:00（北京时间）· 旧活动页回填与 MySQL 额度联调

**选题与新增价值**　接续 12:00 同库启停、额度和原回执，将此前分别验证的展示层与同库额度组合。Memcached 只缓存对应版本的文案，MySQL 负责当前启停与新发审批；先核对原成功请求，旧页不按新版本直接领券。组件与场景入口已更新。

**实际验证**　托管 Linux x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46、Memcached 1.6.46 与 libevent 2.1.13。运行 `bash labs/memcached-coupon-expiry/verify.sh --mysql-lifecycle`，同命令回归原 Memcached TTL 与 SQLite 3.55.0 场景。停领后迟到的 v1 文案仍真实缓存，但页面丢弃，新请求不发；重开 v3 使用新文案，两人真实等锁争末券，已发 2 后只再发 1，旧成功回执可查。未测真实客户端、整套组合的自然截止、缓存失联、主从切换及压力。

**Skill、清理和推送**　格式、项目发现正反检查及 61 场景 / 1301 案例通过，无模型调用。MySQL、Memcached 临时进程已退出，本轮下载、构建、数据库和私有依赖已清；无 Docker、无新增 JAR，未动共享缓存。为已验证内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b036f09d6b90101c6f6cfe521fbac7118394eeb2)。

## 2026-12-21 13:00（北京时间，Mac）· 两个入口共用同一组缓存，为什么仍会交替命中新旧公开价？

**选题与新增价值**　原[单入口方案](scenarios/box-list-price-view.md#public-cache-pool)可以统一两台缓存的选版，但不同入口各自指定版本时，左侧命中 219 元后右侧仍能命中 199 元。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6565d4da977d357c7c4c56564de0de4a075e86c2)让[双入口逐请求选版](scenarios/box-list-price-view.md#public-cache-entries)，两个读端点共用 SQLite 当前行。条件更新同时核对基线和版本方向，热读也要付出查版开销。

**实测**　macOS 26.5 arm64、NGINX 1.28.0、Python 3.13.7、SQLite 3.50.4。[构建命令与输出](../labs/nginx-product-cache-lock/README.md#shared-selection)及[脚本](../labs/nginx-product-cache-lock/verify_shared.py)。同机六个 NGINX 实例含两个对照入口。两个发布者从 17 竞争切到 18，只有一次生效。已读 17 的旧请求仍可晚到，切换后新读经两入口和两缓存均为 219 元。共用库被锁时两侧返回 503，解锁后恢复。读端点停机只影响本侧。旧基线不能发布更高版本，按 18 发布 19 恢复 199 元。仅合成公开商品，不含跨机一致读、实际报价库发布或全局单次回源。

**回归、检索与清理**　文档命令、普通和优化模式、原缓存锁开关、等待超时、锁龄晚写与单入口双缓存均通过。五个错误副本分别触发预期失败。快进保留并发领券缓存更新后，核对 Skill 格式、链接、61 个场景和 1305 条标注，按流程演练 10 个问题，另核对跨缓存全局一次回源仍为缺口。未安装或调用客户端 Skill。进程均退出，缓存、测试数据库、源码构建目录与错误副本已清理，未创建 Docker 资源或 JAR。

## 2026-12-21 14:00（北京时间）· 清空换代和原加购回执

**选题与方案**　现有商品规格版本不能识别同一买家的新购物车。使用独立代次保护首次写入，清空明细与递增代次同事务；已成功的加购仍只查历史回执，不写新车。原规格及回执方案复用，场景、组件和待办串联。

**实际验证**　OpenAI 托管 Linux x86_64，Python 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46。运行 `sh labs/mysql-sku-spec-resolution/verify.sh --rollover`，亦回归原 SKU 精确选择与购物车争锁。清空中途回滚保留旧 2 件，确认真实锁等待后首次迟到旧请求拒绝。旧成功请求仍回 2，代次异值同号冲突；新车只有 1，旧清空不能删新车，库存保持 4。仅普通购物车，未验历史编码迁移、真实客户端、网络断线或结算。

**Skill、清理和推送**　格式、项目发现正反检查及 61 场景 / 1306 检索案例通过，无实际模型调用。MySQL 进程退出，数据库、下载、解包和私有依赖已清。无 Docker、无新增 JAR，未动共享缓存。为验证通过的内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/afcd9fb691b2e636dd16b76aa3f44549b5a3260a)。

## 2026-12-21 14:30（北京时间，Mac）· 预检两台缓存都正确，换空缓存后为什么填入同版错价？

**选题与新增价值**　[发布前预检](scenarios/box-list-price-view.md#public-cache-pool)只能证明当时的报价。后续冷读时，源站可能仍返回快照 18，金额却由 219 元变成 199 元。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d2eb890c4aa2ad3bdfb5f93237da2dc0fc0fe871)在[公开价回源时核对独立清单](scenarios/box-list-price-view.md#public-cache-refill)。有不可变快照保证时可优先沿用预检，额外核验适用于能接受临时缺价的小响应。

**实测**　macOS 26.5 arm64、NGINX 1.28.0、Python 3.13.7。[运行与输出](../labs/nginx-product-cache-lock/README.md#checked-refill) · [业务断言](../labs/nginx-product-cache-lock/verify_refill.py)。一个入口、两个独立缓存，合成 HTTP 报价源。原端口替换 B 后，直接回源时即使源站修复仍命中 199 元。核验路径上，连续两次错价、重复快照头和私有响应返回 502，缺版返回 503，五次都未填缓存。修复后同键先 MISS 再 HIT 219 元，A 一直命中 219 元。未测清退历史错价、真实发布、跨机和双入口版本库串联。

**回归、检索与清理**　文档普通与优化命令通过，五个独立错误副本均触发预期失败。回归缓存锁开关、超时、锁龄、单入口预检及双入口选版。Skill 格式、链接、61 个场景和 1309 条检索标注通过，按流程演练 10 个问题，另核对跨网关全局单次回源仍为缺口。未安装或调用客户端 Skill。测试进程已退出，临时缓存、回归数据库、构建目录和对照副本已清，无新增 Docker 资源或 JAR。

## 2026-12-21 15:00（北京时间）· 加购回执移出热表

**选题与方案**　接续换代示例，补原回执离开热表后如何继续查回的缺口。热表和历史表共享同一业务键和锁；同库事务移动，仍在活动车代次的回执不移，异常双份不自动采信。场景、组件和待办入口已连通。

**实际验证**　托管 Linux x86_64，MySQL 8.0.46、Python 3.12.16、PyMySQL 1.1.2。`sh labs/mysql-sku-spec-resolution/verify.sh --receipt-archive` 连同选规格、加购锁及换代回归。插历史后回滚仍查回热表；实际竞争等待后命中历史原 2 件，新车还是 1 件，库存 4；同号异内容及双表异常重复拒绝。未验证生产保留、批量吞吐、跨库或历史格式线上迁移。

**Skill、清理与推送**　格式、正反发现、61 场景与 1310 条检索案例通过，未调用模型。MySQL 已退出，临时库、下载、私有依赖与解包已清；无 Docker 或新增 JAR，未碰共享缓存。为验证通过内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5aa3e961821844bff63d3bb82e77bf48c05fbe61)。

## 2026-12-21 15:30（北京时间，Mac）· 发货 CSV 只有表头，如何区分漏传与确认零票？

**选题与价值**　[逐票清单](scenarios/shipment-file-import.md#csv-manifest)原先拒绝空批，直接放开会让只查明细的报表仍显示昨天的运单。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3529dc5dfdd1936aa3bc1b86ba602c15876c2ab8)为[独立封账的零票报表](scenarios/shipment-file-import.md#csv-zero-release)保留每版回执，未发布和零票分别可查。默认仍拒绝空清单。

**实际验证**　macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0。[命令与关键输出](../labs/duckdb-shipment-csv-rejects/README.md#zero-release) · [发布逻辑](../labs/duckdb-shipment-csv-rejects/manifest.py) · [退出恢复断言](../labs/duckdb-shipment-csv-rejects/verify_zero.py)。合成 CSV 与封账输入，真实文件库。提交前退出仍见第 1 版 1 票。提交后直接退出，按明细仍会读到旧版，按回执正确读到第 2 版 0 票。原证重试不增行，复用审批号被拒。第 3 版 4 票 11 件不受迟到零票影响。只测单发布者新库，未验审批来源、旧库迁移、并发写入、掉电或实际交运。

**回归、检索与清理**　最小调用、总量检查、逐票核对和零票测试通过，脚本均回归普通与优化模式。Skill 格式和链接检查通过，61 个场景、1314 条检索标注通过。按流程抽查 10 个问题，另确认仅有总件数不能证明逐票归属。未安装或调用客户端 Skill。进程已退出，CSV、文件库、对照副本、虚拟环境和安装包已清理，未创建 Docker 资源或 JAR。

## 2026-12-21 16:00（北京时间）· 支付日报双进程与发布恢复

**选题与方案**　已有单发布者及封账验证，需补定时和人工补算并发。一个 Linux 主机的所有发布入口共用稳定文件锁；在锁内使用原清单和表 UUID 判断是否继续，不把 EXCHANGE 原子当成整套流程互斥。场景、组件及待办已更新。

**实际验证**　托管 Linux x86_64、Python 3.12.16、ClickHouse Server 22.8.5.29。运行 `sh labs/clickhouse-payment-rollup/verify-publishers.sh`；原 `verify.py` 以 chDB 4.0.2（引擎 25.8.2.1）回归通过。旧版保持 1200 分；批 2 计划后强停，竞争作业先忙再因原计划未完成暂停，原批继续到 1500。批 3 撤销、EXCHANGE 返回后强停，复跑识别在用 UUID，晚到旧批均拒绝；保留 0 分。未验跨机、服务端掉电、HTTP 在途失败、生产上游和性能。

**Skill、清理与发布**　格式、项目发现正反检查、61 场景 / 1315 条检索案例通过，未调用模型。ClickHouse 和发布子进程退出，本轮下载、解包、私有 chDB 依赖和临时库已清；无 Docker 或新增 JAR，未动共享缓存。为验证通过内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/83deaecd2e2c295cb5c75c805cda6b722237d2fc)。

## 2026-12-21 16:00（北京时间，Mac）· 换地址取消旧询价，同连接的另一笔运费还能拿到吗？

**选题与价值**　原有[断开直连](scenarios/carrier-quote-deadline.md#required-quotes)只证明关闭 TCP 后两仓可收到取消。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f82d345db9b174ddfab210965630a469fea67c06)沿用结算入口和 errgroup，补验[同一 HTTP/2 连接上两笔并发结算的取消范围](scenarios/carrier-quote-deadline.md#http2-isolation)，并用真实连接数排除靠重连恢复的情况。

**实测**　macOS 26.5 arm64、Go 1.26.11、x/sync v0.25.0。[命令与输出](../labs/go-errgroup-warehouse-cancel/README.md#http2-isolation) · [请求与连接断言](../labs/go-errgroup-warehouse-cancel/http2_test.go)。两跳 TLS 各一条连接，分别承载 3、6 次请求。两笔共四个仓库请求都在途，调用方取消旧询价只停旧单两仓。另一组旧单西仓缺价，结算返回 502，只有旧东仓观察到取消。两组的并发询价均得 10100 分，重查 5300 分。合成报价，未测 HTTP/2 代理、浏览器、跨机或实际计费。

**回归、检索与清理**　两组各做 25 次竞态检测。直连全套、独立的 Node.js 22.16.0 经 NGINX 1.28.0 的 HTTP/1.1 回归、两套 vet 和竞态检测通过。五个独立错误副本均被断言捕获。Skill 格式与链接、合并前 61 个场景和 1318 条标注通过，保留并发支付日报更新后复核 61 个场景和 1319 条标注通过，演练 10 个问题，另核对取消不能保证免计费。未安装或调用客户端 Skill。进程均已退出，临时工具链、私有依赖与构建缓存、对照副本及测试目录已清，未新增 Docker 资源或 JAR。

## 2026-12-21 17:00（北京时间）· 普通购物车换入已有 SKU

**选题与新增价值**　已有规格精确匹配、加购和换车历史回执；补缺货行换到同车同商品已有规格，保留两者的有效数量与原操作语义。Java JDBC 同库事务认原行 ID/版本、购物车代次和原请求；源下架拒绝，缺货仍在售可换。场景、组件与待办已更新。

**实际验证**　OpenAI 托管 Linux x86_64、JDK 21.0.13.1、Connector/J 8.4.0、MySQL 8.0.46。`sh labs/mysql-cart-switch-sku/verify.sh`：A2＋B3 在目标库存不足、源下架和回执故障时均保留，两者允许合并时只成 B5；同号回 5，异目标拒绝。删除并重建同 SKU 后，首次迟到旧行不写新行。换入空目标另验，库存仍 A0/B6。未接真实客户端、商品版本发布、并发压测、计价与结算。

**Skill、清理与推送**　格式、正反发现、61 场景及 1320 检索案例通过，无实际模型调用。MySQL 退出，临时库、发行包、驱动 JAR、依赖与解包已清；无 Docker 或生成 JAR，未动共享缓存。为验证通过内容更新 `main`，[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8bb5709ab5f361eb01d112c7a87dc2445e6d601e)。

## 2026-12-21 17:30（北京时间，Mac）· 分笔退款入账时进程退出，丢了子号清单怎么办？

**选题与价值**　原[分笔确认](scenarios/partial-refund-budget.md#h2-split)重开时仍有完整申请和子号，原强停只验单行。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3910e4549b8e36ce96bd3f99368b4b3bbed979a2)补上[只凭原付款和批号找回待查子号](scenarios/partial-refund-budget.md#h2-split-crash)。先读全部明细，保留明确失败的记录。待查为空仍可能有退款失败。

**实测**　macOS 26.5 arm64、OpenJDK 25、H2 2.3.232 文件库，`WRITE_DELAY=0`。[命令和输出](../labs/h2-refund-pending-line/README.md#split-crash) · [重开断言](../labs/h2-refund-pending-line/SplitRecovery.java)。子 JVM 在乙提交前和提交返回后分别强停退出 137。前者仅 r2 待查，核实成功后补一次，后者无需再写。均保留 r3 失败和另单 C2 冻结 200 分，原单成功 800 分，加历史 1 分恰好占满 1001 分，异付款同批号未混入。合成回执和审批，未接真实支付，未验跨库补偿、提交内部中断、掉电或写盘故障。

**回归、检索与清理**　原八种模式、新模式、文档提取的 Java 片段及命令通过。去掉付款过滤、仅读未决、跳过提交三个错误副本均被发现。Skill 格式与链接、61 个场景和 1323 条标注检查通过，演练 7 个问题，另查跨库自动补偿仍无匹配。未安装或调用客户端 Skill。测试进程均已退出，临时库、H2 JAR、类文件与对照目录已清理，无本轮 Docker 资源。

## 2026-12-21 18:00（北京时间）· 同款限购订单跨天取消

- 选题：原 SPU 方案只验证下单、跨天重试与缺货回滚，单 SKU 取消例不能直接覆盖同款多规格。新增原 SPU 占用快照，关联[结算场景](scenarios/checkout-stock-reservation.md#spu-cancel-original-hold)及数据库组件入口；不增加外部依赖。
- 版本与环境：仅 OpenAI 托管 Linux x86_64，独立回环 MySQL 8.0.46 / PyMySQL 1.1.2 / CPython 3.12.16，合成订单与支付状态。运行 `sh labs/mysql-spu-daily-limit/verify.sh --cancel`、原 SPU 回归 `sh labs/mysql-spu-daily-limit/verify.sh`、原单 SKU 回归 `sh labs/mysql-daily-purchase-limit/verify.sh`。
- 结果：取消先提交时旧日用量 2/1→0/0，今日仍 2，库存 9/7/9→10/8/10；换归属仍按原桶，重复取消与原下单重试不改账。支付先提交时取消等锁后读到已付，额度和库存不变。两边均用 performance_schema 核对真实阻塞关系；第二个原桶异常时前一个回补回滚、待付款与库存保留。未验真实支付渠道、生产、跨库、旧表迁移或压测。[官方锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)与[锁等待](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)。
- Skill：格式、受控发现及目录问法与证据引用检查通过；不是模型实际调用或用户客户端安装。
- 清理：Docker 不存在、未下载镜像，JAR 基线无新增。测试 MySQL 进程及一次性实例已退出并清除，专用发行包和 Python 驱动已删除；未触碰任何共享缓存。独立检出留到远端核对后移除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ba43e3441443ed0ca7a83f8efae8488c3fd8808b)。

## 2026-12-21 18:00（北京时间，Mac）· 宽车首次预约，首选月台中途检修能自动选备选吗？

**选题与价值**　[单台选位](scenarios/dock-slot-booking.md#fixed-bays)和[按原单改派](scenarios/dock-slot-booking.md#bay-transfer)都要求指定月台。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/db9b9deb85718ec2345e686b1044245b2aec9dce)补上[一个请求内按偏好选择月台](scenarios/dock-slot-booking.md#preferred-docks)。统一顺序锁全部候选，按司机顺序检查整段位置，分别保存原回执和当前占位。

**实测**　macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。[命令和核对查询](../labs/postgres-dock-slot-exclusion/README.md#preferred-docks) · [并发断言](../labs/postgres-dock-slot-exclusion/verify_preferred.py)。B 检修一分钟则选 A，后续改派 B，重试原号仍回 A。两车争 B，先占者提交则第二辆选 A，回滚则第二辆选 B。同号换序拒绝，55P03 不留回执，23514 结果写入失败整笔回滚。只验单库合成预约，未接门禁、候补或已约车辆自动迁移。

**回归、检索与清理**　首次下载超过 60 秒，调整超时后联网跑通。另验指定本地包、错误包拒绝、默认及当地时间全套、文档 Python 与 SQL。倒序加锁、排序后判重和按当前台重放三个错误副本均被检出。合入远端跨日限购取消记录后检查 Skill 格式、链接、61 个场景和 1328 条标注，演练 8 问并确认候补迁移无匹配。未安装或调用客户端 Skill。隔离实例已停，临时库、JAR、驱动和副本已清，无本轮 Docker 资源。

## 2026-12-21 18:30（北京时间，Mac）· 分仓发货表扫到超期但清单缺失，回拨后还能交吗？

**选题与价值**　原[固定期限](scenarios/shipment-file-import.md#expire-workbooks)按实时钟判定。取不到原清单时，回拨后迟到的末表仍可能入账。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/58c3a76c81cd9ad3c538ebc3f8d2609bc8379ff3)增加[按页提交到期标记](scenarios/shipment-file-import.md#clock-rollback)，再到锁外取清单。需完整迁移并显式传 `remember_due=True`，仅覆盖已成功标记的批次。

**实测**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4、Werkzeug 3.1.9、openpyxl 3.1.5。[命令与核账](../labs/openpyxl-shipment-text-ids/README.md#clock-rollback) · [回环上传与故障断言](../labs/openpyxl-shipment-text-ids/verify_clock_rollback.py)。实际上传 XLSX，在隔离库注入时钟回退。旧路径与只迁移均返回 201，标记后迟交返回 409。清理失败 503 保留暂存和标记，取清单时子进程退出后重扫可恢复。后页未标记的第三家仍可提交。未改主机时间，未验时钟前跳、生产调度、掉电或跨机恢复。

**回归、检索与清理**　新增 9 项各跑三次，原 68 项通过，另验文档 Python 片段与 SQL。三个错误副本分别重读时钟、忽略标记、逐行提交，均被发现。Skill 格式、链接、61 个场景及 1332 条标注检查通过，演练 8 问并核对原号复用仍无匹配。未安装或调用客户端 Skill。测试进程已退出，回环端口已释放，临时库、文件、虚拟环境和副本已清理，无本轮 Docker 资源或 JAR。

## 2026-12-21 19:00（北京时间）· 搜索索引已写、发布进程强停后的补扫

- 选题：此前只注入任务失败或写进度前异常，补齐真实发布进程强停和已确认不重发的边界。[标题搜索场景](scenarios/product-title-search.md#mysql-title-worker-crash)、Meilisearch 组件目录及 Skill 互相可达。
- 环境：OpenAI 托管 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46（回环 TLS）、Meilisearch 1.58.0（回环 HTTP）；均为一次性实例。运行 `sh labs/meilisearch-storefront/verify-mysql-projection.sh --worker-crash` 和不带参数的原真库搜索、过滤、排序及补扫回归。
- 结果：v2 任务成功而进度仍 v1，实发 SIGKILL 后恢复为同一 SKU 一条 v2，进度到 v2；v3 已可见而 MySQL 新增 v4 删除，强停重启只发一个删除任务，另一商品不受影响；v5 进度提交后强停，重启无新增任务。按源版本、进度与实际搜索结果三方核对。[官方任务状态](https://www.meilisearch.com/docs/reference/api/async-task-management/get-task)及[任务清单](https://www.meilisearch.com/docs/reference/api/async-task-management/list-tasks)。未验索引/数据库本体停机、未知在途 HTTP、跨机、多发布者、CDC 或生产。
- Skill 格式、受控发现、目录问法与证据检查通过；未做实际模型调用或用户客户端安装。
- 清理：MySQL/Meilisearch 实例及子发布进程结束，专用发行包、Meilisearch 二进制和测试数据已清理；无新增 JAR，无 Docker 镜像，未动共享缓存。独立检出留到远端核对后移除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8adab8b6ee6211700a46526b9af553bc97262795)。

## 2026-12-21 20:00（北京时间，Mac）· 三个哨兵只剩一个，登录为什么先成功又持续报 503？

**选题与价值**　原[切主实验](scenarios/login-session-availability.md#sentinel-failover)只停一台哨兵，仍能选举。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3724245fd631ef4d0a660f6e1c89e40b3ad65bb2)补上[只剩一票时如何判断登录和恢复退出](scenarios/login-session-availability.md#sentinel-quorum)。把自动切换能力、实际登录和设备授权分开核实，避免让全部用户重登或靠降低门槛恢复。

**实测**　macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、redis-py 5.2.1、SQLite 3.50.4。[命令与输出](../labs/redis-session-outage/README.md#sentinel-quorum) · [故障断言](../labs/redis-session-outage/verify_quorum.py)。只剩一票时新建客户端，登录和鉴权均为 200。停主后登录、鉴权、退出均为 503。门槛为 2 时观察 6 秒仅主观下线，独立配置为 1 时达到客观下线但选举中止。恢复原身份的第二台哨兵后两组均自动切主。新主仍有两个键，当前表已撤销的手机为 401，电脑为 200。手机两次补退均为 204，电脑仍能访问。仅同机进程和合成账号，未测网络分区、旧主重新加入、多主机同步或 Spring 切换。

**回归、检索与清理**　从源码构建、指定二进制、直接运行和 Python 优化模式四次结果一致。漏掉本地撤销的隔离副本按预期失败。原切主、单库故障和滑动续期均用 7.4.12 回归。Skill 格式和链接检查通过，索引 61 个场景、1337 条标注。检索演练 7 问，另确认多主机撤销同步仍无匹配。未安装或调用客户端 Skill。回环测试进程已退出，临时数据、构建目录、虚拟环境与故障副本已清理，无本轮 Docker 资源或 JAR。

## 2026-12-21 20:00（北京时间）· 门店接单配置删建后的暂停与恢复

- 选题：原一次性 Watch 示例只覆盖连接正常时同一节点的更新。补齐同名节点版本归零、缺失及坏值的行为，并从场景索引、Skill 与 ZooKeeper 组件入口检索。对照定期读取和 MySQL 事务门禁的边界：[场景](scenarios/store-order-limit-reload.md)。
- 环境：OpenAI 托管 Debian 13 Linux x86_64、OpenJDK 21.0.13.1、ZooKeeper 3.9.7 官方发行包，真实回环单节点与两个独立会话。运行 `sh labs/zookeeper-order-limit-watch/verify.sh --recreate`，并运行不带参数的原 Watch 回归。
- 结果：旧上限 4/v2 允许接 3；节点不存在时连 1 都拒绝；同路径重建上限 1/v0，创建 zxid 不同，只接 1、拒 3。删建完成后才读到非法新值时暂停，修成 2/v1 则可接 2。原回归仍读到 0/v3、随后收到 4/v4。只测进程内接单判定，未测实际订单、会话过期、缺失读取到注册之间的专门竞态、跨集群或旧写入隔离。[官方 Stat/Watch](https://zookeeper.apache.org/doc/r3.9.7/zookeeperProgrammers.html#sc_zkStatStructure)。
- Skill 格式、受控发现及目录问法和证据检查通过，不是客户端模型调用。并发更新后基于新 main 整合，逐字节确认实验补丁未变，重新运行 Skill 检查。
- 清理：实例已结束，校验过的临时 ZooKeeper 发行包、JAR 和数据目录已随脚本清除；检出内 JAR 基线未变。无 Docker、无下载镜像，不触碰共享缓存。独立检出留到远端确认后删除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/369bc1a0d26e42b872c7a7e0fb6b4226314ca4cf)。

## 2026-12-21 20:30（北京时间，Mac）· 零售单少了 200 分，为什么核价显示相符？

**选题与价值**　原接口只按仓和 SKU 匹配，传入两张价目表会忽略标识。修复前复现零售成交 990 分误用会员报价 990 分，差额为 0。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f674a7b383ef274d1c6b4690842e0e61e845702e)让[同仓同款按原行价目表核价](scenarios/order-price-reconciliation.md#price-book)，修复后同一输入取零售报价 1190 分，差额 −200 分。多册来源需显式设置 `require_price_book=True`，避免全部输入同时漏列时回到旧口径。

**实测**　macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。[离线命令和结果](../labs/pandas-effective-price-at-order/README.md#price-book) · [混批断言](../labs/pandas-effective-price-at-order/verify_price_book.py)。同价不同接收时间分开，会员版作废回到暂停，零售同号保留。两个截止、有无作废表合计 756 行与分册结果一致，拒绝 11 组错误输入。[MySQL 联调](../labs/mysql-order-discount-allocation/README.md#price-book)使用 8.0.46 InnoDB/TLS、PyMySQL 1.1.2 和真实定稿表。会员行高 2 分，整单应付 197 分，三行入账差均为 0。合成订单、报价和入账，未接会员资格、支付或自动退款。

**回归、检索与清理**　原四个回放脚本及优惠分摊联调通过，新增脚本在普通与优化模式结果一致。五个故意遗漏分册条件的隔离副本均失败。Skill 格式、链接、62 个场景和 1343 条标注检查通过。检索演练 8 问，另确认不能仅凭当前商品价还原实收并退款。未安装或调用客户端 Skill。临时 MySQL 和 Python 进程已退出，测试库、安装包、虚拟环境与隔离副本已清理，无本轮 Docker 资源或 JAR。

## 2026-12-21 21:00（北京时间）· 积分兑换分次返还

- 选题：原方案只允许一次全额返还，按子单简单防重不能防多子单累计超过实扣。新增独立部分返还设计，按钱包、原扣账和子单核对批准，在原扣账锁下守住累计；不复用有独立额度的旧全退入口。[业务场景](scenarios/wallet-redemption-reversal.md#approved-partial)连接 MySQL 组件与 Skill。
- 环境：仅 OpenAI 托管 Linux x86_64、MySQL 8.0.46 回环 TLS、PyMySQL 1.1.2、CPython 3.12.16；运行 `sh labs/mysql-wallet-reversal-write/verify.sh --partial` 与不带参数的全额回归。
- 结果：原扣 8000，初余额 1000，A 返 5000，已批准 B 返 4000 真实等待原扣账行后超限不入账；C 返 3000 在三处写入后故障全部回滚，原号重试准确补满 8000，余额 9000。已入账重放不多加，改额、无合法审批或错钱包不写。核对子单合计、累计和余额以及其他钱包。[官方锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)和[表级 CHECK](https://dev.mysql.com/doc/refman/8.0/en/create-table-check-constraints.html)。未验真实审批、生产、旧账迁移、提交断线或分库。
- Skill 格式、受控发现及目录问法和证据检查通过；不含模型或用户客户端调用。
- 清理：本轮 MySQL 测试进程、一次性库、下载发行包和驱动已清除；无新增 JAR、无镜像，不动共享缓存。独立检出留到远端核对后删除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b8ffc9b6035a542a36062f713a546311f75f9b85)。

## 2026-12-21 21:00（北京时间，Mac）· 发货失败计数出现 NaN，为什么仍报 100%？

**选题与价值**　旧规则只检查分类计数的当前值和样本数。即使失败序列曾返回 NaN，最新值恢复后蓝集群仍报 100%。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1c421b4e12edaf66e6e08d6c1888fbeb0eb7a257)为[发货成功率](scenarios/shipment-success-ratio.md#counter-values)补上逐条序列的两分钟窗口检查，保留健康分组读数并提供故障定位查询。

**实测**　macOS 26.5 arm64、Python 3.13.7、Prometheus 与 promtool 3.16.0。[命令与结果](../labs/prometheus-shipment-ratio-coverage/README.md#counter-values) · [固定序列](../labs/prometheus-shipment-ratio-coverage/counter-values.test.yml) · [回环实抓](../labs/prometheus-shipment-ratio-coverage/verify_counter_values.py)。旧版在 38 次抓取成功、失败序列窗口总和为 NaN 时仍给出整仓约 99%。修复后原始比例仍为 100%，正式蓝侧与整仓合计均留空，东仓绿侧 50%、西仓 80%。异常样本退出后东仓合计恢复至 99%。负值、正负无穷与合法归零另用固定序列核对。仅实抓合成端点，未接生产看板或承运商，未验按单去重。

**回归、检索与清理**　20 条规则、6 份序列测试与原 5 条抓取路径通过，新增实抓在普通和优化模式均通过。旧规则和分别去掉两项检查的副本均未通过新用例。保留并发新增的积分部分退还工作，合并后复查 Skill 格式、链接、62 个场景、1348 条标注和 8 问检索，另确认跨承运商去重妥投率仍为缺口。未安装或调用客户端 Skill。回环服务和测试进程已退出，临时 TSDB、二进制、归档及副本已清理，无本轮 Docker 资源或 JAR。

## 2026-12-21 21:30（北京时间，Mac）· 询价只领一次额度，为什么主备各收一笔？

**选题与价值**　原[单次发送](scenarios/quote-request-quota.md#outbound-attempt)实测止于直连，客户端关闭重试后代理仍可能切备。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/178bae01c77a64152303348701e6b4ae9a091a09)补上[按次收费的主备询价](scenarios/quote-request-quota.md#proxy-attempt)。仅在每次尝试都要领额的出站路径[关闭透明切备](../labs/redisson-shared-rate/src/test/resources/supplier-attempt.conf)，接受断连直接失败，允许补查时再走共享准入。

**实测**　macOS 26.5 arm64，Maven 3.9.11、Redisson 4.8.0、Valkey 8.1.12、HttpClient 5.6.5、NGINX 1.28.0。[命令与关键输出](../labs/redisson-shared-rate/README.md#proxy-attempt) · [主备接收、日志和计数断言](../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/ProxyQuotaIT.java)。JDK 17.0.16 和 21.0.5 各通过 2 项。合成主站收包后断开，默认一次授权对应主备各一次，代理一行记录两个状态，最终仍返回 200。关闭切备后首次 502 不退额，另一客户端重新领额得到 200。门店及账号各一次 429、策略缺失 503 均未再访问代理。只验同 JVM 两个客户端和一跳回环主备，未验多级代理、真实账单或严格收包窗口。

**回归、检索与清理**　核对 Valkey 子进程归属并隔离 NGINX 临时目录后，重跑上述联调及 JDK 17 原 28 项回归均通过。Skill 格式、链接、62 个场景与 1352 条标注通过。按流程演练 7 问，另核对按供应商实收时间严格限额并保证每店份额仍无匹配。未安装或调用客户端 Skill。测试进程均已退出，本轮 JAR、构建目录、临时数据及下载包已清理，未改动 Docker 资源。

## 2026-12-21 22:00（北京时间）· 监控停机与订单恢复通知区分

- 选题：已覆盖服务发现或名单故障，未覆盖求值进程停止后旧告警自然退出。用同链路持续心跳与接收方独立时钟标记信号过期，避免把业务恢复通知当作健康证据。[场景](scenarios/order-service-monitoring.md#watchdog-outage)连接 Alertmanager 组件和 Skill。
- 环境：仅 OpenAI 托管 Linux amd64、CPython 3.12.16、Prometheus 3.16.0、Alertmanager 0.35.0 官方原生包，合成指标与本地 Webhook。运行 `python3 -B labs/alertmanager-webhook/verify_watchdog.py` 和原 `verify.py`，`promtool`、`amtool` 均校验新配置通过。
- 结果：至少收到两次始终触发的心跳；真实强停 Prometheus 后订单告警收到 resolved，但 HTTP 仍 503，独立接收端识别心跳逾期；启动新的进程，心跳刷新且同一故障重新报出；改回 200 后收到真正恢复对应的 resolved。原双实例分组回归通过。未验整机、独立外部值班、自动关单或生产。[Prometheus 元监控](https://prometheus.io/docs/practices/alerting/#meta-monitoring)。
- Skill 格式、受控发现和目录问法与证据检查通过；未做模型调用或用户客户端安装。
- 清理：两个服务的测试进程、下载的二进制、专用 TSDB 与接收端临时资源已清理；无新增 JAR、无镜像，未动共享缓存。独立检出留到远端核对后删除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/042fa0cf730299ea4ae84179535a22375c463c8c)。

## 2026-12-21 22:30（北京时间，Mac）· 每票都有费率，为什么免单仍记错运单？

**选题与价值**　原[费率唯一性检查](scenarios/shipment-reconciliation-freshness.md#sqlite-freight-rate-cardinality)只遍历实际收到的票。修正费率后在旧版复现三种误发，漏自提票或互换两档都仍是 1300 分，整批空还清除了上版。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f24a7a47fb0d51594dd1ab5cbb7fe62aa6788cf5)在[套价前比对独立封账清单](scenarios/shipment-reconciliation-freshness.md#freight-manifest)，按账户与文本运单区分同号和前导零，逐票检查服务档位和重复，再同事务发布与回读。调用方需传清单，旧表须从原始资料重建核对。

**实测与边界**　macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。[命令与输出](../labs/sqlite-freight-rate-cardinality/README.md#freight-manifest) · [发布函数](../labs/sqlite-freight-rate-cardinality/freight.py) · [文件库断言](../labs/sqlite-freight-rate-cardinality/verify_manifest.py)。三种坏批均被拦下，保留 1200/0/300 分，补齐后发布 900/0/400 分。双连接实测取写锁和提交两处忙，回滚后可重验。子进程在第二票写入前和提交后直接退出，重开分别见旧版和新版。仅验本机单批合成数据，未验真实账单、两端共同缺票、跨批防回退或旧库在线迁移。

**回归、检索与清理**　[原费率断言](../labs/sqlite-freight-rate-cardinality/verify.py)和新增 12 项在普通与优化模式均通过，文档命令已运行。七个隔离错误副本分别省略缺票、多票、档位、重复、写后核对，或改错分组和取锁时机，均未通过相应用例。Skill 格式、链接、62 个场景及 1358 条标注通过。演练 9 问，另查真实承运冲正仍无匹配。未安装或调用客户端 Skill。测试进程已退出，临时库及隔离副本已清理，无本轮 Docker 资源或 JAR。

## 2026-12-21 23:00（北京时间）· 心跳仍在宽限内的误关单回归

- 选题：22 点例程等待旧告警退出和心跳过期，但不判两者顺序，也不关工单。补齐“先收到恢复且上一条心跳仍有效”的窗口和证据校验。[场景与入口](scenarios/order-service-monitoring.md#watchdog-closure-grace)。
- 环境：OpenAI 托管 Linux amd64，Prometheus 3.16.0、Alertmanager 0.35.0、SQLite 3.55.0、CPython 3.12.16。执行 `python3 -B labs/alertmanager-webhook/verify_watchdog.py --closure` 及默认回归；真实回环通知和只读指标探测，SQLite 作本地工单。
- 结果：强停后真实 resolved 在最后心跳后 2.88 秒到达，早于 12 秒宽限，目标仍 503、工单未关。心跳过期和重启后依旧保持原单，错误目标的 200 不算；目标实际 200 后匹配新探测只关一次，复发工单仍不受旧通知/旧探测影响。默认回归通过。未验证生产探测、多目标身份重用、接收端重启与真实工单平台。[官方分组和 Webhook](https://prometheus.io/docs/alerting/latest/configuration/)。
- Skill 格式、发现和目录问法/证据检查通过；无用户客户端或模型调用。
- 清理：两个服务、临时工单/TSDB 和下载发行包均已清理；无新增 JAR、无 Docker 镜像，未动共享缓存。检出留到远端核对后清除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bda9ad4cff30335c68e74f459c749bf53f753267)。

## 2026-12-21 23:00（北京时间，Mac）· 球星卡标题过线只有一张，为什么还要暂停挂价？

**选题与价值**　原样例只在过线候选中判重。同一图像版 PSA 10 的另一个内部 ID 因标题异名仅得 8.511 或 30.769 分时，旧函数都自动挂到了高分 ID。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0497270fbf92f4e7cf53521ac8db6be1b03f8314)改为[在完整同组目录查验唯一性](scenarios/card-grade-return.md#catalog-identity)，该 ID 自己还须过线，不能借用裸卡分数。同步补上场景与组件反查。

**实测**　macOS 26.5 arm64、CPython 3.13.7、RapidFuzz 3.14.7、Go 1.24.2。[运行命令及输出](../labs/rapidfuzz-card-catalog-gate/README.md#catalog-identity) · [身份断言](../labs/rapidfuzz-card-catalog-gate/verify_identity.py) · [整页联调](../labs/rapidfuzz-card-catalog-gate/verify_page.py)。4 种异名与 120 种顺序均保持歧义待核。Go 经回环 HTTP 取两笔成交及一笔挂牌，Python 按原文事件号关联独立标签。单笔冲突或缺标签时交付 0 笔，更正目录后重拉，007 和 7 分别保留 12345、98765 个万分之一单位。未知状态整页拒绝。仅合成目录至内存明细，未验真实鉴定、跨版并发、MySQL 或线上行情。

**回归、检索与清理**　原三满分、前导零和标签断言、新 6 项与联调均通过普通及优化模式，Go 入口回归和文档示例通过。4 个错误副本均被拦下。合并同期监控更新后再验 Skill 格式、链接、62 个场景和 1364 条标注，演练 8 问并核对照片鉴真仍是缺口。未安装或调用客户端 Skill。测试进程、回环服务已退出，临时依赖、构建物及错误副本已清理，无本轮 Docker 资源或 JAR。

## 2026-12-22 00:00（北京时间）· 单券叠同一活动多档满减

- 选题：已有一券一档报价和独立查重例程，尚不能计算同活动从高档掉低档的选择。新增逐候选、含不选券的比较，以及固定版本的最高门槛选一档。[场景](scenarios/coupon-scoped-threshold.md#promotion-tiers)连接组件及 Skill。
- 环境：OpenAI 托管 Linux x86_64、MySQL 8.0.46 回环 TLS、CPython 3.12.16、PyMySQL 1.1.2。执行 `sh labs/mysql-coupon-scope/verify.sh --promotion-tiers` 与原单档 `--promotion` 回归。
- 结果：110 元券后判档，10 元券应付 75，小于不选 85 或 15 元券的 90；金额降一分则不选 84.99 最省。不适用及已核销券未进候选。规则指针切换后旧 RR 快照仍见旧版，下一读新版券前取档、15 元券应付 55；无新订单或核销。[MySQL 窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html)与[一致读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)。未测实际下单、多活动叠加、发布审批或性能。
- Skill 格式、受控发现及问法和证据检查通过；不是用户客户端调用。
- 清理：MySQL 测试进程与临时库、独立发行包和驱动已清理；无新增 JAR、无镜像，未动共享缓存。独立检出留到远端核对后清除。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/341b59cd918042d22e022d5f0c74486a4ebf9983)。

## 2026-12-22 00:00（北京时间，Mac）· 商品不存在和调用端满载为何连累正常库存查询？

- [场景与选型](scenarios/inventory-read-availability.md) · [接入和命令](../labs/resilience4j-inventory/README.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b7790e119b0e5135c4447f7074a5d6047b63cc7c)。原示例只演示 503，换成两次商品缺失 404 后，健康查询也被拒绝。商品页需要区分查无商品、暂不可用和真实库存 0。
- [InventoryReader](../labs/resilience4j-inventory/InventoryReader.java) 在每次重试时先获取进程内并发许可，再进入熔断器。macOS 26.5 arm64，JDK 17.0.16、21.0.5，Resilience4j 2.3.0。[回环 HTTP 断言](../labs/resilience4j-inventory/InventoryProtectionDemo.java)核对两次本地繁忙没有新增流量，调换顺序的对照误开。两次约定缺失不计样本，后续得到 42 和 0。另验路由错误、非法数量、短暂和持续 503、半开重开及恢复。只推进熔断时钟。一次读取收到 503 再 200，也能用完两次探测并在示例阈值下关闭。
- JDK 17 另验接入片段和非法 SKU。五个错误副本均触发断言。JDK 21 复跑[等待预算](../labs/jdk-http-retry-after-budget/README.md)，核对等待决策与实际请求次数。主备切换沿用 2026-12-07 独立证据，未验代理叠加、跨副本并发、生产库存或写入。
- Skill 格式和相对链接通过。同步并保留同期的优惠券改动，合并后 63 个场景、1373 条目录用例通过。按流程演练七个库存问题，额外复核漏自提票和询价主备重发，集群共享上限按缺口处理。未安装或调用客户端。
- 测试服务均退出。已清理本轮依赖、编译产物及临时对照，未操作 Docker 资源。发布核对和独立检出清理另记本轮活动。

## 2026-12-22 01:00（北京时间，Mac）· 库存主备各收两次，怎样只保留一次切备？

- [场景与选型](scenarios/inventory-read-availability.md#proxy-budget) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8b3091f76dac932e8dab06ae1f38422d6fa0740e)。接续库存待办。此前应用隔离和代理切备分别验证，无法从单层配置推断实际访问次数。新增 [代理专用读取方式](../labs/resilience4j-inventory/InventoryReader.java)，保留并发与熔断，应用只尝试一次，由代理按条件切备。
- [构建、命令及输出](../labs/nginx-stock-read-fallback/README.md#proxy-budget)。macOS 26.5 arm64，JDK 17.0.16 和 21.0.5、Resilience4j 2.3.0、NGINX 1.28.0、Python 3.13.7 回环联调。[Java 状态断言](../labs/resilience4j-inventory/ProxyReadDemo.java)与[代理日志及源站实收](../labs/nginx-stock-read-fallback/verify_reader.py)逐笔核对。双重重试使一次读取访问主备共四次。调整后三笔故障读取分别命中 2、2、0 次。实等 5.2 秒后，主站仍 503，备用两次返回真零，应用熔断器关闭。
- 对照约 700 ms 后发出的 503。250 ms 切换窗口不再切备，1300 ms 窗口下读到 7。另验切备会掩盖主站的等待建议，关闭切备后保留 503 和 30 秒等待头。每套联调 14 条代理访问，主站收 14 次，备用收 9 次。未验跨层硬截止、慢响应体、生产摘除及数据同步。
- 直连和独立代理回归通过。四个错误副本均被拦截。Skill 格式、相对链接、63 个场景和 1380 条目录用例通过。沿 Skill 流程演练六个新问题，回查原库存缺失、运费漏票和询价主备重发。端到端硬截止按缺口处理。未安装或调用客户端。
- 本轮服务和构建进程已退出。已清理独立源码、临时二进制、JAR、测试目录和对照副本。未操作 Docker 资源。远端核对与独立检出清理另记本轮活动。

## 2026-12-22 01:30（北京时间，Mac）· 门店配置重建后，旧页面能否覆盖新接单上限？

- [场景和取舍](scenarios/store-order-limit-reload.md#stale-edit) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3f70d68eb068a3da1e8773c1dfaf79beb9e8fe74)。原实验解决 Watch 重新读回，未保护管理端的同号旧写。复现旧 v0 覆盖新 v0，上限从 1 被改为 8，一次接 3 单也被放行。另复现 null 正文令原刷新逻辑抛空指针，现改为停接。
- [管理端与成对读取](../labs/zookeeper-order-limit-watch/LimitEditor.java)在同一笔 multi 中推进持久管理节点并修改或重建配置。旧修改和旧重建都被拒绝。第二项版本错误时管理节点也不变，重新确认后成功。并发修改和重建每次只有一方成功，实测过双方分别胜出。单独写合法值 8 后，成对读取拒绝错配。管理节点缺失不会自动初始化。
- [命令与输出](../labs/zookeeper-order-limit-watch/README.md#stale-edit) · [三会话断言](../labs/zookeeper-order-limit-watch/GuardedEdits.java)。macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7 真实单节点。原 Watch 与删建回归通过。下载超时调整后默认下载和本地发行包均通过。错误包和四组错误代码均触发检查。方案要求管理节点不被重置、所有写者遵守协议。仅在进程内判定接单，未验线上 ACL、集群、会话故障或真实订单。
- Skill 格式与链接通过。63 个场景、1387 条目录用例通过。演练六个新问题，回查旧配置重建、库存主备重发和运费漏票，跨机累计占用按缺口处理。未安装或调用客户端。
- Java 进程和回环服务已退出。已清理发行包、临时 JAR、编译输出、快照、事务日志和对照目录。未操作 Docker 资源。推送核对和独立检出清理另记本轮活动。

## 2026-12-22 02:00（北京时间，Mac）· 分片都在线，为什么库存报表还能漏掉 48 个 SKU？

- [场景与选型](scenarios/clickhouse-product-current-version.md#report-limits) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca771032b68d1130c21f5f244e20c88d03442143)。原查询能防止跳过不可用分片，却无法阻止账号允许的部分聚合。现在[全局查询](../labs/clickhouse-distributed-product-final/reconcile.sql)保留数值上限，超限抛错。[发布入口](../labs/clickhouse-distributed-product-final/publication.py)再按独立、同一时点的清单核对商品和最高版本，默认读取留存历史。
- [复现命令与证据](../labs/clickhouse-distributed-product-final/README.md#report-limits) · [两片断言](../labs/clickhouse-distributed-product-final/verify_limits.py)。在本机隔离的两个 ClickHouse 22.8.21.38 实例上两次复现旧查询成功但只返回 17/65 个 SKU，合计 23 件，无待核对项。具体漏项随处理顺序变化。新查询在原始表和替换表两条路径分别触发分组、读取、叶节点读取、排序、结果五类限制，均保留上批 64 件。恢复足够的分组预算后，同批重读和重试都得到 71 件。另核对真零放行、同版冲突拦截，默认和物化视图修复回归通过。
- 测试用合成封账清单和内存接收表。未验证生产同步水位、持久化发布和超时触发。另做 Python 校验器合成输入检查。Skill 格式与链接、63 个场景及 1394 条目录用例通过。按检索流程演练 6 个新问题，回查逐片修复、库存主备重试和门店配置重建，未安装或调用客户端。
- 本轮 7 个临时容器均已移除，测试进程和临时文件已清理。复用本机原有镜像，镜像、容器、网络、卷清单与基线一致。

## 2026-12-22 02:00（北京时间）· 备用库存已回 200，但正文只读到一半

- 接续同期主备与熔断联调，补齐未覆盖的正文预算，不重复切换次数用例。[场景和接入](scenarios/inventory-read-availability.md#body-budget) · [运行命令和对照](../labs/nginx-stock-read-fallback/README.md#body-budget) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3a8eb1e05d3d79de195921e8b133cbe0c5daba0f)。
- 云端 Linux x86_64，NGINX 1.28.0、Resilience4j 2.3.0、OpenJDK 21.0.13.1、Python 3.12.16。执行 `sh labs/resilience4j-inventory/verify.sh --proxy`，保留直连及切备回归。云端仅有模块编译器，用临时包装器展开依赖通配符并以 Java 17 源码/字节码级别在 JDK 21 编译；不作 JDK 17 新验证。主 503、备用先发 7 再发 2，完整读到库存 72。暂停备用在正文中间，450 ms 的 Java 预算到期，返回暂不可查且无数量，主备各一次，无应用重试；应用观测 486 ms（包含取消及返回开销）。将等待改成无预算的对照副本耗时 1597 ms，被时间断言拒绝。整套日志 17 次代理请求，主/备 17/11，独立代理的四组 503 回归通过。Python 验证 Java 返回时备用处理器仍在闸门等待；不证明生产服务会撤销工作。示例读超时计作一笔失败样本，不适用于库存写入，也未验整页 SLA 或跨多个代理。
- Skill 格式、项目发现和目录索引通过（63 个场景、1395 条标注用例）；按库存对象、正文截断与等待结果找到本场景、Java 实现和源站断言。合并远端 ClickHouse 并发更新后再次核对索引、格式、链接，库存测试文件补丁与实测版逐字节一致。没有实际客户端模型调用。
- 无运行前 Docker 或 JAR 操作，已删除本轮依赖 JAR、编译类、NGINX 解包与二进制，验证进程正常退出。独立检出推送核实后清理，不清理共享缓存。

## 2026-12-22 02:30（北京时间，Mac）· 首单正在改址，后面的发货单能否先处理？

- [场景与取舍](scenarios/shipment-address-snapshot.md#bounded-sweep) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6ba1cfdb72f3634e9e296ae6f373844af5dfc7da)。已有补扫遇首单锁等待会整页中断，持续满页又可能回不到跳过的旧单。允许跨单推进时，[分页入口](../labs/mysql-shipment-address-snapshot/bounded_sweep.py)固定本轮最大待发号，只在[发货主键锁](../labs/mysql-shipment-address-snapshot/check.py)跳过繁忙行，到头重扫并复核当前地址版本。严格有序的业务不能直接使用。
- [运行命令与输出](../labs/mysql-shipment-address-snapshot/README.md#bounded-sweep) · [断言与核对 SQL](../labs/mysql-shipment-address-snapshot/verify_bounded.py)。本机隔离 MySQL 8.4.13、PyMySQL 1.1.2、InnoDB、TLS。旧补扫等 201 报 1205，202 无意图。新路径先办 202，在 203 回头，201 只建一笔 B/v2 意图。301 改址回滚仍为 A/v1。另一连接先取得 402，重放旧页未越界处理 403。最终版三次通过，含文档命令、默认地址、双向争锁及原补扫回归。临时对照副本去掉跳锁或上界均触发预期失败。
- 只验证了本地意图和消费函数。未重跑 JetStream，未验证持续调度、永久锁定时限或真实寄件。Skill 格式、链接、63 个场景及 1401 条目录用例通过。按流程演练 5 个新问题，回查提醒重投、租约接管和库存报表，另标明永久持锁的时限缺口。未安装或调用客户端。
- 已核对本轮 9 个临时容器均移除，测试进程、临时依赖及对照副本已清理，Docker 镜像、容器、卷和网络清单与基线一致。

## 2026-12-22 03:00（北京时间）· 运费合计没变，错费率与迟到旧版仍须拦住

- 接续已验证的独立出库清单，补上从财务来源独立核价及按同账期递增修订发布。[场景与选型](scenarios/shipment-reconciliation-freshness.md#freight-release-fence) · [接入和复现](../labs/sqlite-freight-rate-cardinality/README.md#release-fence) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ddff6c8a2bbba6da3ae77554de620a4a5e6bf651)。
- OpenAI 托管 Linux x86_64，CPython 3.12.16、SQLite 3.55.0。执行 `python3 -B labs/sqlite-freight-rate-cardinality/verify_release.py`，文件库 WAL 多连接 6 项通过：合计同为 1300 分，候选 840/0/460 对批准 850/0/450 不符时保留 v2；更正后才切 v3。旧 v2 在新版提交前遇锁、提交后即使完整重导旧费率也拒绝；v3 同内容重放不写，同版本异内容拒绝。版号写入失败时整批回滚，旧/新读者各见完整快照。分别去掉逐票金额检查、旧版拒绝的对照副本均被测试拦截。原 `verify.py` 和 12 个清单回归通过。
- Skill 格式、项目发现、目录与链接通过（63 场景、1402 标注用例）。沿「运费、同额错票、旧批覆盖」核对对应该场景与文件库断言，区分已收录的漏免费票方案，没有实际客户端调用。
- 仅合成批准与出库记录，不连接承运平台、生产财务、外部审核或真实账单；旧库迁移、旧备份回滚、历史版归档待验。已删除独立 SQLite 数据库和对照临时目录，未生成 JAR，云端无 Docker，不清理共享缓存；独立检出推送核实后清理。

## 2026-12-22 03:00（北京时间，Mac）· 重导榜单审批，为什么两期只剩一份决议？

- [业务场景](scenarios/leaderboard-award-cutoff.md#history-guard) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bd3b7bc2d76de4d2a45235ae6a1ef7e0481cc5a7)。旧代码能阻止显式更新和删除，批量替换却会在同一行同时撞上两期的唯一键。本机复现两份决议变一份，两个原请求均失效，错号仍能发布第一期六席。现在[插入时保护计分、封榜和审批](../labs/valkey-warehouse-leaderboard-ties/settlement.py)，旧库须先[比对独立审批并在离线副本升级](../labs/valkey-warehouse-leaderboard-ties/upgrade_guards.py)。
- [运行与核对](../labs/valkey-warehouse-leaderboard-ties/README.md#history-guard) · [新旧库断言](../labs/valkey-warehouse-leaderboard-ties/verify_history.py) · [积分回归](../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)。SQLite 3.50.4 分别与 Redis 7.4.12、Valkey 8.1.12 联调。删缓存后两期原号重放仍为 6 席和 5 席。另用原提交生成的库复核一期已发布、一期待发布的升级。Redis 路径另接 PostgreSQL 17.8，发到 300 分时遇旧结构暂停，升级并拒绝错号后只补三人，最终两期 600/500 分。归档输入为合成数据，未接真实审批、第三方钱包或冲正。
- 保留远端并发更新的运费修订和维护记录，实测代码逐文件核对未变。Skill 格式、链接、63 个场景和 1408 条标注用例通过。按流程演练五个新问题，回查缓存恢复、人工补发、发货改址和运费重跑，另标明仅凭排名无法恢复外部审批。未安装或调用客户端。
- 测试服务均已退出。已移除本轮临时库、构建目录、源码包、JAR 和 Python 依赖。Docker 仅核对清单，网络清单各增减一项，未操作这些资源。

## 2026-12-22 04:00（北京时间）· 夏令时把新客首日变成 23 或 25 小时

- 原北京时间 SQL 不替换。补齐跨业务时区报表按当地自然日归属的缺口：用版本化 IANA 日历落 UTC 两端，MySQL 关联注册、付款和双源封账。[场景](scenarios/signup-payment-ltv.md#zoned-days) · [运行与边界](../labs/mysql-cohort-payment-ltv/README.md#zoned-days) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8d7f88a8f9705a58ce329cce246ef85a91b17009)。
- OpenAI 托管 Debian Linux x86_64，CPython 3.12.16／tzdata 2026c，PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 隔离回环 TLS。运行 `sh labs/mysql-cohort-payment-ltv/verify.sh --zoned`：洛杉矶春季 D0 200 分、D1 累计 230；秋季 200／300，两笔 01:30 都计入，最后 1 毫秒与次日零点分别归正确窗；上海同一秋季事实 D0 140。每队列原注册分母 2。提前结算、错或缺日历及邻日重叠、缺双流不出数。改会话 UTC+8 不改观测。另验原 `--dashboard` 自然日标签回归。固定 24 小时付款窗口的错误对照被春季边界断言拦截。
- Skill 格式、项目发现和目录检查（63 场景、1409 标注用例）通过。通过「注册首日、夏令时、两笔本地同刻」演练场景检索，未实际安装或调用用户客户端。
- 合成数据，未验生产支付、退款、真实采集封账或 Quick BI、多时区汇总。已清理本轮 SQL 实例、发行包、隔离依赖和对照目录；未生成 JAR、云端无 Docker，不动共享缓存。独立检出推送核对后清理。

## 2026-12-22 04:00（北京时间，Mac）· 商品卡片已改名，为什么旧词还能搜到？

- [场景](scenarios/product-title-search.md#postings-check) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9fe00afada50a754f0ddcc6620aabe4519d71c08)。旧版可发布并重开一份错误目录，按 SKU 查到「旅行背包」，抽查「苹果手机」也通过，搜「蓝牙耳机」却返回已改名的 007。现在按商品快照逐段校对有效文档、货号、词项、次数和位置，保留独立的业务短语检查。
- [实测与命令](../labs/lucene-smartcn-catalog-title/README.md#postings-check) · macOS 26.5 arm64、OpenJDK 21.0.5、Lucene 10.6.0。在线与预取两次运行 `--postings`，九类错误均未切换热视图或 CURRENT。旧指针指向坏目录时拒绝重启加载和同号重放，重建后新进程确认「旅行背包」仅 007、「蓝牙耳机」仅 009。另跑默认示例、分词切换、重启和多发布者回归。全量核对限单机小目录，未验大目录性能和跨机发布。
- [检索入口](../skills/middleware-solutions/references/routing.md) · Skill 文件头、相关本地链接和新增锚点通过，63 个场景、1415 条目录用例通过。演练改名、串货、短语间隔、货号、坏指针，抽查重启选版、积分补发和发货改址，跨机一致性保留为缺口。未安装或调用客户端。
- 已清理本轮临时索引、依赖 JAR、编译产物及对照目录，测试进程均退出。Docker 仅核对资源清单。

## 2026-12-22 05:00（北京时间）· 多档满减从报价接到核销

- 已有“最高达到档”预览和独立单档建单；本轮复用最高档查询核销用户明确确认的选项。[场景和接入](scenarios/coupon-scoped-threshold.md#promotion-tier-checkout) · [命令与证据](../labs/mysql-coupon-scope/README.md#promotion-tier-checkout) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c29ba0d8059667d900a1793f264730fe5036875d)。
- 云端 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2，MySQL 8.0.46/InnoDB、READ COMMITTED、环回 TLS。运行 `sh labs/mysql-coupon-scope/verify.sh --promotion-tier-checkout`。管理员先持锁则 v1 过期拒绝；相同 v2 但旧金额也不写。明确选 15 元券付 89 元，不默换应付 75 元的 10 元券；不选券的 109.99 元按最高档减 25。标券后注入失败无占券或订单。建单先持 v2 时管理员等；切 v3 后重放仍为 v2 的 75 元。前后状态及两方向 PRIMARY 等待已核对。去掉规则共享锁的错误副本未观察到规定等待，断言失败。原多档预览和单档建单两项回归通过。
- Skill 格式、项目发现、索引与链接检查通过（63 场景、1416 标注用例）。通过「多档、下单、选券确认」定位同库建单而非预览或退款；未装用户客户端或执行模型。
- 不含真实支付、支付后退券、真实规约变更、库存预留、多活动或跨库。停止并清理本轮实例、临时驱动、发行包和对照文件；未生成 JAR，云端无 Docker，不动共享缓存，独立检出推送核实后清理。

## 2026-12-22 06:00（北京时间）· 两车已交换时段，重发不能换回去

- 基础交换只返回状态，原响应未知时误把过期当失败可能引发再次换车。本轮在同一 PostgreSQL 事务保存请求、两张新时段和版本。[场景和接入](scenarios/dock-slot-booking.md#swap-receipt) · [命令与证据](../labs/postgres-dock-slot-exclusion/README.md#swap-receipt) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7fef80b275c4a396f04e30bb00b743f2552160d7)。
- 云端 Linux x86_64、CPython 3.12.16、PostgreSQL 17.8、psycopg 3.3.2、btree_gist 1.7。执行 `sh labs/postgres-dock-slot-exclusion/verify.sh`，全套既有回归通过。真实三连接观察同号反序重投等待：首次 A10/B11 → A11/B10，两个提交结果均是 v2/v2 和相同时段；后续再交换到 v3/v3 后重连回查仍是旧回执。同号改版本冲突、新号旧版本拒绝；注入回执写错时两行及请求号回滚，重试成功。去掉请求对规范化的错误副本触发同号结果不一致断言。
- Skill 格式、项目发现、索引和链接检查通过（63 场景、1417 标注用例）；按「两车交换、回执未知、反向参数」定位交换回执，区分单车改约和重新交换。未执行用户客户端模型。
- 模拟响应未拿到后的同号回查，未验真实断网、跨台、门禁/通知、迁移或归档。本轮 PostgreSQL 实例、包 JAR、临时驱动及对照均清理，云端无 Docker，不动共享缓存；独立检出推送核对后清理。

## 2026-12-22 07:00（北京时间）· 发货待发事件按票退避与原号补发

- 选题：同步 main，核对两票已有重投、迟提交与归档示例；补上多发送者下无匹配流只延迟失败票、其他票继续发送和达到上限后的回补。核对 MySQL 官方锁定读、nats.py 官方示例与无流行为。
- 云端 Linux x86_64 普通用户，真实 MySQL 8.0.46/InnoDB、PyMySQL 1.1.2、JetStream 2.15.3、nats-py 2.13.0。运行 `bash labs/nats-mysql-shipment-outbox/verify.sh --retry-schedule` 和默认回归。A 仓 201 无匹配流，接手后旧代数的迟到失败不能改新租约，重试点 115 前不重领；B 仓 202 独立入账 12。第二次失败挂起；补流后按当前代数解挂及原号重发，最终 201/202 各 12。窗口内重发返回同一流序号，原回归验证窗口外重发不重复入账。
- 使用逻辑钟，未验生产调度、集群、真实授权或在线表迁移。Skill 结构、项目发现有/无及 63 场景/1418 条检索样例静态通过，未调用客户端或模型。
- 实际清理：临时 MySQL、JetStream 与本轮下载依赖均已移除，无对应进程；JAR 与基线一致，云端无 Docker、无新增镜像；共享缓存未动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7f96c526b5ab1b89c619a9f965d22ba8b0bd88a3)。

## 2026-12-22 07:30（北京时间，Mac）· 一笔收款换了通知号，两张同额订单能否都发货？

- [场景](scenarios/payment-notify-idempotency.md#pg-trade) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/81dce7d97929fb129514921976851c77a8529937)。原 PostgreSQL 入口只处理通知号，丢掉交易号后，两个不同通知能让两张同额单都进入履约。新增按渠道和商户分别约束交易与通知的方案，一笔只付一单时使用。跨单撞号拒绝，已付或已关单的新交易仅待核查。
- [命令和证据](../labs/postgres-payment-notify-idempotency/README.md#pg-trade) · macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、psycopg 3.3.2。原入口回归及 `--trade` 在线一次、预取三次通过。观察到实际阻塞，先占者提交则另一单被拒，回滚则等待者接手。通知冲突回滚释放交易，等锁报 55P03 的 H 按原号重试成功。重连核对 12 条通知、9 笔交易、6 条待履约和 3 笔待核查。合成支付证据，未验实际扣款、签名、发货、退款或合并付款。
- [检索](../skills/middleware-solutions/references/routing.md) · Skill 文件头、相关链接、63 个场景和 1425 条目录用例通过。演练跨单、同单第二笔、冲突回滚、锁超时、等待接手和商户隔离，另查 MySQL 编号、补发积分及发货改址。合并付款分摊保留缺口。未安装或调用客户端。
- 临时数据库与测试进程已退出，已清理本轮 JAR、解包、驱动及对照目录。Docker 仅查清单。

## 2026-12-22 08:00（北京时间）· 运费 Parquet 验列后同名换件

- 选题：原运费示例覆盖必填列和空分片，但假定文件不可覆盖。补上共享收件路径被同名替换时固定已批准字节，并用真实报表明细验收。核对 [DuckDB 官方按名称合并](https://duckdb.org/2025/01/10/union-by-name)与[事务文档](https://duckdb.org/docs/current/sql/statements/transactions)。
- OpenAI 云端 Debian 13 x86_64、Python 3.12.16、DuckDB 1.5.0。运行 `python3 -B labs/duckdb-parquet-schema/test_approved_files.py`（默认及 `PYTHONOPTIMIZE=1`），另跑 `test_required_fee.py` 回归。同运单、列和长度的替换使未固定路径读出两票 3100 分；先换、缺件、截断、超预算及提交前中断均保留旧账 1400 分；先固定后换仍按批准的 1200+900 分发布 2100 分。
- 仅本地合成文件、单发布者；未验证真实审批、分片覆盖、远端对象、断电、多进程竞争或大表性能。结构、项目发现有/无、63 场景及 1426 条检索样例静态通过，未调用模型或客户端。
- 副本、临时报表库与本轮依赖均移除；JAR 与基线一致；Docker 不存在，无镜像变化或全局清理，未触碰共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/64272fd267f1f9924fb59f9f514f5259511f9497)。

## 2026-12-22 09:00（北京时间）· 运费 JSON 原文门禁

- 选题：原 JSON_TABLE 示例只核对 MySQL 保存后的金额，补上无法从存后字段判断的重复键和次分。查阅 [MySQL JSON 常规化](https://dev.mysql.com/doc/refman/8.0/en/json.html)及官方 JSON_TABLE、Python JSON 解码文档。
- 云端 Debian 13 x86_64，MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。运行 `sh labs/mysql-json-table-shipment-fees/verify-exact.sh --raw` 和同脚本默认回归。存后查询把含重复字段和原文有次分的两笔判为 READY，金额 19.30 与 12.30；原件门禁拒绝两笔。提交前注入异常、另一连接及事后均见零；正常原件的投影读得 1230/−25 分，回执 1205 分；同号原样重放、换件被拒。
- 合成单库、单币种，未接真实 HTTP、承运商接口、线上迁移或高并发。Skill 格式与项目发现有/无通过，63 场景、1427 条静态检索用例，不是客户端或模型实测。
- 临时数据库、测试进程及本轮下载已移除；无 JAR 新增，Docker 不存在，无镜像或共享缓存清理。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a3e99bb19fb69597e36e9e636dae270a5aee2292)。

## 2026-12-22 09:00（北京时间，Mac）· 钱包明细和小计为什么差了一笔？

- [场景](scenarios/wallet-event-codes.md#statement-snapshot) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f5ae4ad7aaf27e8c140704ade59d8e9fef136dee)。接续上轮核查。原表租户和账户为 BIGINT，调用方为传给 int 接口而强转会把大号查成小号。改为两处 long 绑定，让同张单的明细与分组查询共用一个短只读事务。
- [命令及证据](../labs/mysql-wallet-event-codes/README.md#statement-snapshot) · macOS 26.5 arm64、JDK 21.0.5、MySQL 8.0.46、Connector/J 8.4.0、PyMySQL 1.1.2。真实双连接对照，强转得到 500，完整编号得到 810。并发入账时自动提交读到 810/850，READ COMMITTED 读到 850/900，REPEATABLE READ 返回 900/900，下一次读到 960/960。越界拒绝、带符号账目再读、原分类及币种回归通过。仅合成单库数据，未测生产授权或大账单跨库导出。
- [检索](../skills/middleware-solutions/references/routing.md) · 保留远端运费更新，重新验证 Skill 文件头、链接、63 个场景与 1432 条目录用例。演练大编号、并发小计、事务隔离和汇总越界，抽查同名流水、积分补发与发货改址。跨分片快照保留缺口，未安装或调用客户端。
- 本轮测试进程已退出，已清理临时实例、驱动、JAR、证书和解包目录。Docker 仅核对资源清单。

## 2026-12-22 09:30（北京时间，Mac）· 发货 P95 相同，250 毫秒达标率为何不同

- [发货耗时场景](scenarios/shipment-latency-slo.md#hdr-threshold) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6873b2069c671fc76372d982298c341ca2a0e3db) · [命令与核对表](../labs/hdrhistogram-replica-percentile/README.md#hdr-threshold)。原例能合并分位，却无法从压缩分布还原临界笔数。本轮在采集端保留原值达标数，汇总端核对名单、分钟和重复报告。
- macOS 26.5 arm64、OpenJDK 21.0.5、HdrHistogram 2.2.1。执行 `sh labs/hdrhistogram-replica-percentile/verify.sh --threshold`。两批 P95 同为 250111 微秒，按桶都算 95 笔，原值分别是 94/100 未达标与 95/100 达标。验证双线程重报、迟报补齐、冲突撤回与重建、空窗和超量程封窗保护。另跑默认入口回归 1010 笔报价。六组独立改坏计数、去重和校验的对照均触发预期断言。
- 合成耗时，真实 JVM 内压缩与合并。未联调网络传输、跨机重启、生产发货、看板或 Prometheus。Skill 文件头和本地链接检查通过，63 个场景、1438 条目录用例通过。按流程演练五个发货问题，另查发货成功率、在线换机、发货改址，持久去重保留为缺口。未安装或调用客户端。
- 本轮测试进程已退出，临时 JAR、编译文件和对照副本已清理。Docker 仅查清单。推送核对与检出清理另记在本机活动记录。

## 2026-12-22 10:00（北京时间）· Redis 临时限额的取消与换轮

- 选题：已有 EXEC 命令失败及一次扣量回执，但未实测取消后旧申请和跨轮同号。优先补临时单 SKU 的终态和轮次校验，不把配额当持久库存。参考 [Redis Lua](https://redis.io/docs/latest/interact/programmability/eval-intro/)及 [HSET](https://redis.io/docs/latest/commands/hset/)。
- OpenAI 云端 Linux x86_64，真实 Redis 7.4.12、redis-py 7.4.0。按示例在临时回环运行 `test_quota_lifecycle.py` 与原 `test_exec.py`。两连接同时取消只退一次，5→3→5；第二单占 4 后为 1，旧申请与取消重放不突破终态。新轮用同请求号 6→3；旧轮取消和申请不动新余量；当前轮取消回 6。坏余量拒绝部分更新。
- 未验 TTL、网络分区、真实订单、复制或多 SKU。Skill 结构/两种项目发现及 63 场景、1439 条静态检索用例通过，未启动客户端或模型。
- Redis 实例与数据、构建产物、源码、下载、私有 Python 依赖均移除；JAR 基线无差异；Docker 不存在，没有本轮镜像或共享缓存清理。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d5ce65b0f4ec35e8521d4fb4b8fde4d7c9fa12a4)。

## 2026-12-22 10:00（北京时间，Mac）· 商品批量查价时避免同页混用两版价格

- [商城 SKU 价格发布](scenarios/catalog-sku-price-publication.md#bulk-price-version) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5b59e5228cce55432d5fe267848556fdfcc55035) · [接入、命令与结果](../labs/caffeine-bulk-product-prices/README.md#bulk-price-version)。原有批量加载只核对静态查询次数。现在用同一个加载器复现 A 命中旧价 4900 分、B 补到新价 6200 分，再验证按公开版号缓存并在补查前锁定复核。
- macOS 26.5 arm64、OpenJDK 17.0.16 和 21.0.5、Maven 3.9.11、Caffeine 3.3.1、H2 2.5.252。执行 `./mvnw -B -ntp -f labs/caffeine-bulk-product-prices/pom.xml clean test`，含原用例共 8 项通过。会话表确认读者等待，发布提交后返回 5900、6200，回滚后返回 4900、5200。连续切版只重试一次，新请求恢复。另验撤价、免费、缺行及查询故障。四个独立反例均被断言捕获。
- 合成公开价格，真实单 JVM 多连接联调。未验多应用、跨分片、灾备回档或生产写入口。Skill 文件头与链接检查通过，63 个场景、1445 个目录用例通过。按流程演练五个批量查价问题，另查会员排序、整页缓存、结算核价，跨库原子发布保留为缺口。未安装或调用客户端。
- 已保留并行更新的库存配额场景。本轮进程已退出，专用 Maven、依赖、编译产物及反例副本已清理。Docker 仅核对清单。远端核验和检出清理另记本机活动记录。

## 2026-12-22 10:30（北京时间，Mac）· 七日去重买家、同日多单与跨日复购

- [销售日报场景](scenarios/daily-sales-day-boundary.md#rolling-buyers) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2139a861cff2f876ddc299204d00446fa93e53bd) · [接入与核对表](../labs/duckdb-distinct-buyer-rollup/README.md#rolling-buyers)。原先只有单日渠道汇总，场景待办也缺滚动统计。现在从每个展示日向前读六天，按会员分别计订单和付款日。缺报只让受影响的窗口待核。
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4 运行 `sh labs/duckdb-distinct-buyer-rollup/verify.sh --rolling`。原渠道例回归通过。另一组七日样本按天加为 4、按渠道加为 5，实际 3 位买家，其中 2 位至少买两单、1 位跨日复购。等额换买家获批后变为 4、1、0。另验双连接提交可见性、补报恢复、9 组异常回滚，179 单的 44 个跨年窗口与 Python 逐窗扫描一致。
- 合成数据与真实内存库，未验真实封账、退款净额、跨机发布或生产性能。Skill 文件头、本地链接、63 个场景与 1452 条目录用例检查通过。按流程演练六个买家问题，抽查首付、首页访问、支付更正。退款后剔除净额归零买家仍为缺口。未安装或调用客户端。
- 本轮进程已退出，专用依赖、七份反例副本及临时目录均已清理。Docker 仅查清单，推送和检出清理另记本机活动记录。

## 2026-12-22 11:00（北京时间）· 多档下单选券等锁到期

- 选题：同步主线，对照多档选券、限品券及单券到期旧例。多档原提交锁选定券但不复核到期，为它补期限状态和不替换的证据。核对 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)及[数据库时间函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html)。
- OpenAI 托管 Debian 13 x86_64，MySQL 8.0.46/InnoDB、Python 3.12.16、PyMySQL 1.1.2。运行 `sh labs/mysql-coupon-scope/verify.sh --promotion-tier-checkout` 与 `--coupon-expiry`。两券都 ¥75、不选 ¥85；实际观察 InnoDB 主键锁等待跨截止，选中券被拒且零订单、零占用、同价券不替换。未知期限拒绝；明确无期限才接受。期限内的 ¥75 原订单在实际过期、活动改版后仍重放；原多档争锁/回滚和单券截止等值对照通过。
- 只测合成的占用决定时点，未接实际支付、历史 NULL 规则或线上迁移。Skill 结构与发现有/无通过，63 场景、1453 条检索用例静态通过，未调用真实客户端或模型。
- 实际清理临时 MySQL、进程及本轮私有下载；JAR 基线无变化，未安装 Docker 或下载镜像，共享缓存未动。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/931a605ad4b340088b88344c5bfdb4bfe2c696c6)。

## 2026-12-22 11:00（北京时间，Mac）· 门店接单上限在断线期间被调低

- [场景与取舍](scenarios/store-order-limit-reload.md#worker-session) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fee4e84693d1e0d0c7e6cb4f37f49f5d0978754d) · [运行与断言](../labs/zookeeper-order-limit-watch/README.md#worker-session)。原例核验删建和并发编辑，未覆盖恢复连接到读回配置之间的接单风险。补上事件停接、迟到读取失效、过期换会话及无通知定时补读。
- macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7，执行 `sh labs/zookeeper-order-limit-watch/verify.sh --reconnect`。移动独立单节点的回环监听端口，短断重连后仍停接，核验后接 1、拒 3。长断至临时节点消失，原会话收到 Expired，新会话核验后接 2、拒 3。另验单写 8 被拒和新门店定时读回。最终版本本地包两次、在线包一次，原三种入口均回归通过。
- 实测真实 ZooKeeper 会话和进程内判定。断开到回调仍有延迟，未测真实订单、集群切主、生产授权和跨实例累计限额。Skill 文件头与链接、63 个场景及 1459 条目录用例通过，演练五个门店问题，另查旧页面、同款限购和 Nacos 启动。未安装或调用客户端。
- 已保留并发更新的优惠券过期方案。测试进程已退出，发行包、快照、事务日志、编译文件、三份反例和临时目录已清理。Docker 仅查清单，远端核验和检出清理另记本机活动记录。

## 2026-12-22 11:30（北京时间，Mac）· 商品类目下线或拆分时，怎样迁走原商品

- [场景与取舍](scenarios/catalog-category-approval.md#category-retirement) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d7fbd505e0a708c5a202a1e4ae1194778cd5cda9) · [运行与证据](../labs/sqlite-category-path-audit/README.md#category-retirement)。漏传整个服饰类目后，剩下四条路径依然全部有效。原有固定目录联调不允许动态增删。为目录和商品共用一个 SQLite 文件的场景增加独立审批清单比对、退役登记及同一事务内的商品迁移。
- macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 上两次运行 `python3 -B labs/sqlite-category-path-audit/verify_release.py`。退役 12 后外套迁到 14，11 变父级后鞋迁到 15，腰带留在 20。双向争写均观察到锁忙，新增挂入须补批。子进程在提交前或提交后退出，重新打开分别见第 1、2 版，重送不再迁移。原 11 类目路径审计回归通过。未验物理断电、生产授权、MySQL 动态增删或外部索引切换。
- Skill 文件头、链接、63 个场景和 1465 条标注用例通过。按检索流程演练漏传、下线、拆分、审批后挂入和断线重送，另查同名祖先换挂、同款限购和 Nacos 启动。跨库原子切换列为缺口。未安装或调用客户端。
- 测试进程已退出，专用数据库及临时文件、反例脚本和八份变体已清理。Docker 仅查清单。推送核对和独立检出清理另记本机活动记录。

## 2026-12-22 12:00（北京时间）· 旧 SQLite 运单身份恢复

- 选题：已有 STRICT ANY 防止新运单丢前导零，补上已经被转换为整数时按独立原始行恢复文本号和包裹关联。核对 [SQLite 类型亲和性](https://sqlite.org/datatype3.html#type_affinity)及[严格表](https://sqlite.org/stricttables.html)。
- OpenAI 云端 Linux x86_64，Python 3.12.16、SQLite 3.55.0。运行 `python3 -B labs/sqlite-strict-any-shipment-identity/test_recover.py`（默认与 `PYTHONOPTIMIZE=1`）及旧 `verify.py`。旧两个整数 42，恢复 000042/42 和 3 个原行包裹，费用 2100 分。缺行、同号、金额对调、写锁及事务失败不改旧 1400；旧读快照保持旧版，重开读完整新版。
- 小批单账户，未接实际原件、已吞行历史恢复或在线迁移。Skill 结构和发现有/无与 63 场景、1466 条静态检索例通过，未调用模型或客户端。
- SQLite、WAL 和验证目录移除，JAR 无变化；Docker 不存在，无新镜像、未触碰共享缓存。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8f146874df148068dc772daeb40c491cd72f8037)。

## 2026-12-22 12:00（北京时间，Mac）· 发货日账下载成功却少票或运费串票

- [场景与取舍](scenarios/shipment-export-filter.md#daily-statement) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1b4b8e54b27a39455995451a30eae8dec9796d12) · [接入和实测](../labs/curl-shipment-report-safe-refresh/README.md#daily-statement)。原 curl 示例能拦截网络截断，但源站完整传来少票 CSV，或两票互换仍合计 210 分，都会替换旧表。为有独立封账清单的小型日账增加按仓、日和修订号逐票核对的入口。
- macOS 26.5 arm64、APFS、CPython 3.13.7、curl 8.7.1，执行 `python3 -B labs/curl-shipment-report-safe-refresh/verify_daily.py`。两次均拦下明细、批次和大小异常，按批准接受零票。真实回环 HTTP 和独立进程验证迟到第 2 版不能覆盖第 10 版，正式链接创建前后退出重试分别下载 1 次和 0 次。原传输与格式回归通过。未验证真实封账、授权、断电或跨机共享存储。
- Skill 文件头与链接通过，63 个场景、1472 条标注用例通过。演练少票、串票、空日、迟到和中断恢复，另查原件续传、MyBatis 绑定和对账缺报。未安装或调用客户端。
- 快进保留远端 SQLite 运单文字编号恢复及记录。回环服务和测试进程已退出，合成 CSV、临时链接、反例副本及临时目录已清理。Docker 仅查清单。远端核对和独立检出清理另记本机活动记录。

## 2026-12-22 12:30（北京时间，Mac）· 门店改约、取消或取货后，旧提醒还会出现吗

- [提货提醒选型](scenarios/pickup-reminder.md) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dd6f449b2586b7d193b2b9e70c689d6adf63f1ff) · [接入与实测](../labs/artemis-scheduled-shipment-delivery/README.md#pickup-inbox)。原实验验证即时与延时消息先后，未处理客户改期或消息漏发。补充单库扫描和延时消息加扫描两条路径，共用按预约版本写入、读取时核对当前状态的站内信逻辑。
- macOS 26.5 arm64、Maven 3.9.11、Apache Artemis 2.57.0、Jakarta Messaging 3.1.0 与 H2 2.5.252 文件库。运行 `mvn -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test`，使用隔离的本机依赖副本。JDK 17.0.16 两次、21.0.5 一次，每次含原回归的 5 项测试均通过。四条延时消息中三条失效。同一消息投递三次只入一条，消费与补扫竞争后重发也未重复。文件库重开补建提前和漏发两笔，跳过忙行，等锁过期不再写入。
- 单机内存 Broker 实际收发，数据库拒写和显式回滚 JMS 接收触发重投。未验证真实短信、断网丢回包、持久队列恢复、生产授权或长期定时器。Skill 文件头与链接、64 个场景和 1479 条标注用例通过，演练六个提货问题，另查月台改约和订单关单。未安装或调用客户端。
- 测试进程均已退出，临时文件库、编译输出、五份对照和隔离依赖副本已清理。未清理共享缓存，Docker 仅查清单。推送核对与独立检出清理另记本机活动记录。

## 2026-12-22 13:00（北京时间）· 经典和原生直方图混跑的发货达标率

- 选题：原经典阈值证据要求共同桶，既有 Go 原生实验只验两种导出。补混跑漏仓和双发不应重复累加，用独立普通计数器保留达标口径。参考 [原生直方图](https://prometheus.io/docs/specs/native_histograms/)及[官方测试示例](https://github.com/prometheus/prometheus/blob/main/docs/configuration/unit_testing_rules.md)。
- OpenAI 云端 Linux x86_64，promtool 3.16.0 实际求值，运行 `promtool test rules labs/prometheus-shipment-p95-bucket-merge/mixed-threshold.test.yml labs/prometheus-shipment-p95-bucket-merge/threshold.test.yml`。旧经典桶只给 99%，原生总率与经典总率相除 1.1；统一计数得到 100/110≈90.91%。名单内缺计数或重复序列时报未知，名单齐全且无流量时不出比例。
- 只有合成序列和真实 PromQL 引擎，不含 HTTP 采集协商、生产名单、远程写入或大规模性能。Skill 结构与发现、64 场景及 1480 条静态检索用例通过；未调用真实客户端或模型。
- 本轮下载和解出的 promtool、临时 TSDB 工件移除；未启动 Prometheus 服务器。无 JAR 差异，Docker 不存在，无共享缓存或镜像清理。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/06bca5dfff8b434945af24577722eb39fa613847)。

## 2026-12-22 13:00（北京时间，Mac）· 活动参与次数齐全，候选名单却少人或归错会员

- [场景与取舍](scenarios/draw-window-candidates.md#verified-window) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cdeef3427f2612ad8eeff107c9e21dc8e9b70180) · [接入和实测](../labs/mysql-draw-window-candidates/README.md#verified-window)。原入口把 1.6 和 2 都写成会员 2，9007199254740993 经浮点传递后也会落到相邻号，纠正重投报冲突仍可封版。现在写入时拒绝有损编号，有独立可信明细时可在轮次锁内逐笔核对全轮参与归属，再交付候选名单。
- macOS 26.5 arm64、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.4.13 InnoDB 回环 TLS。执行 `sh labs/mysql-draw-window-candidates/verify.sh --docker`，预取驱动和临时在线安装两次通过。核对相邻大编号、上限、重复写入、撤销递补、锁等待与回滚。人数和会员集合相同但归属互换、旧封版不符、孤立撤销均不给名单。四个故障对照均命中预期断言。未接真实活动源，未验证清单真实性、历史修复或发奖，未重跑 8.0.46 原生包。
- Skill 文件头、本地链接、64 个场景和 1487 条标注用例通过。按检索流程演练六个新问法，复查撤销递补、榜单截止和候选为空，未安装或调用客户端。
- 快进保留远端发货耗时门槛更新。10 个临时 MySQL 容器、驱动和对照目录已清理，复用本机镜像。推送核对和检出清理另记本机活动记录。

## 2026-12-22 13:30（北京时间，Mac）· 限时价已过期，为什么这次请求仍拿到旧价？

- [场景与取舍](scenarios/catalog-sku-price-publication.md#timed-price) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/822c9c81d3af033c693e1423e8378e67e8be28bc) · [接入与核对](../labs/caffeine-public-price-negative-cache/README.md#timed-price)。原例只验写入后再读。本次复现首次加载已过期的 1290 分，紧接着查询却未命中。改为加载和交付都检查有效期。
- macOS 26.5 arm64、Corretto 21.0.5。执行 `sh labs/caffeine-public-price-negative-cache/verify.sh`，Caffeine 3.3.1 与回环 HTTP 在线下载和离线两种方式均通过。晚到价不交付，下次回源收到零元。旧读者恢复后未误删新价 1749 分。验证缺价、普通 404、503 和可控时钟变化，六个故障对照均触发断言。未验真实网关、跨节点、浏览器撤价或下单锁价。3.2.3 单条报价回归下载两次超时，调整脚本后已通过。
- Skill 文件头、链接、64 个场景和 1493 条标注用例通过。演练五个限时价问题及同版补价、双网关、承运商询价，未安装或调用客户端。
- 已核对进程退出，清理 JAR 副本和测试临时目录。Docker 只查清单。推送和检出清理另记本机活动记录。

## 2026-12-22 14:00（北京时间）· Camel 去重登记后业务未入账的恢复

- 选题：已有 Camel JDBC 仓库正常重启与去重记录/业务分事务风险说明，缺实际进程退出证据。查 [Idempotent Consumer](https://camel.apache.org/components/4.22.x/eips/idempotentConsumer-eip.html) 和 [JDBC 仓库](https://camel.apache.org/components/4.22.x/sql-component.html#_using_the_jdbc_based_idempotent_repository)；验证同库唯一收件键和发货历史一起提交。
- 云端 Debian 13 x86_64、JDK 21.0.13.1、Camel 4.22.3、H2 2.5.252、JUnit Platform 1.12.2。Maven Wrapper 已下载，但 Maven Java 进程解析 Central 域名失败且未开始编译。改用官方 JAR 的固定版本和 SHA-256，`bash labs/camel-jdbc-event-dedup/verify-direct.sh` 完整下载及独立已下载复跑均 2/2 通过。中间一次子进程启动/退出等待超时未计作通过，扩大有限等待后冷、热两次成功。真实子 JVM 退出：单独 JDBC 去重键 1、业务历史 0，原路由重投仍跳过；同事务提交前退出 0/0，提交后退出重投 1/1，仍 12 件，同号 99 件冲突而不覆盖。
- 仅校验 Camel Direct、H2 同机文件、提交前后进程退出，未验 Broker ACK、真实支付、数据库掉电、MySQL 或外部副作用。Skill 结构与发现、64 场景及 1494 条静态检索用例通过，未调用模型或客户端。
- 本轮全部私有 Maven 下载/缓存、JAR、class、H2 文件、测试目录和 JVM 已清理，仓库 JAR 基线不变；Docker 不存在，无镜像/全局清理或共享依赖缓存变更。
- [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/96ebf9c268528e8f7fbcebac93eb5b6fb65842a9)。

## 2026-12-22 14:00（北京时间，Mac）· 周六补班未对账，周二零差异能否销账？

- [补班与原班次回执](scenarios/shipment-reconciliation-freshness.md#makeup-shift) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4c1b55c437dcf38ea7e0e312bec0e3d9acd59a8a) · [运行与证据](../labs/quartz-holiday-calendar/README.md#makeup-shift)。工作日 Cron 加排除日历无法增加周六，旧例只计算计划。补充逐日批准的有界日历，复用 MySQL 排班、回执和覆盖查询查缺，按原班次执行补做。
- macOS 26.5 arm64、JDK 17.0.16 与 21.0.5、Maven 3.9.11、Quartz 2.5.2、Connector/J 8.4.0、MySQL 8.4.13、Python 3.13.7 和 PyMySQL 1.1.2。用 `python3 -B labs/quartz-holiday-calendar/verify_mysql.py` 分别在 UTC 和洛杉矶 JVM 时区联调，均为 3 项通过、0 跳过。周六缺回执变为未扫 1 票，周二仍为 0。实测截止前一微秒、错误排班、旧版本、缺输入、冲突、回滚和并发重放。固定窗口计算计划，真实启动即时 Job，未验跨日等待、进程重启、生产仓历与监控。
- 单独运行 Maven 模块的两个计划测试通过，数据库测试按设计跳过。两份故障副本分别漏补班和接受未知日期，断言均能识别。Skill 文件头、链接、64 个场景与 1500 条标注用例通过。推送前保留并发的 Camel 更新，重验合并后的目录、链接和检索，联调代码与依赖文件未变。演练五个补班问题、逐班回执、到期关单和发货租约，未安装或调用客户端。
- 已核对三个隔离 MySQL 容器移除，清理驱动、构建输出、故障副本和独立依赖目录。复用原镜像，未动共享缓存。推送、CI 与检出清理另记本机活动记录。

## 2026-12-22 14:30（北京时间，Mac）· 新客首日人均，离线 3.62 分和 MySQL 3.63 分差在哪里？

- [场景选择](scenarios/signup-payment-ltv.md#same-snapshot) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d7758a26ed1ba552b69f592155d68976b3c17705) · [运行与证据](../labs/pandas-cohort-day-window/README.md#same-snapshot)。两份旧样本均为 7 人 9 分，付款人数却不同。本轮用同一快照复核注册、两路实收与封账，先比原始金额和分母，再用整数商余数明确展示取舍。
- macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6、PyMySQL 1.1.2、MySQL 8.4.13。执行 `python3 -B labs/pandas-cohort-day-window/verify_mysql.py`，两次新实例均通过。29/8 按取偶显示 3.62，按本例 SQL 显示 3.63。另一连接补封账时拦截两个版本混读，原快照保持 8 人，新快照 9 人。涵盖两路同号、缺报与完整零值。未验证逐笔归属、跨库和真实 BI，未重跑原生 8.0.46。
- 离线 9 项单测通过。五份故障副本分别错在舍入、时间偏移、累计溢出、只比人均、当天提前出数，均被检出。Skill 文件头、链接、64 个场景与 1506 条标注用例通过。演练五个实收问题，复查净额、首付和留存，未安装或调用客户端。
- 三个本轮 MySQL 容器和临时依赖均已清理，复用本机镜像。推送、CI 和独立检出清理另记本机活动记录。

## 2026-12-22 15:00（北京时间）· 旧导出改会话时区后报表少算

- 选题：现有 HikariCP 归还示例只验 H2 事务清理，新客实收例程侧重口径、快照和封账，缺少 MySQL 会话在 Java 连接池复用后误算窗口的证据。核对 HikariCP 7.1.0 官方初始化、归还源码及 MySQL 时区文档。
- 实测：云端 Linux x86_64、JDK 21.0.13.1、HikariCP 7.1.0、Connector/J 8.4.0、MySQL 8.0.46。运行 `sh labs/hikaricp-mysql-report-time-zone/verify.sh`；两笔 130 分在旧导出改 SQL 会话时区、插入回滚并归还后错成另两笔 100 分。应用在同一借用连接检查时区后拒出；独立 UTC 报表池在旧导出前后均为 130 分。只测固定北京时间归日窗口与合成支付数据，未实测 Spring、生产 BI、索引计划或双源封账。Skill 格式、发现与 64 场景/1507 用例目录检查通过，未调用模型。
- 清理：已停并删除本轮两套先后启动的临时 MySQL 和数据目录；本轮下载的 MySQL 资产、驱动及 JAR 已删除，无存量 JAR 变化。Docker 不可用，未下载镜像、未清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4c672797530e632f3e8cddc12bacc2897bcd36c3)。

## 2026-12-22 15:00（北京时间，Mac）· 商品改价后的搜索续页

- [商品搜索与方案取舍](scenarios/product-title-search.md#lucene-pages)补齐了原计数和小批导出示例未覆盖的按价翻页。即使始终命中四件，跨页仍会漏货。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f5ca4ace29a386bba725513dc2607a52c9360815) · [运行命令与核对结果](../labs/lucene-match-count-threshold/README.md#lucene-pages)。从 `97cb2d8` 同步，保留并发更新至 `eaaca04`，合并索引和案例后复跑。
- macOS 26.5 arm64、Corretto 21.0.5、Lucene 10.6.0。混用新读者后重复 A、漏 C，固定读者从 A/B 续到 C/D，重新搜索为 C/B/D/A。另验 2205 件同价商品连续 45 页、满末页、两个线程重试、类目隔离、到期及遗弃会话释放。原计数下限 1001、确数 2205 回归通过。合成数据、单进程内存索引，未验远程会话、跨机恢复或结算。
- 在线下载和本地 JAR 均通过，错误依赖和八个故意引入错误的副本均被拦截。Skill 入口 YAML、相关链接及新增锚点检查通过，目录检查覆盖 64 个场景、1513 条标注。按流程演练五个商品搜索问题，另查 SQLite 导出、盲盒价格和发货批查。跨节点续读列为缺口，未安装或调用客户端。
- 进程已退出，清理本轮 JAR 副本、临时目录和错误样本。未创建 Docker 资源。两个独立检出待核对远端收录后清理。

## 2026-12-22 15:30（北京时间，Mac）· 面单下载与换版入队

- 从 `b30ef86` 同步。既有小面单实验能判断响应是否完整，无法处理文件迟到和两个工位重复提交。[面单下载场景](scenarios/shipment-label-download.md)区分只收齐响应、按当前签发入队和创建结果未知。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3856fec58dd9cad44d1a77a04f8aa284bee68c99) · [命令、业务输出和边界](../labs/jdk-http-label-body-budget/README.md#queue)。
- macOS 26.5 arm64、Corretto 21.0.5、H2 2.4.240 文件库。回环 HTTP/1.1 分块短包、等长错票、带编码头、503、4097 字节及首字节后停顿均未入队。同号换版后 v1 迟到被拒，两次 v2 下载只留一行。v3 更新失败时 v2 仍有效，成功后 v2 作废，新 JVM 不请求 HTTP 也能读回唯一的 v3 和全部 4096 字节。合成清单与正文，未测真实承运商、设备领取或出纸。
- 原 JDK 例程回归通过，新增脚本在线和本地 JAR 均通过。9 个有意破坏的副本及错误 JAR 均触发预期失败。Skill 入口 YAML、链接、锚点和 65 场景、1520 条标注通过。按流程演练六个面单问题，另抽查开单超时、同号签收、导出旧号。真机断电后只出纸一次仍为缺口，未安装或调用客户端。
- 本轮进程和回环服务已退出。临时数据库、类文件、JAR 副本及错误样本已清理，未创建 Docker 资源。独立检出待推送核实后清理。

## 2026-12-22 16:00（北京时间）· 分段核对跨片库存固定批次

- 选题：待办已覆盖查询超限和独立清单，但缺少分段期间写入推进批次的实证。查阅 ClickHouse Distributed、MergeTree 官方文档及 22.8.5.29 发行信息，沿用先跨片选最高业务版本的 SQL。
- 实测：云端 Linux x86_64、Python 3.12.16、ClickHouse 22.8.5.29 两个回环分片。用 SHA-512 校验的本轮官方包运行 `sh labs/clickhouse-distributed-product-final/verify-watermark.sh` 和原 `verify.sh` 回归。现查分段 7+9=16；固定批次 10 仍为 7+5=12；批次 11 不完整拒出，补齐并重投后为 2+9=11。再写同版冲突拒出，先前结果保留。未验证 DTS、跨片原子快照、复制、真实封账或多发布者；发布保留只在进程内测试。Skill 格式、发现、65 场景和 1521 条目录校验通过，未调用模型。
- 清理：本轮两次运行各两个 ClickHouse 进程均退出，独立实例目录、官方包和解包文件已删除；未生成 JAR，Docker 不可用、无镜像下载，未清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a15baa249ebbe1e977c79181efeab89a5bdc1a0a)。

## 2026-12-22 16:00（北京时间，Mac）· 两个工位领取面单时客服又换版

- 前一轮只约束一份待打印任务。两个工位仍可能各读一份，旧版文件也无法靠改状态收回。[领取与换版取舍](scenarios/shipment-label-download.md#claim) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/324625348a78fd6ff7e5bff8a7be358ae7bf40ca) · [命令、输出与边界](../labs/jdk-http-label-body-budget/README.md#claim)。从 `bb44c61` 同步，快进至 `16a435c`，保留并发提交的 ClickHouse 实验和记录后复跑。
- 用 macOS 26.5 arm64、Corretto 21.0.5、H2 2.4.240 和回环 HTTP/1.1。独立会话确认工位争抢及领取与换版双向等锁。先换版则旧领取无正文，先领取则挡住换版，重复申请、重新下载均未再交付。另验错账号和等长错票。测试 JVM 提交前强停后可首领 4096 字节，提交后强停则保留原工位，重试不再返回正文。可能一次也未出纸，未测设备、补打审批、跨机或断电。
- 原下载期限与默认入队回归通过。`--claim` 四次通过，含联网和指定 JAR。七种错误变体均被识别。Skill 入口 YAML、链接与锚点、65 个场景和 1528 条标注通过。演练六个领取问题，另查重复入队、普通发货租约及开单超时。真机查作业后补打列为缺口，未安装或调用客户端。
- 测试进程和回环源站已退出，已清理临时 H2 库及副本、类文件、JAR 副本和错误样本。未创建 Docker 资源。推送核实后再清理独立检出。

## 2026-12-22 16:30（北京时间，Mac）· 第 2 行和第 10 行，券的尾差给谁？

- [场景与取舍](scenarios/coupon-scoped-threshold.md#numeric-line-ties) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3e9bf4439079d359966e935030fad8361340125c) · [接入与实测输出](../labs/go-decimal-invoice-discount/README.md#numeric-line-ties)。原 Go 单层示例按文本行号分尾差，直接用于 MySQL 数字行号会把 1 分券给错行。新增两层预览保留原单层语义，先分限品券，再按券后余额分满减。
- macOS 26.5 arm64、Go 1.24.2、decimal v1.6.0、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB/TLS。两次运行 [--go 比对](../labs/mysql-order-discount-allocation/verify_go.py)，每次 37 组均核对券、满减、应付、输入反序和定稿重放，5 组被双方拒绝且无定稿行。仅交换两行券和满减的副本即使应付仍为 50/50/97，也在第 101 单被拦下。Go 测试、vet、默认定稿与 pandas 对账回归通过。未接生产报价、实收或退款。
- Skill 文件格式、本地链接和 65 个场景、1533 条标注用例检查通过。按流程演练尾差归属、分层核对、数字排序、大行号，另查实际入账和按件退款。自动更正历史账目并跨渠道追补仍缺证据。未安装或调用客户端。
- 临时 MySQL 已退出，已清理数据、归档、解包、私有依赖缓存、二进制及错误副本。未创建 Docker 资源。独立检出留待推送核实后清理。

## 2026-12-22 17:00（北京时间）· 抽赏实收缺会员与首日金额

- 选题：原首付教程覆盖日期与人数补录，尚未验证按渠道过滤时缺归属的实收，以及首单与首日金额不同。查 MySQL 官方 JOIN、CTE 文档和 8.0.46 发行源码入口。
- 实测：云端 Debian 13 Linux x86_64、MySQL 8.0.46、PyMySQL 1.1.2；`sh labs/mysql-first-payment-attribution/verify.sh` 冷启动通过。预筛维表把已知排除与缺会员混为无匹配；保留五笔 ¥26 = APP ¥15 + 待归因 ¥7 + 排除 ¥4。核准待归因是 APP 老买家后 APP ¥22，首日已确认始终 ¥10（不是首笔 ¥7）。核验无渠道、边界、失败交易及事务回滚。一次初测回滚反例因夹具默认自动提交，显式开始事务后冷测通过。维表与付款为合成数据，未测试生产 BI、真实获客归属及历史数据重建；Skill 格式、发现、65 场景/1534 目录用例通过，无模型调用。
- 清理：已停止初测与冷测临时 MySQL、移除各自数据和私有下载资产。无新增 JAR，Docker 不可用、无镜像下载；未清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/119f14791efd8caef0d27d2e45f28e1c23b799d4)。

## 2026-12-22 17:30（北京时间，Mac）· 送积分逐单匹配，发布确认却来自上批

- [场景与取舍](scenarios/paid-order-reward.md#reward-batch) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/22bb2c02e8b94cad2863d3e05791b6829b8ca4d2) · [命令与输出](../labs/nats-jetstream-sqlite/README.md#reward-batch)。按清单核对正文时，错误复用上一批的发布号也能得到 `EXACT/MATCHED`。这次为单批独占区间补充逐条批号检查和 V2 归档。V1 继续只核对原有证据，不能倒推消息批号。
- [联调断言](../labs/nats-jetstream-sqlite/batch_test.go)在 macOS 26.5 arm64、Go 1.24.2、NATS Server 2.12.2、nats.go 1.47.0、go-sqlite3 1.14.33 和 SQLite 3.51.1 上实测。重复确认指向旧序号 1。混合区间核账和封存均拒绝，独立纠正发布重放后仍为 1 笔 100 分。8 组异常头无部分报告。删除临时流、只读重开独立回执后，仍可区分本批未见和已发未入账。
- 三组新测试各跑三次。该 Go 模块 23 项测试、竞态检测、vet 和原主程序通过。竞态检测链接时有 Apple ld `LC_DYSYMTAB` 警告。7 个故障副本均触发业务断言。未验证真实支付授权、发布者身份、合法多批交错拆分或跨机恢复。
- Skill 文件格式、链接、65 个场景和 1540 条目录用例通过。按流程核对五个批次问题，回查手工补发、循环领奖和旧版归档。未安装或调用客户端。测试进程已退出，临时流、文件库、归档、故障副本及私有构建缓存已清理。未创建 Docker 资源。独立检出留待远端核实后清理。

## 2026-12-22 18:00（北京时间）· 订单即时加列与普通查询等待

- 选题：Flyway + H2 已验启动和校验，但缺少 MySQL INSTANT 加列仍排队、超时后旧查询恢复的证据。对照 MySQL 元数据锁、在线 DDL、等待参数和 8.0.46 源码入口。
- 实测：云端 Linux x86_64、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2，`sh labs/mysql-instant-ddl-metadata-lock/verify.sh` 预下载和冷启动均通过。先观察迁移等表元数据锁，再观察后到普通读排队；迁移返回 1205 后列未创建，旧事务未结束时读取已恢复到 101/1990 分。释放后重试成功，旧式显式列写 102/590 分，新旧订单状态均 PENDING，另一会话读到订单金额合计 2580 分。未验证 Flyway、复制、目标库锁预算或线上发布。Skill 格式、发现及 66 场景/1541 用例校验通过，无模型调用。
- 清理：两个顺序运行的临时 MySQL 及数据均移除，删除私有下载。无新增 JAR；Docker 不可用、未下载镜像，不清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3a1d69a514e5206251d63a0ba6f9669710564cc6)。

## 2026-12-22 18:00（北京时间，Mac）· 同日账号换绑后的 D30 留存

- [场景与取舍](scenarios/signup-cohort-retention.md#visit-time-owner) · [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5ad50705e84986e4def6b79beac51c1fed8cf254) · [接入和证据](../labs/duckdb-cohort-retention/README.md#visit-time-owner)。旧映射要求整版归属不变。新增按访问时刻匹配会员的路径，核对每行有且只有一个归属，再按会员跨端去重。
- macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4、真实 Parquet 和本地文件库。[四次访问](../labs/duckdb-cohort-retention/verify_transfers.py)的独立访客数都是 2。错用日末绑定只命中 1/2，按访问时刻命中 2/2。换绑时刻更正 1 微秒后新报 1/2，旧报仍 2/2。空档和双命中整件回滚。写入进程在提交前退出无残留，提交后退出重传仍为 4 条。
- 全量脚本两次通过，回归 D1、D3、D7、D14、D30。复核旧版统一会员号和固定映射库重开、文档片段和查询。仅用合成身份，未接真实身份服务、BI 或跨机写入。保留了并行更新的订单表迁移场景。
- Skill 格式、链接、66 个场景和 1547 条目录用例通过。按流程演练 5 个换绑问题，另查固定映射、会员合并后首付和首页 UV。缺历史归属与访问时间时不推断。未安装或调用客户端。测试进程已退出，已清理临时库、Parquet、依赖和对照副本。未创建 Docker 资源，独立检出待远端核实后清理。

## 2026-12-22 18:30（北京时间，Mac）· 提货提醒积压跨过改约和截止点

- [门店自提提醒](scenarios/pickup-reminder.md#pickup-restart)此前用内存队列和显式回滚验证重投，无法判断进程退出后能否找回原消息。新增[持久队列恢复与补扫](../labs/artemis-scheduled-shipment-delivery/README.md#pickup-restart)和[中断测试](../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupRestartTest.java)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2971f41328ee54da67013c68abc5308e9bee320f)。
- macOS 26.5 arm64、Maven 3.9.11、Apache Artemis 2.57.0、Jakarta Messaging API 3.1.0、H2 2.5.252。子 JVM 在 501 已写信、接收未确认、另四条仍待调度时异常退出。停机补扫 502。重开同一节点收齐五个原消息号，501 和 502 未重写，503 旧版与 504 过期未写，505 靠队列建信。补扫 503 新版后本人可见四条，另一会员零条，再开队列为空。
- 独立模块 `clean test` 用已有依赖副本离线执行，JDK 17.0.16 两次、21.0.5 一次均 6 项通过，单跑中断测试也通过。六份对照分别改动持久化、接收确认、版本、截止、重复结果或会员范围，均触发预期断言。中断前文件库已正常关闭。未验断电、集群切换、大量积压或短信回执。
- Skill 格式、链接、66 个场景和 1553 条标注用例通过。按流程复核五个恢复问题及改回原时段、月台改约和未付关单。单机证据不支持丢盘后切主或短信送达。未安装或调用客户端。测试进程均已退出，已清理临时库、日志目录、编译输出、对照副本和隔离依赖。未创建 Docker 资源，独立检出待远端核实后清理。

## 2026-12-22 19:00（北京时间）· 报价刷新拒绝落后版本

- 选题：已有 Caffeine 硬过期、失败与缓存读取例程，缺少回源成功却拿到低版本或同版错价的实证。对照 Caffeine 官方刷新说明、3.3.1 LoadingCache 与发行版。
- 实测：云端 Debian 13 x86_64、JDK 21.0.13.1 和 Caffeine 3.3.1。预下载直跑及 `sh labs/caffeine-quote-refresh-version/verify.sh` 摘要校验冷跑通过。无门禁 v2 ¥219 降为 v1 ¥149；有门禁拒 v1 及同版 ¥199，在原第 10 秒到期。权威冷读 ¥239，来源追到新版后刷新 ¥249。只测单 JVM、真实缓存、可控时钟和合成来源，未测 HTTP、数据库复制、真实竞态、绝对业务截止或锁价。Skill 格式、发现、66 场景和 1554 用例校验通过，无模型调用。
- 清理：测试脚本删除下载的临时 JAR，另清理预下载 JAR 及验证输出；无存量 JAR 变化。Docker 不可用、无镜像下载，未清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ea5d02bbcf9e584cf05c02918301753c09eef8d0)。

## 2026-12-22 19:30（北京时间，Mac）· 同仓发货进程从名单和采集同时消失

- [发货成功率](scenarios/shipment-success-ratio.md#duty)已有路由范围核对，仍可能漏掉同一集群的一台进程。新增[独立派工记录与整仓合计](../labs/prometheus-shipment-ratio-coverage/README.md#duty)，按集群、仓和进程双向核对，复用按尝试量加权的结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a3523b21cd64b86b7da01d2d8ec204ccf7346053)。
- 2026-12-22 macOS 26.5 arm64、Prometheus 与 promtool 3.16.0、Python 3.13.7。[回环实抓](../labs/prometheus-shipment-ratio-coverage/verify_duty.py)时东仓漏登 b，旧合计 100%，在岗核对后留空。补齐目标与名单后一度显示约 99.61%，严格查询仍留空。最后一次差异离开两分钟窗口后恢复约 99.01%，西仓保持 80%。共享在岗源失联后各仓停显，恢复后两仓分别为 99% 与 80%。只用合成端点，未接实际派工与承运商，无法从全部来源共同缺失的数据还原运单。
- [固定序列](../labs/prometheus-shipment-ratio-coverage/duty.test.yml)另验等数错人、两次求值之间短时出现的成员、无效字段、无请求与全部失败。本目录 6 组、订单 7 组及旧跨集群实抓回归通过，最终 11 份错误规则对照均被识别。
- Skill 格式、链接、66 个场景与 1560 条标注用例通过。按流程演练 5 个在岗问题，回查跨集群合计、发货耗时及订单告警，区分共同遗漏的证据缺口。未安装或调用客户端。已退出测试进程并清理临时数据库、配置、对照和发行包。未创建 Docker 资源，独立检出在远端核实后清理。

## 2026-12-22 20:00（北京时间）· Valkey 追踪断线后的旧售价

- 选题：已有 Valkey + Lettuce 例只证明已连接时正常失效，缺少失效通道断开期间改价与重连。查阅官方客户端缓存、CLIENT TRACKING 和 8.1.12 发布说明。
- 实测：云端 Linux x86_64、Python 3.12.16、Valkey 8.1.12，官方源包摘要校验，`sh labs/valkey-tracking-reconnect-price/verify.sh` 冷编译和二进制入口均通过。真实 RESP3 推送后主动断开追踪连接并观测 EOF；坏对照保留 ¥199/¥55，清空后直读 ¥219；重连重新追踪再预热得到 ¥219/¥59，之后新推送只将首件更新为 ¥239。初次夹具漏处理 INFO 的 RESP3 verbatim 类型，补齐后通过。未验证 Lettuce、网络黑洞、主从、并发失效或多 JVM。Skill 格式、发现、66 场景/1561 目录检查通过，无模型调用。
- 清理：验证服务均退出，删除本轮两个私有编译目录、归档和日志。无 JAR 变化，Docker 不可用、无镜像下载，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/950d6d5560fe9ccdceaafa49e505be9eafc8ca93)。

## 2026-12-22 20:30（北京时间，Mac）· 组合支付的收款金额和商品行合计都对，仍有四处错配

- [订单行历史核价](scenarios/order-price-reconciliation.md#payment-lines)原先只能看到每行总入账。补齐待办中的多笔收款核对，用独立计划和实际分录查每笔款在每行的分配差。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e876d8eca0001e85fb2267956ca5361651e1caa1)。
- 2026-12-22，macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。[离线示例](../labs/pandas-effective-price-at-order/verify_payment_lines.py)中，两笔收款 100、97 分，三行实收 50、50、97 分，都与预期相符。卡前两行分别少一分、多一分，钱包相反。[核对方法](../labs/pandas-effective-price-at-order/README.md#payment-lines)区分同额分录和重投、明确零分和缺记录。普通模式与 `-O`、原有五个核价脚本通过，八个错误对照均被识别。
- 两次运行 `sh labs/mysql-order-discount-allocation/verify.sh --audit`，MySQL 8.0.46 与 PyMySQL 1.1.2 通过回环 TLS 完成[双连接验证](../labs/mysql-order-discount-allocation/README.md#payment-snapshot)。回滚后 B2 无残留，重新提交时原读者仍见 B1，新读 B2 差异归零。混批被拒，指定 B1 可复核。合成订单、报价、收款和分录，未接支付渠道，未验证跨库一致性或退款。
- Skill 格式和链接检查通过，66 个场景、1567 条标注用例。按流程演练五个归行问题，抽查原价目表、支付回调和部分退款，确认仅凭合计无法还原原始分配。未安装或调用客户端。
- 临时 MySQL 实例已退出。已清理私有数据、发行包、隔离依赖和错误对照。Docker 只查清单。独立检出待推送核实后清理。

## 2026-12-22 21:00（北京时间）· 中文仓库排序切换与旧游标

- 选题：原 ICU4J 仓库示例只验固定拼音和同名边界，补验切到笔画后拿旧边界续页。查阅 ICU Collation、排序键架构与 79.1 发行资料。
- 实测：OpenAI 云端 Debian 13 x86_64、JDK 21.0.13.1、ICU4J 79.1。预下载和 `sh labs/icu4j-warehouse-cursor-revision/verify.sh` 冷跑通过。拼音页 1 是 AQ、BJ1，拿旧锚点套笔画后全链漏 GZ、SH 并重复 AQ；规则或目录不符拒旧游标，按笔画重开六仓各一次。同名由 ID 排。真实 ICU4J、合成单目录；未实测 ICU 实际升级、数据库索引、生产 API 或旧版留存。Skill 格式、发现及 67 场景/1568 目录通过，无模型调用。
- 清理：脚本临时和预下载的两个 ICU4J JAR 均删除，存量 JAR 未变。Docker 不可用、未下载镜像，不清理共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ef3370999b94799c6a90490a4dd53dccb30559c)。

## 2026-12-22 21:00（北京时间，Mac）· 月台空出两小时，怎样让候补车先补位？

- [卸货月台预约](scenarios/dock-slot-booking.md#waitlist)已有撞期拒绝方案，仍缺主动候补。补充[单车位候补和取消事务](../labs/postgres-dock-slot-exclusion/README.md#waitlist)。司机同意自动转正时，取消和补位一起提交。只跳过整段仍放不下的申请，长单可能长期等待。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e3decc1995975982589c55e7e95b575c0c7f23d3)。
- 2026-12-22，macOS 26.5 arm64、Python 3.13.7、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。运行 `sh labs/postgres-dock-slot-exclusion/verify.sh` 与 `--local-time`。[多连接验证](../labs/postgres-dock-slot-exclusion/verify_waitlist.py)观察到新车等锁。回滚后原车 A 保位，提交后队首仍撞期，B、D 先于新车获位。B 的原候补回执为 v1，转正为 v2，取消后为 v3。
- 另验 24 种登记顺序、跨起点等锁、退出与转正竞争、锁超时、回执拒写和重放。五份错误对照均被识别。最终有效预约重叠和未完成回执均为零。只用合成预约，未接短信、门禁、实际派车或多车位候补。
- 快进保留并发提交的仓库中文名翻页场景，重新检查 Skill 格式、链接、67 个场景和 1574 条标注用例。演练五个候补问题，回查普通改约、自提提醒和领券，核实通知与门禁证据缺口。未安装或调用客户端。
- 测试进程已退出，已清理临时实例、下载的 JAR、驱动和错误对照。Docker 只查询清单。独立检出与整合前副本待远端核实后清理。

## 2026-12-22 21:30（北京时间，Mac）· 调整门店上限后断线，如何确认当时保存成功？

- [门店接单上限](scenarios/store-order-limit-reload.md#write-receipt)的旧页面校验能阻止过期修改，但当前值无法回答某次保存是否提交。接续待办，将原请求回执、管理版本和上限放入同一次 ZooKeeper 写入。见[接入与重试边界](../labs/zookeeper-order-limit-watch/README.md#write-receipt)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d7061b2170dd7b6a4e34eb1410d18f2842a8900a)。
- 2026-12-22，macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7。运行 `sh labs/zookeeper-order-limit-watch/verify.sh --write-receipt`。[单节点断连实测](../labs/zookeeper-order-limit-watch/WriteReceipt.java)中，测试服务端应用事务后、回复前断开写连接。独立会话核对回执与两节点事务一致。甲重建为 1 的写入可查，重放后乙的 8 保持不变。另一次改为 0 后丢响应，第二个 JVM 复用原数据目录仍确认两条历史操作，当前为 0/r6/v5。
- 另验同号并发、五种改参冲突、两份版本校验失败整笔回滚、同值无回执及回执改写。默认 Watch、删建、旧页面、会话断连恢复回归通过。首个拆写对照被 ACL 列表类型拦截，纠正夹具后测得事务号不同，最终七个错误对照均被识别。合成配置和有序重启，未验集群切主、断电、回执归档、实际权限或订单写入。
- Skill 格式、链接、67 个场景与 1580 条标注用例检查通过。演练五个写回执问题，抽查接单端重连、每日限购、Nacos 启动门禁，并核对缺失历史凭据时的回答。未安装或调用客户端。
- 临时服务和客户端已退出，已清理数据、发行包、JAR、编译输出与错误对照。未创建 Docker 资源。独立检出待远端核实后清理。

## 2026-12-22 22:00（北京时间）· 新旧 Parquet 支付时间归日

- 选题：已有 Parquet 按列名合并未验同名时间语义不同。对照 Arrow timestamp、Parquet LogicalTypes 和 DuckDB 时间类型/时区函数。
- 实测：云端 Linux x86_64、Python 3.12.16、PyArrow 26.0.1 + DuckDB 1.5.0，`sh labs/arrow-duckdb-payment-day/verify.sh` 冷启动通过。UTC 会话直接合并后日报错成 300/700/1200 分；显式解释旧版北京时间再合并后为 500/1700 分，全期均 2200 分。改 DuckDB 会话到洛杉矶结果不变，错契约和未知标签拒绝。未接真实来源、夏令时旧数据、对象存储或文件替换。Skill 格式、发现、67 场景和 1581 用例通过，无模型调用。
- 清理：两次独立测试进程退出，删除本轮 Parquet、私有 wheel 安装目录及临时资产；无 JAR 变化。Docker 不可用、无镜像下载，未动共享缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ab55a416b82822be6591fd7c9e5944a634efebd)。

## 2026-12-22 23:00（北京时间）· MySQL：埋点动作号不是访问发生号

- 选题：现有点击排行区分动作，写入示例假定已有可信唯一事件号；补上旧列名易混淆、两端发生号重用和同刻两次访问的接入例程。
- 环境：托管 Debian 13.7 x86_64、CPython 3.12.16、真实 MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2；官方 [计数示例](https://dev.mysql.com/doc/refman/8.0/en/counting-rows.html)、[CTE 文档](https://dev.mysql.com/doc/refman/8.0/en/with.html)。
- 验证：`sh labs/mysql-visit-pv-uv/verify-occurrence.sh` 与原 `verify.sh` 均用本轮隔离下载件运行。订单原始行 4，单动作键 1、全局发生号 2、时间戳 1；按来源和发生号为 PV 3（游客 2、登录 PV/UV 各 1），背包 1 次。同键跨动作、换会员、缺发生号均阻止新版发布；回滚恢复原结果。原首页区间回归 8 次、登录人数 3。Skill 格式、发现和目录检查通过，67 个场景、1582 个用例。未连接实际客户端、采集服务或 Quick BI，不核定生产列含义、跨端会员映射或数据完整性。
- 清理：两个隔离 MySQL 实例均退出，私有数据库、下载包、解包目录和临时依赖均删除；JAR 基线无变化，Docker 未安装、无镜像下载，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ce37de61932be59cfb69d322f001e7475f0813be)。

## 2026-12-23 00:00（北京时间）· Alertmanager：接收端重启后不继承旧探测

- 选题：上轮监控心跳宽限已覆盖旧 resolved，但未覆盖接收端重新加载工单时，短龄旧 200 仍试图关闭同一张单，或旧 firing 重新开单。
- 环境：托管 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0、Prometheus 3.16.0、Alertmanager 0.35.0；发布包按官方校验值核对。参考 [Alertmanager Webhook](https://prometheus.io/docs/alerting/latest/configuration/#webhook_config) 与 [SQLite 建表](https://sqlite.org/lang_createtable.html)。
- 验证：`python3 -B labs/alertmanager-webhook/verify_watchdog.py --receiver-restart` 及 `--closure`。真实 Prometheus 抓取、Alertmanager Webhook 与 SQLite 读写；在同一监听服务替换工单处理器模拟接收端重启，重开后旧 resolved 及年龄未满 4 秒的旧 200 不关单，目标实际失败时工单仍开；新 200 只关一次，回执已入库的旧 firing 不再开单，真实复发新开工单。未验接收进程硬停、持久卷、多进程、实际业务接口和外部平台。Skill 格式、发现与目录检查通过，67 个场景、1583 个用例。
- 清理：两个演练的进程退出，TSDB、通知状态、SQLite、下载包和解包目录全部删除；JAR 基线无变化，未装 Docker、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/029fffaaf273a436c5aac5619bf9e2100c10882a)。

## 2026-12-23 00:00（北京时间，Mac）· 商品换了供稿方，旧任务还能改回搜索标题吗？

- [多源商品搜索](scenarios/product-title-search.md#supplier-guards)原来能处理供应商版本和审批，但旧连接改动商品表后主表、索引可能一起错。接续待办，新增[可信快照核对、离线升级和四个持久触发器](../labs/sqlite-fts5-product-index/README.md#supplier-guards)。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/50521e2de1239b826d7d4040303c826b85514843)。
- 2026-12-23，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 FTS5。运行 [python3 -B labs/sqlite-fts5-product-index/verify_supplier_guards.py](../labs/sqlite-fts5-product-index/verify_supplier_guards.py)。旧库能复现外部内容检查通过却搜错商品。新库和升级库在递归开、关时各拦下 10 种旧写，保留乙的 adapter=[101] 和 charger=[102]。当前供稿仍可删除和恢复。升级前已打开的连接也受约束，提交繁忙回滚后从零条保护重试为四条，重复升级不推进代次。
- 首轮错误复用已刻意破坏规则的测试库，将破坏对照独立后最终脚本重复通过。基础检索、批量修复、单源版本和升级、多源切换回归通过，另有六种故意削弱校验的副本均触发断言。仅同机合成数据和回滚日志模式，跳过 WAL 分支，未验在线迁移、外部鉴权、掉电或跨机。
- Skill 格式、链接、67 个场景和 1589 条标注用例通过。演练五种旧写与升级问题，抽查正常供稿切换、每日限购和 Nacos 启动门禁，排除依靠触发器鉴别文件写入者身份的误选。未安装或调用客户端。
- 已清理临时库、对照副本、测试目录和第一次中断的空检出。未创建 Docker 资源。独立检出待核实远端后清理。

## 2026-12-23 00:30（北京时间，Mac）· 门店自提提醒积压，有限的补信机会先给谁？

- 接续[自提补扫待办](scenarios/pickup-reminder.md#pickup-backlog)。原查询按提醒起点排序，长窗口预约可能挤掉快截止的客户。新增[临期优先补扫](../labs/artemis-scheduled-shipment-delivery/README.md#pickup-backlog)，先取有限候选再按主键逐笔锁定，分别限制尝试次数与成功写入数。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f4b69c608befe9e64ef9ba83af4c3b0d88888547)。
- 2026-12-23，macOS 26.5 arm64、Maven 3.9.11、H2 2.5.252、Artemis 2.57.0、Jakarta Messaging 3.1.0。运行 `./mvnw -B -ntp -f labs/artemis-scheduled-shipment-delivery/pom.xml clean test`，本机使用隔离依赖副本离线运行，JDK 17.0.16 和 21.0.5 各通过 11 项。[五项新增断言](../labs/artemis-scheduled-shipment-delivery/src/test/java/io/github/middlewarelab/artemis/PickupBacklogTest.java)中，258 笔有效预约、两次写入，临期客户截止前看到信的从 0 人变成 2 人，过期后隐藏。另测 256 笔，旧排序加锁只返回一行时，第二连接可锁 0 行，按主键加锁时可锁 255 行。
- 验证了整页繁忙、改约和取消、两个执行者同选 801 只写一封。H2 在 702 写入失败，701 保持已提交。Artemis 晚消费 701 判重，解除故障后重扫只新增 702 和 703。原延时、重投及持久队列重启回归通过。六种错误对照触发预期断言。仅本机合成数据，未测长期调度公平性、生产吞吐或外部短信。
- Skill 格式、链接、67 个场景和 1595 条标注用例通过。演练五个积压问题，抽查队列重启、月台改约和未付关单，明确无法保证持续积压下的短信时效。未安装或调用客户端。
- 测试进程已退出，临时库、队列日志、编译输出、错误对照和隔离依赖副本已清理。未创建 Docker 资源。独立检出待远端核实后清理。

## 2026-12-23 01:00（北京时间）· Commons CSV：运费文件坏字节不静默替换

- 选题：既有发货 CSV 实验覆盖 BOM、乱序表头、跨行备注和分币，未限制 Java 解码器的默认替换行为。补一份能解析金额但文本损坏的迟发失败用例。
- 环境与命令：托管 Debian 13 x86_64、OpenJDK 21.0.13.1，Commons CSV 1.14.1、Commons IO 2.22.0、Commons Codec 1.19.0。从 Maven Central 下载到本轮目录。用 `java -jar ecj-3.39.0.jar -source 17 -target 17 -proc:none -encoding UTF-8 -cp <本轮JAR> -d <输出目录> <主类和测试源码>` 编译、复制测试资源，再用 `org.junit.platform.console.ConsoleLauncher execute --select-class io.github.middlewarelab.shipmentcsv.ShipmentImportTest`（JUnit Platform 1.12.2、同一 classpath）分别跑旧实现和修正实现。此轮未启动 Maven。参考 [Apache Commons CSV](https://commons.apache.org/proper/commons-csv/apidocs/index.html)、[Java 官方 CharsetDecoder](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/charset/CharsetDecoder.html)。
- 结果：旧实现 4/5 通过，未识别后段坏字节；严格解码后 5/5 通过，拒绝整批，保留合法编码的替代字符，正常两单仍合计 0.30。未连接实际账单和数据库。Skill 格式、发现和目录验证通过（67 个场景、1596 个用例）。
- 清理：删除本轮 5 个依赖 JAR、编译结果及测试文件；未新增仓库 JAR，未安装 Docker、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7a8ea2c9f0116b9c2d78955c75ef85a0be1fa712)。

## 2026-12-23 01:30（北京时间，Mac）· 两笔结算共用 HTTP/2，代理怎样只停旧询价？

- 原有直连 HTTP/2 和 NGINX HTTP/1.1 分别验证了取消，缺少共享连接经代理后的证据。补齐[结算运费三跳方案](scenarios/carrier-quote-deadline.md#http2-proxy)，在 [Go 反向代理](../labs/go-errgroup-warehouse-cancel/quote_proxy.go)按请求派生期限，区分转发错误和上游响应。见[接入及完整日志](../labs/go-errgroup-warehouse-cancel/README.md#http2-proxy)与[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1a017efa9f38c6d006a3bce2e049130651403d4d)。
- 2026-12-23，macOS 26.5 arm64、Go 1.26.11、x/sync v0.25.0。运行 `go -C labs/go-errgroup-warehouse-cancel test -race -count=6 -timeout=50s -run '^TestHTTP2QuoteProxy' .`。[七组断言](../labs/go-errgroup-warehouse-cancel/http2_proxy_test.go)各重复六次通过。买家取消、三种 504 和两种 502 下，代理、结算、仓库三端各接收 3、3、6 次请求且各一条 TLS h2 连接，另一笔 10100 分、重查 5300 分。另验 200 后正文复制超时，已收到完整 JSON 字节仍因读失败拒收，重查成功。
- 带 nginx 标签的 vet 和全模块竞态回归通过，含直连和 Node.js 22.16.0、NGINX 1.28.0 的 HTTP/1.1 对照。六种错误副本均触发预期断言。只用了单机回环和合成运费，未测 NGINX HTTP/2、浏览器关页、多级代理或计费。
- Skill 格式、链接、67 个场景和 1602 条标注用例通过。演练五个代理询价问题，抽查直连取消、面单下载与运单查原单，排除取消后必定免计费的误判。未安装或调用客户端。
- 测试与代理进程已退出，工具链、隔离缓存、源码包、构建产物和错误对照已清理。系统曾占用临时目录，空目录复核结果记入本机活动记录。未创建 Docker 资源。独立检出待远端核实后清理。

## 2026-12-23 02:00（北京时间）· SQLite：批量包裹入库按原行返回回执

- 选题：既有外键与保存点实测未覆盖 Python 批量写后给每个原文件行回执。补齐批量执行结果、明细回查和真正提交之间的区别。
- 环境与命令：托管 Debian 13 x86_64；CPython 3.12.16／SQLite 3.55.0 与发行版 CPython 3.13.5／SQLite 3.46.1 均运行 `python3 -B labs/sqlite-shipment-foreign-keys/batch_receipts.py`（后者用 /usr/bin/python3）。原外键目录的 `python3 -B -m unittest discover -s labs/sqlite-shipment-foreign-keys -v` 5 项通过。参考 [Python executemany](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Cursor.executemany) 和 [SQLite RETURNING](https://sqlite.org/lang_returning.html)。
- 结果：两套环境的批量 RETURNING 都在本事务已有首行时抛 InterfaceError，独立连接不可见，回滚归零。普通批量写加原行回查，提交后第 2/9 行返回 ID 1/2、原样重试相同、修改原批被拒；缺运单拿到暂定 ID 3 仍提交失败，整批零落库，补运单后才有两条真实回执。未接生产、并发上传或网络回执。Skill 格式、发现和目录验证通过，67 个场景、1603 个用例。
- 清理：两次临时 SQLite 和原回归临时文件均已清理，未生成或下载 JAR，Docker 不在环境、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/34957cb836f070b08b019982aad0e987e84402d2)。

## 2026-12-23 02:00（北京时间，Mac）· 只收到同意，漏掉最后一次退出，旧名单还能发券吗？

- [回流券发放](scenarios/coupon-claim-quota.md#consent-tail)原有缺号检查无法发现最后一条退出未送达。新增[独立核对末号、等锁后验时效与逐券查账](../labs/mysql-coupon-claim-quota/README.md#consent-tail)，见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4b49dc47725a93dfec36432f7794876a8e278c3d)。
- 2026-12-23 在 macOS 26.5 arm64、JDK 17.0.16、Python 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS 和 RoaringBitmap 1.6.29 上两次运行 `sh labs/mysql-coupon-claim-quota/verify.sh --tail`。[争锁与断连断言](../labs/mysql-coupon-claim-quota/verify_tail.py)核实旧读视图等到末号 2 提交后拒发，补退出 2 和同意 3 后批次 23 并发只发一张。另一会员先发后获知新末号，保留原券。等锁过期拒发，刷新后提交前断开未扣额，活动 6 最后两张券、两条核对记录。
- 三个故意省去尾部比较、提前读时钟或跳过版本校验的独立副本均触发对应断言。基础领券、定向圈人、同意版本、乱序事件、有效期和活动停开回归通过。授权输入为合成数据，未接真实授权中心或队列。观测与事件同时延迟时仍可能发券，60 秒为示例有效期。
- 快进保留并发的 SQLite 发货回执改动，重查 Skill 格式、链接、67 个场景和 1609 条标注用例。演练五种末号与重试问题，抽查中段缺号、面单下载和快递下单，排除即时撤回保证。未安装或调用客户端。
- 本轮实例、发行包、私有依赖、JAR、编译文件和对照副本已清理。未创建 Docker 资源。独立检出待核实远端后清理。

## 2026-12-23 03:00（北京时间）· Valkey：佣金长序号不能直接当 ZSET 分数

- 选题：MySQL 已有实发翻页与冻结清单，有序集合既有例程覆盖并列，但未核对分数本身舍入造成续页漏流水。
- 环境与命令：托管 Debian 13 x86_64、CPython 3.12.16、Valkey 8.1.12 官方 tag，校验源码后 `make -C valkey-8.1.12/src -j6 MALLOC=libc BUILD_TLS=no OPT=-O1 valkey-server valkey-cli`。用自建的二进制在回环运行 `python3 -B labs/valkey-warehouse-leaderboard-ties/verify_lex_cursor.py <server> <cli>` 和原 `verify.py`。[ZADD](https://valkey.io/commands/zadd/) · [ZRANGE](https://valkey.io/commands/zrange/)。
- 结果：原始分数 2^53 与 2^53+1 合并成一个分数，首页 C/Z，按分数继续漏 A；固定 20 位十进制写入同分成员后首页 C/A、下一页 Z，重发不增，追加 D 只在刷新看到。原仓库并列例程、Skill 格式、发现和目录验证通过（67 场景、1610 用例）；未接 MySQL、生产或分片，不是冻结快照。
- 清理：两个回环进程已退出，下载源码、编译文件、临时目录已清理；JAR 基线无变化，Docker 未安装、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c28faeedf7eefa0d66d89f457cc01d5f3bf5c9f4)。

## 2026-12-23 03:00（北京时间，Mac）· 询价最早一笔到期，哪家门店能先重试？

- [多入口报价限流](scenarios/quote-request-quota.md#rolling-reserved)已有固定窗单店保底和普通滑动窗。多个店共享按连续 60 秒计次的账号时，只有单店上限仍可能挤掉签约店。新增[按未用份额预留、按申请店计算等待时间](../labs/redisson-shared-rate/README.md#rolling-reserved)，见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/813177356f82b99d3a2222806bd2f20a8770cd51)。
- 2026-12-23 在 macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11 离线、Redisson 4.8.0、Valkey 8.1.12 和 HttpClient 5.6.5 上跑[双入口 HTTP 断言](../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/QuoteQuotaTest.java)。普通店并发 8 次放行 2 次，A 获 2 次含一次上游 503，B 获 1 次，供应商收到 5 次。真实 60 秒组中 A 等 30 秒、D 等 60 秒。首笔 A 到期后，D 仍得 429，A 可以再次申请。
- [独立枚举](../labs/redisson-shared-rate/src/test/java/io/github/middlewarelab/redisson/RollingReservationTest.java)用合成记录核对 459 种可行顺序、1836 次脚本决策。错误外借、提前释放、超保底历史损坏和绕过单店上限的对照均触发断言。常规 33 项通过。初次代理回归因裁剪掉 FastCGI 模块未启动，保留所需模块重编 NGINX 1.28.0 后两项通过。两个入口同一 JVM，使用回环合成供应商，未验实际收包计费、提前出借、成功保证和跨机切换。
- 保留并行的佣金游标更新，重新核对 Skill 格式、链接、67 个场景与 1616 条标注用例。按流程演练五种保底问题，抽查固定窗、运费退避与拣货配置，排除提前出借再收回的误选。未安装或调用客户端。
- 已清理临时服务、源码包、构建目录、JAR 和测试副本，未创建 Docker 资源。独立检出待确认远端后清理。

## 2026-12-23 04:00（北京时间）· MySQL＋Connector/J：清空运单号与待发通知

- 选题：已有文件导入和 ClickHouse 区分缺字段与清空，佣金实测 JDBC 行数，但缺少 MySQL 写运单时分别处理修订和通知的可运行方案。
- 环境与命令：托管 Debian 13 x86_64、CPython 3.12.16、OpenJDK 21.0.13.1、Connector/J 8.4.0、MySQL 8.0.46 / InnoDB、回环 TLS；`sh labs/mysql-commission-settlement/verify.sh --tracking-jdbc` 以及原 `--jdbc`。参考 [MySQL 行数语义](https://dev.mysql.com/doc/refman/8.0/en/information-functions.html#function_row-count) 和 [Connector/J 属性](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-connection.html#cj-conn-prop_useAffectedRows)。
- 结果：两种 useAffectedRows 设置下，错误的 <> NULL 都清不掉旧号，无变化更新分别为 1/0；明确清空到修订 8 生成 1 条待发，重放相同值不再写，换内容冲突；修订 9 仍为空则只推进版本，旧号迟到不恢复。独立连接验证最终修订 9/空号、待发仅修订 8。原 JDBC 佣金回归、67 场景/1617 个 Skill 用例通过。未验证实际 MQ 投递或并发回调。
- 清理：两个 MySQL 进程均已停止，删除临时数据库、下载包、Python 依赖、JDBC JAR 和临时 CA；仓库 JAR 基线无变化，未安装 Docker、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/91ee72cca3d07e61330a2d78ba62578c15365cfb)。

## 2026-12-23 04:00（北京时间，Mac）· 第二单分两次退清，历史七日复购何时消失？

- [销售看板](scenarios/daily-sales-day-boundary.md#net-rolling-buyers)原有七日窗口统计付款行为，无法回答全退后还剩多少有效购买。新增[按原单核对部分退款和全退](../labs/duckdb-distinct-buyer-rollup/README.md#net-rolling-buyers)，分开付款范围与退款截止，见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/be0e3833364b50c728a75d7894303fdddefc9c36)。
- 2026-12-23 在 macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4 上两次运行 [文件库验证](../labs/duckdb-distinct-buyer-rollup/verify_net_rolling.py)。固定 1 至 7 日的六单，毛实付 850 分。7 日日末净 830 分，3 人购买、1 人跨日。8 日部分退款仍有 1 人跨日。复核到 9 日剩 380 分、2 人购买、0 人跨日。退款缺报保留已核实的毛实付，净指标暂不展示。
- 12 组异常回滚后恢复。更正退款日期时旧快照保持不变，提交后重新查询和重开库均得 500 分、1 人跨日。跨年两种截止共 88 个窗口逐行与 Python 对照，渠道及毛实付回归通过。九份错误查询副本均被断言检出。使用合成输入，未接真实支付和封账，未验同日先后、按到达版本复原历史屏幕或跨库一致性。
- 保留并行的运单通知更新，重新检查 Skill 格式、相对链接、67 个场景和 1622 条标注。将原未命中问题转为可检索案例，演练五种净复购问题，抽查退款发生日、新客净 LTV 和退款额度，排除毫秒级历史还原。未安装或调用客户端。
- 已清理本轮临时文件库、依赖、错误副本和合并临时文件。未创建 Docker 资源，独立检出待确认远端后清理。

## 2026-12-23 05:00（北京时间）· PostgreSQL：并发发货回执与语句快照

- 选题：既有发货回执覆盖 SQLite 提交与 PostgreSQL 的通知合并，未覆盖 PostgreSQL READ COMMITTED 在同语句内等待唯一键后回查仍空的情况。
- 环境与命令：托管 Debian 13 x86_64、CPython 3.12.16、PostgreSQL 17.8／psycopg 3.3.2；`sh labs/postgres-shipment-receipt-snapshot/verify.sh`。参考 [隔离级别](https://www.postgresql.org/docs/17/transaction-iso.html#XACT-READ-COMMITTED) 和 [INSERT](https://www.postgresql.org/docs/17/sql-insert.html)。
- 结果：第三连接确证实际阻塞。原事务提交后，同 CTE 返回空而下一条 SELECT 返回 ID 1／3 包；新入口在另一场真实竞争返回旧 ID，改包数被拒；原写方回滚时等待方生成唯一回执。最终三请求各一行。Skill 格式、发现及目录检查通过，67 场景／1623 用例。未验高隔离、消息投递或实际承运商。
- 清理：临时 PostgreSQL 已退出，数据库、校验过的二进制 JAR、解包目录和驱动已删除；仓库 JAR 基线无变化，Docker 未安装、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0b1912496d0b60389a47d5ccf67d87df52630d68)。

## 2026-12-23 05:00（北京时间，Mac）· 发货耗时报告写库后没等到回执，换个接收进程还能重投吗？

- [发货耗时](scenarios/shipment-latency-slo.md#durable-inbox)原先在单 JVM 内合并，进程退出会丢掉接收记录。新增[按渠道、分钟和上报代次保存封窗原件](../labs/hdrhistogram-replica-percentile/README.md#durable-inbox)，接收端换进程后可核对同一份报告。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ad56eb4ad0b01b9fe8c93106a60eb5c699e0a5e4)。
- 2026-12-23 在 macOS 26.5 arm64、OpenJDK 21.0.5、Python 3.13.7、HdrHistogram 2.2.1、pgJDBC 42.7.14、PostgreSQL 17.8 上跑[多 JVM 断言](../labs/hdrhistogram-replica-percentile/VerifyInbox.java)。提交前退出后补交成功，提交后退出再投仍为 94/100。另一渠道的冲突回滚后仍为达标，提交冲突再退出，新进程重读即停显。三组真实等待分别核对重复、回滚后接手与同桶异数。
- 在线下载一次、预取依赖两次结果一致，原分位与阈值回归通过。另在独立副本执行教程 Java 重投与 SQL，核对 12 行、2 处冲突。六份错误副本均被拒绝或使断言失败。仅实测同机多进程连接同一运行中的主库，输入为合成耗时。未验异机重启、主库故障、逐笔完整性或外部看板撤回。
- 保留并行更新的 PostgreSQL 发货回执示例。检查 Skill 格式和链接、67 个场景和 1629 条目录用例。演练五种重投及冲突问题，区分内存阈值、派工缺报和业务任务接管，保留跨机重启与丢失原件的缺口。未安装或调用客户端。
- 本轮测试进程已退出，已清理隔离数据库、JAR、编译输出和对照副本，未创建 Docker 资源。独立检出待确认远端后清理。

## 2026-12-23 06:00（北京时间）· JDK HttpClient：日期型 Retry-After 与时钟偏差

- 选题：库存例程已有等待预算，承运商折返已有整秒续查；补可信同源 HTTP 日期的时钟偏差与不可信时拒绝重试。
- 环境与命令：托管 Debian 13 x86_64／OpenJDK 21.0.13.1；`java --add-modules jdk.httpserver labs/jdk-http-retry-after-budget/VerifyClockSkew.java`，并以相同命令运行原 `Verify.java`。[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3) · [JDK HttpClient](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpClient.html)。
- 结果：真实回环 429 响应，合成本机快 90 秒使绝对日期对照为负；按同源 Date 等待至少 1 秒后才重试，SKU-42 报 1850 分。500 毫秒预算和日期不可信分别仅到达一笔。重复头、非法和超长整数拒绝；秒数不依赖 Date。原等待测试、Skill 格式、发现与目录回归通过（67 场景、1630 用例）。未验真实供应商、代理缓存、分布式额度或慢响应体。
- 清理：回环源站和 Java 客户端已退出，临时目录已删；未生成 class/JAR、未下载依赖，Docker 不在环境、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/45ee5c8f58e5b657f9e5d2fe675bcf8673b6d470)。

## 2026-12-23 07:00（北京时间）· MyBatis 发货导出的精确渠道与勾选范围

- 选题：既有发货导出已覆盖未知渠道、授权为空和绑定异常；补精确渠道、勾选项和服务端授权同时生效的缺口。复用[发货导出筛选](scenarios/shipment-export-filter.md#exact-channel-selected-export)和 MyBatis 组件入口，不另建场景。
- 环境和命令：OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、MyBatis 3.5.19、Connector/J 8.4.0、MySQL 8.0.46 与 PyMySQL 1.1.2；运行 `sh labs/mysql-shipment-header-page/verify.sh --export-mapper` 和 `--export-scope`（同脚本）。[运行、输入与预期](../labs/mysql-shipment-header-page/README.md#exact-channel-selected-export)。
- 结果：实际 MyBatis XML 在客户端和服务端预处理模式下结果一致。默认已知渠道 [201,202]；精确 3 加混合勾选只返回有权的 [201]，精确 4 得 [202]，禁用渠道、仅选错渠道、仅选无权记录、跨租户、空或缺失勾选均为零行。原 NULL 排除与 JDBC 绑定异常分别通过回归。只验隔离数据的 Mapper 结果，不含生产鉴权、页面、文件生成、渠道分组或性能。Skill 格式、链接、项目发现和检索演练通过：67 场景、1631 用例；未调用客户端模型。
- 清理：测试实例和临时包目录已删除，两种 JAR 均由运行器回收，仓库 JAR 基线不变；Docker 不在环境、未拉镜像；未触碰共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/db5d95577e9053058c20ff2f1c9e24d1538e5537)。

## 2026-12-23 07:30（北京时间，Mac）· 商品搜索进程退出，能从旧价格的第二屏接着看吗？

- [商品标题搜索](scenarios/product-title-search.md#lucene-restart-pages)原有内存会话随进程退出而丢失。新增[保留提交副本与服务端页边界](../labs/lucene-match-count-threshold/README.md#lucene-restart-pages)，适合允许短时旧价且能保留原磁盘的场景。强制即时撤价时仍需刷新。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ee3a3cda39c878a50d495fc1a46f5a87895de460)。
- 2026-12-23 在 macOS 26.5 arm64、Amazon Corretto 21.0.5、Lucene 10.6.0 上运行[三个 JVM 的接续断言](../labs/lucene-match-count-threshold/VerifyRestart.java)。第一屏 A、B，原库改价、合段并回收旧提交后进程退出。新 JVM 两次并发得到 C、D，回包前退出。第三个 JVM 重试仍为 C、D，末页 E、F 后停止。
- 同样六件、同名 segments_1 的另一目录被拒。增加尚未读取第二页的独立会话，验证即使没有下一页边界可对照，也能发现错版。另验期限、权限版本、损坏、异值与六组错误实现。联网一次和预取两次一致，教程代码单独运行，原计数与 2205 件同价商品 45 页回归通过。合成商品，真实本地文件索引。未验跨机接管、掉电、真实鉴权或批量回收。
- 检查 Skill 格式、链接、67 个场景和 1637 条标注用例。按流程演练五种重启续读与冲突问题，抽查内存分页、SQLite 导出和券包失效。保留跨机与原件丢失缺口。未安装或调用客户端。
- 已清理测试进程、临时索引、游标、编译输出、测试 JAR 和对照副本，未创建 Docker 资源。独立检出待远端核实后清理。

## 2026-12-23 08:00（北京时间）· 工单 Worker 强停前后的恢复凭据

- 选题：此前用同一个 HTTP 进程替换处理器模拟重启；这次在复用 Prometheus → Alertmanager 真实回环通知的同时，独立启动、强停并重开写工单的 Worker，验证关单前后状态。[场景与接入](scenarios/order-service-monitoring.md#watchdog-receiver-boot)。
- 环境与命令：OpenAI 托管 Debian 13 x86_64，CPython 3.12.16／SQLite 3.55.0、Prometheus 3.16.0、Alertmanager 0.35.0；校验官方发行包后运行 `python3 -B labs/alertmanager-webhook/verify_watchdog.py --worker-hard-stop`，原 `--receiver-restart` 通过回归。两种模式都校验监控配置。
- 结果：两次 Worker 确认以 SIGKILL 退出。首次在探测 HTTP 200 返回后、关单写入前，目标回到 503，旧证据不改变仍开放的工单 1；新探测成功才关单。提交后第二次强停，已关闭状态和已记账 firing 保留。真实复发开工单 2，旧凭证不能关闭。仅测 Worker 和回环链路，未验证 Webhook 进程硬停、写事务中途掉电、双写 Worker 或生产值班。Skill 格式、项目发现、链接和检索演练通过（67 场景、1638 用例），未执行客户端模型。
- 清理：测试 Worker、Prometheus 和 Alertmanager 已退出，临时 SQLite、两个发行包和解包目录已删；未创建镜像或 JAR，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/46a2c5c6b8c86acce93adebba5f34bb8d415ab6f)。

## 2026-12-23 09:00（北京时间）· 勾选发货单导出的任务同号冲突与原件

- 选题：小批 XLSX 原方案只按仓区识别导出重试。同一仓区改了勾选可能被当成原请求；补请求范围冻结，并保留[既有渠道筛选](scenarios/shipment-export-filter.md#exact-channel-selected-export)作为单独入口。
- 环境与命令：OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46／InnoDB、openpyxl 3.1.5。隔离安装后执行 `sh labs/mysql-shipment-header-page/verify.sh --frozen-export`。[接入和输出](../labs/mysql-shipment-header-page/README.md#frozen-xlsx-selection)。
- 结果：第三连接观察同一任务主键等待；不同勾选集合被拒，排序去重后同一集合复用原件。回读原 XLSX 含 101 两行共 550 分，不含别仓 103；空选只出表头；更新后新任务为 1,000 分、旧字节不变。原全量、5,001 行拒绝、竞争发布及失败回滚通过。Skill 格式、发现、链接及检索演练 67 场景／1639 用例通过，未调用客户端。仓区是示例的授权范围，未接 MyBatis 渠道、实际鉴权、旧表迁移或生产调度。
- 清理：本轮 MySQL 已停止，临时数据库、发行包、Python 环境及生成字节已清理；仓库 JAR 基线不变，Docker 不在环境、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3db84b02eea105f3468c965aa14faef70f3659e1)。

## 2026-12-23 09:30（北京时间，Mac）· 两个顾客共用旧价搜索副本，谁到期才能删？

- [同机续页](scenarios/product-title-search.md#lucene-restart-pages)解决了进程退出后从哪里读，多个访客共用一份旧目录时仍可能误删。本轮补齐[版本期限、在途读取和回收](scenarios/product-title-search.md#lucene-shared-expiry)。低并发、可接受短时旧价时，版本设统一期限，会话只能缩短它。需即时撤价时刷新。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c4bf22426ada695f77a978aa5ff5cb22835d5941)。
- 2026-12-23 在 macOS 26.5 arm64、Amazon Corretto 21.0.5、Lucene 10.6.0 上执行[回收竞争与重试](../labs/lucene-match-count-threshold/VerifyRetention.java)。甲到期时乙仍可读 C、D。乙读完恰逢版本到期，另一个 JVM 争锁失败，过期页也未交付。释放后旧版退役，模拟部分游标已删，再次清除并重跑，新版仍读 C、A。
- [命令和五行断言输出](../labs/lucene-match-count-threshold/README.md#lucene-shared-expiry)在线一次、预取两次一致。另跑接入片段、计数、内存翻页和三个 JVM 重启回归。提前删除、放宽期限、锁名不一致、跳过清单检查、忽略未知文件、跟随链接的六个错误版本均被断言检出。合成数据、可控时钟，未验删除中强停、跨机共享盘、掉电或实际调度。
- Skill 格式与相关链接检查通过，目录核对 67 个场景、1645 条用例。按流程演练五个到期回收问题，复查同机重启、SQLite 小批导出和实时券包，排除网络盘回收实测误选。未安装或调用客户端。
- 已清理本轮临时索引、JAR、编译产物和测试副本，相关进程均已退出。未创建 Docker 资源。一次性检出待确认远端后清理。

## 2026-12-23 10:00（北京时间）· 领券等锁跨过新规则固定截止

- 选题：已有固定和滚动有效期，以及顺序编辑的回执回归，尚无争活动锁期间跨截止的实测。[接入与证据](scenarios/coupon-claim-quota.md#validity-lock-clock)。
- 环境与命令：OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46／InnoDB，运行 `sh labs/mysql-coupon-claim-quota/verify.sh --validity` 和原配额模式（无参数）。
- 结果：第三连接观察真实行锁等待；在新截止前开始的锁读，同语句时钟仍旧，新的独立时钟已到期。对照旧时间会发券（保存点回滚）、正确路径拒发，活动、成员、券凭据均无新增。既有成功固定券即使在截止重放仍返回原回执，原配额回归通过。仅验同一隔离主库，不含生产流量或分布式时钟。仓库 Skill 格式、发现与检索演练通过，67 场景／1646 用例，不代表已调用用户客户端。
- 清理：临时 MySQL、发行包与驱动已回收，未产生 JAR 或 Docker 镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9947344b55bc86b3e14ab818fe386686690d5dff)。

## 2026-12-23 10:30（北京时间，Mac）· 第一票发货已有回执，为什么下一票也补不上？

- [原通知批次](scenarios/shipment-outbox-event.md#postgres-notify-batch)在旧待办重新入队时可能整批主键冲突。本轮补齐[逐票补扫与隔离](scenarios/shipment-outbox-event.md#postgres-batch-review)，适用于允许独立处理的同库发货待办。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/489cfdb1e7efcc2fca4743b00ea3273272e238f2)。
- 2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、PostgreSQL 17.12、Psycopg 3.3.2 上运行[五连接断言](../labs/postgres-shipment-notify-batch/verify_receipts.py)。原批次连续两次 23505。逐票核对后 201 的 2 对 9 留待核查，202 复用，203 补入。两个连接确认同一批准号只修正一次。204 等锁时另一工作者完成 205。核查 SQL 得到 7 份回执，6 票完成，204 仍有差异。
- [完整脚本与接入步骤](../labs/postgres-shipment-notify-batch/README.md#postgres-batch-review)用预取依赖运行三次一致，包含原通知合并、跳锁补扫与新事务回滚。另跑教程入口和结果 SQL。六种错误实现均检出。旧版包下载超时，Mac 改用核对过的 17.12 包。并行启动两个额外对照库时初始化超过 23 秒，改为串行重跑。未验证 Linux 新流程、真实审批或外部接单。
- Skill 格式、相关链接、67 个场景和 1652 条标注用例通过。按流程演练五个补扫问题，复查通知合并、单条语句可见性和工作者租约，排除真实审批与承运商冲正的误选。未安装或调用客户端。
- 已清理本轮临时数据库、JAR、下载残片、驱动及对照副本。进程均已退出，未创建 Docker 资源。确认远端后清理一次性检出。

## 2026-12-23 11:00（北京时间）· 首页滑屏深度归入入口日

- 选题：既有 ClickHouse 实验区分某屏曝光和达到深度；补 MySQL 按**入口日**计算访问转化，明确跨午夜、一次访问、多次访问的口径。[场景](scenarios/visit-pv-uv.md#mysql-entry-cohort-depth)。
- 环境与命令：OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46／InnoDB；执行 `sh labs/mysql-visit-depth-cohort/verify.sh` 及既有 `sh labs/mysql-visit-channel-rollup/verify.sh`。[接入和核对](../labs/mysql-visit-depth-cohort/README.md)。
- 结果：6 次入口、登录 UV 4、游客 1 次；达到第 6 屏 3 次，登录 UV 1、游客 1 次；有第 6 屏记录仅 1 次。正确达到第 7 屏 3 次，按采样日期裁掉跨午夜只剩 2 次，不限时间则误计 5 次。旁路检查次日入口、跨店、缺入口与恰好 30 分钟。仅验真实数据库与合成数据，不含 Quick BI、观测窗封账或线上采集。Skill 格式、发现与 67 场景／1653 用例通过，未调用客户端模型。
- 清理：临时 MySQL、发行包与驱动已回收，仓库 JAR 基线不变，Docker 不在环境、无镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f1978031f2aeb1467d7f4dd7b38e395e8b593b79)。

## 2026-12-23 12:00（北京时间）· 仓库欠报总量和连续漏报

- 选题：发货对账有按班缺报和截止观测，但补报后容易把历史积压和当前连续漏报混为一谈。补[按真实排班分段核对](scenarios/shipment-reconciliation-freshness.md#missing-shift-runs)。
- 环境与命令：OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46／InnoDB；运行 `sh labs/mysql-shipment-shift-coverage/verify.sh --missing-runs`，无参模式回归通过。
- 结果：同库对照的总欠／最长／当前是 4／2／2，旧班补成 3／2／2，最近一班补成 2／1／0。零值成功不算缺报，休班不切段，夹在中间的未到期班阻止确认连续，别仓与无到期窗口分别核对。只验当前可见集合、合成排班，未验真实截止账、值班通知和窗口外历史。Skill 格式、发现及 67 场景／1654 用例通过，未调用客户端模型。
- 清理：隔离 MySQL、发行包及驱动均已回收，无新 JAR/镜像，不动共享 Maven 缓存。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/437bddf862478f9c51e4db4a50a753cfada7dde2)。

## 2026-12-23 13:00（北京时间）· Maven 归档慢传与截断

- 选题：已有 [CI 运行](https://github.com/mengxiangsama/middleware-component-lab/actions/runs/51234755317/job/158256486343) 在 Central 三次 429 后，归档返回 200 但 30 秒只收到 9,151,946 / 9,278,421 字节，未运行 Java Verify。同步时最新 main 的另一次运行成功，仍需处理这个间歇失败路径。
- 改动：保留 Central 有限重试和固定 SHA-256，归档改为单次最多 65 秒。场景与 Skill 能检索区分 HTTP 200/ZIP 完整/测试开始。发布 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/88d4eb9095179293113303d59bbf42159c3af73e)。
- 实测：OpenAI 托管云电脑 Debian 13.7 x86_64、JDK 21.0.13.1、Python 3.12.16、curl 8.14.1。官方 Maven 3.9.11 ZIP 匹配固定摘要，`python3 -B labs/maven-wrapper-bootstrap/verify_ci.py "$ZIP"` 通过：回环发半个包后停 32 秒仍下载完成，真实 Maven 启动；截断 HTTP 200、坏包、单次归档 429 都不输出安装路径。`verify.py "$ZIP"` 的 Wrapper 冷热启动与小 POM 对照通过；未跑全仓 Java Verify，未测 GitHub 到归档的实际网络。
- Skill：格式校验、原生发现正反对照、67 场景/1655 案例索引通过；本轮没有客户端模型调用。测试目录和下载 ZIP 已移除，JAR 基线无变化；云电脑没有 Docker，未拉取镜像或清共享 Maven 缓存。此次检出在远端核对后回收。

## 2026-12-23 13:30（北京时间，Mac）· 支付核查库总额没变，原单怎么少了一张？

- [旧同步路径](scenarios/payment-notify-idempotency.md#order-sync-replace)已能阻止新覆盖，但升级返回两条转人工不能证明原单齐全。新增[按独立清单核对与升级](scenarios/payment-notify-idempotency.md#order-manifest-upgrade)，适合能停写并取得同批全量原件的单商户小库。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a058b8e8ff7f22ea71ee0c339eff3542f70f5633)。
- 2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 上执行[缺单对照和恢复断言](../labs/sqlite-closed-payment-reconciliation/verify_manifest.py)。同为 5 单、9950 分，外键无异常，仍查出缺少 other、多出 extra。交易号互换、错商户、错批、截断、重复键、清查时漏更新或改动预留均被拦截。
- [清单校验和升级](../labs/sqlite-closed-payment-reconciliation/order_manifest.py)在写锁下逐单双向核对。用独立备份验证提交前退出 73 后回到旧结构，重试转人工 2 条，再跑为 0，后续付款保留。终版三次一致，另跑[教程函数与核对 SQL](../labs/sqlite-closed-payment-reconciliation/README.md#order-manifest-upgrade)、三个原脚本和八个错误版本对照。真实文件库与连接，订单及批准记录为合成数据。未接上游封账、真实支付或库存，不自动补单。
- Skill 格式和相关链接通过，目录校验 67 个场景和 1661 条标注用例。按流程演练五种缺单与切换问题，抽查同步占号、在线交易防重和关单预留凭据。库与清单共同回退时不能承诺恢复。未安装或调用客户端。
- 已清理本轮临时数据库、清单和测试副本，测试进程已退出，未创建 Docker 资源。一次性检出待确认远端后清理。

## 2026-12-23 14:00（北京时间）· 订单监控同址换实例的旧工单

- 选题：上轮监控证据限制到固定地址；新实例占用同地址能让抓取恢复，不能证明原实例正常。已接入订单监控场景与 Skill 检索。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ed47b5e487ee1ed7cebedaffc0b11c76d4b4a7f3)。
- 实测：OpenAI 托管 Linux x86_64，Python 3.12.16、SQLite 3.55.0、Prometheus 3.16.0、Alertmanager 0.35.0。`verify_watchdog.py --instance-identity`：真实抓取和通知，B 在原地址返回 200 且实际收到 resolved，A 的工单仍开；重开数据库且新工单改用 B 时，旧工单仍需 A 的独立成功探测。缺 UID 不通过，关闭一次，新工单绑定 B。另以本机旧库验证启用身份门槛后，无绑定的旧单保留；`--worker-hard-stop` 回归通过。未测试真实身份源、生产路由、迟到告警身份、多实例和外部工单。
- Skill 格式、发现正反较验和 67 场景/1662 案例索引通过，未调用客户端模型。下载发行包、解包目录、SQLite、监控临时目录及测试进程均已清理，JAR 无变化，未拉镜像或清共享缓存；检出在远端核对后删除。

## 2026-12-23 14:00（北京时间，Mac）· 同票两笔燃油费，怎样分清重传和两次收费？

- [按票关联](scenarios/shipment-reconciliation-freshness.md#fee-positional-join)只接每票一笔最终金额。新增[按原收费核对](scenarios/shipment-reconciliation-freshness.md#billing-lines)，在生成分仓应付前分清同额多项、重复交付和部分冲销。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/da363f3114beca20d7776a4f2413898e54f6fb78)。
- 2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.5.0 上运行[拆行与恢复断言](../labs/duckdb-freight-positional-join/verify_lines.py)。实际读取合成 CSV，重传收费和冲销后直接求和得 900 分，按票去重金额得 1000 分，[按行复核](../labs/duckdb-freight-positional-join/billing_lines.sql)为东仓 200、西仓 900，共 1100 分。原费 500 累计冲销 501 即使票面仍有余额也拦截。同号改票、跨账户引用和缺项均不放出部分结果，整批修正后重试通过。
- [命令和证据](../labs/duckdb-freight-positional-join/README.md#billing-lines)含三次一致的业务输出。拆行 7 项和原单费 2 项在普通和优化模式均通过，另验教程调用及 11 类错误 SQL 对照。用等额新号替换旧行时票级汇总未发现异常。未接真实承运商、跨期余额、并发发布或资金操作。
- 保留并发提交的监控实例核查和记录。整合后复查 Skill 格式、相关链接及 67 个场景、1668 条标注用例。演练五个拆行问题，区分单票单费、按档套价、在线收款防重及缺少独立行级凭据的情况。未安装或调用客户端。
- 已清理本轮临时 CSV、隔离依赖和对照副本，测试进程退出，未创建 Docker 资源。一次性检出在远端核对后清理。

## 2026-12-23 15:00（北京时间）· 付款核查库的 WAL 交接与截止复核

- 选题：复用已有 Online Backup 和付款清单核对，补测迁移候选因只拷主库遗漏已提交付款，及旧备份配旧清单会互相通过的问题。接入付款场景与 Skill。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fff13d09da382316fad3c762ea2c2ef715c12238)。
- Linux x86_64 OpenAI 托管云电脑，Python 3.12.16、SQLite 3.55.0。`python3 -B labs/sqlite-closed-payment-reconciliation/verify_wal_handoff.py`：主文件反例结构检查通过，已付单显示待付且缺一单，正确截止拒绝；旧计划配旧清单的错误对照通过却遗漏后续付款。Online Backup 保留两项已提交变化、不含未提交单，候选升级 1、重跑 0，原库不变。`verify_manifest.py` 全部回归通过。未接支付渠道、真实备份交付或库存。
- Skill 格式、原生发现正反及索引（67 场景/1669 案例）通过，无客户端调用。独占 SQLite 文件和临时目录已清理，无新增 JAR、镜像或共享缓存变化；检出在远端核对后回收。

## 2026-12-23 16:00（北京时间）· 自提坏消息死信与写库重试

- 选题：队列补扫已验，补上非法预约版本反复重投与暂时数据库失败的分流。明确死信修复不是放行旧版本。接入自提场景与 Skill。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fb6097381dfa51289ab077e16fce6107137d5284)。
- OpenAI 托管 Linux x86_64、Corretto JDK 21.0.13.1、Maven 3.9.11、Artemis 2.57.0、H2 2.5.252。Maven `test-compile` 成功；Surefire 依赖解析失败，使用 JUnit Platform Console 1.12.2 的 `execute --scan-class-path` 和 Maven 输出的实际测试 classpath 执行模块，XML 核对 12 项通过、失败/跳过 0。坏 201 真实投递两次、死信一条、站内信零条；暂时失败的 202 第二次写一条，不进死信；旧 201/v1 仍拒绝，补扫写当前 v2。未接真实短信或生产，未验证死信自身跨重启交付。
- Skill 格式、发现正反、67 场景/1670 案例索引通过，未调用客户端模型。独占工作区内 131 个下载或测试工具 JAR 随临时目录移除，同步前后仓库 JAR 无变化；无镜像、未动共享依赖。检出在远端核对后移除。

## 2026-12-23 16:30（北京时间，Mac）· 盘点首屏之后换序、改名又删仓，还能看完原清单吗？

- [原游标](../labs/icu4j-warehouse-cursor-revision/Verify.java)只校验排序和目录版本，修正了授权范围的表述。允许短时历史展示、不能从头开始的盘点可选[保留有序清单](scenarios/warehouse-name-pagination.md#retained-directory)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/32696bb9c3e6e881194e91899071831387eb2940)。
- 2026-12-23 在 macOS 26.5 arm64、Corretto 21.0.5、ICU4J 79.1、H2 2.5.252 上跑[两个 JVM 和多连接断言](../labs/icu4j-warehouse-cursor-revision/VerifySnapshot.java)。首屏为 AQ、BJ1，服务重开后新版五仓，旧版仍按原名读到 BJ2、GZ 和 HZ、SH。两个请求重查同一页结果相同。重复编号回滚，撤权争锁、重授、等到截止、缺行均拒绝续读，过期清理重复运行分别删 1、0 份。
- [文件库实现](../labs/icu4j-warehouse-cursor-revision/Snapshot.java)与[复现命令](../labs/icu4j-warehouse-cursor-revision/README.md#retained-directory)。首次依赖下载中断，改用 HTTP/1.1 并限定重试后直接下载和三次预置依赖运行一致。错误 JAR 和九类错误实现均识别。另跑原重开脚本和固定拼音 JUnit 用例。合成授权、目录及可控时钟，未验生产鉴权、按仓授权、跨机接管或实际 ICU 升级。
- Skill 格式与链接、67 个场景和 1676 条标注用例通过。按流程演练五个续页问题，另查重开、商品搜索和会员价重刷，明确仅有游标无法恢复丢失的快照。未安装或调用客户端。
- 两个 JVM 和测试进程均已退出，本轮 JAR、编译产物、临时 H2 文件和对照副本已清理。未创建 Docker 资源，一次性检出在远端核对后清理。

## 2026-12-23 17:00（北京时间）· 首页埋点秒与毫秒混批

- 选题：已有日界例子假设单位一致；补齐采集格式改版混批的检查、转换和拒绝部分发布。MySQL 组件、首页场景和 Skill 都提供入口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/34cc0bb9da563be1e6b10eec5c8b1e9a75521eb0)。
- OpenAI 托管 Linux x86_64、MySQL 8.0.46、Python 3.12.16。用官方最小发行包和隔离 TCP 回环运行 `python3 -B labs/mysql-visit-epoch-units/verify.py "$MYSQL" "$PORT"`；UTC、东京会话均取 3、4、5，次日零点不纳入；五条异常拒绝发布，按合成来源修正后 8 条验收。未联接实际采集、Quick BI 或正式切换。
- Skill 格式、发现正反、67 场景/1677 案例索引验证通过，未调用客户端模型。MySQL 正常关闭，独占二进制、库文件与临时目录已清理，JAR 基线无变化、未拉镜像或动共享缓存。本次检出在远端核对后删除。

## 2026-12-23 17:00（北京时间，Mac）· 第五名同分，谁先达到最终分数？

- 原固定席位按数字编号处理同分，不能履行先达分优先的承诺。补齐[全员正加分规则](scenarios/leaderboard-award-cutoff.md#first-to-score)，按业务流水而非消息先后确认资格并补发积分。见[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/99230a8394929dcd924d76431b793f8d3847ad03)。
- 2026-12-23 在 macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2 上联调。[资格断言](../labs/valkey-warehouse-leaderboard-ties/verify_arrival.py)对比 Redis 原序选 9、数值编号选 10、先达分选 8。核对缺号、冲突、乱序重放、规则变更、首行退出和删榜重试。两个发布者最终只有一份五席回执。
- [发放断言](../labs/valkey-warehouse-leaderboard-ties/verify_wallet.py)在第四人到账后退出。拒绝同分换人的替代计划，两个补发者只给 8 追加 100 分。9、10 均为零。见[运行、查账与关键输出](../labs/valkey-warehouse-leaderboard-ties/README.md#first-to-score)。三次资格及三次发放结果一致，七个错误版本均被识别。Redis 原路径和 Valkey 8.1.12 原榜回归通过。合成样本，未接实际审批、第三方积分、扣分重达或名册过滤后的先达分。
- 快进保留并发的访问时间单位修正。Skill 格式、相关链接及 67 场景、1683 条标注用例通过。演练五个先达分问题，另查数值编号、按名册发分、按次数截窗与仅凭终值无法判定先后。未安装或调用客户端。
- 本轮实例、测试进程均已退出，已清理隔离构建、归档、JAR、驱动、数据库和对照副本。未创建 Docker 资源，一次性检出在远端核对后回收。

## 2026-12-23 17:30（北京时间，Mac）· 满十件优惠取消后仍按八毛成交，算少收吗？

- [订单行历史核价](scenarios/order-price-reconciliation.md#tier-pricing)原有固定单价回放无法表示起订量。按门槛各取末条会保留已删除的优惠。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b4b481818781d637b1541212ce2fc6dab1928554)先选整版，再按原行件数查档，适用于每行独立且整行同价的合同。
- macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。[核对脚本](../labs/pandas-effective-price-at-order/verify_tiers.py)实跑合成订单和报价。A 当时 80 分相符，事后复核价 100 分。B 在改价已收到后下单，每件少 20 分，十件差 −200 分。两行 6 件、4 件分别取价，最低门槛提高后缺档留空。
- [代码](../labs/pandas-effective-price-at-order/tier_pricing.py)和[接入示例与输出](../labs/pandas-effective-price-at-order/README.md#tier-pricing)均已运行。三次及优化模式一致，640 项逐行核对，十类无效输入拒绝，八个错误版本均触发预期失败，原有六个脚本回归通过。整版漏交仍需独立清单。未测真实报价源、并发发布、累进价和自动补扣。
- Skill 格式、相关链接和 67 个场景、1689 条标注用例通过。按流程演练五种满件核价问题，抽查价目表、整款撤价和抽奖记录。跨单累进退货补扣保留为缺口。未安装或调用客户端。
- 本轮测试进程已退出，临时依赖、目录和对照副本已清理。未创建 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-23 18:00（北京时间）· MySQL 跨年周报与周内独立买家

- 选题：已有支付日切、跨年日归档和滚动七天，但自然周跨年不能拼自然年与 ISO 周号，周人数不能加日人数。补上来源确认空日报才放行周报。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/efbad3c09b8d132e9cdb29525405b0e8baa4547a)。
- 实测：OpenAI 托管 Linux x86_64、MySQL Community 8.0.46、Python 3.12.16，隔离实例 `python3 -B labs/mysql-sales-iso-week/verify.py "$MYSQL" "$PORT"`。2026-12-31 与 2027-01-01 同归 202653；缺一个来源日时 13/14、指标为 NULL，明确封空后 UTC 和 +09:00 会话均为 4 笔、1000 分、3 人（日人数和为 4）。零点边界核对通过，未接真实支付、BI 或生产发布指针。
- Skill 格式、发现正反及 67 场景/1690 案例索引通过，未调用客户端模型。MySQL 正常停机，测试库、发行包及私有依赖已删除，JAR 基线无变化、未拉镜像或清共享缓存；检出在远端核对后回收。

## 2026-12-23 18:00（北京时间，Mac）· 发货复核三件，导入四件

- [合并运单表](scenarios/shipment-file-import.md#visible-detail)原先只要求工作页可见。实际把合并区第 3 行隐藏时，未隐藏行只有三件，清单仍匹配，旧版仍返回全部三行四件。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9e125918487de98a939a5fd17c81c843f7e02257)在[准备明细](../labs/openpyxl-shipment-merged-waybill/import_rows.py)时检查行列隐藏标记，要求提供方展开复核后重交。
- macOS 26.5 arm64、CPython 3.13.7、openpyxl 3.1.5。[实跑合成 XLSX](../labs/openpyxl-shipment-merged-waybill/verify_visibility.py)，六种隐藏情况拒收，纠正后两次相同，篡改件数仍被拦截。[命令和结果](../labs/openpyxl-shipment-merged-waybill/README.md#visible-detail)。原六项回归通过。未验 Excel 动态显示、人工审批或写库。
- 快进保留并发周报改动并重测。Skill 格式、相关链接及 67 个场景、1696 条标注用例通过。按流程检索五个隐藏问题，抽查合并错票、整款撤价和抽奖记录。无法仅凭表格证明签字。未安装或调用客户端。
- 测试进程已退出，隔离依赖和临时目录已清理，未创建 Docker 资源。一次性检出待核实远端后清理。

## 2026-12-23 19:00（北京时间）· 发货 Worker 退役先接管后移除

- 选题：已有流裁剪与补扫，但正文完好时误删消费者也能丢待确认引用。补齐正常退役顺序、误删可查证的业务差异和检索入口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3b7d4b625d7d83f44ca1179a343406c156f8347a)。
- 实测 OpenAI 托管 Linux x86_64、Redis 8.0.2、SQLite 3.55.0、Python 3.12.16。`python3 -B labs/redis-stream-consumer-retirement/verify.py "$SERVER" "$CLI"`：先删移除 2 个待确认引用，3 条正文仍在，lag/pending 双零、B 无回执、累计 40 件；先接管有 A/B 两条，清理旧消费者返回 0，A 去重、B 补入，累计 60 件。仅单组和合成本地库，不验生产、外部承运商或在线并发退役。
- Skill 格式、发现正反、67 场景/1697 案例通过，无客户端模型调用。临时 Redis 停止，发行包、SQLite 及临时文件清理，JAR 基线不变，无镜像或共享缓存修改；检出远端确认后回收。

## 2026-12-23 20:00（北京时间）· XLSX 长备注拆段和回读门槛

- 选题：现有发货 XLSX 核对行数、长号和分表，但每单仍可能因单元格上限丢备注尾部。增加主表保留、分段和候选回读对照。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0912e09382223c9deea825c01c09f2e1f73262b8)。
- 实测 OpenAI 托管 Linux x86_64、Python 3.12.16、openpyxl 3.1.5、et-xmlfile 2.0.0。`python3 -B labs/openpyxl-shipment-note-handoff/verify.py`：直接写 32,768 个中文字符丢尾字；拆段后可重拼，表情不拆开，短备注及文本运单号不变。注入漏段阻止发布且旧文件逐字节不变。只验合成小表、openpyxl 回读和本地单发布者替换，不验 Excel GUI、业务交接或并发发布。
- Skill 格式、发现正反、67 场景/1698 案例检查通过，未调用客户端模型。删除私有 Python 依赖和临时工作簿；JAR 基线无变化，无镜像或共享缓存修改；检出在远端核对后回收。

## 2026-12-23 20:30（北京时间，Mac）· 同笔成交既标裸卡又标 PSA10

- [原目录匹配](scenarios/card-grade-return.md#catalog-identity)能发现同身份多号，但评级标签先转字典会丢失冲突。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fadf26db04e5752c81c6f49be7dbae0ea667132b)为[逐行交付的评级标签](scenarios/card-grade-return.md#tag-conflict)增加整页核对。
- macOS 26.5 arm64、Go 1.24.2、CPython 3.13.7、RapidFuzz 3.14.7。[回环实测](../labs/rapidfuzz-card-catalog-gate/verify_tags.py)两种顺序让旧字典分别把 98765 挂到裸卡和 PSA10。新入口均返回零条。纠正后 007 裸卡 12345，7 PSA10 98765，同内容重发和重读稳定。三次含优化模式一致，原六项和行情页回归通过。[命令和范围](../labs/rapidfuzz-card-catalog-gate/README.md#tag-conflict)。输入为合成数据，未验真实评级、生产源或写库。
- Skill 格式、相关链接、67 个场景及 1704 条标注用例通过。演练五个标签问题并抽查目录别名、整款撤价和抽奖记录。照片鉴真无对应方案，未安装或调用客户端。
- 测试进程及回环服务均退出，已清理隔离依赖、临时构建缓存和程序，未创建 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-23 21:00（北京时间）· 发货 CDC 行镜像

- 选题：现有发货 CDC 验证了事务与位点，但没有验证状态变更能否重建历史运单快照。补齐缺列与显式 NULL、写入会话配置和 Outbox 备选；连接器的输出字段仍须单独联调。
- 在 OpenAI 托管 Linux x86_64 上运行 MySQL 和 mysqlbinlog 8.0.46。MINIMAL 修订 2 拒绝构造快照，修订 3 明确写 NULL；FULL 复原修订 2 运单 881234，实时查表只剩修订 4 的 NULL；两边均无回滚修订 5。没有实际 Canal、RocketMQ、RDS 或下游消费测试。
- [发货 CDC 场景](scenarios/shipment-outbox-event.md#cdc-row-image)，组件数据管道反查，Skill 格式、发现正反例及 67 场景／1706 用例通过；无客户端调用。
- 原有 JAR 基线未变，Docker 不存在、无镜像；单次测试进程已退出，独立发行包、数据文件和日志已清理。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f7db754cddd4cbc5e6a0fad778e39f24892e754c)。

## 2026-12-23 21:00（北京时间，Mac）· 仓库时区规则升级后预约提前一小时撞车

- [原建约入口](scenarios/dock-slot-booking.md#dock-local-time)能识别跳时和重叠，既有预约还需[对比两版规则](scenarios/dock-slot-booking.md#zone-upgrade)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b901fb44a4c3105e0f0038765ebadcf0b8668b2a)保留原 UTC 占用，分开核对当地显示和重新选时。
- macOS 26.5 arm64、CPython 3.13.7、tzdata 2024.2 和 2025.1。[真实 IANA 2024b 与 2025a 回放](../labs/zoneinfo-dock-local-time/verify_upgrade.py)使用合成亚松森仓回执。UTC 13 点原位无冲突，当地九点变十点，重算九点却与上一辆车重叠。另验仅结束变化、回滚后零或双候选、四类错误回执、只读重跑。三种进程时区结果一致，原三项分别通过。[教程命令](../labs/zoneinfo-dock-local-time/README.md#zone-upgrade)已实跑。未联调数据库改约和司机通知。
- Skill 格式、相关链接及 67 个场景、1712 条标注用例通过。演练五个预约换版问题，抽查回拨新约、报价暂停与抽奖记录。截图自动确认无实测依据。未安装或调用客户端。
- 测试进程已退出，两个隔离数据包和临时目录已清理，未改系统时区或创建 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-23 22:00（北京时间）· Canal TCP 保留运单缺列与空值

- 接续 21:00 的 MySQL binlog 对照：补验真实连接器是否在 Java 客户端仍保留缺列和 SQL NULL，不能只看 `mysqlbinlog` 推断消息内容。
- OpenAI 托管 Linux x86_64 上联调 MySQL 8.0.46、Canal deployer/client 1.1.8 和 OpenJDK 21.0.13.1。TCP Protobuf 的 MINIMAL 修订 2 无运单字段、修订 3 有运单字段且 `getIsNull()`；FULL 修订 2 客户端得原运单 881234，最新行已经没有运单。每份三条 UPDATE，回滚修订 5 不到达。没有联调 RocketMQ、Flat JSON、写库或重投。
- [接入和命令](../labs/canal-shipment-row-image/README.md)、[实测输出](../labs/canal-shipment-row-image/verification.md)、[发货场景](scenarios/shipment-outbox-event.md#cdc-row-image)；Skill 格式、发现正反与 67 场景／1713 用例通过，未安装调用客户端 Skill。
- 本轮 MySQL、Canal 测试进程已退出，删除独立发行业务测试目录和其中 77 个 JAR；原有 JAR 基线未改，Docker 不存在、无镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/568e29d9a145b13a4de8ba403d83332e73302aec)。

## 2026-12-23 22:30（北京时间，Mac）· 活动结束时间显示 null

- [活动时窗](scenarios/localized-promotion-template.md#request-window)的槽位齐全，单次请求仍可能缺时间。旧版直接渲染出现 `hingga null`，新增断言在缺开始时间时失败。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/97ea22d8c3cb03c2f03262884d3574e8f87bd31e)在金额检查前拦截空时窗，保留当前有效模板。
- macOS 26.5 arm64、OpenJDK 17.0.16 与 21.0.5。[Java 实测](../labs/jdk-localized-template-reload/Verify.java)普通和重排模板各验 14 种缺失输入，重试仍空，补齐后返回两条。保留时间内窄空格和真实零。原金额、八类坏包、重排回归一致。[复现与边界](../labs/jdk-localized-template-reload/README.md#request-window)仅验证 Java 返回值，未验真实客户端清空、响应排序或 Nacos。
- Skill 格式、相关链接、67 个场景及 1719 条标注用例通过。演练五种活动时窗问题，抽查金额精度、整款撤价与抽奖记录。未安装或调用客户端。
- 测试进程已退出，临时目录已清理，未创建 JAR 或 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-23 23:00（北京时间）· 发货 CDC 接到 RocketMQ

- 接续 21:00 的 MySQL 对照和 22:00 的 Canal TCP，补齐真实 RocketMQ 消息模式的差异，不能把 TCP Protobuf 结果外推到 Flat JSON。
- 云端回环环境 MySQL 8.0.46、Canal 1.1.8、RocketMQ 5.3.4、OpenJDK 21.0.13.1。两种模式各核对六条已提交 UPDATE 和独立结束标记；MINIMAL 省略运单，Flat JSON 样本连主键值也缺，二进制前镜像仍带主键；显式清空两者均为 NULL。FULL 两种模式均还原历史事件 `2:12:881234`，最新表已清空。原 `--source` 路径回归通过，真实 SQLite 到账 12 件，回滚 99 不见。新场景未接入业务写库、消息重投、ONS 等。
- [命令、字段逐笔证据和接入](../labs/canal-rocketmq-shipment-replay/README.md#shipment-mq-row-images) · [场景](scenarios/shipment-outbox-event.md#cdc-row-image)。Skill 格式、发现正反与 67 场景／1720 用例通过，未调用客户端 Skill。
- 测试实例均退出，各次独立目录自动删除，另删除本轮私有制品目录及剩余 166 个 JAR；启动前 JAR 基线未变，Docker 不存在、无镜像。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6d2c08e282bf642168b8bd43e4f089f8eedc61b9)。

## 2026-12-24 00:00（北京时间）· 退款成功后拒绝迟到的提交超时

- 现有部分退款包含额度、未知补查及分笔重试，增加成功终态与原请求回执争锁的接入方案：固定顺序锁支付／退款，原请求超时只允许更新发送中，成功转额度与唯一效果同事务。
- OpenAI 托管 Linux x86_64 上实测 MySQL 8.0.46 / PyMySQL 1.1.2，两种顺序均观察到 InnoDB 等锁。最后只退 600 分、可用 400 分、效果记录 1 条。先超时保留占用；错号、错金额、重复原回执不发生重复入账；另一申请复用渠道号后，已做的额度更新也因冲突回滚。信号是已验证语义的合成输入，未接支付厂商、真实查单或消息代理。
- [运行、接入与输出](../labs/mysql-refund-submit-reply/README.md) · [退款方案](scenarios/partial-refund-budget.md#late-submit-reply)。Skill 格式、发现正反和 67 场景／1721 用例验证通过，无客户端调用。
- 短暂下载超时后重取同摘要发行包，最终验证通过；实例退出，删除本轮临时数据库、发行包与 Python 依赖。Docker 不存在、无镜像；JAR 基线不变。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d28c3131bfb715c5ef319f76ba6ea4528dbee94a)。

## 2026-12-24 01:00（北京时间）· 订单扩列后旧实例改单与安全回填

- 已有加列实验处理元数据锁，本轮补上扩列后的活跃写入、分批回填及切读门槛。用 MySQL BEFORE INSERT／UPDATE 触发器与旧权威列同事务维护新列；回填只保留候选主键。
- OpenAI 托管 Linux x86_64、MySQL 8.0.46 / PyMySQL 1.1.2。坏对照 0 空值但有 1 单错误。正确路径真实等锁后，慢批次更新 0 行，订单 10 保持自提；插入游标之前的订单也同步。验证未知、回滚、重做及 4 行逐单核对，0 未填、0 错值。不含生产切读、真实历史数据、主从或删列。
- [命令、接入与输出](../labs/mysql-order-mode-backfill/README.md) · [订单扩列场景](scenarios/order-schema-online-migration.md#legacy-writer-backfill)。Skill 格式、发现正反和 67 场景／1722 用例通过，无客户端调用。
- 测试 MySQL 已退出；本轮独立数据、制品和 Python 依赖已清理，JAR 基线不变，Docker 不存在、无镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2072472fd49b7d651508673001587fc11b2412a4)。

## 2026-12-24 01:00（北京时间，Mac）· 盘点导出时看板仍显示旧库存

- [库存展示](scenarios/stock-display-out-of-order.md#sqlite-reader)之前未区分本机游标与跨机事件乱序。原例只检查显式事务，导出未读完仍可能保留快照。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5f76d2f7677cc811a23a8376b8cf62e75b6792c5) · [接入及输出](../labs/sqlite-inventory-cache-data-version/README.md#sqlite-reader)。
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4 WAL。共用连接仍读 4，专用连接读 8，关闭导出游标后两者一致。另验回滚、删除、补零和重连。重复运行和优化模式一致，原示例回归通过。未测多线程、文件替换或跨设备同步。
- Skill 格式和链接检查通过，67 场景、1728 条用例通过。按流程查找五个看板问题，另查合并运单号、报价暂停和抽奖记录。离线门店盘亏分摊仍无匹配。未安装或调用客户端。
- 测试进程已退出，临时数据库和测试目录已清理，未创建 Docker 资源。一次性检出待远端核实后清理。

## 2026-12-24 01:30（北京时间，Mac）· 同日先退款后付款时暂缓七日净指标

- [支付日报](scenarios/daily-sales-day-boundary.md#same-day-clock)的日粒度无法判断同日先后。新增按退款号定位的可选查询，避免时间异常时直接扣减买家。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1559dd5f863d72d20de8e655c025aa557135bdd4) · [命令和证据](../labs/duckdb-distinct-buyer-rollup/README.md#same-day-clock)。
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。早一微秒时保留毛买家 2 人并暂缓五项净指标，修正后净买家 1 人，次日复核 0 人。另验同刻、缺时刻、日期不符、读快照、缺封账、回滚和重开。原滚动与退款回归通过。未验证真实交易时钟和消息到达版本。
- Skill 格式、链接、67 场景与 1734 条标注用例通过。演练五个同日核对问题，抽查合并运单、报价暂停和抽奖记录。自动校准渠道时钟暂无实测。未安装或调用客户端。
- 测试进程已退出，临时数据库及依赖已清理，未创建 Docker 资源。一次性检出待推送确认后清理。

## 2026-12-24 02:00（北京时间，Mac）· 重跑运费对账不再沿用旧仓库档案

- [发货对账导出](scenarios/shipment-export-filter.md#warehouse-refresh)重跑时，原多对一校验能阻断右表重复，但同名旧列仍被读取，三笔总额正确却全部标错。改为重算两个专用输出列。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/37feb1ecb8e84dec146b394b28726d34325ebe1a) · [命令与核对](../labs/polars-shipment-join-cardinality/README.md#warehouse-refresh)。
- macOS 26.5 arm64、Python 3.13.7、Polars 2.2.0。真实 Parquet 重读，撤档、跨商家改名和补档后与原明细重建一致，三笔仍为 1330 分。重复档案阻断，修正重试成功。教程与三项回归通过。未验多写者发布和真实档案来源。
- Skill 格式、链接、67 场景和 1740 条标注用例通过。演练五个档案匹配问题，抽查运单、报价和抽奖。仅凭现名无法恢复历史，未安装或调用客户端。
- 进程已退出，临时文件和依赖已清理，未创建 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-24 02:00（北京时间）· 改址后读从库及旧事务快照

- 既有发货快照解决交运时选错地址，补充改址成功后详情读到旧值。对比主库回读、可信修订下限与有界 GTID 等待；真正交运仍独立核对。
- OpenAI 托管 Linux x86_64，同机两台真实 MySQL 8.0.46，PyMySQL 1.1.2，GTID 原生复制。I/O 收到修订 2 但应用暂停，等待返回 1，副本 A/1，主库返回 B/2；无法确认的新版本不返回旧值。恢复后等待返回 0，先前的可重复读事务仍看到 A/1；结束该事务后看到 B/2。未验真实地址、RDS 代理或故障切主。
- [运行和实测输出](../labs/mysql-shipment-replica/README.md) · [发货改址读方案](scenarios/shipment-address-snapshot.md#replica-revision-floor)。检测到 main 推进后安全跟进上游并复跑业务；Skill 格式、发现正反与 67 场景／1741 用例通过，无客户端调用。
- 双 MySQL 测试进程均已退出，测试数据库、发行包、认证文件和私有依赖已清理。Docker 不存在，无镜像，JAR 基线不变。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cea79e67a50c4c9c15abf0cc506a8af36d12ed27)。

## 2026-12-24 02:30（北京时间，Mac）· 跨日停机后补齐仓库对账

- [对账时效与缺报](scenarios/shipment-reconciliation-freshness.md#shift-recovery)需要按班确认业务结果，原实验只验证调度次数。新增[按到期班表补扫与回执核对](../labs/apscheduler-reconciliation-coalescing/README.md#shift-recovery)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/09d9c608f64f7bfe854cbffbfa4e0f60d27bfd9e)
- macOS 26.5 arm64、Python 3.13.7、APScheduler 3.11.3 与 SQLite 3.50.4。用固定班表模拟跨日积压，实际启动调度进程。第二条写失败后零残留，合并唤醒一次补三班，迟封后两个进程合计补一班，重启不重复。原两项调度回归通过。未验生产班表、断电和告警联调。
- Skill 格式、链接、67 场景及 1747 条标注用例通过。演练五个补扫问题，另查运费重算和同日退款。单凭调度次数不能还原丢失的票号。未安装或调用客户端。
- 测试进程组均已退出，临时库和依赖已清理，无 Docker 资源或 JAR 创建。一次性检出待推送核实后清理。

## 2026-12-24 03:00（北京时间）· 多消费组发货消息清理

- 现有租约案例覆盖单组消费者退役及裁剪补扫，补充同一事件由仓库和计费两组独立处理时的正文留存、确认和迁移。只在消费组事务提交后执行 ACKED，不能用一组 ACK 推断另组完成。
- OpenAI 托管 Linux x86_64，由官方源码构建 Redis 8.2.2，与 SQLite 3.55.0 实测：XACK+XDEL 使仓库 12 件、计费无消息；ACKED 首组返回 2 保留，计费提交后重领不再写，末组返回 1 后双方各 12 件。迟建组不会补得已删正文。未测试生产仓、Redis 持久化、集群或强停进程。
- [步骤、输出及替代方案](../labs/redis-stream-multi-group-cleanup/README.md) · [发货方案](scenarios/shipment-outbox-event.md#redis-all-groups-ack)。Skill 格式、发现正反和 67 场景／1748 用例通过，无客户端调用。
- 本轮 Redis 已退出，私有数据库、源码、构建文件和测试日志已清理。Docker 不存在、无镜像；JAR 基线不变。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/08876970112376bad2c6930ecfb35d5f6440e757)。

## 2026-12-24 03:00（北京时间，Mac）· 离线仓库重连时拒绝迟到价表

- [价格发布](scenarios/catalog-sku-price-publication.md#offline-release)原 LMDB 示例验证整版切换，但没有阻止旧包最后提交。新增[写事务内比较版本与同版明细](../labs/lmdb-warehouse-price-generation/README.md#offline-release)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7436b690f70282fcf61b2e3e5a3b287c02b4394b)
- macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36。两次完整执行和教程通过，另在 20 个新目录重复实测。缺件、重复、同版异价均未切换，v11 第二键冲突回滚第一键，v12 和 v13 双线程导入后重开读 v13。未验证动态目录、网络发布源、断电和整库回退。
- Skill 格式、链接、67 场景与 1754 条标注用例通过。按流程演练五个离线查价问题，另查运费重算和同日退款。仅凭旧库无法判断最新版本，未安装或调用客户端。
- 测试进程组已退出，临时源码、编译产物及数据库已清理，无 Docker 资源或 JAR 创建。一次性检出待远端确认后清理。

## 2026-12-24 03:30（北京时间，Mac）· 限品券改范围时不能把两份规则凑成一次优惠

- [限品券场景](scenarios/coupon-scoped-threshold.md#scoped-preview)原 TOML 示例只校验金额，漏项或非表还能绕过 ValueError 处理。新增[本机文件重载与预览](../labs/tomllib-coupon-cent-config/README.md#scoped-preview)，一次请求只用一版。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6ff2cec756ebc6a314ae988da02c00e6936274f4)
- macOS 26.5 arm64、Python 3.13.7。逐行重读误把 127 分算成合资格。并发换版后旧请求只计 28 分，新请求只计 99 分，各差 1 分。12 次错误更新和文件缺失保留旧版，更正为 99 分后可用。50 次重复、原金额回归及文档命令通过。未验多机、持久版本或数据库核销。
- Skill 格式、链接、67 场景及 1760 条标注用例通过。演练五个限品券问题，另查运费重算和同日退款。本地文件无法保证跨库同步核销。未安装或调用客户端。
- 测试进程已退出，临时配置和目录已清理，未创建 Docker 资源或 JAR。一次性检出待远端确认后清理。

## 2026-12-24 04:00（北京时间，Mac）· 商品页不能把库存应答缺字段显示成售罄

- [商品页库存](scenarios/inventory-read-availability.md#stock-reply)原 Core NATS 示例只核对固定库存 7。新增[明确零、缺货号和不可查的应答契约](../labs/nats-core-request-reply/README.md#stock-reply)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d42affee775b364daf4315a7ed304097418198d0)
- macOS 26.5 arm64、Go 1.24.2、nats.go 1.47.0、NATS Server 2.15.3。本机单节点实测 11 种异常应答均无数量。首个请求超时，第二个请求到达后先返回旧零，再回 7，调用端只取新 7。三次竞态检测、vet、原队列组及教程通过。库存为固定数据，未接真实库存库或前端。
- Skill 格式、链接、67 场景和 1766 条标注用例通过。演练五个库存问题，抽查运费重算和同日退款。应答地址不能保证跨区读到最新版本。未安装或调用客户端。
- 本轮服务和测试进程退出，发行包、编译产物及私有缓存已清理，无 Docker 资源或 JAR 创建。检出待远端确认后清理。

## 2026-12-24 04:00（北京时间）· RocketMQ 新组起点及既有位点

- 支付后通知或核账接入前检查实际首条事件，避免照 LAST／FIRST 名字误判。已知新 Topic 的队列末尾为 2，默认 Broker 下新 LAST 组仍看到 A、B、C，实验的在线范围只放行 C；新 FIRST 对账组读到 A、B、C。旧在线组保存位点 3 后改 FIRST，只续读 D，在线组位点到 4、对账组仍 3。
- OpenAI 托管 Linux x86_64，RocketMQ 5.3.4 NameServer/Broker、Java 21.0.13.1 Remoting；实测单 Topic、单队列、合成订单和业务候选列表，没有真实积分入库、阿里云 ONS、gRPC 或生产重置。前两次验收暴露假设和测试 JVM 退出问题，最终脚本退出 0。
- [命令、代码和输出](../labs/rocketmq-consumer-start/README.md) · [支付后积分场景](scenarios/paid-order-reward.md#rocketmq-first-offset)。保留并发上游 NATS 更改；Skill 格式、发现正反和 67 场景／1767 用例通过，无客户端调用。
- NameServer、Broker 与客户端结束；专用运行目录和发行包、其中 161 个 JAR 已清理，启动前 JAR 基线不变；Docker 不存在、无镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/462d9b4d30b89ed631bd8062d5c47adee3dafab0)。

## 2026-12-24 05:00（北京时间）· 文本运单的 JDBC 参数类型

- 发货导入已能保存完整的文本编号，补充查询端把文本当数字仍会串票的缺口。建议用 String/setString 与承运账户组合匹配，发现多行停止处理，不取第一条。
- OpenAI 托管 Linux x86_64，MySQL 8.0.46、Connector/J 8.4.0、OpenJDK 21.0.13.1。客户端模拟、服务端预处理两种模式对照，实际服务端执行计数已查。setLong 42 同时返回 000042 与 42，相邻长号也同时命中；setString 精确返回一票，另一账户同号隔离，不存在的号不返回。仅合成只读查询，未接 MyBatis 或实际发货接口。
- [接入、命令、输出](../labs/mysql-tracking-bind/README.md) · [发货导入场景](scenarios/shipment-file-import.md#mysql-tracking-text-binding)。Skill 格式、发现正反和 67 场景／1768 用例通过，无客户端调用。
- 私有 MySQL、JDBC 客户端和临时认证、数据库、依赖及每次下载的 JAR 均清理；原 JAR 基线未变，Docker 不存在、无镜像。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ab6ca718d503b4745f51d4f047bdc2d9b5a5843f)。

## 2026-12-24 05:00（北京时间，Mac）· 排行榜按不同分值选前三档

- [奖励名单](scenarios/leaderboard-award-cutoff.md#score-tiers)原来按第 K 人扩并列会漏掉分数档。新增[按全榜核对分值并确认资格](../labs/valkey-warehouse-leaderboard-ties/README.md#score-tiers)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b86ae8329be442ed90a22d4039a9864260162381)
- macOS 26.5 arm64、Python 3.13.7、Valkey 8.1.12 和 SQLite 3.50.4。本机联调前三个位置选三人，前三档选六人。预算五份、重复会员、未入围者改分或首席写入中断均未落账。双线程确认只留一份六席名单，删榜后用原审批仍可查回执。原资格与恢复回归通过。限全员参评小榜，未验外部发放。
- Skill 格式、链接、67 场景和 1774 条标注用例通过。演练五个分档问题，抽查运费重算和同日退款。分档外部钱包冲正无实证。未安装或调用客户端。
- 已回收服务、临时数据库、源码和构建目录，未创建 Docker 资源或 JAR。一次性检出待远端确认后清理。

## 2026-12-24 06:00（北京时间）· Connector/J 发货文件分批写入整份回滚

- 选题：已有 POI + MySQL 小表校验及 MyBatis-Plus + H2 分组刷新，本轮补 MySQL 驱动失败后实际留哪些票，区别批处理与事务提交。
- OpenAI 托管 Debian 13 x86_64，OpenJDK 21.0.13.1、Connector/J 8.4.0、MySQL 8.0.46 / InnoDB、CPython 3.12.16 / PyMySQL 1.1.2，TLS 回环；执行 `sh labs/mysql-shipment-jdbc-batch/verify.sh`，MySQL 包和 JDBC JAR 校验通过。
- B 命中已有主键。默认自动提交：第二组 `[-3, 1]`，独立连接看到 A、原 B、C；停止后续语句 `[]`、重写批处理 `[-3, -3]` 都留有先前提交的 A。单事务两种写法回滚后仅原 B，修正文件 A/D/C 提交后才一起对外可见。仅合成、已解析小表；未验证 POI、MyBatis、提交回包丢失或真实交运。
- `git diff --cached --check`、Skill 格式、项目发现有/无、67 场景和 1775 条目录模拟通过；未调用真实 Skill 客户端。两次运行的临时实例、TLS 与各一份 JAR 已由脚本清除，预下载一份 JAR 及安装临时目录另已删除，仓库 JAR 基线不变。Docker 不可用，无容器、镜像或全局清理，未触碰共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a8a834ac51659c0e0176b7417a9c22327b8a8d2d)。

## 2026-12-24 07:00（北京时间）· 发货异步日志状态快照

- 选题：近期主要是数据库与批导入，已有 Logback 队列丢弃和 MDC 嵌套实验，未实测同一条正文与结构化状态在异步输出时互相矛盾。
- OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、SLF4J 2.0.17、Logback 1.5.38。`sh labs/logback-async-key-values/verify.sh` 核验三个依赖后执行 Java。第一遍发现 LoggerContext 不是 AutoCloseable，改用 finally 停止；第二遍真实 AsyncAppender 与 PatternLayout 断言通过。
- 下游确定暂停后再改变对象和 MDC：反例正文 PENDING / 键值 SHIPPED；记录点取不可变值后两处均 PENDING，两条订单号都为 O42。仅本机内存输出，无交易、JSON 编码、生产收集、文件或交运实测。
- Skill 格式、发现正反和 68 场景 / 1776 目录模拟通过，未调用真实 Skill 客户端。两个尝试各自的三个 JAR 均由 trap 清除，未生成仓库 class/JAR，临时目录移除；Docker 不可用，无新镜像或容器，未操作共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/15fbf0d63094a3faef9334f5b7758aae575681ff)。

## 2026-12-24 08:00（北京时间）· NGINX 公开商品 CSV 压缩缓存

- 选题：已有 Caddy 预压缩内容不一致与 NGINX 缓存锁，本轮验证源站的两份表示内容一致，但共享代理缓存串编码的场景。
- OpenAI 托管 Debian 13 x86_64，真实 NGINX 1.28.0（使用官方源码临时编译）和 CPython 3.12.16 回环源站；`sh labs/nginx-catalog-cache-vary/verify.sh` 校验配置、运行请求和核对精确字节。
- 直连时 gzip 与原文均正确；缺 Vary 时先 gzip 后 identity 的暖缓存把 gzip 以 HTTP 200 交给原文客户端。两种源站响应都声明 `Vary: Accept-Encoding` 后，不论先 gzip 或先原文，均各自先 MISS 后 HIT，只回源一次，准确保留 SKU 000021、000038，合计 7 件。未联调 CDN、鉴权、范围请求和生产数据。
- Skill 格式、发现正反、69 场景与 1777 条目录模拟通过，未调用真实 Skill 客户端。停止本次 NGINX 与回环源站，删除缓存、编译源码、二进制与日志；无 JAR、Docker 或镜像改动，仓库 JAR 基线不变，未触碰共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3c20ed4944bcfe039681f2a3a382d398a49697c7)。

## 2026-12-24 08:00（北京时间，Mac）· 商品标题按字面搜索与导出

- [商品搜索](scenarios/product-title-search.md#literal-export)已有子串查询，但导出固定按短语匹配。同一批商品会混入 C# 教材或漏掉中文片段。现在两端能共用字面模式，默认保留原短语行为。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0f0cb9794f400eeafa82bbc3438eca63bc60b21a) · [命令和证据](../labs/sqlite-fts5-product-index/README.md#literal-export)。
- macOS 26.5 arm64、Python 3.13.7，SQLite 3.50.4 和 3.51.3 实测 C++ 从五条缩到两条，超限拒绝整份，改名后新旧批次分开。3.51.3 原版本、供稿方、切换和 WAL 导出回归通过。未验证跨机续传或大表性能。
- 合并远端新增场景后，Skill 格式、链接、69 场景和 1781 条标注用例通过。演练字面命中、中文漏行和超限拒绝，跨机续传无实证。另查运费重算和同日退款。未安装或调用客户端。
- 临时库、源码、编译目录和测试进程已清理，未创建 Docker 资源或 JAR。检出待推送核实后回收。

## 2026-12-24 09:00（北京时间）· RocketMQ 原消费组扩大 Tag

- 选题：同 Topic 的支付与补录标签属于实际业务分流。此前 FIRST/LAST 例只验启动和续读，本轮补已提交位点跨过被过滤事件后再扩大标签。
- OpenAI 托管 Debian 13 x86_64，OpenJDK 21.0.13.1、RocketMQ 5.3.4 真 NameServer、Broker 和 Remoting，单队列。官方包 SHA512 校验通过。`python3 -B labs/rocketmq-consumer-start/verify.py <解压目录> --tag-widen` 和不带选项的原 FIRST/LAST 回归均通过。
- 原组收到 A1/A2，Broker 进度为 3，已越过 B1 的位置 1；关闭全部旧实例再加 Tag，收到 B2/A3，进度 5。隔离只读组仍收到 B1/B2，原组不回退。全为合成事件，不写账本或发积分；未测云版 ONS/gRPC、混合订阅或多队列。
- `git diff --cached --check`、Skill 格式、发现正反与 69 场景 / 1782 条目录模拟通过；未调用实际 Skill 客户端。本轮两个试验实例、各自数据、日志和证书均已清理；删除官方测试包及 161 个 JAR。无 Docker 镜像或全局清理，仓库 JAR 基线不变，未触及共享依赖缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ca1c69572bc2c199ccf3f17a1f92f595a3f506bd)。

## 2026-12-24 09:00（北京时间，Mac）· 运费整数分原文核对

- [单票账单](scenarios/shipment-reconciliation-freshness.md#freight-cents)旧入口将 900.4 分读成 900，合计 2400 分照样通过。现在先查两侧表头、非空批和金额文本，再核对账户与运单。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/419cb2f376d2c81ce5c821d316ca07c317d6d8e6) · [命令和输出](../labs/duckdb-freight-positional-join/README.md#freight-cents)。
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.5.0，实际临时 CSV。拒绝七种金额、改列名、换序及双空批。更正后复算东仓 1500、西仓 900。普通与优化模式各通过新增 3 项、原逐票 2 项和费用行 7 项。未接承运商，未验证输入封存、实际金额单位和发布。
- 保留远端 RocketMQ 更新，重新检查 Skill 格式、链接、69 场景和 1786 条标注用例通过。演练小数分、单位列和空批，抽查运费重算及同日退款。未安装或调用客户端。
- 已清理临时 CSV、DuckDB 依赖与测试目录，未创建 Docker 资源或 JAR。一次性检出待远端确认后清理。

## 2026-12-24 09:30（北京时间，Mac）· 停领后拒绝另一位运营的旧稿

- [领券活动](scenarios/coupon-claim-quota.md#publish-review)原示例仅假定一个发布者。仅递增版号时，旧稿可以重新开放已停活动。新入口按审批版本更新，同时记录成功回执。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3a0150708ac37a01cdd0274cfda23e32f9474623) · [命令和输出](../labs/memcached-coupon-expiry/README.md#publish-review)。
- macOS 26.5 arm64、CPython 3.13.7、Memcached 1.6.46 和 SQLite 3.50.4 本机联调。阻塞提交回滚后无回执。停领 v2 拒绝旧稿和领取，重新审批开放 v3 后重试停领仅返回历史 v2，两份发布回执、一张 v3 券。协议、过期和领取回归及教程写端片段通过。限单机双连接受控交错，不含多主、真实审批系统或紧急停领优先。
- Skill 格式、链接和 69 场景 1790 条标注用例通过。演练旧稿、停领重试和提交繁忙，另查运费重算及同日退款。未安装或调用客户端。
- 本轮实例退出，已清理临时库、源码、编译和测试目录，未创建 Docker 资源或 JAR。一次性检出待远端确认后清理。

## 2026-12-24 10:00（北京时间，Mac）· 制单时区分截短后同名的仓库

- 原 ICU4J 示例保住字素，两个仓仍会同时显示「上海中心仓」。增加[制单前仓名选择](scenarios/shipment-label-title.md)，区分已签发文件下载和标题组装。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7118f8e6a32502165d71c7e31bec06fb6e2fb787) · [命令与输出](../labs/icu4j-shipment-label-byte-limit/README.md#warehouse-code)。
- macOS 26.5 arm64、OpenJDK 25+36、ICU4J 79.1。16 字节保留不同仓码，21 字节无法放入首个组合表情时拒绝整批，批准短名后恢复。倒序、重复码和损坏输入均核对。原前缀及 JDK 对照通过。未接承运商或打印设备。
- Skill 格式、链接、70 场景和 1794 条标注用例通过。演练同名、字节预算及首簇超限，实体打印无证据，抽查运费和退款。未安装或调用客户端。
- 已回收本轮校验过的 JAR 和测试目录，未创建 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-24 10:00（北京时间）· MySQL JSON 多值索引按 SPU 查券

- 选题：已有关系表及实付门槛示例，补有 JSON 范围表时如何按单个商品查候选，不把空名单误作全场券。
- OpenAI 托管 Debian 13 x86_64，MySQL 8.0.46 / InnoDB 与 CPython 3.12.16 / PyMySQL 1.1.2。`sh labs/mysql-coupon-scope/verify.sh --json-scope-index` 与不带选项的原回归通过。libaio 首次连接超时，换官方 Debian 镜像并校验相同包；畸形对象在索引转换阶段返回 1235，补断言后通过。
- 4096 背景券 + 5 样本；相邻大 SPU 分别得到 1/4/5 与 1/3，空限定不命中，明确全场券保留；字符串不匹配数字。六种坏形状写入拒绝，自然选中 by_spu。只验候选、约束和查询计划，不是压测、生产迁移、Java 驱动或核销验证。
- 发布前快进到 b93be14，保留上游面单标题变更；实测文件的暂存对象逐项不变，重新验证合并后的目录。`git diff --cached --check`、Skill 格式、发现正反及 70 场景 / 1795 条模拟通过；未调用真实客户端。试验实例、数据、安装件及临时文件已清理，无 JAR、Docker 或镜像改动，未操作共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3ba40adcdfb10bb01c82fff30b089eb8dfb27137)。

## 2026-12-24 10:30（北京时间，Mac）· 发货进程退出后在途与未分类请求

- [发货成功率](scenarios/shipment-success-ratio.md#worker-exit)原客户端示例直接调用库函数，无法核实主进程是否在异常退出时清理在途。本轮加入[双组实测](../labs/prometheus-python-multiprocess-workers/README.md#worker-exit)和[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/686e21d34b8669947fdf895286dec8716eb1c9c2)。
- macOS 26.5 arm64、CPython 3.13.7、Gunicorn 27.0.1、prometheus-client 0.23.1。首次运行遇控制套接字路径过长，关闭该测试不需要的控制套接字后复验三次。真实回环 HTTP 断连，主进程替换 Worker，无钩子在途 1，有钩子 0。三次开始、一次成功、一次失败，仍有一次待查。原双进程回归通过。测试函数代替实际发货，未运行 Prometheus 服务端。
- Skill 格式、链接、70 场景和 1799 条标注用例通过。演练在途不降、断连后满分和保留累计量，单票受理不能由指标判定。抽查运费和退款。未安装或调用客户端。
- 进程已退出，依赖、mmap 与测试目录已回收，未创建 Docker 资源或 JAR。一次性检出待远端确认后清理。

## 2026-12-24 11:00（北京时间）· SQLite 发货快照按请求固定版本

- 选题：已有备份与清单核对，本轮补正式切换发布指针时读连接仍拿旧版的边界，不替换正在使用的数据库文件。
- OpenAI 托管 Debian 13 x86_64、CPython 3.12.16 / SQLite 3.55.0。`python3 -B labs/sqlite-shipment-snapshot-switch/verify.py` 两次通过，真 SQLite 文件和独立只读连接。原请求在切指针后保持 7/000021+000042，新请求读 8/000021+000088；均 2 票 200 分。等量错单候选和旧版发布都拒绝，8 不变。仅单机单发布者；无 HTTP、真实交运、掉电 fsync 或文件回收实测。
- `git diff --cached --check`、Skill 格式、发现正反、70 场景和 1800 条目录模拟通过，未调用真实 Skill 客户端。两次合成快照、指针与临时目录均清除，无 JAR、Docker 或镜像改动，未触及共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e3f0edc1bae0876d705104b4a83e57b53fa935d4)。

## 2026-12-24 11:30（北京时间，Mac）· 分笔退款恢复时核对独立清单

- [分笔退款](scenarios/partial-refund-budget.md#split-identity)三行漏掉未决行时仍能返回两行，按现存明细筛选会误以为无需查单。增加独立审批核对，按行验证子号、件数和分额。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/46bd3aee9ebf16c8342a614bf7907d24fed186fa) · [命令和输出](../labs/h2-refund-pending-line/README.md#split-identity)。
- macOS 26.5 arm64、OpenJDK 25、H2 2.3.232 文件库。两次运行均拦下缺行与同额换绑，干净副本只查 r2，重复成功不再入账，原批成功 800 分、C2 占用 200 分。统一结算、分笔和强停重开回归通过。审批与回执为合成数据，未接支付渠道或在线迁移。
- Skill 格式、链接、70 场景与 1804 条标注用例通过。演练漏行、同额换绑与清单核对，缺原件自动补发无证据。另查运费和同日退款。未安装或调用客户端。
- 退出进程已核对，JAR、class、临时文件库与副本已清理，无 Docker 资源创建。一次性检出待远端确认后清理。

## 2026-12-24 12:00（北京时间，Mac）· 订单回执落盘确认不足时的重试

- 原 WAIT 对照缺业务检索入口和重连处理。[订单回执主副确认](scenarios/order-receipt-durability.md)区分复制与落盘，只对相同回执重新确认。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/429ce39e014e666729d4aade8f4c1b5d21ca0fd2) · [命令与证据](../labs/redis-receipt-aof-quorum/README.md#receipt-retry)。
- macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12 主副、redis-py 6.4.0。副本可读但落盘计数为 1、0，换启用 AOF 的副本后同值重试为 1、1。冲突与缺键不写。正常重启主节点后原值仍在，单机再次确认只有 1、0。原 WAIT 对照通过。合成回执，未验真实订单、掉电与切主。
- Skill 格式、链接、71 场景和 1808 条标注用例通过。演练副本可读、确认不足与缺键，跨区切主无证据。抽查运费与同日退款。未安装或调用客户端。
- 已回收进程、源码、编译目录、AOF、临时副本与客户端依赖，无 Docker 或 JAR 创建。一次性检出待远端确认后清理。

## 2026-12-24 12:00（北京时间）· JDK 导出强停后处理未启动任务

- 选题：已有有界线程池的提交拒绝例；本轮验证已受理、还在排队的导出任务在强制停机后为何仍等不到结果。
- OpenAI 托管 Debian 13 x86_64 / OpenJDK 21.0.13.1。`java labs/jdk-bounded-order-export/VerifyForcedStop.java` 和原 `Verify.java` 都通过，快进 89d8a26 后再次验证。
- 真线程池：A 已开始，B 入队；强停后 B 从未启动、池已终止、Future 仍超时。显式取消 B 后调用者得到取消；A 响应中断失败，区别于未启动。正常关停两单均完成。仅模拟业务，不验已运行任务中断外部 I/O、成品交付、持久任务及真实重启。
- 保留上游 Redis 回执改动，`git diff --cached --check`、Skill 格式、发现正反和 71 场景 / 1809 条目录模拟通过。未调用真实客户端。两个试验的线程池均终止，临时目录清除，无 class/JAR、Docker 或镜像变更，未触碰共享缓存。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8d1e9e1c1bcc45024ff735e7539b4cb87a94d2b4)。

## 2026-12-24 13:00（北京时间）· SQLite 报表打开前的回收竞争

- 选题：11:00 已验证打开的旧连接保持旧版，未覆盖选择版本到打开文件之间的窗口；本轮补回收协议和历史请求可用性。
- OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、SQLite 3.55.0。`python3 -B labs/sqlite-shipment-snapshot-switch/verify_retirement.py` 和原 `verify.py` 均通过。真 Linux flock、文件和 SQLite，独立文件描述符与线程。
- 不预约的读者选 7 后暂停，发布 8 并回收 7 后报 SQLITE_CANTOPEN。协议允许先发布 8，7 有预约时暂不回收；旧请求读 000021/000042，新请求读 000021/000088，同为 200 分。释放后回收 7，显式指定 7 返回不可用，不偷换 8。仅验证单机且协作调用，不测 HTTP、跨进程部署、保留政策、共享文件系统或掉电。
- Skill 格式、发现正反、71 场景 / 1810 条目录模拟通过，未调用真实客户端。临时 SQLite 文件、指针、锁文件和目录清除；未生成 JAR，没有 Docker/镜像变更或共享缓存清理。 [示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/df4d7303ff204106fe38d7559f92faadb6ce9061)。

## 2026-12-24 13:30（北京时间，Mac）· 发货与撤销共用运单号导致漏发

- [场景](scenarios/shipment-outbox-event.md#subject-collision)原有发布重试示例只用一个主题。新增跨主题对照，按确认序号找回实际存入的事件。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ee59666639d797d0ce4ecf04dba5f2082850ac58) · [命令和输出](../labs/nats-jetstream-publish-dedup/README.md#subject-collision)
- macOS 26.5 arm64、Go 1.24.2、nats.go 1.49.0、NATS Server 2.15.3 两次独立实测。共用运单号时撤销返回发货序号 1，改用独立事件 ID 补发并重试均为序号 2。窗口内外回归通过。未接数据库、下游或并发修复流程。
- Skill 格式与链接检查通过，目录校验覆盖 71 个场景、1814 条标注用例。按跨主题漏撤销、回执错序号和运单号误用检索均命中，缺凭证自动重做拦截无证据。抽查运费导出与退款统计，未安装或调用客户端。
- 测试进程已退出，流数据、发行包和独立 Go 缓存已清理。检出待远端确认后回收。

## 2026-12-24 14:00（北京时间，Mac）· 终端掉线后新监控仍显示在线

- 新增[仓库终端离线监控](scenarios/terminal-disconnect-status.md)。原遗嘱实验只看实时通知，补测晚订阅是否仍拿到旧值。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/00fe5b0a5192e6afbb26640bc7e06080062277c0) · [命令和输出](../labs/mosquitto-warehouse-last-will/README.md#late-monitor)
- macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22、Paho MQTT 2.1.0。原脚本回归通过，两次独立联调均复现实时离线、迟到订阅仍在线。保留遗嘱后均离线，正常停机先发布维护状态后两端均为维护。关闭本地 TCP，未测硬件、网络黑洞、快速重连或 broker 重启。
- Skill 格式及链接通过，目录校验覆盖 72 个场景、1818 条标注用例。重开监控、遗嘱与快照冲突、计划停机均命中，单份快照不能还原历史。未安装或调用客户端。
- 临时 broker、构建产物与隔离依赖已清理，检出待核实远端后回收。

## 2026-12-24 14:00（北京时间）｜发货表重发保留原件

- 选题：已有 Java 库存回执、HTTP 重试预算、发货表接收和入库教程，缺按同一批次重发时，客户端请求体是不是原表的验证。对照 [JDK 21 官方 API（含示例）](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpRequest.BodyPublishers.html) 和 [OpenJDK RequestPublishers 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.net.http/share/classes/jdk/internal/net/http/RequestPublishers.java)；新增组件反向入口、场景和 Skill 检索。
- 云端实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1，仓库根两次运行 `sh labs/jdk-http-shipment-upload-replay/verify.sh`，实际本地 HTTP/1.1。登记东仓 000042 两件后故意回 503，再显式发送同一请求：共用旧流发了 0 字节，重新开同名可写文件发了同为 41 字节的西仓 000088，两组均 409 且不覆盖；对固定原件重开流、固定字节数组各返回 200 和原回执，四组分别只登记一次。校验 72 个场景、1819 个标注检索用例，Skill 发现有无路径通过，未调用模型。
- 范围与清理：合成小 CSV、回环 HTTP、单进程内存回执；不涉及真实仓库、生产库、网络丢包、代理、JDK 自动重试、对象存储、XLSX 或并发。结束后清除本轮 CSV 和运行目录，停止本轮回环服务；JAR 清单与开始一致，Docker 不可用且未下载镜像，不碰共享缓存或用户电脑。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b949eee856f8f913d8f8f35ff4dc098a370e1ba8)。

## 2026-12-24 14:30（北京时间，Mac）· 月结重验混入旧物流回执

- [发货对账](scenarios/shipment-reconciliation-freshness.md#restore-overlay)核验代码按标签复用恢复目录。实测缺件快照能借用上次回执通过两份摘要，修复为每次独立恢复。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/35a2dd284b1d50600e817aab04e2fa1145bdcbb0) · [命令与证据](../labs/restic-freight-close-gate/README.md#restore-overlay)
- macOS 26.5 arm64、CPython 3.13.7、Restic 0.20.0。同步目录读取扩展属性失败，改用本机临时目录的合成数据。修复前新增用例失败，修复后重复验证缺件被拒、通过记录不变、完整重试成功。原拒读和历史恢复回归通过。未验云端或并发发布。
- Skill 格式与链接通过，72 个场景、1823 条标注用例。按摘要相同却缺件、旧回执混入和重验误封账均能找到脚本。缺少原件时不能靠摘要恢复回执。未安装或调用客户端。
- 临时仓库、恢复文件、发行包均已清理，检出核实远端后回收。

## 2026-12-24 15:00（北京时间，Mac）· 游客查价沿用会员档

- [盲盒列表](scenarios/box-list-price-view.md#legacy-quote-scope)已有分档合并，但无档入口会沿用上游地址中的会员参数或接受会员回包。现拒绝混用，分档入口覆盖重复参数。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2bc935b96f9468d68a5cff90e46d7a792efc08d9) · [命令与证据](../labs/go-singleflight-price/README.md#legacy-quote-scope)
- macOS 26.5 arm64、Go 1.24.2、x/sync v0.19.0。修复前回环 HTTP 实测误收会员 0 分，修复后预置档位不发请求，错档回包被拒，显式公开档返回 1050 分。竞态检测 10 次及 vet 通过，含并发合并与取消回归。未验证真实鉴权与代理。
- Skill 格式、链接和目录检查通过，覆盖 72 个场景、1827 条标注用例。按预置会员档、旧查价接口错档和重复档位均命中，不能按报价授予资格。未安装或调用客户端。
- 测试服务已退出，隔离的 Go 依赖与构建缓存已清理，检出待远端确认后回收。

## 2026-12-24 15:00（北京时间）｜支付通知键的字节上限

- 选题：已有区分大小写的字节键实测、运费 IGNORE 错额对照，缺字节键因 INSERT IGNORE 转成另一个合法通知号的业务回归。查阅 [MySQL 二进制字段](https://dev.mysql.com/doc/refman/8.0/en/binary-varbinary.html)、[INSERT 语法和示例](https://dev.mysql.com/doc/refman/8.0/en/insert.html)及 [8.0.46 字段源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/field.cc)。补组件入口、场景和 Skill 用例。
- 实测：托管 Debian 13 x86_64、CPython 3.12、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB，回环 TCP/TLS，`sh labs/mysql-notification-key-width/verify.sh`。严格会话下 INSERT IGNORE 把 9 字节键截成合法的 8 字节键（1265，插入 1 行），让后来合法通知变成 1062 警告且 0 行；库仍为 T-WRONG。普通严格 INSERT 对超宽报 1406 且空表；入口按字节拒绝，合法通知入箱 T-RIGHT，按完整键区分重投、异交易冲突和另一商户同号。72 个场景和 1828 个标注用例、两组发现控制通过，未调用模型。合入独立报价提交后重新校验目录，运行例程的三个对象哈希不变。
- 范围与清理：合成收件表，未联调真实渠道、验签、支付处理、JDBC、并发或历史迁移。临时实例停止，数据目录、下载和运行目录已删，JAR 基线未变，Docker 不可用且没有镜像，未动共享缓存或用户电脑。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/633cbff733bf4b657cbc49756c221bc3e0d1ef6a)。

## 2026-12-24 16:00（北京时间）｜Redis 预留余量和回执一起写

- 选题：已有领券同库事务和 Redis 购物车的异常警示，缺少优惠券预留 Lua 报错后读回实际余量、以及同号重试的可运行对照。查阅 [Lua 官方文档和示例](https://redis.io/docs/latest/develop/interact/programmability/eval-intro/)、[HSET](https://redis.io/docs/latest/commands/hset/) 和 [8.2.2 Lua 实现](https://github.com/redis/redis/blob/8.2.2/src/script_lua.c)。补 Redis 入口、领券场景和 Skill 检索。
- 实测：托管 Debian 13 x86_64、CPython 3.12，从官方发行包编译 Redis 8.2.2，两次执行 `sh labs/redis-coupon-single-write/verify.sh`，用回环 Redis 做真实故障对照。旧脚本两次 WRONGTYPE，余量 5→3→1，没写回执；写前校验加一次多字段 HSET 后，5→3，原号重试仍是 3，仅 R1=2。同号异量、余量不足、错类型、坏余量和不存在的活动键均不写。72 场景、1829 个检索用例和发现控制通过，未调用模型。
- 范围与清理：合成单节点串行预留，未测集群、持久化、切换、限领或真实发券；真实发券仍以 MySQL 同库事务为准。隔离进程停止，临时数据、Redis 下载和编译目录均已删除，JAR 基线未变，Docker 不可用且未下载镜像，未碰共享缓存或用户电脑。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a1eeeb19e306b278e577d55c139c63cbe202e049)。

## 2026-12-24 17:00（北京时间）｜北京时间月界和佣金来源完整性

- 选题：已有 JDK 固定出账日实验，明确未覆盖时区和结算截点。补月底关账的两个独立条件，区分写账事务与日历计算。查阅 [YearMonth 文档和示例](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/YearMonth.html)、[LocalDate](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/LocalDate.html) 及 [OpenJDK YearMonth 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/time/YearMonth.java)；补组件入口、佣金场景和 Skill 用例。
- 实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1，在 TZ=UTC 和 TZ=America/Los_Angeles 分别跑 `java labs/jdk-monthly-settlement-anchor/MonthClose.java`。显式北京时间的三月含 120 分首笔和 180 分末笔，边界 1ms 后就属于新的账期（恰好截止的 500 分只在四月）；时钟差 1ms、未知覆盖、覆盖差 1ms 均不放行。原 `SettlementSchedule.java` 回归通过；72 场景、1830 个检索用例与两组发现控制通过，未调用模型。
- 范围与清理：仅 JDK 计算、合成流水及注入的可信覆盖，不实测凭据生成、生产调度、MySQL 写库、迟到政策或发布。源码直接运行，不生成 JAR；本轮临时目录删除，JAR 基线不变，未下载镜像（Docker 不可用），不碰共享缓存或用户电脑。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/485a79198001531328da25389a2aeab5670e1dc1)。

## 2026-12-24 17:00（北京时间，Mac）· 组合支付两份明细同时漏掉零额行

- [订单行核价](scenarios/order-price-reconciliation.md#full-payment-lines)原来只查计划与分录是否一致。新增可选的逐笔全行检查，适用于每笔收款都必须列出本单所有商品行的约定。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/182ce89f50f354c8380f31323b7d986f37ea750d) · [命令和输出](../labs/pandas-effective-price-at-order/README.md#full-payment-lines)
- macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。普通与优化模式均复现 5 项合计对平，全行模式拒绝 5/6，补回零额通过，两单共 7 项。历史核价 1056 项检查通过。合成数据离线复核，未接真实支付或并发数据库。
- 保留并发佣金月结更新后重验 Skill 格式、链接及 72 个场景和 1834 条标注用例。双侧缺项、每笔全行和多单混批均命中，按金额还原准付商品范围无证据。未安装或调用客户端。
- 测试进程均已退出，隔离依赖和测试目录已清理。检出待远端确认后回收。

## 2026-12-24 18:00（北京时间，Mac）· 低价商品靠拼写容错命中却排最后

- [商品搜索](scenarios/product-title-search.md#strict-price-order)原例中两款都精确匹配。新增低价错拼款与同价商品，比较默认顺序和价格优先。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b3c7d6306e9fc92d0959c9856ab9f7fbc8780dde) · [命令和输出](../labs/meilisearch-storefront/README.md#strict-price-order)
- macOS 26.5 arm64、CPython 3.13.7、Meilisearch 1.58.0。原库存过滤回归通过，两次独立运行均见 3900 分商品由末位移至首位，同价 14900 分按货号排列。静态两页与整页一致，恢复原排名后顺序还原。未测并发调价和真实库存同步。
- Skill 格式及链接检查通过，目录含 72 个场景、1838 条标注用例。错拼低价排后、价格优先和同价货号三问均命中，凭标题还原售价无证据。未安装或调用客户端。
- 三个回环实例已退出，临时索引和发行包已清理。检出待远端确认后回收。

## 2026-12-24 18:30（北京时间，Mac）· 单份拣货配额缺仓和超限

- [仓区配额热更新](scenarios/warehouse-quota-reload.md#single-file-capacity)原解析器接受只写西仓或东仓填 80。新增单文件入口，按独立设备清单校验必填仓与上限。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1211ba2ff72dc430f0692b02afedc1063378e4d5) · [命令和输出](../labs/pyyaml-warehouse-quota/README.md#single-file-capacity)
- macOS 26.5 arm64、CPython 3.13.7、PyYAML 6.0.3。普通与优化模式各 13 项通过，含多文件回归。临时文件缺仓、超限时保留 12/30，修正后新请求取 9/21，旧引用不变。未测设备联动和多进程切换。
- Skill 格式、链接、72 个场景和 1842 条标注用例通过。误用全局值、漏仓与超限三问命中，自动停机无证据。未安装或调用客户端。
- 临时文件、隔离依赖与测试目录已清理，检出待远端确认后回收。

## 2026-12-24 19:00（北京时间，Mac）· 离线价库生效指针丢失

- [商品价格发布](scenarios/catalog-sku-price-publication.md#missing-active)旧导入器在 v13 明细仍在时接受了 v8。现在只在专用库为空时允许无指针初始化。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5cb50b5ecbb26a842a389da61fc268151f56a16e) · [命令和证据](../labs/lmdb-warehouse-price-generation/README.md#missing-active)
- macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36。修复前复现回退，修复后两轮均拒绝 v8 和 v14，按固定清单核价恢复 v13 后重开，旧包拒绝、同版重放、新版生效。快照、双写者及回滚回归通过。未验证中央审批或整库回档。
- Skill 格式与链接检查通过，72 个场景和 1846 条标注用例。明细仍在、误作新库、修复后重验均命中，无依据推断最新批准价未获支持。未安装或调用客户端。
- 测试库、程序和依赖源码已清理。检出待远端确认后回收。

## 2026-12-24 20:00（北京时间，Mac）· 全站新增按首笔品类对账

- 同一人可以贡献两次品类首次，不能直接相加。为[首次付费统计](scenarios/first-payment-cohort.md#first-product-tie)增加互斥拆分，保留跨品类并列待核。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f2a4c137e85cbeacea0945f7b1b30d4566fa3efa) · [命令与输出](../labs/duckdb-first-payment-scopes/README.md#first-product-tie)
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。独立跑两次并通过完整实验脚本。抽赏首付 2 人、商城首付 3 人，全站 3 人拆为抽赏、商城、待核各 1 人。补录、作废、旧批重读均对账。未接真实渠道或 BI。
- Skill 格式、链接、72 场景及 1850 条标注用例通过。演练同刻归属、互斥拆分与跨日补录，相同时间戳不足以证明真实先后。抽查运费与退款。未安装或调用客户端。
- 测试进程已退出，隔离依赖与临时目录已清理，未创建 Docker 资源。一次性检出待远端确认后回收。

## 2026-12-24 20:30（北京时间，Mac）· 发货表只填日期却计作零点

- [发货 Excel 导入](scenarios/shipment-file-import.md#dispatch-seconds)原先只检查解码类型，日期和零点可得到相同结果。按固定整秒模板预检，拒绝隐藏时间及解码后的小数秒。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bdf57c4f5767ad037ee7cc206e3ef124a17a9be2) · [运行与证据](../labs/openpyxl-warehouse-date-epoch/README.md#dispatch-seconds)
- macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。修复前误收 B2 至 B5，修复后两轮读回 1900 和 1904 工作簿都只接受 B6、B7。原日期系统、数字、公式及缺格回归通过。未接仓库或数据库，合规样式不能证明实际时间。
- Skill 格式、链接、72 场景和 1854 条标注用例通过。演练误算零点、隐藏秒与相差四年，缺凭据不能推断实际秒数。抽查运费与退款。未安装或调用客户端。
- 测试进程退出，临时工作簿及隔离依赖已清理，未创建 Docker 资源。一次性检出待远端确认后清理。

## 2026-12-24 22:30（北京时间，Mac）· 门店换库后库存仍显示旧数

- [库存看板](scenarios/stock-display-out-of-order.md#sqlite-stock-switch)原来仅在启动时解析链接。每轮识别目标，换库后重新只读查询，成功才切换缓存。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/5376dbbd1426e4747b9a30d23f2c4acafa511f0e) · [命令与证据](../labs/sqlite-inventory-cache-data-version/README.md#sqlite-stock-switch)
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。修复前换库仍显示 4，修复后两次均读到 0，断链与缺表报错，恢复到 9 并回切 4。原同库提交、回滚和导出游标回归通过。仅验本地独立文件名和单发布者，未验并发发布或防降版。
- Skill 格式、链接、72 场景和 1858 条标注用例通过。演练切库不刷新、断链和坏库恢复，未把并发防降版列为已验。抽查运费与退款。未安装或调用客户端。
- 测试进程退出，临时数据库、软链接与测试目录已清理，未创建 Docker 资源。检出待远端确认后回收。

## 2026-12-25 00:30（北京时间，Mac）· 佣金汇总与冲回丢分

- [佣金结算](scenarios/commission-settlement-replay.md#exact-credit-total)原例只保护逐笔计提。改为整数分汇总，整笔冲回精确取负。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a1c6c6f2c656e7e6e621a21dad5b466fb4fa0716) · [命令与输出](../labs/python-decimal-referral-credit/README.md#exact-credit-total)
- macOS 26.5 arm64、CPython 3.13.7。精度 2 下原合计为 1.2，修复后两次均为 1.24，冲回 1.23 余 0.01。负净额、1001 笔、非法金额拒绝、接入片段与原三项回归通过。仅验合成流水算术，未接财务账或审批。
- Skill 格式、链接、72 场景及 1862 条标注用例通过。月结、取负和负净额均命中，不能只凭月总额还原明细。抽查运费与退款。未安装或调用客户端。
- 测试进程已退出，临时目录已清理，未创建 Docker 资源。检出待远端确认后回收。

## 2026-12-25 01:30（北京时间，Mac）· 并列奖励跨页取全

- [排行榜奖励名单](scenarios/leaderboard-award-cutoff.md#paged-cutoff)原例一次取全。增加冻结榜预算预检和分页读取，同分跨页保留名次。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/50024de20b73542c9a364ef20aa736d9f38e9ad0) · [命令与证据](../labs/redis-award-cutoff-ties/README.md#paged-cutoff)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12。两次实测 107 人并列第五，预算 110 拦截，111 份取齐。每页 16 和 37 人结果一致。删除末位拒绝预览，恢复后重读一致。原封榜回归通过。仅验冻结榜预览，未验百人以上持久审批或真实发奖。
- Skill 格式、链接、72 场景及 1866 条标注用例通过。演练跨页、超预算、名次延续，动态榜只核人数无法保证一致。抽查运费与退款。未安装或调用客户端。
- 回环实例已退出，源码包、编译产物和测试目录已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 02:00（北京时间，Mac）· 并列入围 111 人的审批回执

- [分页名单](scenarios/leaderboard-award-cutoff.md#paged-approval)之前只能预览。新增独立审批记录，逐页比对封榜原件，按期次存一份决定。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ef1251b27eabc1d4efa3e17fea41339c0abe40d1) · [接入与输出](../labs/redis-award-cutoff-ties/README.md#paged-approval)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4。两次联调均拒绝缺席和落选者改分，两请求竞争只有一次确认。删榜后同请求可重放，更换预算被拒，读回 111 人一致。原封榜回归通过。未接真实授权、资格发布或钱包。
- Skill 格式、链接、72 场景与 1870 条标注用例通过。演练并发确认、删榜查回执、落选者改分，审批不证明到账。抽查运费与退款。未安装或调用客户端。
- 测试实例已退出，临时库、Redis 归档与构建目录已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 02:30（北京时间，Mac）· 资格发布中途退出后恢复

- [111 人并列名单](scenarios/leaderboard-award-cutoff.md#paged-publication)原先只存审批。现在凭期次与原请求号一并提交发布回执和全部席位。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2fac2faae8c43841cca7d3ee0eb829cd0c995bc7) · [运行与核对](../labs/redis-award-cutoff-ties/README.md#paged-publication)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4。两次核榜审批后删榜，发布进程在第 51 席退出，重开只有审批。两个连接恢复只提交一次，111 席逐一匹配。改名次不改人数也拒绝重放。原封榜回归通过。未验证整库回档或积分到账。
- Skill 格式、链接、72 场景与 1874 条标注用例通过。中断、并发恢复和名次错位均可检索，审批无法证明回档前是否发布。抽查运费与退款。未安装或调用客户端。
- 回环服务及子进程均退出，临时库、归档和构建目录已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 04:00（北京时间，Mac）· 111 人整批积分入账

- [分页奖励名单](scenarios/leaderboard-award-cutoff.md#paged-points)之前只发布资格。本轮新增固定积分授权和本地同库入账，旧资格不能自动发分。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/86c8af75114185f16ee4e4ac1b7d69cd753c7c4c) · [命令与证据](../labs/redis-award-cutoff-ties/README.md#paged-points)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4。两次联调均在第 57 笔强退后查到零流水，两个连接恢复只提交一次。逐人核对 111 人各 100 分，共 11100 分。删除流水及错名次重放被拒。原封榜回归通过。未接外部钱包、真实授权或消费系统。
- Skill 格式、链接、72 场景与 1878 条标注用例通过。演练同库发放、中断和旧资格拒发，未将本地入账当成第三方入账。抽查运费与退款。未安装或调用客户端。
- 进程均退出，临时库、Redis 归档和构建目录已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 04:30（北京时间，Mac）· 回源期间回拨导致促销价过期仍显示

- [限时公开价](scenarios/catalog-sku-price-publication.md#price-inflight-rollback)原例仅验证装入后回拨。将单调计时提前到 HTTP 请求前，限制回包后的可用寿命。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f6c8752b4a8338171bc55e0c068c306281f30b40) · [运行与证据](../labs/caffeine-public-price-negative-cache/README.md#price-inflight-rollback)
- macOS 26.5 arm64、OpenJDK 25+36、Caffeine 3.3.1、回环 HTTP。可控时钟复现旧实现误收过期价。修复后两次拒绝迟到金额与缺价，零元第 499 毫秒可读，500 毫秒未命中，回源恢复 1590 分。原回归通过。未改变系统时钟，未验请求前时钟偏差或多节点同步。
- Skill 格式、链接、72 场景和 1882 条标注用例通过。演练报价、缺价和零元寿命，未知起始偏差无法直接恢复。抽查运费与退款。未安装或调用客户端。
- 回环服务退出，临时 JAR 与测试目录已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 06:30（北京时间，Mac）· 运费明细已换版，版号却没变

- [运费封账](scenarios/shipment-reconciliation-freshness.md#freight-final-check)原例在更新版号前已核对明细，但版号触发器可能静默跳更或重新分摊。改为在最后一次写入后再核准整版。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6cf93da48075188c691f343695744b675842067b) · [运行与证据](../labs/sqlite-freight-rate-cardinality/README.md#freight-final-check)
- macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4 WAL。复现旧版号配新费用、总额仍为 1300 分但两票错分。修复后两次各 8 项通过，另一连接核对完整回滚、原批重试和同版重放。基础套价及清单 12 项回归通过。未验跨库和提交后的外部改账。
- Skill 格式、链接、72 场景与 1884 条标注用例通过。演练版号跳更和同额错分，抽查撤档与退款。未安装或调用客户端。
- 测试进程退出，临时文件库与目录已清理，无新增 Docker 资源。远端确认后回收检出。

## 2026-12-25 07:00（北京时间，Mac）· 按件退款时上一笔少记一分

- [按件退款核账](scenarios/partial-refund-budget.md#h2-refund-basis)原例只限制累计值范围，少记一分会让下笔多冻结一分。新申请在行锁内复核件数对应的累计分。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a71774c58d9d1d12fdc53270df6595892620af59) · [运行与证据](../labs/h2-refund-pending-line/README.md#refund-basis)
- macOS 26.5 arm64、OpenJDK 25+36、H2 2.3.232。复现累计 332 分导致 B 冻结 334 分。修复后两轮均拦住 332、334、666 分，第二连接核对无 B，恢复 333 分后重放，最终 3 件共 1000 分。零分退件、共享付款、整批、分笔与身份核对回归通过。错账仅注入单行，未联调真实支付或自动修账。
- Skill 格式、链接、72 场景及 1886 条标注用例通过。演练少记一分与意外零分，抽查撤档及退款统计。未安装或调用客户端。
- 测试进程退出，临时 H2 库、JAR、编译产物及测试目录已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 08:30（北京时间，Mac）· 库存消息重复字段导致误报售罄

- [库存展示](scenarios/stock-display-out-of-order.md#stock-json)原例虽校验件数类型和货号，实际接收了重复件数和重复货号。把检测放在原始 JSON 解析时，区分单条坏快照与多条合法事件乱序。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7734ac46816369fc0b2be010b5a0350d2239f081) · [命令与证据](../labs/jackson-stock-quantity-coercion/README.md#stock-json)
- macOS 26.5 arm64、OpenJDK 25+36、Jackson 3.3.0。修复前两种重复字段都可将库存从 7 改为 0。修复后两次运行各拒绝 12 种坏输入并保留 7 件，后续合法 0 件生效。仅 JVM 内更新，未接消息队列和缓存。
- Skill 格式、链接、72 场景和 1888 条标注用例通过。演练重复件数、重复货号，抽查撤档与退款统计。未安装或调用客户端。
- 测试进程退出，临时 JAR 和目录已清理，无新增 Docker 资源。远端确认后回收检出。

## 2026-12-25 09:30（北京时间，Mac）· 一笔错配回执卡住库存补扫

- [库存预留](scenarios/checkout-stock-reservation.md#held-skus)原来每页从首笔未结开始，首笔回执串货会反复中断。现在先隔离双方货号再分页，消费和补扫在写事务内重查。[修复提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b3087a356d7b9870dd06d5719b2f69897a6448e8) · [运行与证据](../labs/valkey-stream-stock-reclaim/README.md#held-skus)
- macOS 26.5 arm64、CPython 3.13.7、Valkey 8.1.12 与 SQLite 3.50.4 两次联调。页长 1 时绿款先扣，红款消息仍待确认。恢复已知回执后红蓝绿剩 4、6、6，待确认归零。另验数量错配和原单遗失，强停、裁剪、重投及竞争回归通过。限独立 SKU，未验自动修复和共享库存池。
- Skill 格式、链接、72 场景和 1890 条标注用例通过。演练首笔串货与孤立回执，抽查撤档和退款统计。未安装或调用客户端。
- 回环实例及进程已退出，源码包、编译产物与临时库已清理，无新增 Docker 资源。检出待远端确认后回收。

## 2026-12-25 11:00（北京时间，Mac）· 手持机新连接在线，旧遗嘱误报离线

- 接续[仓库终端监控](scenarios/terminal-disconnect-status.md#overlap)待办。两个 Client ID 交接时，固定主题会被旧遗嘱覆盖。改用独立代次主题供监控读取。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/739b531d6039f7e164006a28867770e9f4776666) · [命令与对照证据](../labs/mosquitto-warehouse-last-will/README.md#overlap)
- macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22 与 Paho 2.1.0 两次回环联调。旧连接断开后新订阅仍见当前代在线，当前代断开后实时和新订阅读到离线。原异常、维护与保留快照回归通过。代次预设，未验同 ID 会话恢复、授权或持久化重启。
- Skill 格式、链接、72 场景与 1892 条标注用例通过。演练旧遗嘱覆盖与新连接再掉线，抽查撤档和退款统计。未安装或调用客户端。
- 临时 broker 已退出，源码包、编译产物、隔离依赖与测试目录已清理。Docker 不可核查，未使用。远端确认后回收本轮检出。

## 2026-12-25 11:30（北京时间，Mac）· 扫码枪恢复会话后仍收到离线通知

- 接续[同一 Client ID 的短断恢复](scenarios/terminal-disconnect-status.md#resume)。两组都拿到会话恢复标志，监控收到的旧遗嘱却不同。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/73634545aecfd0bdb3f80efaec8b51bcf677b0d4) · [命令与证据](../labs/mosquitto-warehouse-last-will/README.md#resume)
- macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22 和 Paho MQTT 2.1.0 两次回环联调。3 秒延迟内恢复未见旧遗嘱，先收到遗嘱再恢复时上线快照更新，两组再次异常断开均收到新遗嘱。维护、快照和不同 ID 交接回归通过。未验网络黑洞、自动重连、外部派单或重启持久化。
- Skill 格式、链接、72 场景与 1894 条标注用例通过。演练短断抑制和会话恢复前已发遗嘱，抽查撤档和退款统计。未安装或调用客户端。
- 本轮 broker 均退出，源码包、编译产物与隔离依赖已清理。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 12:00（北京时间，Mac）· 售后终端恢复完整旧价库后能否开单

- [离线退货计价](scenarios/catalog-sku-price-publication.md#restored-quote)原有导入检查无法识别指针和明细一起回退。增加读事务内按独立批准版及逐项金额核对的入口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7e6e3e0950b023be94d8b4b6e24548e3e9adcfb8) · [命令与证据](../labs/lmdb-warehouse-price-generation/README.md#restored-quote)
- macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36 两次实测。打开 v9 真实备份，金额与 v14 相同仍拒绝，补发重开后通过。缺批准、同版错价、超前版本和缺行均停用。原双写竞争、缺指针和快照回归通过。批准清单为固定双货号测试输入，未接审批服务或中心退款。
- Skill 格式、链接、72 场景与 1896 条标注用例通过。演练整库回退与超前版本，抽查撤档和退款统计。未安装或调用客户端。
- 临时源码、编译产物、测试库及备份已清理，进程退出。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 13:00（北京时间，Mac）· 发货 CSV 整行漏传和等量串货

- [发货文件导入](scenarios/shipment-file-import.md#csv-line-manifest)中，原 Python 示例接受仅表头和整行截断的输入。补充独立清单核对和从业务问题直达示例的路径。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2d975275e45d2bcb10dda5f53c7cf9818b47c920) · [运行命令与证据](../labs/python-csv-shipment-schema-gate/README.md#line-check)
- macOS 26.5 arm64、CPython 3.13.7 两次实测，漏行、SKU 对调、件数重新分配等七类异常保留旧批，修正和换序重传均得到两行七件。原同名表头、行宽及重复明细回归通过。清单为固定输入，未接供应商、数据库和并发发布。
- Skill 格式及链接检查通过，72 个场景、1898 条标注用例通过。演练父单覆盖和总件数正确却串货，抽查运费撤档与退款统计。未安装或调用客户端。
- 测试进程均退出，临时目录已清理。Docker 未能核查，未使用。一次性检出待远端确认后清理。

## 2026-12-25 14:00（北京时间，Mac）· 扫码枪在遗嘱延迟内重连仍收到离线通知

- 接续[会话先到期](scenarios/terminal-disconnect-status.md#early-expiry)待办。原快慢两组都恢复了会话，这次让旧会话在延迟结束前失效。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/080312b44569befdce6d536b6195574728b361c1) · [命令与证据](../labs/mosquitto-warehouse-last-will/README.md#early-expiry)
- macOS 26.5 arm64、CPython 3.13.7、Mosquitto 2.0.22 与 Paho MQTT 2.1.0 两次回环联调。1 秒会话、10 秒遗嘱延迟，实时和迟到订阅先收到离线，同号在 10 秒内重连时会话标志为零，重报后双方看到在线。正常维护、代次交接与快慢重连回归通过。未验网络黑洞、重启或业务告警系统。
- Skill 格式和链接、72 场景与 1900 条标注用例通过。演练提前告警与会话标志为零，抽查运费撤档和退款。未安装或调用客户端。
- 本轮 broker 和测试进程均退出，临时源码、构建产物和依赖已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-25 15:00（北京时间，Mac）· 限品券重复勾选行误达标

- [限品券预览](scenarios/coupon-scoped-threshold.md#cart-line-id)原入口只拿商品和小计，15 分的行传两遍会通过 29 分门槛。新增按服务端行号核对的入口，保留已保证行唯一时的调用方式。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1e85ccc16658514e54baa9bb76dc49934e267d7d) · [命令与证据](../labs/tomllib-coupon-cent-config/README.md#cart-line-id)
- macOS 26.5 arm64、CPython 3.13.7 两次实测。同号原样重复、换商品、换金额和五种非法编号均拒绝。修正后单行 15 分不可用，独立两行及倒序重算 30 分可用。并发改版、配置恢复与整分回归通过。未接真实购物车和核销。
- Skill 格式、链接和 72 场景、1902 条标注用例通过。演练重复行与同价独立行，抽查运费撤档和退款。未安装或调用客户端。
- 测试进程已退出，本轮临时配置和测试目录已清理。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 15:30（北京时间，Mac）· 商品降价后筛价正常却搜不到标题

- [商品搜索](scenarios/product-title-search.md#price-document)原 Lucene 示例只替换价格字段，直接套用到有标题的索引会丢失词项。补充完整商品快照恢复与重放。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/daaa4451cbccd89f28a9aacb7548e3f0062a78cf) · [命令与结果](../labs/lucene-price-representation-update/README.md#title-repair)
- macOS 26.5 arm64、OpenJDK 25、Lucene 9.12.3。两次内存索引测试及文档命令通过。只更新排序列时筛价仍旧，替换时遗漏标题则搜不到 charger。完整重写和重放后，300 分以内只命中 000042。改名涨价后旧词消失。未验多写入者乱序与持久化恢复。
- Skill 格式、链接、72 场景、1904 条标注用例通过。演练调价丢标题与低价过滤不符，抽查运费撤档和退款。未安装或调用客户端。
- 测试进程均退出，临时 JAR 与测试目录已清理。Docker 未能核查，未使用。一次性检出待远端确认后清理。

## 2026-12-25 17:00（北京时间，Mac）· 跨日退款账日与时刻矛盾，七日净买家是否归零

- [七日净买家](scenarios/daily-sales-day-boundary.md#cross-day-clock)原时序核对只覆盖同日。新增可选跨日校验，按付款窗口和退款截止日定位受影响的结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ce77305245996fc4d34a5a1be2fc02c8dd081f62) · [命令与证据](../labs/duckdb-distinct-buyer-rollup/README.md#cross-day-clock)
- macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 文件库。7 日日末仍为 1，延长到 8 日复核时 r3 缺时刻或日期不符均暂缓净指标，毛实付不变。更正后为 0。回滚、只读重开、渠道统计、滚动和退款回归通过。未核验真实上游时钟。
- Skill 格式和链接、72 个场景、1906 条标注用例通过。演练跨日时间冲突和延长复核，抽查运费撤档及同日退款。未安装或调用客户端。
- 测试进程退出，临时数据库和依赖已清理。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 19:30（北京时间，Mac）· 跨仓发货扫码同刻续页与截止前漏票

- [扫码明细导出](scenarios/shipment-header-pagination.md#scan-cutoff)原实验只比较偏移，未覆盖同一瞬间的不同扫码及精度舍入。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b1733a58661d8219521f5ca0220f0987b5e6bd2b) · [命令与证据](../labs/h2-warehouse-scan-offset/README.md#scan-cutoff)
- macOS 26.5 arm64、OpenJDK 25、H2 2.5.252 两次独立内存库实测。时间单键续查跳过 B，默认精度把 C 舍入到截止点。纳秒列加事件号取回 A、B、C，重试仍得到 B，排除恰在截止点的 D。原跨时区读取回归通过。未验并发补录和下游交付。
- Skill 格式、链接、72 场景及 1908 条标注用例通过。演练同刻翻页和截止前漏票，抽查运费撤档及同日退款。未安装或调用客户端。
- 测试进程退出，临时 JAR 和测试目录已清理。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 20:00（北京时间，Mac）· 订单延长付款期限后旧回调仍在执行

- [未支付订单改期](scenarios/order-unpaid-timeout.md#revised-deadline)原 JDK 示例只在内存核对付款状态。增加真实数据库按版本、到期时间和状态关单并同步还库。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0936e8a5abcec6b279af91c9e8f9dd03fa772ed4) · [命令与结果](../labs/jdk-scheduler-replace-timeout/README.md#revised-deadline)
- macOS 26.5 arm64、OpenJDK 25、SQLite JDBC 3.50.3.0 与 SQLite 3.50.3 两次文件库联调。延期与旧版触发不关单，归还失败回滚到 OPEN/9，补扫、重复触发和重开库均为 CLOSED/10。迟到支付更新未覆盖关闭。原执行器回归通过。仅单机单商品，未验持续调度、跨机和渠道退款。
- Skill 格式、链接、72 场景和 1910 条标注用例通过。演练旧回调及库存失败补扫，抽查运费撤档与同日退款。未安装或调用客户端。
- 测试进程退出，临时 JAR、文件库和测试目录已清理。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 20:30（北京时间，Mac）· 未支付订单周期补扫遇到写锁

- 接续[单机订单补扫](scenarios/order-unpaid-timeout.md#busy-sweep)。原测试只扫一次，未验证写锁使周期任务停止后怎样恢复。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/abbca914c07a240ba288a5bcf6c195df5c8a56fc) · [运行与证据](../labs/jdk-scheduler-replace-timeout/README.md#busy-sweep)
- macOS 26.5 arm64、OpenJDK 25、SQLite JDBC 3.50.3.0 与 SQLite 3.50.3 两次文件库联调。独立连接持写锁，连续两次冲突后 Future 异常结束，保持 OPEN/9。重新登记后首次遇锁，释放后关单一次，再扫为空，重开 CLOSED/10。原改期、回滚和执行器回归通过。未验进程自动拉起、多单与外部告警。
- Skill 格式、链接、72 场景和 1912 条标注用例通过。演练补扫停止与释放锁后重试，抽查运费撤档和退款。未安装或调用客户端。
- 测试进程已退出，本轮临时 JAR、数据库和测试目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-25 21:00（北京时间，Mac）· 定向发券人数不变却换了会员

- [定向券候选](scenarios/coupon-claim-quota.md#approved-members)原入口能拒绝坏行，但不能发现整行遗漏或等量换人。新增可选的独立批准名单核对，成功前不输出任何会员号。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/99bd01cd74bd566b9bc9ec41c615b547ae78844d) · [命令与证据](../labs/roaring-bitmap-coupon-audience/README.md#approved-members)
- macOS 26.5 arm64、OpenJDK 25、RoaringBitmap 1.6.29，JUnit Console 1.12.2 两次运行模块 4 项测试通过。命令行错人时没有候选输出，纠正后按无符号顺序得到 12 和 18446744073709551615。另验整行遗漏、额外候选、重复批准、空集合及换序重算。未联调审批与真实发券。
- Skill 格式、链接、72 场景和 1914 条标注用例通过。演练同数换人与候选漏行，抽查运费撤档和同日退款。未安装或调用客户端。
- 进程已退出，测试清单、临时 JAR 和编译产物已清理。Docker 未能核查，未使用。检出待远端确认后回收。

## 2026-12-25 21:30（北京时间，Mac）· 商品页库存失效后两个任务同时回填

- [库存展示](scenarios/stock-display-out-of-order.md#refill-race)原示例停在 NOT_FOUND。本轮验证回填被拒时直接读回胜者，并说明旧快照先占空键的风险。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3640bd696fff7ba69a721680aa543be197adb315) · [运行与证据](../labs/memcached-cas-stock/README.md#refill-race)
- macOS 26.5 arm64、Python 3.13.7、Memcached 1.6.46，双连接固定顺序，两次启动均通过原 CAS 回归和两种回填顺序。8 先写时旧令牌被拒，9 先写时仍为 9，停止竞争后删除并重载恢复至 8。未联调 MySQL 或验证并发删除。
- Skill 格式与本地链接、72 场景和 1916 条标注用例通过。演练慢回填被拒和旧值先写，抽查运费撤档及同日退款。未安装或调用客户端。
- 已确认本轮进程退出，套接字、下载包及编译目录已清理。Docker 未能核查，未使用。一次性检出待远端确认后清理。

## 2026-12-25 22:00（北京时间，Mac）· 写入运单对账表失败时保留上版

- [发货对账导出](scenarios/shipment-export-filter.md#settlement-replace)旧示例只验证了转换错误。在子进程限制文件大小后复现写入失败删除原表，改为同目录暂存、按票核对后替换。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b240d063d1a1c1953a36e2a9e8de06cd5adc7e30) · [复现与验证](../labs/arrow-csv-settlement-parquet/README.md#settlement-replace)
- macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.4.4。原类型回归与完整脚本通过，系统拒写及注入金额互换后旧文件字节不变、合计 15.20，重跑两次均为 16.20。未验多写者、真实磁盘耗尽及对象存储。
- Skill 格式、本地链接、72 场景和 1918 条标注用例通过。演练旧表丢失和错票，抽查库存回填及同日退款。未安装或调用客户端。
- 进程已退出，临时依赖、Parquet 与测试目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-25 22:30（北京时间，Mac）· 仓库积压不能把异常值当作空队列

- [常驻 Worker 积压](scenarios/shipment-reconciliation-freshness.md#queue-depth)只有缺失规则时仍会放过负数和重复上报。新增可展示数量与异常标记，保留原告警。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/81be24c114f4bc804c8ed430079dc2a2ea8aab12) · [命令与证据](../labs/prometheus-warehouse-missing-metric/README.md#queue-depth)
- macOS 26.5 arm64、Python 3.13.7、Prometheus 3.16.0。实抓两个本机合成端点，A 依次为零、负数、小数、NaN、正无穷、重复零、缺失和恢复，B 始终为 5。测试副本每秒求值，原两分钟告警仅用 promtool 回归。未接真实队列或通知。
- Skill 格式、本地链接、72 场景和 1920 条标注用例通过。演练负数和重复零，抽查库存回填及同日退款。未安装或调用客户端。
- 进程已退出，临时 TSDB、发布包、测试目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-25 23:00（北京时间，Mac）· 分笔退款迁移后漏查未决子单

- [分笔退款迁移](scenarios/partial-refund-budget.md#split-cutover)只核申请时，未决变失败且占位被清空仍可通过。新增停写点状态比对。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ffe0afc2a2dbf3d2327d74c2ef55fe7216fbef5f) · [命令与证据](../labs/h2-refund-pending-line/README.md#split-cutover)
- macOS 26.5 arm64、OpenJDK 25、H2 2.3.232。文件库复现空待查名单，两轮 identity 均拒绝错误副本和入账后的旧快照。干净副本只查 r2，重放无新增入账。batch、split、split-crash 回归通过。状态快照和回执为合成输入，未联调迁移平台或支付渠道。
- Skill 格式与本地链接、72 场景和 1922 条标注用例通过。演练状态误改、旧快照验收，抽查库存回填及同日退款。未安装或调用客户端。
- 进程已退出，临时 H2 库、JAR、编译目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-25 23:30（北京时间，Mac）· 对账时一班待复核，其他仓先出账

- [按班隔离](scenarios/shipment-reconciliation-freshness.md#shift-review)解决整批重试时其他独立班次也无法出账的问题，默认仍整批提交。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/0716eadb9c5acce0a693fef375cf42a412af8b41) · [命令与结果](../labs/apscheduler-reconciliation-coalescing/README.md#shift-review)
- macOS 26.5 arm64、Python 3.13.7、APScheduler 3.11.3、SQLite 3.50.4。两轮均验证西仓被拒、东仓和北仓先出账、解除后只补西仓。未知错误整批回滚。原跨进程重启与两项调度测试通过。触发器模拟复核，未接真实审批或通知。
- Skill 格式与本地链接、72 场景和 1924 条标注用例通过。演练一班待审及任务成功仍缺回执，抽查库存回填与同日退款。未安装或调用客户端。
- 进程已退出，隔离依赖及临时库已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 00:00（北京时间，Mac）· 面单截短后名字只剩占位符

- [制单仓名](scenarios/shipment-label-title.md#name-content)在 10 字节预算下可只剩仓码和零宽空格。新增截短后的名称内容检查，换用获批短名恢复。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1284595dbc1d04ab6950db39d606e9a1c17cd06f) · [命令与证据](../labs/icu4j-shipment-label-byte-limit/README.md#name-content)
- macOS 26.5 arm64、OpenJDK 25、ICU4J 79.1。旧版放行 U+200B、U+00A0、U+3164，修改后两次均拒绝纯占位前缀，保留组合图标、重音与 007。原前缀及 JDK 对照回归通过。仅验字段，未测承运商和打印机。
- Skill 格式与本地链接、72 场景和 1926 条标注用例通过。演练只剩仓码和零宽空格，抽查库存回填与同日退款。未安装或调用客户端。
- 进程已退出，临时 JAR 和复现目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 01:30（北京时间，Mac）· 商品标题加权后仍命中描述

- [只搜标题](scenarios/product-title-search.md#title-scope)需要限定词项字段，原示例只调权重。补充商品改名后旧搜索器和描述命中的对照。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7a288d060fd71a3316ac54623310e40527c106d4) · [命令与证据](../labs/tantivy-product-relevance/README.md#title-scope)
- macOS 26.5 arm64、Python 3.13.7、Tantivy 0.27.0。两次独立建索引，改名与重放后旧搜索器查标题 steel 仍为 1，新搜索器为 0，双字段为 2。原排序和高亮回归通过。只验单个 ASCII 字母数字词，未测中文分词或并发写入。
- Skill 格式与本地链接、72 场景和 1928 条标注用例通过。演练描述误命中及旧搜索器，抽查库存回填和同日退款。未安装或调用客户端。
- 进程已退出，隔离依赖和临时索引已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 02:00（北京时间，Mac）· 游客查价收到两个档位

- [列表报价](scenarios/box-list-price-view.md#quote-body)只解第一份对象或接受重复字段会误报零元。改为检查顶层键、档位和响应结尾，再共享结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a818346c7ec1bd099a03a9121d34f2e48652ee7a) · [命令与证据](../labs/go-singleflight-price/README.md#quote-body)
- macOS 26.5 arm64、Go 1.24.2、x/sync v0.19.0。回环 HTTP 六种异常原本都返回 0 分，修改后全部拒绝，重查得到 1050 分。全模块竞态检测十轮及 vet 通过。未对接生产鉴权或代理。
- Skill 格式与本地链接、72 场景和 1930 条标注用例通过。演练双档位及多对象报价，抽查库存回填和同日退款。未安装或调用客户端。
- 进程已退出，本轮独立 Go 依赖和构建目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 03:00（北京时间，Mac）· 分仓实收部分缺失时不能报零

- [实收覆盖](scenarios/shipment-reconciliation-freshness.md#fee-coverage)原示例只提示部分金额不能作整仓合计。新增按仓判断和未归仓拦截，分开小计和正式金额。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3d09b452b17461889a2efdfb0ea1a6dd3dec203b) · [命令与输出](../labs/pandas-warehouse-coverage/README.md#fee-coverage)
- macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3。两次实测西仓已知小计为零而正式金额留空，补齐后 125 分，另验未归仓、空批、换序及正负越界。仅合成内存数据，未接真实看板或发布库。
- Skill 格式与本地链接、72 场景和 1932 条标注用例通过。演练零元与缺值并存、未归仓金额，抽查库存回填及同日退款。未安装或调用客户端。
- 进程已退出，隔离依赖及临时测试目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 04:30（北京时间，Mac）· 运单修改请求重复字段

- [运单编辑](scenarios/shipment-header-pagination.md#patch-keys)中，直接解析会采纳最后一个自提开关。改为先拒绝重名，再提取显式修改，补齐场景与组件反查。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1b7721b8949636a8a0b7df2af6680f4f7b60c871) · [命令和实测输出](../labs/pydantic-shipment-field-patch/README.md#patch-keys)
- macOS 26.5 arm64、Python 3.13.7、Pydantic 2.13.4。隔离安装后两次运行，四种重复键均拒绝，修正重放保留备注，原有四个坏请求及缺省、关闭、清空回归通过。仅内存记录，未接网关或数据库。
- Skill 格式、本地链接、72 场景和 1934 条用例通过。演练自提重复和备注漏传，抽查库存回填及退款。未安装或调用客户端。
- 测试进程已退出，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 05:00（北京时间，Mac）· 首付人数相同也需要查名单变化

- [首付新增](scenarios/first-payment-cohort.md#first-changes)按日合计无法识别两人互换品类。新增逐人比对两批首日和归属，区间任一侧命中就返回两侧。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8386c9e316090293dbb171fea1b7b65099b011fe) · [命令与证据](../labs/duckdb-first-payment-scopes/README.md#first-changes)
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。两次执行差异断言及整套 verify.sh 通过。验出等量互换、跨月移出、作废后消失、新增并列及旧版重读。仅本地合成数据，未接审批或 BI。
- Skill 格式与链接检查、72 场景和 1936 条标注用例通过。演练人数不变和十二月移出，抽查库存回填与同日退款。未安装或调用客户端。
- 进程已退出，测试库、隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 06:00（北京时间，Mac）· 限时购物车改量版本校验

- [购物车改量](scenarios/cart-hold-quantity.md#revision-limit)原 WATCH 示例把布尔 True 认成 1，实测把 1 件改成 9 件。修复请求及存量检查，按同目录 Lua 的上限停止改量。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d6bb2c49d51916327335fd5c6c59a4f51f3e027f) · [运行与输出](../labs/redis-cart-hold-identity/README.md#revision-limit)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.2、redis-py 5.2.1。两次回环验证六种非法版本与六种坏值，WATCH 和 Lua 到顶后均保留 2 件和原绝对期限。回归跨 SKU、同 SKU 冲突和换预留。未验真实库存、主从或集群。
- Skill 格式与链接、72 场景及 1938 条用例通过。演练布尔版本与版本到顶，抽查库存回填和同日退款。未安装或调用客户端。
- 三次启动的回环实例均已退出，隔离依赖、源码包和编译目录已清理。Docker 无法核查，未使用。检出待远端确认后清理。

## 2026-12-26 06:30（北京时间，Mac）· 海外仓出库时间预检

- [发货文件导入](scenarios/shipment-file-import.md#dispatch-zone)原示例固定北京时区。复用月台预约的时区校验，处理纽约仓发货回拨和跳时。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/2b67484de5c6aa6864136e1d9abaf9ad129bf77f) · [命令与输出](../labs/openpyxl-warehouse-date-epoch/README.md#dispatch-zone)
- macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。两次生成并读取 1900 和 1904 系统 XLSX，回拨时相同的钟表读数按两种偏移换算得 05:30 与 06:30 UTC。不存在、歧义未解、偏移矛盾均拒绝。回归北京仓和预约用例。偏移为测试数据，未接真实仓库或入库。
- Skill 格式与链接、72 场景及 1940 条标注用例通过。演练出库时刻重复和跳时，抽查库存回填及同日退款。未安装或调用客户端。
- 进程退出，隔离依赖和临时工作簿已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 07:00（北京时间，Mac）· 类目移到同名专区时复核商品

- [类目发布](scenarios/catalog-category-approval.md#same-label-move)原逻辑允许祖先换号后空清单发布。改为比对完整编号链，即使保留原叶子也核对受影响商品及版本。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bb823ce6d7900aa20d64fe3acb39d0941db1377d) · [命令与证据](../labs/sqlite-category-path-audit/README.md#same-label-move)
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。先复现漏批，再两次验证少列、多列和旧版本均回滚，审批后鞋 v4、服饰 v2、腰带 v1，重开重放不变。路径审计、争写、进程退出恢复回归通过。未验真实授权、跨库或继承规则。
- Skill 格式和链接、72 场景及 1942 条用例通过。演练同名移树和原叶保留，抽查库存回填及同日退款。未安装或调用客户端。
- 进程退出，临时数据库及目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 08:00（北京时间，Mac）· 商品列表换价库后复用相同版号

- [批量查价](scenarios/catalog-sku-price-publication.md#price-generation)只用版号，切库时复现 A=4900、B=7200 的混价。缓存键与加锁复核均加入库代次。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/29655b3efcd2b0751cce9dbc94d7b3e329d933d2) · [命令与证据](../labs/caffeine-bulk-product-prices/README.md#price-generation)
- macOS 26.5 arm64、OpenJDK 25、JUnit Console 1.12.2、Caffeine 3.3.1、H2 2.5.252。两次各 9 项通过，同版切换两个内存库，旧缓存全命中及部分命中都得到 6900、7200 分。回归争锁、回滚、撤价和失败重试。未验外部代次分配或灾备恢复。
- Skill 格式与链接、72 场景及 1944 条标注用例通过。演练同版换库与补价时切库，抽查库存回填及同日退款。未安装或调用客户端。
- 进程退出，临时 JAR、编译产物与测试目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 08:30（北京时间，Mac）· 发货费用小数位不一致

- [发货对账](scenarios/shipment-reconciliation-freshness.md#fee-decimal)原例只验同一契约。实际三位写两位读把 138.400 读成 1384.00，新增读取前双端契约校验。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d5074dd02744b47167c83abcaeba0bf711302492) · [命令与证据](../labs/avro-shipment-fee-decimal/README.md#fee-decimal)
- macOS 26.5 arm64、OpenJDK 25、JUnit Console 1.12.2、Avro 1.12.2。两次各三项通过。拒绝精度和小数位变化、非人民币、空白单号及尾随字节，修正读回 138.40。仅真实编解码，未接消息系统、注册中心或账本。
- Skill 格式与链接、72 场景及 1946 条标注用例通过。演练十倍差额与运费小数位变更，抽查库存回填及同日退款。未安装或调用客户端。
- 进程退出，临时 JAR、编译产物与测试目录已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 09:00（北京时间，Mac）· 库存字典轮换后补放旧消息

- [库存展示](scenarios/stock-display-out-of-order.md#dictionary-replay)原字典实验仅验证压缩与解码。新增本地看板消费入口，按仓库和 SKU 的业务版本裁决补放。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/29da5efaf38051621c6d028551e2d0249a997a75) · [命令与证据](../labs/zstd-stock-event-dictionary/README.md#dictionary-replay)
- macOS 26.5 arm64、Python 3.13.7、Zstandard 1.5.7、SQLite 3.50.4。两次验证无基线、字典缺失与错配、重开后第 41 版无法覆盖第 42 版下架、重复与冲突。争锁后重试旧字典的第 43 版成功，另仓不变。回归 48 条压缩样本。未接消息系统和字典分发服务。
- Skill 格式与链接、72 场景及 1948 条用例通过。演练补放旧消息和旧字典传新库存，抽查库存回填与同日退款。未安装或调用客户端。
- 进程已退出，临时训练样本、字典和数据库已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 09:30（北京时间，Mac）· 两张限品券的适用商品重叠

- [限品券报价](scenarios/coupon-scoped-threshold.md#overlapping-coupons)原例只处理单券和全单优惠。新增固定顺序逐券验门槛，保留每步每行的分摊。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/09148fe13df83cad577c285e51df881d155d38fb) · [命令与输出](../labs/go-decimal-invoice-discount/README.md#overlapping-coupons)
- macOS 26.5 arm64、Go 1.24.2、shopspring/decimal v1.6.0。两次执行模块测试，首券分 26 和 25 分，次券基数 75 分，门槛改成 76 或交换券序都拒绝。行换序不影响结果，重复券、超额和原单券回归通过。只验报价，未验多券并发核销。
- Skill 格式与链接、72 场景及 1950 条标注用例通过。演练范围重叠和更换用券顺序，抽查库存回填及同日退款。未安装或调用客户端。
- 测试进程退出，隔离 Go 模块和构建缓存已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 10:00（北京时间，Mac）· 多券建单争抢第二张券

- 接续[限品券试算](scenarios/coupon-scoped-threshold.md#overlapping-coupons)，把 Go 的逐行结果交给 SQLite，在[单库建单](scenarios/coupon-scoped-threshold.md#coupon-atomic)时一并核销。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/34a63438d724f6ec22ddc286ad56ce5a0146164a) · [命令与证据](../labs/go-decimal-invoice-discount/README.md#coupon-atomic)
- macOS 26.5 arm64、Go 1.24.2、shopspring/decimal 1.6.0、Python 3.13.7、SQLite 3.50.4。原报价回归和两次双连接联调通过。AB 占锁时 CB 遇忙，重试因 B 已用而回滚 C，重开后仅一单，原号仍返回 1029 分。未验动态过期、支付和跨库核销。
- Skill 格式与链接、72 场景及 1952 条标注用例通过。演练第二券失败和原号重试，抽查库存回填及同日退款。未安装或调用客户端。
- 进程已退出，独立 Go 缓存、报价文件和临时数据库已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 10:30（北京时间，Mac）· 离线退货价库映射满后重发

- 原回档实验未覆盖导入时容量耗尽。新增[映射满后恢复计价](scenarios/catalog-sku-price-publication.md#map-full)，核对失败包无残留、旧版可读且不能替新版计价。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d21e82d06614f2d6ca2d8a8816424f7b38fc6d96) · [命令与输出](../labs/lmdb-warehouse-price-generation/README.md#map-full)
- macOS 26.5 arm64、Apple clang 21.0.0、LMDB 0.9.36。两次写到 v695 报 MDB_MAP_FULL，v694 完整。排空事务扩至 4 MiB，重发、重复投递和重开核价通过。含快照、竞争、缺指针与回档回归。未验多进程扩容、磁盘耗尽和掉电。
- Skill 格式、链接及 72 场景、1954 条标注用例通过。演练映射满退货及扩容重发，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，已清理临时价库、编译产物和 LMDB 源码副本。Docker 未能核查，未使用。独立检出待推送核实后清理。

## 2026-12-26 11:00（北京时间，Mac）· 运费周报少一个仓

- [周报查询](../labs/polars-shipment-weekly/README.md#weekly-warehouse)自动推断仓号为整数，导致总额正确却串仓。改为扫描时保留文本，补上[发货对账入口](scenarios/shipment-reconciliation-freshness.md#weekly-warehouse)与[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/576491586279b2cda938c8626e428e0ee835cc91)。
- macOS 26.5 arm64、Python 3.13.7、Polars 2.2.0。修复前复现 3 单 800 分并为一仓，修复后 01 仓 2 单 350 分、1 仓 1 单 450 分。两轮含重复查询、周界与扫描计划回归。未验重叠批次去重与并发发布。
- Skill 格式和链接、72 场景与 1956 条标注用例通过。演练仓号合并及跨文件分周，抽查库存回填与同日退款。未安装或调用客户端。
- 已退出测试进程，清理临时 CSV 与隔离依赖。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 12:00（北京时间，Mac）· 发货周报重导后运费多算

- 分仓正确仍可能重复计票。补上[重叠批次验票](scenarios/shipment-reconciliation-freshness.md#weekly-overlap)，在筛状态和时间前检查同票矛盾。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6badf4be95223f6536e3932523da4d86bf3b77a2) · [命令和输出](../labs/polars-shipment-weekly/README.md#weekly-overlap)
- macOS 26.5 arm64、Python 3.13.7、Polars 2.2.0。两轮四项通过，3 行 750 分还原为 2 单 450 分。换仓、变价、取消与跨周冲突均拦截，修正换序后重算一致。原分仓与周界、扫描计划和教程调用通过。限单商家一票一行，未验并发发布。
- Skill 格式、链接、72 场景与 1958 条标注用例通过。演练重叠导出与取消冲突，抽查库存回填和同日退款。未安装或调用客户端。
- 已退出测试进程，清理临时 CSV、隔离依赖及上轮空目录。Docker 未能核查，未使用。独立检出待远端确认后清理。

## 2026-12-26 13:30（北京时间，Mac）· 发货导出取消等待后限制写盘并发

- 直接弃等会放走名额，旧线程仍在写。新增[后台持有配额](scenarios/shipment-export-filter.md#export-worker)和重连复用路径。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b35f2e5c95e0e38e673aec87d34bfe610ea24487) · [命令和证据](../labs/anyio-export-thread-limit/README.md#export-worker)
- macOS 26.5 arm64、CPython 3.13.7、AnyIO 4.14.2、asyncio。原默认等待与弃等回归峰值 1 和 2。两轮后台任务峰值均为 1，同键只写一次，满额拒绝，文件冲突保留旧内容，下一份写入成功。未接 HTTP 或跨进程存储。
- Skill 格式、链接、72 场景及 1960 条标注用例通过。演练导出取消与重连，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程已退出，临时文件与独立依赖已清理。Docker 未能核查，未使用。独立检出待远端确认后清理。

## 2026-12-26 14:30（北京时间，Mac）· 库存查询收到重复 Retry-After

- 旧例只取首值，零秒在前时忽略后续三十秒。[库存读取](scenarios/inventory-read-availability.md#ambiguous-retry)改为先核对全部值。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/7e1851538eafe5d9c8aa501cb9bd596edad8db8f) · [命令与证据](../labs/jdk-http-retry-after-budget/README.md#ambiguous-retry)
- macOS 26.5 arm64、OpenJDK 25+36，真实回环复现 429 后立即二次请求。修复后两轮四例均仅一次，保留 429 或 503。预算、单个日期、POST 及报价时钟偏差回归通过。库存用例记录等待计划，未接真实网关和库存系统。
- Skill 格式与链接、72 场景和 1962 条标注用例通过。演练重复字段和合并秒数，抽查库存回填及同日退款。未安装或调用客户端。
- 已关闭回环服务，测试进程退出，临时编译产物已清理。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 15:00（北京时间，Mac）· 支付日报漏金额仍出账

- 旧查询计入空金额行却忽略其金额。为[支付日报](scenarios/daily-sales-day-boundary.md#payment-null)增加分批预检。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4bea61f5aacda1c6515903dde9c63e1cb1569b8a) · [命令和输出](../labs/arrow-duckdb-payment-day/README.md#payment-null)
- macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1 和 DuckDB 1.5.0。旧查询复现两笔仅 700 分。两轮联调及独立脚本通过，空时间、错型与第 65537 行空金额均被拒，重发后两个时区会话均为两笔 1700 分。含零分及原跨日回归，未验完整性清单和并发换档。
- Skill 格式、链接、72 场景及 1964 条标注用例通过。演练实收缺额与付款时间缺失，抽查库存回填与同日退款。未安装或调用客户端。
- 进程退出，已清理隔离依赖与临时 Parquet。Docker 未能核查，未使用。检出待核实推送后清理。

## 2026-12-26 15:30（北京时间，Mac）· 支付日报等额漏单与重单

- 缺值检查不能识别漏一笔又重复一笔。新增[独立清单逐笔核对](scenarios/daily-sales-day-boundary.md#payment-manifest)，按支付号、时刻和分双向比较次数。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d9d6c485218d91e4e9fe0a1205ae99f38b0d23d5) · [命令与输出](../labs/arrow-duckdb-payment-day/README.md#payment-manifest)
- macOS 26.5 arm64、Python 3.13.7、PyArrow 26.0.1、DuckDB 1.5.0。两轮联调与脚本均通过，汇总仍为两笔 1000 分时查到缺一多一。额外重放、时间和金额变动均拦截，重发后两次一致。含缺值与跨日回归。未验真实渠道清单及并发发布。
- Skill 格式、链接、72 场景与 1966 条标注用例通过。演练等额漏重与错单，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，隔离依赖和 Parquet 已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-26 16:30（北京时间，Mac）· 排行榜第三档部分到账后续发

- 既有分档只验资格。接通封榜、审批、发布及[每人固定积分发放](scenarios/leaderboard-award-cutoff.md#tier-wallet)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cbe636f2dc8c6436b2b1626e44968a089c3e005a) · [命令与证据](../labs/valkey-warehouse-leaderboard-ties/README.md#tier-wallet)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2。两轮联调与独立脚本通过。删除冻结键后从封账恢复，提交 400 分后进程退出，拒绝改档，原案只补 200 分，重试零新增。原固定席位、并列、名册及先达规则回归通过。未验各档不同金额或外部发奖。
- Skill 格式与链接、72 场景和 1968 条标注用例通过。演练部分到账与改档重试，抽查库存回填及同日退款。未安装或调用客户端。
- 临时服务已停止，已清理源码、JAR、二进制、驱动及测试库。Docker 未能核查，未使用。检出待远端确认后清理。

## 2026-12-26 18:00（北京时间，Mac）· 并列获奖按档计分和预算核对

- 既有每人固定奖励无法表达各档单价。新增[分档积分](scenarios/leaderboard-award-cutoff.md#graded-wallet)并把单价和总额上限纳入审批。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ebb833d1e8209579dccc4e4d80705e53707366ea) · [核对命令与证据](../labs/valkey-warehouse-leaderboard-ties/README.md#graded-wallet)
- macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、SQLite 3.50.4、PostgreSQL 17.8、psycopg 3.3.2。两轮及独立脚本通过。1099 分预算拒发，1100 分预算下已付 800 后退出，同总额换价被拒，原案补足 300，重试零新增。含固定积分和原规则回归，未验共用积分池及外部发放。
- Skill 格式与链接、72 场景和 1970 条标注用例通过。演练并列第一和同总额改价，抽查库存回填和同日退款。未安装或调用客户端。
- 回环实例已停止，源码、JAR、驱动、二进制及测试库已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-26 18:30（北京时间，Mac）· 月台 XML 清单尾空格重复计件

- 旧版必填属性仍接受空号与尾空格。修复[月台清单](scenarios/shipment-file-import.md#dock-xml)的标识检查。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/69691175f712ec1f5464e3597880228e22c2db6f) · [命令和输出](../labs/lxml-dock-manifest-keys/README.md#identity)
- macOS 26.5 arm64、Python 3.13.7、lxml 6.1.1、libxml2 2.14.6。修复前同票重复计成 7 件。修复后两轮拒绝九份异常标识，旧东仓 1 件保留。三项键与引用回归、同仓前导零区分及正确重交通过。未验数据库或跨批防重。
- Skill 格式与链接、72 场景和 1972 条标注用例通过。演练尾空格与空运单，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程已退出，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-26 20:30（北京时间，Mac）· 佣金按单截分报错与大额付款计提异常

- [佣金计提](scenarios/commission-settlement-replay.md#credit-defaults)原先只指定精度，仍受进程默认异常策略和指数范围影响。复现 1.99 元抛 Inexact、100000.00 元算出 NaN 后固定计算环境。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4ab8937224348a380c479b38a10239b0f41d6fa0) · [运行命令与证据](../labs/python-decimal-referral-credit/README.md#credit-defaults)
- macOS 26.5 arm64、CPython 3.13.7 decimal。三项单测通过，两轮分别计提 0.01 和 1000.00 元，另验上限、全额冲回和 1001 笔汇总。只验固定合同本地计算，未接数据库或支付渠道。
- Skill 格式和链接、72 场景与 1974 条标注用例通过。按小单截分异常和大单非有限值检索，抽查库存回填及同日退款。未安装或调用客户端。
- 测试进程已退出，独立测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-26 21:30（北京时间，Mac）· 商品改名已提交，导出仍见旧标题

- 列表未读完时，即使 in_transaction 为假也可能复用旧快照。新增[独立只读连接导出](scenarios/product-title-search.md#fresh-export)，保留原列表进度。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/9f46f236dea02f554feeab207782edbbc97b54e3) · [命令与输出](../labs/sqlite-fts5-product-index/README.md#fresh-export)
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4 FTS5 与 WAL。两轮旧连接命中 101/102/103，新连接命中 100/101/103/104。超限拒绝、未提交删除不可见、回滚重试、列表结束后检查点及原有分页与字面匹配通过。未测线上连接池和跨机副本。
- Skill 格式、链接、72 场景及 1976 条标注用例通过。演练改名导出旧标题及翻页漏新商品，抽查库存回填、同日退款。未安装或调用客户端。
- 测试进程已退出，临时数据库和测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-26 22:00（北京时间，Mac）· 仓库 YAML 配额误读

- 旧版将带标签的映射误读成仓库名或额度，设备上限检查仍能通过。新增[标量节点校验](scenarios/warehouse-quota-reload.md#quota-scalar)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/342f5129e7c528f93545a8b53f2367e25da8e5ae) · [复现与回归](../labs/pyyaml-warehouse-quota/README.md#quota-scalar)
- macOS 26.5 arm64、Python 3.13.7、PyYAML 6.0.3。旧版误收东仓 12，修复后两轮各 14 项测试通过。三种错误结构被拒，保留 2/1，正确重交后为 9/1。覆盖文件重载与请求快照，未验 etcd 或实际设备。
- Skill 格式和链接、72 场景与 1978 条标注用例通过。演练额度和仓库名误读，抽查库存回填及同日退款。未安装或调用客户端。
- 测试进程已退出，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-26 23:00（北京时间，Mac）· 订单核价误用晚到报价

- 旧版截掉第十位小数，把晚到 0.1 纳秒的报价提前到下单时。补上[原始时间检查](scenarios/order-price-reconciliation.md#raw-clock)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1df2ea1abcfdf1b068943355cca61f4eb0bd95f2) · [命令与输出](../labs/pandas-effective-price-at-order/README.md#raw-clock)
- macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。两轮拒绝六种异常输入，晚到 1 纳秒时下单价 1190 分、复核价 1290 分，同刻接受新价。原七个脚本通过，未接线上报价或调账。
- Skill 格式与链接、72 场景和 1980 条标注用例通过。演练亚纳秒晚到与缺日期，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程已退出，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 00:00（北京时间，Mac）· 配送合单漏掉半径内运单

- 旧 H3 邻格示例缺少查全方案。新增[配送合单半径筛选](scenarios/shipment-dispatch-radius.md)，比较一圈初筛和完整快照逐单测距。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4cda55f19777c0cf63ac0885ced3f9d1ec50d45f) · [命令和输出](../labs/h3-shipment-neighborhood/README.md#complete-radius)
- macOS 26.5 arm64、Python 3.13.7、H3 Python 4.5.1、Core 4.5.0。实测 0.644895 公里相隔两步，一圈漏掉，全量命中。两轮各四项和独立调用通过，覆盖等距、冲突、去重和重试。合成坐标，未测路网或并发领取。
- Skill 格式与链接、73 场景和 1982 条标注用例通过。演练半径查全与邻格漏单，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程已退出，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 00:30（北京时间，Mac）· 两名配送员领取重叠合单

- 半径筛选无法防止重复领取。新增[整批条件领取与回执重试](scenarios/shipment-dispatch-radius.md#batch-claim)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b8f55c36b734f524dc1dda2d5956ab5c225421de) · [命令和输出](../labs/h3-shipment-neighborhood/README.md#batch-claim)
- macOS 26.5 arm64、Python 3.13.7、H3 Python 4.5.1、Core 4.5.0、SQLite 3.50.4。两轮及另 20 次双连接竞争均仅一方领走两单，另一方完整回滚。验证重连重试、过期版本、距离复查、刷新后领取及原筛选。未验跨机、外部通知和改派。
- Skill 格式和链接、73 场景与 1984 条标注用例通过。演练重叠批次和领取回复丢失，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，隔离依赖和临时数据库已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 01:00（北京时间，Mac）· 卖家标题卡号丢零仍挂价

- 266 与 0266 不同，但相似度仍达 94.118。为末尾固定卡号的渠道新增[原文核对](scenarios/card-grade-return.md#title-number)，自由标题保持原策略。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1225157127753bca4ca319e07397e831197dc20c) · [命令与结果](../labs/rapidfuzz-card-catalog-gate/README.md#title-number)
- macOS 26.5 arm64、Go 1.24.2、Python 3.13.7、RapidFuzz 3.14.7。两轮本机 HTTP 回环，六种异常标题均暂停整页，修正和重放各两笔。另验 480 种排列与冲突标签。未接真实市场或数据库。
- Skill 格式和链接、73 场景及 1986 条标注用例通过。演练标题尾号与高分误挂价，抽查库存回填和同日退款。未安装或调用客户端。
- 回环服务和测试进程已退出，隔离依赖、二进制和独立构建缓存已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 02:00（北京时间，Mac）· 扫码回执入列前校验

- 复现单号与时间尾换行通过、重复键被覆盖。新增[扫码回执场景](scenarios/shipment-scan-admission.md)和原始 JSON 校验入口。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/3cd51d6a8f757b6d3dcebbbdff9dc3b74163ef26) · [命令和输出](../labs/jsonschema-shipment-timestamp/README.md#raw-scan)
- macOS 26.5 arm64、Python 3.13.7、jsonschema 4.26.0、rfc3339-validator 0.1.4。两轮分别拦住六种字段空白、六种重复键、破损 JSON 和空根值。修正后仅入列一条，原时间和类型回归通过。屏蔽时间模块退出 2。只验进程内列表，未接扫码枪与消息队列。
- Skill 格式和链接、74 场景与 1988 条标注用例通过。演练单号尾换行和时间重复，抽查库存回填和同日退款。未安装或调用客户端。
- 进程已退出，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 02:30（北京时间，Mac）· 扫码回执重传与同票复扫

- 内存列表不能跨重启判重，按运单号又会吞掉复扫。新增[按来源和事件号去重](scenarios/shipment-scan-admission.md#scan-replay)，扫码和待发键同事务。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/36059177f762e0358d4f49594923d4db2a19c47c) · [运行与结果](../labs/jsonschema-shipment-timestamp/README.md#scan-replay)
- macOS 26.5 arm64、Python 3.13.7、jsonschema 4.26.0、rfc3339-validator 0.1.4、SQLite 3.50.4。两轮及额外 20 次双连接竞争均只写一笔。待发写失败两表仍各 1 条，恢复重试及独立来源复扫后各 3 条。原格式回归通过，未接真实设备或消息代理。
- Skill 格式和链接、74 场景与 1990 条标注用例通过。演练同票复扫和待发失败，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，临时数据库和隔离依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 03:00（北京时间，Mac）· 扫码事件重发与报表重投

- 收件库有待发键，尚缺代理重投后的业务核对。补上[扫码报表消费去重](scenarios/shipment-scan-admission.md#scan-relay)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/f4aef961ce7e3bfb95661383fab287a2d13240df) · [命令和输出](../labs/jsonschema-shipment-timestamp/README.md#scan-relay)
- macOS 26.5 arm64、Python 3.13.7、jsonschema 4.26.0、SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1。两轮真实回环均为两次扫码、三条流消息、四次交付、两行报表。跳过本地删除和首次 ACK，未杀进程。原收件与格式回归通过。未验多机或真实设备。
- Skill 格式和链接、74 场景及 1992 条标注用例通过。演练发布后未清待发与消费未确认，抽查库存回填和同日退款。未安装或调用客户端。
- 两个本机代理均已停止，临时库、流文件、发行包和隔离依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 03:30（北京时间，Mac）· 扫码坏消息阻塞报表

- 上轮验证正常重投，本轮补上[异常隔离和恢复](scenarios/shipment-scan-admission.md#scan-quarantine)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/4eea04668fa94a742ebf1fad20c244d21100b696) · [命令和输出](../labs/jsonschema-shipment-timestamp/README.md#scan-quarantine)
- macOS 26.5 arm64、Python 3.13.7、jsonschema 4.26.0、SQLite 3.50.4、NATS Server 2.11.8、nats-py 2.13.1。两轮均验证隔离写失败后未确认、坏消息三次交付只存一份、冲突另存且后续事件计入。格式、收件竞争与重发回归通过。未验人工纠正及多机。
- Skill 格式和链接、74 场景及 1994 条标注用例通过。演练坏消息阻塞和同键异单，抽查库存回填和同日退款。未安装或调用客户端。
- 两个本机 NATS 进程均已停止，临时库、流文件、发行包和隔离依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 04:30（北京时间，Mac）· 消息服务重启后核实扫码枪在线状态

- 之前只验运行期间的遗嘱和重连，补上[持久快照恢复和当前探活](scenarios/terminal-disconnect-status.md#restart)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/653478002029bd686d2c4b1576fe63c1f3731acb) · [命令和输出](../labs/mosquitto-warehouse-last-will/README.md#restart)
- macOS 26.5 arm64、Python 3.13.7、Mosquitto 2.0.22、Paho MQTT 2.1.0。两次重启均恢复旧 online，匹配本次回复才确认在线，旧回复与重复消息无效。过期用已过截止值验证。保留遗嘱、维护、代次交接和会话恢复回归通过。未接真实设备或集群。
- Skill 格式和链接、74 场景及 1996 条标注用例通过。演练重启后误在线及过期探活，抽查库存回填和同日退款。未安装或调用客户端。
- 本轮代理进程均已退出，临时数据、源码、构建和依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 05:30（北京时间，Mac）· 按历史口径复算充值

- 既有统计固定业务码，补上[两版分类对同一批流水的影响](scenarios/wallet-event-codes.md#revision)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a93f12416dae7c24fc51bd727fda640db0e21301) · [命令和输出](../labs/mysql-wallet-event-codes/README.md#revision)
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.3。两次文件库重开后旧版 CNY 500、新版 600、待核 30，USD 20 单列。缺行、换码及重复键回滚，重试、同版冲突、租户和账户隔离回归通过。只复用合成明细，未联调 MySQL 或审批系统。
- Skill 格式和链接、74 场景及 1998 条标注用例通过。演练按旧口径复算及分类缺行，抽查库存回填和同日退款。未安装或调用客户端。
- 临时数据库及隔离依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 06:00（北京时间，Mac）· 钱包复算前核对历史明细

- 旧口径复算依赖输入固定，增加[等额换单与核对后改账验证](scenarios/wallet-event-codes.md#frozen)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6dfae746b511eb7e64d9e2bf2913382025909e04) · [命令和输出](../labs/mysql-wallet-event-codes/README.md#frozen)
- macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.3、Parquet。两轮均拦截等额换单、分类变化和错账户。另一连接提交 777 后本次仍读 500，下一次及重开均拒绝，恢复副本后读 500。原分类回归通过，未验上游封账或审批。
- Skill 格式和链接、74 场景及 2000 条标注用例通过。演练等额换单和核对后改账，抽查库存回填和同日退款。未安装或调用客户端。
- 临时数据库、Parquet 及隔离依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 08:30（北京时间，Mac）· 公开商品 CSV 修复后仍串编码

- 原对照只从冷缓存开始。补上[旧缓存切换和回退](scenarios/public-catalog-cache-encoding.md#rollout)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c7733d1591fe507d213b22674b15fb09d1462037) · [命令和输出](../labs/nginx-catalog-cache-vary/README.md#rollout)
- macOS 26.5 arm64、CPython 3.13.7、NGINX 1.28.0。补 Vary 后重启仍错，切新键正确，回退复发。初测发现恢复新键后仍会回源，改为逐次核对编码、正文、回源和最终命中。两次完整重跑均为两个 SKU 共 7 件，原双向预热回归通过。未验 CDN。
- Skill 格式与链接、74 场景及 2002 条标注用例通过。演练补头未生效和回滚复发，抽查库存回填与同日退款。未安装或调用客户端。
- 回环代理与源站已退出，临时源码、构建和缓存已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 09:00（北京时间，Mac）· 商品 CSV 临时绕过缓存读写

- 暂关缓存原先缺少恢复验证。补上[停写、绕读和同时启用的对照](scenarios/public-catalog-cache-encoding.md#emergency)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ae74d88546b7288213be5f0e8a4034fe4e2a694c) · [命令和输出](../labs/nginx-catalog-cache-vary/README.md#emergency)
- macOS 26.5 arm64、CPython 3.13.7、NGINX 1.28.0。两次完整运行均验证单独停写仍命中旧 gzip，单独绕读仍写入，同时开启四次均回源且正文正确。撤掉开关旧错误复现。双向预热和旧键切换回归通过。未验 CDN 或高峰容量。
- Skill 格式与链接、74 场景及 2004 条标注用例通过。演练停写仍命中和绕读仍写入，抽查库存回填与同日退款。未安装或调用客户端。
- 回环代理与源站均退出，临时源码、构建和缓存已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 10:00（北京时间，Mac）· 核对面单渲染后的二维码

- 原下载只验小文本，补上[单页面单二维码核对](scenarios/shipment-label-download.md#qr)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/32c10ef9b050074759168b7094c754d08549b891) · [命令和输出](../labs/jdk-http-label-body-budget/README.md#qr)
- macOS 26.5 arm64、OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3。两次独立运行均通过正确票重读，拒绝同号旧版、错包裹、前导零丢失、空白、双码和双页。JDK 小文件下载回归通过。合成 PDF，未联调文本队列、承运渠道或打印设备。
- Skill 格式与链接、74 场景及 2006 条标注用例通过。演练二维码旧版和同页双码，抽查库存回填与同日退款。未安装或调用客户端。
- 回环服务已退出，临时 JAR、编译输出和测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 10:30（北京时间，Mac）· 面单下载验码再入队

- 上轮只验文件渲染，本轮打通[HTTP 下载、二维码核对和 H2 入队](scenarios/shipment-label-download.md#qr-queue)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8a1d35181e2bdc224e1380b0531d7cb9ace9b0f5) · [命令和输出](../labs/jdk-http-label-body-budget/README.md#qr-queue)
- macOS 26.5 arm64、OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3、H2 2.4.240。两次联调均拒绝摘要正确但码错的文件与迟到旧版。正确票下载两次，重开仅有一行 READY 且字节一致。独立验码、文本领取与强停恢复回归通过。仅回环合成小 PDF，未接打印设备或真实渠道。
- Skill 格式与链接、74 场景及 2008 条标注用例通过。演练错码入队与验码后换版，抽查库存回填与同日退款。未安装或调用客户端。
- 回环服务退出，临时数据库、JAR、编译输出和测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 11:00（北京时间，Mac）· 领取前复验存量面单

- 下载验码覆盖不了旧入口已写入的任务。补上[工位领取前的存量复验](scenarios/shipment-label-download.md#qr-claim)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/31662632557fe015988fdd9d529c2cc4d5d04249) · [命令和输出](../labs/jdk-http-label-body-budget/README.md#qr-claim)
- macOS 26.5 arm64、OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3、H2 2.4.240。两次联调均在验码后换版时拒绝交付，旧入口写入的错码仍待核查，新签发文件首次交付后重试无正文。下载、文本竞争和强停恢复回归通过。未接打印机或真实渠道。
- Skill 格式与链接、74 场景及 2010 条标注用例通过。演练存量错码和领取中换版，抽查库存回填与同日退款。未安装或调用客户端。
- 回环服务已退出，临时数据库、JAR 和编译输出已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 11:30（北京时间，Mac）· 发货日志只修状态字段仍有错参

- 现有内存布局看不出参数变化，补上[JSON 文件对照](scenarios/shipment-async-log-state.md#json-file)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ad2de650858025f2019f41897c184eed04c949a8) · [命令和输出](../labs/logback-async-key-values/README.md#json-file)
- macOS 26.5 arm64、OpenJDK 25、Logback 1.5.38、SLF4J 2.0.17、Python 3.13.7。两次实测只改键值时正文和状态均为 PENDING，参数却是 SHIPPED，两处共用快照后全部一致。布局回归通过，未接远程采集或真实交运。
- Skill 格式和链接、74 场景及 2012 条标注用例通过。演练发货正文与参数矛盾和只修字段，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程已退出，临时 JSONL 和 JAR 已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 13:00（北京时间，Mac）· 发货日志轮转后只剩一条

- 单文件实验无法区分归档与缺行，新增[固定窗口排查](scenarios/shipment-async-log-state.md#window)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/fff798c37f3733461c91de0f56ec82d52731ac4d) · [命令和输出](../labs/logback-async-key-values/README.md#window)
- macOS 26.5 arm64、OpenJDK 25、Logback 1.5.38、SLF4J 2.0.17、Python 3.13.7。两次实测每次轮转两次，活动文件一条、归档两条，与普通文件逐条一致。文本和 JSON 回归通过，未验采集重放、窗口淘汰或崩溃恢复。
- Skill 格式和链接、74 场景及 2014 条标注用例通过。演练发货缺行和归档合并，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程已退出，临时 JSONL、归档和 JAR 已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 14:00（北京时间，Mac）· 券包清空导致重复加载

- 既有 Python 页面实验未覆盖同步监听重入，新增[券包客户端](scenarios/coupon-wallet-expiry.md#client-stop)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/cae651e2596ad99ae7ada8ea5ef775e3991f2641) · [命令和输出](../labs/mysql-coupon-wallet-expiry/README.md#client-stop)
- macOS 26.5 arm64、Node.js 22.16.0、@vue/reactivity 3.5.22。两轮真实回环 HTTP，各 10 次请求。两次清空均拦住重复加载，自动重读一次后暂停，手动恢复 53、52，切页取消旧请求，历史只显示 40。503 不自动重试。预设响应，未接真实界面或 MySQL。
- Skill 格式和链接、74 场景及 2016 条标注用例通过。演练空列表重复加载和切页取消，抽查库存回填和同日退款。未安装或调用 Skill 客户端。
- 测试进程和回环服务已退出，临时脚本和依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 15:00（北京时间，Mac）· 券包跨页编号精度

- 旧客户端把两张券读成同一个编号，改为保留[发券编号原文](scenarios/coupon-wallet-expiry.md#issue-id)，小编号也统一返回字符串。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/a20e56e9b342af28c00ba10ec8ef3af8e53cbbab) · [命令和输出](../labs/mysql-coupon-wallet-expiry/README.md#issue-id)
- macOS 26.5 arm64、Node.js 22.16.0、@vue/reactivity 3.5.22。先复现 9007199254740993 被读成 9007199254740992，再跑两轮回环 HTTP，各 16 次请求。跨页两键独立，上限文本通过，越界、小数、前导零均拒绝。暂停、恢复、切页取消和 503 回归通过。预设响应，未接网关、实际界面、MySQL 或核销。
- Skill 格式和链接、74 场景及 2018 条标注用例通过。演练跨页编号相同和末位变化，抽查库存回填和同日退款。未安装或调用 Skill 客户端。
- 回环服务及测试进程退出，临时脚本和依赖已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 17:30（北京时间，Mac）· 自提死信重启后保留证据与补信

- 旧实验确认并取走死信，新增[只读浏览和改约补扫](scenarios/pickup-reminder.md#dead-restart)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1a5f612df128aefc0932a5c6efd6ddac80030d41) · [命令和输出](../labs/artemis-scheduled-shipment-delivery/README.md#dead-restart)
- macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Artemis 2.57.0、H2 2.5.252。两次正常重启，六次浏览都保留一条坏消息，旧版过时，补扫只建 203/v2。专项 2 项和模块 13 项通过。未验断电、进程强杀或外部短信。
- Skill 格式和链接、74 场景及 2020 条标注用例通过。演练重启查死信和保留证据补发，抽查库存回填和同日退款。未安装或调用客户端。
- 代理和测试进程退出，临时数据库、日志及模块构建产物已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 18:00（北京时间，Mac）· 自提提醒插入后未提交就退出

- 既有测试在 H2 提交后中断，补上[提交前的恢复分支](scenarios/pickup-reminder.md#before-commit)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/c32c267e7f5b80bfd4c470c411782ab889da4c83) · [命令和输出](../labs/artemis-scheduled-shipment-delivery/README.md#before-commit)
- macOS 26.5 arm64、Corretto 21.0.5、Maven 3.9.11、Artemis 2.57.0、H2 2.5.252。插入事务内读到 506/v1 后子 JVM 异常退出，重开为空，原消息恢复写入一次，补扫无新增。专项 2 项和模块 14 项通过。未验断电、独立数据库故障或外部短信。
- Skill 格式和链接、74 场景及 2022 条标注用例通过。演练刚插入崩溃和提交前退出重投，抽查库存回填和同日退款。未安装或调用客户端。
- 代理和测试子进程退出，临时数据库、日志及模块构建产物已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 18:30（北京时间，Mac）· 发货表无隐藏行仍保留筛选条件

- 全量人工复核模板只验隐藏行列，旧版放行了按保存条件只匹配三件的四件清单。新增[筛选检查](scenarios/shipment-file-import.md#saved-filter)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/dd6458bdc1b3e262eb403638a4e55a3546b86e41) · [命令和输出](../labs/openpyxl-shipment-merged-waybill/README.md#saved-filter)
- macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。两轮 XLSX 序列化重读，列表、动态条件、表格筛选和筛选模式均拒收，清除后重复解析均为三行四件。隐藏检查和原六项回归通过。未测 Excel 实际渲染、重算或写库。
- Skill 格式和链接、74 场景及 2024 条标注用例通过。演练未隐藏仍有筛选和表格匹配少一件，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，内存文件释放，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 19:00（北京时间，Mac）· 合并运单下行仍存另一票

- 旧版把 A3 当作空格，放行了残留另一运单的表。新增[合并区值检查](scenarios/shipment-file-import.md#merge-content)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/1c2b4dd45d0072385792172f2058ab39fc6d18b9) · [命令和输出](../labs/openpyxl-shipment-merged-waybill/README.md#merge-content)
- macOS 26.5 arm64、Python 3.13.7、openpyxl 3.1.5。同一 XLSX 的 A3 普通模式为 None，只读为 000099。两轮均拒收异号、公式、同号和数字零，清除后重交为三行四件。隐藏、筛选和原六项回归通过。未测真实供应商文件、Excel 界面或写库。
- Skill 格式和链接、74 场景及 2026 条标注用例通过。演练合并区下行异号和公式，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，内存文件释放，隔离依赖和临时目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 19:30（北京时间，Mac）· 门店接单上限刷新停滞

- 仍连接时刷新循环可能已停止，加入[本地快照有效期](scenarios/store-order-limit-reload.md#snapshot-age)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bcfd8a2fcc0fec29951d72661b319ba2ed4cf3bc) · [命令和输出](../labs/zookeeper-order-limit-watch/README.md#snapshot-age)
- macOS 26.5 arm64、Corretto 21.0.5、ZooKeeper 3.9.7 单节点双会话，两轮均验证过期停接、另一端重读可接 4、迟到结果被拒、重新核验后两端接 1 拒 2。断线、旧编辑和回执重启回归通过。未验跨主机或订单提交。
- Skill 格式和链接、74 场景及 2028 条标注用例通过。演练刷新卡住和发布迟到，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，发行包、临时数据和编译产物已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 20:00（北京时间，Mac）· 订单监控工单等写锁时探测过期

- 旧版在等锁前核验成功，目标回到 503 后仍会误关。改为[拿锁后复核](scenarios/order-service-monitoring.md#probe-lock)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/ff8cfff31db0db275d6acceac3644ecd8c2ca82a) · [命令和输出](../labs/alertmanager-webhook/README.md#probe-lock)
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。两次回环 HTTP 与写锁竞争均验证等锁超过四秒后不关单，重启旧结果和错误实例被拒，新 200 只关一次。11 项本地回归通过。未联调 Prometheus、Alertmanager 或外部值班平台。
- Skill 格式和链接、74 场景及 2030 条标注用例通过。演练工单写锁等待与恢复响应排队，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程及回环服务已退出，临时数据库和测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 20:30（北京时间，Mac）· 订单监控探测乱序

- 旧版在四秒内仍会让早先的成功覆盖后一次失败。现在[按工单登记探测编号](scenarios/order-service-monitoring.md#probe-order)，只接受最近登记的结果。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/827dc0819b8a9c591c26a0a29030e3999d96d72f) · [复现与输出](../labs/alertmanager-webhook/README.md#probe-order)
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。回环 HTTP 先取 200 再取 503，倒序处理，旧成功不关工单。同库两个处理器以新登记为准。两次完整脚本及 11 项本地回归通过。未联调完整告警栈或外部平台。
- Skill 格式、链接、74 场景及 2032 条标注用例通过。演练新失败先返回及新请求在途，抽查库存回填与同日退款。未安装或调用客户端。
- 回环服务和测试进程已退出，临时数据库及测试目录已清理。Docker 未能核查，未使用。检出待核对推送后清理。

## 2026-12-27 21:00（北京时间，Mac）· 月台时区换版后核对司机选择

- 复核发现钟点变化后，司机可能仍在旧页面确认。[改约前核验](scenarios/dock-slot-booking.md#zone-choice)检查预约号、版本、规则对象及所选偏移，生成固定时长候选。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/42274221037ded9d828f25d44be65c11527a7a3e) · [命令和输出](../labs/zoneinfo-dock-local-time/README.md#zone-choice)
- macOS 26.5 arm64、CPython 3.13.7、tzdata 2024.2 与 2025.1。真实规则与合成预约在 UTC、Asia/Tokyo 下均拒绝四种过期快照，区分两个 23:30，跳时不接受原钟点。原复核脚本及三项测试通过。未接司机端、鉴权、通知和改约事务。
- Skill 格式、链接、74 场景和 2034 条标注用例通过。演练旧页面确认与回拨选择，抽查库存回填和同日退款。未安装或调用客户端。
- 进程退出，临时时区包与测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-27 21:30（北京时间，Mac）· 月台时区换版后改约撞期与版本竞争

- 上轮只校验司机选择。本轮把候选交给[单车位改约事务](scenarios/dock-slot-booking.md#zone-move)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/b0d42bffaca334feeeedd89a53e7dc3a01f884dd) · [命令与证据](../labs/postgres-dock-slot-exclusion/README.md#zone-move)
- macOS 26.5 arm64、CPython 3.13.7、IANA 2024b 与 2025a、PostgreSQL 17.8、btree_gist 1.7、psycopg 3.3.2。两种进程时区下均验证撞期保留原位、腾空后回放拒绝、重新确认成功及调度先改时旧请求等锁后失效。原月台和当地时间回归通过。未接真实司机、通知或规则热切换。
- Skill 格式、链接、74 场景及 2036 条标注用例通过。演练换版撞期与调度抢先改约，抽查库存回填、同日退款。未安装或调用客户端。
- PostgreSQL 已退出。临时数据、JAR、驱动与时区包已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-27 22:00（北京时间，Mac）· 组合支付对账保留渠道支付号

- 原示例仅接收内存表。新增[收款 CSV 读取和逐笔核对](scenarios/order-price-reconciliation.md#receipt-csv)，避免推断类型后丢失支付号。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/bc3455d0a6c255c24ddce7c51904a64be3c0db57) · [命令和结果](../labs/pandas-effective-price-at-order/README.md#receipt-csv)
- macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。普通和优化模式均从临时文件保留 007 和 NA，三行总额均平仍发现四处分配差异。错号、冲突、漏笔被拒。另七个核价脚本通过。数据为合成记录，未接真实渠道与退款。
- Skill 格式、链接、74 场景及 2038 条标注用例通过。演练前导零丢失与 NA 误判，抽查库存回填和同日退款。未安装或调用客户端。
- 进程已退出，临时文件及独立依赖已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-27 22:30（北京时间，Mac）· 库存域名过期时合并并发解析

- 旧脚本在本机推进应用时钟后仍得到旧地址。隔离测试解析器后，又复现同一批请求拿到不同地址。改为[按主机共享一次查询](scenarios/inventory-read-availability.md#dns-refresh)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/519a276d7cfd1d660eb5b128fa1e25d872f7733e) · [命令与结果](../labs/node-dns-stock-ttl/README.md#dns-refresh)
- macOS 26.5 arm64、Node.js 22.16.0、c-ares 1.34.5、Python 3.13.7、dnslib 0.9.26。三次回环 UDP 验证，一秒有效期过后八个调用只刷新一次。另验最短 TTL、零 TTL、名称不存在与临时失败后恢复。未接库存 HTTP 服务与连接池。
- Skill 格式、链接、74 场景及 2040 条标注用例通过。演练库存地址切换和解析失败，抽查库存回填、同日退款。未安装或调用客户端。
- 运行前进程号快照因测试记录重名未保留。逐组核实测试进程退出，UDP 监听关闭，临时依赖已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-27 23:00（北京时间，Mac）· 库存域名换址后的 HTTP 长连接

- 上轮只查解析结果。本轮[联调 DNS 刷新和 HTTP 连接池](scenarios/inventory-read-availability.md#dns-pool)，检查实际响应和旧读取晚到的影响。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/6906076897d58f80385136a533fc84f611348d7b) · [命令与证据](../labs/node-dns-stock-ttl/README.md#dns-pool)
- macOS 26.5 arm64、Node.js 22.16.0、Python 3.13.7、dnslib 0.9.26。三次实测共享池仍读到零，切换后读到七，旧响应未覆盖展示变量。原 TTL、并发及故障恢复回归通过。两个地址映射到回环 HTTP 端口，未验生产网卡、TLS 或前端。
- Skill 格式、链接、74 场景及 2042 条标注用例通过。演练换址仍查旧实例和旧池响应晚到，抽查库存回填、同日退款。未安装或调用客户端。
- 进程基线已核对。临时 HTTP 和 UDP 服务、子进程均退出，独立依赖已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-28 00:00（北京时间，Mac）· 发货清单压缩中断后防止误发

- 旧版在首单后读错仍留下可正常解压的单行残件。改为[压缩关闭后再发布正式文件](scenarios/shipment-header-pagination.md#gzip-publish)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/95a7db437db90135497b0f9d38718f010e7e585f) · [命令与结果](../labs/python-reproducible-gzip-export/README.md#gzip-publish)
- macOS 26.5 arm64、CPython 3.13.7、zlib 1.2.12。真实文件写入并注入读取异常，未发布残件，重试得到两单。两个线程竞争同名硬链接仅一个成功，获胜文件未变。三次各五项通过。未验断电、源清单完整性、网络盘或实际仓库交付。
- Skill 格式和链接、74 场景及 2044 条标注用例通过。演练压缩中断缺单与同名竞争，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程退出，临时 CSV、压缩包及测试目录已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-28 01:00（北京时间，Mac）· 限品券重启后防止旧门槛重新生效

- 内存版重建时会重新接受旧文件。新增[单机持久预览](scenarios/coupon-scoped-threshold.md#preview-restart)，保存已接受的完整规则。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/8bb0026ac8300ec8fc1bea5341035ac636dbfd14) · [命令和输出](../labs/tomllib-coupon-cent-config/README.md#preview-restart)
- macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。子进程提交第二版后直接退出，在途预览仍按第一版完成。配置文件回退后重建预览对象，持久版仍拒绝 99 分。普通及优化模式、金额与购物车回归通过。未验数据库共同回档、跨机同步或实际核销。
- Skill 格式、链接、74 场景及 2046 条标注用例通过。演练重启与配置回退，抽查库存回填及同日退款。未安装或调用客户端。
- 子进程退出，临时规则库和配置已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-28 01:30（北京时间，Mac）· 仓库 SKU 清单自然排序与换版续页

- 原静态示例解决同序问题，翻页期间在游标前插入商品仍会漏行。新增[按版本和原始编号续页](scenarios/sku-catalog-pagination.md)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/d7d0f5fff725f6af42f607ddc48d9fdd19a49a65) · [命令与输出](../labs/node-sku-collation-cursor/README.md#http-pages)
- macOS 26.5 arm64、Node.js 22.16.0、ICU 77.1。三次回环 HTTP 确认同序编号都保留，旧游标返回 409，重读六项无遗漏。另验非法清单、重试、回滚与空页。合成数据，未接数据库、多节点或真实仓库。
- Skill 格式、链接、75 场景及 2048 条标注用例通过。演练同序漏行和翻页间插入，抽查库存回填及同日退款。未安装或调用客户端。
- HTTP 监听已关闭，进程退出，测试目录已清理。Docker 未能核查，未使用。检出待远端核实后清理。

## 2026-12-28 03:00（北京时间，Mac）· 发货 CSV 整份下载

- 旧版收到只含一票的 206 仍会覆盖旧报表。新增[整份核验](scenarios/shipment-export-filter.md#full-download)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/453d7e035ee3502488a24218a96a648b36046202) · [命令和输出](../labs/httpx-report-network-budget/README.md#full-download)
- macOS 26.5 arm64、Python 3.13.7、HTTPX 0.28.1、httpcore 1.0.9。三次回环 HTTP 验证七类异常拒绝、重试五票、原超时回归。未接生产清单服务或对象存储。
- Skill 格式和链接、75 场景及 2050 条标注用例通过。演练局部应答与等长改价，抽查库存回填和同日退款。未安装或调用客户端。
- 测试进程及回环服务已退出，临时文件、隔离依赖和测试目录已清理。Docker 未能核查，未使用。检出待推送核实后清理。

## 2026-12-28 03:30（北京时间，Mac）· 库存看板换库异常

- 旧版取首行，会把文本直接返回给看板。新增[余额核验](scenarios/stock-display-out-of-order.md#stock-row)。[示例提交](https://github.com/mengxiangsama/middleware-component-lab/commit/e84a44a202b4240a02c449b040fff0858942c8dc) · [命令和输出](../labs/sqlite-inventory-cache-data-version/README.md#stock-row)
- macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。三次切库验证文字、小数、空值和重复余额均被拒绝，切回后恢复 0、9、4。导出游标和版本回归通过。未测多发布者或界面告警。
- Skill 格式、链接、75 场景及 2052 条标注用例通过。演练异常数量与重复余额，抽查发货下载和同日退款。未安装或调用客户端。
- 进程已退出，临时数据库、符号链接及测试目录已清理。Docker 未能核查，未使用。检出待远端核实后清理。
