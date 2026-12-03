# Spring Security 方法授权保护仓库发货

发货服务要同时校验两件事：员工有发货操作权限，并且属于该发货单的仓库。Spring Security 在服务方法进入前检查操作权限，再调用业务授权 Bean，根据发货单的真实仓库判断员工能否发货。

## 怎样接入

1. 引入 `spring-security-config:7.2.0`，在 Spring 配置类上添加 `@EnableMethodSecurity`。将发货服务与仓库授权规则注册为 Spring Bean，调用方通过注入的服务 Bean 发起发货，方法授权由 Spring AOP 代理执行。
2. 在 [发货方法](src/main/java/io/github/middlewarelab/methodsecurity/ShipmentDispatchService.java) 上声明 `@PreAuthorize`。条件同时检查 `shipment:dispatch` 操作权限及授权 Bean 的判断。表达式从 `authentication.name` 取得已认证员工，并用 `@P("shipmentId")` 绑定发货单参数。
3. [仓库授权规则](src/main/java/io/github/middlewarelab/methodsecurity/WarehouseMembership.java) 先根据单号读出发货单所属仓库，再与服务端保存的员工仓库范围核对。通过后才执行服务方法并写入发货状态。

## 运行验证

在仓库根目录使用 JDK 17 运行。测试使用 Spring Framework 7.1.0 的应用上下文和真实代理，认证身份由测试构造，发货状态保存在内存中。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/spring-security-warehouse-method/pom.xml clean test
```

| 调用人 | 请求 | 实测结果 |
| --- | --- | --- |
| 东仓操作员，有 `shipment:dispatch` | 发货东仓单 `SHIP-101` | 成功并写入发货标记 |
| 东仓查看员，只有 `shipment:read` | 发货东仓单 `SHIP-101` | `AuthorizationDeniedException`，发货标记保持为空 |
| 东仓操作员，有 `shipment:dispatch` | 发货西仓单 `SHIP-202` | `AuthorizationDeniedException`，发货标记保持为空 |
| 无认证上下文 | 发货东仓单 `SHIP-101` | `AuthenticationCredentialsNotFoundException`，发货标记保持为空 |

## 官方资料

- [Spring Security 7.2.0](https://github.com/spring-projects/spring-security/releases/tag/7.2.0) · [Spring Framework 7.1.0](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0)
- [方法授权](https://docs.spring.io/spring-security/reference/servlet/authorization/method-security.html) · [Spring AOP 代理](https://docs.spring.io/spring-framework/reference/core/aop/proxying.html)
