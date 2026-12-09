# Redis 登录会话故障与恢复

**解决什么业务问题？** 用户已经登录，保存登录态的 Redis 暂时不可用时，是否应该跳回登录页；恢复后原会话还能否继续使用；退出失败能否宣称已退出。

**建议怎么使用？** 已有 Redis 会话的应用，先在鉴权边界区分「会话不存在」和「会话存储不可用」。前者要求重新登录，后者暂时拒绝需要鉴权的操作并提示重试，保留客户端凭据。恢复后重新查询，只有会话仍存在且未过期才继续访问。Redis 尚未恢复时，重新登录通常也依赖同一存储，不能把重登当作故障恢复办法。

## 方案与选型

| 已收录方案 | 适用条件和推荐理由 | 取舍及证据 |
| --- | --- | --- |
| Redis 保存不透明会话，HTTP 层区分故障与失效 | 已有 Redis 登录态、需要服务端统一撤销；先补清晰的错误映射，避免故障时批量清凭据 | [Redis 故障例程](../../labs/redis-session-outage/README.md)用真实 Redis 和 HTTP 验证停机、原数据恢复、空库恢复及退出重试；是 Python 最小适配器，不是 Spring 过滤器或完整账号系统。 |
| Spring Session + Spring Security + Redis | Servlet 项目需要跨实例共享 `HttpSession`，可从已有集成起步 | [跨实例会话例程](../../labs/spring-session-redis/README.md)已有登录轮换、草稿共享和退出证据；仍依赖 Redis。历史实验未覆盖存储故障，不能据此声称默认就会返回 503 或保留 Cookie。 |

JWT 本地验签配合独立的刷新、撤销机制，是降低访问令牌对 Redis 依赖的候选，尚未在本场景联调。仓库[密钥轮换实验](../../labs/pyjwt-warehouse-key-rotation/README.md)只证明签名验证的对应范围，不能替代登录、踢人或故障恢复证据。若每次请求仍强制查询 Redis 黑名单，依赖依然存在；候选接续见[待办](backlog.md)。不因一次 Redis 故障就默认要求改用 JWT。

## 组件职责、业务流程及接入位置

- 身份源核验账号密码。例程只用隔离测试账号，真实系统接自己的用户库或身份提供方。
- 登录服务生成随机令牌，将会话通过带 TTL 的 `SET` 写入 Redis；确认成功后才向客户端返回令牌。Redis 负责共享会话、到期和删除，不负责校验用户密码。
- 鉴权中间件在业务控制器前查询 Redis：有有效会话才执行受保护操作；正常查无记录返回 401；存储连接或命令超时返回 503。前端仅在确认失效时进入登录流程，503 时保留凭据、展示重试，不自动循环提交登录。
- 退出端点删除对应会话，确认成功才告诉客户端完成退出。连接失败时返回 503，保留「待重试」状态；不能承诺其他设备或旧令牌已失效。

只读公共页面可以按自身业务继续提供；本例未实现公开接口降级。修改前先检查实际框架的异常处理位置：Spring Session 的会话读取可能发生在过滤器链，不能假设控制器中的异常处理器覆盖全部路径。

## 最小接入与核对

依赖、配置和具体代码见[例程说明](../../labs/redis-session-outage/README.md)。从仓库根运行：

```sh
sh labs/redis-session-outage/verify.sh
```

使用回环地址、独立 Redis 数据目录和随机端口，不连接现有 Redis。核对正常访问为 200；停止该测试进程后，鉴权、合法新登录和退出为 503；原数据恢复且 TTL 有效时旧凭据再次为 200；空库恢复后旧凭据为 401，重新登录后为 200。退出确认后旧凭据及过期凭据均为 401。不能将客户端保留一个字符串当作服务端仍认可会话。

## 失败、竞争与恢复边界

- **连接失败与查无记录分开处理。** 不允许在异常时返回空会话，也不能在鉴权失败时直接放行。503 是本例的应用协议选择，不是 Redis 或 Spring Session 的默认 HTTP 行为。
- **登录写入结果未知。** `SET` 超时不能证明没有写入。本例不向客户端签发未确认的令牌、不自动重试写入；可能留下的不可达会话由固定 TTL 回收。没有实测「写入成功但应答丢失」注入，不能说该异常已验证。
- **退出可以按同一令牌重试。** `DEL` 已执行但响应丢失时结果未知，重试删除同一个会话具有幂等性；不能生成新会话来补偿退出。已通过鉴权并正在执行的请求，不会被一次删除追溯取消，高风险操作应另设计提交前校验和业务幂等。
- **故障恢复后仍要查状态。** 保留数据不等于永远有效，停机期间可能已过期；空库、淘汰或恢复缺少会话时需要重登。本例没有验证 maxmemory 淘汰、高并发登录/退出竞争或真实账号禁用。
- **高可用与持久化另行验收。** Redis Sentinel 可以故障切换，但异步复制可能丢失已确认写入，包括新会话或撤销；本例的单实例保留/空库恢复不等于 Sentinel 联调、崩溃持久性或零丢失保证。[官方边界](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/)

## 版本、日期与证据

- Redis 故障例程：2026-12-09，macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2；真实单实例进程与 HTTP 验证停机拒绝、RDB 原数据恢复、空库重登、退出重试和 TTL 过期。详见[命令及关键输出](../../labs/redis-session-outage/README.md)与[维护记录](../maintenance-log.md)。未验证故障转移、响应丢失或 Spring 故障映射。
- Spring Session 例程：2026-12-03，macOS 26.5 ARM64、JDK 17.0.16、Python 3.13.7、Docker 27.3.1、Spring Boot / Session 4.2.0、Spring Security 7.2.0、Redis 8.12.0；只复用原日期及[原验证范围](../../labs/spring-session-redis/README.md)，本轮没有重跑。
- [Redis 会话存储](https://redis.io/docs/latest/develop/use-cases/session-store/) · [SET 与 TTL](https://redis.io/docs/latest/commands/set/) · [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) · [Spring Session Redis](https://docs.spring.io/spring-session/reference/configuration/redis.html)

[场景索引](README.md) · [Redis 与 Spring Session 组件](../components/search-cache.md#redis)
