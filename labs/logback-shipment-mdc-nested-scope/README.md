# SLF4J MDC 嵌套作用域：退出内层时恢复外层发货编号

## 这个组件在项目中解决什么问题

一个发货请求先按订单记日志，调用承运商时临时换成包裹编号。内层用 `MDC.putCloseable` 结束后，接下来的订单日志反而丢了原编号：这个 Closeable 关闭时删除键，并不会恢复它原来的值。希望同一条请求在内层返回或抛异常后，外层日志仍能用原订单号，同时下一笔不串字段。

## 怎么使用

1. 使用 SLF4J 2.0.17 + Logback 1.5.38。配置日志模板输出同一个 MDC 字段，如 `%X{shipment}`。当一个辅助方法要临时覆盖已有键时，覆盖前保存原值，不要把删除键当成恢复旧值。
2. [示例](Verify.java)在 `finally` 恢复非空的原订单号；原来没有该键就移除，只操作当前键，仓库等其他字段不变。约定此业务编号不存 null。顶层请求拥有整个日志上下文，收尾才清空它；不要在共享库的内层方法中随手清掉整个 MDC。
3. 此处是同一线程的嵌套，不提供跨线程自动传播。任务跨线程时参照 [Micrometer 线程池日志](../micrometer-mdc-executor/README.md)，另测捕获和恢复。

```sh
# JDK 21、curl 和 sha256sum。只下载到单次独立目录并校验三个 JAR。
sh labs/logback-shipment-mdc-nested-scope/verify.sh
```

Debian 13 x86_64 / OpenJDK 21.0.13.1 实跑，实际 Logback PatternLayout 输出：
- 调用 putCloseable 时内层是 parcel-1，关闭后同一线程的订单号变成 missing，仓区仍是 east。
- 显式恢复方式中，内层 parcel-2 抛异常后外层重获 order-42；若原本无编号，内层退出后恢复为缺失，而非保留 parcel-3。
- 下一笔任务复用同一物理线程，订单号、仓库都为空。

实验用内存 appender 核对实际格式化结果，不代表异步 appender、响应式上下文或远程日志存储行为。

[SLF4J MDC API](https://www.slf4j.org/apidocs/org/slf4j/MDC.html) · [Logback MDC](https://logback.qos.ch/manual/mdc.html) · [Logback 1.5.38](https://github.com/qos-ch/logback/tree/v_1.5.38)
