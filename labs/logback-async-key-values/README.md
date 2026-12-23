# Logback 异步发货日志保留记录当时的状态

**这个组件在项目中解决什么问题？** 发货服务用 Logback `AsyncAppender` 把格式化和下游写入交给后台线程。排队期间，原先传入的对象又从 PENDING 变成 SHIPPED。同一条日志的消息可能仍是 PENDING，但用于筛选的结构化字段已成 SHIPPED。查单时会看错状态发生的先后。

**怎么使用？** 在业务线程、记录事件时，从已确定的业务结果取不可变字段，例如状态枚举的 `name()`、运单文本和版本整数。占位符和 `addKeyValue` 用同一份值。不要把可变 DTO、Map 或 StringBuilder 直接交给后台格式化。若要从多个字段构建快照，先在业务事务或对象自身的一致读取边界内取值；浅复制容器不等于冻结内部对象。

1. 加入 `org.slf4j:slf4j-api:2.0.17` 和 `ch.qos.logback:logback-classic:1.5.38`。已有 Spring Boot 日志依赖时先核对实际加载的版本与绑定，不再加入第二套绑定。
2. 在已有 `logback.xml` 里用异步 appender 包一层原输出，给下游 `PatternLayout` 配 `%msg | %kvp | %X{order}%n`。切换前用自己的 encoder 复测，本文只验证 `%kvp`。队列丢弃与背压另见[异步队列实验](../logback-async-overload/README.md)。
3. 在发货状态的日志调用点，把同一个不可变快照传给两处：

```java
String status = confirmedState.name();
log.atInfo().addArgument(status).addKeyValue("status", status)
   .log("shipment status {}");
```

如果要表达“已提交”，在成功提交后根据该次写入的结果记日志，不能从稍后被重用的 DTO 回取。需要可靠审计凭证，用落库事件或事务回执，普通日志异步排队并不保证送达。订单号在同线程的 MDC 嵌套问题见[恢复外层编号](../logback-shipment-mdc-nested-scope/README.md)，和本例的可变业务值不同。

## 运行与核对

需 JDK 21、curl、sha256sum 和 Maven Central 下载网络，仓库根执行：

```sh
sh labs/logback-async-key-values/verify.sh
```

[完整断言](Verify.java)用闸门让同一个后台 appender 暂停，记录 O42 的两条日志后，调用线程才改对象为 SHIPPED、MDC 为 O43。放开后台线程后，用真实 PatternLayout 检查：

```text
unsafe PENDING | status="SHIPPED" | O42
safe PENDING | status="PENDING" | O42
```

2026-12-24，Debian 13 x86_64、OpenJDK 21.0.13.1、SLF4J 2.0.17、Logback 1.5.38。两条都保留 O42，说明不是 MDC 串单；区别是 `%msg` 提前格式化，而 `%kvp` 在下游读取值。仅验证真实异步 appender 与内存输出，不含 Spring、JSON encoder、文件、日志平台、数据库事务和真实交运。

参考 [SLF4J fluent API](https://www.slf4j.org/manual.html#fluent)、[Logback 布局转换词](https://logback.qos.ch/manual/layouts.html)、[AsyncAppender 源码](https://github.com/qos-ch/logback/blob/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/AsyncAppender.java)、[延迟处理准备](https://github.com/qos-ch/logback/blob/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/spi/LoggingEvent.java)及[键值输出源码](https://github.com/qos-ch/logback/blob/v_1.5.38/logback-classic/src/main/java/ch/qos/logback/classic/pattern/KeyValuePairConverter.java)。
