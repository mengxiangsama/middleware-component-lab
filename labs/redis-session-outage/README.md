# Redis 登录态不可用与恢复

**解决什么业务问题？** 用户已经登录，Redis 暂时停机时应提示服务不可用，还是清除登录态、让用户重新登录？退出请求失败后能否声称已经退出？

**建议怎么使用？** 已经采用 Redis 保存不透明会话令牌时，在认证适配器区分「Redis 成功读到空值」与「Redis 命令失败」。前者返回 401；后者返回 503，客户端保留令牌并提示稍后再试。重新登录本身也依赖 Redis 写入，停机时不能用反复登录解决故障。需要自动切主时，先核对[副本是否收到退出删除](#sentinel-failover)。若恢复的快照早于退出，见[保持已退出会话失效](#stale-rdb)的两库对照。

## 组件分工与接入位置

- [app.py](app.py) 是 Python 标准库 HTTP 服务和认证适配器。测试身份由启动参数传入；正式应用应换成自己的身份源。它使用随机 256 位不透明 Bearer 令牌，不发送或清除 Cookie。
- redis-py 5.2.1 连接 Redis；显式配置连接与读取超时各 0.3 秒、`Retry(NoBackoff(), 0)`，不自动重试认证读写。Redis 命令失败映射为后端不可用，不能把 Redis 认证配置错误、只读或存储错误当作用户未登录。
- Redis 7.4.2 保存 `lab:session:<令牌SHA256>` → 用户标识，`SET ... NX EX 120` 创建固定寿命会话，`GET` 校验，`DEL` 撤销。不使用滑动续期或本地会话缓存。

接到项目中的登录控制器、鉴权中间件和退出控制器。前端对 401 清除无效令牌并进入登录流程，对 503 保留令牌并提示故障。401 附带 `WWW-Authenticate: Bearer`。访问令牌使用 TLS 传输，禁止写入日志；本例仅绑定回环 HTTP，不是公网部署配置。若改用 Cookie，还需要自行处理 Secure、HttpOnly、SameSite 与 CSRF，不能直接照搬 Bearer 交互。

| 路径 | 输入及业务结果 | 故障与重试 |
| --- | --- | --- |
| `POST /login` | JSON `username`、`password`；Redis 确认写入后才返回 200 与 `token`、`expires_in` | 合法身份但 Redis 失败返回 503，不返回令牌；密码错误返回 401 |
| `GET /me` | `Authorization: Bearer <token>`；会话存在时返回 200 与 `user` | 成功读到空值返回 401；Redis 失败返回 503，不降级放行 |
| `POST /logout` | 相同 Bearer；确认 `DEL` 返回后才返回 204 | Redis 失败返回 503、`logout_unconfirmed`；恢复后用同一令牌重试。`DEL` 为 0 或 1 都可返回 204，重复撤销幂等 |

## 最小依赖和运行

需要 Python 3.10+（`sqlite3`、`venv` 与 pip）、C 编译器、GNU Make、curl、tar，以及下载依赖的网络；不需要 Docker、JDK 或共享依赖缓存。从仓库根执行：

```sh
sh labs/redis-session-outage/verify.sh
```

[verify.sh](verify.sh) 在独立临时目录创建 venv，固定安装 `redis==5.2.1`，下载并编译官方 Redis 7.4.2。归档 SHA256 固定为 `4ddebbf09061cbb589011786febdb34f29767dd7f89dbe712d2b68e808af6a1f`，来源见 [Redis 官方摘要表](https://github.com/redis/redis-hashes/blob/master/README)。下载不符立即失败。若已有专用于测试的可执行文件，可跳过下载和编译：

```sh
sh labs/redis-session-outage/verify.sh --redis-server /absolute/path/to/redis-server
```

脚本不连接已运行的 Redis；它选择回环临时端口并创建自己的 Redis 进程。就绪后核对 Redis `INFO server` 的进程 ID，端口若被其他进程抢占则在写入前中止。测试用账号、密码、令牌和数据目录均随机生成，不输出认证材料。

## 核对结果与证据

2026-12-09 在 macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2 上运行真实 HTTP + Redis。首次完整下载运行后，补充退出重试控制和进程归属检查，再完整下载复跑最终版本，并由主维护者独立完整下载复验通过。对应执行逻辑见 [verify.py](verify.py)，最终版关键实测输出：

```text
PASS outage: /me=503, /login=503, /logout=503; no issued token or Set-Cookie; each <2s
PASS retained snapshot: same bearer token returns 200 after restart
PASS outage logout recovery: same token retry=204, repeated retry=204, /me=401
PASS empty store: old token=401; new login=200; logout and repeated logout=204; old token=401
PASS actual Redis expiry: shortened 1s TTL -> /me=401
```

测试先成功登录并验证 TTL，显式 `SAVE` 后停止 Redis，实际向三个 HTTP 端点发请求。保留 RDB 的原目录重启后，同一令牌恢复；把故障时未确认的退出重试完成后，它才失效。随后重新登录，先独立确认新令牌仍然有效，再停止进程、从全新空目录启动 Redis，验证此前有效的令牌变成 401。这避免拿已经退出的令牌充当数据丢失证据。最后另建会话，把真实 Redis TTL 缩到一秒，等 Redis 实际删除后核对 401。

401 只表示会话无效；不能仅凭空值区分过期、主动退出、驱逐、数据丢失等具体原因。临时故障恢复也只有在会话数据仍在且未过期时才可继续使用。RDB 重载验证不等于掉电不丢数据。

### 2026-12-09 增量：Redis 已执行，但成功应答丢失

继续使用上面的环境、版本和同一条 `verify.sh` 命令，新增真实 TCP 应答丢失验证，原有停机与恢复路径同时回归。[fault_relay.py](fault_relay.py) 是仅供验证的回环 TCP 中继：将 redis-py 的 RESP2 命令原样转给本轮 Redis，先读到完整真实响应，再对指定的一次命令关闭客户端连接、丢弃响应。它转发 `CLIENT SETINFO` 等握手，并为协议行、bulk、数组、嵌套深度和整帧设置读取上限；不作为生产代理。

```text
PASS lost SET reply: real +OK dropped; /login=503 without token; SET count=1; one orphan with TTL>0 -> shortened 1s expiry
PASS lost GET reply: /me=503; GET count delta=1; direct session retained; same token retry=200
PASS lost DEL reply: real :1 dropped; /logout=503; direct key absent; DEL count=1; /me=401; explicit retries=204/204, DEL count=3
PASS relay failure cleanup: injected context exception; acceptor/workers and connections closed
```

- **登录结果未知。** 中继从真实 Redis 收到 `+OK` 后断开；HTTP 返回 503 且没有令牌。独立直连相对基线发现恰好一个新会话，用户值正确、TTL 为正，中继仅转发一次 `SET`。随后将这一隔离会话 TTL 缩短到一秒，真实等待键消失；没有等待默认 120 秒，也没有将未返回的令牌输出给测试调用者。
- **读取结果未知。** 已有效的会话在 Redis 中仍存在，但一次 `GET` 的成功 bulk 响应被丢弃，HTTP 返回 503。该次 `GET` 计数只增加一；直连仍读到原用户，同一令牌的下一次显式 HTTP 请求重新成功返回 200。
- **退出结果未知。** 中继收到真实 `DEL :1` 后断开；HTTP 返回 503、`logout_unconfirmed`，独立直连确认会话已经不存在，中继仅转发一次 `DEL`。原令牌查询返回 401，再显式退出两次都返回 204；中继实际收到两次 `DEL :0`，总计三次 `DEL`。这样核对命令实际结果、客户端看到的结果和显式重试次数。

上述计数只覆盖通过此隔离中继发出的应用命令，直连核对不经过它。2026-12-09 这一组读取完整响应后关闭连接，只覆盖断连。当前脚本对该组输出 `PASS disconnect`，另用下组验证读取超时。

<a id="read-timeout"></a>
### 2026-12-14 · TCP 连接保持时，鉴权读取超时与会话查空

**客户端没有收到结果时，不能推断用户已退出。** 这次用同一令牌做两次读取超时。第一次 Redis 仍有会话，第二次已由退出操作删除。两次 HTTP 都必须返回 503 且不带用户信息。保持凭据并允许重试，等收到确定结果再决定是继续访问还是重新登录。

在 macOS 26.5 ARM64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2 上，从仓库根运行 `sh labs/redis-session-outage/verify.sh`。最终版两次独立编译运行都通过。无需额外启动服务。

1. [中继](fault_relay.py)读到完整真实回复后保持两端连接，等待客户端主动关闭。每次故障各有独立的关闭信号。中继的 3 秒保护超时不会产生通过信号。
2. [验证代码](verify.py)调用[应用](app.py)原有的 Redis 客户端，只记录异常类型与先后顺序，再原样抛出异常。断言中继收到回复在先，随后发生一次 `redis.exceptions.TimeoutError`。断连对照则要求 `redis.exceptions.ConnectionError`。每次故障只转发一条目标命令，HTTP 在 2 秒测试预算内返回。0.3 秒为 socket 读取配置，实际耗时会波动。
3. 用独立连接检查键和 TTL。登录 SET 已成功但没有签发令牌，只留下一个有 TTL 的会话，测试将其寿命缩到一秒并等到过期。退出 DEL 已删除一个键，即使接口返回 `logout_unconfirmed`，也继续使用原令牌重试，后两次删除数均为零。

第二次实测的关键输出如下。

```text
PASS disconnect GET: ConnectionError, /me=503, forwarded=1, elapsed=0.001s
PASS timeout SET: TimeoutError, /login=503, forwarded=1, elapsed=0.303s
PASS timeout SET recovery: no token; one orphan with TTL>0 -> shortened 1s expiry
PASS timeout GET: TimeoutError, /me=503, forwarded=1, elapsed=0.302s
PASS timeout GET recovery: session retained; same token retry=200
PASS timeout DEL: TimeoutError, /logout=503, forwarded=1, elapsed=0.302s
PASS timeout GET: TimeoutError, /me=503, forwarded=1, elapsed=0.303s
PASS timeout GET after revocation: withheld nil=503; confirmed miss=401
PASS timeout DEL recovery: key absent; /me=401; explicit retries=204/204, DEL count=3
PASS relay failure cleanup: interrupted while holding PONG; acceptor/workers and connections closed
```

在临时副本把超时组改成收到回复立即断连，HTTP 仍为 503，但 SET 的 `TimeoutError` 断言失败，程序退出码为 1。正常版本还在暂扣真实 PONG 时主动中断测试，检查受阻线程、连接和监听器全部退出。这里验证的是单个回环连接上的指定回复被暂扣，未模拟整条网络链路中断。

[GET 空值语义](https://redis.io/docs/latest/commands/get/) · [redis-py 5.2.1 读取超时处理](https://github.com/redis/redis-py/blob/v5.2.1/redis/_parsers/socket.py#L76-L78) · [连接示例](https://github.com/redis/redis-py/blob/v5.2.1/docs/examples/connection_examples.ipynb) · [回到登录场景](../../docs/scenarios/login-session-availability.md#read-timeout)

<a id="stale-rdb"></a>
## 退出已返回 204，Redis 恢复旧快照后还会认这次登录吗？

**解决什么业务问题？** A 和 B 是同一账号的两次独立登录。退出 A 后要保持 A 失效，又希望 B 在恢复后继续使用。RDB 只记录生成时的状态。快照若早于退出，恢复时即使 Redis 可访问、键仍有 TTL，也缺少后来的删除记录。

**建议怎么使用？** 若可以让所有人重登，恢复时不要重新启用来源过旧的会话集合。若必须保留其他有效会话，且所有请求都在同一台机器上，下面的例程把 SQLite 活跃会话表单独保留，每次访问要求两边都认可。代价是多一次本地查询、登录和退出要写两个存储，SQLite 不可用也会影响服务。**两边都回到退出之前，仍会错误放行。** 无法确认表的时点就暂停恢复旧会话。

### 接入位置与配置

使用上面的 Python 依赖，另需标准库 `sqlite3`。从仓库根运行同一个脚本，它会自动跑原先的 Redis 单库回归和新对照。

```sh
sh labs/redis-session-outage/verify.sh
```

[active_sessions.py](active_sessions.py) 仅在首次准备独立文件时调用 `ActiveSessions.create(path)`。后续用 `ActiveSessions(path)` 打开已有库，传给 [app.py](app.py) 的 `create_server(..., ledger=...)`，或在已有启动参数上加 `--ledger <已准备好的数据库文件>`。登录、鉴权和退出必须路由到同一种模式，使用同一张当前表。两种模式的 Redis 键前缀不同，混用时在错误入口收到 204 也无法确认另一个入口已撤销。示例未验证跨模式迁移。

| 位置 | 两个存储怎样配合 | 结果与恢复 |
| --- | --- | --- |
| 登录 | 生成随机令牌，以带前缀的摘要为键。先用 Redis `SET NX EX`，再向 SQLite 插入键、用户和固定截止时间 | 都成功才签发。第二步失败返回 503，不发令牌。Redis 残留键有 TTL，单独存在无法放行 |
| 鉴权 | Redis 先查会话，再查 SQLite 同键、同用户且截止时间未到的记录 | 任一正常查空、用户不符或已过期返回 401。需要查询的存储报错返回 503。读路径不补建、不续期 |
| 退出 | 先提交 SQLite 删除，再执行 Redis `DEL`，只删当前会话 | 都确认才返回 204。若后一步失败则返回 503，仍按原令牌重试。前一步已提交就不会因旧 Redis 键恢复而放行 |
| 过期清理 | `purge_expired()` 按毫秒截止时间清理 SQLite | 鉴权自己检查截止时间，无需等待清理。本例手动调用，未接调度器 |

每次 SQLite 操作用独立连接和单条自动提交语句，锁等待配置为 0.15 秒，`mode=rw` 避免缺文件时自动建空库。两端没有分布式事务。过期依赖可信时间。若请求已经通过鉴权，退出不会撤回已开始的操作。

### 复跑与判定

[verify.py](verify.py) 的 `verify_restore` 使用合成账号和独立回环服务。先为同一合成用户建立四个会话，保存 Redis RDB 和一份 SQLite 对照备份。退出单库对照会话和双查会话 A，分别确认 HTTP 204、Redis 键消失、访问 401。停服后从保存的 RDB 启动另一个 Redis 进程，重新创建 HTTP 服务。独立连接先核对快照中的四个键仍对应原用户且 TTL 为正，再比较 HTTP 结果。

- 单库对照恢复后从 401 变回 200。保留当前 SQLite 时 A 仍为 401，未退出的 B 为 200。仅在独立对照服务中改用旧 SQLite，A 又变为 200。
- 第四个会话在 Redis 停机时请求退出。SQLite 删除已提交，接口返回 503。恢复后它仍被拒绝，重复两次退出均为 204。快照之后才登录的另一会话只剩 SQLite 记录，返回 401。
- SQLite 独占锁期间，B 的读取和退出、另一次登录都返回 503。核对登录残留键和未签发结果。释放锁后 B 正常。另验临时移走文件不自动创建、用户不匹配，以及把 SQLite 截止时间调至过去而 Redis 键仍有正 TTL。最后两次清理分别删除 1 行和 0 行。

2026-12-14，macOS 26.5 arm64、CPython 3.13.7、redis-py 5.2.1、Redis 7.4.2、SQLite 3.50.4。关键输出如下。

```text
SQLite 3.50.4 restored live Redis sessions=4
PASS restore: Redis-only logout=204, before restore=401, old RDB=200
PASS selective logout: old RDB + current SQLite, A=401, B=200, namespaces isolated
PASS ledger alone: Redis offline=503, newer login missing from RDB=401, no recreation
PASS rollback limit: old RDB + old SQLite, A=200
PASS partial logout: Redis down=503, restored session denied, retries=204/204, B=200
PASS ledger locked: read/logout/login=503, unissued key has TTL, B recovers=200
PASS ledger checks: missing=503, restored=200, wrong user=401, expired=401, sweep=1/0
```

这里只测单机受控恢复，未测主从切换、多主机一致性、掉电或真实身份系统。不能将不同主机各自的本地文件当作统一撤销记录。参考 [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)、[SAVE](https://redis.io/docs/latest/commands/save/)、[SQLite 打开模式](https://sqlite.org/uri.html)、[事务与锁](https://www.sqlite.org/lang_transaction.html)和 [Python SQLite 备份](https://docs.python.org/3.13/library/sqlite3.html#sqlite3.Connection.backup)。[返回场景](../../docs/scenarios/login-session-availability.md#stale-rdb)

## 竞争、失败与未覆盖范围

- 同一令牌固定 TTL；认证读取不续命，重复读取没有写副作用。退出前已完成鉴权的在途请求不会被撤销操作追溯取消。转账等关键业务仍需在业务提交处检查自身授权与约束。
- `SET` 已执行但响应丢失时，客户端不能确认登录结果，本例返回 503；服务端可能留下无人持有、到期删除的会话。上面的增量验证实际覆盖该窗口。用户再次登录会创建新会话，不提供单设备或唯一会话约束。
- `DEL` 可能已执行但响应未知；因此故障时不声称退出成功。恢复后重试同一个 `DEL` 能完成幂等撤销。分别实测停机时未执行和已执行但应答丢失两种路径。
- 客户端若要求立即隐藏个人信息，可以清除本机令牌，但应提示服务端撤销未确认；仅清本机不能证明令牌在其他设备失效。不要在 Redis 故障时启用未经设计的本地鉴权缓存。
- 以上单节点实验未测主从切换或复制丢写，另见 [Sentinel 切主对照](#sentinel-failover)。未测 Redis Cluster、磁盘故障、网络黑洞、并发压测、Spring Session 或 JWT。Spring 项目请另查[正常跨实例共享与退出](../spring-session-redis/README.md)及[Servlet 过滤器遇到 Redis 停机](../spring-session-redis-filter-outage/README.md)。这两项都没有验证这里的读取超时路径。

成功与断言失败均经 `finally` 停止本实验 HTTP 线程与 Redis 进程，删除本轮临时数据目录及测试台账；中继退出时关闭所有活跃的客户端和上游 socket，并等待接收与转发线程结束。另用真实 Redis PING 建立中继连接，确认两个 socket 仍活跃后注入上下文异常；在客户端主动关闭前核对中继线程和连接均已关闭。包装脚本退出时删除自己的 venv、下载、源码和构建目录。没有生成 JAR、容器或镜像，不清理共享缓存。强制 `SIGKILL` 无法运行进程内清理逻辑，需要按保留的任务归属记录人工核对，不能声称已清理。

官方依据：[Redis 会话存储](https://redis.io/docs/latest/develop/use-cases/session-store/) · [持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) · [SET](https://redis.io/docs/latest/commands/set/) · [DEL](https://redis.io/docs/latest/commands/del/) · [redis-py 5.2.1 重试实现](https://github.com/redis/redis-py/blob/v5.2.1/redis/retry.py)

<a id="sliding-session"></a>

## 有操作就延长登录，但退出后不能被迟到请求续活

**解决什么问题？** 登录要有空闲时限，也要有最长有效期。若鉴权先读会话，等业务往下跑时再用 `SET` 写回，会话可能已经被另一个请求退出而删除。这样的续期是重建，不只是延长。

**建议怎么使用？** 不需要滑动时沿用固定 TTL；只需要空闲时限且不设绝对上限时，字符串会话可参考 [GETEX](https://redis.io/docs/latest/commands/getex/)。需要滑动与绝对上限时，在独立命名空间用每次登录生成的新会话号，保存用户与固定绝对截止。登录端一次写入会话和初始过期点；鉴权入口调用[单键 Lua](touch-session.lua)，按 Redis 时间读取，再将过期点设置为「现在加空闲限额」和「最长截止」中更早的一项。旧会话身份绝不重用，退出只删当前会话；续期从不创建键。

1. 初始过期点也必须受绝对截止限制。例程故意注入一条偏长的 TTL 测试失效保护，该配置不是接入建议。按授权策略提供 idle 参数，不接受客户端任意延长。
2. 空会话按 401；连接失败、超时或坏记录不能当成功，应拒绝本次操作并沿用故障路径（如 503）。本轮未把脚本接入现有 HTTP 适配器，复用示例键名时需迁移到新的 Hash 命名空间。
3. 退出先执行时，迟到续期不会重建；续期先执行时，随后退出删除。已经通过鉴权的在途业务不因此被取消。不能把单节点命令有序误当作备份、复制或多活不会回滚，见[旧 RDB 对照](#stale-rdb)。

从仓库根运行下面命令，需 Python 3（含 venv/pip）、curl、tar、make、C 编译器及下载网络。也可用支持相应命令的本机 Redis 发行件替代临时编译，例程仍会启动隔离进程：

```sh
sh labs/redis-session-outage/verify.sh --touch
# 或
sh labs/redis-session-outage/verify.sh --touch --redis-server /absolute/path/to/redis-server
```

**2026-12-17 实测**：OpenAI 托管 Linux x86_64、Redis 7.4.12、redis-py 5.2.1。空闲过期点真正延长，但不超过绝对上限。分别用独立连接按「续期→退出」和「退出→迟到续期」执行，目标键保持不存在，另一设备同账号仍有效。真实空闲过期及 TTL 仍正但绝对截止已到均拒绝，过期后不重建。[断言](verify_touch.py)未验证请求压测/取消、Redis Sentinel、故障回档或线上鉴权。

[Redis 脚本原子性](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [PEXPIREAT](https://redis.io/docs/latest/commands/pexpireat/) · [Redis 7.4.12 上游过期测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/expire.tcl)。

<a id="sentinel-failover"></a>

## 退出已经成功，为什么切主后又能访问？

**解决什么业务问题？** 手机退出收到 204，随即访问返回 401。Redis 主节点故障，Sentinel 把尚未收到删除命令的副本提升为新主。仅从新主查会话，原来的手机可能又能访问。另一台设备仍在使用，不能靠重新写入旧会话或清空全库解决。

**建议怎么使用？** 有自动切主需求时让客户端发现当前主节点。若业务还要求单独撤销某台设备的登录，并且所有入口能使用同一份可信的当前记录，再加[活跃会话核对](#stale-rdb)。切主解决的是可用性，异步复制可能漏掉已经确认的写入，包括创建和删除。如果无法确认记录是否回退，先暂停受影响的授权，按业务策略重新认证。

### 接入位置与取舍

1. 在认证服务启动时构建 [redis-py Sentinel 客户端](verify_sentinel.py)，见 `attach`。配置全部哨兵的地址和同一服务名 `lab-sessions`，用 `master_for` 提供连接池。将它传入 [HTTP 适配器](app.py)的 `create_server(..., store=...)`，鉴权和退出均使用主库。示例连接和读超时各 0.3 秒，单次命令不自动重试。切换后仍用原客户端，连接失败时上层区分 503 与 401。
2. 需要逐会话复核时，在部署阶段单独创建 [SQLite 活跃会话表](active_sessions.py)。运行时打开已有文件传给 `ledger`，禁止缺文件时自动新建。每次登录生成新令牌，Redis 创建成功后再登记用户和固定截止时间。两边都确认才签发。两步之间没有分布式事务，孤立 Redis 键由 TTL 清理，缺少 Redis 键也不能靠 SQLite 单边续登。
3. 在受保护业务前，只有 Redis 命中且当前表中同一会话、用户和有效期都匹配才放行。退出先移除表中该会话，再删除 Redis 键。后一步失败返回 503，保留待重试状态，用原令牌重试删除。表中授权已移除时，即使切主后发现旧键也不能通过。其他设备有自己的会话号。已通过鉴权的在途请求不自动撤回。
4. 表丢失或不可读时，需要查表的请求返回 503。修复后先核实表的时效，不能用退出前的备份直接放行。两份数据一起回退的反例见[旧快照实验](#stale-rdb)。同机额外读写和可用性依赖是这条路线的代价。多台应用主机各存一份 SQLite 无法据此保证撤销同步。

### 复现与核对

需要支持 POSIX 信号的本机环境、Python 3.10+（含 sqlite3、venv 和 pip）、C 编译器、GNU Make、curl、tar 和下载网络。仓库根执行以下命令。[包装脚本](verify.sh)为本分支校验并编译 Redis 7.4.12，临时环境安装 redis-py 5.2.1。也可指定同版本的本机测试二进制，仍会创建独立实例。

```sh
sh labs/redis-session-outage/verify.sh --sentinel
# 已有测试二进制时可改用
sh labs/redis-session-outage/verify.sh --sentinel --redis-server /absolute/path/to/redis-server
```

[实测脚本](verify_sentinel.py)只绑定回环动态端口，使用临时目录、随机测试账号和固定 120 秒会话。启动一主一副本、三个 Sentinel 和两个 HTTP 入口。哨兵分别配置 `sentinel monitor lab-sessions 127.0.0.1 <主端口> 2`，故障检测阈值为 3000 毫秒。仅用本机模拟故障，不能抵御整机停机。不要对共享实例执行脚本中的信号或断链操作。

- 先确认三个 Sentinel 已发现同伴和副本。对照组确认登录键已复制，退出后再确认副本已删除。另四个会话均等到副本可读。停掉第一台 Sentinel，检查剩余两台各自的 `CKQUORUM` 回复。
- 暂停已核实 PID 的副本，主库断开唯一复制连接。确认没有已连接副本后，分别从两个入口退出，在旧主上核对 204 后再访问为 401。此时再创建一个只有旧主和当前表知道的登录。终止本次旧主，恢复副本进程。实验没有手工指定提升。
- 等副本角色变为主、两台哨兵都返回新地址。核对新主上的原键及正 TTL，使用原来的两个 HTTP 服务重查，确认它们实际连接到了新主进程。模拟当前表文件不可用时只移动本次合成文件，随后原样放回。

**2026-12-21 实测**　macOS 26.5 arm64、Python 3.13.7、Redis 7.4.12、redis-py 5.2.1、SQLite 3.50.4。以下为关键输出，故障检测和切换耗时随调度变化。

```text
Topology: 3 Sentinels, quorum 2, one primary and one replica
First Sentinel stopped; both survivors report OK 2 usable Sentinels
Before crash: both logouts=204 then 401; new login=200 on disconnected primary
No primary: /me=503, logout=503, local approval already removed
Promoted: replicated-delete=401 Redis-only=200 guarded=401 other-device=200
Lost-login=401 pending-logout=401
Missing ledger: both=503; restored: revoked=401 other-device=200
Same-token retry=204,204 Redis key absent; other device and fresh login=200
```

| 核对点 | 业务解释 |
| --- | --- |
| `replicated-delete=401`，`Redis-only=200` | 删除已复制时保持退出。未复制时，即使旧主已确认退出，切主后原令牌也可能被接受。这里的 200 是故障对照。 |
| `guarded=401`，`other-device=200` | 同样留有旧键，独立记录拒绝已退出会话，保留同账号其他有效登录。 |
| `lost-login=401` | 断链后新建的登录虽收到 200，新主没有该键，需重新认证。 |
| `pending-logout=401` | 切换窗口退出收到 503，表中已撤销。恢复后按原令牌重试两次均为 204，并核对新主该键已删除。 |
| `Missing ledger` | 当前表不可读时命中旧键和有效键都返回 503。恢复当前表后分别为 401 和 200。 |

另在隔离副本中去掉鉴权时的表检查，已撤销会话返回 200，脚本按预期失败。原脚本在 Python 优化模式也通过。本组保留两票。[失去多数时的登录与退出](#sentinel-quorum)另测。这里没有测跨主机网络分区、旧主重新入网、客户端 TLS、真实身份源或 Spring Session 切主。

**复现细节**　该版本 Redis 的 `CKQUORUM` 成功回复包含可用哨兵数。redis-py 5.2.1 的专用方法用 `bool_ok` 比较完整的 `OK`，本次对成功长回复得到假值。脚本拆开发送命令和子命令，检查原回复及提升后的真实主节点。见 [Redis 回复实现](https://github.com/redis/redis/blob/7.4.12/src/sentinel.c)和[客户端响应解析](https://github.com/redis/redis-py/blob/v5.2.1/redis/_parsers/helpers.py)。

[Sentinel 官方说明](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/) · [异步复制](https://redis.io/docs/latest/operate/oss_and_stack/management/replication/) · [断开指定连接](https://redis.io/docs/latest/commands/client-kill/) · [示例配置](https://github.com/redis/redis/blob/7.4.12/sentinel.conf) · [上游切换测试](https://github.com/redis/redis/blob/7.4.12/tests/sentinel/tests/00-base.tcl) · [客户端主节点发现](https://github.com/redis/redis-py/blob/v5.2.1/redis/sentinel.py) · [官方发行包摘要](https://github.com/redis/redis-hashes/blob/master/README)

<a id="sentinel-quorum"></a>

## 三个哨兵只剩一个，要让用户重新登录吗？

**解决什么业务问题？** 值班人员看到 `CKQUORUM` 报错，登录却还成功。随后主库也停了，副本上能看到会话，用户请求却一直收到 503。怎样判断哪一步出了问题？手机在这期间点了退出，恢复后还能用原凭据吗？

**建议怎么使用？** 分别监测能否自动切主和用户能否完成请求。前者失败时尽快恢复哨兵，后者要查应用实际接到的主库、请求结果和当前授权。无法确认授权时暂停放行，保留凭据供重试。不要让应用直接读副本放行，也不要把调低 `quorum` 当作补票办法。若已经切主且丢失的是之前确认过的退出，改看[复制丢写对照](#sentinel-failover)。

### 复现与接入

在仓库根运行。需要 Python 3.10+（含 sqlite3、venv、pip）、curl、tar、GNU Make、C 编译器和下载网络。[启动脚本](verify.sh)创建独立环境，安装 redis-py 5.2.1，校验 Redis 7.4.12 发行包摘要后编译。已有同版本二进制可在命令末尾追加 `--redis-server /absolute/path/to/redis-server` 跳过源码构建，仍需安装 Python 依赖。

```sh
sh labs/redis-session-outage/verify.sh --quorum
```

[故障与断言](verify_quorum.py)依次创建两套拓扑，每套一主一副本、三个 Sentinel 和一个 HTTP 服务。全部绑定 127.0.0.1 的动态端口，使用临时目录和随机测试账号。脚本只启停自己创建的进程，端口归属、Redis 模式或哨兵身份不符会中止。不要把故障步骤移到共享实例。

1. 在[节点配置](verify_sentinel.py)中设置 `sentinel monitor lab-sessions 127.0.0.1 <主端口> 2`，检测阈值 3000 ms，`failover-timeout` 为 15000 ms。第二组从启动起就配置 1。先确认每个哨兵发现另外两个和同一副本，复制链路正常，三方都报 3 票可用。保存第二台的配置和 `MYID`，再停第二、三台。
2. 只剩一票后才创建应用客户端，排除应用复用旧连接的影响。认证服务在 [attach](verify_sentinel.py) 传入三个地址，使用 redis-py 的默认 `min_other_sentinels=0`，连接和读取各限 0.3 秒，命令不自动重试。把 `master_for("lab-sessions")` 的结果交给 [create_server](app.py) 的 `store`，将同一份 [ActiveSessions](active_sessions.py) 作为 `ledger`。本例会话有效期 120 秒。
3. 同一账号登录两次。先确认两个键都已复制，再停主库。等待主观下线，依次请求登录、电脑鉴权、手机退出。检查失败类型和当前表，不通过写副本补偿。手机退出先撤销表中对应授权，再向 Redis 删除，第二步未确认时返回 `logout_unconfirmed`。
4. 仅按原配置重启第二台 Sentinel，核实新 PID 和原 `MYID`。等两个哨兵均确认 2 票可用、指向同一新主，并核实副本角色已变。随后检查原应用连接池实际命中的服务器 PID、两个会话的有效期和 HTTP 结果。无需重启应用或手工提升副本。

### 实测结果与判断

2026-12-21，macOS 26.5 arm64、CPython 3.13.7、Redis 7.4.12、redis-py 5.2.1、SQLite 3.50.4。运行后确认退出码为 0，并核对下列输出。

```text
PASS q=2 NOQUORUM usable=1; fresh client login=200 /me=200; both sessions copied
PASS q=2 SDOWN only; replica=slave; login/me/logout=503/503/503
PASS q=2 same Sentinel ID restored, usable=2; promoted; revoked=401 other=200 retry=204,204 fresh=200
PASS q=1 NOQUORUM usable=1; fresh client login=200 /me=200; both sessions copied
PASS q=1 ODOWN, election aborted; replica=slave; login/me/logout=503/503/503
PASS q=1 same Sentinel ID restored, usable=2; promoted; revoked=401 other=200 retry=204,204 fresh=200
```

| 观察点 | 业务解释 |
| --- | --- |
| 主库仍健康，`CKQUORUM` 回复 `NOQUORUM` | 两组都能新建连接、登录和鉴权。此时应告警切换能力受损，不能据此判所有登录过期。 |
| 主库也停机，`quorum=2` | 主观下线（SDOWN）后连续观察 6 秒，未达客观下线（ODOWN）。查询仍得到旧主地址，不能据此认定主库可用。 |
| 主库也停机，`quorum=1` | 单票能达 ODOWN，但三台已知哨兵中只有一台可用。日志出现 `-failover-abort-not-elected`，仍未取得选举所需的两票。两组的副本都保有键，均未晋升。 |
| 恢复第二票后 | 新主仍有两个未过期的键。核对当前表后，手机为 401，电脑为 200。原手机令牌重试退出两次都是 204，只删除手机键。电脑仍为 200，新登录也能鉴权。 |

仅对可重试的 503 做有上限的退避，避免循环重放登录。退出补偿按原令牌执行，不按用户批量删键。已通过鉴权的并发业务不会被追溯撤回。删除当前表撤销步骤的隔离副本在 `wrong local revocation` 失败。原脚本在 Python 优化模式下也通过。

本次在同一台机器停进程，未测网络分区、旧主重新加入、多主机撤销同步、真实身份服务或 Spring 客户端。不承诺切换耗时，也不保证主库在任何少数派网络中都能安全写入。生产部署需分散故障域，另行评估写入限制及数据丢失风险。

[官方切换规则](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/) · [示例配置](https://github.com/redis/redis/blob/7.4.12/sentinel.conf) · [投票和选举实现](https://github.com/redis/redis/blob/7.4.12/src/sentinel.c) · [上游测试](https://github.com/redis/redis/blob/7.4.12/tests/sentinel/tests/00-base.tcl) · [redis-py 发现逻辑](https://github.com/redis/redis-py/blob/v5.2.1/redis/sentinel.py)与[测试](https://github.com/redis/redis-py/blob/v5.2.1/tests/test_sentinel.py) · [发行包摘要](https://github.com/redis/redis-hashes/blob/master/README) · [返回登录会话场景](../../docs/scenarios/login-session-availability.md#sentinel-quorum)
