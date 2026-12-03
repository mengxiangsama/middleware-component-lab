# Spring Framework 限制同一时刻调用报价接口的数量

## 在项目中解决什么问题

结算服务查询承运商报价。供应商接口变慢时，多个询价可能长时间占用调用线程和下游连接。Spring Framework 的 `@ConcurrencyLimit` 可以在调用 Bean 方法前限制正在执行的次数。本例允许两个正在处理的请求，第三个立即返回 Java 异常。已有请求结束后，新请求可继续调用。[Spring Resilience](https://docs.spring.io/spring-framework/reference/core/resilience.html)

## 怎么使用

1. 引入 [POM](pom.xml) 中的 `org.springframework:spring-context:7.1.0`。在配置类上启用 `@EnableResilientMethods`，让 Spring 处理被标注的方法。[启用注解](https://docs.spring.io/spring-framework/reference/core/resilience.html#resilience-enabling)
2. 把调用报价接口的方法放进 Spring Bean，并为该方法配置拒绝策略。

   ```java
   @ConcurrencyLimit(value = 2, policy = ConcurrencyLimit.ThrottlePolicy.REJECT)
   public Quote quote(String orderId) {
       return supplierClient.quote(orderId);
   }
   ```

3. 调用方通过 Spring 注入的代理调用 Bean。达到上限时，调用方收到 `InvocationRejectedException`。同一个 Bean 内部自调用会绕过 Spring 代理。并发额度位于当前应用实例，多个实例需要共享供应商总额度时可另看 [Redisson + Valkey](../redisson-shared-rate/README.md)。[ConcurrencyLimit API](https://docs.spring.io/spring-framework/docs/7.1.0/javadoc-api/org/springframework/resilience/annotation/ConcurrencyLimit.html)

## 怎么运行和验证

准备 JDK 17 和可下载 Maven 依赖的网络。从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/spring-concurrency-limit/pom.xml clean test
```

[JUnit 实验](src/test/java/io/github/middlewarelab/spring/QuoteConcurrencyTest.java)在本机环回地址启动临时 HTTP 供应商服务。前两次请求到达后由同步门闩保持在途，两次业务结果随后都能正常读出。请求计数在 HTTP 服务端计算。

| 操作 | 核对结果 |
| --- | --- |
| 前两个订单同时询价 | 供应商已收到两个请求，两个调用均在途 |
| 第三个订单询价 | Spring 抛出 `InvocationRejectedException`，供应商计数还是 2 |
| 放行前两个请求后再询价 | 两个旧报价及新报价均返回成功，供应商共收到 3 次请求 |

在 macOS 26.5 ARM64、OpenJDK 17.0.16、Spring Framework 7.1.0 上实测通过。实验验证代理方法的并发拒绝和额度归还。调用返回的是 Java 结果或异常，Web 层可按项目约定把拒绝情况映射为 HTTP 响应。[Spring Framework 7.1.0](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0)
