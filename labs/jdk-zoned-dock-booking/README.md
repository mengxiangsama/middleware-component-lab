# Java Time：地区时区与偏移冲突时，不要静默改约

## 这个组件在项目中解决什么问题

洛杉矶仓车队提交当地 10:00 改约，发送的字段却是 `2026-01-15T10:00:00-07:00[America/Los_Angeles]`。冬季合法偏移应为 −08:00。JDK 直接 `ZonedDateTime.parse` 可以按传入偏移算出瞬间，再按地区显示成 09:00，并不报错。预期是拒绝冲突并保留原预约，不把车派到早一小时。

## 怎么使用

1. 使用 JDK 21，无第三方依赖。这个入口约定客户端提交当地时间、偏移和方括号地区 ID，地区必须等于已认证月台的配置。它不是只有 UTC 瞬间的接口，也不把 Java 的方括号写法当成 RFC 3339。若新设计可以分字段，直接接收当地时间与偏移，地区从月台配置读取。
2. 在请求转换层先保留解析字段，从 `TemporalAccessor` 取原墙钟 `LocalDateTime`、`ZoneOffset` 和地区，再使用 `ZonedDateTime.ofStrict`。仅设 `ResolverStyle.STRICT` 不等于检查地区偏移冲突；不要先构造已归一化的 `ZonedDateTime` 再验证。夏令时跳过的时间不让保存；回拨重叠时要求明确合法偏移。示例地区 ID 采用精确匹配，别名归一化不是其契约。
3. 起止两段都校验后转 `Instant`，按 UTC 判断结束严格晚于开始，再进入真实占位事务。输入报错时不进入写入路径；容量冲突、回滚与重试需要[数据库预约方案](../../docs/scenarios/dock-slot-booking.md)，本例不检测可用车位。

```java
var fields = DateTimeFormatter.ISO_ZONED_DATE_TIME.parse(input);
if (!dockZone.equals(ZoneId.from(fields))) {
    throw new DateTimeException("request region does not match the dock");
}
Instant time = ZonedDateTime.ofStrict(
    LocalDateTime.from(fields), ZoneOffset.from(fields), dockZone).toInstant();
```

从仓库根目录运行[例程](Verify.java)：

```sh
java -Duser.timezone=UTC labs/jdk-zoned-dock-booking/Verify.java
java -Duser.timezone=Asia/Shanghai labs/jdk-zoned-dock-booking/Verify.java
```

**2026-12-20 实测**：Debian 13 x86_64、OpenJDK 21.0.13.1、JDK tzdb 2026f。普通解析将冬季错误偏移的 10:00 改为 09:00，将春季跳时的 02:30 改为 03:30。严格校验保留原预约；另拒绝同偏移但地区不符、缺地区、缺偏移、无效日期、回拨非法偏移、结束点冲突、UTC 倒序和零时长。秋季两个合法的 01:30 对应 08:30Z、09:30Z，回拨两端的整段改约通过。两个进程时区的结果一致。

仅真实验证 JDK 解析与内存写入边界，不含 HTTP/JSON 反序列化配置、事务、并发、生产时区库升级或车辆调度。若用 Jackson，先以字符串或分字段 DTO 接输入，不能假定已经绑定好的 `ZonedDateTime` 保留了原提交值。

参考：[JDK ofStrict](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/ZonedDateTime.html#ofStrict(java.time.LocalDateTime,java.time.ZoneOffset,java.time.ZoneId)) · [JDK 格式解析与解析后字段](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/DateTimeFormatter.html) · [OpenJDK ZonedDateTime 测试](https://github.com/openjdk/jdk21u/blob/master/test/jdk/java/time/test/java/time/TestZonedDateTime.java)。
