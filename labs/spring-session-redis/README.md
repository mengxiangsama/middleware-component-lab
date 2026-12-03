# Spring Session + Redis 共享订单草稿会话

## 在项目中解决什么问题

订单应用有多个 Spring Boot 实例时，浏览器可能在 A 登录后被转到 B。Spring Session 把 Servlet `HttpSession` 存到共同的 Redis，Spring Security 把已登录身份放入会话，浏览器用同一个 `SESSION` Cookie 在两个实例间切换。实验用订单草稿数量验证 B 能接着写入、A 能读到修改，以及从 B 退出后两个实例都拒绝原 Cookie。[Spring Session Redis 指南](https://docs.spring.io/spring-session/reference/guides/boot-redis.html)

## 怎么使用

1. 给 Servlet 应用加入 [POM 中的依赖](pom.xml)，其中 `spring-boot-starter-webmvc` 提供 Servlet 服务，`spring-boot-starter-security` 处理表单登录、CSRF 和退出，`spring-boot-starter-session-data-redis` 自动把 `HttpSession` 接到 Redis。[Spring Boot 4.2.0 版本](https://github.com/spring-projects/spring-boot/releases/tag/v4.2.0)
2. 两个实例指向相同的 Redis 地址、数据库和 `spring.session.data.redis.namespace`。实验沿用默认的 `SESSION` Cookie，并在 [application.properties](src/main/resources/application.properties) 设置五分钟空闲超时。实例标记由 `lab.instance` 指定。验证脚本生成同一个临时买家密码，通过 `LAB_LOGIN_PASSWORD` 传给两个进程。
3. [应用代码](src/main/java/io/github/middlewarelab/session/SessionLabApplication.java) 使用 Spring Security 的 `POST /login` 和 `POST /logout`。它通过 `GET /csrf` 提供实验所需的 CSRF 请求头与令牌，通过 `GET /order-draft` 读取草稿、`POST /order-draft` 更新数量。相同服务的实例使用兼容的会话序列化配置。浏览器访问不同实例时应保留可用于该服务入口的 Cookie。

## 运行与验证

准备 JDK 17、Python 3.10+、Docker 和可下载依赖的网络。在仓库根目录运行。

```sh
python3 -B -u labs/spring-session-redis/verify.py
```

脚本使用 Maven Wrapper 把应用构建到临时目录，按固定镜像摘要启动只映射到回环地址的 Redis 8.12.0，再启动两个独立 JVM 和两个随机 HTTP 端口。验证结束后停止两进程、移除 Redis 容器和临时构建目录。

| 操作 | 核对结果 |
| --- | --- |
| 登录前向 B 查询 | 返回 HTTP 401。 |
| 向 A 登录 | `SESSION` ID 轮换，Redis 会话是 hash，有正数 TTL。 |
| 带新 Cookie 与 CSRF 令牌向 B 写入数量 2 | B 返回买家 `buyer` 和数量 2，A 用同一 Cookie 读到数量 2，Redis hash 有草稿属性。 |
| 用同一会话在 B 退出 | 响应使 Cookie 失效，Redis hash 被删除，主动拿原 Cookie 请求 A、B 均返回 HTTP 401。 |

2026-12-03 在 macOS 26.5 ARM64、OpenJDK 17.0.16、Python 3.13.7 和 Docker Engine 27.3.1 上实测通过，应用使用 Spring Boot 4.2.0、Spring Session 4.2.0、Spring Security 7.2.0，Redis 版本为 8.12.0。两个 JVM 使用不同 PID 与端口，跨实例更新草稿后可读，登录后的会话 TTL 为 300 秒，退出后的旧 Cookie 在 A、B 均返回 401。

验证使用单个 Redis 和顺序 HTTP 请求。示例中的订单草稿和账号用于演示。正式应用从自己的身份源校验账号，将需要长期保存的草稿写入业务数据库，并按部署入口设置 Cookie 域与安全属性。[Spring Session 配置](https://docs.spring.io/spring-session/reference/configuration/redis.html) · [Spring Security 退出](https://docs.spring.io/spring-security/reference/servlet/authentication/logout.html) · [Redis 官方镜像](https://hub.docker.com/_/redis)
