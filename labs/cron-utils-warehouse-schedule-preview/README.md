# cron-utils + Java 预览仓库定时任务

## 项目中解决什么问题

运营后台保存仓库日报计划时，需要核实填写的 cron 与目标调度器方言一致，并让操作人员看到仓库当地时间和对应的 UTC。纽约仓每天当地时间 09:00 生成日报，进入夏令时后，映射到 UTC 的时刻会提前一小时。用 cron-utils 可以在保存前校验表达式并预览后面的计划。

## 怎么一起用

1. Maven 引入 `com.cronutils:cron-utils:9.2.1`。表单收集调度器方言、cron 表达式和 IANA 时区名。为目标调度器选 `CronType.UNIX` 或 `CronType.QUARTZ`，用 `CronParser.parse(expression).validate()` 校验。 [cron-utils 用法](https://github.com/jmrozanec/cron-utils/tree/9.2.1)
2. 用 `ZoneId.of(zoneId)` 核对仓区时区，再将预览起点转换为带该时区的 `ZonedDateTime`。用 `ExecutionTime.nextExecution(cursor)` 逐次计算，返回时间同时可用 `toInstant()` 转成 UTC。起点使用当前时刻时，后台可以展示从现在起的若干次计划。 [预览实现](src/main/java/io/github/middlewarelab/schedulepreview/WarehouseSchedulePreview.java)
3. 表单可并列显示仓库当地时间、UTC 和所选的调度器方言。用户确认后把原 cron 和时区交给调度器注册任务。实验验证表达式预览和输入校验。

每天当地时间 09:00 可写为 UNIX 的 `0 9 * * *` 或 Quartz 的 `0 0 9 * * ?`。本例同时计算两种配置来核对等价结果。 [cron-utils 9.2.1 发布说明](https://github.com/jmrozanec/cron-utils/releases/tag/9.2.1)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/cron-utils-warehouse-schedule-preview/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、cron-utils 9.2.1 实测三项通过。以 `2026-03-07T13:30:00Z` 为预览起点，仓区时区设为 `America/New_York`。 [2026 年美国夏令时日期](https://www.nist.gov/pml/time-and-frequency-division/popular-links/daylight-saving-time-dst)

| 纽约仓当地时间 | 对应 UTC |
| --- | --- |
| 2026-03-07 09:00 UTC−05:00 | 2026-03-07 14:00 |
| 2026-03-08 09:00 UTC−04:00 | 2026-03-08 13:00 |
| 2026-03-09 09:00 UTC−04:00 | 2026-03-09 13:00 |

前两次计划间隔 23 小时。选 UNIX 后提交 Quartz 表达式会报语法错误，未知时区会抛出 `ZoneRulesException`。
