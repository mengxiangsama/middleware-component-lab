# Quartz CronTrigger + HolidayCalendar 跳过仓库休息日

仓库每天上午 10 点核对待发货订单。周六和周日可以用固定的周期规则跳过，临时盘点停工需要按具体日期排除。Quartz 用 `CronTrigger` 计算常规执行时间，再用 `HolidayCalendar` 跳过维护清单里的日期。

## 怎样接入

1. 引入 `org.quartz-scheduler:quartz:2.5.2`。用 `CronScheduleBuilder.cronSchedule("0 0 10 ? * MON-FRI").inTimeZone(...)` 设定北京时间的周一至周五 10 点。
2. 使用同一个 `Asia/Shanghai` 时区创建 `HolidayCalendar`。把仓库休息日期转换为该时区的当天起点，再调用 `addExcludedDate`。示例把 2025 年 12 月 8 日设为盘点停工日。
3. 调用 `scheduler.addCalendar("warehouse-closed-days", calendar, false, false)` 注册日历，用 `modifiedByCalendar("warehouse-closed-days")` 把它关联到触发器，再注册任务。按仓库维护日历时，多个触发器可以引用同一个日历名称。

## 运行验证

使用 JDK 17 在仓库根目录运行。测试向真实的内存 Quartz 调度器注册任务和日历，再用 `TriggerUtils.computeFireTimesBetween` 计算固定时间段里的触发计划，独立于当前时钟和机器默认时区。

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
