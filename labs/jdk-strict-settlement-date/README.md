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
