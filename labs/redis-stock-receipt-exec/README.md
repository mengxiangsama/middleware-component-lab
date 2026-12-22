# Redis 扣限额与回执：EXEC 报错不等于扣量回滚

**解决什么问题：** 秒杀展示层的单 SKU 临时限额还剩 5，申请 2。旧方案在 Redis MULTI 里先扣限额、后写回执；回执键类型不符，EXEC 的第二项报错，但限额已经变成 3。重试若看不到回执，可能重复扣量。

**怎么用：** 若它只是同一个 SKU 的 Redis 临时限额，限额和本轮请求回执置于同一 Hash；Lua 先校验输入、读旧回执、拒绝冲突或不足，最后一次 HSET 同时写剩余量和回执。同请求同数量回原结果，改量是冲突。不要把“换成 Lua”理解成出错会自动回滚。正式订单、跨 SKU 锁库和持久化库存仍应使用能回滚的 [MySQL 同库业务事务](../mysql-checkout-reservation/README.md)。

## 接入、运行、核对

1. 发放入口先确定 SKU、已认证请求身份和当前活动轮次，只让同一份可信脚本写限额 Hash；绑定请求号、数量，不用任意参数构造跨账号回执。本例同一 SKU 同一活动单写协议、数量及余量限制为 9 位十进制，回执保留与活动键生命周期另设计，不能在活动内提前淘汰。
2. 应用把请求传入 [reserve.lua](reserve.lua)，Redis 做校验和写入。网络结果未知时使用原请求号重试，不因客户端超时推断未扣。存储确认、持久性和故障切换不是本例所证明的；若用持久订单为准，需要回查订单和库存记录。
3. 需 CPython 3.12、Redis 7.4.12 的 `redis-server`、客户端 redis-py 7.4.0（在隔离 Python 环境安装）。[验证](test_exec.py)复用临时 TCP 夹具，只启动本轮进程，不连接现有 Redis。

```sh
python3 -m pip install redis==7.4.0
PYTHONPATH="$PWD/labs/redis-promotion-cache-absttl" python3 -B labs/redis-stock-receipt-exec/test_exec.py "$(command -v redis-server)"
```

2026-12-21 云端 Linux x86_64，真实 Redis 回环：EXEC 第 2 项错，余量仍变 3、无回执；新入口先拒绝非法输入和不足，随后 5→3→0，每个已批准请求有对应回执；同键重试或异量冲突不扣第二次。未验生产秒杀、多 SKU、活动淘汰策略、持久化或集群。

参考：[Redis 事务中的错误](https://redis.io/docs/latest/develop/using-commands/transactions/) · [Redis HSET](https://redis.io/docs/latest/commands/hset/) · [Redis 7.4 事务实现](https://github.com/redis/redis/blob/7.4/src/multi.c)。

<a id="cancel-round"></a>

## 单 SKU 临时限额取消重发，怎样只退一次并拦住跨轮旧请求？

**解决什么问题？** 临时名额 5，R1 占 2。取消成功但页面没拿到回执，两个客户端再次取消。只做增量加法会退两次；如果取消时删掉原记录，迟到的占用又可能重新扣掉 2。活动换轮时，同号旧取消还可能串到新占用。

**怎么用？** Redis 的同一 Hash 同时保存 `round`、`capacity`、`available` 及每个请求的状态。应用先确定已授权的 SKU、当前活动代号和该用户的原请求号。调用[同一个脚本](quota-lifecycle.lua)，取消只传原号，不传归还量；按原件数归还，并把状态从占用改为已取消，两项用一次 HSET。重复取消和原占用重放均不改变余量。活动代号不可复用，不能按客户端随意改写；轮内保留终态。新版状态格式不兼容前一个小节，只在新轮次使用，不混用两版脚本。

```text
HSET preview-quota:sku:7 round week-1 capacity 5 available 5
EVALSHA <脚本SHA> 1 preview-quota:sku:7 week-1 R1 reserve 2
EVALSHA <脚本SHA> 1 preview-quota:sku:7 week-1 R1 cancel
```

首用 `SCRIPT LOAD` 或客户端脚本注册；示例验收使用 redis-py 自动加载。第二次取消回 `CANCEL_REPLAY`。从未占用返回 `UNKNOWN_REQUEST`，不把它当已经取消；若要支持先取消后登记，需要另有持久的请求状态和按序裁决。占用已取消后想重新申请，用新的业务请求号。不要在新轮初始化同一个 Hash 时残留上一轮的回执；生产宜每轮独立键并校验当前代号。

```sh
# 隔离 Python 环境；本地需有 Redis 7.4.12 redis-server 可执行文件
python3 -m pip install redis==7.4.0
PYTHONPATH="$PWD/labs/redis-promotion-cache-absttl" python3 -B labs/redis-stock-receipt-exec/test_quota_lifecycle.py "$(command -v redis-server)"
```

2026-12-22 OpenAI 云端 Linux x86_64，真实 Redis 7.4.12 单节点、redis-py 7.4.0。两个连接并发取消，5→3→5，只退一次；第二单占 4 后余 1，迟到重放仍为 1。新轮复用 R1 时 6→3，旧轮两种请求都不改变 3，新轮合法取消才回 6。异常余量会拒绝而非超退。未验证 TTL、网络断开、缓存淘汰、复制切主或多 SKU。需要正式库存、真实订单或跨库恢复时，用 [MySQL 原预留事务](../mysql-checkout-reservation/README.md)，不要把临时限额当库存凭证。

参考 [Redis Lua 执行语义](https://redis.io/docs/latest/interact/programmability/eval-intro/)、[HSET](https://redis.io/docs/latest/commands/hset/)、[Redis 7.4.12 源码脚本测试](https://github.com/redis/redis/blob/7.4.12/tests/unit/scripting.tcl)。
