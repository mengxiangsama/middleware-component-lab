# Quartz CronTrigger + HolidayCalendar 跳过仓库休息日

仓库每天上午 10 点核对待发货订单。周六和周日可以用固定的周期规则跳过，临时盘点停工需要按具体日期排除。Quartz 用 `CronTrigger` 计算常规执行时间，再用 `HolidayCalendar` 跳过维护清单里的日期。

如果周末也可能开仓，请看[补班计划与遗漏回执](#makeup-shift)。下面的工作日规则只适用于周末固定休息的仓库。

## 怎样接入

1. 引入 `org.quartz-scheduler:quartz:2.5.2`。用 `CronScheduleBuilder.cronSchedule("0 0 10 ? * MON-FRI").inTimeZone(...)` 设定北京时间的周一至周五 10 点。
2. 使用同一个 `Asia/Shanghai` 时区创建 `HolidayCalendar`。把仓库休息日期转换为该时区的当天起点，再调用 `addExcludedDate`。示例把 2025 年 12 月 8 日设为盘点停工日。
3. 调用 `scheduler.addCalendar("warehouse-closed-days", calendar, false, false)` 注册日历，用 `modifiedByCalendar("warehouse-closed-days")` 把它关联到触发器，再注册任务。按仓库维护日历时，多个触发器可以引用同一个日历名称。

## 运行验证

使用 JDK 17 在仓库根目录运行。测试向真实的内存 Quartz 调度器注册任务和日历，再用 `TriggerUtils.computeFireTimesBetween` 计算固定时间段里的触发计划，独立于当前时钟和机器默认时区。该测试不启动调度器执行 Job。

```bash
./mvnw -B -ntp -f labs/quartz-holiday-calendar/pom.xml clean test
```

| 北京日期 | 只有工作日 Cron | 加上仓库休息日 |
| --- | --- | --- |
| 2025-12-05 周五 | 10:00 | 10:00 |
| 2025-12-06 周六至 12-07 周日 | 跳过 | 跳过 |
| 2025-12-08 周一 | 10:00 | 盘点停工，跳过 |
| 2025-12-09 周二 | 10:00 | 10:00 |

测试断言周五和周二的北京时间 10 点都对应 UTC 02:00。示例中的休息日由业务维护，日历按整天排除。

## 官方资料

- [Quartz 2.5.2](https://github.com/quartz-scheduler/quartz/releases/tag/v2.5.2) · [Quartz Calendar](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/tutorial-lesson-04.html)
- [CronTrigger 与时区](https://www.quartz-scheduler.org/documentation/quartz-2.5.x/tutorials/tutorial-lesson-06.html) · [TriggerUtils](https://www.quartz-scheduler.org/api/2.5.x/org/quartz/TriggerUtils.html)

<a id="makeup-shift"></a>

## 周六补班未对账，周二零差异，怎样只补周六？

**解决什么业务问题？** 东仓每天北京时间 10:00 对账，10:20 仍无回执就要复核。仓库批准周六补班、周一停工。按周一到周五触发再排除周一，会漏掉周六。若运营也从这份触发计划推算应交回执，漏班就消失了。

**建议怎么使用？** 常规周末全休、只有额外停工日时，用上面的工作日规则。有周末补班时，在已批准、逐日完整的有限窗口内用每日 Cron 排除全部休仓日。每个班次都要有结果时，再用独立的排班账查缺，按原仓、原开班时间和原输入版本补做。只关心最近一次成功时可看[结果时效](../../docs/scenarios/shipment-reconciliation-freshness.md)，无需为此维护历史补做队列。

### 从排班到回执

1. **排班发布。** [WarehousePlan.build](src/test/java/io/github/middlewarelab/quartz/WarehousePlan.java) 收到仓库批准的起止日期和逐日决定。区间含首日、不含结束日，本例最多一年。名称按仓和发布版本区分，日期缺失或用区间外日期凑数均拒绝。全休窗口不挂触发器。样本是虚构仓历，不引用法定假期。
2. **核对正常计划。** `0 0 10 * * ?` 每天提供候选时刻，`HolidayCalendar` 只能排除。两者均用 `Asia/Shanghai`。注册步骤同上，把有界 Trigger 关联到正常对账 Job。续期前先核对新窗口。示例的 `utcStarts()` 枚举计划，验证周五、周六、周二均为 02:00 UTC。它没有等待这三个历史日期实际触发。
3. **查找遗漏。** [WarehouseShiftTest.missing](src/test/java/io/github/middlewarelab/quartz/WarehouseShiftTest.java) 将计划与[独立建账样本](verify_mysql.py)中同仓同窗口的开班时刻逐项比较。漏掉周六就阻止本批补做，先核实日历。截止和输入版本取自 [MySQL 原表](../mysql-shipment-shift-coverage/schema.sql)，按 UTC 保存。到了宽限截止且仍没有同版本回执才列为候选。检查时刻只划分待完成与到期，不能倒推回执在过去是否可见。
4. **补做和重放。** `dispatch` 通过已启动的 Quartz 调度器调用 `triggerJob`。Job 锁定原计划行，复核版本和本轮检查时刻。按冻结清单逐票查未扫描件，非空清单才允许提交。周六应扫 A、B，只有 A 扫过，故未匹配数是 1。回执也是本例唯一业务结果，按仓和开班时刻唯一。并发或丢失回包时重走相同事务，同版本同数复用，异数保留原值交人工核实。所有写入者需遵循同一计划行锁协议。
5. **失败恢复。** 回滚后该班仍缺报，下次重新查缺。没有原始清单时保持未知，不能填零。旧版本任务停止，用当前批准版本复核后再投。这里仅比较未扫件数，扫描多出的包裹、同数异票、空仓证明、输入真实性和修订审批需另验。涉及外部通知或出库时还需单独的幂等交付机制。

### 运行与核对

只验计划可运行上面的 Maven 命令，预期 `Tests run: 3` 且 `Skipped: 1`。联调另需 Python 3、PyMySQL 1.1.2、本机 Docker 和已在本机的官方 `mysql:8.4` 镜像。仓库的 [MySQL 启动器](../../scripts/lab_mysql_docker.py) 创建随机命名容器，内存数据目录、随机回环端口、要求 TLS，退出时清理。本例 Connector/J 只要求加密，未验证服务端身份，仅用于隔离样本。不要传入已有数据库。

从仓库根执行以下命令。Python 入口准备测试数据，调用 Maven Wrapper 和 [JUnit 依赖](pom.xml)，最后用原有[覆盖查询](../mysql-shipment-shift-coverage/coverage.sql)核对三份回执。使用 JDK 17 或 21，首次运行 Maven 需要下载依赖或预备本地缓存。

```sh
(
  set -eu
  deps=$(mktemp -d)
  trap 'rm -rf -- "$deps"' EXIT
  python3 -m pip install --only-binary=:all: --no-cache-dir --target "$deps" \
    -r labs/mysql-commission-settlement/requirements.txt
  PYTHONNOUSERSITE=1 PYTHONPATH="$deps" python3 -B labs/quartz-holiday-calendar/verify_mysql.py
)
```

**2026-12-22 实测**　macOS 26.5 arm64、Maven 3.9.11、Quartz 2.5.2 RAMJobStore、Connector/J 8.4.0、MySQL 8.4.13 InnoDB、Python 3.13.7 和 PyMySQL 1.1.2。用 JDK 17.0.16（JVM 默认 UTC）和 21.0.5（America/Los_Angeles）各启动一个隔离实例，两次均为 3 项通过、0 跳过。

| 检查点 | 预期与实测 |
| --- | --- |
| 2025-12-05 至 09，按北京时间 | 工作日规则排除 08 日后只剩 05、09。逐日审批保留 05、06、09，07、08 休仓。漏填一天拒绝发布 |
| 补做前 | `Friday=2 Saturday=OVERDUE_NO_RECEIPT/NULL Tuesday=0`。周二零差异不能替周六销账 |
| 周六 10:20 前 1 微秒和恰到截止 | 前者查不到候选，直接投递也返回 `NOT_DUE`。截止时可补 |
| 异常重放 | 周一无计划、周六版本 6 已旧。周五重算得 1 与原 2 冲突，周二无输入。四种情况均未改原账 |
| 首次补做故意回滚，再同时调度两份 | `ROLLED_BACK` 后仍缺报。两次执行得到 `POSTED` 和 `REPLAY`，随后再投仍为 `REPLAY` |
| 补做后 | `Friday=2 Saturday=REPORTED/1 Tuesday=0`，共三份回执 |

实际运行的是即时补做 Job 与 MySQL 事务。日历用固定窗口，缺班用预置数据，未验证进程强停、调度器自动补跑、持续轮询、生产仓历、集群接管或监控告警。两线程在入口汇合，未测数据库实际等锁时长。内存中的闩锁和 Future 仅供测试，持久化 Job 应只传稳定业务标识。

官方资料见 [Quartz 日历排除实现](https://github.com/quartz-scheduler/quartz/blob/v2.5.2/quartz/src/main/java/org/quartz/impl/calendar/HolidayCalendar.java)、[Cron 示例](https://github.com/quartz-scheduler/quartz/blob/v2.5.2/examples/src/main/java/org/quartz/examples/example3/CronTriggerExample.java)、[触发时间计算](https://github.com/quartz-scheduler/quartz/blob/v2.5.2/quartz/src/main/java/org/quartz/TriggerUtils.java)和 [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)。
