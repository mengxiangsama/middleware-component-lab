# Redis Lua：优惠券预留不留下半笔扣减

**解决什么问题？** 活动还剩 5 份，服务用 Lua 先扣 2，再写请求回执。旧版本留下的回执键是字符串，写 Hash 时得到 `WRONGTYPE`。脚本报错，但先扣的 2 份没有自动回滚；按同一请求号再试，余量又少 2，仍没有回执。

**怎么使用？** 如果需要 Redis 做短期预留，把一代活动的剩余量和本代请求回执放到同一个 Hash，先完成所有校验，最后仅用一次多字段 `HSET` 一起更新。若真实发券需要账户限领、订单事务、跨重启回执或财务对账，以 MySQL 的唯一键和同库事务作为权威，不把此 Redis 预留当成已领券。

## 在哪里接入

1. 创建一个新发布代的 Hash（例如 `coupon:g9`），由受控管理流程初始化 `remaining=5`。不要用脚本自动修复、重建未知代的键，也不要拿另一活动的回执当本代。应用须先校验活动、账户和已授权的请求；每次逻辑预留固定请求号和数量。
2. 服务用 `EVAL` 或部署后的 `EVALSHA` 调用 [reserve.lua](reserve.lua)，传一个键、原请求号和十进制整数件数。示例上限为一百万，仅为安全限定 Lua 数值域。类型、字段格式、原回执和余量检查都在第一条写入之前完成。脚本只负责 Redis 内的预留，不扣持久库存。
3. `RESERVED` 是本代请求的预留回执，不表示当前余量，也不代表真实发券；`CONFLICT`、`INVALID_REQUEST`、`SOLD_OUT`、`UNAVAILABLE` 均不写。已有坏键时停止本代入口，对照权威记录修复；超时优先查原回执，不换号重扣。示例未实现回执过期、代次切换、释放、每人限领和回执容量治理。上线前应明确这些边界。

示例需要 Redis 8.2.2 的 `redis-server`、`redis-cli` 与 Python 3；在仓库根运行：

```sh
sh labs/redis-coupon-single-write/verify.sh
```

也可用环境变量 `REDIS_SERVER` 和 `REDIS_CLI` 指向已验证的二进制。脚本自行启动回环临时实例，不连接现有服务。

## 如何核对结果

2026-12-24，托管 Debian 13 x86_64、Redis 8.2.2、CPython 3.12。用真实 Redis 分别执行命令并读回状态：

| 路径 | 余量 | 回执 |
| --- | --- | --- |
| 旧版两次 Lua 都报 `WRONGTYPE` | 5 → 3 → 1 | 字符串未改，没有原请求的 Hash 回执 |
| 先校验再一次写、同号同量重放 | 5 → 3 → 3 | 仅 R1=2 |
| 同号换量、新号要 4 份、异常输入 | 不变 | 不新增也不覆盖 |

不存在、类型错或余量格式错时同样不写。实验只验证单节点和串行命令、实际 Redis 前后状态；未测故障切换、持久化、集群、用户限额或线上接口，不能据此保证崩溃后仍有回执。测试实例不启用持久化，结束停止隔离进程并清理本轮文件。

[Redis Lua 文档和示例](https://redis.io/docs/latest/develop/interact/programmability/eval-intro/) · [Lua 错误处理](https://redis.io/docs/latest/develop/programmability/lua-api/#rediscallcommand-arg) · [多字段 HSET](https://redis.io/docs/latest/commands/hset/) · [Redis 8.2.2 源码](https://github.com/redis/redis/blob/8.2.2/src/script_lua.c)。
