# Micrometer 限制 Prometheus 发货指标的仓库标签数

发货服务用仓库标签区分完成次数。如果请求里出现不断变化的临时仓库值，每个不同值都会产生一条新的时间序列。用 Micrometer 的 `MeterFilter` 为指定指标和标签设置上限，可以保住已有仓库的监控，同时拦截超出预算的新标签值。

| 组件 | 在项目中的分工 |
| --- | --- |
| Micrometer `MeterFilter` | 在指标注册时按名称前缀及标签键限制不同标签值的数量。 |
| `PrometheusMeterRegistry` | 将已经接受的计数器和值转换为 Prometheus 抓取文本。 |
| Spring Boot Actuator 与 Prometheus | 实际部署中由 Actuator 暴露 `/actuator/prometheus`，由 Prometheus 定期抓取。 |

## 接入步骤

1. 使用稳定的仓库标识作为 `warehouse` 标签。订单号适合记录在业务日志或追踪里。每个标签组合都会增加时间序列，聚合看板宜使用值域有限的维度。[Prometheus 标签约定](https://prometheus.io/docs/practices/naming/#labels)
2. 在注册业务指标之前安装过滤器。这里匹配 Micrometer 名称前缀 `shipment.completed`，将 `warehouse` 的不同值限制为三个，超过上限时使用 `MeterFilter.deny()`。被拒绝的注册返回空操作计数器，更新会被丢弃。[Micrometer MeterFilter](https://docs.micrometer.io/micrometer/reference/concepts/meter-filters.html)
3. Spring Boot 可以把同一个过滤器配置为 `MeterFilter` Bean，并使用 Spring 管理的注册表。Prometheus 抓取 Actuator 端点时会看到该注册表接受的序列。[Spring Boot 指标定制](https://docs.spring.io/spring-boot/reference/actuator/metrics.html#actuator.metrics.customizing) · [Actuator 抓取实验](../micrometer-actuator-timer/README.md)

```java
registry.config().meterFilter(MeterFilter.maximumAllowableTags(
        "shipment.completed", "warehouse", 3, MeterFilter.deny()));
```

上限按该过滤器先看到的值占用，可预先注册固定仓库。需要固定名单时，在指标注册前校验仓库标识。每个应用实例的注册表独立计算上限，Prometheus 收到的序列数也受实例数量和其他标签维度影响。

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。在仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/micrometer-prometheus-tag-budget/pom.xml clean test
```

测试使用 Micrometer 的真实 `PrometheusMeterRegistry.scrape()` 接口读取抓取文本。它先登记东、西、北三个仓库，再尝试为第四个仓库 `unexpected` 登记发货计数器。该计数器未进入注册表，尝试增加的 7 次也没有进入抓取结果。之后给已有的东仓计数器增加 4 次，累计从 1 变成 5。测试还给另一项健康检查计数器使用相同的测试标签值，核对前缀范围。[测试代码](src/test/java/io/github/middlewarelab/micrometertags/WarehouseTagBudgetTest.java)

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 Micrometer 1.18.0 上实测，1 项测试通过。本实验直接验证注册表的输出，无需启动 Prometheus 或 HTTP 服务。

```text
shipment_completed_total{warehouse="east"} 5.0
shipment_completed_total{warehouse="north"} 3.0
shipment_completed_total{warehouse="west"} 2.0
shipment_health_checks_total{warehouse="unexpected"} 1.0
```

## 官方资料

- [Micrometer 1.18.0 发布记录](https://github.com/micrometer-metrics/micrometer/releases/tag/v1.18.0) · [Prometheus 注册表和抓取接口](https://docs.micrometer.io/micrometer/reference/implementations/prometheus.html)
