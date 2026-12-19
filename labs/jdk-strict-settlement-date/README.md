# Java DateTimeFormatter：别把非法对账日悄悄改成另一天

## 解决什么问题，怎么使用

供应商输入 2026-02-29，但 2026 年不是闰年。默认 SMART 解析能变成 2 月 28 日，如果直接做汇总，就把对账记错天。用 `uuuu-MM-dd` 和 `ResolverStyle.STRICT` 拒绝非法日期；生成分区和文件名时同样用日历年，不用周所属年。

在仓库根目录用 JDK 21 运行：

```sh
java labs/jdk-strict-settlement-date/Verify.java
```

无需第三方库，脚本不写报告文件。

## 在哪里接入

1. 在 CSV/API 导入后、聚合查询前先检查日期形状与业务年份范围，再用 `DateTimeFormatter.ofPattern("uuuu-MM-dd", Locale.ROOT).withResolverStyle(ResolverStyle.STRICT)` 和 `LocalDate.parse` 校验。样例拒绝不存在的月日和两位不齐的数字，保留合法闰日。真实业务范围按账期配置，不用默认宽松纠正。
2. 对绝对时间先明确业务时区。样例把 UTC Instant 转为 `Asia/Shanghai` 的 LocalDate。日历分区、SQL 参数和文件名使用同一日期对象，避免每层用系统时区重算。
3. `Y` 是按 Locale 规则定义的周所属年。它适合与对应周号构成周报，不应与日历月日混用。格式化跨年日期时，统一用 `uuuu` 实现本样例的日历年文档契约。

## 如何核对

- 2026-02-29 的 SMART 分支实际得到 2026-02-28，LENIENT 得到 2026-03-01；严格分支拒绝。
- 验证 2000 与 2024 闰日合法，2100 闰日、4 月 31 日和不合格式的日期拒绝。
- 上海日期 2025-12-28，用美式周规则的 YYYY（反例）输出 2026-12-28；用 uuuu 输出正确的日历日期。
- 只核对真实 JDK 解析、格式化及固定时区换算；不触碰生产库或账务记录。

[DateTimeFormatter 格式符](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/DateTimeFormatter.html) · [ResolverStyle 官方语义](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/ResolverStyle.html)
[OpenJDK 21 ResolverStyle 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/time/format/ResolverStyle.java)

<a id="archive-date"></a>

## 跨年销售日报：用文件路径和内容日期双核对

**解决什么问题？** 已归档 2026-01-01 销售额 1200 分。2027-01-01 再归档时，英国周规则下 `YYYY-MM-dd` 把 2027-01-01 也写成 `2026-01-01`；按同名覆盖后，财务查旧日期会误读新一年的 2400 分。

**怎么使用？** 按结算时区从 UTC 得到唯一的 `LocalDate`，用同一对象生成查询边界、文件键和内容日期。日报键用 `ISO_LOCAL_DATE`（周报另用周规则），下游读档时核对期望日期与文件内容的 `report_date`。历史资料若路径与内容不符，应隔离并去权威库重做，不根据路径猜实际账期。只写一次的归档可配置不允许同名覆盖；正式发布还需要临时文件、完整校验与原子暴露，修订应创建新版本。本例的 `CREATE_NEW` 只做防覆盖对照，不验证完整的原子发布。

```sh
java -Duser.language=en -Duser.country=US labs/jdk-strict-settlement-date/VerifyArchive.java
java -Duser.language=zh -Duser.country=CN labs/jdk-strict-settlement-date/VerifyArchive.java
```

**实测：** Debian 13 x86_64、OpenJDK 21.0.13.1，真实临时 CSV。两个默认区域下都观察到旧路径冲突，按报告正文日期拒绝错档。正规键分别是 `sales-2026-01-01.csv` 与 `sales-2027-01-01.csv`，旧/新金额 1200/2400 分，同名重写失败且旧值未改。只验证单写者同机文件，不接 MySQL、对象存储、并发写档或真实支付。

[运行源代码](VerifyArchive.java) · [Java DateTimeFormatter 官方文档](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/DateTimeFormatter.html) · [OpenJDK 对应测试目录](https://github.com/openjdk/jdk21u/tree/master/test/jdk/java/time/test/java/time/format)
