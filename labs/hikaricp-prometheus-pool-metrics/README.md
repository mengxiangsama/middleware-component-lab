# HikariCP + H2 + Micrometer 查看 JDBC 连接池排队

## 项目中解决什么问题

发货查询变慢时，先确认请求是否在等 JDBC 连接。HikariCP 提供连接池的占用、空闲和排队统计，Micrometer 把这些统计渲染成 Prometheus 指标。用固定的 `pool` 标签可以定位是哪一个连接池出现等待。

## 怎么一起用

1. 引入 Maven 依赖 `com.zaxxer:HikariCP:7.1.0`、`com.h2database:h2:2.5.252` 和 `io.micrometer:micrometer-registry-prometheus:1.18.0`。本地实验用 H2 内存库保存发货单 42，池名设为 `shipment-pool`，最大连接数设为 1，借连接超时设为 15 秒。
2. 创建 `PrometheusMeterRegistry`。在启动 `HikariDataSource` 前，为 `HikariConfig` 设置 Tracker。

   ```java
   config.setMetricsTrackerFactory(new MicrometerMetricsTrackerFactory(registry));
   ```

3. 调用 `registry.scrape()` 得到实际 Prometheus 文本。三个指标分别是 `hikaricp_connections_active`、`hikaricp_connections_pending`、`hikaricp_connections_idle`。其中 `pending` 统计等待借连接的线程数。接入 Prometheus 的服务可将同一份文本接到抓取 HTTP 端点。

HikariCP 7.1.0 的 Tracker 读取按约一秒间隔刷新的池快照。实验先通过池的 MXBean 确认线程已经排队，再等待同一次抓取得到预期的三条指标。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/hikaricp-prometheus-pool-metrics/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16 实测。两次抓取的样本都带 `pool="shipment-pool"`。

| 实测时点 | active | pending | idle |
| --- | ---: | ---: | ---: |
| 第一个借用者持有唯一连接，第二个等待 | 1 | 1 | 0 |
| 归还连接后，第二个借用者查到发货单 42 的状态为 `READY` 并归还连接 | 0 | 0 | 1 |

参阅 [HikariCP 连接池配置](https://github.com/brettwooldridge/HikariCP/tree/HikariCP-7.1.0#frequently-used)、[7.1.0 Micrometer Tracker 指标源码](https://github.com/brettwooldridge/HikariCP/blob/HikariCP-7.1.0/src/main/java/com/zaxxer/hikari/metrics/micrometer/MicrometerMetricsTracker.java) 和 [Micrometer Prometheus 抓取文档](https://docs.micrometer.io/micrometer/reference/implementations/prometheus.html)。
