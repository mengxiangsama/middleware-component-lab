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
