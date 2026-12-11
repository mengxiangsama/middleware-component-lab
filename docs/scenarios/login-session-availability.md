# Redis 登录会话故障与恢复

**解决什么业务问题？** 用户已经登录，保存登录态的 Redis 暂时不可用时，是否应该跳回登录页；恢复后原会话还能否继续使用；退出失败能否宣称已退出；命令成功但响应丢失时怎样核对和重试。

**建议怎么使用？** 已有 Redis 会话的应用，先在鉴权边界区分「会话不存在」和「会话存储不可用」。前者要求重新登录，后者暂时拒绝需要鉴权的操作并提示重试，保留客户端凭据。恢复后重新查询，只有会话仍存在且未过期才继续访问。Redis 尚未恢复时，重新登录通常也依赖同一存储，不能把重登当作故障恢复办法。

## 方案与选型

| 已收录方案 | 适用条件和推荐理由 | 取舍及证据 |
| --- | --- | --- |
| Redis 保存不透明会话，HTTP 层区分故障与失效 | 已有 Redis 登录态、需要服务端统一撤销；先补清晰的错误映射，避免故障时批量清凭据 | [Redis 故障例程](../../labs/redis-session-outage/README.md)用真实 Redis 和 HTTP 验证停机、原数据恢复、空库恢复、退出重试及成功响应丢失；是 Python 最小适配器，不是 Spring 过滤器或完整账号系统。 |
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
- **登录写入结果未知。** `SET` 超时不能证明没有写入。本例不向客户端签发未确认的令牌、不自动重试写入；可能留下的不可达会话由固定 TTL 回收。[应答丢失验证](#response-loss)已覆盖真实 SET 成功后连接被关闭的窗口；没有验证保持连接的读取超时或所有网络故障。
- **退出可以按同一令牌重试。** `DEL` 已执行但响应丢失时结果未知，重试删除同一个会话具有幂等性；不能生成新会话来补偿退出。已通过鉴权并正在执行的请求，不会被一次删除追溯取消，高风险操作应另设计提交前校验和业务幂等。
- **故障恢复后仍要查状态。** 保留数据不等于永远有效，停机期间可能已过期；空库、淘汰或恢复缺少会话时需要重登。本例没有验证 maxmemory 淘汰、高并发登录/退出竞争或真实账号禁用。
- **高可用与持久化另行验收。** Redis Sentinel 可以故障切换，但异步复制可能丢失已确认写入，包括新会话或撤销；本例的单实例保留/空库恢复不等于 Sentinel 联调、崩溃持久性或零丢失保证。[官方边界](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/)

<a id="response-loss"></a>
## 命令已执行，但成功响应没有到客户端

真实例程用[测试专用 RESP2 转发器](../../labs/redis-session-outage/fault_relay.py)，将应用的命令原样发往本轮 Redis，读到完整成功响应后只丢弃一次响应并关闭客户端连接。它用于制造异常，不是上线必须添加的中间件。应用和直连核对使用不同 Redis 连接；不能拿一次 `sendall` 成功或代理计数代替键状态。

| 故障窗口 | 应用看到什么 | 真实 Redis 状态与恢复 |
| --- | --- | --- |
| 登录 SET 的 `+OK` 已到代理，未到应用 | `/login` 返回 503，不签发未确认的令牌；失败命令只转发一次 | 独立连接发现恰好一个新会话，用户值正确、有正 TTL。它是孤立会话，由 TTL 回收；测试只为加速等待将该隔离键 TTL 缩为一秒，实际等到删除，不声称等待了默认 120 秒。 |
| 鉴权 GET 的成功响应丢失 | `/me` 返回 503，不能把读取失败当作会话不存在；只转发一次 GET | 独立连接仍读到原会话；后续显式请求可以重连，同一令牌恢复 200。零自动重试不等于永远不再建立连接。 |
| 退出 DEL 的 `:1` 已到代理，未到应用 | `/logout` 返回 503 和 `logout_unconfirmed`，不宣称撤销结果已确认 | 独立连接读到键已不存在，旧令牌访问为 401。用同一令牌显式再退出，两次均读到 Redis `:0` 并返回 204；没有重建会话或换令牌补偿。 |

运行命令仍为上方 `verify.sh`，实际断言与输出见[例程](../../labs/redis-session-outage/README.md)。计数分别核对失败命令没有自动重发，业务状态另行直连核对。这里注入的是「成功响应被丢弃并主动断连」，不是读取超时、网络黑洞、Redis 停机或主从切换；停机是例程中另一组独立验证。退出503只说明调用者未确认结果，不保证旧令牌此时仍有效。

## 版本、日期与证据

- Redis 故障例程：2026-12-09，macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2；真实单实例进程与 HTTP 验证停机拒绝、RDB 原数据恢复、空库重登、退出重试和 TTL 过期。详见[命令及关键输出](../../labs/redis-session-outage/README.md)与[维护记录](../maintenance-log.md)。另以真实 RESP 转发验证 SET/GET/DEL 成功响应被丢弃后断连；未验证故障转移、网络黑洞或 Spring 故障映射。
- Spring Session 例程：2026-12-03，macOS 26.5 ARM64、JDK 17.0.16、Python 3.13.7、Docker 27.3.1、Spring Boot / Session 4.2.0、Spring Security 7.2.0、Redis 8.12.0；只复用原日期及[原验证范围](../../labs/spring-session-redis/README.md)，本轮没有重跑。
- [Redis 会话存储](https://redis.io/docs/latest/develop/use-cases/session-store/) · [SET 与 TTL](https://redis.io/docs/latest/commands/set/) · [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) · [Spring Session Redis](https://docs.spring.io/spring-session/reference/configuration/redis.html)

[场景索引](README.md) · [Redis 与 Spring Session 组件](../components/search-cache.md#redis)

## Servlet 会话过滤器遇到 Redis 中断，如何保留登录凭据？

[Spring Session 4.2.0＋真实 Redis 联调](../../labs/spring-session-redis-filter-outage/README.md) · [过滤器边界](../../labs/spring-session-redis-filter-outage/SessionServer.java)。同一合成会话原有草稿 2 件，停库时未加过滤器返回 500；把边界放在真实 Spring Session 过滤器前，读草稿、改草稿、退出均返回 503，不改 Cookie、不跳登录。原数据恢复后旧 Cookie 仍读到 2 件；真正退出后旧 Cookie 才返回 401。命令 `sh labs/spring-session-redis-filter-outage/verify.sh`。这里用真实 Tomcat 和 Servlet 但没有 Spring Boot/Security，不能替代其部署验证；HTTP 已经提交也不能再改成 503。
