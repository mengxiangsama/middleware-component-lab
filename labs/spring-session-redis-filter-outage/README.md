# Spring Session：Redis 停了，不把用户踢回登录页

**解决什么问题？** 用户已经登录，订单草稿是 2 件。会话存储短暂中断时，应用读不到会话，用户不该被提示重新登录或误以为退出成功。存储回来了，如果原会话还在，沿用原 Cookie 应该仍能看到那 2 件。

**怎么用？** Servlet 的会话查找和保存可能发生在 Spring Session 过滤器链，不全在 Controller。用更外层的过滤器捕获明确的会话连接失败/命令超时，只在 HTTP 尚未提交时返回可重试的 503；不清除 Cookie、不跳登录，也不让需要会话的操作放行。正常查不到会话仍返回 401。

## 接到自己的 Servlet 应用

1. 加入 Spring Session 及 Redis 存储组件：本例在 Tomcat 手动注册真实 `SessionRepositoryFilter`，使用 Spring Data Redis `RedisSessionRepository` 及 Lettuce。会话由 Redis 保存；Tomcat 调用过滤器；业务 Servlet 用已有会话读写草稿。Spring Boot 的正常共享会话见[另一份完整例程](../spring-session-redis/README.md)，本例不使用 Boot 或 Spring Security。
2. 将 [StorageBoundary](SessionServer.java) 注册在会话过滤器**之前**，再让鉴权和业务使用包装过的 `HttpSession`。Spring Boot 若移植成 `FilterRegistrationBean`，必须核对实际过滤器顺序，优先于配置的 Spring Session order。只在捕获到已知依赖异常且响应还未提交时，清掉未提交的错误/成功内容与 Cookie、返回 503 和 `Cache-Control: no-store`。已发送响应不能改 HTTP 状态，也不要吞掉未知异常。这里 Spring Redis 是唯一 Redis 调用方；生产若用同一 Redis 存其他数据，应在会话仓库边界标注异常来源，再做统一映射，不把任何业务 Redis 错误都说成会话断了。
3. 页面收到 503 保留原凭据，提示重试；401 才走失效/登录分支。退出接口也只在实际删除得到确认后告诉用户已退出。此次停库模拟不能推断所有超时都未执行，尤其不能推断写已经发出但应答丢了的命令；另见 [SET/DEL 应答丢失](../redis-session-outage/README.md)。
4. 恢复后按同一 Cookie 重查。只有会话仍存在且有效时才能继续；不要用本地旧 Cookie 直接放行。草稿如果要长期保存，应写业务库而不是依赖会话。

## 运行和核对

```sh
sh labs/spring-session-redis-filter-outage/verify.sh
```

Linux x86_64、JDK 21、Python 3、curl、GNU xargs、tar、sha256sum、make 和 C 编译器。脚本从固定版本 [JAR 清单](artifacts.txt)校验依赖，构建临时 Redis，起两个回环 Tomcat 进程做有/无外层过滤器对照。不用 Docker 或 Maven，测试账号是有随机种子保护的回环夹具，不是认证实现。

| 动作 | 实测结果 |
| --- | --- |
| 无 Cookie 查订单草稿 | 401。合法合成会话初始读到 2 件。 |
| 停掉 Redis 之后请求 | 不加边界的 Servlet 返回 500。加边界后，读草稿、试图改成 9 件、退出均返回 503，均无 Set-Cookie 或登录跳转；无凭据的进程健康页仍可访问。 |
| 从本次保存的 RDB 恢复 Redis | 原 Cookie 重新返回 200，仍是 2 件。成功退出令 Cookie 过期，旧 Cookie 再访问为 401。 |

2026-12-11 托管 Debian 13 Linux x86_64 / Java 21.0.13.1 / Tomcat 11.0.27 / Spring Session 与 Spring Data Redis 4.2.0 / Lettuce 7.8.0.RELEASE / Redis 7.4.12；[HTTP 与故障断言](verify_fault.py)。[Spring Session Servlet 指南](https://docs.spring.io/spring-session/reference/http-session.html) · [4.2.0 SessionRepositoryFilter 源码](https://github.com/spring-projects/spring-session/blob/4.2.0/spring-session-core/src/main/java/org/springframework/session/web/http/SessionRepositoryFilter.java)。

**验证边界：** 停止本轮独立 Redis 和恢复手工存下的 RDB；未验证 Spring Boot/Security 过滤器顺序、真正登录、长连接黑洞、响应提交后的恢复、Sentinel、生产故障或高风险操作幂等。
