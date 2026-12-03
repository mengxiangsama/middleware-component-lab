# Spring Boot Actuator + 仓库 HTTP 依赖就绪检查

## 项目中解决什么问题

发货实例的 Java 进程正常，但它所负责仓区的库存网关暂时不可用。业务需要在该实例无法处理发货时暂停向它分发新流量，待依赖恢复后重新接收。Actuator 可以在就绪探针中增加仓库依赖检查，同时让存活探针继续检查应用自身状态。

## 怎么一起用

1. 用 Spring Boot 4.2.0 的 Maven 版本管理，引入 `spring-boot-starter-actuator` 和 `spring-boot-starter-webmvc`。Actuator 提供探针和状态聚合，Spring MVC 把探针发布成 HTTP 端点。 [实验 POM](pom.xml)
2. 注册 Bean `warehouseHealthIndicator`，对应的健康项 ID 是 `warehouse`。填写 `warehouse.gateway.availability-uri` 指向该实例可用的轻量接口。示例用 Java HTTP 客户端检查，下游 HTTP 200 映射到 `UP`，其他状态、连接异常或超时映射到 `DOWN`。连接和请求各使用 `warehouse.gateway.timeout=1s` 的配置。 [检查代码](src/main/java/io/github/middlewarelab/warehousereadiness/WarehouseHealthIndicator.java)
3. 保留 Spring 自带的 `readinessState` 和 `livenessState`，只在就绪组追加 `warehouse`。编排器分别检查 `/actuator/health/readiness` 和 `/actuator/health/liveness`。全局 `/actuator/health` 仍汇总已注册的健康项。 [官方探针和外部依赖说明](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.kubernetes-probes.external-state)

```properties
management.endpoint.health.probes.enabled=true
management.endpoint.health.group.readiness.include=readinessState,warehouse
management.endpoint.health.group.liveness.include=livenessState
```

本例适合故障后当前实例确实无法继续处理请求的依赖。对于所有副本共同使用的依赖，先确定故障时是否还能降级处理，避免因同一个依赖短时不可用而同时摘下全部实例。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/actuator-warehouse-readiness/pom.xml clean test
```

实测环境为 macOS ARM64、OpenJDK 17.0.16、Spring Boot 4.2.0 和嵌入式 Tomcat 11.0.27。测试用两个回环随机端口分别运行 Actuator 和仓库 HTTP 服务，改变下游的实际 HTTP 响应并检查两个探针。

| 仓库接口 | 就绪探针 | 存活探针 |
| --- | --- | --- |
| 初始 HTTP 200 | HTTP 200，`UP` | HTTP 200，`UP` |
| 切换为 HTTP 503 | HTTP 503，`warehouse=DOWN`，内建 `readinessState=UP` | HTTP 200，`UP` |
| 恢复 HTTP 200 | HTTP 200，`UP` | HTTP 200，`UP` |

每次就绪检查都向仓库发送一次请求，三次存活检查请求仓库次数为 0。实验范围为同一应用实例里的状态和两个 HTTP 探针，故障由仓库接口的响应触发。 [Actuator 健康分组](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health.groups) · [Spring Boot 4.2.0 发布说明](https://github.com/spring-projects/spring-boot/releases/tag/v4.2.0)
