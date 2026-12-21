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
