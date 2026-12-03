# Logback AsyncAppender 缓冲遇到慢日志下游

发货服务连续打日志时，文件写入或日志收集可能变慢。Logback 的 `AsyncAppender` 让业务线程先把日志事件放入有限队列，再由工作线程交给下游 Appender。下游持续变慢时，默认的容量阈值会优先给告警留出队列位置。

## 怎样接入

在 Logback 配置中把已有的文件 Appender（`FILE`）挂到 `AsyncAppender`，业务 logger 引用 `ASYNC`。

```xml
<appender name="ASYNC" class="ch.qos.logback.classic.AsyncAppender">
    <queueSize>10</queueSize>
    <maxFlushTime>5000</maxFlushTime>
    <appender-ref ref="FILE"/>
</appender>
```

默认 `discardingThreshold` 为队列容量除以 5。这里容量为 10，阈值为 2。当剩余槽位少于 2 个时，新的 TRACE、DEBUG 和 INFO 会被丢弃。WARN 和 ERROR 不受这条阈值规则影响。默认 `neverBlock=false`，队列填满后仍需入队的事件会等待可用槽位。停止日志框架时，`maxFlushTime` 控制等待排空的最长时间，单位为毫秒。

需要和发货结果一致、可追溯的审计记录可以随发货状态一起写入数据库事务。异步日志队列适合运行诊断，可能因队列压力或关闭超时缺少记录。

## 运行验证

在仓库根目录用 JDK 17 运行。测试使用 Logback 1.6.8，先暂停下游 Appender 再填充队列。线程同步由闩锁控制，首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/logback-async-overload/pom.xml clean test
```

| 操作 | 实测结果 |
| --- | --- |
| 下游暂停处理第一条日志，再写 9 条 INFO | 队列有 9 条事件，剩余 1 个槽位 |
| 再写 1 条 INFO | 该条被丢弃，队列仍为 9 条 |
| 写入 WARN | WARN 进入最后一个槽位，队列变为 10 条 |
| 放行下游并等待排空 | 下游按顺序收到原先正在处理的日志和之后入队的 10 条日志，合计 11 条，队列清空 |

## 官方资料

- [Logback AsyncAppender 参数](https://logback.qos.ch/manual/appenders-async-sift.html#AsyncAppender) · [Logback 1.6.8 源码](https://github.com/qos-ch/logback/tree/v_1.6.8)
- [默认阈值实现](https://github.com/qos-ch/logback/blob/v_1.6.8/logback-core/src/main/java/ch/qos/logback/core/AsyncAppenderBase.java)
