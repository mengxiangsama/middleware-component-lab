# Redis Lua：优惠券预留不留下半笔扣减

**解决什么问题？** 活动还剩 5 份，服务用 Lua 先扣 2，再写请求回执。旧版本留下的回执键是字符串，写 Hash 时得到 `WRONGTYPE`。脚本报错，但先扣的 2 份没有自动回滚；按同一请求号再试，余量又少 2，仍没有回执。

**怎么使用？** 如果需要 Redis 做短期预留，把一代活动的剩余量和本代请求回执放到同一个 Hash，先完成所有校验，最后仅用一次多字段 `HSET` 一起更新。若真实发券需要账户限领、订单事务、跨重启回执或财务对账，以 MySQL 的唯一键和同库事务作为权威，不把此 Redis 预留当成已领券。

## 在哪里接入

1. 创建一个新发布代的 Hash（例如 `coupon:g9`），由受控管理流程初始化 `remaining_v2=5`。不要用脚本自动修复、重建未知代的键，也不要拿另一活动的回执当本代。应用须先校验活动、账户和已授权的请求；每次逻辑预留固定请求号和数量。
2. 服务用 `EVAL` 或部署后的 `EVALSHA` 调用 [reserve.lua](reserve.lua)，传一个键，再依次传本代唯一请求号、十进制整数件数和服务端认证得到的账户 ID。示例上限为一百万，仅为安全限定 Lua 数值域。类型、字段格式、原回执和余量检查都在第一条写入之前完成。脚本只负责 Redis 内的预留，不扣持久库存。
3. `RESERVED` 是本代请求的预留回执，不表示当前余量，也不代表真实发券；`CONFLICT`、`INVALID_REQUEST`、`SOLD_OUT`、`UNAVAILABLE` 均不写。已有坏键时停止本代入口，对照权威记录修复；超时优先查原回执，不换号重扣。[旧代冻结](#freeze)后无回执的新请求返回 FROZEN。示例未实现回执过期、完整代次切换、释放、每人限领和回执容量治理。上线前应明确这些边界。

示例需要 Redis 8.2.2 的 `redis-server`、`redis-cli` 与 Python 3；在仓库根运行：

```sh
sh labs/redis-coupon-single-write/verify.sh
```

也可用环境变量 `REDIS_SERVER` 和 `REDIS_CLI` 指向已验证的二进制。脚本自行启动回环临时实例，不连接现有服务。

## 如何核对结果

旧版记录（当时只以请求号和数量判重）。2026-12-24，托管 Debian 13 x86_64、Redis 8.2.2、CPython 3.12。用真实 Redis 分别执行命令并读回状态：

| 路径 | 余量 | 回执 |
| --- | --- | --- |
| 旧版两次 Lua 都报 `WRONGTYPE` | 5 → 3 → 1 | 字符串未改，没有原请求的 Hash 回执 |
| 先校验再一次写、同号同量重放 | 5 → 3 → 3 | 仅 R1=2 |
| 同号换量、新号要 4 份、异常输入 | 不变 | 不新增也不覆盖 |

不存在、类型错或余量格式错时同样不写。实验只验证单节点和串行命令、实际 Redis 前后状态；未测故障切换、持久化、集群、用户限额或线上接口，不能据此保证崩溃后仍有回执。测试实例不启用持久化，结束停止隔离进程并清理本轮文件。

[Redis Lua 文档和示例](https://redis.io/docs/latest/develop/programmability/eval-intro/) · [Lua 错误处理](https://redis.io/docs/latest/develop/programmability/lua-api/#rediscallcommand-arg) · [多字段 HSET](https://redis.io/docs/latest/commands/hset/) · [Redis 8.2.2 源码](https://github.com/redis/redis/blob/8.2.2/src/script_lua.c)。

<a id="account"></a>
## 两个账户请求号相同，谁真正预留成功？

仅用于[短期优惠券预留](../../docs/scenarios/coupon-claim-quota.md#redis-account)。原实现依赖上游保证请求归属，实测只剩一份时，001 和 1 使用同号同量都会拿到 RESERVED。新实现将账户和数量绑定到同一条请求回执。

- 每个租户、活动、发布代使用独立新键。服务端校验活动仍开放、账户有资格，再将已认证账户传入脚本。请求号必须在本代全局唯一。若客户端只提供账户内唯一编号，先由服务端分配稳定的全局请求号。两个标识各为 1 至 64 个 ASCII 字母、数字、下划线或连字符，保留前导零。
- 例如预先在全新代初始化 remaining_v2 为 5。Lua 调用参数为 `KEYS[1]=coupon:g9`、`ARGV=[R1, 2, 001]`（均为字符串）。成功后 `HMGET coupon:g9 remaining_v2 request:R1` 应为 3 和 `001:2`。网络超时用相同代、账户、请求号和数量限次重试。即使余量已为零，匹配的回执仍优先返回。
- 同号换人或换量返回 CONFLICT，不换号绕过。缺账户参数拒绝。旧 remaining 字段、混合代或命中的旧式纯数量回执返回 UNAVAILABLE，需停写核账。不要给旧键直接补字段。切换前停止旧写入，按权威记录确认剩余量和在途请求，旧请求仍按原代核查，禁止跨代重扣。回执不能在重试窗口内被单独删除、过期或驱逐。
- 不同请求号仍可能由同一人多次提交。每人限领、持久发券与失败补偿由权威业务库处理。Redis 记录丢失时停止接单并对账，不能假定预留未发生。

从仓库根运行上方脚本。[验证程序](check.py)用两个线程同时启动独立 redis-cli，检查回复、余量和回执归属。2026-12-28，macOS 26.5 arm64、CPython 3.13.7、官方 Redis 8.2.2 源码本机编译，三轮真实回环均得到

~~~text
single HSET: quota 5 -> 3, one receipt R1=001:2; retry same, conflict and sold-out don't write
same ID: conflict; distinct IDs: sold out; identical retries: both reserved
each race: remaining=0, one owner receipt; old and malformed formats blocked
~~~

最后一份的三组竞争分别为不同账户同号、不同账户不同号、同一账户原样重放。每组 HLEN 均为 2（余量和一条回执）。同时回归错误类型、非法数量和同号换量。未验证集群、切代联调、故障切换或真实账户鉴权。

[Redis 8.2.2 脚本实现](https://raw.githubusercontent.com/redis/redis/8.2.2/src/script_lua.c) · [官方脚本用例](https://raw.githubusercontent.com/redis/redis/8.2.2/tests/unit/scripting.tcl)

<a id="freeze"></a>
## 活动换代前，如何停止旧代扣减并保留回执？

在[旧代停写](../../docs/scenarios/coupon-claim-quota.md#redis-freeze)时，仅允许受控管理入口执行 [freeze.lua](freeze.lua)。先升级所有[预留脚本](reserve.lua)调用端以识别冻结状态，确保该代只有这两条写入路径，没有过期、淘汰或人工改数。前一版只接受数字余量，冻结后会返回 UNAVAILABLE，不能用它查询历史结果。

- 冻结脚本只收一个键，不收其他参数。例如在隔离实例上用 redis-cli 的 `--eval labs/redis-coupon-single-write/freeze.lua coupon:g9`。在同一次脚本执行中检查格式并以一次 HSET 将 remaining_v2 从 3 改成 frozen:3。重复冻结返回 FROZEN:3，不清空回执。不提供解冻或覆盖旧代的操作。
- 用 `HMGET coupon:g9 remaining_v2 request:R1` 核对 frozen:3 和 001:2。预留脚本先校验状态及回执，再拒绝新扣减。旧格式、坏余量或缺键返回 UNAVAILABLE。冻结结果只用于核账，不证明所有回执完整。锁定新代开放流程直到权威数据核对完毕。

从仓库根运行上文的 `sh labs/redis-coupon-single-write/verify.sh`。在已有回归之后，[双客户端测试](check.py)每次用 16 个不同的测试键，两个线程各起一个 redis-cli 同时提交冻结和预留。验证允许的两种顺序和对应回执，重试后再读余额。

~~~text
freeze 3 twice; prior owner replayed; conflict and new request blocked
16 freeze vs reserve races: frozen + reserved = 5; retries stable
~~~

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、本机编译官方 Redis 8.2.2。四轮独立回环服务各验 16 次竞争，另验零余量冻结、重复冻结、冻结后同号换人或换量及异常格式。原先的错类型、售罄、同号重放与抢最后一份回归通过。无持久化，未模拟切主、回执丢失或新代自动发放。

<a id="reconcile"></a>
## 怎样核对冻结余量和最终发券结果？

在[新代启用前](../../docs/scenarios/coupon-claim-quota.md#redis-reconcile)做只读核对。适用于小批次、每个请求整笔成功或整笔永久作废、作废可返还且尚未回补的单代活动。部分成功、跨代累计限额、回执已过期或其他途径发券时，不能直接套用。

1. 先按[冻结步骤](#freeze)停止旧代新增预留。发券端须停止新写、排清在途并独立封账。SQLite 示例表定义见[联调脚本](check.py)的 verify_cutover。campaign 以代号标识初始额度和封账标记，issue 以代号和请求号唯一，保留账户原文、数量、最终状态。不得从 Redis 反推发券账。
2. 调用 [carry_candidate(path, generation, read_hash)](reconcile.py)。generation 同时标识 Redis 键和发券账代号。read_hash 返回 HGETALL 解码后的字符串映射，示例用 redis-cli 的 RESP3 JSON 输出。全量读取占用内存，不适合大键。函数用一个 SQLite 只读事务读取封账头和明细。两边没有分布式快照，必须保证核对期间不变。
3. 仅当全部预留逐笔匹配，且已发份数加作废份数加冻结余量等于初始额度，才返回余额加作废数。Hold、读失败或连接超时都不得发布。排查后整批重算，不能将多次结果累加。切换程序还需另行校验权限并防止重复发布。

从仓库根按上文配置二进制，运行 `sh labs/redis-coupon-single-write/verify.sh`，核对最后两行。

~~~text
open, pending, lost, changed owner, extra receipt and wrong balance blocked
quota=5 issued=2 void=1 frozen=2 candidate=3; replay unchanged
~~~

2026-12-28，macOS 26.5 arm64、Python 3.13.7、Redis 8.2.2、SQLite 3.50.4。四个独立实例均验证未冻结、未封账与在途阻断，随后把 B 的一份改为最终作废，候选数为 3。删除 A 的回执、把账户 001 改为 1、增加多余回执或改动余额均被拦截。只在测试中还原夹具，重算仍为 3。另回归冻结与预留竞争共 64 次。未测实际渠道、主从切换或自动启用。

[Redis 全量读取](https://redis.io/docs/latest/commands/hgetall/) · [Redis Hash 测试](https://raw.githubusercontent.com/redis/redis/8.2.2/tests/unit/type/hash.tcl) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [锁测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/lock.test)
