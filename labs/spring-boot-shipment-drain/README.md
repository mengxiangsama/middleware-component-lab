# Spring Boot + Actuator 发货服务下线与请求排空

## 在项目中解决什么问题

发货服务发布新版本时，旧实例需要先从流量入口摘下，再让已经进入处理的请求完成。Actuator 的就绪探针用于通知流量入口。嵌入式 Tomcat 和 Spring Boot 的优雅停机负责排空旧实例的在途请求。

## 怎么使用

1. Maven 工程引入 `spring-boot-starter-webmvc` 和 `spring-boot-starter-actuator`。打开健康探针组，让流量入口查询 `/actuator/health/readiness`，用 `/actuator/health/liveness` 判断应用进程是否仍然存活。[Spring Boot Actuator 探针](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes)
2. 在受控下线流程通知应用拒收新流量。实验先发布 `ReadinessState.REFUSING_TRAFFIC`，从 HTTP 核对就绪返回 503、存活仍为 200。实际环境需给编排器及流量入口时间观察状态变化。
3. 启用优雅停机并配置等待预算。应用上下文开始关闭时，Tomcat 停止接收新连接，先等待已经进入的请求。容器终止宽限期要覆盖下线及等待阶段。[Spring Boot 优雅停机](https://docs.spring.io/spring-boot/reference/web/graceful-shutdown.html) · [Kubernetes Pod 停止流程](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/#pod-termination)

```yaml
server:
  shutdown: graceful
spring:
  lifecycle:
    timeout-per-shutdown-phase: 8s
management:
  endpoint:
    health:
      probes:
        enabled: true
```

## 怎么运行和验证

准备 JDK 17，在仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/spring-boot-shipment-drain/pom.xml clean test
```

测试在回环随机端口启动真实 Spring Boot 和 Tomcat。发货查询先进入 Controller，并由闩锁暂时挂起。把就绪状态切换为拒收后，继续检查两个探针。然后关闭应用上下文，观察新连接被拒绝，再放行原请求。

| 阶段 | 实测结果 |
| --- | --- |
| 服务就绪时 | 就绪探针返回 HTTP 200。 |
| 显式切换就绪为拒收 | 就绪返回 HTTP 503，存活返回 HTTP 200，原发货请求仍在等待。 |
| Tomcat 开始关闭 | 新回环 TCP 连接被拒绝，关闭操作仍在等待原请求。 |
| 放行原发货请求 | 原请求收到 HTTP 200 及 `shipment-101:READY`，应用随后停止。 |

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16 与 Spring Boot 4.2.0 实测。实验使用应用上下文关闭触发排空，验证范围为单进程、回环 HTTP 与两个 Actuator 探针。[验证代码](src/test/java/io/github/middlewarelab/drain/ShipmentDrainTest.java) · [Spring Boot 4.2.0 发布记录](https://github.com/spring-projects/spring-boot/releases/tag/v4.2.0)
