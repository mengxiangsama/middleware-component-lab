# Redis 登录会话故障与恢复

**解决什么业务问题？** 用户已经登录，保存登录态的 Redis 暂时不可用时，是否应该跳回登录页；恢复后原会话还能否继续使用；退出失败能否宣称已退出；命令成功但响应丢失时怎样核对和重试。

**建议怎么使用？** 已有 Redis 会话的应用，先在鉴权边界区分「会话不存在」和「会话存储不可用」。前者要求重新登录，后者暂时拒绝需要鉴权的操作并提示重试，保留客户端凭据。恢复后重查会话和有效期。若可能恢复了退出之前的快照，还需[独立核对撤销状态](#stale-rdb)，无法核实时不要放行旧会话。如果是[自动切主后旧登录再次生效](#sentinel-failover)，先核对撤销是否已复制。Redis 尚未恢复时，重新登录通常也依赖同一存储，不能把重登当作故障恢复办法。

## 方案与选型

| 已收录方案 | 适用条件和推荐理由 | 取舍及证据 |
| --- | --- | --- |
| Redis 保存不透明会话，HTTP 层区分故障与失效 | 已有 Redis 登录态且恢复时能排除旧撤销记录丢失，或允许恢复时全员重登。区分查空和超时可避免故障时批量清凭据 | [Redis 故障例程](../../labs/redis-session-outage/README.md)用 Python HTTP 适配器和真实 Redis 验证停机、原数据恢复、空库恢复、退出重试、断连和[读取超时](#read-timeout)。 |
| Redis + 同机 SQLite 活跃会话表 | 必须保留其他会话且有独立、可信的当前记录时，按会话核对用户和截止时间 | [两库联调与回退反例](#stale-rdb)。多一次查询，任一必需存储报错均不放行。 |
| Redis Sentinel 自动发现新主，按需叠加独立会话核对 | 主节点停机后仍需恢复登录服务，且能区分短暂不可用与会话失效 | [实测切主丢失已确认的退出和新登录](#sentinel-failover)。自动发现新主不能保证已确认写入都存在。[只剩一票时先恢复多数](#sentinel-quorum)。 |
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

使用回环地址、独立 Redis 数据目录和随机端口，不连接现有 Redis。核对正常访问为 200；停止该测试进程后，鉴权、合法新登录和退出为 503；未丢失撤销记录的原数据恢复且会话仍有效时旧凭据再次为 200；空库恢复后旧凭据为 401，重新登录后为 200。单实例未回退、撤销记录完整时，已退出或过期的凭据为 401。不能将客户端保留一个字符串当作服务端仍认可会话。

## 失败、竞争与恢复边界

- **连接失败与查无记录分开处理。** 不允许在异常时返回空会话，也不能在鉴权失败时直接放行。503 是本例的应用协议选择，不是 Redis 或 Spring Session 的默认 HTTP 行为。
- **登录写入结果未知。** `SET` 超时不能证明没有写入。本例不签发未确认的令牌，也不自动重试写入。可能留下的不可达会话由固定 TTL 回收。已分别验证真实 SET 成功后[连接被关闭](#response-loss)和[连接保持但读取超时](#read-timeout)。
- **退出可以按同一令牌重试。** `DEL` 已执行但响应丢失时结果未知，重试删除同一个会话具有幂等性；不能生成新会话来补偿退出。已通过鉴权并正在执行的请求，不会被一次删除追溯取消，高风险操作应另设计提交前校验和业务幂等。
- **故障恢复后仍要查状态。** 保留数据不等于永远有效，停机期间可能已过期；空库、淘汰或恢复缺少会话时需要重登。本例没有验证 maxmemory 淘汰、高并发登录/退出竞争或真实账号禁用。
- **分别核实切主和会话状态。** [Sentinel 实验](#sentinel-failover)覆盖异步复制丢写。单实例恢复和自动切主都不能保证已经确认的写入永不丢失。[官方边界](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/)

<a id="response-loss"></a>
## 命令已执行，但成功响应没有到客户端

真实例程用[测试专用 RESP2 转发器](../../labs/redis-session-outage/fault_relay.py)，将应用的命令原样发往本轮 Redis，读到完整成功响应后只丢弃一次响应并关闭客户端连接。它用于制造异常，不是上线必须添加的中间件。应用和直连核对使用不同 Redis 连接；不能拿一次 `sendall` 成功或代理计数代替键状态。

| 故障窗口 | 应用看到什么 | 真实 Redis 状态与恢复 |
| --- | --- | --- |
| 登录 SET 的 `+OK` 已到代理，未到应用 | `/login` 返回 503，不签发未确认的令牌；失败命令只转发一次 | 独立连接发现恰好一个新会话，用户值正确、有正 TTL。它是孤立会话，由 TTL 回收；测试只为加速等待将该隔离键 TTL 缩为一秒，实际等到删除，不声称等待了默认 120 秒。 |
| 鉴权 GET 的成功响应丢失 | `/me` 返回 503，不能把读取失败当作会话不存在；只转发一次 GET | 独立连接仍读到原会话；后续显式请求可以重连，同一令牌恢复 200。零自动重试不等于永远不再建立连接。 |
| 退出 DEL 的 `:1` 已到代理，未到应用 | `/logout` 返回 503 和 `logout_unconfirmed`，不宣称撤销结果已确认 | 独立连接读到键已不存在，旧令牌访问为 401。用同一令牌显式再退出，两次均读到 Redis `:0` 并返回 204；没有重建会话或换令牌补偿。 |

运行命令仍为上方 `verify.sh`，实际断言与输出见[例程](../../labs/redis-session-outage/README.md)。这一组由中继主动断连，应用捕获 `ConnectionError`。退出返回 503 只说明调用者未确认结果，旧令牌可能已经失效。

<a id="read-timeout"></a>
## Redis 连接还在，鉴权读取超时要清登录态吗？

**先拒绝本次受保护操作，保留凭据并提示稍后重试。** 在[鉴权入口](../../labs/redis-session-outage/app.py)将 Redis 读取超时映射为 503。用同一个令牌重查，应用收到真实空值后才按会话失效处理。仅凭超时无法判断当时有没有会话。

| 中继已收到的 Redis 回复 | 暂扣回复时 | 恢复后如何核对 |
| --- | --- | --- |
| GET 有用户记录 | `/me` 返回 503，不放行 | 同一令牌重查返回 200 |
| 退出已删除会话，GET 返回空值 | `/me` 仍返回 503，不提前清凭据 | 收到空值后返回 401 |
| SET 成功 | 登录返回 503，不发令牌，孤立会话由 TTL 回收 | 本例确认孤立键过期后再登录，成功创建新会话 |
| DEL 删除一条 | 返回 503 和 `logout_unconfirmed` | 用原令牌重复退出两次均为 204，后两次实际删除数都是 0 |

[测试断言](../../labs/redis-session-outage/verify.py)分别检查真实异常类型、命令次数和直连键状态。配置的 0.3 秒是该例的 socket 读取超时，项目应按实际请求预算配置。已验证单实例回环连接上的回复暂扣，未覆盖网络黑洞、主从切换或 Spring 的读取超时映射。

<a id="stale-rdb"></a>
## 已退出的设备在 Redis 恢复后又能访问，怎样保留另一台设备的登录？

**先核对快照时间和独立的退出记录。** RDB 早于退出时，恢复出来的会话即使 TTL 为正也可能已经被撤销。只有 Redis 且不能排除回退时，应隔离过旧的会话数据，按空库恢复让用户重登。本库已实测空库重登，未自动判断快照是否可信。

已有单机应用若要按会话保留登录，可让所有请求共用一份不会随 Redis 一起回退的 [SQLite 活跃会话表](../../labs/redis-session-outage/active_sessions.py)。[HTTP 适配器](../../labs/redis-session-outage/app.py)在两边确认创建后才发令牌。访问要同时查到未过期的同一会话和用户。退出先从表里删除该会话，再删 Redis 键。后者失败仍返回 503，按原令牌重试，不影响同账号其他会话。多一次存储访问，也增加了一个可能不可用的依赖。

从仓库根运行 `sh labs/redis-session-outage/verify.sh`，需 Python 3.10+（含 sqlite3、venv、pip）、编译工具和下载网络。2026-12-14 在单机 Redis 7.4.2、redis-py 5.2.1、SQLite 3.50.4 上实测。退出返回 204 后，恢复旧 RDB 使单库对照从 401 变回 200。保留当前表时，已退出的 A 仍为 401，未退出的 B 为 200。快照以后才建立的会话没有 Redis 键，需重登。

**若两边都回到退出前，A 也会恢复成 200。** 这套做法要求独立记录可信。文件缺失或锁超时不能改成只查 Redis。这次快照实验未覆盖多主机共用撤销记录、自动切换或已通过鉴权的在途请求。见[实测步骤](../../labs/redis-session-outage/verify.py)、[具体配置、失效条件和输出](../../labs/redis-session-outage/README.md#stale-rdb)。

<a id="sentinel-failover"></a>

## 退出收到 204，Sentinel 切主后旧登录又能用，怎么办？

**建议怎么使用？** 先分清登录是否丢失和退出是否丢失。已收到成功响应的删除若还没复制，副本提升后可能保留旧会话。要自动发现新主，可以用 Sentinel。要让退出继续生效并保留另一台设备，还需能独立核对当前授权。只有各入口共用同一份可信当前表时，才采用下面的单机方案。

1. 认证服务通过 [redis-py 的主节点发现](../../labs/redis-session-outage/verify_sentinel.py)连接 Redis。[HTTP 适配器](../../labs/redis-session-outage/app.py)同时检查 [SQLite 会话表](../../labs/redis-session-outage/active_sessions.py)。登录两边确认后才签发，鉴权要求同一会话、用户和有效期都匹配。切主后新登录若缺少 Redis 键，即使表中有记录也要重登。
2. 退出先从当前表撤销该令牌，再删 Redis 键。只影响本次登录。切主窗口无法确认删除就返回 503，按原令牌重试，不重新创建会话。存储不可用时不清登录凭据，也不继续放行。已完成鉴权的业务需另行控制并发和撤销。
3. 切换后核实两台存活哨兵返回的新主地址、客户端实际连接和会话 TTL，再用原令牌核对 `GET /me`。当前表不可读取时，不能退回仅查 Redis。两边数据同时回退见[旧快照反例](#stale-rdb)。

从仓库根运行，需 Python 3.10+、sqlite3、venv、pip、GNU Make、C 编译器、curl、tar 和下载网络。

```sh
sh labs/redis-session-outage/verify.sh --sentinel
```

[配置、故障步骤和结果](../../labs/redis-session-outage/README.md#sentinel-failover) · [运行入口](../../labs/redis-session-outage/verify.sh)。2026-12-21 在 macOS arm64 上用 Redis 7.4.12、redis-py 5.2.1、SQLite 3.50.4 联调。三个 Sentinel 停一个，剩余两个确认副本自动晋升。删除已复制时保持 401。删除未复制时，只查 Redis 从 401 回到 200，核对当前表仍为 401，另一台设备保持 200。退出遇到 503 后重试两次均为 204。仅同机进程和合成账号，未验证多主机撤销同步、整个机房故障或 Spring 客户端切换。

<a id="sentinel-quorum"></a>

## 三个哨兵只剩一个，主库停机后为什么登录一直报 503？

**解决什么业务问题？** 主库可用时新用户还能登录，但停主后副本迟迟不接管。手机在此时退出，能否让电脑继续使用原会话？

**建议怎么使用？** 分开查自动切换能力和实际鉴权。先核对已知哨兵数、`SENTINEL CKQUORUM lab-sessions` 和主库读写，再查副本角色、客户端实际连接和会话授权。缺票时优先恢复哨兵多数。不要把 503 当作登录过期，也不要直接改读副本放行。

| 现象 | 处理 |
| --- | --- |
| 只剩一票，主库仍在 | 本例新的 redis-py 客户端仍能登录和鉴权。告警并恢复冗余，无需让全部用户重登。 |
| 只剩一票，主库也停 | 三台中一票达不到 2 票的客观下线门槛。即使从启动就设为 1，也会因选举缺少多数而中止。登录、鉴权、退出均返回 503。 |
| 已恢复第二票 | 核对两台哨兵所指的新主、连接和原会话。仅在各入口共用同一份可靠当前表时，才能用本例区分撤销和仍有效的登录。 |
| 仍有两票，切主成功却恢复了已退出的登录 | 查[已确认删除未复制](#sentinel-failover)。没有自动切换需求时，可先看[单库恢复与撤销](#stale-rdb)。 |

认证服务使用 [Sentinel 主连接池](../../labs/redis-session-outage/verify_sentinel.py)，在 [HTTP 入口](../../labs/redis-session-outage/app.py)同时核对 Redis 和同机 SQLite。退出先撤销该令牌的本地授权，再删 Redis 键。删除未确认时保留凭据，恢复后按原令牌有限重试。不要按账号删除其他设备的键。已通过鉴权的并发操作需另行保护。

在仓库根运行，依赖与上面的切主实验相同。

```sh
sh labs/redis-session-outage/verify.sh --quorum
```

[故障脚本](../../labs/redis-session-outage/verify_quorum.py) · [配置、判据与实测输出](../../labs/redis-session-outage/README.md#sentinel-quorum)。2026-12-21，macOS arm64、Redis 7.4.12、redis-py 5.2.1、SQLite 3.50.4。两组都在恢复原身份的第二台哨兵后自动切主。手机和电脑的键均在新主上，手机鉴权 401、电脑 200。手机重试退出两次都是 204，电脑仍为 200。仅同机进程停机，未验证多主机撤销同步、网络分区、旧主重新加入或 Spring 客户端。

## 版本、日期与证据

- 2026-12-14 在 macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2 实测[保持连接读取超时与断连对照](../../labs/redis-session-outage/README.md#read-timeout)，同时回归停机、恢复、退出和过期。验证范围为 Python HTTP 适配器与单 Redis。
- Redis 故障例程：2026-12-09，macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2；真实单实例进程与 HTTP 验证停机拒绝、RDB 原数据恢复、空库重登、退出重试和 TTL 过期。详见[命令及关键输出](../../labs/redis-session-outage/README.md)与[维护记录](../maintenance-log.md)。另以真实 RESP 转发验证 SET/GET/DEL 成功响应被丢弃后断连；当时未验证故障转移、网络黑洞或 Spring 故障映射。
- Spring Session 例程：2026-12-03，macOS 26.5 ARM64、JDK 17.0.16、Python 3.13.7、Docker 27.3.1、Spring Boot / Session 4.2.0、Spring Security 7.2.0、Redis 8.12.0；只复用原日期及[原验证范围](../../labs/spring-session-redis/README.md)，本轮没有重跑。
- [Redis 会话存储](https://redis.io/docs/latest/develop/use-cases/session-store/) · [SET 与 TTL](https://redis.io/docs/latest/commands/set/) · [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) · [Spring Session Redis](https://docs.spring.io/spring-session/reference/configuration/redis.html)

[场景索引](README.md) · [Redis 与 Spring Session 组件](../components/search-cache.md#redis)

## Servlet 会话过滤器遇到 Redis 中断，如何保留登录凭据？

[Spring Session 4.2.0＋真实 Redis 联调](../../labs/spring-session-redis-filter-outage/README.md) · [过滤器边界](../../labs/spring-session-redis-filter-outage/SessionServer.java)。同一合成会话原有草稿 2 件，停库时未加过滤器返回 500；把边界放在真实 Spring Session 过滤器前，读草稿、改草稿、退出均返回 503，不改 Cookie、不跳登录。原数据恢复后旧 Cookie 仍读到 2 件；真正退出后旧 Cookie 才返回 401。命令 `sh labs/spring-session-redis-filter-outage/verify.sh`。这里用真实 Tomcat 和 Servlet 但没有 Spring Boot/Security，不能替代其部署验证；HTTP 已经提交也不能再改成 503。

<a id="sliding-session"></a>

## 用户活动延长登录，退出后的迟到续期不能把会话写回来

使用固定 TTL 更便于管理；必须滑动续期时，鉴权入口在 Redis 一次读取和更新当前会话的过期点，不在请求末尾将旧值写回。需要硬上限时，续期不超过这次登录的固定截止。退出只删除本会话；已经获准的在途业务需要独立的取消或二次校验规则。

[接入说明、命令与实测](../../labs/redis-session-outage/README.md#sliding-session) · [原子续期脚本](../../labs/redis-session-outage/touch-session.lua) · [独立连接断言](../../labs/redis-session-outage/verify_touch.py)。Redis 7.4.12 实测两种先后顺序和过期不会让旧会话恢复，另一设备不掉线；未验生产接入或集群故障转移。
