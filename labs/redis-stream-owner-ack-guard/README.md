# Redis Streams：消息已接管，旧消费者还能 XACK 吗

## 这个组件在项目中解决什么问题

发货 Worker A 一度超时，Worker B 接管了 Stream 消费组里的同一条待确认消息。A 恢复后迟到调用普通 XACK，Redis 不核对调用者是否还是当前消费者，B 的待确认记录可能被清掉。若 B 尚未完成，后续也无法再从 PEL 接管这条，而原始 Stream 记录仍在。需要把本次消费凭据和确认动作绑在一起。

## 怎么使用

1. 用唯一的消费者实例名，接管后读取该 ID 的 `XPENDING` 明细，获得当前 owner 与投递次数；若已不是自己，应放弃本次工作。实例名不要复用，本例普通 XAUTOCLAIM 不带 JUSTID，核对投递计数在接管时增长。测试把最小空闲设为 0 是为了可重复模拟接管，生产阈值应覆盖正常处理时间。
2. 业务结果持久化之后，调用 [ack.lua](ack.lua)，在同一次 Redis 脚本里以精确 ID 同时比较 owner 与投递次数，再 XACK。返回 0 表示早已确认、凭据已变或待确认不存在，不能当作本次确认成功。不要用分开的查询和 ACK，期间可能再次接管。
3. 该脚本只保护 Redis 确认，不能拦住旧消费者写数据库或重复外部调用。数据库仍需按业务 ID 幂等，必要时校验真正的业务栅栏令牌。不要在存在 JUSTID、手工重置投递计数或同名复用的系统中把 delivery_count 当全局唯一版本。

```sh
# Python 3 + 自己的 Redis 7.4.12 二进制；脚本启动临时回环实例，不访问运行中的 Redis。
python3 -B labs/redis-stream-owner-ack-guard/verify.py /path/to/redis-server /path/to/redis-cli
```

Debian 13 x86_64 / CPython 3.12.16 / Redis 7.4.12 实跑：无条件旧 ACK 返回 1，PEL 和再次接管为空，但 XRANGE 仍读到消息；加脚本后 A 的旧 ACK 与 B 携带旧投递次数的 ACK 均返 0，当前仍为 B、次数 2；模拟写入结果后 B 准确确认返回 1、重复为 0。仅验证单实例合成业务和 Redis 命令，不覆盖故障转移或真实结算。

[Redis XACK](https://redis.io/docs/latest/commands/xack/) · [XPENDING](https://redis.io/docs/latest/commands/xpending/) · [XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/) · [Redis 7.4.12 Stream 实现](https://github.com/redis/redis/blob/7.4.12/src/t_stream.c)
