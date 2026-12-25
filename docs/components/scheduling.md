# 任务调度与工作流

[未付款订单到期关单](../scenarios/order-unpaid-timeout.md)：比较定时扫描、本机定时检查和延迟触发方案，核对各自实测范围。可看 [多个 Worker 并行补扫](../scenarios/order-unpaid-timeout.md#mysql-parallel-close) 跳过支付锁，也可看 [JetStream 重投上限后由 MySQL 补扫](../../labs/nats-mysql-order-timeout/README.md#max-deliver-scan)。

调度组件各有计划触发、过期处理、失败重试和人工补跑入口。测试时记录时区、计划触发时间与实际启动时间，观察错过触发、重复调度和跨夏令时的结果。

## XXL-JOB

- 集中管理对账、清理或定时批处理。接入包括调度中心、元数据库和执行器。Java 示例通过 `@XxlJob` 注册 Handler。连接执行器后在调度中心建立任务，填写执行器、Handler 名称、任务参数和触发方式，再手动执行一次查看回调与日志。
- 使用 Cron 或其他可用触发方式。分片广播由各执行器获取分片索引和总数。核对路由、阻塞、过期、超时和重试策略。过期后补触发一次表示追加一次调度，逐日补跑需要通过手工触发传入对应日期或区间。
- 验证暂停数个调度周期后恢复、任务完成后回调丢失、任务超时和执行器扩缩容。调度重试可能产生重复调用，分片广播的范围会随执行器变化。[XXL-JOB 官方文档](https://github.com/xuxueli/xxl-job/blob/master/doc/XXL-JOB%E5%AE%98%E6%96%B9%E6%96%87%E6%A1%A3.md)

## PowerJob

- 支持单机、广播、Map 和 MapReduce 执行，也可定义 DAG 作业依赖。接入时配置 Server 与 Worker 对应应用，实现 Processor，在控制台添加任务并选择执行模式、触发策略和参数，然后手动触发检查实例日志。
- Broadcast 在目标 Worker 上运行。Map 分发子任务，MapReduce 再汇总子任务结果。任务重试或 Worker 离线会改变分片执行时序，分片处理与汇总均可能重复执行。
- 验证部分分片完成后 Worker 退出、重跑时已完成分片的处理、汇总失败后恢复，以及工作流依赖失败时的状态。[PowerJob 官方功能与文档入口](https://github.com/PowerJob/PowerJob)

## JDK FileLock

同 JVM 用本地锁，跨 JVM 用同路径文件锁。[Java 发货报表互斥](../../labs/jdk-filelock-shipment-report/README.md)对照重叠异常、另一进程的 null 和释放后产出完整报表。另验[同一锁文件的另一通道关闭](../../labs/jdk-filelock-shipment-report/README.md#single-channel-lifetime)可能提前放锁。

## Linux flock

同台 Linux 机器的定时和手动任务可以竞争同一文件的排他锁。运行 [Python flock 仓库对账](../../labs/python-flock-warehouse-reconcile/README.md)，确认重叠执行被跳过，以及异常退出后无需删除锁文件便能重新执行。

后台助手继承锁描述符时，前台退出并不一定释放。运行 [flock --close 对账对照](../../labs/flock-reconcile-child-inheritance/README.md)，确认只保护真正需要持锁的前台操作。

## ShedLock

多副本应用的 Spring `@Scheduled` 会各自触发。ShedLock 为方法增加一个共享的、有时间上限的锁。用 `JdbcTemplateLockProvider` 让各副本访问同一个数据库的锁表，同一个任务复用同一锁名。锁被占用时，本次调用跳过。设置 `lockAtMostFor` 时要留足最长运行时间，需要防止顺序重跑重复入账时再按业务日期做幂等。[Spring 集成与 JDBC 提供者](https://github.com/lukas-krecan/ShedLock/tree/shedlock-parent-7.12.0#usage)

运行 [Spring Scheduling + ShedLock + H2](../../labs/shedlock-jdbc/README.md)，在两个独立 Spring 上下文中核对锁行、跳过和释放后的新调用。持久化触发器和错过计划补跑见 [Quartz JDBC](#搭配-spring-boot-用-jdbc-恢复错过的触发)。

**租约到期和重复业务结果**：运行 [ShedLock + JDBC 到期对照](../../labs/shedlock-jdbc-lease-expiry/README.md)，用真实锁表观察新执行器接手、旧执行器继续及业务日期唯一键。

## JDK ScheduledThreadPoolExecutor

旧实例滚动退出时，运行 [JDK 尚未到时的补发](../../labs/jdk-delayed-shipment-shutdown/README.md)核对关闭策略分别对现有工作和延时队列的影响。

周期命令异常退出后，执行器仍可运行别的任务，但该命令被停止排队。运行 [JDK 周期库存轮询](../../labs/jdk-periodic-inventory-poll-failure/README.md) 核对已知暂时失败的恢复和意外错误的暴露。

[订单补扫写锁冲突](../scenarios/order-unpaid-timeout.md#busy-sweep)时应观察具体周期任务的失败与恢复。一次性本机检查被频繁改期时，可移除已取消的等待任务；已经开始的回调仍需核对权威业务状态。运行 [订单改期后旧任务的数据库核对](../scenarios/order-unpaid-timeout.md#revised-deadline)和[JDK 定时池替换订单检查](../../labs/jdk-scheduler-replace-timeout/README.md)，对照队列条目数量与已付款订单的状态。

## Spring Scheduling

仓库当地封账时刻可能重复或不存在。运行 [Spring CronExpression + MySQL 夏令时封账](../../labs/spring-mysql-daily-close-dst/README.md)，核对真实触发计算、按仓日防重和缺日补查。

## cron-utils

仓库排程后台可以在保存前按目标调度器的 cron 方言校验表达式，再按仓库的 IANA 时区预览后续运转时间。运行 [cron-utils 仓库日报预览](../../labs/cron-utils-warehouse-schedule-preview/README.md)，核对两种方言等价表达式、当地 09:00、UTC 和夏令时。 [cron-utils](https://github.com/jmrozanec/cron-utils/tree/9.2.1)

## Go time.Ticker

[发货对账轮询](../scenarios/shipment-reconciliation-freshness.md#go-ticker-shutdown)使用 context 取消和等待退出，而不是等待 Stop 关闭通道。[可运行示例](../../labs/go-shipment-ticker-stop/README.md)。

## gocron

库存快照只需要最新结果时，可以用 gocron 的单实例重排策略跳过上次任务尚未结束时的触发点。运行 [gocron 库存快照](../../labs/gocron-inventory-snapshot-singleton/README.md)，通过调度状态观察跳过，并核对任务空闲后按正常计划恢复。 [gocron 单实例选项](https://pkg.go.dev/github.com/go-co-op/gocron/v2#WithSingletonMode)

## APScheduler

Python 对账任务恢复执行时可由 `misfire_grace_time` 决定哪些旧计划可以补跑，再设置 `coalesce` 选择合并为最近一次或逐次运行。运行 [APScheduler 仓库对账](../../labs/apscheduler-reconciliation-coalescing/README.md)，用实际后台调度器和任务完成事件核对四个到期时间。若一班待复核而其他班能先出账，见[按班隔离及只补缺班](../scenarios/shipment-reconciliation-freshness.md#shift-review)。[APScheduler 晚运行与合并](https://apscheduler.readthedocs.io/en/3.x/userguide.html#missed-job-executions-and-coalescing)要核实每班都产出结果，见[停机后按班查缺](../scenarios/shipment-reconciliation-freshness.md#shift-recovery)。

## Quartz

[订单错过触发的关单实验](../scenarios/order-unpaid-timeout.md#quartz-misfire-close)用真实 Quartz 和 MySQL 对照补一次与跳过，并核对补扫后的业务库存。

Quartz 是嵌入 Java 应用的调度库。应用用 `JobDetail` 描述执行内容，用 `Trigger` 描述什么时候执行。单机可以用内存存储，计划需要跨重启时可落到数据库。并发示例使用 Quartz 2.5.0，Spring Boot JDBC 示例使用 2.5.2，两者都用 JDK 17。

| Quartz 2.5.x 功能 | 教程状态 |
| --- | --- |
| 作业定义、参数和一次性触发器（`JobDetail`、`JobDataMap`、`SimpleTrigger`） | 已有教程 · [用 JDBC 保存对账任务](#搭配-spring-boot-用-jdbc-恢复错过的触发)。 |
| 作业并发限制 `@DisallowConcurrentExecution` | 已有教程 · [按 JobKey 串行执行对账任务](#按-jobkey-串行执行对账任务)。 |
| 作业参数更新 `@PersistJobDataAfterExecution` | 联调实测 · [重启后继续处理下一批](../../labs/quartz-jdbc/README.md#重启后继续处理下一批)。 |
| 执行失败处理和监听器 | 待补。 |
| 一次性触发器的 misfire 策略 | 联调实测 · [FireNow 重启补跑](#搭配-spring-boot-用-jdbc-恢复错过的触发)。Cron、时区和日历排除另见 [CronScheduleBuilder](https://www.quartz-scheduler.org/api/2.5.x/org/quartz/CronScheduleBuilder.html)。 |
| Cron 时区和日历排除 | [工作日规则](#工作日对账跳过仓库停业日)已验注册和计划计算。[补班对账](../scenarios/shipment-reconciliation-freshness.md#makeup-shift)另验即时 Job 与 MySQL 回执。 |
| JDBC JobStore 持久化 | 联调实测 · [同库重启恢复触发器](#搭配-spring-boot-用-jdbc-恢复错过的触发)。另验[关单双节点接管](../scenarios/order-unpaid-timeout.md#quartz-peer-recovery)和[未请求恢复时补扫](../../labs/quartz-mysql-order-timeout/README.md#jdbc-cluster-takeover)。参见 [Quartz 集群文档](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/configuration/ConfigJDBCJobStoreClustering.html)。 |

### 工作日对账跳过仓库停业日

仓库每天按当地时间对账时，用 `CronTrigger` 定义周一到周五及北京时间 10:00，再按同一时区设置 `HolidayCalendar`，加入具体的仓库停业日期。将日历注册到调度器，并按名称挂到这个触发器。运行 [Quartz 仓库对账日历](../../labs/quartz-holiday-calendar/README.md)，在固定日期区间核对周末和停业日被跳过，以及 JVM 默认时区改变后结果仍一致。[Quartz 触发器与日历](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/tutorial-lesson-04.html) 周六补班无法用排除日历新增，需先提供每日候选。

### 按 JobKey 串行执行对账任务

**适用场景**。定时对账和人工补跑可能同时处理同一家门店的数据。若同一家门店的两次对账写入需要错开，可以让两个 Trigger 引用同一个 `JobDetail`，并在 Job 实现上加 `@DisallowConcurrentExecution`。Quartz 按由名称和组组成的 `JobKey` 限制并发。同一 Job 类可为各门店建立独立的 `JobDetail`，工作线程充足时仍可并行处理不同门店。RAMJobStore 的状态只保存在当前调度器内存中，进程退出后丢失。业务写入仍需要按门店和业务日期实现幂等，避免先后两次执行重复入账。

**接入步骤**。需要 JDK 17、Bash、curl 和可访问 Maven Central 的网络。运行 [Java 示例](../../labs/quartz/JobKeyConcurrencyDemo.java)。它配置 RAMJobStore 和两个工作线程，先让 `store-a` 的定时对账停在锁存器上，再提交引用同一 `JobKey` 的手动补跑，以及引用另一个 `JobKey` 的 `store-b` 对账。应用可在构建文件中声明上述 Quartz 依赖。下面的命令只下载本实验需要的 JAR，SLF4J 使用空日志实现，输出均由示例打印。

**验证方法**。从仓库根目录运行。命令退出时会清理临时下载目录。

```bash
(
    set -e
    quartz_demo_dir=$(mktemp -d)
    trap 'rm -r -- "$quartz_demo_dir"' EXIT
    central=https://repo.maven.apache.org/maven2

    curl -fsSL --retry 3 --retry-all-errors \
        -o "$quartz_demo_dir/quartz-2.5.0.jar" \
        "$central/org/quartz-scheduler/quartz/2.5.0/quartz-2.5.0.jar"
    for module in slf4j-api slf4j-nop; do
        curl -fsSL --retry 3 --retry-all-errors \
            -o "$quartz_demo_dir/$module-2.0.16.jar" \
            "$central/org/slf4j/$module/2.0.16/$module-2.0.16.jar"
    done

    java --class-path "$quartz_demo_dir/*" labs/quartz/JobKeyConcurrencyDemo.java
)
```

2026-11-23 在 macOS arm64、OpenJDK 17.0.16 上运行上述命令，进程退出码为 0。首个 `store-a` 作业仍在运行时，`store-b` 已进入执行，手动补跑触发器处于 `BLOCKED`。放行首个作业后，手动补跑才进入执行。超时或状态不符时，示例以非零状态退出。

```text
store-b ran while store-a was active
store-a manual rerun: BLOCKED
store-a manual rerun started after release
```

**官方文档**。[Quartz 2.5.x 作业定义与并发限制](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/tutorial-lesson-03.html) · [RAMJobStore 配置](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/configuration/ConfigRAMJobStore.html) · [工作线程池配置](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/configuration/ConfigThreadPool.html)。

### 搭配 Spring Boot 用 JDBC 恢复错过的触发

门店日结任务需要跨重启保留时，用 Spring Boot 提供的数据源，把 Quartz 的任务和触发器写到 JDBC JobStore。重启保持调度器名和数据库配置一致，Quartz 就能读回原触发器，再按 `FireNow` 补跑一次。用 [门店对账联调](../../labs/quartz-jdbc/README.md) 核对持久化记录、misfire 回调和对账结果。

## JobRunr

接单接口需要先返回，再由后台 Worker 创建拣货单时，用 `JobScheduler` 把任务参数持久化到 SQL 存储，把 Job ID 留给调用方查询。Worker 使用同一数据库和匹配的方法签名，再开启 `BackgroundJobServer`。运行 [JobRunr + H2 发货任务](../../labs/jobrunr-persistent-shipment-job/README.md)，让发布进程先退出，核对新 Worker 读到同一个 `ENQUEUED` Job，执行后数据库中有一条拣货单。[JobRunr 入队](https://www.jobrunr.io/en/documentation/background-methods/enqueueing-jobs/)

## Temporal

Temporal 运行带状态的工作流。Workflow 安排步骤，Activity 执行 HTTP 或数据库操作，并可配置每次尝试的超时、重试间隔和次数。Activity 调用写接口时携带稳定的业务幂等键，外部服务用该键识别重试并复用已有结果。[Temporal 重试策略](https://docs.temporal.io/encyclopedia/retry-policies) · [Activity 与幂等性](https://docs.temporal.io/activity-definition)

运行 [Temporal + Go 库存预留实验](../../labs/temporal-activity-retry/README.md)，核对接口先写入再返回 503、第二次请求复用预留号，以及 Workflow 返回的结果。

发货流程要等待主管审批时，Workflow 可用 `Workflow.await` 等待对应 Signal，用 Query 提供等待状态。运行 [Temporal + Java 发货审批](../../labs/temporal-shipment-approval-signal/README.md)，用实际 Worker 和 SDK 测试服务核对无关 Signal 以及匹配 Signal 对发货状态的影响。[Temporal Java 消息传递](https://docs.temporal.io/develop/java/message-passing)

**Workflow 发布前回放**：运行 [Temporal Java 历史版本化](../../labs/temporal-shipment-history-replay/README.md)，核对新增 Activity 造成的不确定性、版本分支保护和新历史回放。

## LiteFlow

履约服务需要把通用校验、快递、自提和拒绝操作拆成可组合节点时，用 LiteFlow XML 规则编排 `IF` 与 `SWITCH`。应用把请求交给规则执行器，根据上下文状态决定下一步。运行 [LiteFlow + Java 履约分流](../../labs/liteflow-shipment-routing/README.md)，通过实际执行轨迹检查每条订单只访问对应节点。[LiteFlow 条件与分支](https://liteflow.cc/pages/e76999/)

## Spring Batch

Spring Batch 在 Java 里运行分批处理作业。Job 由一个或多个 Step 组成。典型 Step 由 reader 读取数据，由 writer 按 chunk 写入，并在事务内提交。使用 JDBC `JobRepository` 保存 Job、Step 和读取进度。用作业名称和标识参数表示同一次导入，失败后可以继续这一作业实例。[分批处理](https://docs.spring.io/spring-batch/reference/5.2/step/chunk-oriented-processing.html) · [作业重启](https://docs.spring.io/spring-batch/reference/5.2/job/configuring.html#restartability)

### 按仓库分区并行汇总发货

各仓日结互不依赖时，可由 `Partitioner` 为每个仓库创建 `ExecutionContext`，再用本地任务执行器启动一组同样的 worker step。运行 [Spring Batch + H2 仓库分区](../../labs/spring-batch-warehouse-partitions/README.md)，核对三个工作线程、各仓业务结果及 JDBC JobRepository 里保存的分区状态。[Spring Batch 扩展和并行运行](https://docs.spring.io/spring-batch/reference/scalability.html)

### 搭配 H2 续跑发货对账导入

用 [H2 文件库](database-connectivity.md#h2)保存发货数据和框架元数据。把固定 CSV 接到 `FlatFileItemReader`，由 JDBC writer 插入业务表，保持 writer 和仓库使用同一个事务管理器。运行[发货 CSV 导入实验](../../labs/spring-batch-chunk-restart/README.md)，检查第二批回滚、检查点持久化和相同作业实例的续跑。

## ElasticJob

- Apache ShardingSphere ElasticJob 提供分布式分片调度。ElasticJob-Lite 用 ZooKeeper 注册协调，Java 作业实现 `SimpleJob`，在 `ShardingContext` 读取分片序号和参数。设置任务名、总分片数、Cron 和 ZooKeeper 命名空间后，用 `ScheduleJobBootstrap` 启动。
- 通过多实例观察分片分配与扩缩容后的重新分配。检查实际版本的 failover 与 misfire 配置和效果，重复调度同一个分片时观察该分片是否重复写入。
- 用少量固定分片启动两实例，验证各分片的处理范围以及实例在作业运行中退出时哪些分片重跑。[ElasticJob 概览](https://shardingsphere.apache.org/elasticjob/current/en/overview/) · [快速开始](https://shardingsphere.apache.org/elasticjob/current/en/quick-start/)

## Apache DolphinScheduler

- 用于数据抽取、加工和发布等多步骤 DAG。创建项目和工作流，按任务类型配置执行环境及参数，连好上下游依赖。发布工作流后手动执行或配置周期调度，查看工作流实例、任务状态和日志。
- 历史补数在工作流运行时指定时间范围。核对串行或并行运行模式、参数传入和并发。失败重跑可能再次执行写入步骤，补数与当期任务同时处理同一分区时也要检查结果。
- 验证上游完成后下游失败、分区部分写入、同一时间窗口同时补跑，以及工作流新版本发布后重跑的任务版本。
- [Apache DolphinScheduler 官方仓库](https://github.com/apache/dolphinscheduler) · [补数与工作流版本能力](https://dolphinscheduler.apache.org/)

## JDK YearMonth

[月底账单何时可封存](../../labs/jdk-monthly-settlement-anchor/README.md#month-close-boundary)：单独计算北京自然月的排他截止点，等时钟及明细覆盖双双到位。

用结算年月和原始固定日计算当期日期，短月截断但不重写规则。[实测：每月 31 日商家结算](../../labs/jdk-monthly-settlement-anchor/README.md)。
