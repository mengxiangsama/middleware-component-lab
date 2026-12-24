# JDK YearMonth：月结日遇到短月，下一期不要跟着提前

**解决什么问题：** 商家约定每月 31 日出账，短月在最后一天出账。若把二月 28 日写成下次计算的基准，三月也会错误变为 28 日，可能漏掉约定结算日前的业务。另一种固定每月 29 日的规则，四月仍应是 29 日，不能改成一律月末。

**怎么使用：** 保存原始规则（如 `nominalDay=31`）和结算期间（如 `2026-02`），用 JDK `YearMonth` 取目标月，再用 `atDay(min(nominalDay, lengthOfMonth()))` 求日期。按月份定位补账，而不是把手动执行时间或上次截断的日期当规则。记录身份可以是「商户 + 结算年月」，并由持久层负责去重。

## 运行

依赖 JDK 21，无第三方包或启动服务；从仓库根运行反馈业务日期：

```sh
java labs/jdk-monthly-settlement-anchor/SettlementSchedule.java
```

- 旧做法：2026 年 2 月 28 日再加一个月变成 3 月 28 日。
- 按原始规则：2026 年 1–4 月依次 31、28、31、30，2028 年二月是 29 日。固定 29 日不变成四月 30 日，跨年仍按同一规则。
- 拒绝写入 32 这样的无效规则，不悄悄当月末。

在 Linux 上用 OpenJDK 21.0.13.1 实测日期计算和校验。示例不验证节假日、执行时区、支付结算截点、实际作业调度或数据库去重；调度采用明确业务时区、账目查询用约定的区间。官方参考：[LocalDate.plusMonths](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/LocalDate.html#plusMonths(long))、[YearMonth](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/YearMonth.html) 与 [OpenJDK 实现](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/time/LocalDate.java)。

<a id="month-close-boundary"></a>
## 月末跑任务，不等于自然月已经可以关账

**解决什么问题？** 商家要核对北京自然月内的佣金。3 月 31 日夜间跑任务时，最后一秒仍可能有入账；即使日历已经变成 4 月，如果明细还未收齐，也不能把缺的当成 0。约定出账日期和数据覆盖范围是两件事。

**怎么使用？** 只从已保存的结算年月和业务时区计算 `[本月首日零点, 下月首日零点)`。以 UTC 时间戳条件 `occurred_at >= ? AND occurred_at < ?` 查合同认定的业务时间，例如佣金生效的时间，而不是消费回调的时间。运行时钟已到右边界，还要拿到权威的覆盖凭据，证明所有来源已完整覆盖到这一排他边界。覆盖凭据须和被核对的明细版本一致，不能拿最大已见时间戳或任务成功状态推断无缺漏。未达标就保持待关账；已关账后的迟到调整走单独规则，不能静默改旧账。

```sh
java labs/jdk-monthly-settlement-anchor/MonthClose.java
```

2026-12-24 在托管 Debian 13 x86_64、OpenJDK 21.0.13.1 实测：北京 3 月边界对应 UTC `2026-02-28T16:00Z` 到 `2026-03-31T16:00Z`；起点和截止前 1ms 计入 3 月，恰好截止的入账只进 4 月。三月两笔合计 300 分。时钟差 1ms、覆盖未知、覆盖少 1ms 都保持待关账；同时齐全才可关。示例由 [MonthClose.java](MonthClose.java) 注入可信覆盖边界，未验证生成凭据、MySQL 查询、实际调度、并发、结算发布或补录政策。按月核对不替代[结算及重放事务](../../docs/scenarios/commission-settlement-replay.md)。

官方资料：[YearMonth](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/YearMonth.html) · [LocalDate.atStartOfDay](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/LocalDate.html#atStartOfDay(java.time.ZoneId)) · [OpenJDK YearMonth](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/time/YearMonth.java)。
