# Spring MVC + Spring Boot 4 订单 API 版本

## 在项目中解决什么问题

订单接口要把简单的 `status` 字符串升级为带代码和展示名的 `state` 对象。旧客户端仍依赖原字段，新客户端希望逐步切换。同一个 `GET /orders/{id}` 可以由 Spring MVC 按版本请求头选择不同的控制器方法，Spring Boot 负责配置版本规则和启动 HTTP 服务。

## 怎么使用

1. 使用 JDK 17 和 Spring Boot 4.2.0，加入 `spring-boot-starter-webmvc`。本例由 Spring Boot 管理 Spring MVC 7.1.0 和嵌入式 Tomcat 11.0.27。[Maven 配置](pom.xml)
2. 配置 Spring MVC，从 `API-Version` 读版本，缺省时使用 1.0。[配置文件](src/main/resources/application.properties) · [Spring Boot 版本配置](https://docs.spring.io/spring-boot/4.2/reference/web/servlet.html#web.servlet.spring-mvc.api-versioning)

   ```properties
   spring.mvc.apiversion.use.header=API-Version
   spring.mvc.apiversion.default=1.0
   ```

3. 在同一路径的控制器方法上分别设置 `@GetMapping(version = "1.0")` 和 `@GetMapping(version = "2.0")`，分别返回两种 JSON。成功响应通过 `varyBy("API-Version")` 带上 `Vary`，让可缓存响应按版本请求头区分。[订单控制器](src/main/java/io/github/middlewarelab/apiversion/OrderController.java) · [Spring MVC 版本](https://docs.spring.io/spring-framework/reference/7.1/web/webmvc/mvc-config/api-version.html) · [HTTP Vary](https://www.rfc-editor.org/rfc/rfc9110.html#section-12.5.5)

## 怎么运行和验证

从仓库根目录运行。[集成测试](src/test/java/io/github/middlewarelab/apiversion/OrderApiVersionTest.java) 会在本机随机端口启动 Tomcat，用 Java HttpClient 发送真实请求。

```sh
./mvnw -B -ntp -f labs/spring-mvc-api-version/pom.xml clean verify
```

| `GET /orders/101` 的版本 | 状态 | JSON |
| --- | --- | --- |
| 默认版本或显式 `1.0` | 200 | `{"id":101,"status":"PAID"}` |
| `2.0` | 200 | `{"id":101,"state":{"code":"PAID","label":"Paid"}}` |
| `3.0` 或 `malformed` | 400 | Spring MVC 拒绝请求。 |

成功响应均带 `Vary: API-Version`。想从命令行观察响应头和返回值，可以在上述构建后直接运行应用。

```sh
java -jar labs/spring-mvc-api-version/target/spring-mvc-api-version-lab-1.0.0-SNAPSHOT.jar \
  --server.address=127.0.0.1 --server.port=18080
```

另开终端请求该订单。应用终端使用 `Ctrl+C` 退出。

```sh
curl -i http://127.0.0.1:18080/orders/101
curl -i -H 'API-Version: 2.0' http://127.0.0.1:18080/orders/101
curl -i -H 'API-Version: 3.0' http://127.0.0.1:18080/orders/101
```

2026-12-01 在 macOS 26.5 ARM64 和 OpenJDK 17.0.16 上实测，四项集成测试通过。另运行打包后的 JAR，对照五个请求的状态、两个 JSON 结构和成功响应的 `Vary`。

## 官方资料

- [Spring Boot 4.2.0 发行记录](https://github.com/spring-projects/spring-boot/releases/tag/v4.2.0) · [Spring Framework 7.1.0 发行记录](https://github.com/spring-projects/spring-framework/releases/tag/v7.1.0)
- [ApiVersionConfigurer 源码](https://github.com/spring-projects/spring-framework/blob/v7.1.0/spring-webmvc/src/main/java/org/springframework/web/servlet/config/annotation/ApiVersionConfigurer.java)
